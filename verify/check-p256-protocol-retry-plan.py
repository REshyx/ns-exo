#!/usr/bin/env python3
"""Synthetic bounded metadata only; no actual retry plan or solver execution."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value
tool = load("p256_retry", ROOT / "experiments/ddconf/numerics/large_p256_protocol_retry_plan.py")
prior = load("old_retry_fixture", ROOT / "verify/check-protocol-retry-plan.py")
base = tool.base


def fixture(root):
    original_refs = prior.fixture(root / "old-synthetic-metadata")
    parent = base.revision(original_refs)
    parent["expected_cohort"] = {"source_commit": "a" * 40, "manifest_sha256": "b" * 64, "final_admission_sha256": "c" * 64}
    reviewed = {"source_commit": "3" * 40, "reviewed_change_commit": "4" * 40, "runtime_consumer_sha256": "5" * 64,
                "required_publication_checks": ["check-native-host-summary-synthetic"]}
    refs = {"parent_plan": prior.write(root / "parent25.json", parent)}
    index = {"schema_version": 1, "kind": "ns_exo_final_solver_sdk_source_index", **{k: reviewed[k] for k in
        ("source_commit", "reviewed_change_commit", "runtime_consumer_sha256")},
        "files": [{"relative_path": "experiments/ddconf/numerics/large_runtime_audit.py", "sha256": reviewed["runtime_consumer_sha256"]}]}
    refs["source_index"] = prior.write(root / "new-index.json", index)
    publication = {"schema_version": 1, "kind": "ns_exo_final_solver_sdk_publication", "passed": True,
        "source_commit": reviewed["source_commit"], "reviewed_change_commit": reviewed["reviewed_change_commit"],
        "source_index": refs["source_index"], "source_files_unchanged": True, "original_sdk_and_failed_jobs_unchanged": True,
        "executions": [{"name": name, "passed": True, "returncode": 0} for name in sorted(base.SDK_CHECKS | set(reviewed["required_publication_checks"]))]}
    refs["publication"] = prior.write(root / "new-publication.json", publication)
    for n, method in enumerate(tool.METHODS):
        name = "linear-p256-%s-001" % method
        row = next(r for r in parent["runs"] if r["id"] == name)
        directory = Path(row["directory"])
        request = {"run_id": name, "plan_id": name, "method": method, "ranks": 256, "phase": "linear", "profile_name": "controlled",
            "role": "formal", "composition": "multiplicative", "coarse_weight": 1, "project": str(directory.parents[3]),
            "campaign": directory.parent.name, "files": {"manifest": {"sha256": "b" * 64}, "admission": {"sha256": "c" * 64}}}
        prep = prior.write(root / (method + "-prep.json"), {"passed": True, "request": request, "cohort": {"source_commit": "a" * 40}})
        job = str(99001 + n)
        execution = {"schema_version": 1, "kind": "ns_exo_final_solver_execution", "native_job_id": job, "passed": False,
                     "error": tool.ERROR, "commands": [{"passed": True}], "preparation": prep}
        terminal = {"code": "success", "data": {"successData": [{"jobId": job, "state": "FAILED", "exitCode": 10001, "jobExitCode": 1}]}}
        final = {"passed": False, "classification": "missing_or_mismatched_original_evidence",
                 "error": "ValueError: Original execution/probe/main/controller-stage cleanup not successful"}
        for key, value in (("execution", execution), ("terminal", terminal), ("final", final)):
            refs[method + "_failed_" + key] = prior.write(root / (method + "-" + key + ".json"), value)
    return refs, reviewed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    checks = []
    with tempfile.TemporaryDirectory(prefix="p256-retry-controls-") as tmp:
        root = Path(tmp)
        refs, reviewed = fixture(root)
        original = base.read(refs["parent_plan"]["path"])
        raw = {k: Path(r["path"]).read_bytes() for k, r in refs.items()}
        result = tool.revision(refs, reviewed)
        checks.append(("synthetic28_append_only", len(result["runs"]) == 28 and result["runs"][:25] == original["runs"]))
        checks.append(("original25_all_other_fields_preserved", all(result[k] == v for k, v in original.items() if k != "runs")))
        revised = result["p256_protocol_retry_revision"]
        checks.append(("three_retries_unaccepted_baselines", all(x["candidate_currently_accepted"] is False and
                       x["timing_repeat_ids_consumed"] == [] and x["requires_actual_strict_linear_pass_before_each_start"] is True
                       for x in revised["baseline_prerequisites"].values())))
        checks.append(("all_three_failed_rows_retained", {x["original_native_state"] for x in revised["original_failures"]} == {"FAILED"} and
                       all(x["retry_PDE_passed"] is None and x["retry_performance_qualified"] is False for x in revised["original_failures"])))
        checks.append(("all_original_bytes_untouched", all(Path(refs[k]["path"]).read_bytes() == v for k, v in raw.items())))
        def reject(name, key, edit, stale_hash=False):
            trial = copy.deepcopy(refs)
            value = copy.deepcopy(base.read(refs[key]["path"]))
            edit(value)
            changed = prior.write(root / (name + ".json"), value)
            trial[key] = dict(changed, sha256=refs[key]["sha256"]) if stale_hash else changed
            if key == "source_index" and not stale_hash:
                publication = base.read(refs["publication"]["path"])
                publication["source_index"] = changed
                trial["publication"] = prior.write(root / (name + "-publication.json"), publication)
            try:
                tool.revision(trial, reviewed)
            except (ValueError, KeyError, TypeError):checks.append((name, True))
            else:checks.append((name, False))
        reject("wrong_hash", "parent_plan", lambda x: x.update(changed=True), True)
        reject("old24_parent", "parent_plan", lambda x: x["runs"].pop())
        reject("missing_hand128_revision", "parent_plan", lambda x: x.pop("protocol_retry_revision"))
        reject("already_revised", "parent_plan", lambda x: x.update(p256_protocol_retry_revision={}))
        reject("early_reader_certificate", "parent_plan", lambda x: x["materialization"].update(actual_final_reader_ranks=[128]))
        reject("wrong_sdk_source", "source_index", lambda x: x.update(source_commit="0" * 40))
        reject("wrong_consumer_bytes", "source_index", lambda x: x["files"][0].update(sha256="0" * 64))
        reject("missing_new_parser_checks", "publication", lambda x: x.update(executions=[r for r in x["executions"]
                                                                                       if r["name"] != reviewed["required_publication_checks"][0]]))
        reject("failed_sdk_publication", "publication", lambda x: x.update(passed=False))
        for method in tool.METHODS:
            reject(method + "_main_attempted", method + "_failed_execution", lambda x: x["commands"].append({"passed": False}))
            reject(method + "_other_failure", method + "_failed_execution", lambda x: x.update(error="ImportError: unrelated startup"))
            reject(method + "_terminal_promoted", method + "_failed_terminal", lambda x: x["data"]["successData"][0].update(state="SUCCEEDED", exitCode=0, jobExitCode=0))
            reject(method + "_final_promoted", method + "_failed_final", lambda x: x.update(passed=True))
            execution = base.read(refs[method + "_failed_execution"]["path"])
            for label, edit in [("wrong_prepared_method", lambda x: x["request"].update(method="parmmg")),
                                ("different_common_admission", lambda x: x["request"]["files"]["admission"].update(sha256="d" * 64)),
                                ("different_APP_cohort", lambda x: x["cohort"].update(source_commit="e" * 40))]:
                prep = base.read(execution["preparation"]["path"])
                edit(prep)
                changed = prior.write(root / (method + "-" + label + "-prep.json"), prep)
                reject(method + "_" + label, method + "_failed_execution", lambda x, changed=changed: x.update(preparation=changed))
        omitted = dict(refs);omitted.pop("ras_failed_terminal")
        try:tool.revision(omitted, reviewed)
        except ValueError:checks.append(("one_failure_proof_missing", True))
        else:checks.append(("one_failure_proof_missing", False))
        malformed = dict(reviewed, required_publication_checks=[])
        try:tool.revision(refs, malformed)
        except ValueError:checks.append(("new_parser_review_required", True))
        else:checks.append(("new_parser_review_required", False))
        malformed = dict(reviewed, required_publication_checks=["check-large-runtime-audit"])
        try:tool.revision(refs, malformed)
        except ValueError:checks.append(("legacy_check_cannot_replace_host_parser_test", True))
        else:checks.append(("legacy_check_cannot_replace_host_parser_test", False))
        output = root / "fresh-revision.json"
        base.save(output, result)
        try:base.save(output, result)
        except FileExistsError:checks.append(("immutable_output", True))
        else:checks.append(("immutable_output", False))
    report = {"schema_version": 1, "kind": "ns_exo_p256_protocol_retry_plan_controls", "passed": all(x for _, x in checks),
              "scope": "synthetic bounded metadata; no actual joint plan revised or actual retry accepted",
              "checks": [{"name": n, "passed": p} for n, p in checks], "new_MPI": 0, "new_native_queries": 0, "new_native_submissions": 0}
    base.save(args.output, report)
    print(json.dumps({"passed": report["passed"], "checks": len(checks), "output": str(args.output)}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
