#!/usr/bin/env python3
"""Measure branch lengths, tortuosity and undirected junction angles in an ns-exo centerline tree."""
import argparse
from collections import Counter
import hashlib
import itertools
import json
import math
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def parse_graph(raw):
    rows = [line.split() for line in raw.decode("utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")]
    vertices, edges, terminals = map(int, rows[0])
    require(vertices >= 2 and edges == vertices - 1 and len(rows) == 1 + vertices + edges + terminals,
            "Expected a tree with the declared point, edge and terminal records")
    points = [tuple(map(float, values)) for values in rows[1:1 + vertices]]
    require(all(len(p) == 4 and all(map(math.isfinite, p)) and p[3] > 0 for p in points), "Invalid xyz or radius")
    adjacency = [set() for _ in points]
    for record in rows[1 + vertices:1 + vertices + edges]:
        a, b = map(int, record)
        require(0 <= a < vertices and 0 <= b < vertices and a != b and b not in adjacency[a], "Invalid or repeated edge")
        adjacency[a].add(b)
        adjacency[b].add(a)
    labels = {}
    for ident, label, flag in rows[1 + vertices + edges:]:
        v = int(ident)
        require(v not in labels and flag in ("0", "1") and 0 <= v < vertices, "Invalid terminal record")
        labels[v] = (label, flag == "1")
    require(set(labels) == {i for i, neighbors in enumerate(adjacency) if len(neighbors) == 1}, "Terminal list differs from tree leaves")
    seen = {0}
    stack = [0]
    while stack:
        neighbors = adjacency[stack.pop()] - seen
        stack.extend(neighbors)
        seen.update(neighbors)
    require(len(seen) == vertices, "Disconnected graph")
    return points, adjacency, labels


def branch_paths(adjacency):
    paths = []
    anchors = [v for v, neighbors in enumerate(adjacency) if len(neighbors) != 2]
    for start in anchors:
        for neighbor in sorted(adjacency[start]):
            path = [start, neighbor]
            while len(adjacency[path[-1]]) == 2:
                path.append(next(iter(adjacency[path[-1]] - {path[-2]})))
            if start < path[-1]:
                paths.append(path)
    require(sum(len(path) - 1 for path in paths) == sum(map(len, adjacency)) // 2, "Compressed branches do not cover the tree")
    return paths


def distribution(values):
    ordered = sorted(values)
    if not ordered:
        return {"n": 0}
    def quantile(fraction):
        index = fraction * (len(ordered) - 1)
        lower = math.floor(index)
        weight = index - lower
        return (1 - weight) * ordered[lower] + weight * ordered[math.ceil(index)]
    return {"n": len(ordered), **{name: quantile(fraction) for name, fraction in
            (("min", 0), ("q25", .25), ("median", .5), ("q75", .75), ("max", 1))}}


def outward_unit(path, xyz, distance):
    remaining = distance
    origin = xyz[path[0]]
    for a, b in zip(path, path[1:]):
        length = math.dist(xyz[a], xyz[b])
        if length > 0 and remaining <= length:
            offset = tuple(x + (y - x) * remaining / length - base for x, y, base in zip(xyz[a], xyz[b], origin))
            norm = math.hypot(*offset)
            return tuple(v / norm for v in offset) if norm > 0 else None
        remaining -= length
    return None


def analyze(raw, unit):
    points, adjacency, labels = parse_graph(raw)
    xyz, radii = [p[:3] for p in points], [p[3] for p in points]
    paths = branch_paths(adjacency)
    branches = []
    outgoing = {}
    for path in paths:
        lengths = [math.dist(xyz[a], xyz[b]) for a, b in zip(path, path[1:])]
        arc = math.fsum(lengths)
        chord = math.dist(xyz[path[0]], xyz[path[-1]])
        require(arc > 0 and chord > 0, "A branch has zero arclength or chord")
        branches.append({"vertices": [path[0], path[-1]], "edges": len(path) - 1,
                         "length": arc, "chord": chord, "tortuosity": arc / chord,
                         "min_radius": min(radii[i] for i in path), "max_radius": max(radii[i] for i in path)})
        outgoing.setdefault(path[0], []).append(path)
        outgoing.setdefault(path[-1], []).append(path[::-1])
    junctions = sorted(v for v in outgoing if len(adjacency[v]) == 3)
    angle_summaries = {}
    for multiple in (1, 2):
        angle_rows, omitted = [], []
        for v in junctions:
            rays = [outward_unit(path, xyz, multiple * radii[v]) for path in outgoing[v]]
            if any(ray is None for ray in rays):
                omitted.append(v)
                continue
            angles = []
            for u, w in itertools.combinations(rays, 2):
                cosine = math.fsum(x * y for x, y in zip(u, w))
                angles.append(math.degrees(math.acos(max(-1.0, min(1.0, cosine)))))
            angle_rows.append({"vertex": v, "sorted_pair_angles_deg": sorted(angles)})
        angle_summaries[str(multiple)] = {
            "complete_junctions": len(angle_rows), "unmeasurable_vertices": omitted, "junctions": angle_rows,
            "smallest_pair_angle_deg": distribution([row["sorted_pair_angles_deg"][0] for row in angle_rows])}
    angle_by_vertex = [{row["vertex"]: row["sorted_pair_angles_deg"][0] for row in angle_summaries[k]["junctions"]} for k in ("1", "2")]
    at_one, at_two = angle_by_vertex
    return {"schema_version": 1, "kind": "ns_exo_centerline_morphology", "coordinate_and_radius_unit": unit,
            "graph": {"vertices": len(points), "edges": len(points) - 1, "degree_counts": dict(Counter(map(len, adjacency))),
                      "inlets": sum(flag for _, flag in labels.values()), "outlets": sum(not flag for _, flag in labels.values())},
            "branches": branches, "branch_length": distribution([v["length"] for v in branches]),
            "branch_tortuosity": distribution([v["tortuosity"] for v in branches]), "sampled_radius": distribution(radii),
            "terminal_sample_diameter": {kind: distribution([2 * radii[v] for v, (_, incoming) in labels.items() if incoming == selected])
                                         for kind, selected in (("inlet", True), ("outlet", False))},
            "junction_angles_by_radius_offset": angle_summaries,
            "paired_min_angle_change_two_radii_minus_one_deg": distribution([at_two[v] - at_one[v] for v in at_one.keys() & at_two.keys()]),
            "definitions": {"branch": "Maximal path with degree-two interior, counted once.",
                            "tortuosity": "Polyline arclength divided by Euclidean endpoint distance.",
                            "angles": "Three undirected outward rays, ending at 1 or 2 junction radii along each polyline. All three must exist.",
                            "radius": "Stored centerline sample radius. Endpoint diameters equal twice the stored radius.",
                            "distribution": "Unweighted across the indicated records, with linearly interpolated sample quantiles."}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--graph", type=Path, required=True)
    parser.add_argument("--length-unit", choices=("cm", "mm"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data = args.graph.read_bytes()
    result = analyze(data, args.length_unit)
    result["source"] = {"path": str(args.graph.resolve()), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(result, out, indent=2, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main()
