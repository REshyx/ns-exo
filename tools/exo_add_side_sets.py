#!/usr/bin/env python3
"""Add Exodus side sets (boundary faces) to a TET4 mesh that only carries node sets.

IOSS/VTK exports used for this project tag boundary nodes (`node_wall`,
`node_inlet`, `node_side2`, ...) and write the nodal boundary normal field, but
some exports omit the matching side sets.  The solver binds boundary roles to
Exodus SIDE sets by (name, numeric id), so the side sets have to exist.

  python3 exo_add_side_sets.py in.e out.e
  python3 exo_add_side_sets.py in.e out.e --first-id 63 --report report.json

Every node set named `node_<NAME>` becomes a side set named `<NAME>` whose faces
are the boundary faces with all three nodes inside that node set.  The Exodus
TET4 side numbering used here is

    side 1 -> local nodes 1,2,4    side 3 -> local nodes 1,3,4
    side 2 -> local nodes 2,3,4    side 4 -> local nodes 1,2,3

which is the table measured on geometry/patient/cm/clipAndRemeshFine1_cm.e:
that mesh carries both node and side sets, and this mapping reproduces every
one of its 61 side sets exactly.

The tool also normalizes connect1:elem_type to TET4 for the reference PETSc
Exodus reader, and refuses to write when the boundary faces do not partition
exactly over the node sets.  `--report` writes the per-set face count, area and
the closure checks as JSON so a run can be audited later.
"""
from __future__ import print_function

import argparse
import json
import os
import shutil
import sys

import numpy as np
from netCDF4 import Dataset

# Exodus TET4 side id -> 0-based local node positions.
SIDE_LOCAL = {1: (0, 1, 3), 2: (1, 2, 3), 3: (0, 2, 3), 4: (0, 1, 2)}
LEN_NAME = 33


def text(row):
    return np.asarray(row).tobytes().decode("latin1").rstrip("\x00").strip()


def boundary_faces(conn):
    """Return (elem_numbers, side_ids, node_triples) for every face used exactly once."""
    n_elem = len(conn)
    faces = np.empty((4 * n_elem, 3), dtype=np.int64)
    elem_of = np.empty(4 * n_elem, dtype=np.int64)
    side_of = np.empty(4 * n_elem, dtype=np.int64)
    at = 0
    for side, local in SIDE_LOCAL.items():
        faces[at:at + n_elem] = conn[:, local]
        elem_of[at:at + n_elem] = np.arange(n_elem)
        side_of[at:at + n_elem] = side
        at += n_elem
    key = np.sort(faces, axis=1)
    _, inverse, counts = np.unique(key, axis=0, return_inverse=True, return_counts=True)
    keep = counts[inverse] == 1
    return elem_of[keep], side_of[keep], faces[keep]


def triangle_areas(xyz, triples):
    a = xyz[triples[:, 0]]
    b = xyz[triples[:, 1]]
    c = xyz[triples[:, 2]]
    return 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)


def add_side_sets(path, groups):
    """Write ss_* structures onto an existing Exodus file (in place)."""
    with Dataset(path, "a") as ds:
        existing = ds.dimensions.get("num_side_sets")
        if existing is not None and len(existing):
            raise SystemExit("refusing to overwrite existing side sets in %s" % path)
        ds.createDimension("num_side_sets", len(groups))
        status = ds.createVariable("ss_status", "i4", ("num_side_sets",))
        prop1 = ds.createVariable("ss_prop1", "i4", ("num_side_sets",))
        prop1.setncattr("name", "ID")
        names = ds.createVariable("ss_names", "S1", ("num_side_sets", "len_name"))
        for i, group in enumerate(groups, start=1):
            dim = "num_side_ss%d" % i
            ds.createDimension(dim, len(group["elem"]))
            elem_var = ds.createVariable("elem_ss%d" % i, "i4", (dim,))
            side_var = ds.createVariable("side_ss%d" % i, "i4", (dim,))
            elem_var[:] = np.asarray(group["elem"], dtype=np.int32)
            side_var[:] = np.asarray(group["side"], dtype=np.int32)
        status[:] = np.ones(len(groups), dtype=np.int32)
        prop1[:] = np.asarray([g["id"] for g in groups], dtype=np.int32)
        padded = np.zeros((len(groups), LEN_NAME), dtype="S1")
        for i, group in enumerate(groups):
            encoded = group["name"].encode("ascii")
            if len(encoded) >= LEN_NAME:
                raise SystemExit("side set name too long: %s" % group["name"])
            padded[i, :len(encoded)] = np.frombuffer(encoded, dtype="S1")
        names[:] = padded


def normalize_elem_type(path):
    with Dataset(path, "a") as ds:
        var = ds.variables["connect1"]
        old = getattr(var, "elem_type", "")
        var.setncattr("elem_type", "TET4")
    return old


