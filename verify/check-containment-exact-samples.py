#!/usr/bin/env python3
"""Independently classify sampled Exodus nodes using exact integer arithmetic."""

import argparse
from bisect import bisect_left, bisect_right
import hashlib
import json
from pathlib import Path

import netCDF4
import numpy as np


def require(condition, message):
    if not condition:
        raise ValueError(message)


def difference(a, b):
    return tuple(x - y for x, y in zip(a, b))


def determinant(a, b, c):
    return (a[0] * (b[1] * c[2] - b[2] * c[1])
            - a[1] * (b[0] * c[2] - b[2] * c[0])
            + a[2] * (b[0] * c[1] - b[1] * c[0]))


def integer_coordinates(points):
    # IEEE binary64 values are dyadic. One common power-of-two denominator
    # represents all coordinates, and cancels in barycentric coordinates.
    ratios = [[float(v).as_integer_ratio() for v in point] for point in points]
    scale = max(d for row in ratios for _, d in row)
    return [tuple(n * (scale // d) for n, d in row) for row in ratios]


def exact_membership(vertices, cells, samples, tolerances):
    xyz = integer_coordinates([*vertices, *samples])
    queries = xyz[len(vertices):]
    fractions = [t.as_integer_ratio() for t in tolerances]
    n, d = fractions[-1]
    query_order = sorted(range(len(queries)), key=lambda i: queries[i][0])
    scaled = [tuple(d * q for q in point) for point in queries]
    xs = [scaled[i][0] for i in query_order]
    rows = [{"mask": 0, "bbox_candidates": 0, "first_witness_tet_one_based": [None] * len(tolerances)}
            for _ in queries]
    for cell_id, indices in enumerate(cells, 1):
        points = [xyz[v] for v in indices]
        a, b, c = (difference(v, points[0]) for v in points[1:])
        orient = determinant(a, b, c)
        require(orient != 0, "Degenerate tetrahedron in the original coarse mesh")
        # If all four weights are >= -t, then (weight + t)/(1+4t)
        # are convex weights. The extrema of each coordinate over the
        # relaxed tetrahedron are exactly (1+4t)*min/max - t*sum.
        bounds = []
        for axis in zip(*points):
            offset = n * sum(axis)
            bounds.append(((d + 4 * n) * min(axis) - offset, (d + 4 * n) * max(axis) - offset))
        lo, hi = bounds[0]
        for pos in range(bisect_left(xs, lo), bisect_right(xs, hi)):
            i = query_order[pos]
            _, y, z = scaled[i]
            if not (bounds[1][0] <= y <= bounds[1][1] and bounds[2][0] <= z <= bounds[2][1]):
                continue
            row = rows[i]
            row["bbox_candidates"] += 1
            q = difference(queries[i], points[0])
            v1, v2, v3 = determinant(q, b, c), determinant(a, q, c), determinant(a, b, q)
            weights = (orient - v1 - v2 - v3, v1, v2, v3)
            least = min(weights) if orient > 0 else -max(weights)
            for k, (num, den) in enumerate(fractions):
                if least * den >= -num * abs(orient):
                    row["mask"] |= 1 << k
                    if row["first_witness_tet_one_based"][k] is None:
                        row["first_witness_tet_one_based"][k] = cell_id
    return rows


def coarse_mesh(path):
    with netCDF4.Dataset(path) as ds:
        ds.set_auto_maskandscale(False)
        points = (np.column_stack([ds["coord" + a][:] for a in "xyz"])
                  if "coordx" in ds.variables else ds["coord"][:].T)
        blocks = [ds["connect%d" % b][:] for b in range(1, len(ds.dimensions["num_el_blk"]) + 1)]
    require(all(block.ndim == 2 and block.shape[1] == 4 for block in blocks), "TET4 blocks required")
    cells = np.concatenate(blocks).astype(np.int64) - 1
    require(cells.min() >= 0 and cells.max() < len(points), "Invalid tetrahedron vertex")
    return points, cells


def sample_indices(stream):
    result = []
    for code in sorted(np.unique(stream).tolist()):
        group = np.flatnonzero(stream == code)
        # Keep every member of a rare class. For the others, take the
        # midpoint of each sixteenth of the class in original Exodus order.
        chosen = group if len(group) <= 17 else [group[(2*k + 1) * len(group) // 32] for k in range(16)]
        result.extend((int(i) + 1, code) for i in chosen)
    return result


def verified_bytes(path, source):
    raw = path.read_bytes()
    require(len(raw) == source["bytes"] and hashlib.sha256(raw).hexdigest() == source["sha256"],
            "Original file fingerprint differs: " + str(path))
    return raw


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for arg in ("result", "membership", "coarse", "points", "output"):
        p.add_argument("--" + arg, type=Path, required=True)
    args = p.parse_args()
    observed = json.loads(args.result.read_bytes())
    extracted = json.loads(args.points.read_bytes())
    require(observed["passed"] and extracted["fine"] == observed["inputs_before"][0], "Wrong fine source")
    verified_bytes(args.coarse, observed["inputs_before"][1])
    stream = np.frombuffer(verified_bytes(args.membership, observed["membership"]), dtype=np.uint8)
    samples = extracted["samples"]
    require(sample_indices(stream) == [(s["id"], s["mask"]) for s in samples], "Sample selection differs")
    points, cells = coarse_mesh(args.coarse)
    require(len(cells) == observed["coarse_tetrahedra"], "Coarse cell count differs")
    tolerances = [v["barycentric_tolerance"] for v in observed["containment"]]
    require(tolerances == sorted(tolerances) and len(tolerances) > 0 and tolerances[0] >= 0,
            "Ascending nonnegative tolerances required")
    xyz = [tuple(float.fromhex(v) for v in row["xyz_binary64_hex"]) for row in samples]
    replay = exact_membership(points, cells, xyz, tolerances)
    rows = [dict(raw_node=s["id"], xyz_binary64_hex=s["xyz_binary64_hex"], original_mask=s["mask"], **q)
            for s, q in zip(samples, replay)]
    agreement = all(s["original_mask"] == s["mask"] for s in rows)
    out = dict(schema_version=1, kind="ns_exo_independent_exact_containment_samples", passed=agreement,
               native_job=observed["job_id"], original_inputs=observed["inputs_before"], membership=observed["membership"],
               sampled_coordinates_sha256=hashlib.sha256(args.points.read_bytes()).hexdigest(), tolerances=tolerances,
               selection="All nodes for classes with at most 17 members, otherwise 16 equal-count strata by original node ID.",
               predicate="Exact integer relaxed simplex coordinate bounds across all coarse cells and signed determinant inequalities.",
               sampled_nodes=len(rows), coarse_tetrahedra=len(cells), theoretical_pairs=len(rows)*len(cells),
               exact_determinant_tests=sum(s["bbox_candidates"] for s in rows), results=rows)
    with args.output.open("x", encoding="utf-8", newline="\n") as target:
        json.dump(out, target, indent=2, allow_nan=False)
        target.write("\n")
    require(agreement, "Exact patient classifications disagree with recorded masks")
    print(json.dumps({k: out[k] for k in ("passed", "sampled_nodes", "theoretical_pairs", "exact_determinant_tests")}))


if __name__ == "__main__":
    main()
