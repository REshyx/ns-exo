#!/usr/bin/env python3
"""Tiny real-NetCDF checks for bounded header reads and complete inlet matching."""

import ctypes
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/ddconf"))
import input_audit as audit


def fixture(path, refined=False, duplicate=False, bad_field=False, bad_value=False):
    lib = audit.load_netcdf()
    identifier = ctypes.c_int()
    audit.nc_check(lib, lib.nc_create(os.fsencode(path), 0, ctypes.byref(identifier)), "create tiny fixture")
    dims, variables = {}, {}
    points = [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.), (0., 0., 1.)]
    tets = [(0, 1, 2, 3)]
    sides = [[(1, 4)], [(1, 1), (1, 3)], [(1, 2)]]
    if refined:
        points.append((.5, 0., 0.))
        tets = [(0, 4, 2, 3), (4, 1, 2, 3)]
        sides = [[(1, 4), (2, 4)], [(1, 1), (2, 1), (1, 3)], [(2, 2)]]
    if duplicate:
        points.append(points[1])
    sizes = {"num_dim": 3, "num_nodes": len(points), "num_elem": len(tets), "num_el_blk": 1,
             "num_el_in_blk1": len(tets), "num_nod_per_el1": 4, "num_side_sets": 3,
             "len_name": 33, "num_nod_var": 3, "time_step": 1}
    sizes.update({"num_side_ss" + str(i): len(rows) for i, rows in enumerate(sides, 1)})
    try:
        for name, size in sizes.items():
            dim = ctypes.c_int()
            audit.nc_check(lib, lib.nc_def_dim(identifier, name.encode(), ctypes.c_size_t(size), ctypes.byref(dim)), name)
            dims[name] = dim.value
        def variable(name, kind, dimensions):
            value = ctypes.c_int()
            ids = (ctypes.c_int * len(dimensions))(*[dims[x] for x in dimensions])
            audit.nc_check(lib, lib.nc_def_var(identifier, name.encode(), kind, len(dimensions), ids, ctypes.byref(value)), name)
            variables[name] = value.value
        for axis in "xyz":
            variable("coord" + axis, 6, ["num_nodes"])
        variable("connect1", 4, ["num_el_in_blk1", "num_nod_per_el1"])
        audit.nc_check(lib, lib.nc_put_att_text(identifier, variables["connect1"], b"elem_type", 4, b"TET4"), "type")
        variable("ss_prop1", 4, ["num_side_sets"])
        variable("ss_names", 2, ["num_side_sets", "len_name"])
        variable("name_nod_var", 2, ["num_nod_var", "len_name"])
        for i, rows in enumerate(sides, 1):
            variable("elem_ss" + str(i), 4, ["num_side_ss" + str(i)])
            variable("side_ss" + str(i), 4, ["num_side_ss" + str(i)])
            variable("vals_nod_var" + str(i), 6, ["time_step", "num_nodes"])
        audit.nc_check(lib, lib.nc_enddef(identifier), "enddef")
        def put(name, values, real=False):
            kind = ctypes.c_double if real else ctypes.c_int
            payload = (kind * len(values))(*values)
            function = lib.nc_put_var_double if real else lib.nc_put_var_int
            audit.nc_check(lib, function(identifier, variables[name], payload), name)
        for d, axis in enumerate("xyz"):
            put("coord" + axis, [point[d] for point in points], True)
            values = [1. if d == 2 and point[2] == 0 else 0. for point in points]
            if duplicate and d == 2:
                values[-1] = 2.
            if bad_value and d == 2:
                values[0] = float("nan")
            put("vals_nod_var" + str(d + 1), values, True)
        put("connect1", [node + 1 for tet in tets for node in tet])
        put("ss_prop1", [11, 21, 101])
        for name, rows in (("ss_names", ["inlet1", "wall", "outlet1"]),
                           ("name_nod_var", ["BAD" if bad_field else "Normal_x", "Normal_y", "Normal_z"])):
            payload = b"".join(value.encode().ljust(33, b"\0") for value in rows)
            audit.nc_check(lib, lib.nc_put_var_text(identifier, variables[name], payload), name)
        for i, rows in enumerate(sides, 1):
            put("elem_ss" + str(i), [cell for cell, side in rows])
            put("side_ss" + str(i), [side for cell, side in rows])
    finally:
        audit.nc_check(lib, lib.nc_close(identifier), "close fixture")


