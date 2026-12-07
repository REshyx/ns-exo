#!/usr/bin/env python3
"""Actual libnetcdf/C++ regression: affine fields, flux, volume and every face tag."""

import argparse
import collections
import ctypes
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/ddconf"))
import input_audit as audit

FACES = ((0, 1, 3), (1, 2, 3), (0, 3, 2), (0, 2, 1))


def vector(a, b):
    return [b[d] - a[d] for d in range(3)]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def determinant(points):
    a, b, c, d = points
    return dot(vector(a, b), cross(vector(a, c), vector(a, d)))


def field(p):
    x, y, z = p
    return (1 + 2 * y + 3 * z, x - 4 * z, 5 + x + z)


def box():
    points = list(itertools.product((0., 1.), repeat=3))
    index = {p: i for i, p in enumerate(points)}
    tets = []
    for axes in itertools.permutations(range(3)):
        p = [0., 0., 0.]
        tet = [index[tuple(p)]]
        for d in axes:
            p[d] = 1.
            tet.append(index[tuple(p)])
        tets.append(tet)  # deliberately contains both source orientations
    counts = collections.Counter(tuple(sorted(tet[d] for d in face)) for tet in tets for face in FACES)
    sides = {11: [], 21: [], 101: []}
    for cell, tet in enumerate(tets, 1):
        for number, face in enumerate(FACES, 1):
            ids = [tet[d] for d in face]
            if counts[tuple(sorted(ids))] != 1:
                continue
            xs = [points[n][0] for n in ids]
            side = 11 if all(x == 0 for x in xs) else 101 if all(x == 1 for x in xs) else 21
            sides[side].append((cell, number))
    return points, tets, sides


