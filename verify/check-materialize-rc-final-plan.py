#!/usr/bin/env python3
"""Bounded file/protocol checks; no SDK import, payload, MPI or scheduler."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("rc_plan_copy_controls", ROOT / "experiments/ddconf/materialize_rc_final_plan.py")
tool = importlib.util.module_from_spec(spec); spec.loader.exec_module(tool)


def main():
    parser = argparse.ArgumentParser(); parser.add_argument("--output", type=Path, required=True); args = parser.parse_args()
    checks = []
    def check(name, value):
        assert value, name
        checks.append({"name": name, "passed": True})
    def refuses(name, action, text):
        try:
            action()
        except ValueError as error:
            check(name, text in str(error))
        else:
            raise AssertionError(name + " unexpectedly accepted")
    with tempfile.TemporaryDirectory(prefix="rc-plan-copy-controls-") as temporary:
        root = Path(temporary); source = root / "source.json"; source.write_bytes(b'{"profile":"fixed","value":7}\n')
        fp = {"bytes": source.stat().st_size, "sha256": hashlib.sha256(source.read_bytes()).hexdigest()}
        initial = source.stat(); target = root / "copy.json"; private = root / "copy.private"
        copied = tool.copy_small(source, target, fp, private)
        check("exact_bytes_SHA_independent_inode", target.read_bytes() == source.read_bytes() and target.stat().st_ino != initial.st_ino and copied["target"]["sha256"] == fp["sha256"])
        check("new_output_nlink1_private_removed", target.stat().st_nlink == 1 and not private.exists())
        after = source.stat()
        check("original_metadata_unchanged", (initial.st_ino, initial.st_nlink, initial.st_size, initial.st_mtime_ns, initial.st_ctime_ns) == (after.st_ino, after.st_nlink, after.st_size, after.st_mtime_ns, after.st_ctime_ns))
        refuses("existing_output_never_overwritten", lambda: tool.copy_small(source, target, fp, root / "other.private"), "Fresh metadata")
        check("existing_output_still_exact", target.read_bytes() == source.read_bytes() and not (root / "other.private").exists())
        refuses("wrong_source_SHA_before_publication", lambda: tool.copy_small(source, root / "bad.json", dict(fp, sha256="0" * 64), root / "bad.private"), "Wrong reviewed metadata")
        check("bad_SHA_creates_no_output", not (root / "bad.json").exists() and not (root / "bad.private").exists())
        large = root / "oversized"
        with large.open("wb") as stream:
            stream.truncate(tool.LIMIT + 1)
        refuses("oversized_metadata_stat_refusal", lambda: tool.capture(large), "Small regular metadata")
        refuses("duplicate_JSON_key", lambda: tool.read(b'{"a":1,"a":2}'), "Duplicate")
        refuses("NaN_JSON", lambda: tool.read(b'{"a":NaN}'), "Nonfinite")
        refuses("overflow_float_JSON", lambda: tool.read(b'{"a":1e999}'), "Nonfinite")
        if os.name == "posix":
            link = root / "link"; link.symlink_to(source)
            refuses("source_symlink_refused", lambda: tool.capture(link), "Symlink")
            directory = root / "linked-dir"; directory.symlink_to(root, target_is_directory=True)
            refuses("output_ancestor_symlink_refused", lambda: tool.copy_small(source, directory / "new.json", fp, root / "alias.private"), "Symlink")
        controller = {"path": str(root / "sdk/experiments/ddconf/mesh_capacity_gate.py"), "bytes": 21, "sha256": "a" * 64}
        registration = {"cohort": {"source_commit": "new"}, "capacity_finalizer_sha256": "a" * 64}
        declared = {"frozen_application": {"root": str(root)}}
        manifest = root / "runs/capacity/manifest.json"
        provenance = manifest.with_suffix(".json.provenance.json")
        preparation = {"kind": "ns_exo_mesh_capacity_preparation", "passed": True, "cohort": registration["cohort"], "controller": controller,
            "request": {"schema_version": 2, "policy_id": tool.POLICY, "cohort": registration["cohort"], "profile_name": "controlled_rc_graph", "project": str(root), "ranks": 128},
            "manifest": {"path": str(manifest), "bytes": 1, "sha256": "b" * 64},
            "input_fingerprints": [{"path": str(provenance), "bytes": 1, "sha256": "c" * 64}]}
        _, accepted, prov = tool.preparation_sources(preparation, registration, controller, declared)
        check("same_registered_preparation_metadata_selected_without_payload", accepted == preparation["manifest"] and prov == preparation["input_fingerprints"][0])
        wrong = dict(preparation, cohort={"source_commit": "old"})
        refuses("old_capacity_cohort_refused", lambda: tool.preparation_sources(wrong, registration, controller, declared), "another policy/cohort")
        wrong = dict(preparation, controller=dict(controller, sha256="d" * 64))
        refuses("other_capacity_controller_refused", lambda: tool.preparation_sources(wrong, registration, controller, declared), "final registered SDK")
        wrong = dict(preparation, input_fingerprints=[])
        refuses("unpinned_provenance_refused", lambda: tool.preparation_sources(wrong, registration, controller, declared), "pin its original provenance")
        wrong = dict(preparation, manifest={"path": str(root / "outside/manifest.json")})
        refuses("manifest_outside_APP_runs_refused", lambda: tool.preparation_sources(wrong, registration, controller, declared), "inside current APP runs")
    result = {"schema_version": 1, "kind": "rc_final_plan_small_file_protocol_controls", "passed": True, "checks": checks,
              "symlink_controls": "executed" if os.name == "posix" else "not_executed_on_nonposix_host",
              "new_MPI": 0, "native_queries": 0, "submissions": 0,
              "scope": "Tiny metadata copies and rejection protocols only; real SDK qualification and actual plan binding are separate"}
    tool.save(args.output, result); print("PASS", len(checks), "metadata copy/refusal controls")


if __name__ == "__main__":
    main()