def main(argv):
    ap = argparse.ArgumentParser(description="Add Exodus side sets from node sets.")
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--first-id", type=int, default=63,
                    help="numeric id of the first side set; the wall set is written first (default 63)")
    ap.add_argument("--wall", default="node_wall", help="node set written first so ids follow the wall")
    ap.add_argument("--rename", action="append", default=[], metavar="OLD=NEW",
                    help="rename a derived side set, e.g. inlet=inlet1 (repeatable)")
    ap.add_argument("--report", help="write a JSON audit report here")
    args = ap.parse_args(argv)

    src, dst = os.path.abspath(args.src), os.path.abspath(args.dst)
    if src == dst:
        raise SystemExit("refusing to overwrite the source mesh")
    if not os.path.isfile(src):
        raise SystemExit("missing input mesh: %s" % src)

    with Dataset(src) as ds:
        xyz = np.vstack([ds.variables[c][:] for c in ("coordx", "coordy", "coordz")]).T
        conn = ds.variables["connect1"][:].astype(np.int64) - 1
        if "num_side_sets" in ds.dimensions:
            raise SystemExit("%s already has side sets" % src)
        if "ns_names" not in ds.variables:
            raise SystemExit("%s has no node sets" % src)
        ns_names = [text(r) for r in ds.variables["ns_names"][:]]
        node_sets = {}
        for i, name in enumerate(ns_names):
            node_sets[name] = np.asarray(ds.variables["node_ns%d" % (i + 1)][:], dtype=np.int64) - 1

    order = ([args.wall] if args.wall in node_sets else []) + [n for n in ns_names if n != args.wall]
    renames = {}
    for entry in args.rename:
        if "=" not in entry:
            raise SystemExit("--rename expects OLD=NEW, got %r" % entry)
        old, new = entry.split("=", 1)
        renames[old] = new
    elem, side, triple = boundary_faces(conn)
    area = triangle_areas(xyz, triple)

    n_nodes = len(xyz)
    claims = np.zeros(len(elem), dtype=np.int64)
    groups = []
    report = {
        "source": src,
        "destination": dst,
        "nodes": int(n_nodes),
        "elements": int(len(conn)),
        "boundary_faces": int(len(elem)),
        "total_area_cm2": float(area.sum()),
        "side_sets": [],
    }
    for index, node_set in enumerate(order):
        members = np.zeros(n_nodes, dtype=bool)
        members[node_sets[node_set]] = True
        mask = members[triple[:, 0]] & members[triple[:, 1]] & members[triple[:, 2]]
        claims += mask.astype(np.int64)
        name = node_set[5:] if node_set.startswith("node_") else node_set
        name = renames.get(name, name)
        groups.append({"name": name, "id": args.first_id + index,
                       "elem": (elem[mask] + 1).tolist(), "side": side[mask].tolist()})
        report["side_sets"].append({
            "node_set": node_set, "side_set": name, "id": args.first_id + index,
            "node_count": int(len(node_sets[node_set])),
            "faces": int(mask.sum()), "area_cm2": float(area[mask].sum()),
        })

    closure = {
        "faces": int(len(elem)),
        "assigned": int((claims > 0).sum()),
        "unassigned": int((claims == 0).sum()),
        "unassigned_area_cm2": float(area[claims == 0].sum()),
        "faces_in_multiple_sets": int((claims > 1).sum()),
    }
    closure["passed"] = bool(closure["unassigned"] == 0 and closure["faces_in_multiple_sets"] == 0)
    report["closure"] = closure
    if not closure["passed"]:
        print(json.dumps(closure, indent=2))
        raise SystemExit("boundary faces do not partition over the node sets")

    shutil.copy2(src, dst)
    add_side_sets(dst, groups)
    report["elem_type_from"] = normalize_elem_type(dst)

    with Dataset(dst) as ds:
        ids = [int(v) for v in ds.variables["ss_prop1"][:]]
        written = [text(r) for r in ds.variables["ss_names"][:]]
        counts = [len(ds.dimensions["num_side_ss%d" % i]) for i in range(1, len(groups) + 1)]
    report["readback"] = {"ids": ids, "names": written, "faces": counts}
    if counts != [len(g["elem"]) for g in groups]:
        raise SystemExit("readback face counts differ from what was written")

    print(json.dumps({"side_sets": report["side_sets"], "closure": closure}, indent=2))
    print("wrote %s  (elem_type %r -> 'TET4')" % (dst, report["elem_type_from"]))
    if args.report:
        with open(args.report, "w") as fh:
            json.dump(report, fh, indent=2, sort_keys=True)
        print("report %s" % args.report)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
