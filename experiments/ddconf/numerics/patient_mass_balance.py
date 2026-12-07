"""Replay closed patient inlet P1 integrals against printed 56-outlet histories.

This is a derived boundary-flow comparison, not a solver acceptance test. No
mesh, executable, scheduler or live remote path is opened.
"""
import argparse
from collections import Counter
import csv
from decimal import Decimal
from fractions import Fraction
import gzip
import hashlib
import io
import json
import math
from pathlib import Path, PurePosixPath
import re
import sys
import time


LIMIT = 64 * 1024**2
EXPANDED_LIMIT = 128 * 1024**2
NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
STATE = re.compile(rf"WK step outlet(\d+) FaceSet=(\d+) Q=({NUMBER}) dQdt=({NUMBER}) P=({NUMBER}) Pd=({NUMBER})")
MONITOR = re.compile(rf"(\d+) TS dt ({NUMBER}) time ({NUMBER})")
SHA = re.compile(r"[0-9a-f]{64}")
TIMES = [.001, .002, .003]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def strict_json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, "Duplicate JSON column: " + key)
            result[key] = value
        return result
    def real(token):
        value = float(token)
        require(math.isfinite(value), "Nonfinite JSON number")
        return value
    def constant(token):
        raise ValueError("Nonfinite JSON constant: " + token)
    return json.loads(data, object_pairs_hook=unique, parse_float=real, parse_constant=constant)


def finite(value):
    require(type(value) in (int, float) and math.isfinite(value), "Expected a finite real value")
    return float(value)


def integer(value, minimum=0):
    require(type(value) is int and value >= minimum, "Expected an integer in range")
    return value


def descriptor(ref):
    require(isinstance(ref, dict) and isinstance(ref.get("path"), str) and ref["path"]
            and type(ref.get("bytes")) is int and 0 <= ref["bytes"] <= LIMIT
            and SHA.fullmatch(str(ref.get("sha256", ""))), "Incomplete or oversized fingerprint")
    return ref


def same(left, right):
    return all(left[k] == right[k] for k in ("bytes", "sha256"))


def match_patient_inputs(inlet_inputs, solver_inputs, solver_cache, named_inputs):
    """Match the one topology cache by content and the physical boundary inputs by name and content."""
    require(set(solver_inputs) == named_inputs | {solver_cache} and solver_cache not in named_inputs,
            "Solver physical input roles differ")
    inlet_caches = set(inlet_inputs) - named_inputs
    require(named_inputs <= set(inlet_inputs) and len(inlet_caches) == 1, "Inlet physical input roles differ")
    inlet_cache = next(iter(inlet_caches))
    require(all(PurePosixPath(name).suffix == ".h5" for name in (inlet_cache, solver_cache)),
            "Expected one topology cache per input closure")
    require(all(ref["path"] == key for closure in (inlet_inputs, solver_inputs) for key, ref in closure.items()),
            "Physical file descriptor path differs from its recorded name")
    require(all(same(inlet_inputs[key], solver_inputs[key]) for key in named_inputs)
            and same(inlet_inputs[inlet_cache], solver_inputs[solver_cache]),
            "Inlet and solver physical input contents differ")
    return {"inlet_job": inlet_inputs[inlet_cache], "solver_job": solver_inputs[solver_cache]}


def fingerprint(path):
    path = Path(path)
    data = path.read_bytes()
    return dict(path=str(path), bytes=len(data), sha256=hashlib.sha256(data).hexdigest())


