"""Draw original and adapted partition interfaces directly from the Y30 MPI records."""
import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.collections import PolyCollection
import numpy as np

from parmmg_boundary_diagnostic import inspect, interface_survival
from parmmg_interface_audit import require
from parmmg_terminal_replay import Archive, fingerprint


def projected(faces, frame):
    return (np.asarray(sorted(faces)) @ frame.T)[:, :, :2]


def panel(axis, mesh, frame, color):
    walls = projected(mesh["labels"], frame)
    cuts = projected(mesh["interface"], frame)
    axis.add_collection(PolyCollection(walls, facecolors="#e6edee", edgecolors="#d6e0e1",
                                      linewidths=0.22, antialiased=True))
    axis.add_collection(PolyCollection(cuts, facecolors=color, edgecolors="white",
                                      linewidths=0.42, antialiased=True))
    axis.set_aspect("equal")
    axis.set_axis_off()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("index", "objects", "summary", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    args = parser.parse_args()
    summary = json.loads(args.summary.read_bytes())
    require(summary["job_id"] == "2192737" and summary["original_native_state"] == "FAILED"
            and summary["strict_valid_cases"] == 6, "Unexpected original batch result")
    require(fingerprint(args.index)["sha256"] == summary["files"]["original_index"]["sha256"],
            "Original mesh archive differs")
    archive = Archive(args.index, args.objects)
    execution = archive.json(archive.suffix("/execution/execution.json"))
    config = archive.checked(execution["config"])
    meshes, titles, captions = [], [], []
    before = None
    for iterations in (1, 3):
        case = f"p4-niter{iterations}-nobal1"
        row = next(r for r in summary["table"] if r["id"] == case)
        require(row["original_case_passed"] and row["missing_physical_faces"] == 0, "Unqualified geometry")
        base = config["output"]+"/cases/"+case
        original = inspect(archive.phases(base, "before")[0])
        adapted = inspect(archive.phases(base, "adapted")[0])
        if before is None:
            before = original
        require(original["cells"] == before["cells"] and original["interface"] == before["interface"],
                "The two jobs did not start with the same partition")
        survival = interface_survival(original, adapted)["rows"][-1]
        counts = adapted["counts"]
        require(survival["tolerance_cm"] == 1e-10 and
                survival["faces_as_any_face"] == row["retained_original_faces_as_any_mesh_face_1e10"] and
                survival["faces_still_partition_faces"] == row["retained_original_faces_as_partition_1e10"] and
                len(adapted["interface"]) == row["after_partition_faces"] and
                counts["owned_tetrahedra"] == row["coarse_tetrahedra"] and adapted["complete_global_face_sets"],
                "Closed counts differ from the plotted mesh")
        meshes.append(adapted)
        titles.append("One adaptation pass" if iterations == 1 else "Three adaptation passes")
        captions.append(f'{len(adapted["interface"])} current interface faces'
                        f'   ·   {row["retained_original_faces_as_any_mesh_face_1e10"]} of {len(before["interface"])} original faces survive')

    plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": "#183943"})
    fig, axes = plt.subplots(1, 2, figsize=(12.8, 4.3))
    normal = np.array([0.38, -0.25, 0.89])
    normal /= np.linalg.norm(normal)
    horizontal = np.cross([0, 1, 0], normal)
    horizontal /= np.linalg.norm(horizontal)
    frame = np.vstack([horizontal, np.cross(normal, horizontal), normal])
    all_xy = np.vstack([np.array(sorted(m["vertices"])) @ frame.T for m in meshes])
    low, high = all_xy.min(axis=0), all_xy.max(axis=0)
    for axis, mesh, title, caption, color in zip(axes, meshes, titles, captions, ("#07847a", "#c16733")):
        panel(axis, mesh, frame, color)
        axis.set_xlim(low[0]-.09, high[0]+.09)
        axis.set_ylim(low[1]-.09, high[1]+.09)
        axis.set_title(title, loc="left", fontsize=16, fontweight="bold", pad=3)
        axis.text(0, -0.08, caption, transform=axis.transAxes, fontsize=11, va="top")
    fig.subplots_adjust(left=.024, right=.983, top=.89, bottom=.17, wspace=.09)
    with args.output.open("xb") as stream:
        fig.savefig(stream, format="png", dpi=150, facecolor="white")
    plt.close(fig)


if __name__ == "__main__":
    main()