def arguments(root, **changes):
    values = dict(mesh=root / "source.e", bc=root / "boundary.json", target_mesh=None,
                  check_inlets=True, ranks=4, ranks_per_node=2, node_memory_mb=64,
                  petsc_config=None, real_bytes=8, int_bytes=4, chunk_size=4, max_boundary_nodes=100)
    values.update(changes)
    return SimpleNamespace(**values)


def main():
    with tempfile.TemporaryDirectory(prefix="ns-exo-input-audit-") as temporary:
        root = Path(temporary)
        fixture(root / "source.e")
        fixture(root / "refined.e", refined=True)
        fixture(root / "duplicate.e", duplicate=True)
        fixture(root / "missing-field.e", bad_field=True)
        fixture(root / "nonfinite.e", bad_value=True)
        (root / "boundary.json").write_text(json.dumps({"version": 1, "mesh_length_unit": "cm",
            "fields": {"normal": ["Normal_x", "Normal_y", "Normal_z"]},
            "inlets": [{"side_set": "inlet1", "id": 11, "number": 1}],
            "walls": [{"side_set": "wall", "id": 21}],
            "outlet": {"model": "traction", "side_sets": [{"side_set": "outlet1", "id": 101}], "pressure": 0}}))
        header = audit.audit(arguments(root, check_inlets=False))
        assert header["status"] == "incomplete" and not header["passed"]
        assert not any(name.startswith("coord") or name.startswith("connect") for name in header["source_io"]["values_read_by_variable"])
        full = audit.audit(arguments(root))
        assert full["passed"], full
        coverage = full["checks"]["inlet_coverage"]
        assert coverage["inlets"][0]["target_nodes"] == 3
        memory = full["checks"]["bc_payload_budget"]
        rank = memory["per_rank"]
        assert rank["coords_normals_speed_pressure_bytes"] == 4 * 8 * 8
        assert rank["grid_next_bytes"] == 16
        assert rank["grid_head_bytes_lower"] == rank["grid_head_bytes_upper"] == 65 ** 3 * 4
        assert memory["per_node"]["payload_bytes_upper"] == rank["payload_bytes_upper"] * 2
        assert not full["whole_job_admission"]["passed"]
        refined = audit.audit(arguments(root, target_mesh=root / "refined.e"))
        assert not refined["passed"] and refined["checks"]["inlet_coverage"]["inlets"][0]["unmatched_count"] == 1
        duplicate = audit.audit(arguments(root, mesh=root / "duplicate.e"))
        assert not duplicate["passed"] and duplicate["checks"]["inlet_coverage"]["inlets"][0]["ambiguous_global_coordinate_count"] == 1
        assert not audit.audit(arguments(root, mesh=root / "missing-field.e"))["passed"]
        assert not audit.audit(arguments(root, mesh=root / "nonfinite.e"))["passed"]
        assert audit.audit(arguments(root, node_memory_mb=.001))["checks"]["bc_payload_budget"]["status"] == "failed"
        assert audit.audit(arguments(root, node_memory_mb=None))["checks"]["bc_payload_budget"]["status"] == "unknown"
        assert full["source_io"]["maximum_values_in_one_read"] <= 1000000
    print("PASS real-NetCDF bounded header audit, every inlet node exact matching, newly refined-node/duplicate/NaN rejection and BC payload/budget accounting")


if __name__ == "__main__":
    main()
