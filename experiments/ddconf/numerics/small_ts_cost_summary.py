#!/usr/bin/env python3
"""Read the six existing controlled TS runs; do not launch or alter a solver."""

import argparse
import hashlib
import json
import math
import pathlib
import re

from large_run_audit import bench_records


APP_COMMIT = "551559f4c0081bad3c69f0ac9b3a7b8e1dd6aade"
APP_BINARY = "df6b27f7426718b447794a7ffef25f65bd970e7e8c45fdbfeeb73bfe8235f8ce"
SOURCE_FILES = {
    "src/fem/centerline_pc.cxx": "a5b9f6c38df2f6462eec8ed689d913564a113e28032c15c81e108ce6fa91532c",
    "src/fem/ns_exo_overlap_test.cxx": "9761085c96fca198570cab585da2eef75d57bf53fe558f8c2adf0962c84551a8",
    "cases/boundary/y30/outlets.csv": "690bb2941b40c370fa62f60b6060028a19545e2d3c1acdebb44f0c8b73e948f9",
}
EVENTS = (
    "MatILUFactorSym", "MatLUFactorSym", "MatLUFactorNum",
    "MatPtAPSymbolic", "MatPtAPNumeric", "KSPSetUp", "KSPSolve",
    "PCSetUp", "PCSetUpOnBlocks", "PCApply", "PCApplyOnBlocks",
)


