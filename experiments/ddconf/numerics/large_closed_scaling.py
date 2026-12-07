#!/usr/bin/env python3
"""Compare completed szcs executions across immutable revisions of a formal plan."""
import argparse
from collections import defaultdict
import itertools
import json
from pathlib import Path, PurePosixPath

import large_run_audit as audit
import large_scaling_summary as scaling
from large_scaling_summary import require


LAYOUTS = {128: [128], 256: [128, 128]}


def memory_observations(selected, resolve):
    inputs = {PurePosixPath(ref["path"]).name: ref for ref in selected["snapshot_before"]}
    result_ref, log_ref = inputs["result.json"], inputs["solve.log"]
    directory = PurePosixPath(selected["path"])
    require(all(PurePosixPath(ref["path"]).parent == directory for ref in (result_ref, log_ref)),
            "Memory records belong to another public execution")
    result = resolve.proof(result_ref)
    log = resolve.locate(log_ref["path"])
    require(audit.same_file(audit.fingerprint(log), log_ref), "Original solve log differs")
    records = audit.bench_records(log.read_text(encoding="utf-8"))["memory"]
    require(result["passed"] is True and result["records"]["memory"] == records,
            "Raw and collected process high-water records differ")
    ranks = selected["expected_execution"]["ranks"]
    stages = {}
    for stage in ("ready", "complete"):
        matches = [record for record in records if record["stage"] == stage]
        require(len(matches) == 1 and matches[0]["available"] == "1", "Missing all-rank high-water measurement")
        sample = {key: int(matches[0][key]) for key in ("min_rank_hwm_bytes", "max_rank_hwm_bytes", "sum_rank_hwm_bytes")}
        smallest, largest, total = sample["min_rank_hwm_bytes"], sample["max_rank_hwm_bytes"], sample["sum_rank_hwm_bytes"]
        require(0 < smallest <= largest and smallest*ranks <= total <= largest*ranks, "Inconsistent high-water reduction")
        stages[stage] = sample
    require(all(value <= stages["complete"][key] for key,value in stages["ready"].items()),
            "Cumulative process high-water usage decreased")
    return dict(stages=stages, original_result=result_ref, original_log=log_ref,
                scope="Process-lifetime RSS high-water marks at ready and complete. The sum combines individual maxima.")


