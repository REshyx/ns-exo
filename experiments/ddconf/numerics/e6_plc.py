"""Frozen y30/y65 marked PLC and equal-budget prescribed point recipes."""
import bisect
import csv
import ctypes
import hashlib
import importlib.util
import itertools
import json
import math
import os
from pathlib import Path

from e6_geometry import Domain, FACES, add, audit_segments, audit_surface, bounds, cross, det, dot, mesh_quality, mul, norm, require, sub, volume

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("e6_readonly_exodus", ROOT / "experiments/ddconf/input_audit.py")
exo = importlib.util.module_from_spec(spec); spec.loader.exec_module(exo)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as source:
        for chunk in iter(lambda: source.read(1024**2), b""): h.update(chunk)
    return h.hexdigest()


def fingerprint(path):
    path = Path(path).resolve(); before = path.stat(); require(before.st_size <= 32*1024**2, "E6 small-input bound")
    h = hashlib.sha256(); count = 0
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        require((opened.st_dev, opened.st_ino, opened.st_size) == (before.st_dev, before.st_ino, before.st_size), "Input inode changed")
        while count <= before.st_size:
            block = stream.read(min(1024**2, before.st_size+1-count))
            if not block: break
            h.update(block); count += len(block)
        after_fd = os.fstat(stream.fileno())
    after = path.stat()
    key = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)
    require(count == before.st_size and key(before) == key(after_fd) == key(after), "Input changed while hashing")
    return {"path": str(path), "bytes": count, "sha256": h.hexdigest()}


def signature(value): return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def point_key(point):
    require(len(point) == 3 and all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in point), "Finite float64 XYZ required")
    return tuple((0. if v == 0 else float(v)).hex() for v in point)


def incidence(tets):
    faces = {}; unique = set()
    for cell, tet in enumerate(tets):
        require(len(set(tet)) == 4 and tuple(sorted(tet)) not in unique, "Repeated/invalid tetrahedron")
        unique.add(tuple(sorted(tet)))
        for side, pattern in enumerate(FACES, 1):
            face = tuple(tet[i] for i in pattern); rows = faces.setdefault(tuple(sorted(face)), [])
            rows.append((cell, side, face)); require(len(rows) <= 2, "Nonmanifold tetrahedral face")
            if len(rows) == 2:
                parity = lambda f: sum(f[a] > f[b] for a, b in itertools.combinations(range(3), 2)) % 2
                require(parity(rows[0][2]) != parity(rows[1][2]), "Same-side/nonoriented internal tetrahedral face")
    return faces


def boundary_bindings(path, side_sets):
    boundary, _parsed_roles = exo.boundary_config(path)
    require(boundary["mesh_length_unit"] == "cm", "Route-A recipes require declared cm units")
    labels = {x["id"]: x["name"] for x in side_sets}; roles = {}; closure = [fingerprint(path)]
    for role, name in (("inlet", "inlets"), ("wall", "walls")):
        for row in boundary[name]:
            require(labels.get(row["id"]) == row["side_set"] and row["id"] not in roles, "Boundary ID/name/role mismatch")
            roles[row["id"]] = role
            if row.get("scale_file"): closure.append(fingerprint(path.parent / row["scale_file"]))
    require(boundary["outlet"].get("model") == "rc", "Synthetic E6 uses the original RC closure")
    table = path.parent / boundary["outlet"]["parameters"]; closure.append(fingerprint(table))
    with table.open(newline="") as stream:
        outlets = list(csv.DictReader(stream))
    require(len(outlets) == 2 and [int(x["outlet_index"]) for x in outlets] == [1, 2], "Frozen Y recipes require two ordered outlets")
    for row in outlets:
        identifier = int(row["face_set_id"])
        require(labels.get(identifier) == row["side_set"] and identifier not in roles, "Outlet ID/name/role mismatch")
        require(all(math.isfinite(float(row[k])) for k in ("Rp", "Rd", "C", "L")), "Nonfinite RC input")
        roles[identifier] = "outlet"
    require(set(roles) == set(labels), "A source boundary marker has no physical role")
    return boundary, roles, closure


