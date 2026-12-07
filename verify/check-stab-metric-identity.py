#!/usr/bin/env python3
"""Exact tetrahedron counterexamples for legacy volume-keyed metric lookup.

No FEM/PETSc execution. Analytic P1 gradients use rational arithmetic; the tiny
legacy model is explicitly a source-bound control-flow reproduction only.
"""
import argparse
from fractions import Fraction as F
import hashlib
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEGACY_SHA = "9761085c96fca198570cab585da2eef75d57bf53fe558f8c2adf0962c84551a8"


def fp(path):
    data = path.read_bytes()
    return {"path": str(path.resolve()), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def inverse(matrix):
    """Independent exact inversion of the physical edge map, not FE tabulation."""
    n = len(matrix)
    work = [[F(x) for x in row] + [F(i == j) for j in range(n)] for i, row in enumerate(matrix)]
    determinant = F(1)
    for column in range(n):
        pivot = next(i for i in range(column, n) if work[i][column])
        if pivot != column:
            work[pivot], work[column] = work[column], work[pivot]
            determinant *= -1
        factor = work[column][column]
        determinant *= factor
        work[column] = [x / factor for x in work[column]]
        for i in range(n):
            if i != column:
                factor = work[i][column]
                work[i] = [x - factor * y for x, y in zip(work[i], work[column])]
    return determinant, [row[n:] for row in work]


def tetrahedron(name, vertices):
    vertices = [[F(x) for x in v] for v in vertices]
    edge = [[vertices[j + 1][i] - vertices[0][i] for j in range(3)] for i in range(3)]
    det, inv = inverse(edge)
    gradients = [[-sum(inv[a][i] for a in range(3)) for i in range(3)], *inv]
    G = [[sum(g[i] * g[j] for g in gradients) for j in range(3)] for i in range(3)]
    assert det > 0 and all(sum(g[i] for g in gradients) == 0 for i in range(3))
    return {"name": name, "vertices": vertices, "physical_volume": det / 6,
            "reference_detJ": det / 8, "legacy_cell_key": det, "gradients": gradients, "G": G}


class LegacyModel:
    def __init__(self):
        self.last_volume, self.last_metric = -1.0, None

    def lookup(self, cells, volume):
        volume = float(volume)
        if volume == self.last_volume:
            return self.last_metric, "lastVol", 0
        for count, cell in enumerate(cells, 1):
            if abs(float(cell["legacy_cell_key"]) - volume) <= 1.e-10 * max(volume, 1.):
                self.last_volume, self.last_metric = volume, cell["G"]
                return cell["G"], "first-volume-match", count
        raise AssertionError("This controlled counterexample must not use isotropic fallback")


def tau(metric):
    velocity, nu, dt = [F(1), F(2), F(3)], .03, .001
    tr = sum(metric[i][i] for i in range(3))
    square = sum(x * x for row in metric for x in row)
    convective = sum(velocity[i] * metric[i][j] * velocity[j] for i in range(3) for j in range(3))
    tm = 1 / math.sqrt(4 / dt**2 + float(convective) + 36 * nu**2 * float(square))
    return {"velocity": [1, 2, 3], "nu": nu, "dt": dt, "trace_G": str(tr), "G_colon_G": str(square),
            "u_G_u": str(convective), "tau_m": tm, "tau_c": 1 / (8 * tm * float(tr))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--legacy-source", type=Path, default=ROOT / "src/fem/ns_exo_overlap_test.cxx")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    assert not args.output.exists(), "Use a fresh counterexample artifact"
    source = fp(args.legacy_source)
    assert source["sha256"] == LEGACY_SHA, "Pin the legacy application source; do not test a changed implementation as this baseline"
    text = args.legacy_source.read_text(encoding="utf-8")
    body = text[text.index("static void StabLookupMetric("):text.index("// Stabilization: tau_m parameter")]
    for fragment in ("static thread_local PetscReal lastVol", "constants[numConstants + 2]", "vol == lastVol", "c < m->ncells", "1.0e-10 * PetscMax(vol, 1.0)"):
        assert fragment in body
    a = tetrahedron("A-unit", [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1)])
    b = tetrahedron("B-stretched", [(3, 0, 0), (5, 0, 0), (3, F(1, 2), 0), (3, 0, 1)])
    c = tetrahedron("C-rotated-B", [(6, 0, 0), (6, 2, 0), (F(11, 2), 0, 0), (6, 0, 1)])
    assert a["legacy_cell_key"] == b["legacy_cell_key"] == c["legacy_cell_key"] == 1
    assert a["G"] == [[2, 1, 1], [1, 2, 1], [1, 1, 2]]
    assert b["G"] == [[F(1, 2), 1, F(1, 2)], [1, 8, 2], [F(1, 2), 2, 2]]
    assert len({str(x["G"]) for x in (a, b, c)}) == 3
    controls = []
    cache = LegacyModel()
    got, mechanism, scans = cache.lookup([a, b], b["legacy_cell_key"])
    assert got == a["G"] and got != b["G"]
    controls.append({"case": "same-DM-equal-volume-cold-query-B", "wrong_metric_proved": True, "mechanism": mechanism, "scanned_cells": scans})
    got, mechanism, scans = cache.lookup([a, b], b["legacy_cell_key"])
    assert got != b["G"] and mechanism == "lastVol"
    controls.append({"case": "same-DM-equal-volume-cache-query-B", "wrong_metric_proved": True, "mechanism": mechanism, "scanned_cells": scans})
    got, mechanism, scans = LegacyModel().lookup([b, a], a["legacy_cell_key"])
    assert got == b["G"] and got != a["G"]
    controls.append({"case": "cell-order-changes-selected-metric", "wrong_metric_proved": True, "mechanism": mechanism})
    cache = LegacyModel(); cache.lookup([a], a["legacy_cell_key"])
    got, mechanism, scans = cache.lookup([b], b["legacy_cell_key"])
    assert got != b["G"] and mechanism == "lastVol"
    controls.append({"case": "different-DM-same-volume-cache-contamination", "wrong_metric_proved": True, "mechanism": mechanism})
    near = tetrahedron("near-B", [(3, 0, 0), (5 + F(2, 10**12), 0, 0), (3, F(1, 2), 0), (3, 0, 1)])
    assert near["legacy_cell_key"] != a["legacy_cell_key"]
    got, mechanism, scans = LegacyModel().lookup([a, near], near["legacy_cell_key"])
    assert got != near["G"]
    controls.append({"case": "distinct-volume-within-absolute-tolerance", "wrong_metric_proved": True, "mechanism": mechanism})
    many = [{"legacy_cell_key": F(i + 2), "G": a["G"]} for i in range(10000)]
    _, mechanism, scans = LegacyModel().lookup(many, many[-1]["legacy_cell_key"])
    assert scans == len(many)
    controls.append({"case": "bounded-worst-case-linear-scan", "scanned_cells": scans, "local_cells": len(many), "scope": "control-flow count, not a performance measurement"})
    cells = []
    for cell in (a, b, c):
        cells.append({"name": cell["name"], "vertices_exact": [[str(x) for x in v] for v in cell["vertices"]],
                      "physical_volume_exact": str(cell["physical_volume"]), "reference_detJ_exact": str(cell["reference_detJ"]),
                      "legacy_cell_key_exact": str(cell["legacy_cell_key"]), "G_exact": [[str(x) for x in row] for row in cell["G"]], "tau": tau(cell["G"])})
    report = {"schema_version": 1, "kind": "ns_exo_stabilization_metric_identity_counterexample", "passed": True,
              "scope": "independent exact P1 geometry and source-bound legacy lookup model; no PETSc/MPI/PDE execution",
              "legacy_source": source, "legacy_function_sha256": hashlib.sha256(body.encode()).hexdigest(), "script": fp(Path(__file__)),
              "legacy_source_git_origin": {"commit": "551559f4c0081bad3c69f0ac9b3a7b8e1dd6aade", "path": "src/fem/ns_exo_overlap_test.cxx"},
              "cells": cells, "controls": controls,
              "limits": ["This proves the lookup key is not a cell identity; it does not measure the amount of error in any existing PDE run.",
                         "The current PETSc source explicitly allocates three function constants and writes cell size at n+2; no out-of-bounds claim is made.",
                         "The proposed P0 auxiliary tensor route is not implemented or validated by this analytic check."]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(report, stream, indent=2, allow_nan=False); stream.write("\n")
    print("PASS six bounded counterexamples; independent G_A/G_B, same/near volume, order, cross-DM and linear scan; no MPI")


if __name__ == "__main__":
    main()
