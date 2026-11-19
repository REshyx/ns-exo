#!/usr/bin/env python3
"""Produce a CSV comparison from the BENCH records in a single suite."""

import argparse
import csv
import math
from pathlib import Path
import sys


METHODS = {"asm", "hand", "centerline", "parmmg"}


def read_run(path):
    records = {}
    with path.open(encoding="utf-8", errors="replace") as log:
        for line in log:
            if not line.startswith("BENCH "):
                continue
            _, kind, *fields = line.split()
            if kind != "command":
                records.setdefault(kind, []).append(dict(
                    field.split("=", 1) for field in fields if "=" in field
                ))
    return records


def last(records, kind):
    return records.get(kind, [{}])[-1]


def report(records, composition=None):
    meta = dict(last(records, "run"))
    mesh = last(records, "mesh")
    times = last(records, "mesh_time")
    system = last(records, "system")
    solves = records.get("linear", [])
    frozen = records.get("frozen", [])
    if composition:
        meta["composition"] = composition
        solves = [solve for solve in solves if solve.get("composition") == composition]
        frozen = [solve for solve in frozen if solve.get("composition") == composition]
    first = solves[0] if solves else {}
    transient = last(records, "transient")
    process_exit = last(records, "exit").get("code", "")
    exit_code = process_exit
    if composition and solves and frozen:
        exit_code = "0" if solves[-1].get("passed") == "1" else "2"
    completed_phase = (
        "ready" in records
        and (meta.get("phase") != "linear" or bool(solves))
        and (meta.get("phase") != "transient" or bool(transient))
    )
    status = (
        "completed" if exit_code == "0" and completed_phase
        else "failed" if exit_code and exit_code != "0"
        else "incomplete"
    )
    return {
        **meta,
        "applied_composition": first.get("composition", "none" if meta.get("method") == "asm" else meta.get("composition", "additive")),
        "status": status,
        "exit": exit_code,
        "process_exit": process_exit,
        "fine_cells": mesh.get("fine_cells"),
        "fine_dofs": mesh.get("fine_dofs"),
        "fine_layout": mesh.get("fine_layout"),
        "asm_signature": last(records, "asm").get("signature"),
        "asm_subdomains": last(records, "asm").get("subdomains"),
        "coarse_cells": mesh.get("coarse_cells"),
        "coarse_dofs": last(records, "transfer").get(
            "coarse_dofs", "0" if meta.get("method") == "asm"
            else mesh.get("coarse_dofs", "") if meta.get("method") in {"hand", "parmmg"} else ""
        ),
        "transfer_uncorrected_fine_rows": last(records, "transfer").get("uncorrected_fine_rows"),
        "fine_load_partition_s": times.get("fine_load_partition_s"),
        "coarse_generate_load_s": times.get("coarse_generate_load_s"),
        "overlap_wrap_s": times.get("overlap_wrap_s"),
        "transfer_s": last(records, "transfer").get("wall_s"),
        "setup_s": last(records, "ready").get("setup_s"),
        "system_t": system.get("t"),
        "system_shift": system.get("shift"),
        "system_rhs_norm": system.get("rhs_norm"),
        "system_jacobian_probe_norm": system.get("jacobian_probe_norm"),
        "assembly_s": system.get("assembly_s"),
        "ksp_solves": len(solves) if solves else "",
        "failed_ksp_solves": sum(s["passed"] != "1" for s in solves) if solves else "",
        "ksp_iterations": sum(int(s["iterations"]) for s in solves) if solves else "",
        "ksp_wall_s": sum(float(s["wall_s"]) for s in solves) if solves else "",
        "frozen_wall_s": frozen[-1].get("wall_s") if frozen else "",
        "shared_pc_setup_s": last(records, "shared_pc_setup").get("wall_s"),
        "first_ksp_reason": first.get("reason"),
        "first_estimated_residual": first.get("estimated_residual"),
        "first_true_residual": first.get("true_residual"),
        "first_true_relative": first.get("true_relative"),
        "last_true_relative": solves[-1].get("true_relative") if solves else "",
        "coarse_factor_s": sum(float(s["wall_s"]) for s in records["coarse_factor"]) if "coarse_factor" in records else "",
        "ts_reason": transient.get("reason"),
        "accepted_steps": transient.get("accepted"),
        "rejected_steps": transient.get("rejected"),
        "newton_iterations": transient.get("newton_iterations"),
        "final_time": transient.get("time"),
        "solution_norm": transient.get("solution_norm"),
        "transient_wall_s": transient.get("wall_s"),
        "process_wall_s": last(records, "process").get("wall_s"),
    }


def comparable(row, reference):
    keys = ("phase", "ranks", "host", "fine_cells", "fine_dofs", "fine_layout", "coarse_weight", "shared_sha256")
    if any(not row.get(key) or not reference.get(key) for key in keys):
        return "unknown"
    if any(row[key] != reference[key] for key in keys):
        return "no"
    if row.get("composition", "additive") != reference.get("composition", "additive"):
        return "no"
    if row["phase"] in ("linear", "transient"):
        if not row.get("asm_signature") or not reference.get("asm_signature"):
            return "unknown"
        if row["asm_signature"] != reference["asm_signature"]:
            return "no"
    if row["phase"] == "linear":
        keys = ("system_t", "system_shift", "system_rhs_norm", "system_jacobian_probe_norm")
        if any(not row.get(key) or not reference.get(key) for key in keys):
            return "unknown"
        if any(not math.isclose(float(row[key]), float(reference[key]), rel_tol=1e-10, abs_tol=1e-13) for key in keys):
            return "no"
    return "yes"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--require-four", action="store_true", help="check the suite has four comparable methods")
    parser.add_argument("logs", type=Path, nargs="+")
    args = parser.parse_args()
    rows = []
    for path in args.logs:
        records = read_run(path)
        if last(records, "run").get("composition") == "compare":
            rows.extend(report(records, mode) for mode in ("additive", "multiplicative"))
        else:
            rows.append(report(records))
    reference = next((row for row in rows if row.get("method") == "asm"), rows[0])
    for row in rows:
        row["comparable_to_asm"] = comparable(row, reference) if reference.get("method") == "asm" else "unknown"
    columns = list(dict.fromkeys(key for row in rows for key in row))
    writer = csv.DictWriter(sys.stdout, fieldnames=columns)
    writer.writeheader()
    writer.writerows(rows)
    if args.require_four and (
        len(rows) != 4 or {row.get("method") for row in rows} != METHODS
        or any(row["comparable_to_asm"] != "yes" for row in rows)
    ):
        print("The four runs are missing or their recorded configurations/systems do not match.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
