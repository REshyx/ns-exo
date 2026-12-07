#!/usr/bin/env python3
"""Append CL/P256/005 after the bound original004 observer-wait failure.

Plan metadata only. SDK003 and compute-side90s policy remain unchanged. A
future pre-submit watcher READY must be separately observed by ROOT.
"""
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import re

spec = importlib.util.spec_from_file_location("observer_retry_util", Path(__file__).with_name("large_protocol_retry_plan.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
require, pinned, same, fingerprint, save = base.require, base.pinned, base.same, base.fingerprint, base.save
OLD, NEW, JOB = "linear-p256-centerline-004", "linear-p256-centerline-005", "2187849"
SDK_SOURCE = "01804c23b533adcbf507b4f838f9cce82b5f547b"
CONSUMER = "af36efbcd7d886776fd98a7e62266f42ddbc971490d86e3e117ae54effe8fc46"
OBSERVER = "0967326146f6fef4c16069128a0c9f1b58c32233cf12d2f0d047205778cd113c"
CLI = "0a8a14fdfb418b5917610a57fb1870aa77ff0053c38f00f8f2850dd8daf07af5"
ERROR = "ValueError: Strict same-allocation probe failed; main not launched"
WAIT_ERROR = "ValueError: external login observer wait deadline; no in-allocation CLI fallback"


def row(raw):
    jobs = raw.get("data", {}).get("successData", [])
    require(raw.get("code") == "success" and len(jobs) == 1 and str(jobs[0].get("jobId")) == JOB,
            "One original own-job native record is required")
    require(jobs[0].get("state") == "FAILED" and jobs[0].get("exitCode") == 10001 and jobs[0].get("jobExitCode") == 1,
            "Original004 must remain FAILED/nonzero; late sampling is not a RUNNING proof")
    return jobs[0]


def clean(step):
    value = step.get("owned_cleanup", {})
    return value.get("passed") is True and value.get("remaining_running") == []


def option(command, flag):
    require(isinstance(command, list) and command.count(flag) == 1 and command.index(flag) + 1 < len(command), "Ambiguous observer option: " + flag)
    return command[command.index(flag) + 1]


def revision(refs):
    require(set(refs) == {"parent_plan", "failed_execution", "failed_terminal", "failed_final", "compute_request",
                         "capture_execution", "late_native_raw", "root_observer_execution"}, "Complete original004/late-observer proof set required")
    data = {key: pinned(value) for key, value in refs.items()}
    parent = data["parent_plan"]
    names = {"%s-p%d-%s-001" % (phase, p, method) for phase in ("linear", "transient") for p in (128, 256) for method in ("ras", "hand", "centerline")}
    names |= {"linear-p%d-%s-%s" % (p, method, repeat) for p in (128, 256) for method in ("ras", "hand", "centerline") for repeat in ("002", "003")}
    names |= {"linear-p128-hand-004"} | {"linear-p256-%s-004" % method for method in ("ras", "hand", "centerline")}
    require(parent.get("kind") == "ns_exo_large_run_audit_plan" and parent.get("schema_version") == 1 and
            len(parent.get("runs", [])) == 28 and {r["id"] for r in parent["runs"]} == names and
            "centerline005_retry_revision" not in parent and parent.get("runtime_contract", {}).get("mode") == "require_performance",
            "Use the original28-row strict plan; do not replace existing retries or rows")
    prior = parent.get("p256_protocol_retry_revision", {})
    require(prior.get("kind") == "ns_exo_p256_pre_main_protocol_retry_plan_revision" and prior.get("passed") is True and
            parent.get("materialization", {}).get("actual_final_reader_ranks") == [128, 256], "Actual prior joint/retry materialization required")
    software = {key: prior["inputs"][key] for key in ("source_index", "publication")}
    index, publication = (pinned(software[k]) for k in ("source_index", "publication"))
    require(index.get("source_commit") == index.get("reviewed_change_commit") == SDK_SOURCE and index.get("runtime_consumer_sha256") == CONSUMER and
            publication.get("kind") == "ns_exo_final_solver_sdk_publication" and publication.get("passed") is True and
            publication.get("source_commit") == publication.get("reviewed_change_commit") == SDK_SOURCE and
            same(publication.get("source_index", {}), software["source_index"]), "SDK003 must remain unchanged and actually published")
    consumer = [r for r in index.get("files", []) if r.get("relative_path") == "experiments/ddconf/numerics/large_runtime_audit.py"]
    require(len(consumer) == 1 and consumer[0].get("sha256") == CONSUMER and publication.get("source_files_unchanged") is True and
            publication.get("original_sdk_and_failed_jobs_unchanged") is True, "Published SDK003 consumer/original-evidence preservation differs")
    checks = publication.get("executions", [])
    require(len(checks) == 7 and {x.get("name") for x in checks} == base.SDK_CHECKS | {"check-native-host-summary"} and
            all(x.get("passed") is True and x.get("returncode") == 0 for x in checks), "Original SDK003 publication qualification differs")
    old = next(r for r in parent["runs"] if r["id"] == OLD)
    require(old["expected"] == {"case": "fine1-red1-cache", "method": "centerline", "phase": "linear", "profile": "controlled",
                                "role": "formal", "ranks": 256, "threads_per_rank": 1}, "Only the reviewed CL/P256 linear retry is in scope")
    execution, final = data["failed_execution"], data["failed_final"]
    terminal, late = row(data["failed_terminal"]), row(data["late_native_raw"])
    require(execution.get("kind") == "ns_exo_final_solver_execution" and execution.get("passed") is False and
            execution.get("native_job_id") == JOB and execution.get("error") == ERROR and len(execution.get("commands", [])) == 1 and
            execution["commands"][0].get("passed") is False and not execution.get("main_launch") and
            not execution.get("numerical_and_original_evidence_acceptance"), "Original004 did not reach the main solver")
    hardware = pinned(execution["commands"][0]["log"])
    waiting = hardware.get("execution", {})
    require(hardware.get("kind") == "ns_exo_external_cpu_library_probe" and hardware.get("passed") is False and
            hardware.get("hardware_observed") is False and waiting.get("passed") is False and waiting.get("error") == WAIT_ERROR and
            hardware.get("cpu_class_status") == "incomplete" and clean(waiting) and waiting["owned_cleanup"].get("scope") == "no child started",
            "Only the actual pre-worker native response wait deadline is in scope")
    require(final.get("passed") is False and final.get("classification") == "missing_or_mismatched_original_evidence" and
            final.get("error") == "ValueError: Original execution/probe/main/controller-stage cleanup not successful", "Original finalize failure must remain")
    prep_fp = execution["preparation"]
    preparation = pinned(prep_fp)
    request = preparation.get("request", {})
    require(preparation.get("passed") is True and request.get("run_id") == request.get("plan_id") == OLD and
            request.get("ranks") == 256 and request.get("nodes") == 2 and request.get("method") == "centerline" and
            Path(old["directory"]) == Path(request["project"]) / "runs/ddconf" / request["campaign"] / OLD and
            preparation.get("cohort") and all(parent["expected_cohort"].get(k) == v for k, v in preparation["cohort"].items()),
            "Original failure belongs to another application/preparation")
    observed_request, capture, root = (data[k] for k in ("compute_request", "capture_execution", "root_observer_execution"))
    intent = observed_request.get("source_intent", {})
    intent_sha = hashlib.sha256(json.dumps(intent, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    require(observed_request.get("schema_version") == 2 and observed_request.get("kind") == "ns_exo_external_native_observation_request" and
            observed_request.get("scheduler_job_id") == JOB and observed_request.get("ranks") == 256 and observed_request.get("nodes") == 2 and
            observed_request.get("capture_mode") == "external_login_observer_v1" and re.fullmatch("[0-9a-f]{32}", str(observed_request.get("request_nonce", ""))) and
            type(observed_request.get("created_ns")) is int and observed_request["created_ns"] > 0 and observed_request.get("source_intent_sha256") == intent_sha and
            intent.get("native_wait_seconds") == 90 and intent.get("native_capture_mode") == "external_login_observer_v1" and
            intent.get("isolation_policy") == "native_exclusive_allocation_v1" and intent.get("scheduler_job_id") == JOB and
            intent.get("ranks") == 256 and intent.get("nodes") == 2,
            "Original typed compute request/90s policy/source intent differs")
    require(capture.get("schema_version") == 2 and capture.get("kind") == "ns_exo_native_allocation_query" and
            capture.get("capture_mode") == "external_login_observer_v1" and
            capture.get("passed") is True and capture.get("exit_code") == 0 and clean(capture) and
            same(capture.get("request", {}), refs["compute_request"]) and capture.get("request_nonce") == observed_request["request_nonce"] and
            capture.get("request_created_ns") == observed_request["created_ns"] and capture.get("source_intent_sha256") == intent_sha and
            capture.get("observer", {}).get("source", {}).get("sha256") == OBSERVER and capture["observer"]["source"].get("bytes") == 17188 and
            capture.get("observer", {}).get("cli", {}).get("sha256") == CLI and capture["observer"]["cli"].get("bytes") == 5805072 and
            same(capture["observer"]["cli"], observed_request.get("expected_observer_cli", {})) and
            capture["observer"].get("user") == parent["runtime_contract"]["expected_native_user"] and
            type(capture.get("started_ns")) is int and type(capture.get("finished_ns")) is int and
            0 < capture["started_ns"] <= capture["finished_ns"] and capture.get("timeout_seconds") == 12 and
            capture.get("command") == [capture["observer"]["cli"]["path"], "-ll", "-J", JOB],
            "Late successful native query must bind the same request/nonce and frozen SDK004 observer/CLI")
    require(Path(refs["capture_execution"]["path"]).parent == Path(refs["late_native_raw"]["path"]).parent == Path(refs["compute_request"]["path"]).parent and
            Path(refs["late_native_raw"]["path"]).name == "native.stdout", "The late raw query must be the original request-directory companion")
    root_log = pinned(root["log"])
    command = root.get("command", [])
    require(root.get("passed") is False and root.get("exit_code") == 2 and clean(root) and
            root_log.get("passed") is False and root_log.get("job_id") == JOB and
            root_log.get("error") == "ValueError: actual native job not RUNNING/exclusive" and
            isinstance(command, list) and len(command) >= 2 and
            command[1] == capture["observer"]["source"]["path"] and
            option(command, "--request") == refs["compute_request"]["path"] and option(command, "--expected-job-id") == JOB and
            option(command, "--ranks") == "256" and option(command, "--nodes") == "2" and
            option(command, "--cli") == capture["observer"]["cli"]["path"] and option(command, "--cli-sha256") == CLI and
            option(command, "--expected-project") == request["project"] and
            option(command, "--expected-app-commit") == parent["expected_cohort"]["source_commit"],
            "ROOT003 must retain its exact failed RUNNING eligibility check")
    result = copy.deepcopy(parent)
    retry = copy.deepcopy(old)
    directory = Path(old["directory"])
    retry.update(id=NEW, directory=str(directory.with_name(NEW)), plan_origin="explicit_pre_main_observer_wait_protocol_retry")
    retry["runtime_evidence"] = {"execution_path": str(directory.parent / "runtime-evidence" / NEW / "runtime-execution.json"), "status": "not_observed_by_protocol_revision"}
    result["runs"].append(retry)
    result["centerline005_retry_revision"] = {"schema_version": 1, "kind": "ns_exo_centerline005_observer_wait_retry_revision", "passed": True,
        "scope": "bounded metadata and append-only plan only; unchanged SDK003; no actual watcher/solver acceptance",
        "inputs": copy.deepcopy(refs), "unchanged_software": software, "failed_preparation": prep_fp,
        "linked_failure_logs": {"hardware": execution["commands"][0]["log"], "root_observer": root["log"]},
        "classification": "pre_main_external_observer_response_wait_expired_then_failed_native_sample",
        "original_attempt_id": OLD, "original_job_id": JOB, "original_native_state": terminal["state"], "late_query_native_state": late["state"],
        "original_main_attempted": False, "original_workers_started": False, "retry_attempt_id": NEW,
        "baseline_prerequisite_override": {"candidate_linear_id": NEW, "supersedes_candidate_linear_id": OLD,
            "replaces_success_requirement_for": ["transient-p256-centerline-001", "linear-p256-centerline-002", "linear-p256-centerline-003"],
            "candidate_currently_accepted": False, "requires_actual_strict_linear_pass_before_each_start": True,
            "original_failures_retained": True, "timing_repeat_ids_consumed": []},
        "pre_submit_observer_policy": {"declaration_only": True, "prepare_and_ROOT_review_required_first": True,
            "bounded_file_watcher_must_publish_READY_before_unique_submission": True,
            "ROOT_must_verify_actual_READY_source_paths_and_live_process": True, "waits_for_future_actual_SUB_and_request": True,
            "invokes_frozen_SDK004_observer_once": True, "compute_native_wait_seconds_unchanged": 90,
            "watcher_timeout_must_be_positive_explicit": True, "actual_readiness_observed_by_generator": False,
            "automatic_submission_retry_query_or_cancellation_allowed": False},
        "timestamps_diagnostic_only": {"request_created_ns_compute_host": observed_request["created_ns"], "query_started_ns_login_host": capture.get("started_ns"),
            "scope": "No zero cross-host clock-skew assumption is needed; query raw FAILED and compute wait error establish ineligibility."},
        "retry_PDE_passed": None, "retry_performance_qualified": False, "new_solver_executions": 0, "generator": fingerprint(__file__)}
    require(result["runs"][:28] == parent["runs"] and all(result[k] == v for k, v in parent.items() if k != "runs"), "An original plan field changed")
    for record in [*refs.values(), *software.values(), prep_fp, execution["commands"][0]["log"], root["log"]]:
        require(same(record, fingerprint(record["path"])), "Original metadata drift during revision")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    keys = ["parent-plan", "failed-execution", "failed-terminal", "failed-final", "compute-request", "capture-execution", "late-native-raw", "root-observer-execution"]
    for key in keys:
        parser.add_argument("--" + key, type=Path, required=True)
        parser.add_argument("--" + key + "-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        refs = {}
        for key in keys:
            name = key.replace("-", "_")
            record = fingerprint(getattr(args, name))
            require(record["sha256"] == getattr(args, name + "_sha256"), "Explicit SHA differs: " + key)
            refs[name] = record
        result = revision(refs)
        save(args.output, result)
        print(json.dumps({"output": str(args.output.resolve()), "planned_runs": len(result["runs"]), "metadata_revision_passed": True,
                          "solver_executions": 0, "actual_watcher_ready": False, "actual_retry_passed": None}))
        return 0
    except (ValueError, KeyError, TypeError, OSError) as error:
        print(json.dumps({"error": type(error).__name__ + ": " + str(error), "solver_executions": 0}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
