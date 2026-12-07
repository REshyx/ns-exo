#!/usr/bin/env python3
"""Report Exodus side-set contents and areas, reading elem_ss/side_ss directly.

This is the independent readback for tools/exo_add_side_sets.py: it never uses
the writer's internal face extraction, it re-derives each side's nodes from the
stored (element, side) pairs with the Exodus TET4 side table, and it checks that

  * every referenced element and node is in range,
  * the side sets together cover the mesh boundary exactly once (no face is
    claimed twice and no boundary face is left unclaimed),
  * the reported area equals the geometric area of those triangles.

  python3 exo_side_set_report.py mesh.e
  python3 exo_side_set_report.py mesh.e --json out.json
"""
from __future__ import print_function

import argparse
import json
import sys

import numpy as np
from netCDF4 import Dataset

SIDE_LOCAL = {1: (0, 1, 3), 2: (1, 2, 3), 3: (0, 2, 3), 4: (0, 1, 2)}


def text(row):
    return np.asarray(row).tobytes().decode("latin1").rstrip("\x00").strip()


def read_side_sets(path):
    with Dataset(path) as ds:
        xyz = np.vstack([ds.variables[c][:] for c in ("coordx", "coordy", "coordz")]).T
        conn = ds.variables["connect1"][:].astype(np.int64) - 1
        if "num_side_sets" not in ds.dimensions or not len(ds.dimensions["num_side_sets"]):
            return xyz, conn, []
        count = len(ds.dimensions["num_side_sets"])
        ids = [int(v) for v in ds.variables["ss_prop1"][:]]
        names = [text(r) for r in ds.variables["ss_names"][:]][:count]
        sets = []
        for i in range(1, count + 1):
            sets.append({
                "index": i,
                "id": ids[i - 1],
                "name": names[i - 1],
                "elem": np.asarray(ds.variables["elem_ss%d" % i][:], dtype=np.int64),
                "side": np.asarray(ds.variables["side_ss%d" % i][:], dtype=np.int64),
            })
        return xyz, conn, sets


def main(argv):
    ap = argparse.ArgumentParser(description="Audit Exodus side sets and their areas.")
    ap.add_argument("mesh")
    ap.add_argument("--json")
    args = ap.parse_args(argv)

    xyz, conn, sets = read_side_sets(args.mesh)
    if not sets:
        raise SystemExit("%s has no side sets" % args.mesh)

    # every boundary face of the volume mesh, by node triple
    all_faces = np.concatenate([conn[:, t] for t in SIDE_LOCAL.values()])
    key = np.sort(all_faces, axis=1)
    uk, inverse, counts = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    boundary_keys = {tuple(row) for row in uk[counts == 1].tolist()}

    report = {"mesh": args.mesh, "nodes": int(len(xyz)), "elements": int(len(conn)),
              "boundary_faces": len(boundary_keys), "side_sets": [], "errors": []}
    seen = {}
    for entry in sets:
        problems = []
        elems, sides = entry["elem"], entry["side"]
        if len(elems) != len(sides):
            problems.append("elem/side length mismatch")
        if elems.size and (elems.min() < 1 or elems.max() > len(conn)):
            problems.append("element id out of range")
        local = np.array([SIDE_LOCAL.get(int(s), (-1, -1, -1)) for s in sides], dtype=np.int64)
        if local.size and (local < 0).any():
            problems.append("side id outside the TET4 face table")
        triples = np.stack([conn[elems - 1, local[:, k]] for k in range(3)], axis=1)
        if triples.size and (triples.min() < 0 or triples.max() >= len(xyz)):
            problems.append("node id out of range")
        a = xyz[triples[:, 0]]
        b = xyz[triples[:, 1]]
        c = xyz[triples[:, 2]]
        area = 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)
        inside = 0
        for t in triples.tolist():
            k = tuple(sorted(t))
            if k not in boundary_keys:
                problems.append("side set references a face that is not on the volume boundary")
                break
            if k in seen:
                problems.append("face claimed by side set %r as well" % seen[k])
                break
            seen[k] = entry["name"]
            inside += 1
        report["side_sets"].append({
            "id": entry["id"], "name": entry["name"], "faces": int(len(elems)),
            "area": float(area.sum()), "on_boundary": inside, "problems": problems,
        })
        report["errors"].extend("%s: %s" % (entry["name"], p) for p in problems)

    report["total_area"] = float(sum(s["area"] for s in report["side_sets"]))
    report["claimed_boundary_faces"] = len(seen)
    report["unclaimed_boundary_faces"] = len(boundary_keys) - len(seen)
    if report["unclaimed_boundary_faces"]:
        report["errors"].append("boundary faces not claimed by any side set")
    report["passed"] = not report["errors"]

    print(json.dumps({k: report[k] for k in ("mesh", "nodes", "elements", "boundary_faces",
                                             "total_area", "claimed_boundary_faces",
                                             "unclaimed_boundary_faces", "errors", "passed")}, indent=2))
    for s in report["side_sets"]:
        print("  id=%d %-8s faces=%6d area=%.8f %s" % (s["id"], s["name"], s["faces"], s["area"],
                                                       "" if not s["problems"] else s["problems"]))
    if args.json:
        with open(args.json, "w") as fh:
            json.dump(report, fh, indent=2, sort_keys=True)
        print("report %s" % args.json)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
