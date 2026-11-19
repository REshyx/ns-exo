"""Generate TET4 Exodus meshes for a controlled centerline-embedding comparison."""
import argparse
import json
from pathlib import Path

import gmsh
import numpy as np
from netCDF4 import Dataset


def make_mesh(terminals, radii, size, embed):
    gmsh.clear()
    gmsh.model.add("bifurcation")
    occ = gmsh.model.occ
    # Extend all cylinders past the junction so the fused solid overlaps there.
    directions = terminals / np.linalg.norm(terminals, axis=1)[:, None]
    starts = -0.33 * directions
    cylinders = [(3, occ.addCylinder(*start, *(end - start), radius))
                 for start, end, radius in zip(starts, terminals, radii)]
    (solid,), _ = occ.fuse(cylinders[:1], cylinders[1:])
    occ.synchronize()
    groups = {"inlet1": [], "wall": [], "outlet1": [], "outlet2": []}
    caps = ("inlet1", "outlet1", "outlet2")
    for dim, face in gmsh.model.getBoundary([solid], oriented=False):
        center = np.array(occ.getCenterOfMass(dim, face))
        distances = np.linalg.norm(terminals - center, axis=1)
        group = caps[np.argmin(distances)] if distances.min() < 1e-7 else "wall"
        groups[group].append(face)
    assert all(groups.values()) and all(len(groups[name]) == 1 for name in caps)
    if embed:
        junction = occ.addPoint(0, 0, 0)
        # End inside each cap so the boundary meshing rules are identical.
        points = [occ.addPoint(*(end - 0.1 * direction)) for end, direction in zip(terminals, directions)]
        lines = [occ.addLine(junction, point) for point in points]
        occ.synchronize()
        gmsh.model.mesh.embed(1, lines, *solid)
    gmsh.option.setNumber("Mesh.MeshSizeMin", size)
    gmsh.option.setNumber("Mesh.MeshSizeMax", size)
    gmsh.model.mesh.generate(3)
    tags, coords, _ = gmsh.model.mesh.getNodes()
    assert len(np.unique(tags)) == len(tags)
    order = np.argsort(tags)
    tags = tags[order]
    coords = coords.reshape(-1, 3)[order]
    _, conn = gmsh.model.mesh.getElementsByType(4)
    tets = np.searchsorted(tags, conn).reshape(-1, 4)
    vertices = coords[tets]
    determinants = np.linalg.det(vertices[:, 1:] - vertices[:, :1])
    assert np.all(np.abs(determinants) > 1e-13)
    reverse = determinants < 0
    tets[reverse] = tets[reverse][:, [1, 0, 2, 3]]
    # Exodus TET4 face order uses one-based side numbers.
    faces = ((0, 1, 3), (1, 2, 3), (0, 3, 2), (0, 2, 1))
    index = {tuple(sorted(tet[list(face)])): (cell, side)
             for cell, tet in enumerate(tets, 1) for side, face in enumerate(faces, 1)}
    side_sets = {}
    fixed = set()
    for name, surfaces in groups.items():
        triangles = []
        for surface in surfaces:
            _, nodes = gmsh.model.mesh.getElementsByType(2, surface)
            triangles.extend(np.searchsorted(tags, nodes).reshape(-1, 3))
        side_sets[name] = np.array([index[tuple(sorted(tri))] for tri in triangles])
        if name in ("inlet1", "wall"):
            fixed.update(np.ravel(triangles))
    inlet = np.abs(coords[:, 0] - terminals[0, 0]) < 1e-8
    normals = np.zeros_like(coords)
    normals[inlet, 0] = -np.maximum(0, 1 - (coords[inlet, 1:]**2).sum(axis=1) / radii[0]**2)
    return coords, tets, side_sets, normals, 4 * len(coords) - 3 * len(fixed)


def write_exodus(path, coords, tets, side_sets, normals):
    with Dataset(path, "w", format="NETCDF3_64BIT_OFFSET") as nc:
        nc.title = "Synthetic arterial bifurcation"
        nc.api_version = np.float32(8.0)
        nc.version = np.float32(8.0)
        nc.floating_point_word_size = np.int32(8)
        nc.file_size = np.int32(1)
        for name, size in {
            "time_step": None, "len_string": 33, "len_line": 81, "len_name": 33,
            "four": 4, "num_dim": 3, "num_nodes": len(coords), "num_elem": len(tets),
            "num_el_blk": 1, "num_el_in_blk1": len(tets), "num_nod_per_el1": 4,
            "num_side_sets": len(side_sets), "num_nod_var": 3,
        }.items():
            nc.createDimension(name, size)
        nc.createVariable("time_whole", "f8", ("time_step",))[0] = 0
        for d, axis in enumerate("xyz"):
            nc.createVariable("coord" + axis, "f8", ("num_nodes",))[:] = coords[:, d]
            nc.createVariable(f"vals_nod_var{d + 1}", "f8", ("time_step", "num_nodes"))[0] = normals[:, d]
        names = nc.createVariable("name_nod_var", "S1", ("num_nod_var", "len_string"))
        names[:] = np.array([list(f"Normal_{axis}".ljust(33, "\0")) for axis in "xyz"], dtype="S1")
        nc.createVariable("eb_status", "i4", ("num_el_blk",))[:] = 1
        block_ids = nc.createVariable("eb_prop1", "i4", ("num_el_blk",))
        block_ids.setncattr("name", "ID")
        block_ids[:] = 1
        connect = nc.createVariable("connect1", "i4", ("num_el_in_blk1", "num_nod_per_el1"))
        connect.elem_type = "TET4"
        connect[:] = tets + 1
        nc.createVariable("ss_status", "i4", ("num_side_sets",))[:] = 1
        side_ids = nc.createVariable("ss_prop1", "i4", ("num_side_sets",))
        side_ids.setncattr("name", "ID")
        side_ids[:] = [11, 21, 101, 102]
        names = nc.createVariable("ss_names", "S1", ("num_side_sets", "len_name"))
        names[:] = np.array([list(name.ljust(33, "\0")) for name in side_sets], dtype="S1")
        for i, sides in enumerate(side_sets.values(), 1):
            dim = f"num_side_ss{i}"
            nc.createDimension(dim, len(sides))
            nc.createVariable(f"elem_ss{i}", "i4", (dim,))[:] = sides[:, 0]
            nc.createVariable(f"side_ss{i}", "i4", (dim,))[:] = sides[:, 1]