def read_source(root, case):
    require(case in ("y30", "y65"), "First E6 route-A backend is only frozen y30/y65")
    root = Path(root).resolve(); path = root / "geometry" / case / "fine.e"; start = fingerprint(path)
    reader = exo.Exodus(path)
    try:
        header = reader.header(); require(header["dimension"] == 3 and 4 <= header["nodes"] <= 20000 and 1 <= header["elements"] <= 100000, "Small TET4 source bound")
        points = reader.coordinates(0, header["nodes"]); require(len({point_key(p) for p in points}) == len(points), "Duplicate source coordinates/entities")
        tets = []
        for block in header["blocks"]:
            require(block["corners"] == 4 and block["elem_type"].upper() in ("TET4", "TETRA", "TETRA4"), "Only TET4 blocks supported")
            values = reader.read(block["variable"], [0, 0], [block["cells"], 4], "int")
            tets.extend(tuple(v-1 for v in values[i:i+4]) for i in range(0, len(values), 4))
        require(all(all(0 <= v < len(points) for v in t) and volume([points[v] for v in t]) > 0 for t in tets), "Source TET4 orientation/index failure")
        all_faces = incidence(tets); exterior = {k: rows[0] for k, rows in all_faces.items() if len(rows) == 1}; marked = {}
        for group in header["side_sets"]:
            count = group["faces"]; elements = reader.read("elem_ss"+str(group["index"]), [0], [count], "int"); sides = reader.read("side_ss"+str(group["index"]), [0], [count], "int")
            for cell, side in zip(elements, sides):
                require(1 <= cell <= len(tets) and 1 <= side <= 4, "Illegal source SideSet elem/side")
                face = tuple(tets[cell-1][i] for i in FACES[side-1]); key = tuple(sorted(face))
                require(key in exterior and key not in marked, "Duplicate/nonexterior source SideSet facet")
                marked[key] = (face, group["id"])
        require(set(marked) == set(exterior), "Source SideSets do not cover the entire exterior exactly once")
        original_facets = [marked[k] for k in sorted(marked)]
        boundary, roles, closure = boundary_bindings(root / "cases/boundary" / case / "boundary.json", header["side_sets"])
        names = boundary["fields"]["normal"]; fields = {name: reader.field(header["nodal_fields"].index(name), range(len(points))) for name in names}
        require(all(math.isfinite(x) for data in fields.values() for x in data.values()), "Source nonfinite nodal field; no canonicalization in E6")
    finally: reader.close()
    require(fingerprint(path) == start, "Frozen source changed while reading")
    ids = sorted({v for face, _ in original_facets for v in face}); remap = {v: i for i, v in enumerate(ids)}
    surface = [points[v] for v in ids]; facets = [(tuple(remap[v] for v in face), marker) for face, marker in original_facets]
    domain = Domain(points, tets, original_facets); surface_audit = audit_surface(surface, facets, domain.epsilon)
    source_volume = sum(volume([points[v] for v in t]) for t in tets)
    require(abs(surface_audit["signed_volume"]-source_volume) <= 1.e-10*source_volume, "PLC/source tetrahedra volume mismatch")
    graph = root / "geometry" / case / "graph.txt"; closure += [fingerprint(graph)]
    essential = {v for face, marker in facets if roles[marker] in ("inlet", "wall") for v in face}
    return {"case": case, "source": start, "points": points, "tets": tets, "original_facets": original_facets,
        "surface_points": surface, "facets": facets, "surface_to_fine": ids, "fields": fields, "field_names": names,
        "side_sets": [{"id": s["id"], "name": s["name"], "role": roles[s["id"]]} for s in header["side_sets"]],
        "BC": boundary, "BC_closure": closure, "graph_path": str(graph), "surface_audit": surface_audit,
        "fine_volume": source_volume, "domain": domain, "essential_surface_vertices": len(essential),
        "PLC_signature": signature({"points": [point_key(p) for p in surface], "facets": facets})}


