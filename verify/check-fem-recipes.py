#!/usr/bin/env python3
"""Compare representative recipes after their two ordinary PETSc runs."""

import argparse
import math
from pathlib import Path
import re
import sys

PROJECT = Path(__file__).resolve().parents[1]
BASELINE = PROJECT / "baseline" / "fem-recipes"
RESIDUAL = re.compile(r"^ +(\d+) KSP .* true resid norm (\S+)", re.M)
PC_TYPE = re.compile(r"^([ \t]*)PC Object:[^\n]*\n\1  type: (\S+)", re.M)
LINEAR = re.compile(r"Linear solve (?:converged|did not converge) due to (\w+) iterations (\d+)")
NONLINEAR = re.compile(r"Nonlinear solve (?:converged|did not converge) due to (\w+) iterations (\d+)")


def read_metrics(folder, series, category, expected):
    logs = folder / "recipes" / series / category / "logs"
    files = list(logs.glob("*.log"))
    if len(files) != 1:
        raise ValueError("Expected one solver log under {}".format(logs))
    log = files[0].read_text(errors="replace")
    pcs = [item[1] for item in PC_TYPE.findall(log)]
    if not pcs or pcs[0] != expected or "\nBENCH " in log:
        raise ValueError("Expected native PETSc PC {}, observed {}".format(expected, pcs[:15]))
    residuals = [(int(i), float(norm)) for i, norm in RESIDUAL.findall(log)]
    if len(residuals) < 2 or residuals[0][0] != 0 or residuals[1][0] != 1:
        raise ValueError("Missing measured KSP iterations in {}".format(files[0]))
    reasons = LINEAR.findall(log)
    if not reasons:
        raise ValueError("Missing linear convergence reason in {}".format(files[0]))

    exit_code = (folder / "exit.txt").read_text().strip()
    if folder.name == "candidate":
        if exit_code != "0":
            raise ValueError("Candidate exit {}".format(exit_code))
        options = files[0].with_suffix(".opts").read_text()
        if not re.search(r"^-pc_type " + expected + r"(?:\s|$)", options, re.M):
            raise ValueError("Candidate .opts did not record the requested PC {}".format(expected))
    elif exit_code != "0":
        if exit_code not in ("6", "15", "134", "143") or "munmap_chunk(): invalid pointer" not in log:
            raise ValueError("Reference exit {}".format(exit_code))

    return {
        "pcs": pcs,
        "snes": [float(x) for x in re.findall(r"^ +\d+ SNES Function norm (\S+)", log, re.M)],
        "linear": reasons,
        "nonlinear": NONLINEAR.findall(log),
        "residuals": residuals,
        "levels": re.findall(r"levels=(\d+),", log),
        "partition": sorted(re.findall(r"(?:keep-part|overlap-part) level (\d+) rank (\d+) local cells (\d+)", log)),
        "metric": re.findall(r"^ +metric bounds (.*?)$", log, re.M),
        "steps": re.findall(r"^(\d+) TS dt \S+ time (\S+)", log, re.M),
        "exit": exit_code,
    }


def compare_run(run, category, series, recipe, pc):
    if (run / "recipe.tsv").read_text().split() != [category, series, recipe, pc]:
        raise ValueError("Unexpected case selection")
    reference = read_metrics(run / "reference", series, category, pc)
    candidate = read_metrics(run / "candidate", series, category, pc)
    for key in ("pcs", "levels", "metric", "partition", "linear", "nonlinear", "steps"):
        if reference[key] != candidate[key]:
            raise ValueError("{} differs: {} -> {}".format(key, reference[key], candidate[key]))
    for key in ("snes", "residuals"):
        before, after = reference[key], candidate[key]
        if not before or len(before) != len(after):
            raise ValueError("Different number of {} records".format(key))
        for x, y in zip(before, after):
            if key == "residuals":
                if x[0] != y[0]:
                    raise ValueError("KSP monitor iterations differ")
                x, y = x[1], y[1]
            if not math.isclose(x, y, rel_tol=5e-5, abs_tol=1e-10):
                raise ValueError("{} differs: {} -> {}".format(key, x, y))
    first_iterations = int(candidate["linear"][0][1])
    first = [norm for _, norm in candidate["residuals"][:first_iterations + 1]]
    summary = (
        "PC={} first SNES={:.6g} first KSP={}:{} explicit residuals={} reference_exit={} candidate_exit={}"
        .format(pc, candidate["snes"][0], *candidate["linear"][0], first, reference["exit"], candidate["exit"])
    )
    (run / "comparison.txt").write_text(summary + "\n")
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("array", type=int)
    parser.add_argument("tasks", type=int, nargs="*")
    args = parser.parse_args()
    rows = [line.split() for line in (BASELINE / "representatives.tsv").read_text().splitlines()]
    failed = False
    for task in args.tasks or range(1, len(rows) + 1):
        category, series, recipe, pc = rows[task - 1]
        name = "{}_{}".format(args.array, task)
        try:
            summary = compare_run(PROJECT / "runs" / name, category, series, recipe, pc)
        except (ValueError, OSError) as error:
            print("{} {} {} {}: {}".format("DIFF", name, category, recipe, error))
            failed = True
        else:
            print("{} {} {} {}: {}".format("OK", name, category, recipe, summary))
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
