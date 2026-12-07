#!/usr/bin/env python3
"""Synthetic small-metadata controls for the explicit hand004 plan revision.

No actual joint plan is revised, no payload is read and no solver is launched.
"""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("retry_plan", ROOT / "experiments/ddconf/numerics/large_protocol_retry_plan.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, allow_nan=False, indent=2) + "\n", encoding="utf-8")
    return tool.fingerprint(path)


def fixture(root):
    project = root / "synthetic-project"
    campaign = "synthetic-validation-plan-no-execution"
    rows = []
    for phase, suffix in [("linear", "001"), ("transient", "001"), ("linear", "002"), ("linear", "003")]:
        for p in (128, 256):
            for method in ("ras", "hand", "centerline"):
                name = "%s-p%d-%s-%s" % (phase, p, method, suffix)
                rows.append({"id": name, "directory": str(project / "runs/ddconf" / campaign / name),
                    "expected": {"case": "fine1-red1-cache", "method": method, "phase": phase, "profile": "controlled",
                                 "role": "formal", "ranks": p, "threads_per_rank": 1},
                    "plan_origin": "declared_first_pass" if suffix == "001" else "predeclared_linear_repeat",
                    "runtime_evidence": {"execution_path": str(project / "runs/ddconf" / campaign / "runtime-evidence" / name / "runtime-execution.json"),
                                         "status": "not_observed_by_materializer"}})
    plan = {"schema_version": 1, "kind": "ns_exo_large_run_audit_plan", "runs": rows,
        "expected_cohort": {"scope": "synthetic-only"}, "scaling_layouts": ["128:1x128", "256:2x128"],
        "runtime_contract": {"mode": "require_performance", "explicit_untouched_scope": "synthetic-only"},
        "materialization": {"schema_version": 1, "kind": "ns_exo_final_solver_audit_materialization", "passed": True,
            "actual_final_reader_ranks": [128, 256], "inputs": {"scope": "synthetic-only"},
            "solver_executions_accepted_by_materializer": 0}}
    prep = write(root / "failed-preparation.json", {"passed": True, "request": {"project": str(project), "campaign": campaign,
                 "run_id": tool.OLD, "plan_id": tool.OLD, "phase": "linear", "method": "hand", "ranks": 128}})
    execution = {"schema_version": 1, "kind": "ns_exo_final_solver_execution", "passed": False,
                 "native_job_id": tool.JOB, "error": tool.ERROR, "commands": [{"passed": True}], "preparation": prep}
    terminal = {"data": {"successData": [{"jobId": tool.JOB, "state": "FAILED", "exitCode": 10001, "jobExitCode": 1}]}}
    final = {"passed": False, "classification": "missing_or_mismatched_original_evidence",
             "error": "ValueError: Original execution/probe/main/controller-stage cleanup not successful"}
    index = {"schema_version": 1, "kind": "ns_exo_final_solver_sdk_source_index", "source_commit": tool.REVIEWED_SOURCE,
             "reviewed_change_commit": tool.REVIEWED_CHANGE, "runtime_consumer_sha256": tool.REVIEWED_CONSUMER,
             "files": [{"relative_path": "experiments/ddconf/numerics/large_runtime_audit.py", "sha256": tool.REVIEWED_CONSUMER}]}
    refs = {key: write(root / (key + ".json"), value) for key, value in
            (("parent_plan", plan), ("failed_execution", execution), ("failed_terminal", terminal), ("failed_final", final), ("source_index", index))}
    publication = {"schema_version": 1, "kind": "ns_exo_final_solver_sdk_publication", "passed": True,
        "source_commit": tool.REVIEWED_SOURCE, "reviewed_change_commit": tool.REVIEWED_CHANGE, "source_index": refs["source_index"],
        "source_files_unchanged": True, "original_sdk_and_failed_jobs_unchanged": True,
        "executions": [{"name": name, "returncode": 0, "passed": True} for name in sorted(tool.SDK_CHECKS)]}
    refs["publication"] = write(root / "publication.json", publication)
    return refs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    checks = []
    with tempfile.TemporaryDirectory(prefix="retry-plan-controls-") as tmp:
        refs = fixture(Path(tmp))
        before = {key: Path(record["path"]).read_bytes() for key, record in refs.items()}
        original = tool.read(refs["parent_plan"]["path"])
        value = tool.revision(refs)
        checks.append(("synthetic_append_only25", len(value["runs"]) == 25 and value["runs"][:24] == original["runs"] and
                       value["runs"][-1]["id"] == tool.NEW))
        checks.append(("original_fields_materialization_runtime_unchanged", all(value[k] == v for k, v in original.items() if k != "runs")))
        conditional = value["protocol_retry_revision"]["baseline_prerequisite"]
        checks.append(("conditional_future_baseline_only", conditional["candidate_currently_accepted"] is False and
                       conditional["requires_actual_strict_linear_pass_before_each_start"] is True and
                       conditional["timing_repeat_ids_consumed"] == [] and conditional["original_failure_retained"] is True))
        checks.append(("original_bytes_untouched", all(Path(refs[k]["path"]).read_bytes() == v for k, v in before.items())))
        revision = value["protocol_retry_revision"]
        checks.append(("no_future_PDE_or_performance_claim", revision["retry_PDE_passed"] is None and
                       revision["retry_performance_qualified"] is False and revision["new_solver_executions"] == 0))
        def reject(name, key, edit, stale_hash=False):
            source = tool.read(refs[key]["path"])
            edited = copy.deepcopy(source)
            edit(edited)
            path = Path(tmp) / (name + ".json")
            changed = write(path, edited)
            trial = copy.deepcopy(refs)
            trial[key] = dict(changed, sha256=refs[key]["sha256"]) if stale_hash else changed
            # Source semantic negatives must reach the source checks, rather
            # than being rejected only by the publication's old index hash.
            if key == "source_index" and not stale_hash:
                publication = tool.read(refs["publication"]["path"])
                publication["source_index"] = changed
                trial["publication"] = write(Path(tmp) / (name + "-publication.json"), publication)
            try:
                tool.revision(trial)
            except (ValueError, KeyError, TypeError):
                checks.append((name, True))
            else:
                checks.append((name, False))
        reject("wrong_metadata_hash", "parent_plan", lambda x: x.update(extra="changed"), stale_hash=True)
        reject("missing_original_row", "parent_plan", lambda x: x["runs"].pop())
        reject("duplicate_original_row", "parent_plan", lambda x: x["runs"].__setitem__(0, x["runs"][1]))
        reject("retry_already_present", "parent_plan", lambda x: x["runs"].append(copy.deepcopy(value["runs"][-1])))
        reject("already_revised", "parent_plan", lambda x: x.update(protocol_retry_revision={}))
        reject("early128_certificate", "parent_plan", lambda x: x["materialization"].update(actual_final_reader_ranks=[128]))
        reject("missing_strict_runtime", "parent_plan", lambda x: x["runtime_contract"].update(mode="observe"))
        reject("wrong_method", "parent_plan", lambda x: next(r for r in x["runs"] if r["id"] == tool.OLD)["expected"].update(method="ras"))
        reject("successful_original_not_protocol_retry", "failed_terminal", lambda x: x["data"]["successData"][0].update(state="SUCCEEDED", exitCode=0, jobExitCode=0))
        reject("wrong_original_job", "failed_terminal", lambda x: x["data"]["successData"][0].update(jobId="2189999"))
        reject("main_was_attempted", "failed_execution", lambda x: x["commands"].append({"passed": False}))
        reject("hidden_main_launch", "failed_execution", lambda x: x.update(main_launch={"path": "not-premain"}))
        reject("unrelated_startup_error", "failed_execution", lambda x: x.update(error="ImportError: missing module"))
        reject("original_failed_probe", "failed_execution", lambda x: x["commands"][0].update(passed=False))
        reject("promoted_old_finalize", "failed_final", lambda x: x.update(passed=True))
        reject("old_consumer_sdk", "source_index", lambda x: x.update(runtime_consumer_sha256="0" * 64))
        reject("unreviewed_sdk_source", "source_index", lambda x: x.update(source_commit="0" * 40))
        reject("wrong_indexed_consumer_file", "source_index", lambda x: x["files"][0].update(sha256="0" * 64))
        reject("known_failed_job_promoted_by_publication", "publication", lambda x: x.update(original_sdk_and_failed_jobs_unchanged=False))
        reject("failed_publication", "publication", lambda x: x.update(passed=False))
        reject("missing_publication_check", "publication", lambda x: x["executions"].pop())
        reject("failed_publication_check", "publication", lambda x: x["executions"][0].update(passed=False))
        reject("different_published_index", "publication", lambda x: x["source_index"].update(sha256="0" * 64))
        out = Path(tmp) / "new-revision.json"
        tool.save(out, value)
        try:
            tool.save(out, value)
        except FileExistsError:
            checks.append(("existing_output_not_overwritten", True))
        else:
            checks.append(("existing_output_not_overwritten", False))
        duplicate = Path(tmp) / "duplicate.json"
        duplicate.write_text('{"key":1,"key":2}', encoding="utf-8")
        try:
            tool.read(duplicate)
        except ValueError:
            checks.append(("duplicate_json_key_rejected", True))
        else:
            checks.append(("duplicate_json_key_rejected", False))
    report = {"schema_version": 1, "kind": "ns_exo_protocol_retry_plan_controls", "passed": all(p for _, p in checks),
              "scope": "synthetic bounded metadata only; no actual plan materialization or solver acceptance",
              "checks": [{"name": name, "passed": passed} for name, passed in checks],
              "actual_joint_plan_revised": False, "new_MPI": 0, "new_native_queries": 0, "new_native_submissions": 0}
    tool.save(args.output, report)
    print(json.dumps({"passed": report["passed"], "checks": len(checks), "output": str(args.output)}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