def halton(index, base):
    result, fraction = 0., 1./base
    while index:
        result += fraction*(index % base); index //= base; fraction /= base
    return result


def volume_points(source, count, seed):
    points, tets, domain = source["points"], source["tets"], source["domain"]
    cumulative = []; total = 0.
    for tet in tets: total += volume([points[v] for v in tet]); cumulative.append(total)
    result, receipts = [], []
    for candidate in range(seed+1, seed+1+max(10000, count*100)):
        cell = min(len(tets)-1, bisect.bisect_left(cumulative, halton(candidate, 2)*total))
        weights = [-math.log(halton(candidate, b)) for b in (3, 5, 7, 11)]; weights = [v/sum(weights) for v in weights]
        p = tuple(sum(weights[i]*points[tets[cell][i]][d] for i in range(4)) for d in range(3))
        if min([domain.distance(p)] + [norm(sub(p, q)) for q in result]) <= domain.margin: continue
        witness = domain.check_point(p); result.append(p); receipts.append(dict(candidate=candidate, **witness))
        if len(result) == count:
            return result, {"policy": "deterministic volume-CDF Halton + exponential simplex weights", "seed_offset": seed,
                "candidate_attempts": candidate-seed, "rejections": candidate-seed-count, "witnesses": receipts}
    raise ValueError("Ordinary volume-point budget infeasible under fixed attempts/spacing")


def centerline_points(source, count):
    rows = Path(source["graph_path"]).read_text().splitlines(); n, m, ends = map(int, rows[0].split())
    require(n <= 10000 and m == n-1 and ends == 3, "First route-A centerline requires one three-arm tree")
    values = [tuple(map(float, row.split())) for row in rows[1:n+1]]
    require(all(len(p) == 4 and all(math.isfinite(v) for v in p) and p[3] > 0 for p in values), "Invalid graph XYZ/radius")
    adjacency = [set() for _ in values]
    for row in rows[n+1:n+1+m]:
        a, b = map(int, row.split()); require(0 <= a < n and 0 <= b < n and a != b and b not in adjacency[a], "Invalid/repeated graph edge")
        adjacency[a].add(b); adjacency[b].add(a)
    junctions = [i for i, a in enumerate(adjacency) if len(a) == 3]; leaves = [i for i, a in enumerate(adjacency) if len(a) == 1]
    require(len(junctions) == 1 and len(leaves) == 3 and all(len(a) in (1, 2, 3) for a in adjacency), "Unsupported graph topology")
    terminals = [row.split() for row in rows[n+1+m:]]
    require(len(terminals) == 3 and {int(r[0]) for r in terminals} == set(leaves) and
            {r[1] for r in terminals} == {"inlet1", "side5", "side6"} and
            all(len(r) == 3 and int(r[2]) == (1 if r[1] == "inlet1" else 0) for r in terminals), "Frozen graph terminal binding mismatch")
    junction = junctions[0]; paths = []
    for first in sorted(adjacency[junction]):
        path, previous, node = [junction], junction, first
        while True:
            require(node not in path, "Graph cycle"); path.append(node)
            after = adjacency[node]-{previous}
            if not after: break
            require(len(after) == 1, "Unexpected branch"); previous, node = node, next(iter(after))
        lengths = [0.]
        for a, b in zip(path, path[1:]): lengths.append(lengths[-1]+norm(sub(values[b][:3], values[a][:3])))
        retreat = .25*values[path[-1]][3]; require(lengths[-1] > 2*retreat, "Short graph branch after fixed cap retreat")
        paths.append({"ids": path, "lengths": lengths, "length": lengths[-1]-retreat, "retreat_cm": retreat})
    require(sum(len(p["ids"])-1 for p in paths) == m and count >= 4, "Incomplete graph coverage or budget")
    quota = [(count-4)*p["length"]/sum(q["length"] for q in paths) for p in paths]; allocations = [1+int(q) for q in quota]
    for i in sorted(range(3), key=lambda i: (-(quota[i]-int(quota[i])), paths[i]["ids"][-1]))[:count-1-sum(allocations)]: allocations[i] += 1
    result, edges = [values[junction][:3]], []
    for branch, (path, number) in enumerate(zip(paths, allocations)):
        previous = 0
        for j in range(1, number+1):
            arc = path["length"]*j/number; k = min(len(path["ids"])-2, bisect.bisect_right(path["lengths"], arc)-1)
            a, b = [values[path["ids"][i]][:3] for i in (k, k+1)]; t = (arc-path["lengths"][k])/(path["lengths"][k+1]-path["lengths"][k]); p = add(a, mul(sub(b, a), t))
            result.append(p); edges.append((previous, len(result)-1)); previous = len(result)-1
        path["allocated_points"] = number
    domain = source["domain"]; witnesses = [domain.check_point(p) for p in result]
    require(len(result) == count and len({point_key(p) for p in result}) == count and all(norm(sub(a, b)) > domain.margin for a, b in itertools.combinations(result, 2)), "Centerline budget/spacing failure")
    segment_witnesses = [domain.check_segment(result[a], result[b]) for a, b in edges]
    segment_policy = audit_segments(result, edges, domain.margin)
    return result, edges, {"policy": "junction plus arc-length largest-remainder branch allocation; terminal retreat .25 radius", "branches": paths,
        "point_witnesses": witnesses, "segment_witnesses": segment_witnesses, "segment_pair_audit": segment_policy,
        "terminals": terminals, "fixed_spacing_cm": domain.margin}


