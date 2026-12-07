#!/usr/bin/env python3
"""Check that fresh experiment receipts cannot hide failed or incomplete solves.

The isolated process fixtures below test the harness, not scientific correctness.
They never produce accepted formal numerical data.
"""

import importlib.util
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ddconf_entry", ROOT / "experiments/ddconf/run.py")
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)


def expect_invalid(function, *args):
    try:
        function(*args)
    except entry.Invalid:
        return
    raise AssertionError("Invalid experiment was accepted")


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def main():
    # Dawn's /work1 mount is valid; only archived work* paths in the checkout
    # (or the selected checkout name itself) are excluded.
    with tempfile.TemporaryDirectory() as directory:
        mounted = Path(directory) / "work1" / "ns-exo"
        mounted.mkdir(parents=True)
        solver = mounted / "ns_fem"
        solver.write_text("#!/bin/sh\nexit 0\n")
        solver.chmod(0o755)
        assert entry.executable_path(mounted, None) == solver.resolve()
        archived = mounted / "work6-archive"
        archived.mkdir()
        old = archived / "ns_fem"
        old.write_bytes(solver.read_bytes())
        old.chmod(0o755)
        try:
            entry.executable_path(mounted, str(old))
        except entry.Invalid:
            pass
        else:
            raise AssertionError("Archived work executable was accepted")
    # A tool's positional name must not swallow the public options that follow.
    public = ["--platform", "szcs", "--ranks", "4", "--campaign", "fixture", "--run-id", "parser", "--role", "validation"]
    for command in (["tool", "e0-mms", *public], ["tool", *public, "e0-mms"]):
        parsed = entry.parse_arguments(command + ["--", "--pressure-drop", "1"])
        assert parsed.name == "e0-mms" and parsed.ranks == 4 and parsed.role == "validation"
        assert parsed.extra == ["--pressure-drop", "1"]
    assert entry.parse_arguments(["run", *public, "--", "-ts_max_steps", "20"]).extra == ["-ts_max_steps", "20"]
    good = "BENCH ready setup_s=1\nBENCH linear reason=CONVERGED_RTOL passed=1 true_residual=1e-5 target=1e-4 true_relative=1e-5 iterations=5\n"
    records = entry.records_from_text(good)
    assert entry.accept_solver(records, "linear", [], 0)["passed"]
    bad = good.replace("true_residual=1e-5", "true_residual=1")
    assert not entry.accept_solver(entry.records_from_text(bad), "linear", [], 0)["passed"]
    assert not entry.accept_solver(entry.records_from_text(good.replace("CONVERGED_RTOL", "CONVERGED_ITS")), "linear", [], 0)["passed"]
    assert not entry.accept_solver(entry.records_from_text(good.replace("true_residual=1e-5", "true_residual=nan")), "linear", [], 0)["passed"]
    assert not entry.accept_solver(records, "linear", [], 2)["passed"]
    assert not entry.accept_solver(records, "transient", ["-ts_max_steps", "20"], 0)["passed"]
    short = good + "BENCH transient reason=CONVERGED_ITS accepted=1 time=0.001 solution_norm=1\n"
    assert not entry.accept_solver(entry.records_from_text(short), "transient", ["-ts_max_steps", "20"], 0)["passed"]
    assert entry.accept_solver(entry.records_from_text(short), "transient", ["-ts_max_steps", "1"], 0)["passed"]
    expect_invalid(entry.validate_extra, ["-ksp_converged_maxits"])
    expect_invalid(entry.validate_extra, ["-mesh=other.e"])
    expect_invalid(entry.validate_extra, ["-dm_refine", "1"])
    for extra in (["-wk_rc_preallocate_graph"], ["-wk_rc_preallocate_graph", "false"], ["-wk_rc_preallocate_graph=true"]):
        expect_invalid(entry.validate_extra, extra)
    for name in ("manifest.json", "manifest-large-v4.json"):
        data = entry.read_json(ROOT / "experiments/ddconf" / name)
        baseline = entry.profile_argv(data, "controlled")
        assert "-wk_rc_preallocate_graph" not in baseline
        for profile, enabled in entry.RC_GRAPH_PROFILES.items():
            assert entry.profile_argv(data, profile) == baseline + ["-wk_rc_preallocate_graph", enabled]
            changed = copy.deepcopy(data)
            changed["profiles"][profile]["argv"] = [x if x != "1e-4" else "1e-3" for x in changed["profiles"][profile]["argv"]]
            expect_invalid(entry.profile_argv, changed, profile)
            changed = copy.deepcopy(data)
            changed["profiles"][profile]["construction_policy"] = "unknown"
            expect_invalid(entry.profile_argv, changed, profile)
        data["profiles"]["unregistered_graph"] = copy.deepcopy(data["profiles"]["controlled_rc_graph"])
        expect_invalid(entry.profile_argv, data, "unregistered_graph")
    expect_invalid(entry.safe_name, "../elsewhere", "run ID")
    with tempfile.TemporaryDirectory(prefix="ns-exo-ddconf-entry-") as temp:
        root = Path(temp)
        (root / "experiments/ddconf/platforms").mkdir(parents=True)
        (root / "geometry").mkdir()
        (root / "cases").mkdir()
        (root / "geometry/fine.e").write_bytes(b"CDF\x01fixture")
        (root / "cases/boundary.json").write_text(json.dumps({"version": 1, "inlets": [{"scale_file": "wave.dat"}], "outlet": {"parameters": "outlets.csv"}}))
        (root / "cases/wave.dat").write_text("0 1\n")
        (root / "cases/outlets.csv").write_text("fixture\n")
        manifest = {"schema_version": 1, "experiments": {"E3": {}},
                    "cases": {"test": {"mesh": "geometry/fine.e", "boundary": "cases/boundary.json"}},
                    "methods": ["ras", "hand", "parmmg"], "profiles": {"controlled": {"argv": []}}, "tools": {}}
        (root / "experiments/ddconf/manifest.json").write_text(json.dumps(manifest))
        shutil.copy2(ROOT / "experiments/ddconf/run.py", root / "experiments/ddconf/run.py")
        solver = root / "ns_fem"
        solver.write_text("#!/bin/sh\nprintf '%s\\n' 'BENCH ready setup_s=0.1' 'BENCH linear reason=CONVERGED_RTOL passed=1 true_residual=0.00001 true_relative=0.00001 target=0.0001 iterations=5'\n")
        solver.chmod(0o755)
        launcher = root / "experiments/ddconf/platforms/launch.sh"
        launcher.write_text("#!/bin/sh\nshift 2\nprintf '%s\\n' '{\"schema_version\":1,\"actual_ranks\":1,\"passed\":true,\"status\":\"passed\",\"hosts\":[\"fixture-host\"]}' > \"$DDCONF_RUN_DIR/launch-evidence.json\"\nprintf '%s\\n' 'fixture options' > \"$DDCONF_RUN_DIR/options.txt\"\nexec \"$@\"\n")
        launcher.chmod(0o755)
        (root / ".gitignore").write_text("runs/\n__pycache__/\n/geometry/fine.e\n")
        git(root, "init", "-q")
        git(root, "config", "user.name", "Harness fixture")
        git(root, "config", "user.email", "fixture@localhost")
        git(root, "add", ".")
        git(root, "commit", "-qm", "Harness fixture")
        _, _, closure = entry.selected_inputs(root, manifest, "test", "ras")
        assert {p.name for p in closure} == {"fine.e", "boundary.json", "wave.dat", "outlets.csv"}
        expect_invalid(entry.selected_inputs, root, manifest, "test", "hand")
        args = ["--root", str(root), "run", "--platform", "local", "--ranks", "1", "--campaign", "fixture",
                "--run-id", "first", "--case", "test", "--method", "ras", "--role", "validation"]
        assert entry.main(args) == 0
        result_path = root / "runs/ddconf/fixture/first/result.json"
        assert json.loads(result_path.read_text())["passed"]
        # A requested physical-system export is evidence, not an optional file:
        # a fake successful process without its files must still fail.
        assert entry.main([x if x != "first" else "missing-export" for x in args] + ["--frozen-export"]) == 1
        missing_export = json.loads((root / "runs/ddconf/fixture/missing-export/result.json").read_text())
        assert missing_export["numerical_acceptance"]["passed"] and not missing_export["evidence_acceptance"]["frozen_export"]["passed"]
        assert entry.main(args) == 2
        receipt = root / "runs/ddconf/fixture/first/launch-evidence.json"
        receipt.write_text(json.dumps({"actual_ranks": 2, "passed": True}))
        assert not entry.launch_evidence(receipt.parent, 1)["passed"]
        receipt.write_text("{invalid")
        assert not entry.launch_evidence(receipt.parent, 1)["passed"]
        receipt.write_text(json.dumps({"actual_ranks": 1, "status": "passed", "hosts": ["fixture-host"]}))
        assert not entry.launch_evidence(receipt.parent, 1)["passed"]
        receipt.write_text(json.dumps({"actual_ranks": 1, "status": "passed", "passed": True, "hosts": []}))
        assert not entry.launch_evidence(receipt.parent, 1)["passed"]
        # Ignored mesh content changes must fail even if Git cannot see them.
        original_solver = solver.read_text()
        solver.write_text(original_solver.replace("printf", "printf 'changed' >> geometry/fine.e\nprintf", 1))
        git(root, "add", "ns_fem")
        git(root, "commit", "-qm", "Input-mutation harness fixture")
        assert entry.main([x if x != "first" else "mutated-input" for x in args]) == 1
        mutated = json.loads((root / "runs/ddconf/fixture/mutated-input/result.json").read_text())
        assert mutated["evidence_acceptance"]["source_unchanged"]
        assert not mutated["evidence_acceptance"]["input_unchanged"]
        solver.write_text(original_solver)
        # A successful process without a solver receipt cannot become scientific success.
        solver.write_text("#!/bin/sh\nexit 0\n")
        assert entry.main([x if x != "first" else "no-residual" for x in args]) == 1
        failed = json.loads((root / "runs/ddconf/fixture/no-residual/result.json").read_text())
        assert not failed["numerical_acceptance"]["passed"]
        (root / "cases/wave.dat").unlink()
        expect_invalid(entry.selected_inputs, root, manifest, "test", "ras")
        (root / "geometry/link.e").write_text("../fine.e\n")
        expect_invalid(entry.check_mesh, root / "geometry/link.e")
    print("PASS ddconf residual, incomplete-TS, input-closure, no-substitution, provenance and no-overwrite checks")


if __name__ == "__main__":
    if os.name != "posix":
        raise SystemExit("Run this process-level check on Linux/WSL")
    main()
