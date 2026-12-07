#!/usr/bin/env python3
"""Independent permutation and negative controls for frozen export analysis."""
import copy
import json
from pathlib import Path
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/ddconf/numerics"))
import compare_frozen as check


def vector(path, values):
    path.write_bytes(struct.pack(">ii", 1211214, len(values)) + struct.pack(">" + str(len(values)) + "d", *values))


def fixture(directory, order):
    keys = [(0, 0., 0., 0.), (3, 1., 0., 0.)]
    matrix = [[2., -1.], [-0.5, 3.]]
    values = {"rhs": [0., 5.5], "solution": [1., 2.]}
    directory.mkdir()
    for field in values:
        prefix = directory / ("frozen-" + field)
        vector(Path(str(prefix) + "-solution.bin"), [values[field][i] for i in order])
        for axis, name in enumerate(("component", "x", "y", "z")):
            vector(Path(str(prefix) + "-" + name + ".bin"), [keys[i][axis] for i in order])
    path = directory / "frozen-jacobian.bin"
    path.write_bytes(struct.pack(">4i", 1211216, 2, 2, 4) + struct.pack(">2i", 2, 2)
                     + struct.pack(">4i", 0, 1, 0, 1)
                     + struct.pack(">4d", *(matrix[i][j] for i in order for j in order)))
    metadata = {"phase": "linear", "composition": "multiplicative", "frozen_export_requested": True,
                "executable": {"sha256": "fixture-only"}, "argv": ["-ksp_rtol", "1e-4", "-ksp_atol", "1e-6"]}
    result = {"passed": True, "records": {"linear": [{"passed": "1"}]},
              "evidence_acceptance": {"frozen_export": {"requested": True, "passed": True,
                                                         "files": [check.fingerprint(path) for path in directory.glob("*.bin")]}}}
    (directory / "run.json").write_text(json.dumps(metadata))
    (directory / "result.json").write_text(json.dumps(result))
    return check.load_system(directory)


def main():
    with tempfile.TemporaryDirectory(prefix="ddconf-frozen-compare-") as temporary:
        root = Path(temporary)
        left, right = fixture(root / "reference", [0, 1]), fixture(root / "permuted", [1, 0])
        accepted = check.compare(left, right, 1e-11, 1e-12)
        assert accepted["passed"] and accepted["matrix_max_error"] == accepted["rhs_max_error"] == 0
        # A different approximate step is legal only if all own/cross true
        # residuals still satisfy the predeclared solver tolerance.
        approximate = copy.deepcopy(right)
        approximate["solution"][(0, 0., 0., 0.)] += 1e-6
        accepted = check.compare(left, approximate, 1e-11, 1e-12)
        assert accepted["passed"] and accepted["step_max_difference_report_only"] > 1e-10
        wrong = copy.deepcopy(right)
        wrong["matrix"][(0, 0., 0., 0.)][(3, 1., 0., 0.)] += 0.01
        assert not check.compare(left, wrong, 1e-11, 1e-12)["passed"]
        wrong = copy.deepcopy(right)
        wrong["rhs"][(0, 0., 0., 0.)] = 1e-6
        assert not check.compare(left, wrong, 1e-11, 1e-12)["rhs_passed"]
        wrong = copy.deepcopy(right)
        wrong["solution"][(0, 0., 0., 0.)] += 0.1
        assert not check.compare(left, wrong, 1e-11, 1e-12)["passed"]
        directory = root / "permuted"
        result = json.loads((directory / "result.json").read_bytes())
        result["passed"] = False
        (directory / "result.json").write_text(json.dumps(result))
        try:
            check.load_system(directory)
        except ValueError:
            pass
        else:
            raise AssertionError("Rejected public solve was accepted")
        original = json.loads((directory / "run.json").read_bytes())
        proof = result["evidence_acceptance"]["frozen_export"]
        diagnostic = check.read_system_exports(directory,original,proof)
        assert diagnostic["matrix"] == right["matrix"]
        result["passed"] = True
        (directory / "result.json").write_text(json.dumps(result))
        (root / "permuted/frozen-jacobian.bin").write_bytes(b"changed after receipt")
        try:
            check.load_system(root / "permuted")
        except ValueError:
            pass
        else:
            raise AssertionError("Changed frozen export was accepted")
    print("PASS physical row/column permutation, coupling/RHS negative controls, preserved residual target and export mutation rejection")


if __name__ == "__main__":
    main()
