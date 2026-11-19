#!/usr/bin/env python3
"""Compare the legacy and explicit boundary logs."""
import os
import sys

# Some Dawn compute nodes resolve python3 to a Python 2 compatibility shim.
if sys.version_info[0] < 3:
    python = "/work1/siat_crl_2/SHYX/SoftWare/miniconda3/bin/python"
    os.execv(python, [python] + sys.argv)

import argparse
import math
from pathlib import Path
import re
import runpy

sys.dont_write_bytecode = True
from check import compare, fv_metrics

VERIFY = Path(__file__).resolve().parent
FEM = runpy.run_path(str(VERIFY / "compat-check.py"))
EXPECTED = {
    "round-tube": ("1", 0.01, None),
    "work6-rcrl": ("1", 0.01, "rcrl"),
    "cl-paper": ("3", 0.015, "rc"),
    "schur-amg": ("1", 0.001, None),
}


def check_case(case, folder):
    paths = [folder / version / "solver.log" for version in ("legacy", "config")]
    (old_log, old), (new_log, new) = map(FEM["metrics"], paths)
    if any("Process exit=0\n" not in log for log in (old_log, new_log)):
        raise ValueError("A solver did not exit successfully")
    if "Boundary configuration " not in new_log or "Boundary Exodus fields " not in new_log:
        raise ValueError("The new input path was not exercised")
    if "Boundary configuration " in old_log:
        raise ValueError("The reference must use the legacy inputs")
    want_steps, want_time, wk_type = EXPECTED[case]
    if not new["steps"] or new["steps"] != old["steps"]:
        raise ValueError("Time-step traces differ")
    steps, _, time = new["steps"][-1]
    if steps != want_steps or not math.isclose(float(time), want_time, abs_tol=1e-13):
        raise ValueError("Unexpected final step {} at t={}".format(steps, time))
    print("Accepted {} step(s) to t={}".format(steps, time))
    FEM["compare_norms"](old["snes"], new["snes"])
    for key in ("nonlinear", "linear"):
        if not old[key] or old[key] != new[key]:
            raise ValueError("{} solve events differ".format(key))
        print("{} reasons and iteration counts match ({} solves)".format(key, len(new[key])))

    ksp_monitor = re.compile(r"^ +(\d+) KSP Residual norm ([^\n]+)$", re.M)
    a, b = [ksp_monitor.findall(log) for log in (old_log, new_log)]
    if a or b or "-ksp_monitor_short" in old_log.splitlines()[0].split():
        if not a or len(a) != len(b):
            raise ValueError("Missing or different numbers of KSP residual records")
        for (it_a, norm_a), (it_b, norm_b) in zip(a, b):
            if it_a != it_b:
                raise ValueError("KSP residual iterations differ")
            if norm_a != norm_b:
                if norm_a.startswith("<") or norm_b.startswith("<") or not math.isclose(
                        float(norm_a), float(norm_b), rel_tol=1e-5, abs_tol=1e-10):
                    raise ValueError("KSP residual differs at iteration {}: {} vs {}".format(it_a, norm_a, norm_b))
        print("KSP residual sequence matches ({} entries)".format(len(b)))

    if wk_type:
        pattern = r"^WK outlet\d+ FaceSet=.*\n  Rp=.*$"
        a, b = [re.findall(pattern, log, re.M) for log in (old_log, new_log)]
        if len(a) != 56 or a != b or "WK indexed outlet table " not in new_log:
            raise ValueError("Windkessel geometry or parameters differ")
        if "Windkessel " + wk_type not in old_log or "Windkessel " + wk_type not in new_log:
            raise ValueError("The requested outlet model was not used")
        print("Geometry and effective coefficients match at all {} {} outlets".format(len(b), wk_type))

    if case == "cl-paper":
        pattern = r"^directional Jacobian check: .*relative=(\S+)"
        a, b = [re.findall(pattern, log, re.M) for log in (old_log, new_log)]
        if (not a or len(a) != len(b) or
                any(not math.isclose(float(x), float(y), rel_tol=0.05, abs_tol=1e-10) for x, y in zip(a, b))):
            raise ValueError("Paper Jacobian check differs")
        command = new_log.splitlines()[0]
        prefix = "coarse solver options prefix centerline_"
        if "-coarse_factor_solver petsc_default" in command:
            prefix = "coarse solver options prefix coarse_, factor=petsc_default"
        if prefix not in new_log:
            raise ValueError("Paper coarse solver options were not used")
        print("Directional Jacobian check matches ({})".format(", ".join(b)))

    if case == "schur-amg":
        a, b = map(fv_metrics, paths)
        if not compare(a, b, ("cells", "inlet_sample", "pressure_solver"), ("initial_snes_norm", "final_snes_norm")):
            raise ValueError("FVM sampling comparison failed")
    print("PASS " + case)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=EXPECTED)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    check_case(args.case, args.directory)


if __name__ == "__main__":
    main()
