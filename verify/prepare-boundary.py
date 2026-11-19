#!/usr/bin/env python3
"""Convert the four frozen legacy boundary inputs to explicit case manifests."""
import csv
import ctypes as C
import filecmp
import io
import json
import math
import os
from pathlib import Path
import re
import shlex

PROJECT = Path(__file__).resolve().parents[1]
BASELINE = PROJECT / "baseline"
CHECK = BASELINE / "boundary-config"
CASES = PROJECT / "cases" / "boundary"
OPTION = re.compile(r"^-[A-Za-z_]")
INLET_TABLE = re.compile(r"^-inlet(\d*)_scale_file$")
WK_COLUMNS = ("rp", "rd", "c", "l")
BOUNDARY_KEYS = {
    "-bc_exodus_profile", "-inlet_scale", "-outlet_pressure_type", "-outlet_bc",
    "-outlet_wk_pv", "-outlet_wk_pd0",
} | {"-outlet_wk_{}_file".format(column) for column in WK_COLUMNS}


def options(args):
    index = 0
    while index < len(args):
        key = args[index]
        if not OPTION.match(key):
            raise ValueError("Expected argument key, got " + key)
        index += 1
        if index < len(args) and not OPTION.match(args[index]):
            yield key, [args[index]]
            index += 1
        else:
            yield key, []


def write_args(path, args):
    path.write_text("".join(arg + "\n" for arg in args))


def work6_args():
    work6 = PROJECT.parent / "work6"
    captured = CHECK / "work6-rcrl" / "original-command.txt"
    if captured.is_file():
        command = captured.read_text().strip()
    else:
        logs = list((work6 / "01_alg_dd" / "logs").glob("*_j21857966_*.log"))
        if len(logs) != 1:
            raise ValueError("Expected one work6 log for job 21857966")
        with logs[0].open() as stream:
            for line in stream:
                if line.strip() == "----- command -----":
                    break
            else:
                raise ValueError("Could not find the historical command")
            command = next(stream).strip()
        captured.write_text(command + "\n")
    words = shlex.split(command)
    if words[:3] != ["mpiexec", "-n", "30"]:
        raise ValueError("Unexpected reference command for work6")
    inputs = BASELINE / "p2p1" / "inputs"
    args = ["-mesh_coarsen_work6"]
    for key, values in options(words[4:]):
        if key == "-mesh" or INLET_TABLE.match(key) or key in BOUNDARY_KEYS and key.endswith("_file"):
            original = Path(values[0])
            target = inputs / ("mesh" if key == "-mesh" else "") / original.name
            if not target.is_file() or original.is_file() and not filecmp.cmp(original, target, shallow=False):
                raise ValueError("Existing input snapshot differs from work6 input " + str(original))
            values = [str(target)]
        elif key in ("-vtk_monitor_dir", "-log_view", "-options_view"):
            values = [{"-vtk_monitor_dir": "vtk", "-log_view": ":solver.logview", "-options_view": ":solver.opts"}[key]]
        args.extend([key] + values)
    args.extend(["-ts_max_steps", "1", "-vtk_monitor", "false", "-ts_max_snes_failures", "1"])
    return args


def metadata(mesh):
    arch = BASELINE / "petsc" / "arch-linux-c-release-plex"
    header = (arch / "include" / "exodusII.h").read_text()
    major, minor = (
        int(re.search(r"^#define\s+EXODUS_VERSION_" + part + r"\s+(\d+)", header, re.M)[1])
        for part in ("MAJOR", "MINOR")
    )
    lib = C.CDLL(str(arch / "lib" / "libexodus.so"))
    integer, ptr, chars = C.c_int, C.c_void_p, C.c_char_p
    lib.ex_open_int.argtypes = [chars, integer, C.POINTER(integer), C.POINTER(integer), C.POINTER(C.c_float), integer]
    lib.ex_get_init.argtypes = [integer, ptr, ptr, ptr, ptr, ptr, ptr, ptr]
    lib.ex_get_variable_param.argtypes = [integer, integer, C.POINTER(integer)]
    lib.ex_get_variable_names.argtypes = [integer, integer, integer, C.POINTER(chars)]
    lib.ex_get_ids.argtypes = [integer, integer, ptr]
    lib.ex_get_name.argtypes = [integer, integer, C.c_int64, ptr]
    lib.ex_close.argtypes = [integer]
    ex_read, nodal, side_set = 2, 14, 3

    def check(code):
        if code:
            raise ValueError("Exodus read of {} returned {}".format(mesh, code))

    cpu, io_size, version = integer(8), integer(0), C.c_float()
    file = lib.ex_open_int(os.fsencode(mesh), ex_read, C.byref(cpu), C.byref(io_size), C.byref(version), 100 * major + minor)
    if file < 0:
        raise ValueError("Could not open " + mesh)
    try:
        dims = [integer() for _ in range(6)]
        check(lib.ex_get_init(file, C.create_string_buffer(257), *(C.byref(n) for n in dims)))
        nfields = integer()
        check(lib.ex_get_variable_param(file, nodal, C.byref(nfields)))
        names = [C.create_string_buffer(257) for _ in range(nfields.value)]
        field_ptrs = (chars * len(names))(*(C.cast(name, chars) for name in names))
        check(lib.ex_get_variable_names(file, nodal, nfields, field_ptrs))
        ids = (integer * dims[5].value)()
        check(lib.ex_get_ids(file, side_set, ids))
        bindings = []
        for face_id in sorted(ids):
            name = C.create_string_buffer(257)
            check(lib.ex_get_name(file, side_set, face_id, name))
            bindings.append({"side_set": name.value.decode(), "id": face_id})
        return [buf.value.decode() for buf in names], bindings
    finally:
        check(lib.ex_close(file))


