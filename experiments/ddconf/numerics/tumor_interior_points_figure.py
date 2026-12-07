#!/usr/bin/env python3
"""Figures for the tumour interior-point coarse-space experiments.

Reads experiments/ddconf/evidence/20261123/tumor-interior-points-validation.json and,
for the mesh picture, geometry/tumor/*.e.  Writes four PNGs into doc/figures/.

  python3 tumor_interior_points_figure.py --output-dir doc/figures
"""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.collections import LineCollection
from matplotlib.patches import Patch

ROOT = Path(__file__).resolve().parents[3]
EVIDENCE = ROOT / "experiments/ddconf/evidence/20261123/tumor-interior-points-validation.json"
MESH_DIR = ROOT / "geometry/tumor"

INK, MUTED, GRID = "#162f39", "#425e66", "#dbe4e4"
COLOURS = {"add0": "#8a8f98", "add1": "#146e70", "add17": "#ae5934"}
LABELS = {"add0": "No interior point", "add1": "1 interior point", "add17": "17 interior points"}
SIDE_LOCAL = {1: (0, 1, 3), 2: (1, 2, 3), 3: (0, 2, 3), 4: (0, 1, 2)}
TET_EDGES = [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)]


def style(axis, title=None, ylabel=None):
    axis.set_axisbelow(True)
    axis.spines[["top", "right", "left"]].set_visible(False)
    axis.spines["bottom"].set_color("#a8babc")
    axis.tick_params(length=0, colors=MUTED, labelsize=11.5, pad=6)
    if title:
        axis.set_title(title, loc="left", fontsize=15.5, weight="semibold", pad=11, color=INK)
    if ylabel:
        axis.set_ylabel(ylabel, fontsize=12, color=MUTED)


def header(fig, title, subtitle):
    fig.text(.055, .925, title, fontsize=24, weight="semibold", color=INK)
    fig.text(.055, .868, subtitle, fontsize=13.2, color=MUTED)


def footnote(fig, *lines):
    y = .108
    for line in lines:
        fig.text(.055, y, line, fontsize=11.2, color=MUTED)
        y -= .046


# ---------------------------------------------------------------- convergence vs flow
def figure_convergence(record, out):
    base = record["runs"]["baseline_q6_45"]
    sweep = record["runs"]["sweep"]["points"]
    converged = [p for p in sweep if p["add0"]["passed"]]
    flows = [base["flow_mLmin"]] + [p["flow_mLmin"] for p in converged]
    multipliers = [base["inlet_multiplier"]] + [p["inlet_multiplier"] for p in converged]
    series = {k: [base["transient_3step_bdf2"][k]["linear"]] +
                 [p[k]["linear"] for p in converged] for k in COLOURS}
    diverged = [p for p in sweep if not p["add0"]["passed"]]
    diverged_flow = [p["flow_mLmin"] for p in diverged]

    fig, (left, right) = plt.subplots(1, 2, figsize=(13.4, 6.7),
                                      gridspec_kw={"width_ratios": [1.45, 1]})
    fig.subplots_adjust(left=.075, right=.965, top=.70, bottom=.26, wspace=.24)
    header(fig, "Krylov work in three BDF2 steps against inlet flow",
           "Steady inlet multiplier, flow measured at the rc outlet   ·   129,003 tetrahedra   ·   74,820 unknowns   ·   32 ranks")
    fig.legend([plt.Line2D([], [], color=COLOURS[k], lw=2.4, marker="o", ms=7) for k in COLOURS],
               [LABELS[k] for k in COLOURS], loc="upper left", bbox_to_anchor=(.05, .805),
               frameon=False, ncol=3, fontsize=12)

    style(left, "Total Krylov iterations", "Krylov iterations")
    left.grid(axis="y", color=GRID, linewidth=.8)
    offsets = {"add0": (11, 2), "add1": (11, 8), "add17": (11, -13)}
    for key in ("add17", "add1", "add0"):
        left.plot(flows, series[key], color=COLOURS[key], lw=2.2, marker="o", ms=7, zorder=3)
        left.annotate(f"{series[key][-1]}", (flows[-1], series[key][-1]), textcoords="offset points",
                      xytext=offsets[key], fontsize=12, color=COLOURS[key], weight="semibold")
    top = max(max(v) for v in series.values())
    left.set_ylim(0, top * 1.22)
    left.set_xlim(flows[0] - 4, diverged_flow[0] + 8)
    ticks = list(zip(flows, multipliers)) + [(p["flow_mLmin"], p["inlet_multiplier"]) for p in diverged]
    left.set_xticks([f for f, _ in ticks], [f"{f:g}\n({m:+g})" for f, m in ticks])
    left.set_xlabel("Inlet flow at the rc outlet (mL/min)   ·   bracketed: inlet multiplier",
                    fontsize=12, color=MUTED, labelpad=8)
    for x in diverged_flow:
        left.axvspan(x - 5, x + 8, color="#f2ded8", zorder=1)
        left.plot([x], [top * 1.10], marker="x", ms=12, mew=2.6, color="#8c3b2a", zorder=4)
        left.text(x, top * 1.16, "all three diverge", ha="center", fontsize=11, color="#8c3b2a")

    style(right, "Iterations saved by the interior points", "add0 minus add17")
    right.grid(axis="y", color=GRID, linewidth=.8)
    gaps = [a - b for a, b in zip(series["add0"], series["add17"])]
    bars = right.bar([f"{f:g}" for f in flows], gaps, .5, color="#146e70", zorder=2)
    right.bar_label(bars, padding=4, fontsize=13, color=INK, fontweight="semibold")
    right.set_ylim(0, max(gaps) * 1.35)
    right.set_yticks(range(0, int(max(gaps)) + 4, 4))
    right.set_xticks([f"{f:g}" for f in flows],
                     [f"{f:g}\n({m:+g})" for f, m in zip(flows, multipliers)])
    right.set_xlabel("Inlet flow (mL/min)   ·   (multiplier)",
                     fontsize=12, color=MUTED, labelpad=8)

    footnote(fig,
             "Baseline: 6.45 mL/min is the accepted v1 amplitude (case tumour); 16.1 and 32.2 mL/min are runs at multipliers 25 and 50.",
             "At 64.5 mL/min every variant accepts step 1, rejects step 2 and stops on DIVERGED_NONLINEAR_SOLVE at SNES 20.")
    fig.savefig(out, dpi=190, facecolor="white")
    plt.close(fig)


