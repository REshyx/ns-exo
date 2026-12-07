#!/usr/bin/env python3
"""Plot the three accepted physical steps from the paired P256 solver records."""

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Patch


ROOT = Path(__file__).resolve().parents[3]
EVIDENCE = ROOT / "experiments/ddconf/evidence/20261120"
COLORS = {"hand": "#146e70", "centerline": "#ae5934"}
NAMES = {"hand": "Manual 3D mesh", "centerline": "1D centerline"}


def paired_runs(path):
    rows = json.loads(path.read_bytes())["runs"]
    runs = {row["method"]: row for row in rows}
    if len(rows) != 2 or runs.keys() != COLORS.keys():
        raise ValueError("Expected one hand and one centerline run")
    for method, run in runs.items():
        final = json.loads((EVIDENCE / ("root-transient-p256-" + method + "-001-accepted.json")).read_bytes())
        if not final["passed"] or final["original_one_shot_final"] != run["original_final"]:
            raise ValueError("The work counts must refer to the accepted original final")
        steps = run["steps"]
        if [s["accepted_step"] for s in steps] != [1, 2, 3]:
            raise ValueError("Expected all three physical steps in order")
        for step in steps:
            if step["total_ksp_iterations"] != sum(step["ksp_iterations"]):
                raise ValueError("The linear solves do not sum to the reported step")
    if [(s["physical_end"], s["newton_iterations"]) for s in runs["hand"]["steps"]] != [
            (s["physical_end"], s["newton_iterations"]) for s in runs["centerline"]["steps"]]:
        raise ValueError("The physical steps and Newton counts must match for these labels")
    return runs


def plot(runs, destination):
    ink, muted = "#162f39", "#425e66"
    fig, (work, elapsed) = plt.subplots(1, 2, figsize=(13.2, 6.5), gridspec_kw={"width_ratios": [1.52, 1]})
    fig.subplots_adjust(left=.085, right=.955, top=.70, bottom=.235, wspace=.29)
    fig.text(.055, .916, "Krylov work in three accepted BDF2 steps", fontsize=25, weight="semibold", color=ink)
    fig.text(.055, .857, "37.56 million tetrahedra   ·   23.15 million unknowns   ·   256 MPI ranks on two nodes",
             fontsize=14, color=muted)
    fig.legend([Patch(color=COLORS[m]) for m in NAMES], list(NAMES.values()), loc="upper left",
               bbox_to_anchor=(.05, .818), frameon=False, ncol=2, handlelength=1.2, fontsize=12)
    for axis in (work, elapsed):
        axis.set_axisbelow(True)
        axis.spines[["top", "right", "left"]].set_visible(False)
        axis.spines["bottom"].set_color("#a8babc")
        axis.tick_params(length=0, colors=muted, labelsize=12, pad=6)
        axis.title.set_color(ink)
    work.grid(axis="y", color="#dbe4e4", linewidth=.8)
    work.set_title("Krylov iterations", loc="left", fontsize=16, weight="semibold", pad=12)
    work.set_yticks([0, 50, 100, 150, 200])
    work.set_ylim(0, 220)
    positions = [0, 1, 2]
    for method, offset in (("hand", -.185), ("centerline", .185)):
        counts = [s["total_ksp_iterations"] for s in runs[method]["steps"]]
        bars = work.bar([p + offset for p in positions], counts, .34, color=COLORS[method], zorder=2)
        work.bar_label(bars, padding=3, fontsize=12, color=ink)
    newton = [s["newton_iterations"] for s in runs["hand"]["steps"]]
    work.set_xticks(positions, [f"Step {k + 1}\n{n} Newton iterations" for k, n in enumerate(newton)])
    elapsed.grid(axis="x", color="#dbe4e4", linewidth=.8)
    elapsed.set_title("Complete TSSolve (minutes)", loc="left", fontsize=16, weight="semibold", pad=12)
    elapsed.set_ylim(-.58, 1.62)
    elapsed.set_xlim(0, 80)
    elapsed.set_xticks([0, 20, 40, 60, 80])
    elapsed.set_yticks([])
    for method, y in (("hand", 1), ("centerline", 0)):
        minutes = runs[method]["TSSolve_seconds"] / 60
        elapsed.barh(y, minutes, .35, color=COLORS[method])
        elapsed.text(0, y + .25, NAMES[method], fontsize=12, color=muted)
        elapsed.text(minutes + 1.3, y, f"{minutes:.1f}", va="center", fontsize=13, color=ink)
    fig.text(.055, .104, "Step 1 includes BDF2 startup. Both runs completed four nonlinear solves and fourteen Newton iterations.",
             fontsize=11.5, color=muted)
    fig.text(.055, .058, f"Shenzhen jobs {runs['hand']['job_id']} and {runs['centerline']['job_id']}   ·   One accepted transient run per method",
             fontsize=11.2, color=muted)
    fig.savefig(destination, dpi=190, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=EVIDENCE / "p256-bdf2-work-by-step.json")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    plot(paired_runs(args.input), args.output)