def write_graph(path, terminals, radii):
    points = [(0, 0, 0, radii[0])]
    edges, ends = [], []
    for i, (terminal, radius) in enumerate(zip(terminals, radii)):
        previous = 0
        for fraction in np.linspace(0, 1, 26)[1:]:
            current = len(points)
            points.append((*list(terminal * fraction), radius))
            edges.append((current, previous) if i == 0 else (previous, current))
            previous = current
        # The RC centerline loader expects outlets in sorted side-set order as side5, side6, ...
        ends.append((previous, ("inlet1", "side5", "side6")[i], int(i == 0)))
    rows = [(len(points), len(edges), len(ends)), *points, *edges, *ends]
    path.write_text("".join(" ".join(map(str, row)) + "\n" for row in rows), encoding="ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--angle", type=float, required=True)
    parser.add_argument("--fine-size", type=float, default=0.12)
    parser.add_argument("--coarse-size", type=float, default=0.23)
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    angle = np.deg2rad(args.angle)
    terminals = np.array([[-2.5, 0, 0], [2.5 * np.cos(angle), 2.5 * np.sin(angle), 0],
                          [2.2 * np.cos(angle), -2.2 * np.sin(angle), 0]])
    radii = (0.42, 0.32, 0.28)
    gmsh.initialize()
    gmsh.option.setNumber("General.Terminal", 0)
    gmsh.option.setNumber("General.NumThreads", 1)
    gmsh.option.setNumber("Mesh.RandomSeed", 1)
    try:
        for name, size, embed in (("fine", args.fine_size, False),
                                  ("coarse-off", args.coarse_size, False),
                                  ("coarse-on", args.coarse_size, True)):
            mesh = make_mesh(terminals, radii, size, embed)
            write_exodus(args.directory / (name + ".e"), *mesh[:4])
            print(name, len(mesh[0]), len(mesh[1]), mesh[-1])
        target = mesh[-1]
        best = None
        for size in np.linspace(args.coarse_size * 0.88, args.coarse_size * 1.22, 35):
            mesh = make_mesh(terminals, radii, size, False)
            mismatch = abs(mesh[-1] - target)
            if best is None or mismatch < best[0]:
                best = mismatch, size, mesh
            if mismatch <= 0.005 * target:
                break
        _, size, mesh = best
        write_exodus(args.directory / "coarse-off-matched.e", *mesh[:4])
        print("coarse-off-matched", len(mesh[0]), len(mesh[1]), mesh[-1], "size", size)
        write_graph(args.directory / "graph.txt", terminals, radii)
        for name, values in {"rp": "0 0", "rd": "20 30", "c": "0.01 0.01", "l": "0 0"}.items():
            (args.directory / f"wk_{name}.dat").write_text(values + "\n", encoding="ascii")
        times = np.linspace(0, 1, 101)
        speed = -(1.0 + 5.0 * np.sin(np.pi * times)**4)
        np.savetxt(args.directory / "inlet.dat", np.column_stack((times, speed)), fmt="%.12g")
        boundary = {
            "version": 1, "mesh_length_unit": "cm",
            "fields": {"normal": ["Normal_x", "Normal_y", "Normal_z"]},
            "inlets": [{"side_set": "inlet1", "id": 11, "number": 1, "scale_file": "inlet.dat"}],
            "walls": [{"side_set": "wall", "id": 21}],
            "outlet": {"model": "rc", "parameters": "outlets.csv", "pv": 0},
        }
        (args.directory / "boundary.json").write_text(json.dumps(boundary, indent=2) + "\n")
        (args.directory / "outlets.csv").write_text(
            "outlet_index,side_set,face_set_id,Rp,Rd,C,L\n"
            "1,outlet1,101,0,20,0.01,0\n2,outlet2,102,0,30,0.01,0\n")
    finally:
        gmsh.finalize()


if __name__ == "__main__":
    main()
