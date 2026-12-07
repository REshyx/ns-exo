#!/usr/bin/env python3
"""Synthetic observer-deadline plan controls; no real plan, query or worker."""
import argparse
import copy
import hashlib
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
tool = load("late_retry", ROOT / "experiments/ddconf/numerics/large_centerline005_retry_plan.py")
prior = load("prior_p256_fixture", ROOT / "verify/check-p256-protocol-retry-plan.py")
base, write = tool.base, prior.prior.write


def fixture(root):
    refs256, reviewed = prior.fixture(root / "earlier-synthetic")
    reviewed.update(source_commit=tool.SDK_SOURCE, reviewed_change_commit=tool.SDK_SOURCE,
                    runtime_consumer_sha256=tool.CONSUMER, required_publication_checks=["check-native-host-summary"])
    index = base.read(refs256["source_index"]["path"])
    index.update(source_commit=tool.SDK_SOURCE, reviewed_change_commit=tool.SDK_SOURCE, runtime_consumer_sha256=tool.CONSUMER)
    index["files"][0]["sha256"] = tool.CONSUMER
    refs256["source_index"] = write(root / "SDK003-index.json", index)
    pub = base.read(refs256["publication"]["path"])
    pub.update(source_commit=tool.SDK_SOURCE, reviewed_change_commit=tool.SDK_SOURCE, source_index=refs256["source_index"],
               executions=[{"name": n, "passed": True, "returncode": 0} for n in sorted(base.SDK_CHECKS | {"check-native-host-summary"})])
    refs256["publication"] = write(root / "SDK003-publication.json", pub)
    parent = prior.tool.revision(refs256, reviewed)
    parent["runtime_contract"]["expected_native_user"] = "nsls_chenrl"
    old = next(r for r in parent["runs"] if r["id"] == tool.OLD)
    directory = Path(old["directory"])
    prep = write(root / "prep004.json", {"passed": True, "cohort": {"source_commit": parent["expected_cohort"]["source_commit"]},
        "request": {"run_id": tool.OLD, "plan_id": tool.OLD, "method": "centerline", "ranks": 256, "nodes": 2,
                    "project": str(directory.parents[3]), "campaign": directory.parent.name}})
    hardware = write(root / "hardware.log", {"kind": "ns_exo_external_cpu_library_probe", "passed": False,
        "hardware_observed": False, "cpu_class_status": "incomplete", "execution": {"passed": False, "error": tool.WAIT_ERROR,
            "owned_cleanup": {"passed": True, "remaining_running": [], "scope": "no child started"}}})
    execution = {"kind": "ns_exo_final_solver_execution", "passed": False, "native_job_id": tool.JOB, "error": tool.ERROR,
                 "commands": [{"passed": False, "log": hardware}], "preparation": prep}
    native = {"code": "success", "data": {"successData": [{"jobId": tool.JOB, "state": "FAILED", "exitCode": 10001, "jobExitCode": 1}]}}
    final = {"passed": False, "classification": "missing_or_mismatched_original_evidence",
             "error": "ValueError: Original execution/probe/main/controller-stage cleanup not successful"}
    refs = {k: write(root / (k + ".json"), v) for k, v in [("parent_plan", parent), ("failed_execution", execution),
                                                         ("failed_terminal", native), ("failed_final", final)]}
    observer = {"path": str(root / "SDK004/runtime_probe_observer.py"), "bytes": 17188, "sha256": tool.OBSERVER}
    cli = {"path": "/opt/batch/cli/bin/djob", "bytes": 5805072, "sha256": tool.CLI}
    intent = {"scheduler_job_id": tool.JOB, "ranks": 256, "nodes": 2, "native_wait_seconds": 90,
              "native_capture_mode": "external_login_observer_v1", "isolation_policy": "native_exclusive_allocation_v1", "unicode_scope": "仅合成"}
    intent_sha = hashlib.sha256(json.dumps(intent, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    req = {"schema_version": 2, "kind": "ns_exo_external_native_observation_request", "scheduler_job_id": tool.JOB,
           "ranks": 256, "nodes": 2, "capture_mode": "external_login_observer_v1", "created_ns": 100000000000,
           "request_nonce": "1" * 32, "source_intent": intent, "source_intent_sha256": intent_sha, "expected_observer_cli": cli}
    refs["compute_request"] = write(root / "native-allocation/request.json", req)
    capture = {"schema_version": 2, "kind": "ns_exo_native_allocation_query", "passed": True, "exit_code": 0,
        "capture_mode": "external_login_observer_v1",
        "owned_cleanup": {"passed": True, "remaining_running": []}, "request": refs["compute_request"], "request_created_ns": req["created_ns"],
        "request_nonce": req["request_nonce"], "source_intent_sha256": intent_sha, "observer": {"source": observer, "cli": cli, "user": "nsls_chenrl"},
        "command": [cli["path"], "-ll", "-J", tool.JOB], "started_ns": 195000000000, "finished_ns": 195200000000, "timeout_seconds": 12}
    refs["capture_execution"] = write(root / "native-allocation/capture-execution.json", capture)
    refs["late_native_raw"] = write(root / "native-allocation/native.stdout", native)
    log = write(root / "ROOT003.stdout", {"passed": False, "job_id": tool.JOB, "error": "ValueError: actual native job not RUNNING/exclusive"})
    command = ["python3", observer["path"], "--request", refs["compute_request"]["path"], "--expected-job-id", tool.JOB,
        "--ranks", "256", "--nodes", "2", "--cli", cli["path"], "--cli-sha256", tool.CLI, "--expected-project", str(directory.parents[3]),
        "--expected-app-commit", parent["expected_cohort"]["source_commit"]]
    refs["root_observer_execution"] = write(root / "ROOT003.json", {"passed": False, "exit_code": 2, "log": log, "command": command,
        "owned_cleanup": {"passed": True, "remaining_running": []}})
    return refs


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    checks = []
    with tempfile.TemporaryDirectory(prefix="late-observer-retry-") as tmp:
        root = Path(tmp)
        refs = fixture(root)
        original = base.read(refs["parent_plan"]["path"])
        before = {k: Path(r["path"]).read_bytes() for k, r in refs.items()}
        result = tool.revision(refs)
        checks.append(("synthetic29_original28_unchanged", len(result["runs"]) == 29 and result["runs"][:28] == original["runs"] and
                       all(result[k] == v for k, v in original.items() if k != "runs")))
        extra = result["centerline005_retry_revision"]
        checks.append(("005_only_conditional_baseline", extra["baseline_prerequisite_override"]["candidate_currently_accepted"] is False and
                       extra["baseline_prerequisite_override"]["timing_repeat_ids_consumed"] == [] and result["runs"][-1]["id"] == tool.NEW))
        checks.append(("watcher_declaration_not_observation", extra["pre_submit_observer_policy"]["actual_readiness_observed_by_generator"] is False and
                       extra["pre_submit_observer_policy"]["compute_native_wait_seconds_unchanged"] == 90 and extra["retry_PDE_passed"] is None))
        checks.append(("all_input_bytes_unchanged", all(Path(refs[k]["path"]).read_bytes() == v for k, v in before.items())))
        def reject(name, key, edit, stale=False):
            x = base.read(refs[key]["path"])
            edit(x)
            # Preserve companion-directory identity while testing late raw data.
            target = root / name / ("native.stdout" if key == "late_native_raw" else key + ".json")
            changed = write(target, x)
            trial = copy.deepcopy(refs)
            trial[key] = dict(changed, sha256=refs[key]["sha256"]) if stale else changed
            try:tool.revision(trial)
            except (ValueError, KeyError, TypeError):checks.append((name, True))
            else:checks.append((name, False))
        reject("bad_hash", "parent_plan", lambda x: x.update(changed=True), True)
        reject("parent27_missing_row", "parent_plan", lambda x: x["runs"].pop())
        reject("already_revised", "parent_plan", lambda x: x.update(centerline005_retry_revision={}))
        reject("main_attempted", "failed_execution", lambda x: x["commands"].append({"passed": False}))
        reject("unrelated_probe_failure", "failed_execution", lambda x: x.update(error="ImportError: unrelated startup"))
        reject("native_promoted", "failed_terminal", lambda x: x["data"]["successData"][0].update(state="SUCCEEDED", exitCode=0, jobExitCode=0))
        reject("old_finalize_promoted", "failed_final", lambda x: x.update(passed=True))
        reject("stale_capture_nonce", "capture_execution", lambda x: x.update(request_nonce="2" * 32))
        reject("query_did_not_succeed", "capture_execution", lambda x: x.update(exit_code=1, passed=False))
        reject("query_cleanup_failed", "capture_execution", lambda x: x["owned_cleanup"].update(remaining_running=[123]))
        reject("changed_observer_source", "capture_execution", lambda x: x["observer"]["source"].update(sha256="0" * 64))
        reject("changed_CLI", "capture_execution", lambda x: x["observer"]["cli"].update(sha256="0" * 64))
        reject("query_other_job", "capture_execution", lambda x: x["command"].__setitem__(-1, "2189999"))
        reject("query_bad_times", "capture_execution", lambda x: x.update(started_ns=20, finished_ns=10))
        reject("root_observer_claimed_success", "root_observer_execution", lambda x: x.update(passed=True, exit_code=0))
        reject("root_observer_missing_command", "root_observer_execution", lambda x: x.update(command=[]))
        reject("late_sample_was_RUNNING", "late_native_raw", lambda x: x["data"]["successData"][0].update(state="RUNNING"))
        execution = base.read(refs["failed_execution"]["path"])
        for name, edit in [("worker_started_before_failure", lambda x: x["execution"]["owned_cleanup"].update(scope="child started")),
                           ("unrelated_inner_probe_error", lambda x: x["execution"].update(error="FileNotFoundError: unrelated missing module"))]:
            hardware = base.read(execution["commands"][0]["log"]["path"])
            edit(hardware)
            changed = write(root / (name + "-hardware.json"), hardware)
            reject(name, "failed_execution", lambda x, changed=changed: x["commands"][0].update(log=changed))
        def request_chain_rejected(name, edit, recanonicalize=True):
            trial = fixture(root / name)
            req = base.read(trial["compute_request"]["path"])
            edit(req)
            if recanonicalize:
                req["source_intent_sha256"] = hashlib.sha256(json.dumps(req["source_intent"], sort_keys=True, separators=(",", ":"),
                    ensure_ascii=False, allow_nan=False).encode()).hexdigest()
            path = Path(trial["compute_request"]["path"])
            path.write_text(json.dumps(req, ensure_ascii=False, allow_nan=False), encoding="utf-8")
            trial["compute_request"] = base.fingerprint(path)
            cap = base.read(trial["capture_execution"]["path"])
            cap.update(request=trial["compute_request"], request_nonce=req["request_nonce"], request_created_ns=req["created_ns"],
                       source_intent_sha256=req["source_intent_sha256"])
            path = Path(trial["capture_execution"]["path"])
            path.write_text(json.dumps(cap, allow_nan=False), encoding="utf-8")
            trial["capture_execution"] = base.fingerprint(path)
            try:tool.revision(trial)
            except (ValueError, KeyError, TypeError):checks.append((name, True))
            else:checks.append((name, False))
        request_chain_rejected("compute_wait_must_remain90", lambda x: x["source_intent"].update(native_wait_seconds=180))
        request_chain_rejected("different_policy", lambda x: x["source_intent"].update(isolation_policy="kernel_effective_cpuset_v1"))
        request_chain_rejected("different_intent_P", lambda x: x["source_intent"].update(ranks=128))
        request_chain_rejected("bad_canonical_hash", lambda x: x.update(source_intent_sha256="0" * 64), False)
        rejected = dict(refs);rejected.pop("compute_request")
        try:tool.revision(rejected)
        except ValueError:checks.append(("missing_request_proof", True))
        else:checks.append(("missing_request_proof", False))
        # Cross-host timestamps are not a zero-skew contract. Identity/nonce and
        # the raw FAILED state remain mandatory even for this clock counterexample.
        capture = base.read(refs["capture_execution"]["path"]);capture.update(started_ns=10, finished_ns=20)
        trial = dict(refs, capture_execution=write(root / "clock-skew-query.json", capture))
        # Companion identity concerns raw/request directories, so keep this file
        # at the original directory under an alternate name, without overwriting.
        trial["capture_execution"] = write(root / "native-allocation/clock-skew-query.json", capture)
        try:tool.revision(trial)
        except (ValueError, KeyError, TypeError):checks.append(("cross_host_zero_skew_not_assumed", False))
        else:checks.append(("cross_host_zero_skew_not_assumed", True))
        output = root / "new29.json";base.save(output, result)
        try:base.save(output, result)
        except FileExistsError:checks.append(("existing_output_not_overwritten", True))
        else:checks.append(("existing_output_not_overwritten", False))
    report = {"schema_version": 1, "kind": "ns_exo_centerline005_plan_controls", "passed": all(v for _, v in checks),
              "scope": "synthetic bounded metadata only; no actual29-row plan/READY/query/worker/PDE acceptance",
              "checks": [{"name": n, "passed": v} for n, v in checks], "new_MPI": 0, "new_native_queries": 0, "new_native_submissions": 0}
    base.save(args.output, report)
    print(json.dumps({"passed": report["passed"], "checks": len(checks), "output": str(args.output)}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
