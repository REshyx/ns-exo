#!/usr/bin/env python3
"""Read-only Exodus metadata, complete inlet matching and replicated BC memory audit."""

import argparse
import bisect
import collections
import csv
import ctypes
import hashlib
import json
import math
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from exodus_netcdf import load_netcdf, nc_check

FACES = ((0, 1, 3), (1, 2, 3), (0, 3, 2), (0, 2, 1))
INT_MAX = 2147483647


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def unique_json(path):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("Duplicate JSON key " + key)
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=pairs)


class Exodus:
    def __init__(self, path, chunk=65536):
        self.path, self.chunk = Path(path).resolve(), chunk
        self.lib = load_netcdf()
        self.reads = collections.Counter()
        self.max_read_values = 0
        self.lib.nc_strerror.restype = ctypes.c_char_p
        self.lib.nc_open.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
        self.lib.nc_close.argtypes = [ctypes.c_int]
        self.lib.nc_get_vara_double.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_double)]
        self.lib.nc_get_vara_longlong.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_longlong)]
        self.lib.nc_get_vara_text.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p]
        identifier = ctypes.c_int()
        nc_check(self.lib, self.lib.nc_open(os.fsencode(self.path), 0, ctypes.byref(identifier)), "read-only nc_open")
        self.id = identifier.value
        count = ctypes.c_int()
        nc_check(self.lib, self.lib.nc_inq_ndims(self.id, ctypes.byref(count)), "nc_inq_ndims")
        if count.value > 4096:
            raise ValueError("Unexpectedly many dimensions")
        self.dimensions, self.dim_ids = {}, {}
        for index in range(count.value):
            name, length = ctypes.create_string_buffer(257), ctypes.c_size_t()
            nc_check(self.lib, self.lib.nc_inq_dim(self.id, index, name, ctypes.byref(length)), "nc_inq_dim")
            self.dimensions[name.value.decode()] = length.value
            self.dim_ids[index] = length.value

    def close(self):
        nc_check(self.lib, self.lib.nc_close(self.id), "nc_close")

    def variable(self, name, optional=False):
        identifier = ctypes.c_int()
        code = self.lib.nc_inq_varid(self.id, name.encode(), ctypes.byref(identifier))
        if code and optional:
            return None
        nc_check(self.lib, code, "variable " + name)
        n, kind = ctypes.c_int(), ctypes.c_int()
        nc_check(self.lib, self.lib.nc_inq_varndims(self.id, identifier, ctypes.byref(n)), "variable dimensions")
        nc_check(self.lib, self.lib.nc_inq_vartype(self.id, identifier, ctypes.byref(kind)), "variable type")
        ids = (ctypes.c_int * n.value)()
        nc_check(self.lib, self.lib.nc_inq_vardimid(self.id, identifier, ids), "variable dimension IDs")
        return {"id": identifier.value, "shape": [self.dim_ids[x] for x in ids], "type": kind.value}

    def text_attribute(self, variable, name):
        n = ctypes.c_size_t()
        if self.lib.nc_inq_attlen(self.id, variable, name.encode(), ctypes.byref(n)):
            return None
        if n.value > 1000000:
            raise ValueError("Oversize attribute")
        data = ctypes.create_string_buffer(n.value + 1)
        nc_check(self.lib, self.lib.nc_get_att_text(self.id, variable, name.encode(), data), "attribute " + name)
        return data.value.decode("utf-8", "replace").strip()

    def read(self, name, start, count, kind="real"):
        variable = self.variable(name)
        if len(start) != len(variable["shape"]) or any(s < 0 or n < 0 or s + n > bound for s, n, bound in zip(start, count, variable["shape"])):
            raise ValueError("Invalid slice for " + name)
        size = math.prod(count)
        if size > max(self.chunk * 4, 1000000):
            raise ValueError("Refusing an unbounded data read")
        starts, counts = (ctypes.c_size_t * len(start))(*start), (ctypes.c_size_t * len(count))(*count)
        ctype = {"real": ctypes.c_double, "int": ctypes.c_longlong, "text": ctypes.c_char}[kind]
        data = (ctype * size)()
        method = {"real": self.lib.nc_get_vara_double, "int": self.lib.nc_get_vara_longlong, "text": self.lib.nc_get_vara_text}[kind]
        nc_check(self.lib, method(self.id, variable["id"], starts, counts, data), "read slice " + name)
        self.reads[name] += size
        self.max_read_values = max(self.max_read_values, size)
        return bytes(data) if kind == "text" else list(data)

    def vector(self, name, kind="int"):
        shape = self.variable(name)["shape"]
        if len(shape) != 1:
            raise ValueError("Expected vector " + name)
        for first in range(0, shape[0], self.chunk):
            yield from self.read(name, [first], [min(self.chunk, shape[0] - first)], kind)

    def names(self, name):
        variable = self.variable(name)
        if variable["type"] != 2 or len(variable["shape"]) != 2:
            raise ValueError("Expected char rows in " + name)
        rows, width = variable["shape"]
        if rows * width > 1000000:
            raise ValueError("Oversize name table")
        text = self.read(name, [0, 0], [rows, width], "text")
        return [text[i * width:(i + 1) * width].split(b"\0", 1)[0].decode("utf-8", "replace").strip() for i in range(rows)]

    def header(self):
        d = self.dimensions
        blocks, offset = [], 0
        for i in range(1, d.get("num_el_blk", 0) + 1):
            name = "connect" + str(i)
            variable = self.variable(name)
            cells, corners = variable["shape"]
            blocks.append({"variable": name, "offset": offset, "cells": cells, "corners": corners,
                           "elem_type": self.text_attribute(variable["id"], "elem_type")})
            offset += cells
        ids = list(self.vector("ss_prop1")) if d.get("num_side_sets", 0) else []
        names = self.names("ss_names") if ids else []
        if len(ids) != len(set(ids)) or len(ids) != len(names):
            raise ValueError("Invalid side set IDs/names")
        side_sets = [{"index": i, "id": identifier, "name": name,
                      "faces": d.get("num_side_ss" + str(i), 0)} for i, (identifier, name) in enumerate(zip(ids, names), 1)]
        fields = self.names("name_nod_var") if d.get("num_nod_var", 0) else []
        if offset != d.get("num_elem"):
            raise ValueError("Element block counts do not sum to num_elem")
        return {"path": str(self.path), "file_bytes": self.path.stat().st_size,
                "dimensions": d, "nodes": d.get("num_nodes"), "elements": d.get("num_elem"),
                "dimension": d.get("num_dim"), "blocks": blocks, "side_sets": side_sets,
                "nodal_fields": fields, "libnetcdf": str(self.lib._name)}

    def coordinates(self, first, count):
        if self.variable("coordx", optional=True):
            axes = [self.read("coord" + axis, [first], [count]) for axis in "xyz"]
        else:
            variable = self.variable("coord")
            if variable["shape"] != [3, self.dimensions["num_nodes"]]:
                raise ValueError("Unsupported compact coordinates")
            axes = [self.read("coord", [d, first], [1, count]) for d in range(3)]
        return list(zip(*axes))

    def selected_coordinates(self, ids):
        result = {}
        for first, count in ranges(ids, self.chunk):
            result.update((first + i, point) for i, point in enumerate(self.coordinates(first, count)))
        return result

    def field(self, field_index, ids):
        result = {}
        name = "vals_nod_var" + str(field_index + 1)
        separate = self.variable(name, optional=True)
        for first, count in ranges(ids, self.chunk):
            if separate:
                shape = separate["shape"]
                values = self.read(name, [0, first], [1, count]) if len(shape) == 2 else self.read(name, [first], [count])
            else:
                values = self.read("vals_nod_var", [0, field_index, first], [1, 1, count])
            result.update((first + i, value) for i, value in enumerate(values))
        return result


