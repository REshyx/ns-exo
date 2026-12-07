#!/usr/bin/env python3
"""Plot individual accepted patient KSPSolve times under one rank-sampling policy."""

import argparse
import json
import math
from pathlib import Path
from statistics import median

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D


METHODS = {"hand": "Hand-built 3D coarse grid", "centerline": "Physical 1D centerline"}
BUILDS = (("controlled", "Baseline", "#237085", "o", -0.12),
          ("controlled_rc_graph", "RC graph preallocation", "#a55733", "^", 0.12))


def observations(document, method, profile, window):
    groups = [g for g in document["groups"] if g["case"] == "fine1-red1-cache" and
              g["method"] == method and g["phase"] == "linear" and
              g["profile"] == profile and g["runtime_observation_seconds"] == window]
    if len(groups) != 1 or document["kind"] != "ns_exo_closed_solver_scaling":
        raise ValueError(f"Expected one closed {method}/{profile} group for {window:g} seconds")
    group = groups[0]
    executions = {item["id"]: item for item in document["executions"]}
    samples = {128: [], 256: []}
    identifiers = set()
    for observation in group["observations"]:
        if observation["timing_qualified"] is not True:
            continue
        key = observation["id"]
        row = executions[key]
        ranks = observation["ranks"]
        time = observation["accepted_phase_seconds"]
        if (key in identifiers or ranks not in samples or row["ranks"] != ranks or
                row["method"] != method or row["phase"] != "linear" or not row["accepted"] or
                row["native_state"] != "SUCCEEDED" or row["native_exits"] != [0, 0] or
                row["actual_observation_seconds"] != window or not math.isfinite(time) or time <= 0):
            raise ValueError("Inconsistent certified timing for " + key)
        identifiers.add(key)
        samples[ranks].append((row["job"], time))
    for ranks, values in samples.items():
        distribution = group["complete_phase_distributions"][str(ranks)]
        if (not values or len(values) != distribution["n"] or
                median(v for _, v in values) != distribution["median_seconds"]):
            raise ValueError(f"Closed distribution differs for {method}/{profile}/P{ranks}")
        values.sort(key=lambda v: int(v[0]))
    return samples


def draw(baseline, preallocated, window, output):
    inputs = [json.loads(p.read_bytes()) for p in (baseline, preallocated)]
    left, right = (d["cohort"] for d in inputs)
    hardware = [d["runtime_contract"] for d in inputs]
    if (left["binary_sha256"] == right["binary_sha256"] or
            left["actual_libpetsc_sha256"] != right["actual_libpetsc_sha256"] or
            any(h["mode"] != "require_performance" for h in hardware) or
            any(hardware[0][k] != hardware[1][k] for k in ("isolation_policy", "UCX_TLS")) or
            any(hardware[0][k]["sha256"] != hardware[1][k]["sha256"]
                for k in ("profile", "expected_cpu_class"))):
        raise ValueError("Expected two closed builds with matching PETSc and runtime settings")
    fig, axes = plt.subplots(1, 2, sharey=True, figsize=(11.3, 4.6), constrained_layout=True)
    peak = 0
    for ax, (method, title) in zip(axes, METHODS.items()):
        for doc, (profile, label, color, marker, offset) in zip(inputs, BUILDS):
            samples = observations(doc, method, profile, window)
            centers, times = [], []
            for base, ranks in enumerate((128, 256)):
                observed = [v for _, v in samples[ranks]]
                center, m = base + offset, median(observed)
                centers.append(center)
                times.append(m)
                peak = max(peak, *observed)
                jitter = [0.] if len(observed) == 1 else [
                    .095 * (i / (len(observed) - 1) - .5) for i in range(len(observed))]
                ax.scatter([center + j for j in jitter], observed, s=55, marker=marker,
                           edgecolor=color, facecolor="white", linewidth=1.9, zorder=4)
                ax.hlines(m, center - .075, center + .075, color=color, linewidth=3.1, zorder=3)
            ax.plot(centers, times, color=color, linewidth=1.35, alpha=.7, zorder=2)
        ax.set_title(title, color="#163440", fontsize=15, fontweight="bold", pad=12)
        ax.set_xlim(-.44, 1.44)
        ax.set_xticks([0, 1], ["128 ranks\n1 node", "256 ranks\n2 nodes"])
        ax.tick_params(length=0, labelsize=11, pad=6, colors="#344e58")
        ax.grid(axis="y", color="#dbe5e6", linewidth=.9)
        ax.set_axisbelow(True)
        for side in ("left", "top", "right"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color("#c2d1d2")
    axes[0].set_ylim(0, 1.10 * peak)
    axes[0].set_ylabel("Complete KSPSolve (s)", size=12, color="#163440")
    handles = [Line2D([], [], marker=marker, markerfacecolor="white", markeredgewidth=1.8,
                      color=color, linewidth=1.5, label=label)
               for _, label, color, marker, _ in BUILDS]
    fig.legend(handles=handles, loc="outside lower center", ncol=2, frameon=False, fontsize=11)
    fig.savefig(output, dpi=190, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--preallocated", type=Path, required=True)
    parser.add_argument("--observation-seconds", type=float, default=2.)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    draw(args.baseline, args.preallocated, args.observation_seconds, args.output)