def nodal_fields(source, points, witnesses):
    result = {name: [data[i] for i in source["surface_to_fine"]] for name, data in source["fields"].items()}
    for p, witness in zip(points, witnesses):
        cell, weights = witness["fine_cell"], witness["barycentric"]
        for name, data in source["fields"].items(): result[name].append(sum(w*data[i] for w, i in zip(weights, source["tets"][cell])))
    return result


def write_exodus(path, points, tets, marked_facets, side_sets, fields):
    """Explicit marker/field writer. Never guesses a unit-box boundary role."""
    path = Path(path); require(not path.exists(), "Fresh coarse Exodus output required")
    faces = incidence(tets); external = {k: rows[0] for k, rows in faces.items() if len(rows) == 1}
    markers = {}
    for face, marker in marked_facets:
        key = tuple(sorted(face)); require(key in external and key not in markers, "Writer missing/duplicate/extraneous marked facet"); markers[key] = marker
    require(set(markers) == set(external), "Writer needs exactly one marker on every exterior facet")
    groups = {s["id"]: [] for s in side_sets}; require(len(groups) == len(side_sets), "Duplicate writer SideSet ID")
    for key, marker in markers.items():
        require(marker in groups, "Writer marker has no named SideSet"); groups[marker].append(external[key])
    require(all(groups.values()) and fields and all(len(v) == len(points) and all(math.isfinite(x) for x in v) for v in fields.values()), "Incomplete writer labels/fields")
    require(all(len(name.encode()) <= 32 for name in [*fields, *(s["name"] for s in side_sets)]), "Exodus name bound")
    lib = exo.load_netcdf(); ncid = ctypes.c_int(); exo.nc_check(lib, lib.nc_create(str(path).encode(), 512 | 4, ctypes.byref(ncid)), "exclusive nc_create")
    dims, variables = {}, {}
    def dimension(name, size):
        value = ctypes.c_int(); exo.nc_check(lib, lib.nc_def_dim(ncid, name.encode(), ctypes.c_size_t(size), ctypes.byref(value)), name); dims[name] = value.value
    def variable(name, kind, names):
        value = ctypes.c_int(); ids = (ctypes.c_int*len(names))(*[dims[n] for n in names]); exo.nc_check(lib, lib.nc_def_var(ncid, name.encode(), kind, len(names), ids, ctypes.byref(value)), name); variables[name] = value.value; return value.value
    def text(identifier, name, value):
        raw = value.encode(); exo.nc_check(lib, lib.nc_put_att_text(ncid, identifier, name.encode(), len(raw), raw), name)
    def put(name, values, real=False):
        ctype, method = (ctypes.c_double, lib.nc_put_var_double) if real else (ctypes.c_int, lib.nc_put_var_int)
        exo.nc_check(lib, method(ncid, variables[name], (ctype*len(values))(*values)), name)
    try:
        for name, size in {"time_step": 0, "len_string": 33, "len_line": 81, "len_name": 33, "four": 4, "num_dim": 3,
                "num_nodes": len(points), "num_elem": len(tets), "num_el_blk": 1, "num_el_in_blk1": len(tets), "num_nod_per_el1": 4,
                "num_side_sets": len(side_sets), "num_nod_var": len(fields)}.items(): dimension(name, size)
        text(-1, "title", "DDCONF E6 frozen marked PLC new construction; not solver qualification"); text(-1, "mesh_length_unit", "cm")
        for name in ("api_version", "version"):
            value = ctypes.c_float(8.0); exo.nc_check(lib, lib.nc_put_att_float(ncid, -1, name.encode(), 5, 1, ctypes.byref(value)), name)
        for name, value in (("floating_point_word_size", 8), ("file_size", 1)):
            number = ctypes.c_int(value); exo.nc_check(lib, lib.nc_put_att_int(ncid, -1, name.encode(), 4, 1, ctypes.byref(number)), name)
        variable("time_whole", 6, ["time_step"])
        for axis in "xyz": variable("coord"+axis, 6, ["num_nodes"])
        for i in range(len(fields)): variable("vals_nod_var"+str(i+1), 6, ["time_step", "num_nodes"])
        variable("name_nod_var", 2, ["num_nod_var", "len_string"])
        variable("eb_status", 4, ["num_el_blk"]); text(variable("eb_prop1", 4, ["num_el_blk"]), "name", "ID")
        text(variable("connect1", 4, ["num_el_in_blk1", "num_nod_per_el1"]), "elem_type", "TET4")
        variable("ss_status", 4, ["num_side_sets"]); text(variable("ss_prop1", 4, ["num_side_sets"]), "name", "ID"); variable("ss_names", 2, ["num_side_sets", "len_name"])
        for i, group in enumerate(side_sets, 1):
            name = "num_side_ss"+str(i); dimension(name, len(groups[group["id"]])); variable("elem_ss"+str(i), 4, [name]); variable("side_ss"+str(i), 4, [name])
        exo.nc_check(lib, lib.nc_enddef(ncid), "nc_enddef")
        for d, axis in enumerate("xyz"): put("coord"+axis, [p[d] for p in points], True)
        put("eb_status", [1]); put("eb_prop1", [1]); put("connect1", [v+1 for tet in tets for v in tet]); put("ss_status", [1]*len(side_sets)); put("ss_prop1", [s["id"] for s in side_sets])
        for name, values in (("ss_names", [s["name"] for s in side_sets]), ("name_nod_var", list(fields))):
            raw = b"".join(s.encode().ljust(33, b"\0") for s in values); exo.nc_check(lib, lib.nc_put_var_text(ncid, variables[name], raw), name)
        for i, group in enumerate(side_sets, 1):
            rows = groups[group["id"]]; put("elem_ss"+str(i), [r[0]+1 for r in rows]); put("side_ss"+str(i), [r[1] for r in rows])
        for i, values in enumerate(fields.values(), 1):
            exo.nc_check(lib, lib.nc_put_vara_double(ncid, variables["vals_nod_var"+str(i)], (ctypes.c_size_t*2)(0, 0), (ctypes.c_size_t*2)(1, len(points)), (ctypes.c_double*len(values))(*values)), "nodal fields")
        exo.nc_check(lib, lib.nc_put_vara_double(ncid, variables["time_whole"], (ctypes.c_size_t*1)(0), (ctypes.c_size_t*1)(1), (ctypes.c_double*1)(0)), "time")
    finally: exo.nc_check(lib, lib.nc_close(ncid), "nc_close")
