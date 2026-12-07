"""Plot the prescribed surface, interior points and optional edges of a matched E6 group."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection, PolyCollection
import numpy as np

from e6_construction_summary import Originals
from e6_geometry import require


def geometry(files, row):
    record, _ = files.document(row["record"]["path"], row["record"])
    ref = record["input"]["backend_input"]
    raw, _ = files.read(ref["path"], ref)
    lines = raw.splitlines()
    n, f, e = map(int, lines[0].split())
    require(len(lines) == n+f+e+1 and n == row["coarse_vertices"], "Unexpected backend input")
    points = np.array([tuple(map(float, line.split())) for line in lines[1:1+n]])
    faces = np.array([tuple(map(int, line.split())) for line in lines[1+n:1+n+f]])
    edges = np.array([tuple(map(int, line.split())) for line in lines[1+n+f:]], dtype=int).reshape(-1, 2)
    surface = row["surface_vertices"]
    require(points.shape == (n, 3) and faces.shape == (f, 4) and np.isfinite(points).all(), "Invalid PLC")
    require(set(faces[:, :3].reshape(-1)) == set(range(surface)) and n-surface == row["budget"], "Surface and interior ordering differs")
    require(edges.shape == (e, 2) and ((edges >= surface) & (edges < n)).all(), "Unexpected segment endpoint")
    return points, faces, edges


def plot(report, files, case, budget, destination):
    require(report["native_and_generation_passed"], "A complete native geometry run is required")
    rows = {r["method"]: r for r in report["completed_rows"] if r["case"] == case and r["budget"] == budget}
    require(set(rows) == set("VPE") and all(r["generation_passed"] for r in rows.values()), "Missing matched methods")
    require(len({r["surface_sha256"] for r in rows.values()}) == 1, "Different boundary PLCs")
    surface = rows["V"]["surface_vertices"]
    data = [geometry(files, rows[k]) for k in "VPE"]
    require(np.array_equal(data[1][0], data[2][0]) and not data[0][2].size and not data[1][2].size,
            "Point/edge treatment differs")
    require(all(np.array_equal(points[:surface], data[0][0][:surface]) and np.array_equal(faces, data[0][1])
                for points, faces, _ in data), "Different marked boundary order")
    fig, axes = plt.subplots(1, 3, figsize=(14.1, 3.15))
    fig.subplots_adjust(left=.015, right=.985, bottom=.04, top=.96, wspace=.08)
    for ax, (points, faces, edges), color in zip(axes, data, ("#4B6880", "#00786B", "#00786B")):
        xy = points[:, :2]
        ax.add_collection(PolyCollection(xy[faces[:, :3]], facecolors="#DFEDEA", edgecolors="#C8D9D7",
                                         linewidths=.18, antialiased=True))
        if len(edges):
            ax.add_collection(LineCollection(xy[edges], colors="#9A512C", linewidths=1.4, zorder=2))
        ax.scatter(*xy[surface:].T, s=19, color=color, edgecolor="white", linewidth=.5, zorder=3)
        for i, setter in enumerate((ax.set_xlim, ax.set_ylim)):
            low, high = xy[:, i].min(), xy[:, i].max()
            setter(low-.035*(high-low), high+.035*(high-low))
        ax.set_aspect("equal")
        ax.axis("off")
    fig.savefig(destination, dpi=190, facecolor="white", metadata={"Description": "Orthographic x-y projection of the actual marked PLC and prescribed interior points for " + case})
    plt.close(fig)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--report", required=True, type=Path)
    p.add_argument("--archive-index", type=Path)
    p.add_argument("--case", choices=["y30", "y65"], default="y30")
    p.add_argument("--budget", type=int, choices=[32, 64], default=32)
    p.add_argument("--output", required=True, type=Path)
    a = p.parse_args()
    plot(json.loads(a.report.read_bytes()), Originals(a.archive_index), a.case, a.budget, a.output)