def write_fixture(path, compact=False, degenerate=False, nonfinite=None):
    points, tets, sides = box()
    if degenerate:
        points[7] = points[6]  # degeneration outside inlet, so the tetrahedron gate is exercised
    def nodal(component, index):
        if component == 3:
            return 77.
        offset = 4 if nonfinite == "off-inlet" else 0
        if nonfinite and index == offset + component:
            return (float("nan"), float("inf"), -float("inf"))[component]
        return field(points[index])[component]
    lib = audit.load_netcdf()
    handle = ctypes.c_int()
    audit.nc_check(lib, lib.nc_create(os.fsencode(path), 0, ctypes.byref(handle)), "Create box")
    dims, variables = {}, {}
    sizes = {"num_dim": 3, "num_nodes": 8, "num_elem": 6, "num_el_blk": 2, "num_side_sets": 3,
             "num_el_in_blk1": 3, "num_nod_per_el1": 4, "num_el_in_blk2": 3, "num_nod_per_el2": 4,
             "len_name": 33, "num_nod_var": 4, "time_step": 1,
             "num_node_sets": 1, "num_nod_ns1": 4, "num_sset_var": 1}
    sizes.update({"num_side_ss" + str(i): len(rows) for i, rows in enumerate(sides.values(), 1)})
    try:
        for name, size in sizes.items():
            identifier = ctypes.c_int()
            audit.nc_check(lib, lib.nc_def_dim(handle, name.encode(), ctypes.c_size_t(size), ctypes.byref(identifier)), name)
            dims[name] = identifier.value
        def variable(name, kind, dimensions):
            identifier = ctypes.c_int()
            indices = (ctypes.c_int * len(dimensions))(*[dims[k] for k in dimensions])
            audit.nc_check(lib, lib.nc_def_var(handle, name.encode(), kind, len(dimensions), indices, ctypes.byref(identifier)), name)
            variables[name] = identifier.value
        if compact:
            variable("coord", 6, ["num_dim", "num_nodes"])
            variable("vals_nod_var", 6, ["time_step", "num_nod_var", "num_nodes"])
        else:
            for axis in "xyz":
                variable("coord" + axis, 6, ["num_nodes"])
            for i in range(4):
                variable("vals_nod_var" + str(i + 1), 6, ["time_step", "num_nodes"])
        for i in (1, 2):
            variable("connect" + str(i), 4, ["num_el_in_blk" + str(i), "num_nod_per_el" + str(i)])
            audit.nc_check(lib, lib.nc_put_att_text(handle, variables["connect" + str(i)], b"elem_type", 4, b"TET4"), "TET4 attribute")
        variable("eb_prop1", 4, ["num_el_blk"])
        variable("eb_names", 2, ["num_el_blk", "len_name"])
        variable("ss_prop1", 4, ["num_side_sets"])
        variable("ss_names", 2, ["num_side_sets", "len_name"])
        variable("name_nod_var", 2, ["num_nod_var", "len_name"])
        variable("node_ns1", 4, ["num_nod_ns1"])
        variable("dist_fact_ns1", 6, ["num_nod_ns1"])
        variable("name_sset_var", 2, ["num_sset_var", "len_name"])
        variable("vals_sset_var1ss1", 6, ["time_step", "num_side_ss1"])
        for i in (1, 2, 3):
            variable("elem_ss" + str(i), 4, ["num_side_ss" + str(i)])
            variable("side_ss" + str(i), 4, ["num_side_ss" + str(i)])
        audit.nc_check(lib, lib.nc_put_att_text(handle, -1, b"ddconf_mesh_length_unit", 2, b"cm"), "Unit attribute")
        audit.nc_check(lib, lib.nc_enddef(handle), "End box definitions")
        def put(name, values, real=False):
            kind = ctypes.c_double if real else ctypes.c_int
            data = (kind * len(values))(*values)
            function = lib.nc_put_var_double if real else lib.nc_put_var_int
            audit.nc_check(lib, function(handle, variables[name], data), name)
        def names(name, values):
            data = b"".join(s.encode().ljust(33, b"\0") for s in values)
            audit.nc_check(lib, lib.nc_put_var_text(handle, variables[name], data), name)
        if compact:
            put("coord", [p[d] for d in range(3) for p in points], True)
            put("vals_nod_var", [nodal(d, i) for d in range(4) for i in range(len(points))], True)
        else:
            for d, axis in enumerate("xyz"):
                put("coord" + axis, [p[d] for p in points], True)
                put("vals_nod_var" + str(d + 1), [nodal(d, i) for i in range(len(points))], True)
            put("vals_nod_var4", [77.] * 8, True)
        for i in (1, 2):
            put("connect" + str(i), [v + 1 for tet in tets[3 * (i - 1):3 * i] for v in tet])
        put("eb_prop1", [41, 97])
        names("eb_names", ["blockA", "blockB"])
        put("ss_prop1", list(sides))
        names("ss_names", ["inlet1", "wall", "outlet1"])
        names("name_nod_var", ["Ux", "Uy", "Uz", "UnusedAux"])
        names("name_sset_var", ["UnusedSideAux"])
        put("node_ns1", [1, 2, 3, 4])
        put("dist_fact_ns1", [1.] * 4, True)
        put("vals_sset_var1ss1", [77.] * len(sides[11]), True)
        for i, rows in enumerate(sides.values(), 1):
            put("elem_ss" + str(i), [cell for cell, number in rows])
            put("side_ss" + str(i), [number for cell, number in rows])
    finally:
        audit.nc_check(lib, lib.nc_close(handle), "Close box")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_mesh(path):
    reader = audit.Exodus(path, 1000)
    try:
        header = reader.header()
        for block, identifier, name in zip(header["blocks"], reader.vector("eb_prop1"), reader.names("eb_names")):
            block.update(id=identifier, name=name)
        points = reader.coordinates(0, header["nodes"])
        tets = []
        for block in header["blocks"]:
            values = reader.read(block["variable"], [0, 0], [block["cells"], 4], "int")
            tets.extend([v - 1 for v in values[i:i+4]] for i in range(0, len(values), 4))
        side_sets = {}
        for side in header["side_sets"]:
            i = str(side["index"])
            side_sets[side["id"]] = list(zip(reader.vector("elem_ss" + i), reader.vector("side_ss" + i)))
        fields = [reader.field(i, range(header["nodes"])) for i in range(3)]
        unit = reader.text_attribute(-1, "ddconf_mesh_length_unit")
        return header, points, tets, side_sets, fields, unit
    finally:
        reader.close()


def flux(points, tets, side_sets, fields):
    result = {}
    for identifier, entries in side_sets.items():
        total = 0.
        for cell, number in entries:
            tet = tets[cell - 1]
            ids = [tet[d] for d in FACES[number - 1]]
            a, b, c = [points[i] for i in ids]
            area = [v * .5 for v in cross(vector(a, b), vector(a, c))]
            opposite = next(i for i in tet if i not in ids)
            if dot(area, vector(a, points[opposite])) > 0:
                area = [-v for v in area]
            u = [sum(fields[d][i] for i in ids) / 3. for d in range(3)]
            total += dot(area, u)
        result[identifier] = total
    return result


