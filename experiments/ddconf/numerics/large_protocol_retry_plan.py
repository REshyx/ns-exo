#!/usr/bin/env python3
"""Append the reviewed hand004 pre-main protocol retry; never execute a solver.

Only bounded metadata is read. The original materialization, runtime contract
and 24 rows are preserved. A successful revision accepts no future run.
"""
import argparse
import copy
import hashlib
import json
import math
from pathlib import Path
import re

LIMIT = 32 * 1024**2
OLD = "linear-p128-hand-001"
NEW = "linear-p128-hand-004"
JOB = "2187175"
ERROR = "ValueError: Complete actual runtime-affinity samples are required"
REVIEWED_SOURCE = "aa3588dd4627aa70c84f7e9432903d4e2e212a8d"
REVIEWED_CHANGE = "fdfd0375d8f67e1654758f0f6733161834d9750b"
REVIEWED_CONSUMER = "33187b6bcb0f68e69d81648c5a1a9069b9f8142481da82297049fdde26fa0854"
SDK_CHECKS = {"check-runtime-multiwindow", "check-final-solver-gate", "check-large-final-audit-plan",
              "check-sdk004-runtime-audit", "check-large-runtime-audit", "check-small-runtime-pilot"}


def require(value, message):
    if not value:
        raise ValueError(message)


