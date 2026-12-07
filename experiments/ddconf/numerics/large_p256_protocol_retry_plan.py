#!/usr/bin/env python3
"""Append three explicit P256 host-encoding protocol retries to the25-row plan.

Small metadata only. New SDK source identities are explicit reviewed inputs;
neither publication nor a revised plan accepts an actual future solver.
"""
import argparse
import copy
import importlib.util
from pathlib import Path
import re
import json

spec = importlib.util.spec_from_file_location("hand_protocol_retry_util", Path(__file__).with_name("large_protocol_retry_plan.py"))
base = importlib.util.module_from_spec(spec)
spec.loader.exec_module(base)
require, pinned, same, fingerprint, save = base.require, base.pinned, base.same, base.fingerprint, base.save
METHODS = ("ras", "centerline", "hand")
ERROR = "ValueError: Native exclusive actual hosts differ"


def revision(refs, reviewed):
    required = {"parent_plan", "source_index", "publication"} | {
        method + "_failed_" + kind for method in METHODS for kind in ("execution", "terminal", "final")}
    require(set(refs) == required, "All three original failed executions/native terminals/finalizes and software pins are required")
    require(set(reviewed) == {"source_commit", "reviewed_change_commit", "runtime_consumer_sha256", "required_publication_checks"},
            "Explicit reviewed SDK source/change/consumer and publication-check identities are required")
    for key, width in (("source_commit", 40), ("reviewed_change_commit", 40), ("runtime_consumer_sha256", 64)):
        require(re.fullmatch("[0-9a-f]{%d}" % width, str(reviewed.get(key, ""))) and set(reviewed[key]) != {"0"}, "Invalid reviewed source identity: " + key)
    require(reviewed["source_commit"] != base.REVIEWED_SOURCE and reviewed["runtime_consumer_sha256"] != base.REVIEWED_CONSUMER,
            "The old SDK002 host parser cannot qualify its own protocol retry")
    extra_checks = reviewed["required_publication_checks"]
    require(isinstance(extra_checks, list) and extra_checks and all(isinstance(x, str) and x for x in extra_checks) and
            len(set(extra_checks)) == len(extra_checks) and not set(extra_checks) & base.SDK_CHECKS,
            "Explicit distinct new host-parser publication checks are required")
    data = {key: pinned(record) for key, record in refs.items()}
    parent = data["parent_plan"]
    require(parent.get("schema_version") == 1 and parent.get("kind") == "ns_exo_large_run_audit_plan" and
            "p256_protocol_retry_revision" not in parent, "Use the original25-row hand004 revision, not an already revised plan")
    old_revision = parent.get("protocol_retry_revision", {})
    require(old_revision.get("kind") == "ns_exo_pre_main_protocol_retry_plan_revision" and old_revision.get("passed") is True and
            old_revision.get("retry_attempt_id") == "linear-p128-hand-004" and old_revision.get("original_native_state") == "FAILED",
            "Preserve the already-reviewed hand128004 revision")
    material = parent.get("materialization", {})
    require(material.get("kind") == "ns_exo_final_solver_audit_materialization" and material.get("passed") is True and
            material.get("actual_final_reader_ranks") == [128, 256], "Actual joint materialization is required")
    rows = parent.get("runs", [])
    names = {"%s-p%d-%s-001" % (phase, p, method) for phase in ("linear", "transient") for p in (128, 256) for method in METHODS}
    names |= {"linear-p%d-%s-%s" % (p, method, repeat) for p in (128, 256) for method in METHODS for repeat in ("002", "003")}
    names.add("linear-p128-hand-004")
    require(len(rows) == 25 and {r["id"] for r in rows} == names and parent.get("runtime_contract", {}).get("mode") == "require_performance",
            "Exactly the25 original rows and strict runtime contract must be retained")
    index, publication = data["source_index"], data["publication"]
    require(index.get("schema_version") == publication.get("schema_version") == 1 and
            index.get("kind") == "ns_exo_final_solver_sdk_source_index" and publication.get("kind") == "ns_exo_final_solver_sdk_publication" and
            publication.get("passed") is True and same(publication.get("source_index", {}), refs["source_index"]) and
            all(item.get(key) == reviewed[key] for item in (index, publication) for key in ("source_commit", "reviewed_change_commit")),
            "Explicit new reviewed SDK publication/source identity differs")
    consumer = [r for r in index.get("files", []) if r.get("relative_path") == "experiments/ddconf/numerics/large_runtime_audit.py"]
    require(index.get("runtime_consumer_sha256") == reviewed["runtime_consumer_sha256"] and len(consumer) == 1 and
            consumer[0].get("sha256") == reviewed["runtime_consumer_sha256"] and
            publication.get("source_files_unchanged") is True and publication.get("original_sdk_and_failed_jobs_unchanged") is True,
            "Reviewed new consumer or preserved original evidence differs")
    checks = publication.get("executions", [])
    require(checks and len({r.get("name") for r in checks}) == len(checks) and
            base.SDK_CHECKS | set(extra_checks) <= {r.get("name") for r in checks} and
            all(r.get("passed") is True and r.get("returncode") == 0 for r in checks), "New parser and all prior SDK publication checks must pass")
    result = copy.deepcopy(parent)
    failures, prerequisites, preparations, jobs = [], {}, {}, set()
    for method in METHODS:
        old_id, new_id = "linear-p256-%s-001" % method, "linear-p256-%s-004" % method
        old = next(r for r in rows if r["id"] == old_id)
        labels = {"case": "fine1-red1-cache", "method": method, "phase": "linear", "profile": "controlled",
                  "role": "formal", "ranks": 256, "threads_per_rank": 1}
        require(old.get("expected") == labels, "Original P256/method labels differ")
        execution, terminal, final = (data[method + "_failed_" + key] for key in ("execution", "terminal", "final"))
        job = execution.get("native_job_id")
        require(isinstance(job, str) and job.isdigit() and job not in jobs, "Each failed method must retain its distinct actual own job")
        jobs.add(job)
        actual = terminal.get("data", {}).get("successData", [])
        require(terminal.get("code") == "success" and len(actual) == 1 and str(actual[0].get("jobId")) == job and
                actual[0].get("state") == "FAILED" and all(type(actual[0].get(k)) is int and actual[0][k] != 0
                                                          for k in ("exitCode", "jobExitCode")), "Original native FAILED/nonzero status is required")
        require(execution.get("schema_version") == 1 and execution.get("kind") == "ns_exo_final_solver_execution" and
                execution.get("passed") is False and execution.get("error") == ERROR and len(execution.get("commands", [])) == 1 and
                execution["commands"][0].get("passed") is True and not execution.get("main_launch") and
                not execution.get("numerical_and_original_evidence_acceptance"), "Only the actual hardware-only host-encoding protocol failure is in scope")
        prep_fp = execution.get("preparation")
        preparation = pinned(prep_fp)
        preparations[method] = prep_fp
        request = preparation.get("request", {})
        directory = Path(old["directory"])
        cohort = preparation.get("cohort", {})
        require(preparation.get("passed") is True and cohort and all(parent["expected_cohort"].get(k) == v for k, v in cohort.items()) and
                request.get("run_id") == request.get("plan_id") == old_id and request.get("method") == method and request.get("ranks") == 256 and
                request.get("phase") == "linear" and request.get("profile_name") == "controlled" and request.get("role") == "formal" and
                request.get("composition") == "multiplicative" and request.get("coarse_weight") == 1 and
                request.get("files", {}).get("manifest", {}).get("sha256") == parent["expected_cohort"]["manifest_sha256"] and
                request.get("files", {}).get("admission", {}).get("sha256") == parent["expected_cohort"]["final_admission_sha256"] and
                directory.is_absolute() and directory == Path(request["project"]) / "runs/ddconf" / request["campaign"] / old_id,
                "Original failure must link its own same-P/method/common-input preparation")
        require(final.get("passed") is False and final.get("classification") == "missing_or_mismatched_original_evidence" and
                final.get("error") == "ValueError: Original execution/probe/main/controller-stage cleanup not successful",
                "Original failed finalize must remain unsuccessful")
        retry = copy.deepcopy(old)
        retry.update(id=new_id, directory=str(directory.with_name(new_id)), plan_origin="explicit_pre_main_host_encoding_protocol_retry")
        retry["runtime_evidence"] = {"execution_path": str(directory.parent / "runtime-evidence" / new_id / "runtime-execution.json"),
                                     "status": "not_observed_by_protocol_revision"}
        result["runs"].append(retry)
        failures.append({"method": method, "original_attempt_id": old_id, "failed_job_id": job, "original_native_state": "FAILED",
                         "original_main_attempted": False, "original_PDE_passed": None, "retry_attempt_id": new_id,
                         "retry_PDE_passed": None, "retry_performance_qualified": False})
        prerequisites[method] = {"candidate_linear_id": new_id, "replaces_success_requirement_for":
            ["transient-p256-%s-001" % method, "linear-p256-%s-002" % method, "linear-p256-%s-003" % method],
            "requires_actual_strict_linear_pass_before_each_start": True, "candidate_currently_accepted": False,
            "timing_repeat_ids_consumed": [], "original_failure_retained": True}
    result["p256_protocol_retry_revision"] = {"schema_version": 1, "kind": "ns_exo_p256_pre_main_protocol_retry_plan_revision",
        "passed": True, "scope": "bounded metadata and append-only plan revision; no new payload, preparation, runtime or PDE acceptance",
        "inputs": copy.deepcopy(refs), "failed_preparations": preparations, "reviewed_software": copy.deepcopy(reviewed),
        "preserved_original_rows": 25, "appended_rows": 3, "original_failures": failures, "baseline_prerequisites": prerequisites,
        "new_solver_executions": 0, "generator": fingerprint(__file__),
        "limitations": ["All three original001 failures remain;004 retries consume no002/003 timing-repeat IDs.",
            "Each method's004 needs its own actual strict linear audit before its transient001 or timing repeats.",
            "Publication/plan metadata do not grant submission permission or certify any future execution."]}
    require(result["runs"][:25] == parent["runs"] and all(result[k] == v for k, v in parent.items() if k != "runs"), "An original plan field changed")
    for record in [*refs.values(), *preparations.values()]:
        require(same(record, fingerprint(record["path"])), "Metadata drift during revision")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    keys = ["parent-plan", "source-index", "publication"] + [m + "-failed-" + k for m in METHODS for k in ("execution", "terminal", "final")]
    for key in keys:
        parser.add_argument("--" + key, type=Path, required=True)
        parser.add_argument("--" + key + "-sha256", required=True)
    parser.add_argument("--reviewed-source-commit", required=True)
    parser.add_argument("--reviewed-change-commit", required=True)
    parser.add_argument("--reviewed-consumer-sha256", required=True)
    parser.add_argument("--required-publication-check", action="append", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        refs = {}
        for key in keys:
            name = key.replace("-", "_")
            record = fingerprint(getattr(args, name))
            require(record["sha256"] == getattr(args, name + "_sha256"), "Explicit SHA differs: " + key)
            refs[name] = record
        reviewed = {"source_commit": args.reviewed_source_commit, "reviewed_change_commit": args.reviewed_change_commit,
                    "runtime_consumer_sha256": args.reviewed_consumer_sha256, "required_publication_checks": args.required_publication_check}
        result = revision(refs, reviewed)
        save(args.output, result)
        print(json.dumps({"output": str(args.output.resolve()), "planned_runs": len(result["runs"]), "solver_executions": 0,
                          "metadata_revision_passed": True, "actual_retry_passed": None}))
        return 0
    except (ValueError, KeyError, TypeError, OSError) as error:
        print(json.dumps({"error": type(error).__name__ + ": " + str(error), "solver_executions": 0}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
