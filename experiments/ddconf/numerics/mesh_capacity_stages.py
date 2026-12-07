#!/usr/bin/env python3
"""Recover directly timed mesh construction stages from a completed capacity run."""

import argparse
import hashlib
import json
import math
from pathlib import Path

from large_run_audit import bench_records
from large_scaling_summary import load_json, require


def summarize(final_path, execution_path, preparation_path, log_path):
    final, final_id = load_json(final_path)
    require(final["passed"] and final["capacity_gate_passed"] and final["native_status"] == "SUCCEEDED",
            "A successful native capacity final is required")
    require(all(final[key] is None for key in ("large_pde_success", "linear_success", "transient_success")),
            "Expected a mesh-only run")
    execution, _ = load_json(execution_path, final["execution"])
    prep, _ = load_json(preparation_path, final["preparation"])
    require(execution["passed"] and execution["preparation"] == final["preparation"]
            and execution["actual_capacity"] == final["actual_capacity"], "Capacity result differs from execution")
    log = Path(log_path).read_bytes()
    log_ref = execution["public_run"]["proofs"]["solve.log"]
    require(len(log) == log_ref["bytes"] and hashlib.sha256(log).hexdigest() == log_ref["sha256"],
            "Original solve log fingerprint differs")
    records = bench_records(log.decode("utf-8"))
    capacity = final["actual_capacity"]
    require(records["construction_stage"] == capacity["construction_stages"]
            and records["ready"] == [capacity["ready_record"]] and records["mesh"] == [capacity["mesh_record"]],
            "Original construction, mesh or ready record differs")
    ready = float(capacity["ready_record"]["setup_s"])
    require(math.isfinite(ready) and ready > 0, "Invalid setup time")
    memory = {item["stage"]: item for item in records["memory"]}
    stages = []
    for item in records["construction_stage"]:
        seconds = float(item["wall_s"])
        low = float(item["min_rank_wall_s"])
        high = float(item["max_rank_wall_s"])
        require(item["clock"] == "rank_elapsed_no_barrier" and math.isfinite(high)
                and 0 <= low <= high == seconds, "Invalid rank elapsed time")
        hwm = memory[item["memory_stage"]]
        require(hwm in capacity["memory_stages"] and hwm["available"] == "1",
                "Missing observed process memory at construction stage")
        stages.append({"stage": item["stage"], "scope": item["scope"], "level": int(item["level"]),
                       "parent": item["parent"], "min_rank_seconds": low, "max_rank_seconds": high,
                       "fraction_of_ready_time": seconds / ready,
                       "max_rank_hwm_bytes": int(hwm["max_rank_hwm_bytes"])})
    request = prep["request"]
    require(sum(execution["allocation_host_shape"].values()) == request["ranks"], "Allocation size differs")
    return {"job": str(execution["native_job_id"]), "ranks": request["ranks"], "hosts": execution["allocation_host_shape"],
            "source_commit": prep["cohort"]["source_commit"], "binary_sha256": prep["cohort"]["binary_sha256"],
            "fine_tetrahedra": capacity["fine_cells"], "free_dofs": capacity["free_dofs"],
            "ready_seconds": ready, "max_rank_hwm_bytes_at_completion": capacity["complete_hwm"]["max_rank_hwm_bytes"],
            "stages": stages, "final": {key: final_id[key] for key in ("bytes", "sha256")},
            "execution": final["execution"], "preparation": final["preparation"], "log": log_ref}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", action="append", required=True, nargs=4, type=Path,
                        metavar=("FINAL", "EXECUTION", "PREPARATION", "SOLVE_LOG"))
    parser.add_argument("--output", type=Path, help="New JSON file, defaults to stdout")
    args = parser.parse_args()
    runs = [summarize(*paths) for paths in args.run]
    require(len({run["final"]["sha256"] for run in runs}) == len(runs), "Duplicate final")
    result = {"kind": "ns_exo_observed_mesh_construction_stages", "schema_version": 1,
              "scope": "Observed time and process high-water marks during mesh-only construction. "
                       "Nested overlap stages are included in the parent window. "
                       "Each row retains its run and source identity.",
              "runs": runs}
    raw = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(raw)
    else:
        print(raw, end="")


if __name__ == "__main__":
    main()
