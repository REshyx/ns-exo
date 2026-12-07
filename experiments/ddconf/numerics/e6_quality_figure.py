"""Plot cell-quality observations in complete V/P/E comparisons with coincident P/E meshes."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

from e6_geometry import require


def compare(report):
    rows = {(r["case"], r["budget"], r["method"]): r for r in report["completed_rows"]}
    matched = []
    for mechanism in report["PE"]:
        case, k = mechanism["case"], mechanism["budget"]
        v, p, e = (rows[(case, k, m)] for m in ("V", "P", "E"))
        require(all(r["generation_passed"] for r in (v, p, e)) and mechanism["zero_connectivity_effect"],
                "This figure requires a complete P/E pair with identical connectivity")
        require(v["surface_sha256"] == p["surface_sha256"] == e["surface_sha256"] and
                v["coarse_vertices"] == p["coarse_vertices"] == e["coarse_vertices"], "Unmatched geometric controls")
        require(p["quality_distributions"] == e["quality_distributions"] and
                p["minimum_dihedral_below_1_degree"] == e["minimum_dihedral_below_1_degree"], "P/E quality differs")
        matched.append((case.upper() + "    K=" + str(k), v, p))
    require(matched, "No complete geometry comparisons")
    return matched


def plot(report, dest):
    matched = compare(report)
    ink, muted, volume, centerline = "#18323b", "#47616b", "#627787", "#117467"
    fig, axes = plt.subplots(1, 2, figsize=(13.2, 6.7))
    fig.subplots_adjust(left=.16, right=.955, top=.68, bottom=.25, wspace=.28)
    fig.text(.055, .925, "Cell quality after placing interior points on the centerline", fontsize=23, weight="semibold", color=ink)
    fig.text(.055, .86, "Constrained tetrahedral meshes of two Y-shaped branches   ·   Original boundary facets   ·   Fixed point counts",
             fontsize=13, color=muted)
    fig.legend([Line2D([], [], color=volume, marker="o", lw=0, markersize=9),
                Line2D([], [], color=centerline, marker="D", lw=0, markersize=9)],
               ["Volume samples (V)", "Centerline points (P and E)"], loc="upper left", bbox_to_anchor=(.046, .814),
               frameon=False, ncol=2, handletextpad=.15, columnspacing=1.7, fontsize=12)
    labels = [label for label, _, _ in matched]
    for i, (ax, title) in enumerate(zip(axes, ["5th percentile of minimum dihedral angle (°)", "Cells below 1° per 1,000 tetrahedra"])):
        ax.set_title(title, loc="left", color=ink, pad=14, fontsize=14, weight="semibold")
        ax.grid(axis="x", color="#dbe3e4", lw=.8)
        ax.set_axisbelow(True)
        ax.spines[["top", "right", "left"]].set_visible(False)
        ax.spines["bottom"].set_color("#a4b6bb")
        values = []
        for y, (_, v, p) in enumerate(matched):
            if i == 0:
                pair = [r["quality_distributions"]["minimum_dihedral_degrees"]["p05"] for r in (v, p)]
            else:
                pair = [1000*r["minimum_dihedral_below_1_degree"]/r["coarse_tetrahedra"] for r in (v, p)]
            values.extend(pair)
            ax.plot(pair, [y, y], color="#a8b8bb", lw=2, zorder=1)
            for j, (value, color, marker) in enumerate(zip(pair, [volume, centerline], ["o", "D"])):
                ax.scatter([value], [y], marker=marker, s=65, color=color, zorder=3, edgecolors="white", linewidths=.7)
                ax.annotate(f"{value:.1f}", (value, y), xytext=(0, 9 if j else -16), textcoords="offset points",
                            ha="center", color=color, fontsize=10.5, weight="semibold")
        high = max(values)
        ax.set_xlim(-.055*high, 1.09*high)
        ax.set_ylim(len(matched)-.40, -.59)
        ax.set_yticks(range(len(matched)), labels if i == 0 else [""]*len(matched))
        ax.tick_params(length=0, labelsize=11, pad=7, colors=muted)
    fig.text(.055, .125, "K is the number of interior points. In each displayed comparison, enforcing the centerline edges (E) reproduced the P mesh.",
             color=muted, fontsize=11)
    fig.text(.055, .075, f"Shenzhen job {report['job']}   ·   {len(matched)} complete V/P/E comparisons   ·   One volume-sampling seed   ·   Geometry only",
             color=muted, fontsize=11)
    fig.savefig(dest, dpi=190, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    plot(json.loads(args.input.read_bytes()), args.output)