def fingerprint(path):
    path = pathlib.Path(path).resolve()
    data = path.read_bytes()
    return {"path": str(path), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def number(value):
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError("Expected a finite nonnegative observation")
    return value


def one(records, key):
    rows = records.get(key, [])
    if len(rows) != 1:
        raise ValueError("Expected one BENCH " + key)
    return rows[0]


def event_records(text):
    found = {}
    for line in text.splitlines():
        fields = line.split()
        if fields and fields[0] in EVENTS:
            if fields[0] in found:
                raise ValueError("Multiple stages/events outside this bounded summary")
            found[fields[0]] = {
                "count_max": int(fields[1]), "count_max_min_ratio": number(fields[2]),
                "wall_seconds_max": number(fields[3]), "wall_max_min_ratio": number(fields[4]),
                "raw_line": line,
            }
    return found


def summarize(archive, source_root):
    gate_path = archive / "run/transient-gate.json"
    gate = json.loads(gate_path.read_text(encoding="utf-8"))
    if gate.get("passed") is not True:
        raise ValueError("The original independent small TS gate did not pass")
    source = {name: fingerprint(source_root / name) for name in SOURCE_FILES}
    for name, sha in SOURCE_FILES.items():
        if source[name]["sha256"] != sha:
            raise ValueError("Source review scope changed: " + name)
    rows = []
    for storage in ("exodus", "cache"):
        for method in ("ras", "hand", "centerline"):
            run_id = storage + "-" + method + "-steps3"
            folder = archive / "solvers" / run_id
            run = json.loads((folder / "run.json").read_text(encoding="utf-8"))
            result = json.loads((folder / "result.json").read_text(encoding="utf-8"))
            text = (folder / "solve.log").read_text(encoding="utf-8")
            records = bench_records(text)
            linear, coarse = records.get("linear", []), records.get("coarse_factor", [])
            final, mesh, asm = one(records, "transient"), one(records, "mesh"), one(records, "asm")
            if run["source"]["commit"] != APP_COMMIT or run["executable"]["sha256"] != APP_BINARY:
                raise ValueError("Changed app identity: " + run_id)
            if result.get("passed") is not True or run.get("status") != "passed":
                raise ValueError("Original controlled run did not pass: " + run_id)
            if len(linear) != 8 or any(x["passed"] != "1" for x in linear):
                raise ValueError("Changed linear observations: " + run_id)
            if (int(final["accepted"]), int(final["rejected"]), int(final["newton_iterations"])) != (3, 0, 8):
                raise ValueError("Changed TS protocol: " + run_id)
            composition = sorted({x["composition"] for x in linear})
            expected = ["none"] if method == "ras" else ["multiplicative"]
            if composition != expected:
                raise ValueError("Unexpected actual composition")
            updates = re.findall(r"^centerline: updating.*$", text, re.MULTILINE)
            transfer = records.get("transfer", [])
            rows.append({
                "run_id": run_id, "storage": storage, "method": method,
                "original_numerical_gate_passed": True,
                "evidence": {name: fingerprint(folder / name) for name in
                             ("run.json", "result.json", "solve.log", "petsc.log", "options.txt", "launch-evidence.json")},
                "runtime_identity_sha256": run["runtime_identity"]["fingerprint_sha256"],
                "actual_libpetsc": run["dependencies"]["actual_libpetsc"],
                "mesh": mesh, "asm": asm,
                "coarse_dimension": int(transfer[0]["coarse_dofs"]) if transfer else 0,
                "ready_seconds": number(one(records, "ready")["setup_s"]),
                "transfer": transfer,
                "linear_window_count": len(linear),
                "linear_window_sum_seconds": sum(number(x["wall_s"]) for x in linear),
                "actual_composition": composition[0],
                "coarse_factor_window_count": len(coarse),
                "coarse_factor_window_seconds": [number(x["wall_s"]) for x in coarse],
                "coarse_factor_window_sum_seconds": sum(number(x["wall_s"]) for x in coarse),
                "smoothers_record_count": len(records.get("smoothers", [])),
                "asm_record_count": len(records.get("asm", [])),
                "ijacobian_begin_count": text.count("IJacobian begin"),
                "outer_snes_reason_line_count": len(re.findall(r"^.*Nonlinear solve.*$", text, re.MULTILINE)),
                "centerline_reassembly_message_count": len(updates),
                "centerline_reassembly_messages": updates,
                "transient": final,
                "petsc_events": event_records((folder / "petsc.log").read_text(encoding="utf-8")),
            })
    return {
        "schema_version": 1, "kind": "ns_exo_small_ts_cost_observations",
        "scope": "six_existing_controlled_y30_transients_and_source_review",
        "observations_complete": True, "new_solver_executions": 0,
        "parent_job_id": "2183685", "parent_gate": fingerprint(gate_path),
        "archive_index": fingerprint(archive / "hash-index.json"),
        "app_commit": APP_COMMIT, "binary_sha256": APP_BINARY,
        "reviewed_source_files": source,
        "summary_script": fingerprint(pathlib.Path(__file__)),
        "timing_contract": {
            "bench_wall_times_are_printing_rank_times_not_explicit_mpi_max": True,
            "ready_contains_transfer": True,
            "transient_contains_linear_and_coarse_setup": True,
            "linear_window_is_not_uniform_pure_iteration_cost": True,
            "event_counts_are_max_per_rank_not_global_factor_totals": True,
            "overlapping_windows_must_not_be_added": True,
        },
        "limitations": [
            "No new run or numerical gate: original run acceptance is retained.",
            "One small run per storage/method; no causal or performance advantage inference.",
            "PETSc events aggregate objects and nested work; timing maxima can occur on different ranks.",
            "No per-object factor counters or complete coarse-construction timer were present.",
            "Hand has 670 coarse DOFs, physical 1D graph has 154; RAS has one local apply, multiplicative two.",
            "Across storage formats, fine layout/ASM observations differ; final scalar norms do not prove field equality.",
        ],
        "runs": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-root", required=True, type=pathlib.Path)
    parser.add_argument("--source-root", type=pathlib.Path, default=pathlib.Path(__file__).resolve().parents[3])
    parser.add_argument("--output", required=True, type=pathlib.Path)
    args = parser.parse_args()
    result = summarize(args.archive_root.resolve(), args.source_root.resolve())
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    print(json.dumps({"observations_complete": True, "runs": len(result["runs"]), "output": str(args.output.resolve())}))


if __name__ == "__main__":
    main()