# ---------------------------------------------------------------- coarse space coverage
def figure_coverage(record, out):
    variants = record["coarse_variants"]
    base = record["runs"]["baseline_q6_45"]
    fig, (left, right) = plt.subplots(1, 2, figsize=(13.4, 6.7))
    fig.subplots_adjust(left=.075, right=.965, top=.685, bottom=.305, wspace=.26)
    header(fig, "What the interior points actually change",
           "Shared fine mesh, boundary, volume and coarse boundary faces   ·   only the coarse interior differs")
    names = [v["id"] for v in variants]

    style(left, "Fine rows with no coarse support", "interpolation zero rows")
    left.grid(axis="y", color=GRID, linewidth=.8)
    left.set_yscale("log")
    zeros = [v["interpolation_zero_rows"] for v in variants]
    bars = left.bar(names, zeros, .52, color=[COLOURS[k] for k in names], zorder=2)
    for bar, v in zip(bars, variants):
        left.text(bar.get_x() + bar.get_width() / 2, bar.get_height() * 1.22,
                  f"{v['interpolation_zero_rows']}\n{100 * v['interpolation_zero_rows'] / 74820:.2f}% of 74,820",
                  ha="center", va="bottom", fontsize=12.2, color=INK, linespacing=1.45)
    left.set_ylim(150, 4.2e4)
    left.set_xticks(names, [f"{LABELS[k]}\n{v['tets']} tets · {v['coarse_dofs']} dofs"
                            for k, v in zip(names, variants)])

    style(right, "Frozen linear solve", "Krylov iterations")
    right.grid(axis="y", color=GRID, linewidth=.8)
    runs = [base["frozen_linear"][k] for k in names]
    bars = right.bar(names, [r["iterations"] for r in runs], .52,
                     color=[COLOURS[k] for k in names], zorder=2)
    for bar, r in zip(bars, runs):
        right.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + .18,
                   f"{r['iterations']}", ha="center", fontsize=15, color=INK, weight="semibold")
    right.set_ylim(0, 9.8)
    right.set_yticks(range(0, 10, 2))
    right.set_xticks(names, [f"{LABELS[k]}\n{r['true_relative']:.2e} ({r['reason'].replace('CONVERGED_', '')})"
                             for k, r in zip(names, runs)])

    footnote(fig,
             "Zero rows are MatFindZeroRows of the coarse-to-fine interpolation: fine unknowns the coarse space cannot correct at all.",
             "The three coarse meshes have identical boundary faces, inlet/outlet areas and volume 5.599743 cm3; only the interior differs.",
             "RAS without any coarse space needs 600 iterations and still reports 0.279 relative on the same frozen system.")
    fig.savefig(out, dpi=190, facecolor="white")
    plt.close(fig)


