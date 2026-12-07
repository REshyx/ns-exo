#!/usr/bin/env python3
"""Refine a 1D centreline graph to a target coarse degree-of-freedom count.

The graph format used by the solver (`-centerline`) is

    n_points n_segments n_terminals
    x y z radius                      (n_points lines)
    a b                               (n_segments lines, 0-based)
    point_index name inlet_flag       (n_terminals lines)

The 1D Stokes coarse space has one velocity and one pressure DOF per point plus
one velocity DOF per terminal (junction legs are split), i.e.

    coarse_dofs = 2 * n_points + n_terminals

So "refine to 1809 DOF" means "refine to 902 points" for a 5-terminal graph.
Refinement only subdivides existing segments: every original point keeps its
index and every terminal keeps pointing at its original point, so the topology
and the terminal/side-set assignment are untouched.  Only the axial resolution
changes -- which is exactly the axis the Act 3 ladder needs to vary.

Extra subdivisions are given to the longest segments so that the refined
element lengths stay as even as possible.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path


def read_graph(path: Path):
    lines = path.read_text(encoding="utf-8").splitlines()
    i = 0
    header = None
    comments = []
    while i < len(lines):
        text = lines[i].strip()
        if text.startswith("#"):
            comments.append(text)
            i += 1
            continue
        if text:
            header = [int(v) for v in text.split()]
            i += 1
            break
        i += 1
    if header is None or len(header) != 3:
        raise SystemExit(f"{path}: missing 'n_points n_segments n_terminals' header")
    n_points, n_segments, n_terminals = header

    points = []
    for _ in range(n_points):
        while i < len(lines) and not lines[i].strip():
            i += 1
        values = [float(v) for v in lines[i].split()]
        if len(values) != 4:
            raise SystemExit(f"{path}: point line {i + 1} does not have x y z radius")
        points.append(tuple(values))
        i += 1

    segments = []
    for _ in range(n_segments):
        while i < len(lines) and not lines[i].strip():
            i += 1
        values = [int(v) for v in lines[i].split()]
        if len(values) != 2:
            raise SystemExit(f"{path}: segment line {i + 1} does not have two indices")
        segments.append(tuple(values))
        i += 1

    terminals = []
    for _ in range(n_terminals):
        while i < len(lines) and not lines[i].strip():
            i += 1
        values = lines[i].split()
        if len(values) != 3:
            raise SystemExit(f"{path}: terminal line {i + 1} does not have index name flag")
        terminals.append((int(values[0]), values[1], int(values[2])))
        i += 1

    return comments, points, segments, terminals


def segment_length(points, a, b) -> float:
    ax, ay, az = points[a][:3]
    bx, by, bz = points[b][:3]
    return math.dist((ax, ay, az), (bx, by, bz))


def refine(points, segments, terminals, target_points: int):
    if target_points < len(points):
        raise SystemExit(f"target {target_points} points is below the source {len(points)}")
    extra = target_points - len(points)
    if extra == 0:
        return list(points), list(segments)

    lengths = [segment_length(points, a, b) for a, b in segments]
    order = sorted(range(len(segments)), key=lambda k: lengths[k], reverse=True)
    base, remainder = divmod(extra, len(segments))
    per_segment = [base] * len(segments)
    for k in order[:remainder]:
        per_segment[k] += 1

    new_points = list(points)
    new_segments = []
    for (a, b), count, length in zip(segments, per_segment, lengths):
        if count == 0:
            new_segments.append((a, b))
            continue
        ax, ay, az, ar = points[a]
        bx, by, bz, br = points[b]
        previous = a
        for step in range(1, count + 1):
            t = step / (count + 1)
            index = len(new_points)
            new_points.append((
                ax + (bx - ax) * t,
                ay + (by - ay) * t,
                az + (bz - az) * t,
                ar + (br - ar) * t,
            ))
            new_segments.append((previous, index))
            previous = index
        new_segments.append((previous, b))

    return new_points, new_segments


def write_graph(path: Path, comments, points, segments, terminals, source: Path, target_dof: int, target_points: int):
    out = [f"# refined from {source.name} by tools/centerline_refine.py",
           f"# target {target_dof} coarse DOFs = 2*{target_points} points + {len(terminals)} terminals",
           f"# original point indices and terminal indices preserved; segments subdivided only"]
    out.extend(comments)
    out.append(f"{len(points)} {len(segments)} {len(terminals)}")
    for x, y, z, r in points:
        out.append(f"{x:.10g} {y:.10g} {z:.10g} {r:.10g}")
    for a, b in segments:
        out.append(f"{a} {b}")
    for index, name, flag in terminals:
        out.append(f"{index} {name} {flag}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def report(points, segments, terminals, target_dof: int):
    lengths = [segment_length(points, a, b) for a, b in segments]
    total = 2 * len(points) + len(terminals)
    print(f"points={len(points)} segments={len(segments)} terminals={len(terminals)} coarse_dofs={total}")
    print(f"segment length cm: min={min(lengths):.6f} median={sorted(lengths)[len(lengths)//2]:.6f} max={max(lengths):.6f}")
    print(f"arclength cm: {sum(lengths):.4f}")
    if total != target_dof:
        raise SystemExit(f"refined graph has {total} DOFs, expected {target_dof}")
    for index, name, _flag in terminals:
        if index >= len(points):
            raise SystemExit(f"terminal {name} points at missing index {index}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--target-dof", type=int, required=True,
                        help="coarse DOFs of the refined graph; must satisfy 2*points + terminals")
    parser.add_argument("--target-points", type=int,
                        help="override the point count derived from --target-dof")
    args = parser.parse_args(argv)

    comments, points, segments, terminals = read_graph(args.source)
    n_term = len(terminals)
    if args.target_points is not None:
        target_points = args.target_points
        target_dof = 2 * target_points + n_term
    else:
        remainder = (args.target_dof - n_term) % 2
        if remainder:
            raise SystemExit(f"--target-dof {args.target_dof} is not reachable with {n_term} terminals")
        target_points = (args.target_dof - n_term) // 2
        target_dof = args.target_dof

    new_points, new_segments = refine(points, segments, terminals, target_points)
    write_graph(args.output, comments, new_points, new_segments, terminals, args.source, target_dof, target_points)
    print(f"wrote {args.output}")
    report(new_points, new_segments, terminals, target_dof)
    return 0


if __name__ == "__main__":
    sys.exit(main())
