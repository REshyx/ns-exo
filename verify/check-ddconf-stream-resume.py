#!/usr/bin/env python3
"""Bounded checks for closed-reader reuse and serial-allocation separation.

No MPI, NetCDF payload, production library or scheduler is invoked. One real
nested-session child timeout verifies that the reused controller still owns and
cleans the new serial process tree.
"""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/ddconf"))
import mesh_stream_resume as resume


class ResumeChecks(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="stream-resume-check-")
        self.root = Path(self.temporary.name)
        self.app = self.root / "app"
        self.app.mkdir()
        (self.app / "runs").mkdir()
        self.cache = self.app / "runs/cache.h5"
        self.cache.write_bytes(b"fixture cache")
        self.script = self.root / "mesh_cache.py"
        self.script.write_text("# identity fixture\n")
        self.driver = self.root / "mesh_cache"
        self.driver.write_bytes(b"identity fixture driver")
        self.reader = self.app / "runs/old-reader/reader/stream.json"
        self.reader.parent.mkdir(parents=True)
        self.reader.write_text("{}\n")
        self.args = SimpleNamespace(reader_execution_kind="allocation-stage", run=False,
                                    reader_ranks=128, cache_script=self.script, cache_driver=self.driver,
                                    reader_stream=self.reader)
        self.group = {"input": resume.stream.fp(self.cache)}
        self.record = resume.stream.fp(self.reader)
        self.boundary = {"name": "reader", "passed": True, "exit_code": 0, "error": None,
                         "process_cleanup": {"passed": True, "remaining_running": []},
                         "command": [sys.executable, "-B", str(self.script), "probe", "--driver", str(self.driver),
                                     "--ranks", "128", "--input", str(self.cache), "--format", "hdf5",
                                     "--output", str(self.reader.parent), "--stream"]}

    def tearDown(self):
        self.temporary.cleanup()

    def test_serial_receipt_is_independent_of_reused_P(self):
        receipt = {"platform": "szcs", "status": "submitted", "job_id": "123",
                   "requested_ranks": 1, "requested_nodes": 1, "ranks_per_node": 1,
                   "reserved_cores_per_rank": 16, "memory_mb_per_rank": 65536}
        resume.validate_serial_receipt(receipt, "123", 65536, 16)
        for key, value in [("requested_ranks", 128), ("requested_nodes", 2), ("ranks_per_node", 128),
                           ("job_id", "other"), ("status", "dry_run"),
                           ("reserved_cores_per_rank", 1), ("memory_mb_per_rank", 32768)]:
            bad = dict(receipt, **{key: value})
            with self.subTest(key=key), self.assertRaises(ValueError):
                resume.validate_serial_receipt(bad, "123", 65536, 16)

    def test_closed_outer_stage_binding(self):
        self.assertEqual(resume.closed_boundary(self.args, self.boundary, self.record, self.record, self.group),
                         "completed-allocation-reader-stage")
        mutations = []
        for key, value in [("passed", False), ("passed", None), ("exit_code", 1), ("error", "timeout")]:
            bad = copy.deepcopy(self.boundary); bad[key] = value; mutations.append(bad)
        bad = copy.deepcopy(self.boundary); bad["process_cleanup"]["passed"] = False; mutations.append(bad)
        bad = copy.deepcopy(self.boundary); bad["process_cleanup"]["remaining_running"] = [{"pid": 42}]; mutations.append(bad)
        for key, value in [("--ranks", "256"), ("--input", str(self.root / "other.h5")),
                           ("--output", str(self.root / "different")), ("--driver", str(self.root / "other-driver")),
                           ("--format", "exodus")]:
            bad = copy.deepcopy(self.boundary); bad["command"][bad["command"].index(key) + 1] = value; mutations.append(bad)
        for i, bad in enumerate(mutations):
            with self.subTest(mutation=i), self.assertRaises(ValueError):
                resume.closed_boundary(self.args, bad, self.record, self.record, self.group)

    def test_embedded_execution_is_explicit_and_plan_only(self):
        self.args.reader_execution_kind = "embedded-stream"
        self.assertIn("plan-only", resume.closed_boundary(self.args, {}, self.record, self.record, self.group))
        other = dict(self.record, sha256="0" * 64)
        with self.assertRaises(ValueError):
            resume.closed_boundary(self.args, {}, other, self.record, self.group)
        self.args.run = True
        with self.assertRaises(ValueError):
            resume.closed_boundary(self.args, {}, self.record, self.record, self.group)

    def test_direct_script_actions_reject_shell_and_python_c(self):
        resume.python_command(self.boundary["command"], self.script, "probe")
        for command in [["bash", str(self.script), "probe"], [sys.executable, "-c", str(self.script), "probe"],
                        [sys.executable, str(self.script), "generate"]]:
            with self.subTest(command=command), self.assertRaises(ValueError):
                resume.python_command(command, self.script, "probe")

    def test_fresh_commands_preserve_all_pairs_without_MPI(self):
        args = SimpleNamespace(output=self.app / "runs/resume", buffer_mib=256, disk_limit_bytes=1024**4,
                               bucket_bits=6, progress_seconds=30, validator_script=self.script, validator_driver=self.driver,
                               reader_stream=self.reader, previous_reader=[self.app / "runs/p64/sorted.json"],
                               reader_ranks=128, sort_seconds=4500, comparison_seconds=1800, admission_seconds=120)
        prepared = {"oracle_sorted": {"path": "/old/oracle/sorted.json"},
                    "prewrite_sorted": {"path": "/old/prewrite/sorted.json"}, "generation": {"path": "/old/generation.json"}}
        commands, expected = resume.command_plan(args, prepared, [64])
        self.assertEqual(expected, [64, 128])
        self.assertEqual([command[2] for name, command, seconds in commands], ["sort", "compare", "admit"])
        compare = commands[1][1]
        self.assertEqual(compare.count("--reader"), 2)
        self.assertEqual(resume.option(compare, "--expected-reader-ranks"), "64,128")
        self.assertIn("--oracle", compare); self.assertIn("--prewrite", compare)
        self.assertTrue(resume.option(commands[2][1], "--output").endswith("admission-candidate.json"))
        with self.assertRaises(ValueError):
            resume.command_plan(args, prepared, [128])

    def test_metadata_changes_are_retained_and_rejected(self):
        p = self.root / "proof.json"; p.write_text('{"passed": true}\n')
        proofs = resume.Proofs(); proofs.add(p)
        p.write_text('{"passed":false}\n')
        self.assertFalse(proofs.unchanged()["passed"])
        self.assertTrue(p.is_file())
        with self.assertRaises(ValueError):
            proofs.add(p)

    def portable_producer(self):
        receipt = self.root / "build.json"; receipt.write_text('{}\n')
        nc = self.root / "libnetcdf.so"; nc.write_bytes(b"netCDF identity fixture")
        return {"source_commit": "1" * 40, "build_source_clean": True,
                "binary": resume.stream.fp(self.driver), "build_receipt": resume.stream.fp(receipt),
                "dependencies": {"no_petsc_linked": True, "actual_libnetcdf": dict(resume.stream.fp(nc), source="ldd")},
                "crypto": {"sha256_backend": "portable", "provider_version": "portable-header", "actual_libcrypto": None},
                "actual_driver_crypto": {"sha256_backend": "portable", "sha256_provider_version": "portable-header", "actual_libcrypto": None}}

    def test_validator_current_binary_build_source_library_are_bound(self):
        selected = self.portable_producer()
        resume.require_current_validator(selected, copy.deepcopy(selected))
        for key in ["source", "binary", "build", "netcdf", "crypto"]:
            observed = copy.deepcopy(selected)
            if key == "source": observed["source_commit"] = "2" * 40
            elif key == "binary": observed["binary"]["sha256"] = "2" * 64
            elif key == "build": observed["build_receipt"]["sha256"] = "2" * 64
            elif key == "netcdf": observed["dependencies"]["actual_libnetcdf"]["sha256"] = "2" * 64
            else: del observed["actual_driver_crypto"]["actual_libcrypto"]
            with self.subTest(identity=key), self.assertRaises(ValueError):
                resume.require_current_validator(selected, observed)

    def test_generation_receipt_or_failed_gate_cannot_admit_validator(self):
        for record in [{"kind": "ns_exo_mesh_cache_generation", "passed": True},
                       {"schema_version": 1, "kind": "ns_exo_mesh_stream_backend_gate", "passed": False}]:
            gate = self.root / "gate.json"; gate.write_text(json.dumps(record))
            with self.assertRaises(ValueError):
                resume.validator_gate(SimpleNamespace(validator_gate=gate), {}, resume.Proofs())

    def test_frozen_source_must_be_real_clean_exact_checkout(self):
        def git(*command):
            return subprocess.check_output(["git", "-C", str(self.app)] + list(command), text=True).strip()
        git("init", "-q")
        git("config", "user.name", "Fixture"); git("config", "user.email", "fixture@example.invalid")
        (self.app / ".gitignore").write_text("runs/\n")
        source = self.app / "source.txt"; source.write_text("committed\n")
        git("add", ".gitignore", "source.txt"); git("commit", "-qm", "fixture")
        commit = git("rev-parse", "HEAD")
        self.assertTrue(resume.source_state(self.app, commit)["git"]["clean"])
        with self.assertRaises(ValueError): resume.source_state(self.app, "0" * 40)
        source.write_text("changed\n")
        with self.assertRaises(ValueError): resume.source_state(self.app, commit)
        with self.assertRaises(ValueError): resume.source_state(self.app / "runs", commit)

    def test_new_serial_runner_stops_nested_session_and_restores_root(self):
        if not sys.platform.startswith("linux"):
            self.skipTest("procfs ownership test requires Linux")
        out = self.app / "runs/new-serial"; out.mkdir()
        marker = out / "orphan.txt"
        child = "import pathlib,time;time.sleep(2);pathlib.Path(" + repr(str(marker)) + ").write_text('leaked');time.sleep(10)"
        wrapper = "import subprocess,sys,time;subprocess.Popen([sys.executable,'-c'," + repr(child) + "],start_new_session=True);time.sleep(10)"
        args = SimpleNamespace(total_seconds=65, controller_started_monotonic=time.monotonic(), scratch_root=self.root,
                               disk_limit_bytes=1024**2, progress_seconds=1)
        previous = resume.campaign.ROOT
        with resume.application_context(self.app):
            runner = resume.campaign.AllocationRunner(args, out)
            try:
                with self.assertRaises(ValueError): runner.run("serial-timeout", [sys.executable, "-c", wrapper], 1)
            finally:
                runner.progress.close()
        self.assertEqual(resume.campaign.ROOT, previous)
        failure = resume.stream.read(out / "serial-timeout-execution.json")
        self.assertEqual(failure["error"], "stage_timeout")
        self.assertTrue(failure["process_cleanup"]["passed"])
        self.assertFalse(failure["process_cleanup"]["remaining_running"])
        self.assertGreaterEqual(len({row["session"] for row in failure["process_cleanup"]["known"]}), 2)
        time.sleep(1.2)
        self.assertFalse(marker.exists())
        self.assertTrue((out / "serial-timeout.log").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