# ---------------------------------------------------------------- velocity profile
def figure_profile(record, out):
    prof = record["velocity_profiles"]
    fig, (left, right) = plt.subplots(1, 2, figsize=(13.6, 6.5),
                                      gridspec_kw={"width_ratios": [1.32, 1]})
    fig.subplots_adjust(left=.075, right=.965, top=.70, bottom=.26, wspace=.24)
    header(fig, "The coarse space does not move the velocity field",
           "Frozen fine solution, node-binned mean speed against distance from the tumour centre")

    style(left, "Mean |u| per shell", "mean |u|  (cm/s)")
    left.grid(axis="y", color=GRID, linewidth=.8)
    styles = {"add0": ("-", 3.0), "add1": ("--", 1.9), "add17": (":", 2.0)}
    centres = {}
    for key in ("add0", "add1", "add17"):
        rows = prof[key]["profile"]
        x = [(r["lo"] + r["hi"]) / 2 for r in rows if r["mean_abs_u"]]
        y = [r["mean_abs_u"] for r in rows if r["mean_abs_u"]]
        centres[key] = (x, y)
        ls, lw = styles[key]
        left.plot(x, y, ls, color=COLOURS[key], lw=lw, marker="o", ms=5.5, zorder=3)
    fig.legend([plt.Line2D([], [], color=COLOURS[k], lw=2.4, ls=styles[k][0], marker="o", ms=6)
                for k in ("add0", "add1", "add17")],
               [LABELS[k] for k in ("add0", "add1", "add17")],
               loc="upper left", bbox_to_anchor=(.05, .805), frameon=False, ncol=3, fontsize=12)
    median = prof["add0"]["domain_median_abs_u"]
    left.axhline(median, color="#b9a06a", lw=1.3, ls="-.", zorder=2)
    left.text(0.44, median * 1.18, f"whole-domain median {median:.3f} cm/s", fontsize=11.5, color="#8a6f35")
    left.axvspan(0, 0.30, color="#eef2f2", zorder=1)
    left.text(0.15, 0.0235, "tumour core\nr < 0.30 cm", ha="center", fontsize=11, color=MUTED)
    core = prof["add0"]["core_mean_abs_u"]
    left.annotate(f"core mean {core:.4f} cm/s", xy=(0.20, core), xytext=(0.36, 0.040),
                  fontsize=11.8, color=INK,
                  arrowprops=dict(arrowstyle="->", color=MUTED, lw=1.1))
    left.set_yscale("log")
    left.set_xlim(0, 1.1)
    left.set_ylim(0.010, 1.2)
    left.set_xlabel("Distance from the tumour centre (cm)", fontsize=12, color=MUTED, labelpad=8)

    style(right, "Relative difference from the plain mesh", "|mean difference| / mean(add0)")
    right.grid(axis="y", color=GRID, linewidth=.8)
    right.set_yscale("log")
    base_x, base_y = centres["add0"]
    base_y = np.array(base_y)
    for key in ("add1", "add17"):
        _, y = centres[key]
        rel = np.abs(np.array(y) - base_y) / base_y
        right.plot(base_x, rel, styles[key][0], color=COLOURS[key], lw=2.0, marker="o", ms=5.5)
    rel_vectors = record["runs"]["baseline_q6_45"]["solution_agreement_relative_l2"]
    frozen = record["runs"]["baseline_q6_45"]["frozen_linear"]
    tolerance = max(r["true_relative"] for r in frozen.values() if r["passed"])
    right.axhline(tolerance, color="#c2452c", lw=1.2, ls="--", zorder=2)
    right.text(0.02, tolerance * 1.35, f"solve tolerance {tolerance:.2e}", fontsize=10.8, color="#8c3b2a")
    right.set_ylim(1e-8, 8e-5)
    right.set_xlim(0, 1.1)
    right.set_xlabel("Distance from the tumour centre (cm)", fontsize=12, color=MUTED, labelpad=8)

    footnote(fig,
             "Frozen system at t = 0.0005 with shift 2000, 16,222 free velocity nodes; the three curves on the left overplot.",
             f"Whole solution vectors differ by {rel_vectors['add0_vs_add1']:.2e} (add0 vs add1) and "
             f"{rel_vectors['add0_vs_add17']:.2e} (add0 vs add17) in relative L2, well inside the 1e-5 solve tolerance.")
    fig.savefig(out, dpi=190, facecolor="white")
    plt.close(fig)


