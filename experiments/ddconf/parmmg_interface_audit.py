#!/usr/bin/env python3
"""Bounded, offline physical-entity counts; not a ParMMG or PDE admission."""

import argparse
from collections import Counter, defaultdict
from itertools import combinations
import hashlib
import json
import math
from pathlib import Path


class Invalid(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise Invalid(message)


def fingerprint(path):
    path = Path(path).resolve()
    data = path.read_bytes()
    return {"path": str(path), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def integer(value, minimum=0):
    require(type(value) is int and value >= minimum, "Invalid integer")
    return value


def coordinate(value):
    require(isinstance(value, list) and len(value) == 3, "Expected XYZ")
    require(all(type(x) in (int, float) and math.isfinite(x) for x in value), "Nonfinite XYZ")
    return tuple(0.0 if x == 0 else float(x) for x in value)


def volume(vertices):
    a, b, c, d = vertices
    u, v, w = ([p[i] - a[i] for i in range(3)] for p in (b, c, d))
    det = math.fsum((u[0] * (v[1]*w[2] - v[2]*w[1]),
                     -u[1] * (v[0]*w[2] - v[2]*w[0]),
                     u[2] * (v[0]*w[1] - v[1]*w[0])))
    result = abs(det) / 6.0
    require(math.isfinite(result) and result > 0, "Degenerate tetrahedron")
    return result


def area(vertices):
    a, b, c = vertices
    u, v = ([p[i] - a[i] for i in range(3)] for p in (b, c))
    cross = (u[1]*v[2]-u[2]*v[1], u[2]*v[0]-u[0]*v[2], u[0]*v[1]-u[1]*v[0])
    result = math.sqrt(math.fsum(x*x for x in cross)) / 2.0
    require(math.isfinite(result) and result > 0, "Degenerate face")
    return result


def physical_digest(entities):
    # Sorting coordinates is NUMERIC, not sorting the byte encoding of doubles.
    # hex() then encodes every float exactly, including subnormals.
    stream = [[list(map(float.hex, p)) for p in key] for key in sorted(entities)]
    return hashlib.sha256(json.dumps(stream, separators=(",", ":")).encode()).hexdigest()


def assemble(records, max_cells=20000):
    """Deduplicate declared ghosts, never duplicate owned cells or infer owners."""
    require(isinstance(records, list) and records, "No rank records")
    ranks = integer(records[0].get("ranks"), 1)
    require(ranks in (1, 2, 4), "Small probe is restricted to P1/2/4")
    require(len(records) == ranks, "Missing rank")
    seen_ranks, cells, ghost_records = set(), {}, []
    global_vertices, coordinate_ids, labels = {}, {}, {}
    dofs, phases, essential_ids = set(), set(), None
    for record in records:
        require(record.get("schema_version") == 1 and record.get("kind") ==
                "ns_exo_parmmg_interface_rank_snapshot", "Unknown snapshot schema")
        rank = integer(record.get("rank"))
        require(rank < ranks and rank not in seen_ranks and record.get("ranks") == ranks,
                "Duplicate rank or inconsistent P")
        seen_ranks.add(rank)
        phases.add(record.get("phase"))
        declared_ids = record.get("essential_face_ids", [])
        require(isinstance(declared_ids, list) and len(set(declared_ids)) == len(declared_ids),
                "Invalid essential marker list")
        ids = tuple(sorted(integer(x, 1) for x in declared_ids))
        if essential_ids is None:
            essential_ids = ids
        require(essential_ids == ids, "Different essential marker lists across ranks")
        measured = record.get("measured_p1_dofs")
        if measured is not None:
            dofs.add(integer(measured, 1))
        local = {}
        require(isinstance(record.get("vertices"), list), "Missing vertices")
        for vertex in record["vertices"]:
            point, gid = integer(vertex.get("id")), integer(vertex.get("global_id"))
            xyz = coordinate(vertex.get("xyz"))
            require(point not in local, "Duplicate local vertex ID")
            require(gid not in global_vertices or global_vertices[gid] == xyz,
                    "Shared global vertex has conflicting coordinates")
            require(xyz not in coordinate_ids or coordinate_ids[xyz] == gid,
                    "Coincident distinct global vertices are unsupported")
            local[point], global_vertices[gid], coordinate_ids[xyz] = xyz, xyz, gid

        def key(points, length):
            require(isinstance(points, list) and len(points) == length and
                    all(type(p) is int and p in local for p in points), "Bad connectivity")
            result = tuple(sorted(local[p] for p in points))
            require(len(set(result)) == length, "Repeated cell/face vertex")
            return result

        require(isinstance(record.get("cells"), list), "Missing cells")
        require(len(record["cells"]) <= max_cells, "Local cell cap exceeded")
        local_cells = set()
        for cell in record["cells"]:
            cell_key = key(cell.get("vertices"), 4)
            require(cell_key not in local_cells, "Duplicate local cell record")
            local_cells.add(cell_key)
            owner = integer(cell.get("owner"))
            require(owner < ranks and type(cell.get("owned")) is bool, "Bad cell ownership")
            if cell["owned"]:
                require(owner == rank, "Owned cell owner differs from actual rank")
                require(cell_key not in cells, "Duplicate owned tetrahedron")
                cells[cell_key] = owner
            else:
                require(owner != rank, "Ghost claims current rank as owner")
                ghost_records.append((cell_key, owner))
        require(isinstance(record.get("face_labels"), list), "Missing face-label records")
        local_faces = set()
        for face in record["face_labels"]:
            face_key = key(face.get("vertices"), 3)
            require(face_key not in local_faces, "Duplicate local face-label record")
            local_faces.add(face_key)
            marker = integer(face.get("value"), 1)
            require(face_key not in labels or labels[face_key] == marker, "Conflicting face marker")
            labels[face_key] = marker
    require(seen_ranks == set(range(ranks)) and len(phases) == 1 and
            next(iter(phases)) in ("before", "adapted", "overlap"), "Rank/phase coverage differs")
    require(0 < len(cells) <= max_cells, "Global owned-cell cap exceeded")
    require(len(dofs) <= 1 and (not dofs or all(r.get("measured_p1_dofs") is not None
                                             for r in records)), "Inconsistent actual P1 DOF measurement")
    for cell_key, owner in ghost_records:
        require(cells.get(cell_key) == owner, "Ghost lacks its matching global owned tetrahedron")
    faces, edges, vertices = defaultdict(list), set(), set()
    volumes = []
    for cell_key, owner in cells.items():
        volumes.append(volume(cell_key))
        vertices.update(cell_key)
        edges.update(combinations(cell_key, 2))
        for face in combinations(cell_key, 3):
            faces[face].append(owner)
    require(set(global_vertices.values()) == vertices, "Unreferenced snapshot vertex")
    require(all(len(owners) in (1, 2) for owners in faces.values()), "Nonmanifold face incidence")
    require(all(face in faces and len(faces[face]) == 1 for face in labels),
            "Face label is absent from the mesh or is not a physical boundary")
    boundary = {f for f, owners in faces.items() if len(owners) == 1}
    require(set(labels) == boundary, "Incomplete physical Face Sets coverage")
    interface = {f: frozenset(owners) for f, owners in faces.items()
                 if len(owners) == 2 and owners[0] != owners[1]}
    interface_edges = {e for f in interface for e in combinations(f, 2)}
    interface_vertices = {v for f in interface for v in f}
    marker_counts = Counter(labels.values())
    marker_areas = {str(marker): math.fsum(area(f) for f, value in labels.items() if value == marker)
                    for marker in sorted(marker_counts)}
    essential = {v for f, marker in labels.items() if marker in essential_ids for v in f}
    predicted = 4*len(vertices) - 3*len(essential)
    measured = next(iter(dofs)) if dofs else None
    if measured is not None:
        require(measured == predicted, "Actual probe P1 DOF differs from physical boundary-union count")
    return {"ranks": ranks, "phase": next(iter(phases)), "cells": cells, "vertices": vertices,
            "edges": edges, "faces": faces, "labels": labels, "interface": interface,
            "interface_edges": interface_edges, "interface_vertices": interface_vertices,
            "counts": {"owned_tetrahedra": len(cells), "ghost_records": len(ghost_records),
                       "vertices": len(vertices), "edges": len(edges), "faces": len(faces),
                       "boundary_faces": len(boundary), "partition_faces": len(interface),
                       "partition_edges": len(interface_edges), "partition_vertices": len(interface_vertices),
                       "owned_cells_per_rank": [sum(owner == r for owner in cells.values()) for r in range(ranks)],
                       "physical_face_labels": {str(k): marker_counts[k] for k in sorted(marker_counts)},
                       "boundary_area_by_label": marker_areas, "total_volume": math.fsum(volumes),
                       "essential_vertices": len(essential), "probe_p1_dofs_measured": measured,
                       "probe_p1_dofs_from_physical_union": predicted}}


def compare(before, after):
    require(before["ranks"] == after["ranks"], "P differs between snapshots")
    old, new = before["interface"], after["interface"]
    retained_faces = set(old) & set(after["faces"])
    retained_interface = set(old) & set(new)
    retained_edges = before["interface_edges"] & after["edges"]
    retained_vertices = before["interface_vertices"] & after["vertices"]
    same_rank_sets = sum(old[f] == new[f] for f in retained_interface)
    retained_cells = set(before["cells"]) & set(after["cells"])
    old_markers, new_markers = set(before["labels"].values()), set(after["labels"].values())
    preserved = (len(retained_faces) == len(old) and len(retained_interface) == len(old)
                 and len(retained_edges) == len(before["interface_edges"])
                 and len(retained_vertices) == len(before["interface_vertices"])
                 and same_rank_sets == len(old))
    return {"schema_version": 1, "kind": "ns_exo_parmmg_interface_comparison", "passed": True,
            "scope": "bounded_exhaustive_coordinate_keyed_owned_cell_face_incidence",
            "before": before["counts"], "after": after["counts"],
            "observations": {"original_partition_faces_found_as_any_face": len(retained_faces),
                             "original_partition_faces_still_partition_faces": len(retained_interface),
                             "original_partition_edges_found_as_any_edge": len(retained_edges),
                             "original_partition_vertices_found_exactly": len(retained_vertices),
                             "retained_partition_faces_with_same_rank_sets": same_rank_sets,
                             "original_tetrahedra_found_exactly": len(retained_cells),
                             "retained_tetrahedra_with_same_owner_rank": sum(
                                 before["cells"][c] == after["cells"][c] for c in retained_cells),
                             "physical_marker_values_preserved": old_markers == new_markers,
                             "same_partition_entities_and_rank_sets_observed": preserved},
            "physical_tet_coordinate_sha256": {"before": physical_digest(before["cells"]),
                                                "after": physical_digest(after["cells"])},
            "required_entity_flags": {"status": "not_observed",
                                      "reason": "PETSc ParMMG adapter discards returned required arrays"},
            "pde_qualified": False, "performance_qualified": False,
            "limitations": ["Exact coordinate keys measure survival, not moved-versus-deleted point identity.",
                            "Physical marker-set equality alone does not prove face or geometry equality.",
                            "Probe P1 DOF is a separate PETSc boundary-union measurement, not a production PDE run.",
                            "passed means complete valid counting, not that interface preservation was observed."]}


def read_snapshot(directory, phase):
    files = sorted(Path(directory).glob(phase + "-rank-*.json"))
    require(0 < len(files) <= 4, "Missing or excessive rank files")
    records = []
    for p in files:
        require(p.stat().st_size <= 32*1024*1024, "Rank JSON exceeds bounded limit")
        records.append(json.loads(p.read_bytes()))
    result = assemble(records)
    require(result["phase"] == phase, "Snapshot payload phase differs from requested phase")
    return result, [fingerprint(p) for p in files]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--after", choices=("adapted", "overlap"), default="adapted")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    before, first = read_snapshot(args.directory, "before")
    after, second = read_snapshot(args.directory, args.after)
    result = compare(before, after)
    result["snapshot_files"] = first + second
    result["audit_source"] = fingerprint(__file__)
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"passed": True, "output": fingerprint(args.output),
                      "interface_observations": result["observations"]}))


if __name__ == "__main__":
    main()