def ranges(ids, chunk):
    ordered = sorted(set(ids))
    if not ordered:
        return
    first, last = ordered[0], ordered[0]
    for value in ordered[1:]:
        if value == last + 1 and value - first < chunk:
            last = value
        else:
            yield first, last - first + 1
            first = last = value
    yield first, last - first + 1


def boundary_config(path):
    data = unique_json(path)
    if data.get("version") != 1 or len(data.get("fields", {}).get("normal", [])) != 3:
        raise ValueError("Boundary schema version 1 and three normal fields are required")
    normal = data["fields"]["normal"]
    if any(not isinstance(name, str) or not name for name in normal) or len(set(normal)) != 3:
        raise ValueError("Normal field names must be three distinct nonempty strings")
    inlets, walls = data.get("inlets", []), data.get("walls", [])
    outlets = data.get("outlet", {})
    table = outlets.get("parameters")
    if table:
        with (path.parent / table).open(encoding="utf-8-sig", newline="") as stream:
            sides = [{"id": int(row["face_set_id"]), "side_set": row["side_set"]} for row in csv.DictReader(stream)]
    else:
        sides = outlets.get("side_sets", [])
    if not inlets or not walls or not sides:
        raise ValueError("Missing inlet, wall or outlet bindings")
    if any(not isinstance(inlet.get("number"), int) or not 1 <= inlet["number"] <= 16 for inlet in inlets):
        raise ValueError("Inlet numbers must fit current BC_MAX_INLETS=16")
    roles = [(role, side) for role, items in (("inlet", inlets), ("wall", walls), ("outlet", sides)) for side in items]
    if len({side["id"] for _, side in roles}) != len(roles):
        raise ValueError("Boundary side sets have duplicate role assignments")
    return data, roles