class Reader:
    """Only explicit local files; bounded reads and no live-path fallback."""
    def __init__(self, seconds=300):
        require(30 <= seconds <= 600, "Readback deadline must be 30..600 seconds")
        self.started, self.cpu_started = time.monotonic(), time.process_time()
        self.deadline = self.started + seconds
        self.total = 0
        self.reads = 0
        self.observed = {}

    def tick(self):
        require(time.monotonic() < self.deadline, "Derived readback deadline exceeded")

    def read(self, path, expected=None):
        self.tick()
        path = Path(path)
        require(not path.is_symlink() and path.is_file(), "Expected a regular local archived file")
        before = path.stat()
        require(before.st_size <= LIMIT, "Archived file exceeds the read bound")
        with path.open("rb") as stream:
            data = stream.read(before.st_size + 1)
        after = path.stat()
        require(len(data) == before.st_size and (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns)
                == (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns), "Archived input changed during read")
        self.total += len(data)
        self.reads += 1
        require(self.total <= 512 * 1024**2 and self.reads <= 8192, "Aggregate readback budget exceeded")
        actual = dict(path=str(path), bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        if expected is not None:
            descriptor(expected)
            require(same(actual, expected), "Archived fingerprint differs: " + str(path))
        previous = self.observed.setdefault(str(path), actual)
        require(same(previous, actual), "Previously read input changed")
        return data

    def pinned(self, ref):
        descriptor(ref)
        return self.read(ref["path"], ref)

    def proof(self, ref):
        return strict_json(self.pinned(ref))

    def verify_after(self):
        for ref in list(self.observed.values()):
            self.read(ref["path"], ref)


class Archive:
    def __init__(self, reader, indices):
        self.reader, self.rows = reader, {}
        require(isinstance(indices, list) and indices, "Explicit original archive indices are required")
        for ref in indices:
            document = reader.proof(ref)
            rows = document["files"] if isinstance(document, dict) else document
            require(isinstance(rows, list) and len(rows) <= 8192, "Invalid archive index")
            for row in rows:
                descriptor(dict(row, path=row.get("remote_path")))
                require(isinstance(row.get("archive_path"), str), "Archive index needs local archive_path")
                previous = self.rows.setdefault(row["remote_path"], row)
                require(same(previous, row), "Conflicting original archive records")

    def data(self, ref):
        descriptor(ref)
        require(ref["path"] in self.rows, "Original is absent from explicit archives: " + ref["path"])
        row = self.rows[ref["path"]]
        require(same(row, ref), "Original descriptor differs from its archive index")
        return self.reader.read(row["archive_path"], ref)

    def proof(self, ref):
        return strict_json(self.data(ref))


def fraction(value):
    return Fraction.from_float(finite(value))


def rounded(value, upper=False):
    value = Fraction(value)
    result = float(value)
    require(math.isfinite(result), "Integral is outside finite binary64 range")
    direction = Fraction.from_float(result) - value
    if (upper and direction < 0) or (not upper and direction > 0):
        result = math.nextafter(result, math.inf if upper else -math.inf)
    return result


def interval(lower, upper):
    require(lower <= upper, "Reversed interval")
    return [rounded(lower), rounded(upper, True)]


def exact_dot(a, b):
    return sum((x * y for x, y in zip(a, b)), Fraction())


def vector_rows(rows, name):
    require(isinstance(rows, list) and 0 < len(rows) <= 400000, "Unexpected " + name + " size")
    result = {}
    for row in rows:
        require(isinstance(row, list) and len(row) == 4, "Expected node,x,y,z columns for " + name)
        node = integer(row[0])
        require(node not in result, "Repeated node in " + name)
        result[node] = tuple(fraction(x) for x in row[1:])
    return result


def surface_integrals(surface, point_writer=None, tick=lambda: None):
    """Exact rational integration of the exported binary64 coordinates/values."""
    require(set(surface) == {"coordinates", "nodal_velocities", "inlets"}, "Surface column names differ")
    coords = vector_rows(surface["coordinates"], "coordinates")
    velocity = vector_rows(surface["nodal_velocities"], "nodal velocities")
    require(isinstance(surface["inlets"], list) and 0 < len(surface["inlets"]) <= 4, "Invalid inlet coverage")
    results, used_nodes, used_coords, seen_faces = {}, set(), set(), set()
    for inlet in surface["inlets"]:
        tick()
        require(set(inlet) == {"face_set", "rim", "face_and_opposite_vertex"}, "Inlet surface column names differ")
        tag = integer(inlet["face_set"], 1)
        require(tag not in results, "Repeated inlet face set")
        rim = inlet["rim"]
        require(isinstance(rim, list) and len(rim) == len(set(rim)), "Duplicate rim node")
        rim = set(integer(n) for n in rim)
        faces = inlet["face_and_opposite_vertex"]
        require(isinstance(faces, list) and 0 < len(faces) <= 200000, "Unexpected inlet triangle count")
        weights, edges, areas = {}, Counter(), []
        for count, tet in enumerate(faces):
            if count % 1024 == 0:
                tick()
            require(isinstance(tet, list) and len(tet) == len(set(tet)) == 4, "Invalid incident tetrahedron")
            tet = [integer(n) for n in tet]
            face = tuple(sorted(tet[:3]))
            require(face not in seen_faces and all(n in coords for n in tet)
                    and all(n in velocity for n in face), "Duplicate triangle or missing surface data")
            seen_faces.add(face)
            a, b, c, d = (coords[n] for n in tet)
            ab, ac, ad = (tuple(v[j] - a[j] for j in range(3)) for v in (b, c, d))
            normal = tuple((ab[(j+1) % 3]*ac[(j+2) % 3] - ab[(j+2) % 3]*ac[(j+1) % 3])/2 for j in range(3))
            side = exact_dot(normal, ad)
            require(side != 0, "Degenerate inlet triangle or incident tetrahedron")
            if side > 0:
                normal = tuple(-x for x in normal)
            areas.append(math.sqrt(float(exact_dot(normal, normal))))
            used_coords.update(tet)
            for n in face:
                row = weights.setdefault(n, [Fraction(), Fraction(), Fraction()])
                for j in range(3):
                    row[j] += normal[j]/3
            for j in range(3):
                edges[tuple(sorted((face[j], face[(j+1) % 3])))] += 1
        require(all(n <= 2 for n in edges.values()), "Nonmanifold inlet patch")
        actual_rim = {n for edge, count in edges.items() if count == 1 for n in edge}
        require(rim == actual_rim, "Exported rim differs from the triangle boundary")
        require(not used_nodes.intersection(weights), "Different inlet patches share ambiguous nodal assignments")
        used_nodes.update(weights)
        full, fixed, node_low, node_high, component_low, component_high, absolute = [Fraction() for _ in range(7)]
        nonzero = 0
        for n, weight in sorted(weights.items()):
            terms = [x*y for x, y in zip(weight, velocity[n])]
            value = sum(terms, Fraction())
            full += value
            absolute += sum(map(abs, terms), Fraction())
            if n in rim:
                node_low += min(0, value)
                node_high += max(0, value)
                component_low += sum((min(0, x) for x in terms), Fraction())
                component_high += sum((max(0, x) for x in terms), Fraction())
                nonzero += int(any(velocity[n]))
            else:
                fixed += value
            if point_writer:
                point_writer(dict(kind="ns_exo_inlet_P1_point_contribution", face_set=tag, node=n, rim=n in rim,
                    coordinates=[float(x) for x in coords[n]],
                    area_weight=[float(x) for x in weight], unit_velocity=[float(x) for x in velocity[n]],
                    component_contributions=[float(x) for x in terms], signed_flux=float(value),
                    component_contribution_intervals=[interval(x, x) for x in terms],
                    signed_flux_interval=interval(value, value), sign=(value > 0) - (value < 0),
                    node_choice_interval=interval(min(0, value), max(0, value)) if n in rim else interval(value, value),
                    component_choice_interval=interval(sum((min(0, x) for x in terms), Fraction()),
                                                      sum((max(0, x) for x in terms), Fraction())) if n in rim else interval(value, value)))
        results[tag] = dict(faces=len(faces), vertices=len(weights), rim_vertices=len(rim), area=math.fsum(areas),
                            full=full, zero_rim=fixed, node_bounds=(fixed+node_low, fixed+node_high),
                            component_bounds=(fixed+component_low, fixed+component_high),
                            absolute=absolute, rim_nonzero_velocity_nodes=nonzero)
    require(used_nodes == velocity.keys() and used_coords == coords.keys(), "Unused or missing extract nodes")
    return results


def replay_surface(reader, flux, packed, point_writer=None):
    require(flux["kind"] == "ns_exo_prescribed_P1_inlet_flux", "Expected the original prescribed P1 flux artifact")
    nodes = integer(flux["mesh_nodes"], 1)
    integer(flux["tetrahedra"], 1)
    with gzip.GzipFile(fileobj=io.BytesIO(packed), mode="rb") as stream:
        data = stream.read(EXPANDED_LIMIT + 1)
    require(len(data) <= EXPANDED_LIMIT, "Expanded surface exceeds its bound")
    surface = strict_json(data)
    require(all(isinstance(row, list) and len(row) == 4 and type(row[0]) is int and 0 <= row[0] < nodes
                for row in surface["coordinates"]), "Extract node ID is outside the original mesh")
    result = surface_integrals(surface, point_writer, reader.tick)
    rows = flux["inlets"]
    require(isinstance(rows, list) and len(rows) == len(result) and len({r["face_set"] for r in rows}) == len(rows),
            "Flux inlet rows are missing or repeated")
    for row in rows:
        got = result[row["face_set"]]
        require(all(row[key] == got[key] for key in ("faces", "vertices", "rim_vertices", "rim_nonzero_velocity_nodes")),
                "Original surface counts differ")
        tolerance = 1.e-12 * max(1., float(got["absolute"]))
        require(abs(finite(row["area"]) - got["area"]) <= 1.e-12*max(1., got["area"])
                and abs(finite(row["unit_scale_outward_flux"]) - float(got["full"])) <= tolerance
                and abs(finite(row["unit_scale_outward_flux_with_zero_rim"]) - float(got["zero_rim"])) <= tolerance,
                "Original integral differs from independent surface replay")
        got["original_replay_roundoff_tolerance"] = tolerance
    return result


def safe_member(member):
    path = PurePosixPath(member)
    require(isinstance(member, str) and not path.is_absolute() and path.parts
            and ".." not in path.parts and "\\" not in member and "\x00" not in member,
            "Unsafe archived member")
    return path


def native_job(document, job):
    rows = document["data"]["successData"]
    require(isinstance(rows, list) and len(rows) == 1, "Expected exactly one native job")
    row = rows[0]
    require(str(row["jobId"]) == job and row["state"] == "SUCCEEDED" and row["currentOperation"] == "EMPTY"
            and type(row["exitCode"]) is int and type(row["jobExitCode"]) is int
            and row["exitCode"] == row["jobExitCode"] == 0, "Native job is not its own closed double-zero success")
    return row


def inlet_archive(reader, config):
    receipt = reader.proof(config["receipt"])
    require(receipt["terminal"] is True and receipt["checked"] is True and receipt["state"] == "SUCCEEDED"
            and type(receipt["exit"]) is int and type(receipt["job_exit"]) is int
            and receipt["exit"] == receipt["job_exit"] == 0 and str(receipt["job"]).isdigit(), "Inlet receipt is not closed")
    raw = Path(config["raw_root"])
    require(raw.is_dir() and not raw.is_symlink(), "Explicit inlet raw root is required")
    members = receipt["index"]
    require(isinstance(members, dict) and 0 < len(members) <= 8192, "Invalid inlet archive index")
    for name, ref in members.items():
        reader.read(raw.joinpath(*safe_member(name).parts), descriptor(ref))
    def proof(name):
        require(name in members, "Missing original inlet member: " + name)
        return strict_json(reader.read(raw.joinpath(*safe_member(name).parts), members[name]))
    native = native_job(proof(config["terminal_native_member"]), str(receipt["job"]))
    require(config["terminal_native_member"].startswith("observations/native-")
            and config["terminal_native_member"].endswith(".stdout"), "Terminal inlet member is not a native record")
    identity, result = proof("compute/identity.json"), proof("compute/result.json")
    launch, submission, plan = proof("launch/launch-evidence.json"), proof("native/submission.json"), proof("plan.json")
    require(str(identity["job"]) == str(result["job"]) == str(submission["job_id"]) == str(receipt["job"])
            and identity["host"] == result["actual_host"] == native["taskExecNodes"] == receipt["node"]
            and result["passed"] is True and result["rows"] == 12
            and isinstance(identity["cpus"], list) and len(identity["cpus"]) == 1
            and type(identity["cpus"][0]) is int and identity["cpus"][0] >= 0,
            "Inlet worker, result, submission or actual host identity differs")
    require(launch["passed"] is True and launch["actual_ranks"] == 1 and launch["hosts"] == [identity["host"]]
            and str(launch["scheduler"]["job_id"]) == str(receipt["job"]), "Original inlet launcher differs")
    require(proof("compute/large.json")["exit"] == proof("compute/small.json")["exit"] == 0,
            "Original inlet child failed")
    for name, ref in plan["files"].items():
        require("ns-exo/" + name in members and same(members["ns-exo/" + name], ref), "Producer source differs from its plan")
    require(set(plan["files"]) == {"experiments/ddconf/input_audit.py", "experiments/ddconf/prescribed_inlet_flux.py",
            "tools/exodus_netcdf.py", "verify/check-ddconf-red-refine.py", "verify/check-prescribed-inlet-flux.py"}
            and re.fullmatch(r"[0-9a-f]{40}", plan["source_head"]), "Inlet producer source closure differs")
    flux = proof("compute/flux.json")
    require(same(flux["surface_extract"], members["compute/surface.json.gz"]), "Surface identity differs from flux artifact")
    packed = reader.read(raw/"compute/surface.json.gz", flux["surface_extract"])
    require(plan["ranks"] == plan["cores"] == 1 and plan["measurement"] == "prescribed surface flux and rim sensitivity",
            "Unexpected inlet experiment scope")
    return flux, packed, plan, dict(receipt=config["receipt"], terminal_native=members[config["terminal_native_member"]],
                                    flux=members["compute/flux.json"], surface=members["compute/surface.json.gz"],
                                    producer_sources=plan["files"], job=str(receipt["job"]), host=identity["host"])


def option_map(argv):
    require(isinstance(argv, list) and all(isinstance(x, str) for x in argv), "Invalid original PETSc argv")
    result, i = {}, 0
    while i < len(argv):
        token = argv[i]
        require(token.startswith("-"), "Malformed original PETSc argv")
        if "=" in token:
            key, value = token.split("=", 1)
        elif i + 1 < len(argv) and (not argv[i+1].startswith("-") or re.fullmatch(NUMBER, argv[i+1])):
            key, value = token, argv[i+1]
            i += 1
        else:
            key, value = token, True
        result[key] = value
        i += 1
    return result


def wave_table(data):
    rows = []
    for line in data.decode("utf-8-sig").splitlines():
        row = line.partition("#")[0].split()
        if not row:
            continue
        require(len(row) == 2, "Waveform columns must be time and scale")
        t, value = map(float, row)
        require(math.isfinite(t) and math.isfinite(value) and (not rows or t > rows[-1][0]), "Invalid waveform abscissae")
        rows.append((t, value))
    require(rows, "Empty waveform")
    return rows


def wave_scale(rows, t):
    if t <= rows[0][0]:
        return rows[0][1]
    if t >= rows[-1][0]:
        return rows[-1][1]
    for (a, x), (b, y) in zip(rows, rows[1:]):
        if a <= t <= b:
            return x + (y-x)*(t-a)/(b-a)
    raise ValueError("Waveform bracket missing")


def print_half(token):
    value = Decimal(token)
    require(value.is_finite() and math.isfinite(float(value)) and (not value or len(value.normalize().as_tuple().digits) <= 6),
            "Outlet Q is not a finite six-significant-digit print")
    # Symmetric envelope is intentionally conservative at powers of ten.
    return Fraction(Decimal(".5").scaleb(value.copy_abs().adjusted()-5)) if value else Fraction()


def input_spelling(value, relative):
    """A pinned physical input may appear relative or under its original APP."""
    require(isinstance(value, str), "Input option needs a path")
    path, expected = PurePosixPath(value), PurePosixPath(relative)
    return ".." not in path.parts and (value == relative or
        (path.is_absolute() and len(path.parts) > len(expected.parts) and path.parts[-len(expected.parts):] == expected.parts))


def solver_originals(reader, item, declaration):
    archive = Archive(reader, declaration["indices"])
    receipt = reader.proof(declaration["receipt"])
    require(same(receipt["final"], item["original_final"]) and receipt["final"]["path"] == item["original_final"]["path"],
            "Outlet evidence does not select the declared original final")
    native = native_job(archive.proof(receipt["native"]), item["job"])
    final, prep = archive.proof(receipt["final"]), archive.proof(receipt["preparation"])
    require(final["kind"] == "ns_exo_final_solver_final" and all(final[k] is True for k in
            ("passed", "performance_qualified", "runtime_contract_passed", "numerical_and_original_evidence_acceptance"))
            and final["preparation"] == receipt["preparation"] and final["native_terminal"] == receipt["native"],
            "Outlet source final is not its matching strict accepted execution")
    plan = archive.proof(prep["request"]["files"]["final_plan"])
    require(prep["passed"] is True and plan["expected_cohort"] == item["cohort"], "Outlet source cohort differs")
    selected = final["selected_run"]
    require(selected["passed"] is True and selected["numerical_and_original_evidence_acceptance"] is True,
            "Original final contains a rejected selected execution")
    refs = {}
    for name in ("run.json", "solve.log"):
        matches = [r for r in selected["snapshot_before"] if PurePosixPath(r["path"]).name == name]
        require(len(matches) == 1 and str(PurePosixPath(matches[0]["path"]).parent) == selected["path"],
                "Original public record is duplicated or belongs to another directory")
        refs[name] = matches[0]
    require(refs["run.json"] == item["public_run"] and refs["solve.log"] == item["log"], "Outlet original public references differ")
    run = archive.proof(item["public_run"])
    require(run["status"] == "passed" and run["process_exit"] == 0 and run["phase"] == "transient"
            and run["case"] == "fine1-red1-cache" and run["method"] == item["method"]
            and run["run_id"] == selected["run_id"] == prep["request"]["run_id"]
            and run["shared_configuration_sha256"] == item["common_options"]
            and selected["expected_execution"]["ranks"] == item["ranks"], "Outlet original execution identity differs")
    inputs = {x["path"]: x for x in run["inputs"]}
    require(len(inputs) == len(run["inputs"]), "Repeated original physical-input path")
    physical = {k: v for k, v in inputs.items() if k.startswith("cases/boundary/") or k in
                (run["mesh_inputs"]["mesh"], run["mesh_inputs"]["bc_source_mesh"])}
    require(len(physical) == 8 and physical == item["physical_inputs"], "Outlet physical-input closure differs")
    require(selected["transient"]["accepted"] == "3" and selected["transient"]["rejected"] == "0"
            and float(selected["transient"]["time"]) == .003, "Outlet trajectory is not exactly three accepted endpoints")
    return run, archive.data(item["log"]).decode("utf-8").splitlines(), dict(receipt=declaration["receipt"],
        indices=declaration["indices"], native=receipt["native"], final=receipt["final"], native_job=str(native["jobId"]))


def outlet_sums(lines, item, table):
    ends = [(i, m) for i, line in enumerate(lines) if (m := MONITOR.fullmatch(line))]
    require([int(m[1]) for _, m in ends] == [0, 1, 2, 3] and len(item["accepted_steps"]) == 3,
            "Original outlet sampling frequency or accepted step count differs")
    require(all(Decimal(m[2]) == Decimal('.001') and Decimal(m[3]) == Decimal('.001')*n for n, (_, m) in enumerate(ends)),
            "Original outlet dt or physical endpoint differs")
    require(sum(line.startswith("WK step outlet") for line in lines) == 168, "Missing or extra outlet rows")
    output = []
    for n, ((end, monitor), saved) in enumerate(zip(ends[1:], item["accepted_steps"]), 1):
        require(saved["step"] == n and saved["time"] == TIMES[n-1] and saved["monitor_line"] == end+1
                and saved["first_outlet_line"] == end-55 and saved["last_outlet_line"] == end,
                "Outlet evidence time or raw line coordinates differ")
        block = lines[end-56:end]
        require(len(block) == len(saved["outlets"]) == 56, "Incomplete accepted outlet set")
        center, uncertainty, rows = Fraction(), Fraction(), []
        for number, (line, original) in enumerate(zip(block, saved["outlets"]), 1):
            m = STATE.fullmatch(line)
            require(m is not None and int(m[1]) == number == original["outlet"]
                    and int(m[2]) == table[number] == original["face_set"], "Outlet columns, ordering or face identity differs")
            values = [Decimal(x) for x in m.groups()[2:]]
            require(all(x.is_finite() for x in values) and values[2] == values[3]
                    and all(float(x) == original[k] for x, k in zip(values[:3], ("Q", "dQdt", "P"))),
                    "Printed outlet values differ from the verified trajectories")
            q, bound = Fraction(values[0]), print_half(m[3])
            require(float(bound) == original["Q_rounding"], "Outlet display-bound column differs")
            center += q
            uncertainty += bound
            rows.append(dict(outlet=number, face_set=table[number], Q_print=m[3], Q_interval=interval(q-bound, q+bound)))
        require(math.fsum(float(Decimal(r["Q_print"])) for r in rows) == finite(saved["total_outlet_Q"]),
                "Outlet total differs from verified evidence")
        output.append(dict(step=n, time=TIMES[n-1], total=center, lower=center-uncertainty,
                           upper=center+uncertainty, original_float_total=saved["total_outlet_Q"], outlets=rows))
    return output


def analyse(config, reader, point_writer):
    require(config["schema_version"] == 1 and config["kind"] == "ns_exo_patient_mass_balance_inputs", "Unknown input manifest schema")
    flux, packed, producer_plan, inlet_proof = inlet_archive(reader, config["inlet"])
    require(sorted((r["face_set"], r["inlet"]) for r in flux["inlets"]) == [(64,1),(65,2),(66,3),(67,4)],
            "Expected all four patient face-set/inlet identities")
    replay = replay_surface(reader, flux, packed, point_writer)
    evidence = reader.proof(config["outlet_evidence"])
    require(evidence["kind"] == "ns_exo_patient_closed_outlet_histories" and evidence["schema_version"] == 1,
            "Expected verified patient outlet histories")
    jobs = {r["job"]: r for r in evidence["runs"]}
    require(len(jobs) == len(evidence["runs"]), "Repeated outlet job")
    declarations = config["solver_runs"]
    require(isinstance(declarations, list) and declarations and len({x["job"] for x in declarations}) == len(declarations),
            "Repeated or missing solver declarations")
    files = config["physical_files"]
    require(isinstance(files, list) and len(files) == len({x["original_path"] for x in files}), "Repeated physical-file mapping")
    mapped = {x["original_path"]: (x["file"], reader.pinned(x["file"])) for x in files}
    boundary_name = "cases/boundary/cl-paper/boundary.json"
    require(boundary_name in mapped, "Patient boundary mapping is missing")
    boundary = strict_json(mapped[boundary_name][1])
    require(boundary["version"] == 1 and boundary["mesh_length_unit"] == "cm"
            and len(boundary["fields"]["normal"]) == len(set(boundary["fields"]["normal"])) == 3
            and all(isinstance(x, str) and x for x in boundary["fields"]["normal"])
            and boundary["outlet"]["model"] == "rc", "Patient boundary columns or model differ")
    inlets = sorted(boundary["inlets"], key=lambda row: row["number"])
    require([(x["number"], x["id"]) for x in inlets] == [(1, 64), (2, 65), (3, 66), (4, 67)], "Patient inlet identities differ")
    multiplier = finite(boundary.get("inlet_scale", 1.))
    table_name = "cases/boundary/outlets.csv"
    require(table_name in mapped and boundary["outlet"]["parameters"] == "outlets.csv", "Outlet parameter file differs")
    table_reader = csv.DictReader(io.StringIO(mapped[table_name][1].decode("utf-8-sig")))
    require(table_reader.fieldnames == ["outlet_index", "side_set", "face_set_id", "Rp", "Rd", "C", "L"], "Outlet CSV column names differ")
    parameters = list(table_reader)
    require(len(parameters) == 56, "Expected all 56 outlet parameter rows")
    table = {}
    for n, row in enumerate(parameters, 1):
        require(set(row) == set(table_reader.fieldnames) and all(isinstance(x, str) and x for x in row.values())
                and int(row["outlet_index"]) == n and int(row["face_set_id"]) == n+67
                and row["side_set"], "Outlet CSV ordering or side-set identity differs")
        values = [float(row[key]) for key in ("Rp", "Rd", "C", "L")]
        require(all(math.isfinite(x) and x >= 0 for x in values) and values[1] > 0 and values[2] > 0,
                "Invalid outlet parameter columns")
        table[n] = int(row["face_set_id"])
    require(len({row["side_set"] for row in parameters}) == 56, "Repeated outlet side-set name")
    wave_names = [str(PurePosixPath(boundary_name).parent / x.get("scale_file", boundary.get("inlet_scale_file", ""))) for x in inlets]
    require(set(mapped) == {boundary_name, table_name, *wave_names}, "Missing or extra physical-file mappings")
    waves = {name: wave_table(mapped[name][1]) for name in wave_names}
    summaries, samples = [], {}
    original_rows = {x["face_set"]: x for x in flux["inlets"]}
    for inlet, wave_name in zip(inlets, wave_names):
        tag, saved = inlet["id"], original_rows[inlet["id"]]
        require([x["time"] for x in saved["samples"]] == TIMES, "Inlet physical endpoints differ from accepted steps")
        got = replay[tag]
        rows = []
        for t, original in zip(TIMES, saved["samples"]):
            scale = multiplier * wave_scale(waves[wave_name], t)
            require(math.isclose(scale, finite(original["scale"]), rel_tol=2e-15, abs_tol=1e-15), "Inlet waveform or scale differs")
            s = fraction(original["scale"])
            full, zero = s*got["full"], s*got["zero_rim"]
            node = sorted(s*x for x in got["node_bounds"])
            component = sorted(s*x for x in got["component_bounds"])
            tolerance = got["original_replay_roundoff_tolerance"]*max(1., abs(scale))
            require(abs(float(full)-finite(original["outward_flux"])) <= tolerance
                    and abs(float(zero)-finite(original["outward_flux_with_zero_rim"])) <= tolerance,
                    "Original inlet sample differs from oriented P1 replay")
            samples[(tag, t)] = (full, zero, node, component)
            rows.append(dict(time=t, scale=original["scale"], full_outward_flux=float(full), zero_rim_outward_flux=float(zero),
                             rim_node_selection_interval=interval(*node), rim_component_selection_interval=interval(*component)))
        summaries.append(dict(face_set=tag, inlet=inlet["number"], faces=got["faces"], vertices=got["vertices"],
            rim_vertices=got["rim_vertices"], rim_nonzero_velocity_nodes=got["rim_nonzero_velocity_nodes"],
            all_rim_velocity_components_zero=got["rim_nonzero_velocity_nodes"] == 0,
            area=got["area"], unit_full_outward_flux=float(got["full"]),
            unit_zero_rim_outward_flux=float(got["zero_rim"]), unit_rim_node_selection_interval=interval(*got["node_bounds"]),
            unit_rim_component_selection_interval=interval(*got["component_bounds"]), samples=rows,
            waveform=dict(original_path=wave_name, file=mapped[wave_name][0], sample_rows=len(waves[wave_name]),
                          first_time=waves[wave_name][0][0], last_time=waves[wave_name][-1][0])))
    runs = []
    for declaration in declarations:
        reader.tick()
        require(declaration["job"] in jobs, "Declared job is absent from verified outlet evidence")
        item = jobs[declaration["job"]]
        run, lines, closure = solver_originals(reader, item, declaration)
        caches = match_patient_inputs(producer_plan["case"], item["physical_inputs"], run["mesh_inputs"]["mesh"],
                                    set(mapped) | {run["mesh_inputs"]["bc_source_mesh"]})
        for name, (ref, _) in mapped.items():
            require(name in item["physical_inputs"] and same(ref, item["physical_inputs"][name]), "Local boundary/wave/CSV differs from solver input")
        originals = flux["boundary_and_waves"] + [flux["mesh"]]
        names = [boundary_name, *wave_names, run["mesh_inputs"]["bc_source_mesh"]]
        require(len(originals) == len(names) and all(same(original, item["physical_inputs"][name])
                and (original["path"] == name or original["path"].endswith("/"+name)) for original, name in zip(originals, names)),
                "Inlet producer mesh, boundary or wave identity differs")
        options = option_map(run["argv"])
        require(options.get("-ts_type") == "bdf" and int(options.get("-ts_bdf_order", -1)) == 2
                and options.get("-ts_adapt_type") == "none" and int(options.get("-ts_max_steps", -1)) == 3
                and float(options.get("-dt", options.get("-ts_dt", -1))) == .001
                and float(options.get("-ts_time", 0)) == 0 and input_spelling(options.get("-bc_config"), boundary_name)
                and float(options.get("-inlet_scale", multiplier)) == multiplier
                and not any("freq" in key or "period" in key for key in options if key.startswith("-inlet")),
                "Solver inlet scale, frequency or accepted-time protocol differs")
        require(all(float(options[key]) == .001 for key in ("-dt", "-ts_dt") if key in options), "Conflicting time-step options")
        steps = []
        for outlet in outlet_sums(lines, item, table):
            t = outlet["time"]
            parts = [samples[(tag, t)] for tag in (64, 65, 66, 67)]
            full = sum((x[0] for x in parts), Fraction())
            zero = sum((x[1] for x in parts), Fraction())
            lower = sum((x[3][0] for x in parts), Fraction())
            upper = sum((x[3][1] for x in parts), Fraction())
            defect = (lower+outlet["lower"], upper+outlet["upper"])
            steps.append(dict(step=outlet["step"], time=t, inlet_full_outward_flux=float(full),
                inlet_zero_rim_outward_flux=float(zero), inlet_rim_component_selection_interval=interval(lower, upper),
                positive_inward_inlet_interval=interval(-upper, -lower),
                total_outlet_Q_printed=float(outlet["total"]), total_outlet_Q_print_interval=interval(outlet["lower"], outlet["upper"]),
                original_outlet_evidence_float_total=outlet["original_float_total"],
                full_rim_signed_balance_interval=interval(full+outlet["lower"], full+outlet["upper"]),
                full_rim_relative_signed_balance_interval=interval((full+outlet["lower"])/abs(full),
                    (full+outlet["upper"])/abs(full)) if full else None,
                zero_rim_signed_balance_interval=interval(zero+outlet["lower"], zero+outlet["upper"]),
                rim_component_signed_balance_interval=interval(*defect),
                zero_in_rim_component_balance_interval=defect[0] <= 0 <= defect[1],
                outlets=outlet["outlets"]))
        runs.append(dict(job=item["job"], method=item["method"], ranks=item["ranks"], cohort=item["cohort"], topology_caches=caches,
                         common_options=item["common_options"], original_public_run=item["public_run"], original_log=item["log"],
                         closed_originals=closure, steps=steps))
    return dict(kind="ns_exo_patient_closed_boundary_mass_balance", schema_version=1, passed=True,
        scope="Derived prescribed-boundary P1 integral versus accepted post-step printed outlet Q; not an actual inlet trace or new PDE qualification",
        inlet_originals=inlet_proof, outlet_evidence=config["outlet_evidence"], inlets=summaries, runs=runs,
        time_contract=dict(accepted_steps=3, rejected_steps=0, times=TIMES, dt=.001,
            samples_per_time_unit=1000, waveform="Clamped piecewise-linear physical-time tables; no inferred periodic frequency"),
        sign="Inlet outward area vectors point away from the incident tetrahedron; negative inlet flux enters the domain. Balance = inlet outward flux + outlet Q.",
        arithmetic="Exact rational products/sums of the serialized binary64 surface data and exported scale. Interval endpoints are rounded outwards; areas are diagnostic binary64 square roots.",
        rim_scope="Independent 0..prescribed component choices at each geometric rim node. This contains full and zero-rim scenarios, including mixed signs; actual essential-BC precedence/mapping is not verified.",
        limitations=["No divergence theorem or discrete continuity error bound is inferred from inclusion of zero.",
                     "Inlet nodal trace after solver constraints and coordinate lookup is not exported here.",
                     "The rim interval assumes each component lies between zero and its prescribed value, not arbitrary boundary values.",
                     "The numerical P1 integral is of archived surface data, not a new integration over the solver DM.",
                     "Outlets use six-significant-digit print envelopes, not unprinted exact flow values.",
                     "No dimensional unit conversion, physical-frequency rescaling, or new performance/PDE acceptance is performed."],
        excluded_outlet_jobs=sorted(jobs.keys()-{x["job"] for x in declarations}),
        actual_inlet_trace_verified=False, new_PDE_qualification=False, performance_qualified=False,
        new_MPI=0, new_native_submissions=0, new_scheduler_queries=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--points-output", type=Path, required=True, help="Fresh gzip JSONL of signed per-node unit-scale weights")
    parser.add_argument("--timeout-seconds", type=int, default=300)
    args = parser.parse_args()
    require(not args.output.exists() and not args.points_output.exists() and args.output.resolve() != args.points_output.resolve(),
            "Output paths must be distinct and fresh")
    reader, result, count, written = Reader(args.timeout_seconds), None, 0, 0
    try:
        config = strict_json(reader.read(args.config))
        with args.points_output.open("xb") as binary:
            with gzip.GzipFile(filename="", fileobj=binary, mode="wb", mtime=0) as packed:
                def put(row):
                    nonlocal count, written
                    data = (json.dumps(row, separators=(",", ":"), allow_nan=False)+"\n").encode()
                    written += len(data)
                    require(written <= 256*1024**2, "Point export budget exceeded")
                    packed.write(data)
                    count += 1
                result = analyse(config, reader, put)
        reader.verify_after()
    except (ValueError, KeyError, TypeError, OSError, ArithmeticError, EOFError, csv.Error) as error:
        result = dict(kind="ns_exo_patient_closed_boundary_mass_balance", schema_version=1, passed=False,
                      error=str(error), scope="Failed read-only derivation; no original success is promoted",
                      new_MPI=0, new_native_submissions=0, new_scheduler_queries=0)
    result.update(configuration=reader.observed.get(str(args.config)), source=fingerprint(Path(__file__)),
                  point_rows=count, point_uncompressed_bytes=written,
                  points=fingerprint(args.points_output) if args.points_output.is_file() else None,
                  readback=dict(reads=reader.reads, read_bytes=reader.total,
                    wall_seconds=time.monotonic()-reader.started, process_CPU_seconds=time.process_time()-reader.cpu_started,
                    observed_inputs=list(reader.observed.values())))
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps(dict(passed=result["passed"], jobs=[r["job"] for r in result.get("runs", [])],
                          point_rows=count, output=fingerprint(args.output))))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
