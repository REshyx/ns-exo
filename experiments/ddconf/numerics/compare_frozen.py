#!/usr/bin/env python3
"""Independently compare frozen J/RHS by physical DOFs and check residuals.

Real-double/32-bit-index PETSc binary only. No PETSc or NumPy dependency.
Geometry-cache admission is a separate prerequisite, never an output here.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import sys

from compare_dofs import keyed_dofs

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run as entry


def fingerprint(path):
    return {"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "bytes": path.stat().st_size}


def read_csr(path):
    raw = path.read_bytes()
    if len(raw) < 16:
        raise ValueError("truncated matrix: " + str(path))
    kind, rows, columns, nnz = struct.unpack_from(">4i", raw)
    if kind != 1211216 or min(rows, columns, nnz) < 0 or len(raw) != 16 + 4 * rows + 12 * nnz:
        raise ValueError("expected real-double/32-bit PETSc AIJ matrix: " + str(path))
    lengths = struct.unpack_from(">" + str(rows) + "i", raw, 16)
    if min(lengths, default=0) < 0 or sum(lengths) != nnz:
        raise ValueError("invalid CSR row lengths")
    indices = struct.unpack_from(">" + str(nnz) + "i", raw, 16 + 4 * rows)
    values = struct.unpack_from(">" + str(nnz) + "d", raw, 16 + 4 * rows + 4 * nnz)
    if any(index < 0 or index >= columns for index in indices) or not all(math.isfinite(value) for value in values):
        raise ValueError("invalid matrix column/value")
    return rows, columns, lengths, indices, values


def physical_matrix(path, keys):
    rows, columns, lengths, indices, values = read_csr(path)
    if rows != columns or rows != len(keys):
        raise ValueError("matrix and physical DOF sizes differ")
    result, offset = {}, 0
    for row, length in enumerate(lengths):
        entries = {}
        for index in range(offset, offset + length):
            key = keys[indices[index]]
            if key in entries:
                raise ValueError("duplicate matrix column")
            entries[key] = values[index]
        result[keys[row]] = entries
        offset += length
    return result


def load_system(directory):
    metadata, result = entry.read_json(directory / "run.json"), entry.read_json(directory / "result.json")
    proof = result.get("evidence_acceptance", {}).get("frozen_export", {})
    if (metadata.get("phase") != "linear" or metadata.get("composition") == "compare"
            or metadata.get("frozen_export_requested") is not True or result.get("passed") is not True
            or proof.get("requested") is not True or proof.get("passed") is not True
            or len(result.get("records", {}).get("linear", [])) != 1):
        raise ValueError("requires an accepted single frozen solve with recorded exports: " + str(directory))
    return read_system_exports(directory,metadata,proof)


def read_system_exports(directory,metadata,proof):
    """Read a sealed matrix and vectors without deciding whether a solve passed."""
    if proof.get("requested") is not True or proof.get("passed") is not True:
        raise ValueError("frozen exports are not closed: " + str(directory))
    expected = {Path(row["path"]).name: row["sha256"] for row in proof.get("files", [])}
    artifacts = [directory / "frozen-jacobian.bin"] + [directory / ("frozen-" + field + "-" + name + ".bin")
                 for field in ("rhs", "solution") for name in ("solution", "x", "y", "z", "component")]
    if len(expected) != 11 or any(expected.get(path.name) != fingerprint(path)["sha256"] for path in artifacts):
        raise ValueError("frozen export files changed or are not fully fingerprinted")
    rhs, _ = keyed_dofs(directory / "frozen-rhs")
    solution, _ = keyed_dofs(directory / "frozen-solution")
    if list(rhs) != list(solution):
        raise ValueError("RHS/step physical keys or global order differ")
    matrix = physical_matrix(directory / "frozen-jacobian.bin", list(rhs))
    options = entry.option_map(metadata["argv"])
    rtol, atol = float(options["-ksp_rtol"]), float(options["-ksp_atol"])
    if not all(math.isfinite(value) and value >= 0 for value in (rtol, atol)):
        raise ValueError("solver tolerances must be finite and nonnegative")
    return {"path": str(directory.resolve()), "metadata": metadata, "matrix": matrix, "rhs": rhs,
            "solution": solution, "rtol": rtol, "atol": atol, "options": options,
            "files": [fingerprint(path) for path in [directory / "run.json", directory / "result.json", *artifacts]]}


def residual(system, solution):
    norm = math.sqrt(math.fsum(value * value for value in system["rhs"].values()))
    error = math.sqrt(math.fsum((system["rhs"][key] - math.fsum(value * solution[column] for column, value in row.items())) ** 2
                                for key, row in system["matrix"].items()))
    target = max(system["atol"], system["rtol"] * norm)
    return {"true_residual": error, "rhs_norm": norm, "target": target,
            "passed": error <= (1.0 + 1.e-6) * target}


def compare(reference, actual, rtol, atol):
    if reference["rhs"].keys() != actual["rhs"].keys():
        return {"passed": False, "error": "different physical free DOF keys"}
    maximum, reference_scale, failures = 0.0, 0.0, 0
    for key, left in reference["matrix"].items():
        right = actual["matrix"][key]
        for column in left.keys() | right.keys():
            a, b = left.get(column, 0.0), right.get(column, 0.0)
            delta = abs(a - b)
            maximum = max(maximum, delta)
            reference_scale = max(reference_scale, abs(a), abs(b))
            failures += delta > atol + rtol * max(abs(a), abs(b))
    rhs_error = max(abs(value - actual["rhs"][key]) for key, value in reference["rhs"].items())
    rhs_passed = all(abs(value - actual["rhs"][key]) <= atol + rtol * max(abs(value), abs(actual["rhs"][key]))
                     for key, value in reference["rhs"].items())
    residuals = {"reference_own": residual(reference, reference["solution"]), "actual_own": residual(actual, actual["solution"]),
                 "reference_with_actual_step": residual(reference, actual["solution"]),
                 "actual_with_reference_step": residual(actual, reference["solution"])}
    return {"passed": failures == 0 and rhs_passed and all(row["passed"] for row in residuals.values()),
            "physical_dofs": len(reference["rhs"]), "matrix_max_error": maximum, "matrix_max_magnitude": reference_scale,
            "matrix_failing_entries": failures, "rhs_max_error": rhs_error, "rhs_passed": rhs_passed,
            "step_max_difference_report_only": max(abs(value - actual["solution"][key]) for key, value in reference["solution"].items()),
            "residuals": residuals}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dirs", type=Path, nargs="+", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rtol", type=float, default=1.e-11)
    parser.add_argument("--atol", type=float, default=1.e-12)
    args = parser.parse_args()
    if len(args.run_dirs) < 2 or not all(math.isfinite(value) and value >= 0 for value in (args.rtol, args.atol)) or args.output.exists():
        parser.error("need at least two runs, finite nonnegative tolerances and a new output path")
    result = {"schema_version": 1, "scope": "frozen-system-cache-equivalence-pilot", "passed": False,
              "coordinate_decimals": 12, "rtol": args.rtol, "atol": args.atol,
              "limitations": ["No speedup claim; geometry/cache admission is independent.", "Approximate Krylov steps are compared through true residuals, not a tight step-equality gate."]}
    try:
        systems = [load_system(path) for path in args.run_dirs]
        reference = systems[0]
        permitted = {"-mesh", "-bc_source_mesh", "-dm_plex_name", "-options_view_file", "-log_view", "-bench_frozen_export_prefix"}
        identity = {key: value for key, value in reference["options"].items() if key not in permitted}
        for system in systems[1:]:
            if ({key: value for key, value in system["options"].items() if key not in permitted} != identity
                    or system["metadata"]["executable"]["sha256"] != reference["metadata"]["executable"]["sha256"]):
                raise ValueError("different solver/physics options or executable")
        result["inputs"] = [{"run": system["path"], "files": system["files"]} for system in systems]
        result["comparisons"] = [{"reference": reference["path"], "actual": system["path"], **compare(reference, system, args.rtol, args.atol)} for system in systems[1:]]
        result["passed"] = all(row["passed"] for row in result["comparisons"])
    except (OSError, ValueError, KeyError, struct.error) as error:
        result["error"] = type(error).__name__ + ": " + str(error)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "passed": result["passed"]}))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