def check_geometry(source, child, construction):
    original, original_points, original_tets, original_sides, original_fields, _ = read_mesh(source)
    header, points, tets, sides, fields, unit = read_mesh(child)
    assert len(points) == 27 and len(tets) == 48
    assert len(set(points)) == 27, "Shared edges were not globally deduplicated"
    assert points[:8] == original_points and unit == "cm"
    assert [(b["id"], b["name"], b["cells"]) for b in header["blocks"]] == [(41, "blockA", 24), (97, "blockB", 24)]
    determinants = [determinant([points[i] for i in tet]) for tet in tets]
    assert min(determinants) > 0 and abs(sum(determinants) / 6. - 1.) < 1.e-13
    for i, p in enumerate(points):
        for d in range(3):
            assert abs(fields[d][i] - field(p)[d]) < 1.e-14, "Independent analytic affine field mismatch"
    for old, (identifier, rows) in zip(original["side_sets"], sides.items()):
        assert identifier == old["id"] and len(rows) == old["faces"] * 4
    exterior = collections.Counter(tuple(sorted(tet[d] for d in face)) for tet in tets for face in FACES)
    tagged = []
    for identifier, rows in sides.items():
        for cell, number in rows:
            nodes = [tets[cell - 1][d] for d in FACES[number - 1]]
            key = tuple(sorted(nodes))
            assert exterior[key] == 1, "SideSet points to an internal face"
            tagged.append(key)
            xs = [points[n][0] for n in nodes]
            assert (all(x == 0 for x in xs) if identifier == 11 else all(x == 1 for x in xs) if identifier == 101 else
                    any(all(points[n][d] == value for n in nodes) for d in (1, 2) for value in (0, 1)))
    assert len(set(tagged)) == len(tagged) and set(tagged) == {k for k, n in exterior.items() if n == 1}
    parent_flux = flux(original_points, original_tets, original_sides, original_fields)
    child_flux = flux(points, tets, sides, fields)
    assert abs(child_flux[11] + 3.5) < 1.e-13 and abs(sum(child_flux.values()) - 1.) < 1.e-13
    assert all(abs(child_flux[k] - parent_flux[k]) < 1.e-13 for k in child_flux)
    assert construction["mapped_parent_faces"] == 12
    assert construction["volume"]["negative_source_orientation_count"] > 0
    assert construction["omitted_node_sets"] == 1 and construction["omitted_side_set_field_count"] == 1
    assert construction["omitted_nodal_fields"] == ["UnusedAux"]
    assert {"node_ns1", "dist_fact_ns1", "name_sset_var", "vals_sset_var1ss1"} <= set(construction["omitted_variables"])
    assert construction["parent_hierarchy_embedded"] is False