def bindings(header, config, roles):
    available = {side["id"]: side for side in header["side_sets"]}
    errors = []
    for role, side in roles:
        actual = available.get(side["id"])
        if not actual or actual["name"] != side["side_set"] or actual["faces"] < 1:
            errors.append(f"Missing/nonmatching/nonempty {role} side set {side}")
    if set(available) != {side["id"] for _, side in roles}:
        errors.append("Boundary config does not bind exactly the mesh side sets")
    for name in config["fields"]["normal"] + [config["fields"].get("amplitude"), config["fields"].get("pressure")]:
        if name and header["nodal_fields"].count(name) != 1:
            errors.append("Missing or ambiguous nodal field " + name)
    if header["dimension"] != 3 or not header["nodes"] or not header["elements"]:
        errors.append("Expected a nonempty three-dimensional mesh")
    if any(block["corners"] != 4 or (block["elem_type"] or "").upper() not in ("TET4", "TETRA4", "TETRA") for block in header["blocks"]):
        errors.append("Complete inlet extraction currently requires TET4 blocks")
    if header["nodes"] and header["nodes"] * 3 > INT_MAX:
        errors.append("Current bc_data coordinate/normal MPI_Bcast count exceeds signed MPI int")
    if header["elements"] and header["elements"] > INT_MAX:
        errors.append("Current BcDataReadExodusLocal ex_get_init element count uses a 32-bit C int")
    return {"status": "failed" if errors else "passed", "passed": not errors, "errors": errors}


