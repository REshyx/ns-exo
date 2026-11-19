#!/usr/bin/env python3
"""Compare a replay with its frozen representative Slurm run."""

import argparse
import csv
import math
from pathlib import Path
import re

PROJECT = Path(__file__).resolve().parents[1]


def read_summary(path):
    with path.open(newline="") as handle:
        rows = list(csv.DictReader(handle))
    if len(rows) != 1:
        raise ValueError("Expected one benchmark result in {}".format(path))
    return rows[0]


def fv_metrics(path):
    log = path.read_text(errors="replace")
    steps = re.findall(r"^(\d+) TS dt \S+ time (\S+)", log, re.MULTILINE)
    snes = re.findall(r"^ +\d+ SNES Function norm (\S+)", log, re.MULTILINE)
    nonlinear = re.findall(r"Nonlinear solve converged due to (\w+) iterations (\d+)", log)
    ksp = re.findall(r"Linear solve converged due to (\w+) iterations (\d+)", log)
    if not steps or not snes or not nonlinear or not ksp:
        raise ValueError("Incomplete FVM solve in {}".format(path))
    return {
        "cells": re.search(r"level 0: (\d+) cells", log).group(1),
        "inlet_sample": re.search(r"FVM inlet sample: (.*)", log).group(1),
        "pressure_solver": re.search(r"^ *type: fieldsplit[ \t]*$", log, re.MULTILINE) is not None,
        "accepted_steps": steps[-1][0],
        "final_time": steps[-1][1],
        "initial_snes_norm": snes[0],
        "final_snes_norm": snes[-1],
        "nonlinear_events": nonlinear,
        "linear_events": ksp,
    }


def compare(before, after, exact, numeric):
    passed = True
    for name in exact + numeric:
        old = before[name]
        new = after[name]
        equal = old == new
        if name in numeric:
            equal = math.isclose(float(old), float(new), rel_tol=1e-6, abs_tol=1e-12)
        print("{} {}: reference={} replay={}".format("OK" if equal else "DIFF", name, old, new))
        passed = passed and equal
    return passed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("fem", "fvm"))
    parser.add_argument("job", type=int)
    args = parser.parse_args()
    replay = PROJECT / "runs" / str(args.job)

    if args.target == "fem":
        archive = PROJECT / "baseline" / "23137592" / "original"
        before = read_summary(archive / "summary.csv")
        after = read_summary(replay / "summary.csv")
        if after["status"] != "completed" or after["exit"] != "0":
            raise SystemExit("FEM replay did not complete successfully")
        exact = [
            "method", "phase", "composition", "ranks", "fine_cells", "fine_dofs",
            "fine_layout", "asm_signature", "coarse_dofs", "ts_reason",
            "accepted_steps", "rejected_steps", "newton_iterations",
            "ksp_solves", "failed_ksp_solves", "ksp_iterations",
        ]
        numeric = ["final_time", "solution_norm", "first_true_residual", "last_true_relative"]
    else:
        archive = PROJECT / "baseline" / "23137786" / "original"
        reference_log = archive / "schur_amg_np16_j23137786_20261111-173451.log"
        replay_log = replay / "fvm.log"
        if "BENCH exit code=0" not in replay_log.read_text(errors="replace"):
            raise SystemExit("FVM replay did not complete successfully")
        before = fv_metrics(reference_log)
        after = fv_metrics(replay_log)
        exact = ["cells", "inlet_sample", "pressure_solver", "accepted_steps", "nonlinear_events", "linear_events"]
        numeric = ["final_time", "initial_snes_norm", "final_snes_norm"]

    if not compare(before, after, exact, numeric):
        raise SystemExit("Measured differences require review")


if __name__ == "__main__":
    main()
