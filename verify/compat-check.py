#!/usr/bin/env python3
"""Compare each FEM compatibility run against the archived solver."""

import argparse
import math
from pathlib import Path
import re

PROJECT = Path(__file__).resolve().parents[1]


def metrics(path):
    log = path.read_text(errors="replace")
    text = {
        "steps": re.findall(r"^(\d+) TS dt (\S+) time (\S+)", log, re.MULTILINE),
        "snes": re.findall(r"^ +(\d+) SNES Function norm (\S+)", log, re.MULTILINE),
        "nonlinear": re.findall(r"Nonlinear solve (?:did not converge|converged) due to (\w+) iterations (\d+)", log),
        "linear": re.findall(r"Linear solve (?:did not converge|converged) due to (\w+) iterations (\d+)", log),
    }
    return log, text


def compare_norms(reference, candidate):
    if not reference or len(reference) != len(candidate):
        raise ValueError("SNES monitor entries are missing or differ in number")
    for (old_it, old), (new_it, new) in zip(reference, candidate):
        if old_it != new_it or not math.isclose(float(old), float(new), rel_tol=1e-5, abs_tol=1e-10):
            raise ValueError("SNES residual differs at iteration {}: {} vs {}".format(old_it, old, new))
    print("SNES residual sequence matches ({} entries), initial norm={}".format(len(candidate), candidate[0][1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=("round-tube", "p2p1", "cl-paper"))
    parser.add_argument("job", type=int)
    args = parser.parse_args()
    run = PROJECT / "runs" / str(args.job)
    old_log, old = metrics(run / "reference" / "solver.log")
    new_log, new = metrics(run / "candidate" / "solver.log")

    if "Process exit=0\n" not in new_log:
        raise ValueError("Candidate did not exit successfully")
    if "Process exit=0\n" not in old_log:
        tube_cleanup = args.case == "round-tube" and "Process exit=15\n" in old_log and "munmap_chunk(): invalid pointer" in old_log
        if not tube_cleanup:
            raise ValueError("Reference did not exit successfully")
        print("Reference accepted the requested step before its teardown error (MPI exit 15)")

    expected = {
        "round-tube": ("1", 0.01, "Exodus boundary profile:"),
        "p2p1": ("0", 0.0, "P2 inlet sampling:"),
        "cl-paper": ("3", 0.015, "weight=0.001"),
    }
    steps, final_time, marker = expected[args.case]
    if marker not in new_log:
        raise ValueError("The compatibility path was not reported by the candidate")
    if not new["steps"] or old["steps"] != new["steps"]:
        raise ValueError("Different accepted time steps: {} vs {}".format(old["steps"], new["steps"]))
    step, _, time = new["steps"][-1]
    if step != steps or not math.isclose(float(time), final_time, abs_tol=1e-14):
        raise ValueError("Unexpected final step {} at t={}".format(step, time))
    print("Accepted steps={} at t={}".format(step, time))
    compare_norms(old["snes"], new["snes"])
    for key in ("nonlinear", "linear"):
        if old[key] != new[key]:
            raise ValueError("Different {} convergence events: {} vs {}".format(key, old[key], new[key]))
        print("{} convergence events match ({} solves)".format(key, len(new[key])))

    if args.case == "cl-paper":
        if "coarse solver options prefix centerline_" not in new_log:
            raise ValueError("The original centerline coarse KSP prefix is missing")
        for name in ("centerline_weight", "centerline_ksp_type", "centerline_pc_type"):
            if "Option left: name:-" + name in new_log:
                raise ValueError("Unused cl-paper option: " + name)
        pattern = r"^directional Jacobian check: .*relative=(\S+)"
        old_checks = re.findall(pattern, old_log, re.MULTILINE)
        new_checks = re.findall(pattern, new_log, re.MULTILINE)
        if not old_checks or len(old_checks) != len(new_checks):
            raise ValueError("Missing directional Jacobian checks")
        for before, after in zip(old_checks, new_checks):
            if not math.isclose(float(before), float(after), rel_tol=0.05, abs_tol=1e-10):
                raise ValueError("Directional Jacobian comparison differs: {} vs {}".format(before, after))
        print("Directional Jacobian relative difference: reference={} candidate={}".format(old_checks, new_checks))


if __name__ == "__main__":
    main()
