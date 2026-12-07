#!/usr/bin/env python3
"""Render the actual patient coarse mesh and a plane section through a graph junction."""

import argparse
import hashlib
import itertools
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection
import netCDF4
import numpy as np

from centerline_morphology import branch_paths, outward_unit, parse_graph, require
from meshes import FACES

EVIDENCE = Path(__file__).resolve().parents[1] / "evidence/20261120"


def unit(v):
    return v / np.linalg.norm(v)


def surface_mesh(path):
    with netCDF4.Dataset(path) as ds:
        ds.set_auto_maskandscale(False)
        xyz = np.column_stack([ds["coord" + a][:] for a in "xyz"])
        require(len(ds.dimensions["num_el_blk"]) == 1, "Expected the patient TET4 block")
        tet = ds["connect1"][:].astype(int) - 1
        triangles, cap_centres = [], {"inlet": [], "outlet": []}
        for i, raw_name in enumerate(ds["ss_names"][:], 1):
            name = raw_name.tobytes().split(b"\0")[0].decode().strip()
            cells = ds["elem_ss%d" % i][:].astype(int) - 1
            sides = ds["side_ss%d" % i][:].astype(int) - 1
            face_ids = np.take_along_axis(tet[cells], np.asarray(FACES)[sides], axis=1)
            faces = xyz[face_ids]
            triangles.extend(face_ids)
            if name == "wall":
                continue
            require(name.startswith("inlet") or name.startswith("side"), "Unknown patient side set")
            area = np.linalg.norm(np.cross(faces[:, 1] - faces[:, 0], faces[:, 2] - faces[:, 0]), axis=1)
            centre = np.average(faces.mean(axis=1), weights=area, axis=0)
            cap_centres["inlet" if name.startswith("inlet") else "outlet"].append(centre)
    return xyz, tet, np.array(triangles), cap_centres


def section_plane(raw):
    pts, adjacency, _ = parse_graph(raw)
    xyz = np.array([p[:3] for p in pts])
    anchor = max((i for i, edges in enumerate(adjacency) if len(edges) == 3), key=lambda i: pts[i][3])
    radius = pts[anchor][3]
    paths = [p if p[0] == anchor else p[::-1] for p in branch_paths(adjacency) if anchor in (p[0], p[-1])]
    rays = [outward_unit(p, xyz, radius) for p in paths]
    require(len(rays) == 3 and all(v is not None for v in rays), "Incomplete junction directions")
    _, _, vh = np.linalg.svd(rays)
    # The normal minimizes the squared normal components of the three branch rays.
    normal = vh[-1]
    right = unit(np.asarray(rays[0]) - np.dot(rays[0], normal) * normal)
    return anchor, xyz[anchor], radius, np.column_stack((right, np.cross(normal, right), normal))


def cut_tets(local_xyz, tet, half_size):
    v = local_xyz[tet]
    lo, hi = v.min(axis=1), v.max(axis=1)
    visible = (lo[:, 2] <= 0) & (hi[:, 2] >= 0)
    visible &= (lo[:, :2] <= half_size).all(axis=1) & (hi[:, :2] >= -half_size).all(axis=1)
    polygons = []
    for t in v[visible]:
        section = [p[:2] for p in t if p[2] == 0]
        for i, j in itertools.combinations(range(4), 2):
            p, q = t[i], t[j]
            if (p[2] < 0 < q[2]) or (q[2] < 0 < p[2]):
                section.append(p[:2] + (q[:2] - p[:2]) * (-p[2] / (q[2] - p[2])))
        if len(section) >= 3:
            xy = np.unique(section, axis=0)
            if len(xy) >= 3:
                centered = xy - xy.mean(axis=0)
                polygons.append(xy[np.argsort(np.arctan2(centered[:, 1], centered[:, 0]))])
    require(len(polygons) > 0, "Empty physical section")
    return polygons


def scale_bar(ax, length, label, x_frac=.07, y_frac=.06):
    x, y = ax.transLimits.inverted().transform((x_frac, y_frac))
    ax.plot([x, x + length], [y, y], color="#243843", lw=2.4, solid_capstyle="butt")
    ax.annotate(label, (x + length / 2, y), xytext=(0, 6), textcoords="offset points",
                ha="center", color="#243843", fontsize=12)


