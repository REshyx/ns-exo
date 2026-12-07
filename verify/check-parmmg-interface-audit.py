#!/usr/bin/env python3
"""Local analytic grid controls. No ParMMG execution, MPI, or PDE qualification."""

import argparse
import copy
from collections import defaultdict
from itertools import combinations, permutations
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("interface_audit", ROOT / "experiments/ddconf/parmmg_interface_audit.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def grid(n, ranks, phase="before", ghosts=False):
    assert n % 2 == 0 and ranks in (1, 2, 4)
    points = {(i, j, k): (i + (n+1)*(j + (n+1)*k), [i/n, j/n, k/n])
              for i in range(n+1) for j in range(n+1) for k in range(n+1)}
    by_gid = {v[0]: v[1] for v in points.values()}
    tets, faces = [], defaultdict(list)
    for i in range(n):
        for j in range(n):
            for k in range(n):
                owner = 0 if ranks == 1 else (int(i >= n//2) if ranks == 2 else
                                               2*int(i >= n//2) + int(j >= n//2))
                for order in permutations(range(3)):
                    q = [i, j, k]
                    ids = [points[tuple(q)][0]]
                    for axis in order:
                        q[axis] += 1
                        ids.append(points[tuple(q)][0])
                    cell = {"vertices": ids, "owner": owner, "owned": True}
                    tets.append(cell)
                    for face in combinations(sorted(ids), 3):
                        faces[face].append(len(tets)-1)
    per_rank = [[copy.deepcopy(c) for c in tets if c["owner"] == r] for r in range(ranks)]
    if ghosts:
        extra = [set() for _ in range(ranks)]
        for cell_ids in faces.values():
            if len(cell_ids) == 2:
                a, b = (tets[c] for c in cell_ids)
                if a["owner"] != b["owner"]:
                    extra[a["owner"]].add(cell_ids[1])
                    extra[b["owner"]].add(cell_ids[0])
        for rank in range(ranks):
            for index in sorted(extra[rank]):
                c = copy.deepcopy(tets[index]);c["owned"] = False;per_rank[rank].append(c)
    labels = []
    for f, incident in faces.items():
        if len(incident) != 1:
            continue
        xyz = [by_gid[v] for v in f]
        marker = next(2*axis + value + 1 for axis in range(3) for value in (0, 1)
                      if all(p[axis] == value for p in xyz))
        labels.append({"vertices": list(f), "value": marker})
    records = []
    for rank, cells in enumerate(per_rank):
        used = {v for c in cells for v in c["vertices"]}
        records.append({"schema_version": 1, "kind": "ns_exo_parmmg_interface_rank_snapshot",
                        "rank": rank, "ranks": ranks, "phase": phase,
                        "vertices": [{"id": g, "global_id": g, "xyz": by_gid[g]} for g in sorted(used)],
                        "cells": cells, "face_labels": [f for f in labels if set(f["vertices"]) <= used and
                             any(set(f["vertices"]) <= set(c["vertices"]) for c in cells)],
                        "essential_face_ids": [1, 3],
                        "measured_p1_dofs": None})
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    checks = []

    def check(name, condition):
        if not condition:
            raise AssertionError(name)
        checks.append(name)

    def refused(name, records):
        try:
            audit.assemble(records)
        except audit.Invalid:
            checks.append(name)
        else:
            raise AssertionError(name)

    rows = []
    for n in (2, 4, 6):
        for ranks in (1, 2, 4):
            before = audit.assemble(grid(n, ranks))
            after = audit.assemble(grid(n, ranks, "overlap", True))
            result = audit.compare(before, after)
            c = before["counts"]
            expected_faces = (0 if ranks == 1 else 2*n*n if ranks == 2 else 4*n*n)
            expected_vertices = (0 if ranks == 1 else (n+1)**2 if ranks == 2 else
                                 2*(n+1)**2-(n+1))
            expected_edges = (0 if ranks == 1 else 3*n*n+2*n if ranks == 2 else
                              2*(3*n*n+2*n)-n)
            check("analytic_grid_counts_n%d_p%d" % (n, ranks),
                  c["owned_tetrahedra"] == 6*n**3 and c["vertices"] == (n+1)**3 and
                  c["partition_faces"] == expected_faces and c["partition_vertices"] == expected_vertices
                  and c["partition_edges"] == expected_edges and
                  abs(c["total_volume"]-1) < 1e-14 and c["boundary_faces"] == 12*n*n)
            check("owned_ghost_union_n%d_p%d" % (n, ranks),
                  after["counts"]["owned_tetrahedra"] == c["owned_tetrahedra"] and
                  result["observations"]["same_partition_entities_and_rank_sets_observed"] and
                  result["physical_tet_coordinate_sha256"]["before"] ==
                  result["physical_tet_coordinate_sha256"]["after"])
            rows.append({"n": n, "ranks": ranks, "counts": c,
                         "ghost_records_after_overlap": after["counts"]["ghost_records"]})
    base = grid(4, 4)
    x = copy.deepcopy(base);x.pop();refused("missing_rank", x)
    x = copy.deepcopy(base);x[1]["rank"] = 0;refused("duplicate_rank", x)
    x = copy.deepcopy(base);x[0]["cells"].append(copy.deepcopy(x[0]["cells"][0]));refused("duplicate_local_owned", x)
    x = copy.deepcopy(base);x[0]["cells"][0]["owner"] = 1;refused("wrong_owned_rank", x)
    x = copy.deepcopy(base);x[0]["vertices"][0]["xyz"][0] = float("nan");refused("nonfinite_coordinate", x)
    x = copy.deepcopy(base);x[0]["cells"][0]["vertices"][0] = -5;refused("invalid_connectivity", x)
    x = copy.deepcopy(base);x[0]["cells"][0]["vertices"][0] = x[0]["cells"][0]["vertices"][1];refused("duplicate_tet_vertex", x)
    x = copy.deepcopy(base);x[0]["face_labels"].append(copy.deepcopy(x[0]["face_labels"][0]));refused("duplicate_local_face", x)
    x = copy.deepcopy(base)
    for r in x:
        r["face_labels"] = []
    refused("missing_boundary_labels", x)
    x = copy.deepcopy(base);x[0]["measured_p1_dofs"] = 7;refused("partial_dof_observation", x)
    x = copy.deepcopy(base)
    for r in x:r["measured_p1_dofs"] = 7
    refused("incorrect_dof_observation", x)
    x = grid(4, 4, "overlap", True)
    ghost = next(c for c in x[0]["cells"] if not c["owned"]);ghost["owner"] = (ghost["owner"]+1)%4
    refused("bad_ghost_owner", x)
    x = copy.deepcopy(base)
    shared = next(g for g in {v["global_id"] for v in x[0]["vertices"]} &
                  {v["global_id"] for v in x[1]["vertices"]})
    changed = next(v for v in x[1]["vertices"] if v["global_id"] == shared)
    changed["xyz"] = [changed["xyz"][0] + .01] + changed["xyz"][1:]
    refused("shared_coordinate_conflict", x)
    x = copy.deepcopy(base)
    for r in x:
        for v in r["vertices"]:v["global_id"] += 100000
        for v in r["vertices"]:v["id"] += 200000
        for c in r["cells"]:c["vertices"] = [p+200000 for p in c["vertices"]]
        for f in r["face_labels"]:f["vertices"] = [p+200000 for p in f["vertices"]]
    check("local_global_renumbering_does_not_change_geometry",
          audit.compare(audit.assemble(base), audit.assemble(x))["observations"]
          ["same_partition_entities_and_rank_sets_observed"])
    x = copy.deepcopy(base)
    for r in x:
        for v in r["vertices"]:
            if v["xyz"][0] == .5:v["xyz"][0] += .03125
    observed = audit.compare(audit.assemble(base), audit.assemble(x))
    check("moved_interface_is_reported_not_assumed_locked", not observed["observations"]
          ["same_partition_entities_and_rank_sets_observed"] and
          observed["observations"]["original_partition_vertices_found_exactly"] <
          observed["before"]["partition_vertices"])
    x = copy.deepcopy(base)
    for r in x:
        r["rank"] = (r["rank"]+1)%4
        for c in r["cells"]:c["owner"] = (c["owner"]+1)%4
    observed = audit.compare(audit.assemble(base), audit.assemble(x))
    check("repartitioned_geometry_is_separate_from_interface_rank_sets",
          observed["observations"]["original_partition_faces_found_as_any_face"] ==
          observed["before"]["partition_faces"] and not observed["observations"]
          ["same_partition_entities_and_rank_sets_observed"])
    check("partition_coordinate_numeric_order_is_not_double_byte_order",
          sorted([(-1., 0., 0.), (-2., 0., 0.), (1., 0., 0.)])[0][0] == -2.)
    result = {"schema_version": 1, "kind": "ns_exo_parmmg_interface_audit_local_controls",
              "passed": True, "checks": checks, "check_count": len(checks), "analytic_grids": rows,
              "scope": "synthetic_coordinate_incidence_counter_only", "actual_mpi_executed": False,
              "parmmg_executed": False, "pde_qualified": False, "performance_qualified": False,
              "sources": [audit.fingerprint(__file__), audit.fingerprint(audit.__file__)]}
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as f:
            json.dump(result, f, indent=2, allow_nan=False);f.write("\n")
    print(json.dumps({"passed": True, "checks": len(checks), "synthetic_grids": len(rows)}))


if __name__ == "__main__":
    main()