def closed_execution(receipt, index, include_memory=False):
    """Resolve every input from its original descriptor. The receipt supplies addresses."""
    resolve = audit.Resolver([index] if index else [])
    refs = {name: receipt[name] for name in ("preparation", "native", "final")}
    prep = resolve.proof(refs["preparation"])
    native = resolve.proof(refs["native"])["data"]["successData"]
    final = resolve.proof(refs["final"])
    require(len(native) == 1 and native[0]["currentOperation"] == "EMPTY"
            and native[0]["state"] in ("SUCCEEDED", "FAILED", "CANCELLED", "CANCELED", "TIMEOUT", "TERMINATED"),
            "A terminal native observation is required")
    job = str(native[0]["jobId"])
    request = prep["request"]
    run_id = request["run_id"]
    control = PurePosixPath(refs["preparation"]["path"]).parent
    final_dir = PurePosixPath(refs["final"]["path"]).parent
    require(prep["passed"] is True and control.name == run_id, "Invalid prepared execution")
    plan_ref = request["files"]["final_plan"]
    plan = resolve.proof(plan_ref)
    contract = plan["runtime_contract"]
    layouts = dict(audit.scaling_layout(value) for value in plan["scaling_layouts"])
    require(plan["kind"] == "ns_exo_large_run_audit_plan" and contract["mode"] == "require_performance"
            and layouts == LAYOUTS and len(layouts) == len(plan["scaling_layouts"])
            and all(plan["expected_cohort"].get(k) == v for k, v in prep["cohort"].items()),
            "Expected a registered performance cohort and the P128/P256 layouts")
    declared = [entry for entry in plan["runs"] if entry["id"] == run_id]
    require(len(declared) == 1 and declared[0]["directory"] == prep["public_directory"], "Planned run differs")
    entry = declared[0]
    exp = entry["expected"]
    require(exp["role"] == "formal" and exp["phase"] in ("linear", "transient")
            and exp["ranks"] in LAYOUTS and all(exp[k] == request[k] for k in ("case", "phase", "ranks", "method")),
            "Unexpected scope, rank count or method")
    require(final["kind"] == "ns_exo_final_solver_final" and type(final["passed"]) is bool,
            "Expected an original solver final")
    record = dict(job=job, id=run_id, ranks=exp["ranks"], method=exp["method"], phase=exp["phase"],
                  native_state=native[0]["state"], native_exits=[native[0]["exitCode"], native[0]["jobExitCode"]],
                  accepted=final["passed"], classification=final["classification"], error=final.get("error"),
                  plan=plan_ref, **refs)
    identity = (plan["expected_cohort"], contract)
    if not final["passed"]:
        require(final["performance_qualified"] is False, "A rejected final is marked performance-qualified")
        require(final_dir.parent == control and final_dir.name.endswith("-" + job)
                and PurePosixPath(refs["native"]["path"]).parent == final_dir,
                "The rejected final and its terminal record do not identify the same prepared job")
        return identity, record, None, None

    require(native[0]["state"] == "SUCCEEDED" and record["native_exits"] == [0, 0]
            and final["performance_qualified"] is True and final["runtime_contract_passed"] is True
            and final["numerical_and_original_evidence_acceptance"] is True
            and final["preparation"] == refs["preparation"] and final["native_terminal"] == refs["native"],
            "The accepted final is missing its matching native or numerical proof")
    batch_ref = final["full_batch_snapshot"]
    batch = resolve.proof(batch_ref)
    require(batch["plan"] == plan_ref and batch["expected_cohort"] == identity[0]
            and batch["runtime_contract"] == contract and batch["plan_unchanged"] is True
            and batch["kind"] == "ns_exo_large_run_batch_audit" and batch["scaling_layouts"] == {str(k): v for k, v in layouts.items()}
            and len(batch["runs"]) == len(plan["runs"]) == batch["coverage"]["planned"], "Original batch differs")
    selected = final["selected_run"]
    require([r for r in batch["runs"] if r["plan_id"] == run_id] == [selected]
            and selected["expected_execution"] == exp and selected["path"] == entry["directory"]
            and selected["timing_qualified"] is True and str(selected["runtime_contract"]["scheduler_job_id"]) == job,
            "Original batch does not select this execution for timing")
    launch_refs = [ref for ref in selected["snapshot_before"]
                   if ref["path"] == str(PurePosixPath(selected["path"]) / "launch-evidence.json")]
    require(len(launch_refs) == 1, "Missing or duplicated original launcher record")
    launch = resolve.proof(launch_refs[0])
    seconds = launch["runtime_audit_seconds"]
    require(launch["passed"] is True and str(launch["scheduler"]["job_id"]) == job
            and launch["actual_ranks"] == exp["ranks"] and set(launch["hosts"]) == set(selected["runtime_contract"]["hosts"])
            and type(seconds) in (float, int) and 0 < seconds <= 10
            and selected["actual_launch"].get("runtime_audit_seconds", seconds) == seconds,
            "Launcher identity or observed affinity window differs")
    row = dict(selected, actual_launch=dict(selected["actual_launch"], runtime_audit_seconds=seconds))
    policy_seconds = scaling.observation_seconds(entry, row)
    expected_seconds = entry.get("runtime_observation_policy", {}).get("seconds", 2)
    require(policy_seconds == seconds == expected_seconds, "Declared window differs from the actual launcher")
    record.update(batch=batch_ref, launch=launch_refs[0], actual_observation_seconds=seconds)
    if include_memory:
        record["rank_memory"] = memory_observations(selected, resolve)
    key = (exp["case"], exp["profile"], exp["method"], exp["phase"], seconds)
    return identity, record, key, row


def summarize(runs, include_memory=False):
    require(bool(runs), "Supply at least one completed execution")
    cohort = None
    jobs, run_ids, records, groups = set(), set(), [], defaultdict(list)
    for receipt, index in runs:
        current, record, key, row = closed_execution(receipt, index, include_memory)
        require(cohort is None or current == cohort, "Different cohort or runtime contract")
        cohort = current
        require(record["job"] not in jobs and record["id"] not in run_ids, "Duplicate job or execution")
        jobs.add(record["job"])
        run_ids.add(record["id"])
        records.append(record)
        if row is not None:
            groups[key].append(row)
    summaries = []
    for key, rows in sorted(groups.items()):
        rows.sort(key=lambda row: row["plan_id"])
        pairs = [audit.compare_runs(left, right, LAYOUTS) for left, right in itertools.combinations(rows, 2)]
        observations = [scaling.observation(row) for row in rows]
        summaries.append(scaling.summarize_group(key, observations, scaling.comparison_map({"comparisons": pairs})))
    return dict(kind="ns_exo_closed_solver_scaling", schema_version=1, cohort=cohort[0],
                runtime_contract=cohort[1], closed_executions=len(records),
                fully_qualified_rows=sum(record["accepted"] for record in records),
                executions=sorted(records, key=lambda record: record["id"]), groups=summaries,
                scope="The input lists completed jobs. Each time uses the selected execution from its own final. "
                      "Window lengths come from original launcher records. Pairing uses the formal scaling design.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="append", nargs=2, required=True, metavar=("RECEIPT", "ARCHIVE_INDEX"),
                        help="Receipt with preparation/native/final descriptors, and its index or - for original files")
    parser.add_argument("--memory", action="store_true", help="Also verify all-rank ready/complete peak RSS in original solve logs")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = summarize([(audit.read(path), Path(index) if index != "-" else None) for path, index in args.run], args.memory)
    with args.output.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(result, out, indent=2, allow_nan=False)
        out.write("\n")
    print(json.dumps({k: result[k] for k in ("closed_executions", "fully_qualified_rows")}))


if __name__ == "__main__":
    main()