# ---------------------------------------------------------------- coarse tets near the tumour
def read_mesh(path):
    from netCDF4 import Dataset
    with Dataset(path) as ds:
        xyz = np.vstack([np.ma.filled(ds.variables[c][:].astype(float), 0.0)
                         for c in ("coordx", "coordy", "coordz")]).T
        conn = np.ma.filled(ds.variables["connect1"][:].astype(np.int64), 0) - 1
    return xyz, conn


def min_dihedral(p):
    dih = np.full(len(p), 90.0)
    for i in range(4):
        for j in range(i + 1, 4):
            k, l = [x for x in range(4) if x not in (i, j)]
            n1 = np.cross(p[:, j] - p[:, i], p[:, k] - p[:, i])
            n2 = np.cross(p[:, j] - p[:, i], p[:, l] - p[:, i])
            n1 /= np.maximum(np.linalg.norm(n1, axis=1)[:, None], 1e-300)
            n2 /= np.maximum(np.linalg.norm(n2, axis=1)[:, None], 1e-300)
            dih = np.minimum(dih, np.degrees(np.arccos(np.clip((n1 * n2).sum(axis=1), -1, 1))))
    return dih


def figure_tets(record, out, radius=0.75):
    centre = np.array(record["case"]["tumour_centre_cm"])
    fig, axes = plt.subplots(1, 3, figsize=(13.6, 5.9), sharex=True, sharey=True)
    fig.subplots_adjust(left=.045, right=.985, top=.645, bottom=.235, wspace=.06)
    fig.text(.045, .885, "Coarse tetrahedra inside the tumour body", fontsize=22,
             weight="semibold", color=INK)
    fig.text(.045, .828, f"Every tetrahedron whose centroid lies within {radius:.2f} cm of the tumour centre, "
                         "projected on x-z", fontsize=12.6, color=MUTED)
    for axis, variant in zip(axes, record["coarse_variants"]):
        xyz, conn = read_mesh(ROOT / variant["mesh"])
        p = xyz[conn]
        dihedral = min_dihedral(p)
        centroid = p.mean(axis=1)
        keep = np.linalg.norm(centroid - centre, axis=1) < radius
        segments = np.concatenate([[[p[i, a][[0, 2]], p[i, b][[0, 2]]]
                                    for a, b in TET_EDGES] for i in np.flatnonzero(keep)])
        thin = np.concatenate([[dihedral[i] < 5.0] * len(TET_EDGES) for i in np.flatnonzero(keep)])
        axis.add_collection(LineCollection(segments[~thin], colors="#9fb0b4", linewidths=.75, alpha=.95))
        if thin.any():
            axis.add_collection(LineCollection(segments[thin], colors="#c2452c", linewidths=1.5))
        axis.plot(centre[0], centre[2], marker="+", ms=15, mew=2.2, color="#146e70", zorder=5)
        axis.set_aspect("equal")
        axis.set_title(f"{LABELS[variant['id']]}\n{int(keep.sum())} tets within {radius:.2f} cm",
                       loc="left", fontsize=13.5, color=INK, pad=9)
        axis.spines[["top", "right", "left", "bottom"]].set_visible(False)
        axis.tick_params(length=0, labelsize=10.5, colors=MUTED)
        axis.set_xlabel("x (cm)", fontsize=11, color=MUTED)
        axis.autoscale_view()
    axes[0].set_ylabel("z (cm)", fontsize=11, color=MUTED)
    handles = [plt.Line2D([], [], color="#9fb0b4", lw=1.2),
               plt.Line2D([], [], color="#c2452c", lw=1.8),
               plt.Line2D([], [], color="#146e70", marker="+", ls="", ms=10, mew=2)]
    fig.legend(handles, ["tetrahedron", "minimum dihedral below 5°", "tumour centre"],
               loc="lower left", bbox_to_anchor=(.045, .015), frameon=False, ncol=3, fontsize=11.8)
    fig.savefig(out, dpi=190, facecolor="white")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--evidence", type=Path, default=EVIDENCE)
    ap.add_argument("--output-dir", type=Path, default=ROOT / "doc/figures")
    args = ap.parse_args()
    record = json.loads(args.evidence.read_text(encoding="utf-8"))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    produced = []
    for name, fn in (("ddconf-tumor-convergence-vs-flow.png", figure_convergence),
                     ("ddconf-tumor-coarse-coverage.png", figure_coverage),
                     ("ddconf-tumor-velocity-profile.png", figure_profile),
                     ("ddconf-tumor-coarse-tets.png", figure_tets)):
        out = args.output_dir / name
        fn(record, out)
        produced.append(out)
        print("wrote", out, out.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