def draw(mesh, graph, output):
    accepted = json.loads((EVIDENCE / "root-linear-p256-hand-004-accepted.json").read_bytes())
    proof = accepted["selected_run"]["coarse_workload"]
    actual = json.loads((EVIDENCE / "patient-centerline-morphology-szcs.json").read_bytes())
    raw = graph.read_bytes()
    require(accepted["passed"] and hashlib.sha256(mesh.read_bytes()).hexdigest() == proof["geometry"]["identity"],
            "The mesh differs from the accepted 3D hand run")
    require(hashlib.sha256(raw).hexdigest() == actual["szcs"]["inputs_and_outputs"]["baseline"]["input"]["sha256"],
            "The graph differs from the accepted case")
    xyz, tet, faces, caps = surface_mesh(mesh)
    require(len(tet) == proof["cells"] and len(caps["inlet"]) == 4 and len(caps["outlet"]) == 56, "Case counts differ")
    anchor, centre, radius, local_basis = section_plane(raw)

    fig = plt.figure(figsize=(13.8, 7.4), layout=None, facecolor="white")
    left = fig.add_axes([.04, .115, .46, .71])
    right = fig.add_axes([.535, .145, .425, .635])
    ink, muted = "#162f39", "#425e66"
    fig.text(.04, .925, "The patient-specific manual coarse mesh", fontsize=25, weight="semibold", color=ink)
    fig.text(.04, .868, f"{len(tet):,} tetrahedra     {len(xyz):,} vertices     {proof['dofs']:,} free degrees of freedom",
             fontsize=15, color=muted)
    fig.text(.535, .815, "Tetrahedra at a vascular junction", fontsize=17, weight="semibold", color=ink)

    view = unit(np.array([.16, -1., .09]))
    horizontal = unit(np.cross([0., 0., 1.], view))
    projection = np.column_stack((horizontal, np.cross(view, horizontal), view))
    screen = xyz @ projection
    triangles = screen[faces]
    normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
    norms = np.linalg.norm(normals, axis=1)
    require(np.all(norms > 0), "Degenerate visible boundary triangle")
    normals = normals / norms[:, None]
    normals[normals[:, 2] < 0] *= -1
    diffuse = np.maximum(0, normals @ unit(np.array([-.45, .62, .7])))
    lightness = .42 + .55 * diffuse
    colors = lightness[:, None] * np.array([.62, .78, .80]) + (1 - lightness[:, None]) * np.array([.18, .28, .32])
    order = np.argsort(triangles[:, :, 2].mean(axis=1))
    left.add_collection(PolyCollection(triangles[order, :, :2], facecolors=colors[order], edgecolors="face", linewidths=.08))
    for kind, marker, size, fill, edge in (("outlet", "o", 12, "#FFFFFF", "#007D83"), ("inlet", "^", 45, "#C74C29", "#853716")):
        pos = np.asarray(caps[kind]) @ projection
        left.scatter(pos[:, 0], pos[:, 1], s=size, marker=marker, facecolors=fill, edgecolors=edge,
                     linewidths=.9, label=f"{len(pos)} {kind}s", zorder=3)
    target = centre @ projection
    left.scatter(*target[:2], marker="s", s=185, facecolors="none", edgecolors="#362725", linewidths=1.1, zorder=4)
    left.annotate("section", target[:2], xytext=(22, -18), textcoords="offset points", fontsize=10.5, weight="bold",
                  color="#362725", arrowprops=dict(arrowstyle="-", color="#362725", lw=.9))
    extent = np.ptp(screen[:, :2], axis=0)
    left.set_xlim(screen[:, 0].min() - .12 * extent[0], screen[:, 0].max() + .12 * extent[0])
    left.set_ylim(screen[:, 1].min() - .065 * extent[1], screen[:, 1].max() + .055 * extent[1])
    left.set_aspect("equal"); left.axis("off")
    left.legend(loc="upper left", bbox_to_anchor=(.01, 1.04), ncol=2, frameon=False, fontsize=12.5,
                markerscale=1.25, handletextpad=.25, columnspacing=.65)
    scale_bar(left, 2., "2 cm", .04, .06)

    half_size = radius * 4
    polygons = cut_tets((xyz - centre) @ local_basis, tet, half_size)
    right.set_facecolor("#F5F8F7")
    right.add_collection(PolyCollection(polygons, facecolors="#c1dede", edgecolors="#39636a", linewidths=.55))
    right.set_aspect("equal"); right.set_xlim(-half_size, half_size); right.set_ylim(-half_size, half_size)
    right.set_xticks([]); right.set_yticks([])
    for spine in right.spines.values():
        spine.set_color("#c5d4d5"); spine.set_linewidth(.7)
    scale_bar(right, .2, "2 mm")
    fig.text(.535, .083, "Each polygon is the intersection of one coarse tetrahedron\nwith a plane through the largest-radius centerline junction.",
             fontsize=12, color=muted, linespacing=1.35)
    fig.text(.04, .05, "Markers locate the area-weighted centroids of the inlet and outlet caps.", fontsize=10.8, color=muted)
    fig.savefig(output, dpi=190, facecolor="white", metadata={"Description": "Computed from the supplied P256 hand coarse mesh."})
    plt.close(fig)
    return dict(junction_node_zero_based=anchor, junction_radius_cm=radius, local_half_window_cm=half_size,
                intersected_cells_before_2D_view_clip=len(polygons), mesh_sha256=proof["geometry"]["identity"],
                graph_sha256=hashlib.sha256(raw).hexdigest(), boundary_triangles=len(faces))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mesh", type=Path, required=True)
    parser.add_argument("--graph", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(draw(args.mesh, args.graph, args.output)))


if __name__ == "__main__":
    main()