def check_runtime_zero(source, output, receipt):
    _, parent_points, parent_tets, parent_sides, raw, _ = read_mesh(source)
    _, points, tets, sides, fields, _ = read_mesh(output / "mesh.e")
    effective = [{i: value if math.isfinite(value) else 0. for i, value in component.items()} for component in raw]
    expected = {tuple(p): tuple(effective[d][i] for d in range(3)) for i, p in enumerate(parent_points)}
    edges = {tuple(sorted((tet[i], tet[j]))) for tet in parent_tets for i in range(4) for j in range(i)}
    for a, b in edges:
        point = tuple((parent_points[a][d] + parent_points[b][d]) / 2 for d in range(3))
        expected[point] = tuple((effective[d][a] + effective[d][b]) / 2 for d in range(3))
    assert len(points) == len(expected) == 27 and len(tets) == 48
    for i, point in enumerate(points):
        assert all(math.isfinite(fields[d][i]) and abs(fields[d][i] - expected[tuple(point)][d]) < 1e-14 for d in range(3))
    parent_flux, child_flux = flux(parent_points, parent_tets, parent_sides, effective), flux(points, tets, sides, fields)
    assert all(abs(parent_flux[k] - child_flux[k]) < 1e-12 for k in child_flux)
    assert abs(child_flux[11] + 3.5) < 1e-13
    construction = receipt["construction"]
    assert construction["nonfinite_source_policy"] == "explicit_BcDataReadExodusLocal_isfinite_value_else_zero"
    assert construction["protected_inlet_node_count"] == receipt["source_inlet_gate"]["node_count"] == 4
    for d, count in enumerate(construction["nonfinite_replacements"]):
        assert (count["nan"], count["positive_inf"], count["negative_inf"]) == ((1,0,0), (0,1,0), (0,0,1))[d]
        assert count["node_samples"] == [5 + d]
    assert json.loads((output / "source-inlet-audit.json").read_text())["passed"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--driver", type=Path, help="Otherwise build a fresh driver under the tiny temporary fixture")
    args = parser.parse_args()
    entry = ROOT / "experiments/ddconf/red_refine.py"
    with tempfile.TemporaryDirectory(prefix="ddconf-red-refine-check-") as temporary:
        directory = Path(temporary)
        driver = args.driver
        def call(*argv, expected=0):
            result = subprocess.run([sys.executable, str(entry)] + [str(x) for x in argv],
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
            assert result.returncode == expected, (result.returncode, result.stdout)
            return result
        if driver is None:
            call("build", "--output-dir", directory / "build")
            driver = directory / "build/tet4-red-refine"
        build = json.loads((driver.parent / "build.json").read_text())
        prefix = Path(build["netcdf_header"]["path"]).parent.parent
        reader = directory / "exodus-api-reader"
        # Parallel-capable Exodus headers can include mpi.h even for serial reads.
        reader_compiler = [shutil.which("mpicxx")] if shutil.which("mpicxx") else build["compiler"]["argv"][:-1]
        compile_reader = subprocess.run(reader_compiler + ["-std=c++11",
            str(ROOT / "verify/check-ddconf-red-refine-exodus.cxx"), "-I" + str(prefix / "include"),
            "-L" + str(prefix / "lib"), "-Wl,-rpath," + str(prefix / "lib"), "-lexodus", "-lnetcdf", "-o", str(reader)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        assert compile_reader.returncode == 0, compile_reader.stdout
        boundary = directory / "bc"
        (boundary / "waves").mkdir(parents=True)
        (boundary / "waves/inlet.dat").write_text("0 1\n1 1\n")
        (boundary / "default.dat").write_text("0 2\n1 2\n")
        (boundary / "outlets.csv").write_text("outlet_index,side_set,face_set_id,Rp,Rd,C,L\n1,outlet1,101,1,1,1,0\n")
        config = {"version": 1, "mesh_length_unit": "cm", "fields": {"normal": ["Ux", "Uy", "Uz"]},
                  "inlet_scale_file": "default.dat", "inlets": [{"id": 11, "side_set": "inlet1", "number": 1, "scale_file": "waves/inlet.dat"}],
                  "walls": [{"id": 21, "side_set": "wall"}], "outlet": {"model": "rc", "parameters": "outlets.csv", "pv": 0.}}
        (boundary / "boundary.json").write_text(json.dumps(config))
        for compact in (False, True):
            source = directory / ("compact.e" if compact else "separate.e")
            write_fixture(source, compact=compact)
            common = ["--mesh", source, "--bc", boundary / "boundary.json", "--driver", driver, "--chunk-cells", 2]
            before = digest(source)
            planning = json.loads(call("plan", *common).stdout)
            assert not planning["generated"] and not planning["passed"] and planning["target_nodes"] is None
            assert planning["source_mesh_stat"]["sha256"] is None
            output = directory / ("refined-compact" if compact else "refined-separate")
            call("generate", *common, "--output-dir", output, "--max-working-mb", 128)
            receipt = json.loads((output / "receipt.json").read_text())
            assert receipt["passed"] and not receipt["numerical_acceptance"]["passed"]
            check_geometry(source, output / "mesh.e", receipt["construction"])
            exodus_read = subprocess.run([str(reader), str(output / "mesh.e")], stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, universal_newlines=True)
            assert exodus_read.returncode == 0, exodus_read.stdout
            own_source = audit.audit(SimpleNamespace(mesh=output / "mesh.e", bc=output / "boundary/boundary.json",
                target_mesh=None, check_inlets=True, ranks=1, ranks_per_node=1, node_memory_mb=128,
                petsc_config=None, real_bytes=8, int_bytes=4, chunk_size=2, max_boundary_nodes=100))
            assert own_source["passed"], own_source
            old_source = audit.audit(SimpleNamespace(mesh=source, bc=boundary / "boundary.json",
                target_mesh=output / "mesh.e", check_inlets=True, ranks=1, ranks_per_node=1, node_memory_mb=128,
                petsc_config=None, real_bytes=8, int_bytes=4, chunk_size=2, max_boundary_nodes=100))
            assert not old_source["passed"] and old_source["checks"]["inlet_coverage"]["inlets"][0]["unmatched_count"] == 5
            assert digest(source) == before
            child_before = digest(output / "mesh.e")
            direct = subprocess.run(receipt["argv"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
            assert direct.returncode != 0 and digest(output / "mesh.e") == child_before
            for name in ("boundary.json", "waves/inlet.dat", "default.dat", "outlets.csv"):
                assert digest(boundary / name) == digest(output / "boundary" / name)
            call("generate", *common, "--output-dir", output, "--max-working-mb", 128, expected=2)
            assert digest(source) == before
            low_memory = directory / ("low-memory-c" if compact else "low-memory-s")
            call("generate", *common, "--output-dir", low_memory, "--max-working-mb", 1, expected=1)
            assert not (low_memory / "mesh.e").exists() and not json.loads((low_memory / "receipt.json").read_text())["passed"]
            off_inlet = directory / ("nonfinite-compact.e" if compact else "nonfinite-separate.e")
            write_fixture(off_inlet, compact=compact, nonfinite="off-inlet")
            nonfinite_common = ["--mesh", off_inlet, "--bc", boundary / "boundary.json", "--driver", driver]
            strict = directory / ("strict-c" if compact else "strict-s")
            call("generate", *nonfinite_common, "--output-dir", strict, "--max-working-mb", 128, expected=1)
            assert json.loads((strict / "source-inlet-audit.json").read_text())["passed"]
            assert "Nonfinite source BC value field=Ux node=5" in json.loads((strict / "construction.json").read_text())["error"]
            canonical = directory / ("canonical-c" if compact else "canonical-s")
            call("generate", *nonfinite_common, "--output-dir", canonical, "--max-working-mb", 128,
                "--canonicalize-runtime-nonfinite")
            canonical_receipt = json.loads((canonical / "receipt.json").read_text())
            assert canonical_receipt["passed"] and canonical_receipt["canonicalize_runtime_nonfinite"] is True
            check_runtime_zero(off_inlet, canonical, canonical_receipt)
            bad_inlet = directory / ("inlet-nonfinite-c.e" if compact else "inlet-nonfinite-s.e")
            write_fixture(bad_inlet, compact=compact, nonfinite="inlet")
            for canonicalize in (False, True):
                rejected = directory / ("inlet-c%d-zero%d" % (compact, canonicalize))
                call("generate", "--mesh", bad_inlet, "--bc", boundary / "boundary.json", "--driver", driver,
                    "--output-dir", rejected, "--max-working-mb", 128,
                    *(["--canonicalize-runtime-nonfinite"] if canonicalize else []), expected=1)
                assert not (rejected / "mesh.e").exists()
                assert not json.loads((rejected / "source-inlet-audit.json").read_text())["passed"]
        degenerate = directory / "degenerate.e"
        write_fixture(degenerate, degenerate=True)
        call("generate", "--mesh", degenerate, "--bc", boundary / "boundary.json", "--driver", driver,
             "--output-dir", directory / "degenerate-output", "--max-working-mb", 128, expected=1)
        assert not json.loads((directory / "degenerate-output/receipt.json").read_text())["passed"]
        assert (directory / "degenerate-output/mesh.e").exists() and (directory / "degenerate-output/generation.log").exists()
        config["mesh_length_unit"] = "mm"
        (boundary / "boundary.json").write_text(json.dumps(config))
        call("plan", "--mesh", degenerate, "--bc", boundary / "boundary.json", "--driver", driver, expected=2)
        config["mesh_length_unit"] = "cm"
        config["fields"]["amplitude"] = "UnusedAux"
        (boundary / "boundary.json").write_text(json.dumps(config))
        call("plan", "--mesh", degenerate, "--bc", boundary / "boundary.json", "--driver", driver, expected=2)
    print("PASS actual C++/netCDF/Exodus: positive red tets, every face tag, affine/flux/closure; strict raw inlet gate; opt-in off-inlet NaN/Inf equals existing runtime-zero parent-P1 field; both modes reject inlet NaN/Inf")


if __name__ == "__main__":
    main()