def read_coefficients(file, count):
    values = []
    for line in Path(file).read_text().splitlines():
        data = line.split("#", 1)[0].split()
        if not data or data[0][0].isalpha() or data[0][0] == "_":
            continue
        values.extend(data)
    if len(values) != count or any(not math.isfinite(float(value)) for value in values):
        raise ValueError("Wrong number of finite coefficients in " + file)
    return values


def prepare(case, args, ranks, unit, solver, steps):
    run = CHECK / case
    folder = CASES / case
    folder.mkdir(exist_ok=True, parents=True)
    manifest = folder / "boundary.json"
    kept = []
    values = {}
    for key, value in options(args):
        if key in BOUNDARY_KEYS or INLET_TABLE.match(key):
            values[key] = value[0] if value else True
        else:
            kept.extend([key] + value)
    mesh = [value[0] for key, value in options(args) if key == "-mesh"][-1]
    fields, sides = metadata(mesh)
    profile = values.get("-bc_exodus_profile", False) not in (False, "false", "0", "no")
    normal = fields[:3]
    if not profile:
        for field in fields:
            for i, axis in enumerate("xyz"):
                if "Normal_" + axis in field or "normal_" + axis in field:
                    normal[i] = field
    config = {
        "version": 1,
        "mesh_length_unit": unit,
        "fields": {"normal": normal},
        "inlet_scale": float(values.get("-inlet_scale", 1)),
        "inlets": [],
        "walls": [],
        "outlet": {},
    }
    if profile:
        config["fields"].update(amplitude=fields[3], pressure=fields[4])
    if "-inlet_scale_file" in values:
        config["inlet_scale_file"] = os.path.relpath(values["-inlet_scale_file"], folder)
    outlets = []
    for face in sides:
        name = face["side_set"]
        if name.startswith("inlet"):
            match = re.match(r"\d+", name[5:].lstrip("_"))
            number = max(1, int(match[0])) if match else 1
            face["number"] = number
            flag = "-inlet{}_scale_file".format(number)
            if flag in values:
                face["scale_file"] = os.path.relpath(values[flag], folder)
            config["inlets"].append(face)
        elif name.startswith("wall"):
            config["walls"].append(face)
        elif not profile or name.startswith("outlet"):
            outlets.append(face)
    model = "face_pressure" if solver == "ns_fvm" else values.get("-outlet_bc", values.get("-outlet_pressure_type", "traction"))
    outlet = config["outlet"]
    outlet["model"] = model
    table = None
    if model in ("rc", "rcr", "rcrl"):
        columns = [read_coefficients(values["-outlet_wk_{}_file".format(col)], len(outlets)) for col in WK_COLUMNS]
        text = io.StringIO()
        rows = csv.writer(text, lineterminator="\n")
        rows.writerow(("outlet_index", "side_set", "face_set_id", "Rp", "Rd", "C", "L"))
        for index, (face, coefficients) in enumerate(zip(outlets, zip(*columns)), 1):
            rows.writerow((index, face["side_set"], face["id"], *coefficients))
        table = text.getvalue()
        outlet["parameters"] = "outlets.csv"
        for key in ("pv", "pd0"):
            if "-outlet_wk_" + key in values:
                outlet[key] = float(values["-outlet_wk_" + key])
    else:
        outlet["side_sets"] = outlets
        if not profile:
            outlet["pressure"] = 0
    manifest.write_text(json.dumps(config, indent=2) + "\n")
    write_args(run / "legacy.args", args)
    write_args(run / "config.args", kept + ["-bc_config", str(manifest)])
    (run / "solver.txt").write_text(solver + "\n")
    (run / "ranks.txt").write_text(str(ranks) + "\n")
    (run / "steps.txt").write_text(str(steps) + "\n")
    (run / "mesh.txt").write_text(mesh + "\n")
    print("{}: {} inlet, {} wall, {} outlet, {} ({} rank replay)".format(
        case, len(config["inlets"]), len(config["walls"]), len(outlets), model, ranks))
    return table


def main():
    sources = [
        ("round-tube", "round-tube", 16, "native", "ns_fem", 1),
        ("work6-rcrl", None, 30, "cm", "ns_fem", 1),
        ("cl-paper", "cl-paper", 8, "cm", "ns_fem", 3),
        ("schur-amg", "23137786", 16, "mm", "ns_fvm", 1),
    ]
    tables = {}
    for case, source, ranks, unit, solver, steps in sources:
        (CHECK / case).mkdir(exist_ok=True, parents=True)
        if source is None:
            args = work6_args()
        else:
            snapshot = BASELINE / source
            args = (snapshot / "arguments.txt").read_text().splitlines()
            extra = snapshot / "candidate-arguments.txt"
            if extra.is_file():
                args.extend(extra.read_text().splitlines())
        table = prepare(case, args, ranks, unit, solver, steps)
        if table is not None:
            tables[case] = table

    for case, table in tables.items():
        shared = sum(table == other for other in tables.values()) > 1
        target = CASES / case / "outlets.csv"
        if shared:
            (CASES / "outlets.csv").write_text(table)
            if target.is_symlink():
                target.unlink()
            if not target.exists():
                target.symlink_to("../outlets.csv")
            elif target.read_text() != table:
                raise ValueError("Existing indexed table differs: " + str(target))
        else:
            target.write_text(table)


if __name__ == "__main__":
    main()