def fingerprint(path):
    path = Path(path).resolve()
    require(path.is_file() and 0 < path.stat().st_size <= LIMIT, "Missing or oversized small metadata: " + str(path))
    with path.open("rb") as stream:
        data = stream.read(LIMIT + 1)
    require(len(data) <= LIMIT, "Metadata grew beyond its byte cap")
    return {"path": str(path), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def same(left, right):
    return all(left.get(k) == right.get(k) for k in ("bytes", "sha256"))


def read(path):
    fingerprint(path)
    def unique(pairs):
        value = {}
        for key, item in pairs:
            require(key not in value, "Duplicate JSON key: " + key)
            value[key] = item
        return value
    def real(value):
        result = float(value)
        require(math.isfinite(result), "Nonfinite JSON number")
        return result
    def invalid(value):
        raise ValueError("Nonfinite JSON constant: " + value)
    with Path(path).open("rb") as stream:
        data = stream.read(LIMIT + 1)
    require(len(data) <= LIMIT, "JSON grew beyond its byte cap")
    return json.loads(data, object_pairs_hook=unique, parse_float=real, parse_constant=invalid)


def pinned(record):
    require(isinstance(record, dict) and isinstance(record.get("path"), str) and Path(record["path"]).is_absolute() and
            type(record.get("bytes")) is int and 0 < record["bytes"] <= LIMIT and
            re.fullmatch(r"[0-9a-f]{64}", str(record.get("sha256", ""))), "Complete absolute small-proof descriptor required")
    require(same(record, fingerprint(record["path"])), "Small-proof identity differs: " + record["path"])
    return read(record["path"])


def revision(refs):
    """Pure metadata transformation; callers must save only to a fresh path."""
    require(set(refs) == {"parent_plan", "failed_execution", "failed_terminal", "failed_final", "source_index", "publication"},
            "Exactly the reviewed six metadata inputs are required")
    data = {key: pinned(record) for key, record in refs.items()}
    parent = data["parent_plan"]
    require(parent.get("schema_version") == 1 and parent.get("kind") == "ns_exo_large_run_audit_plan" and
            "protocol_retry_revision" not in parent, "Use the original, unrevised final solver plan")
    material = parent.get("materialization", {})
    require(material.get("passed") is True and material.get("kind") == "ns_exo_final_solver_audit_materialization" and
            material.get("actual_final_reader_ranks") == [128, 256], "Actual joint materialization is required")
    expected_ids = {"%s-p%d-%s-001" % (phase, p, method) for phase in ("linear", "transient")
                    for p in (128, 256) for method in ("ras", "hand", "centerline")}
    expected_ids |= {"linear-p%d-%s-%s" % (p, method, repeat) for p in (128, 256)
                     for method in ("ras", "hand", "centerline") for repeat in ("002", "003")}
    rows = parent.get("runs", [])
    require(len(rows) == 24 and {r["id"] for r in rows} == expected_ids, "Preserve exactly the original24 declared rows")
    old = next(row for row in rows if row["id"] == OLD)
    labels = old["expected"]
    require(labels == {"case": "fine1-red1-cache", "method": "hand", "phase": "linear", "profile": "controlled",
                       "role": "formal", "ranks": 128, "threads_per_rank": 1}, "The reviewed retry is hand/P128/controlled only")
    directory = Path(old["directory"])
    require(directory.is_absolute() and directory.name == OLD and parent.get("runtime_contract", {}).get("mode") == "require_performance",
            "Original run path and strict runtime contract are required")
    execution, terminal, final = (data[key] for key in ("failed_execution", "failed_terminal", "failed_final"))
    jobs = terminal.get("data", {}).get("successData", [])
    require(len(jobs) == 1 and str(jobs[0].get("jobId")) == JOB and jobs[0].get("state") == "FAILED" and
            jobs[0].get("exitCode") == 10001 and jobs[0].get("jobExitCode") == 1, "Original FAILED2187175 terminal must remain failed")
    require(execution.get("schema_version") == 1 and execution.get("kind") == "ns_exo_final_solver_execution" and
            execution.get("passed") is False and str(execution.get("native_job_id")) == JOB and execution.get("error") == ERROR and
            len(execution.get("commands", [])) == 1 and execution["commands"][0].get("passed") is True and
            not execution.get("main_launch") and not execution.get("numerical_and_original_evidence_acceptance"),
            "Only the actual hardware-only pre-main protocol failure is in scope")
    preparation_fp = execution.get("preparation")
    preparation = pinned(preparation_fp)
    request = preparation.get("request", {})
    require(preparation.get("passed") is True and request.get("run_id") == request.get("plan_id") == OLD and
            request.get("phase") == "linear" and request.get("method") == "hand" and request.get("ranks") == 128 and
            Path(request["project"]) / "runs/ddconf" / request["campaign"] / OLD == directory,
            "Failed execution must link the original same-P/method preparation")
    require(final.get("passed") is False and final.get("classification") == "missing_or_mismatched_original_evidence" and
            final.get("error") == "ValueError: Original execution/probe/main/controller-stage cleanup not successful",
            "Original fresh finalize must remain unsuccessful")
    index, publication = data["source_index"], data["publication"]
    require(index.get("schema_version") == publication.get("schema_version") == 1 and
            index.get("kind") == "ns_exo_final_solver_sdk_source_index" and
            publication.get("kind") == "ns_exo_final_solver_sdk_publication" and publication.get("passed") is True and
            all(item.get("source_commit") == REVIEWED_SOURCE and item.get("reviewed_change_commit") == REVIEWED_CHANGE
                for item in (index, publication)) and same(publication.get("source_index", {}), refs["source_index"]),
            "The explicit reviewed formal SDK002 publication is required")
    consumer = [r for r in index.get("files", []) if r.get("relative_path") == "experiments/ddconf/numerics/large_runtime_audit.py"]
    require(index.get("runtime_consumer_sha256") == REVIEWED_CONSUMER and len(consumer) == 1 and
            consumer[0].get("sha256") == REVIEWED_CONSUMER and publication.get("source_files_unchanged") is True and
            publication.get("original_sdk_and_failed_jobs_unchanged") is True, "Reviewed multi-window consumer identity differs")
    tests = publication.get("executions", [])
    require(len(tests) == len(SDK_CHECKS) and {r.get("name") for r in tests} == SDK_CHECKS and
            all(r.get("passed") is True and r.get("returncode") == 0 for r in tests), "Complete SDK002 publication checks are required")
    result = copy.deepcopy(parent)
    retry = copy.deepcopy(old)
    retry.update(id=NEW, directory=str(directory.with_name(NEW)), plan_origin="explicit_pre_main_protocol_retry")
    retry["runtime_evidence"] = {"execution_path": str(directory.parent / "runtime-evidence" / NEW / "runtime-execution.json"),
                                 "status": "not_observed_by_protocol_revision"}
    result["runs"].append(retry)
    result["protocol_retry_revision"] = {"schema_version": 1, "kind": "ns_exo_pre_main_protocol_retry_plan_revision",
        "passed": True, "scope": "small metadata and plan revision only; no payload revalidation, solver preparation or execution accepted",
        "inputs": copy.deepcopy(refs), "failed_preparation": preparation_fp, "failed_job_id": JOB,
        "preserved_original_rows": 24, "original_attempt_id": OLD, "retry_attempt_id": NEW,
        "original_native_state": "FAILED", "original_main_attempted": False, "original_PDE_passed": None,
        "retry_PDE_passed": None, "retry_performance_qualified": False, "new_solver_executions": 0,
        "baseline_prerequisite": {"candidate_linear_id": NEW, "replaces_success_requirement_for":
            ["transient-p128-hand-001", "linear-p128-hand-002", "linear-p128-hand-003"],
            "requires_actual_strict_linear_pass_before_each_start": True, "candidate_currently_accepted": False,
            "timing_repeat_ids_consumed": [], "original_failure_retained": True},
        "generator": fingerprint(__file__),
        "limitations": ["004 is an explicit protocol retry, not a timing repeat or a replacement for the original failed row.",
            "ROOT must re-audit004 actual strict numeric/runtime/native acceptance before transient001 or repeat002/003.",
            "The controller does not automatically enforce the repeat prerequisite; this metadata grants no submission permission."]}
    require(result["runs"][:24] == parent["runs"] and all(result[k] == v for k, v in parent.items() if k != "runs"),
            "Original plan structure changed")
    for record in [*refs.values(), preparation_fp]:
        require(same(record, fingerprint(record["path"])), "Metadata changed while revising")
    return result


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("parent-plan", "failed-execution", "failed-terminal", "failed-final", "source-index", "publication"):
        parser.add_argument("--" + key, type=Path, required=True)
        parser.add_argument("--" + key + "-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        refs = {}
        for key in ("parent_plan", "failed_execution", "failed_terminal", "failed_final", "source_index", "publication"):
            record = fingerprint(getattr(args, key))
            require(record["sha256"] == getattr(args, key + "_sha256"), "Explicit SHA256 differs: " + key)
            refs[key] = record
        result = revision(refs)
        save(args.output, result)
        print(json.dumps({"output": str(args.output.resolve()), "planned_runs": len(result["runs"]),
                          "metadata_revision_passed": True, "solver_executions": 0, "actual_retry_passed": None}))
        return 0
    except (ValueError, KeyError, OSError, TypeError) as error:
        print(json.dumps({"error": type(error).__name__ + ": " + str(error), "solver_executions": 0}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