def inlet_nodes(reader, header, config, maximum, include_incident_tets=False):
    result = {}
    for inlet in config["inlets"]:
        side = next(s for s in header["side_sets"] if s["id"] == inlet["id"])
        rows = list(zip(reader.vector("elem_ss" + str(side["index"])), reader.vector("side_ss" + str(side["index"]))))
        if len(rows) != side["faces"]:
            raise ValueError("Side set face count mismatch")
        needed = collections.defaultdict(set)
        offsets = [b["offset"] for b in header["blocks"]]
        for cell, face in rows:
            if not 1 <= cell <= header["elements"] or not 1 <= face <= 4:
                raise ValueError("Invalid side set element/face")
            b = bisect.bisect_right(offsets, cell - 1) - 1
            needed[b].add(cell - 1 - offsets[b])
        connectivity = {}
        for block_index, indices in needed.items():
            block = header["blocks"][block_index]
            for first, count in ranges(indices, max(1, reader.chunk // 4)):
                flat = reader.read(block["variable"], [first, 0], [count, 4], "int")
                for i in range(count):
                    connectivity[block["offset"] + first + i + 1] = [x - 1 for x in flat[i * 4:(i + 1) * 4]]
        nodes, edges = set(), collections.Counter()
        incident = []
        for cell, face in rows:
            tet = connectivity[cell]
            vertices = [tet[j] for j in FACES[face - 1]]
            if any(not 0 <= n < header["nodes"] for n in vertices):
                raise ValueError("Connectivity node is outside num_nodes")
            nodes.update(vertices)
            if include_incident_tets:
                if len(set(tet)) != 4 or any(not 0 <= n < header["nodes"] for n in tet):
                    raise ValueError("Invalid inlet incident tetrahedron")
                opposite, = set(tet).difference(vertices)
                incident.append((*vertices, opposite))
            for a, b in ((0, 1), (1, 2), (2, 0)):
                edges[tuple(sorted((vertices[a], vertices[b])))] += 1
        if len(nodes) > maximum:
            raise ValueError("Inlet node audit exceeds explicit --max-boundary-nodes limit")
        if any(count > 2 for count in edges.values()):
            raise ValueError("Nonmanifold inlet patch")
        rim = {node for edge, count in edges.items() if count == 1 for node in edge}
        result[inlet["id"]] = {"nodes": nodes, "rim": rim, "faces": len(rows)}
        if include_incident_tets:
            result[inlet["id"]]["incident"] = incident
    return result


def coverage(source, header, target, target_header, config, maximum):
    source_patches = inlet_nodes(source, header, config, maximum)
    target_patches = inlet_nodes(target, target_header, config, maximum)
    target_ids = set().union(*(patch["nodes"] for patch in target_patches.values()))
    if len(target_ids) > maximum:
        raise ValueError("Total inlet audit exceeds boundary-node limit")
    target_coords = target.selected_coordinates(target_ids)
    wanted = {tuple(point) for point in target_coords.values()}
    matches = collections.defaultdict(list)
    low, high, nonfinite = [math.inf] * 3, [-math.inf] * 3, 0
    # Stream the source coordinates to reflect the solver's global point search,
    # including duplicate coordinates outside the inlet patch. Never retain N points.
    matched_count = 0
    for first in range(0, header["nodes"], source.chunk):
        for i, point in enumerate(source.coordinates(first, min(source.chunk, header["nodes"] - first))):
            if not all(math.isfinite(x) for x in point):
                nonfinite += 1
                continue
            for d in range(3):
                low[d], high[d] = min(low[d], point[d]), max(high[d], point[d])
            if point in wanted:
                matches[point].append(first + i)
                matched_count += 1
                if matched_count > maximum:
                    raise ValueError("Global coordinate duplicates exceed boundary audit memory limit")
    field_ids = set().union(*(patch["nodes"] for patch in source_patches.values()))
    if len(field_ids) > maximum:
        raise ValueError("Total source inlet nodes exceed boundary audit memory limit")
    field_ids.update(node for ids in matches.values() for node in ids)
    names = config["fields"]["normal"] + ([config["fields"]["amplitude"]] if config["fields"].get("amplitude") else [])
    arrays = [source.field(header["nodal_fields"].index(name), field_ids) for name in names]
    profiles = {node: tuple(array[node] for array in arrays) for node in field_ids}
    rows = []
    for inlet in config["inlets"]:
        identifier = inlet["id"]
        patch, original = target_patches[identifier], source_patches[identifier]
        absent, ambiguous, bad, outside, zero, exact = [], [], [], [], 0, 0
        for node in sorted(patch["nodes"]):
            point = target_coords[node]
            ids = matches.get(point, [])
            if not ids:
                absent.append(node + 1)
                continue
            if not any(index in original["nodes"] for index in ids):
                outside.append(node + 1)
            values = [profiles[index] for index in ids]
            if any(not all(math.isfinite(x) for x in value) for value in values):
                bad.append(node + 1)
            elif len(set(values)) > 1:
                ambiguous.append(node + 1)
            else:
                exact += 1
                zero += all(x == 0 for x in values[0][:3])
        source_bad = [node + 1 for node in original["nodes"] if not all(math.isfinite(x) for x in profiles[node])]
        passed = not (absent or ambiguous or bad or outside or source_bad)
        rows.append({"id": identifier, "name": inlet["side_set"], "source_nodes": len(original["nodes"]),
                     "target_nodes": len(patch["nodes"]), "target_rim_nodes": len(patch["rim"]),
                     "exact_unambiguous_finite_nodes": exact, "unmatched_count": len(absent),
                     "ambiguous_global_coordinate_count": len(ambiguous), "nonfinite_profile_count": len(bad),
                     "global_match_outside_inlet_count": len(outside), "source_nonfinite_profile_count": len(source_bad),
                     "zero_vector_nodes": zero, "unmatched_first_ids": absent[:20],
                     "ambiguous_first_ids": ambiguous[:20], "passed": passed})
    bbox = {"min": low, "max": high} if not nonfinite else None
    passed = nonfinite == 0 and all(row["passed"] for row in rows)
    return {"status": "passed" if passed else "failed", "passed": passed,
            "scope": "all_target_inlet_nodes_exact_global_source_coordinate_and_finite_profile_coverage",
            "inlets": rows, "nonfinite_source_coordinates": nonfinite, "source_bbox": bbox,
            "limitations": ["Exact-match audit does not modify interpolation or prove physical inlet-profile accuracy.",
                            "Zero profiles are counted and not automatically called erroneous; inlet-rim zeros can be legitimate.",
                            "No nearest-node tolerance match is promoted to an exact coordinate match."]}


def type_sizes(args):
    real, integer, config = args.real_bytes, args.int_bytes, None
    candidate = args.petsc_config
    if candidate is None and os.environ.get("PETSC_DIR"):
        candidate = Path(os.environ["PETSC_DIR"]) / os.environ.get("PETSC_ARCH", "") / "include/petscconf.h"
    if candidate and Path(candidate).is_file():
        candidate = Path(candidate).resolve()
        text = candidate.read_text()
        if real is None:
            if "#define PETSC_USE_REAL_DOUBLE 1" in text:
                real = 8
            elif "#define PETSC_USE_REAL_SINGLE 1" in text:
                real = 4
        if integer is None:
            integer = 8 if "#define PETSC_USE_64BIT_INDICES 1" in text else 4
        config = {"path": str(candidate), "sha256": sha256(candidate)}
    return {"real_bytes": real, "int_bytes": integer, "petsc_config": config,
            "status": "passed" if real is not None and integer is not None else "unknown"}


def waveform_samples(path):
    count, last = 0, None
    for line in path.read_text().splitlines():
        fields = line.split("#", 1)[0].split()
        if not fields:
            continue
        try:
            first = float(fields[0])
        except ValueError:
            continue
        if len(fields) < 2 or not all(math.isfinite(float(x)) for x in fields[:2]) or (last is not None and first < last):
            raise ValueError("Invalid waveform " + str(path))
        count, last = count + 1, first
    if count == 0:
        raise ValueError("Empty waveform " + str(path))
    return count


def memory_model(header, config, boundary_path, types, bbox, args):
    n, d, r, i = header["nodes"], header["dimension"], types["real_bytes"], types["int_bytes"]
    if r is None or i is None:
        return {"status": "unknown", "passed": False, "reason": "PetscReal/PetscInt byte sizes need configuration or explicit arguments"}
    n_in, n_wall = len(config["inlets"]), len(config["walls"])
    n_out = len(header["side_sets"]) - n_in - n_wall
    core = (2 * d + 2) * n * r
    next_bytes = n * i
    if bbox:
        dimensions = [math.ceil((hi - lo) / max((hi - lo) / 64, 1.e-6)) + 1 for lo, hi in zip(bbox["min"], bbox["max"])]
        head_lower = head_upper = math.prod(dimensions) * i
    else:
        dimensions = None
        head_lower, head_upper = i, 66 ** d * i
    waveforms = {}
    fallback = config.get("inlet_scale_file")
    if fallback:
        waveforms["fallback"] = waveform_samples(boundary_path.parent / fallback)
    inlet_files = {}
    for inlet in config["inlets"]:
        number, filename = inlet.get("number"), inlet.get("scale_file")
        if number in inlet_files and inlet_files[number] != filename:
            raise ValueError("Inlets with the same number must use the same waveform")
        inlet_files[number] = filename
    for number, filename in inlet_files.items():
        if filename:
            waveforms[str(number)] = waveform_samples(boundary_path.parent / filename)
    waveform_bytes = 2 * sum(waveforms.values()) * r
    ids = (2 * n_in + n_wall + n_out) * i
    lower, upper = core + next_bytes + head_lower + ids + waveform_bytes, core + next_bytes + head_upper + ids + waveform_bytes
    per_node = args.ranks_per_node if args.ranks_per_node is not None else 1 if args.ranks == 1 else None
    node_lower, node_upper = (lower * per_node, upper * per_node) if per_node is not None else (None, None)
    budget = int(args.node_memory_mb * 1024 ** 2) if args.node_memory_mb is not None else None
    payload_status = "unknown" if node_upper is None or budget is None else "failed" if node_lower > budget else "passed" if node_upper <= budget else "unknown"
    return {"status": payload_status, "passed": payload_status == "passed", "scope": "replicated_bc_dynamic_array_payload_only",
            "types": types, "nodes": n, "ranks": args.ranks, "ranks_per_node": per_node,
            "per_rank": {"coords_normals_speed_pressure_bytes": core, "grid_next_bytes": next_bytes,
                         "grid_head_bytes_lower": head_lower, "grid_head_bytes_upper": head_upper,
                         "grid_dimensions": dimensions, "boundary_id_arrays_bytes": ids,
                         "waveform_samples": waveforms, "waveform_arrays_bytes": waveform_bytes,
                         "payload_bytes_lower": lower, "payload_bytes_upper": upper},
            "per_node": {"payload_bytes_lower": node_lower, "payload_bytes_upper": node_upper,
                         "declared_budget_bytes": budget, "budget_source": "explicit --node-memory-mb" if budget is not None else "unknown"},
            "all_ranks_payload_bytes_lower": lower * args.ranks, "all_ranks_payload_bytes_upper": upper * args.ranks,
            "rank_zero_read_temporaries_bytes": (d + 1) * n * 8,
            "whole_job_fit": {"status": "unknown", "passed": False,
                              "reason": "DMPlex, matrices, Krylov, factors, allocator and node pressure require separate measured peak estimates"},
            "omitted": ["BcData and inlet context structs/alignment", "allocator overhead", "Exodus internals", "DMPlex and solution/solver storage"],
            "exactness": "Array payload follows current BcDataAllocate/BuildGrid/LoadTimeTables; full C++ object/RSS is not claimed."}


def resources():
    data = {"hostname": os.uname().nodename if hasattr(os, "uname") else None,
            "allocation_environment": {k: os.environ[k] for k in ("CCS_JOB_ID", "SLURM_JOB_ID", "SLURM_NTASKS") if k in os.environ},
            "scope": "current process/node observation, not a verified per-node job allocation budget"}
    if hasattr(os, "sched_getaffinity"):
        data["cpu_affinity"] = sorted(os.sched_getaffinity(0))
    path = Path("/proc/meminfo")
    if path.is_file():
        data["meminfo_bytes"] = {line.split(":")[0]: int(line.split()[1]) * 1024 for line in path.read_text().splitlines()
                                  if line.startswith(("MemTotal:", "MemAvailable:", "MemFree:"))}
    data["cgroup_files"] = {}
    for name in ("/proc/self/cgroup", "/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current", "/sys/fs/cgroup/memory/memory.limit_in_bytes", "/sys/fs/cgroup/memory/memory.usage_in_bytes"):
        path = Path(name)
        try:
            if path.is_file():
                data["cgroup_files"][name] = path.read_text().strip()
        except OSError as exc:
            data["cgroup_files"][name] = {"error": str(exc)}
    return data


def audit(args):
    source, target = None, None
    result = {"schema_version": 1, "scope": "read_only_exodus_inlet_integrity_and_bc_payload_preflight", "passed": False,
              "status": "incomplete", "resources": resources(), "checks": {}}
    try:
        boundary_path = args.bc.resolve()
        config, roles = boundary_config(boundary_path)
        source = Exodus(args.mesh, args.chunk_size)
        header = source.header()
        result["source_mesh"] = header
        result["boundary"] = {"path": str(boundary_path), "sha256": sha256(boundary_path)}
        result["checks"]["metadata"] = bindings(header, config, roles)
        cover = {"status": "unknown", "passed": False, "reason": "Use --check-inlets to audit every inlet query coordinate; header-only inspection cannot establish coverage"}
        if args.check_inlets and result["checks"]["metadata"]["passed"]:
            target = Exodus(args.target_mesh or args.mesh, args.chunk_size)
            target_header = target.header()
            result["target_mesh"] = target_header
            target_check = bindings(target_header, config, roles)
            result["checks"]["target_metadata"] = target_check
            if target_check["passed"]:
                cover = coverage(source, header, target, target_header, config, args.max_boundary_nodes)
        result["checks"]["inlet_coverage"] = cover
        result["checks"]["bc_payload_budget"] = memory_model(header, config, boundary_path, type_sizes(args), cover.get("source_bbox"), args)
        statuses = [item["status"] for item in result["checks"].values()]
        result["passed"] = all(status == "passed" for status in statuses)
        result["status"] = "passed" if result["passed"] else "failed" if "failed" in statuses else "incomplete"
        result["whole_job_admission"] = {"status": "unknown", "passed": False, "reason": "This scoped input/BC-payload audit never proves whole-job memory or numerical correctness."}
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        result.update(status="failed", passed=False, error=type(exc).__name__ + ": " + str(exc))
    finally:
        for label, reader in (("source", source), ("target", target)):
            if reader:
                result[label + "_io"] = {"values_read_by_variable": dict(reader.reads), "maximum_values_in_one_read": reader.max_read_values,
                                          "full_volume_coordinates_retained": False}
                reader.close()
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mesh", type=Path, required=True)
    parser.add_argument("--bc", type=Path, required=True)
    parser.add_argument("--target-mesh", type=Path)
    parser.add_argument("--check-inlets", action="store_true")
    parser.add_argument("--ranks", type=int, default=1)
    parser.add_argument("--ranks-per-node", type=int)
    parser.add_argument("--node-memory-mb", type=float)
    parser.add_argument("--petsc-config", type=Path)
    parser.add_argument("--real-bytes", type=int, choices=[4, 8, 16])
    parser.add_argument("--int-bytes", type=int, choices=[4, 8])
    parser.add_argument("--chunk-size", type=int, default=65536)
    parser.add_argument("--max-boundary-nodes", type=int, default=2000000)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    if args.ranks < 1 or args.chunk_size < 4 or args.max_boundary_nodes < 1 or (args.ranks_per_node is not None and not 1 <= args.ranks_per_node <= args.ranks):
        parser.error("positive ranks/chunk/boundary limit and ranks_per_node <= ranks required")
    if args.node_memory_mb is not None and (not math.isfinite(args.node_memory_mb) or args.node_memory_mb <= 0):
        parser.error("node memory must be finite and positive")
    try:
        result = audit(args)
    except SystemExit as exc:
        result = {"schema_version": 1, "scope": "read_only_exodus_inlet_integrity_and_bc_payload_preflight", "status": "incomplete", "passed": False, "error": str(exc)}
    text = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8") as stream:
            stream.write(text)
    else:
        print(text, end="")
    return 0 if result["status"] == "passed" else 1 if result["status"] == "failed" else 3


if __name__ == "__main__":
    raise SystemExit(main())
