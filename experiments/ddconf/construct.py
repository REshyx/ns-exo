#!/usr/bin/env python3
"""E6 route-A construction only. Fresh outputs; all failures remain evidence."""
import argparse
import ctypes
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import resource
import re
import shlex
import signal
import socket
import subprocess
import sys
import time
import traceback

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE / "numerics"))
from e6_geometry import require
from e6_plc import (boundary_bindings, centerline_points, exo, fingerprint, nodal_fields,
                    point_key, read_source, signature, volume_points, write_exodus)
from e6_audit import backend_output, backend_point_observations, inlet_shape_flux, nonnested_witness, reread_exodus
from runtime_probe_processes import OwnedProcesses

VERSION = 1
TETGEN = {
    "tetgen.cxx": (1323080, "622d043ed2fb20f3807ce78bc524c5ddc7f12425990cd3eccfcc8f97ddb87bea"),
    "tetgen.h": (149544, "50afcf03c480629284548b6f137caa7fc1839b5fa06657649ced6231f14ef32e"),
    "libtet.a": (977134, "842ba0076ff3d3d8f5362657112ee534f0aadb4e8bfcba46b64397f38907b017"),
}
CODE = [HERE / "construct.py", *(HERE / "numerics" / name for name in
        ("e6_geometry.py", "e6_plc.py", "e6_audit.py", "e6_tetgen_driver.cxx")),
        HERE / "input_audit.py", ROOT / "tools/exodus_netcdf.py",
        HERE / "runtime_probe_processes.py", HERE / "runtime_probe_common.py"]


def utc(): return datetime.datetime.now(datetime.timezone.utc).isoformat()


def save(path, value):
    with Path(path).open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, sort_keys=True, indent=2, allow_nan=False); stream.write("\n")


def load(path, limit=32*1024**2):
    path = Path(path); before = path.stat(); require(before.st_size <= limit, "Small JSON size limit")
    with path.open("rb") as stream: data = stream.read(limit+1)
    after = path.stat(); key = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)
    require(len(data) == before.st_size and key(after) == key(before), "Small JSON changed while reading")
    def pairs(rows):
        result = {}
        for key, value in rows:
            require(key not in result, "Duplicate JSON key"); result[key] = value
        return result
    return json.loads(data, object_pairs_hook=pairs,
                      parse_constant=lambda token: (_ for _ in ()).throw(ValueError("Nonfinite JSON "+token)))


def fresh(path):
    path = Path(path).absolute()
    require(not path.exists() and not path.is_symlink(), "Refusing existing output: "+str(path))
    for parent in path.parents: require(not parent.is_symlink(), "Output ancestor symlink")
    path.mkdir(parents=True); return path


def code_identity():
    files = [fingerprint(p) for p in CODE]
    result = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10)
    status = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=normal"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=15)
    return {"commit": result.stdout.strip() if result.returncode == 0 else None,
            "git_clean": status.returncode == 0 and not status.stdout.strip(), "files": files,
            "inventory_sha256": signature(files)}


def libraries(path):
    argv = ["ldd", str(path)]; process = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10)
    require(process.returncode == 0 and "not found" not in process.stdout, "Runtime library unresolved")
    paths = []
    for line in process.stdout.splitlines():
        match = re.search(r"(?:=>\s*)?(/\S+)\s+\(0x", line)
        if match: paths.append(Path(match.group(1)).resolve())
    return {"argv": argv, "returncode": process.returncode, "stdout": process.stdout, "stderr": process.stderr,
            "actual_libraries": [fingerprint(p) for p in sorted(set(paths))]}


def netcdf_identity():
    lib = exo.load_netcdf(); supplied = Path(lib._name)
    if supplied.is_absolute(): actual = supplied.resolve()
    else:
        paths = {Path(line.split()[-1]).resolve() for line in Path("/proc/self/maps").read_text().splitlines()
                 if "/libnetcdf.so" in line and line.split()[-1].startswith("/")}
        require(len(paths) == 1, "Unique actually loaded libnetcdf file required"); actual = paths.pop()
    lib.nc_inq_libvers.restype = ctypes.c_char_p
    return {"load_argument": lib._name, "actual_file": fingerprint(actual), "version": lib.nc_inq_libvers().decode(), "dependencies": libraries(actual)}


def netcdf_stable(value):
    return {"load_argument": value["load_argument"], "actual_file": value["actual_file"], "version": value["version"],
            "actual_dependencies": value["dependencies"]["actual_libraries"]}


def run_child(argv, output, timeout, deadline, limits=None):
    output = fresh(output); begin, mono = utc(), time.monotonic(); owner = process = None
    before = resource.getrusage(resource.RUSAGE_CHILDREN); error = None; cleanup = None
    stdout, stderr = output / "stdout", output / "stderr"
    try:
        with stdout.open("xb") as out, stderr.open("xb") as err:
            process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
            owner = OwnedProcesses(process.pid)
            while process.poll() is None:
                owner.snapshot()
                require(time.monotonic()-mono < timeout and time.monotonic() < deadline, "Child finite deadline exceeded")
                for path, limit in [(stdout, 16*1024**2), (stderr, 16*1024**2), *(limits or [])]:
                    require(not path.exists() or path.stat().st_size <= limit, "Child file bound exceeded: "+str(path))
                time.sleep(.05)
            require(process.returncode == 0, "Child returned "+str(process.returncode))
            for path, limit in [(stdout, 16*1024**2), (stderr, 16*1024**2), *(limits or [])]:
                require(not path.exists() or path.stat().st_size <= limit, "Closed child file bound exceeded: "+str(path))
    except BaseException as exc:
        error = type(exc).__name__+": "+str(exc)
    finally:
        # Cleanup has a fixed local bound. A global alarm cannot interrupt its
        # TERM/KILL ownership cleanup; expiry still makes this attempt fail.
        previous = signal.getsignal(signal.SIGALRM); signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, signal.SIG_IGN)
        try:
            if owner is not None: cleanup = owner.stop(process)
        except BaseException as exc: cleanup = {"passed": False, "error": type(exc).__name__+": "+str(exc)}
        finally:
            signal.signal(signal.SIGALRM, previous)
            if time.monotonic() < deadline: signal.setitimer(signal.ITIMER_REAL, deadline-time.monotonic())
            else: error = error or "Global finite deadline exceeded during cleanup"
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    result = {"argv": argv, "started_utc": begin, "completed_utc": utc(), "wall_s": time.monotonic()-mono,
              "child_user_cpu_s": after.ru_utime-before.ru_utime, "child_system_cpu_s": after.ru_stime-before.ru_stime,
              "children_process_hwm_kib_since_parent_start": after.ru_maxrss,
              "returncode": process.returncode if process else None, "error": error, "cleanup": cleanup,
              "stdout": fingerprint(stdout), "stderr": fingerprint(stderr)}
    result["passed"] = error is None and cleanup is not None and cleanup.get("passed") is True
    save(output / "execution.json", result)
    return result


def build(args):
    output = fresh(args.output); deadline = time.monotonic()+180
    dep = Path(args.tetgen_dir).resolve(); before = {}
    for name, (count, sha) in TETGEN.items():
        before[name] = fingerprint(dep / name)
        require((before[name]["bytes"], before[name]["sha256"]) == (count, sha), "Pinned TetGen-1.6 dependency mismatch: "+name)
    for name in ("predicates.cxx", "LICENSE"): before[name] = fingerprint(dep / name)
    src = fingerprint(HERE / "numerics/e6_tetgen_driver.cxx"); code = code_identity()
    binary = output / "e6_tetgen_driver"
    compiler = shlex.split(os.environ.get("CXX", "g++")); require(compiler, "Compiler required")
    version = subprocess.run([*compiler, "--version"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10)
    require(version.returncode == 0, "Compiler identity failed")
    command = [*compiler, "-std=c++11", "-O2", "-DTETLIBRARY", "-I"+str(dep), str(HERE / "numerics/e6_tetgen_driver.cxx"), str(dep / "libtet.a"), "-o", str(binary)]
    execution = run_child(command, output / "compile", 120, deadline)
    passed = execution["passed"] and all(fingerprint(dep / name) == value for name, value in before.items()) and fingerprint(HERE / "numerics/e6_tetgen_driver.cxx") == src
    receipt = {"kind": "ns_exo_e6_tetgen_build", "schema_version": VERSION, "passed": passed, "source": src,
               "code": code, "compiler": {"argv": compiler, "version_stdout": version.stdout}, "dependencies": before,
               "command": command, "execution": fingerprint(output / "compile/execution.json"),
               "binary": fingerprint(binary) if binary.exists() else None, "built_utc": utc(),
               "software_only": True, "pde_qualification": False}
    if binary.exists():
        receipt["ldd"] = libraries(binary)
    save(output / "build.json", receipt); return 0 if passed else 1


def verify_driver(driver):
    driver = Path(driver).resolve(); path = driver.parent / "build.json"; build = load(path)
    require(build.get("kind") == "ns_exo_e6_tetgen_build" and build.get("passed") is True, "Valid E6-only build receipt required")
    require(build["binary"] == fingerprint(driver), "E6 binary changed")
    require(build["source"] == fingerprint(HERE / "numerics/e6_tetgen_driver.cxx"), "E6 adapter source differs from its build")
    for name, expected in build["dependencies"].items(): require(fingerprint(expected["path"]) == expected, "TetGen dependency changed: "+name)
    current = libraries(driver)
    require(current["actual_libraries"] == build["ldd"]["actual_libraries"], "E6 actual dynamic libraries differ from build")
    return {"build": fingerprint(path), "receipt": build, "binary": fingerprint(driver)}


def source_summary(source):
    return {key: source[key] for key in ("case", "source", "BC_closure", "side_sets", "surface_to_fine", "surface_audit", "fine_volume", "essential_surface_vertices", "PLC_signature")}


def text_points(points): return "".join(" ".join(format(v, ".17g") for v in p)+"\n" for p in points)


def write_text(path, value):
    with Path(path).open("x", encoding="ascii", newline="\n") as stream: stream.write(value)


def backend_input(path, point_file, points, facets, edges):
    # P/E read the identical byte stream from the same immutable point file.
    point_text = Path(point_file).read_text(encoding="ascii")
    require(point_text == text_points(points), "Shared ordered point table changed")
    write_text(path, str(len(points))+" "+str(len(facets))+" "+str(len(edges))+"\n"+point_text+
               "".join(" ".join(map(str, (*face, marker)))+"\n" for face, marker in facets)+
               "".join(str(a)+" "+str(b)+"\n" for a, b in edges))


def stage(name, output, function):
    begin, mono, usage = utc(), time.monotonic(), resource.getrusage(resource.RUSAGE_SELF)
    print(json.dumps({"event": "begin", "stage": name, "utc": begin}), flush=True)
    error = None
    try: return function()
    except BaseException as exc:
        error = type(exc).__name__+": "+str(exc); raise
    finally:
        end = resource.getrusage(resource.RUSAGE_SELF)
        timing = {"stage": name, "started_utc": begin, "completed_utc": utc(), "wall_s": time.monotonic()-mono,
                  "passed": error is None, "error": error,
                  "parent_user_cpu_s": end.ru_utime-usage.ru_utime, "parent_system_cpu_s": end.ru_stime-usage.ru_stime,
                  "parent_process_hwm_kib_since_start": end.ru_maxrss}
        save(output / (name+"-timing.json"), timing); print(json.dumps(dict(event="end", **timing)), flush=True)


def generate(args):
    output = fresh(args.output); mono = time.monotonic(); deadline = mono+args.total_timeout
    def expired(_sig, _frame): raise TimeoutError("E6 controller total finite deadline")
    signal.signal(signal.SIGALRM, expired); signal.setitimer(signal.ITIMER_REAL, args.total_timeout)
    code = code_identity(); driver = verify_driver(args.driver); rows = []; top_error = None
    allocation = {"hostname": socket.gethostname(), "affinity": sorted(os.sched_getaffinity(0)),
        "job_env": {k: os.environ[k] for k in ("CCS_JOB_ID", "CCS_JOB_NAME", "SLURM_JOB_ID", "LSB_JOBID") if k in os.environ},
        "threads": {k: os.environ.get(k) for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")},
        "python": {"executable": sys.executable, "version": platform.python_version()},
        "purpose": "geometry construction only; not PDE or parallel solver performance qualification"}
    if args.require_allocation:
        require(allocation["job_env"] and len(allocation["affinity"]) == 1, "Formal construction must run in a one-core allocation")
        require(all(v == "1" for v in allocation["threads"].values()), "Single-thread environment required")
        require(code["git_clean"], "Formal constructor source must be clean")
        require(args.cases == ["y30", "y65"] and args.budgets == [32, 64] and args.methods == ["V", "P", "E"] and args.seed == 0, "Frozen first E6 matrix is y30/y65, K32/64, V/P/E, seed0")
    nc = netcdf_identity()
    save(output / "run.json", {"kind": "ns_exo_e6_construction_run", "schema_version": VERSION, "started_utc": utc(), "libnetcdf": nc,
         "argv": sys.argv, "code": code, "driver": driver, "allocation": allocation, "total_timeout_s": args.total_timeout,
         "child_timeout_s": args.child_timeout, "fixed_seed": args.seed, "background_points": 0,
         "generation_passed": None, "fe_admission_passed": None, "solve_passed": None})
    sources = []
    try:
        for case in args.cases:
            if time.monotonic() >= deadline: raise TimeoutError("Controller deadline before source extraction")
            case_dir = fresh(output / case)
            source = stage("extract-plc", case_dir, lambda: read_source(args.root, case)); sources.append(source)
            save(case_dir / "source.json", source_summary(source))
            save(case_dir / "PLC.json", {"points": source["surface_points"], "facets": source["facets"], "signature": source["PLC_signature"]})
            # Preserve complete wave/RC closure under unambiguous original names.
            bc_dir = fresh(case_dir / "BC")
            for original in source["BC_closure"]:
                if Path(original["path"]).name == "graph.txt": continue
                data = Path(original["path"]).read_bytes(); require(hashlib.sha256(data).hexdigest() == original["sha256"], "BC closure changed")
                (bc_dir / Path(original["path"]).name).write_bytes(data)
            for budget in args.budgets:
                group = fresh(case_dir / ("K"+str(budget))); samples = {}; sample_errors = {}
                for name in ("V", "P"):
                    try:
                        if name == "V":
                            interior, recipe = stage("sample-volume", group, lambda: volume_points(source, budget, args.seed)); segments = []
                            witnesses = recipe["witnesses"]
                        else:
                            interior, segments, recipe = stage("sample-centerline", group, lambda: centerline_points(source, budget)); witnesses = recipe["point_witnesses"]
                        points = source["surface_points"]+interior; fields = nodal_fields(source, interior, witnesses)
                        point_file = group / (name+"-points.txt"); write_text(point_file, text_points(points))
                        save(group / (name+"-recipe.json"), recipe)
                        samples[name] = (points, fields, segments, point_file)
                    except TimeoutError: raise
                    except Exception as exc:
                        sample_errors[name] = {"error": type(exc).__name__+": "+str(exc), "traceback": traceback.format_exc()}
                        save(group / (name+"-sample-failure.json"), sample_errors[name])
                mechanism = {}; shared_point_pin = fingerprint(samples["P"][3]) if "P" in samples else None
                for method in args.methods:
                    if time.monotonic() >= deadline: raise TimeoutError("Controller deadline before method; remaining rows unexecuted")
                    child_dir = fresh(group / method); record = {"case": case, "budget": budget, "method": method, "generation_passed": False,
                        "fe_admission_passed": None, "solve_passed": None, "started_utc": utc(), "point_source": "P" if method == "E" else method}
                    try:
                        key = "P" if method == "E" else method
                        require(key in samples, "Sampling failed: "+json.dumps(sample_errors.get(key)))
                        points, fields, local_edges, point_file = samples[key]
                        segment_offset = len(source["surface_points"])
                        prescribed = [(a+segment_offset, b+segment_offset) for a, b in (samples["P"][2] if "P" in samples else [])]
                        enabled = prescribed if method == "E" else []
                        inp, raw = child_dir / "input.txt", child_dir / "tetgen.json"
                        backend_input(inp, point_file, points, source["facets"], enabled)
                        record["input"] = {"PLC_signature": source["PLC_signature"], "point_file": fingerprint(point_file),
                            "backend_input": fingerprint(inp), "segment_count": len(enabled), "segment_signature": signature(enabled),
                            "surface_points": segment_offset, "experimental_points": budget, "background_points": 0}
                        if method in ("P", "E"): require(fingerprint(point_file) == shared_point_pin, "P/E ordered point bytes differ")
                        execution = run_child([str(Path(args.driver).resolve()), str(inp), str(raw)], child_dir / "backend", args.child_timeout, deadline, [(raw, 32*1024**2)])
                        record["backend_execution"] = fingerprint(child_dir / "backend/execution.json")
                        require(execution["passed"], "TetGen process/cleanup failed; original execution retained")
                        data = load(raw)
                        record.update(raw_backend_output=fingerprint(raw), backend_points=backend_point_observations(data, points),
                            raw_backend_tetrahedra=len(data["tetrahedra"]), tetgen_kernel_wall_s=data["tetgen_kernel_wall_s"],
                            backend_hwm_kib=data["process_hwm_kib_before_serialization"])
                        tets, mesh_edges, audited = stage("audit-tetgen", child_dir, lambda: backend_output(data, points, source["facets"], prescribed if method in ("P", "E") else [], source))
                        if method == "E": require(all(audited["segment_retention"]), "Enabled prescribed segment missing as direct mesh edge")
                        quality_rows = audited["quality"].pop("rows"); save(child_dir / "quality-rows.json", quality_rows)
                        mesh = child_dir / "coarse.e"
                        stage("export-exodus", child_dir, lambda: write_exodus(mesh, points, tets, source["facets"], source["side_sets"], fields))
                        readback = stage("reread-exodus", child_dir, lambda: reread_exodus(mesh, points, tets, source["facets"], source["side_sets"], fields))
                        inlet_ids = {s["id"] for s in source["side_sets"] if s["role"] == "inlet"}
                        fine_fields = {name: [data[i] for i in range(len(source["points"]))] for name, data in source["fields"].items()}
                        before = inlet_shape_flux(source["points"], source["original_facets"], fine_fields, source["field_names"], inlet_ids)
                        after = inlet_shape_flux(points, source["facets"], fields, source["field_names"], inlet_ids)
                        require(before == after, "Unchanged inlet surface/fields changed discrete shape flux")
                        record.update(generation_passed=True, output=fingerprint(mesh), audit=audited, exodus=readback,
                            inlet_shape_flux={"fine": before, "coarse": after, "passed": True, "scope": "static nodal profile; no waveform/time/PDE accuracy claim"},
                            free_dof={"input_derived_prediction": 4*len(points)-3*source["essential_surface_vertices"], "actual_petsc": None},
                            nonnested=nonnested_witness(points, tets, source),
                            tetgen_kernel_wall_s=data["tetgen_kernel_wall_s"], backend_hwm_kib=data["process_hwm_kib_before_serialization"])
                        mechanism[method] = {"tets": {tuple(sorted(t)) for t in tets}, "edges": mesh_edges, "prescribed": prescribed}
                    except Exception as exc:
                        record.update(error=type(exc).__name__+": "+str(exc), traceback=traceback.format_exc())
                    record["completed_utc"] = utc(); save(child_dir / "construction.json", record); rows.append(record)
                    print(json.dumps({k: record.get(k) for k in ("case", "budget", "method", "generation_passed", "error")}), flush=True)
                if "P" in mechanism and "E" in mechanism:
                    p, e = mechanism["P"], mechanism["E"]
                    save(group / "PE-mechanism.json", {"same_ordered_point_file": shared_point_pin, "PLC_signature": source["PLC_signature"],
                        "prescribed_edges": len(p["prescribed"]), "already_present_in_P": sum(tuple(sorted(x)) in p["edges"] for x in p["prescribed"]),
                        "newly_recovered_by_E": sum(tuple(sorted(x)) not in p["edges"] and tuple(sorted(x)) in e["edges"] for x in p["prescribed"]),
                        "tet_symmetric_difference": len(p["tets"] ^ e["tets"]), "mesh_edge_symmetric_difference": len(p["edges"] ^ e["edges"]),
                        "zero_connectivity_effect": p["tets"] == e["tets"]})
    except BaseException as exc:
        top_error = {"error": type(exc).__name__+": "+str(exc), "traceback": traceback.format_exc()}
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
    unchanged = (all(fingerprint(s["source"]["path"]) == s["source"] and all(fingerprint(p["path"]) == p for p in s["BC_closure"]) for s in sources)
                 if len(sources) == len(args.cases) else None)
    after_code = code_identity(); after_driver = verify_driver(args.driver); nc_after = netcdf_identity()
    expected_rows = len(args.cases)*len(args.budgets)*len(args.methods)
    nc_unchanged = netcdf_stable(nc_after) == netcdf_stable(nc)
    save(output / "netcdf-after.json", nc_after)
    passed = top_error is None and unchanged and after_code == code and after_driver == driver and nc_unchanged and len(rows) == expected_rows and all(r["generation_passed"] for r in rows)
    summary = {"kind": "ns_exo_e6_construction_result", "schema_version": VERSION, "generation_passed": passed,
        "fe_admission_passed": None, "solve_passed": None, "performance_qualification": False,
        "completed_utc": utc(), "controller_wall_s": time.monotonic()-mono, "source_unchanged": unchanged,
        "code_unchanged": after_code == code, "driver_unchanged": after_driver == driver,
        "netcdf_unchanged": nc_unchanged,
        "expected_rows": expected_rows, "executed_rows": len(rows), "unexecuted_rows": expected_rows-len(rows),
        "rows": [{k: r.get(k) for k in ("case", "budget", "method", "generation_passed", "error", "output", "free_dof", "tetgen_kernel_wall_s", "raw_backend_tetrahedra", "backend_points")} for r in rows],
        "top_error": top_error, "allocation": allocation}
    save(output / "result.json", summary); return 0 if passed else 1


def parser():
    p = argparse.ArgumentParser(description=__doc__); sub = p.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build"); b.add_argument("--tetgen-dir", required=True); b.add_argument("--output", required=True)
    for name in ("generate", "inspect-plc", "plan"):
        c = sub.add_parser(name); c.add_argument("--root", default=str(ROOT)); c.add_argument("--output", required=True)
        c.add_argument("--cases", nargs="+", choices=("y30", "y65"), default=["y30", "y65"])
        if name != "inspect-plc":
            c.add_argument("--driver", required=True); c.add_argument("--budgets", nargs="+", type=int, choices=(4, 32, 64), default=[32, 64])
            c.add_argument("--methods", nargs="+", choices=("V", "P", "E"), default=["V", "P", "E"])
            c.add_argument("--seed", type=int, default=0); c.add_argument("--child-timeout", type=int, default=120)
            c.add_argument("--total-timeout", type=int, default=1800); c.add_argument("--require-allocation", action="store_true")
    return p


def main():
    args = parser().parse_args()
    if args.command == "build": return build(args)
    if args.command == "generate":
        require(0 <= args.seed <= 1000000 and 1 <= args.child_timeout <= 300 and 60 <= args.total_timeout <= 3600, "Fixed small constructor budget limits")
        return generate(args)
    output = fresh(args.output)
    if args.command == "inspect-plc":
        for case in args.cases: save(output / (case+".json"), source_summary(read_source(args.root, case)))
        return 0
    driver = verify_driver(args.driver)
    command = [sys.executable, str(Path(__file__).resolve()), "generate", "--root", str(Path(args.root).resolve()), "--output", str(output / "products"),
               "--driver", str(Path(args.driver).resolve()), "--cases", *args.cases, "--budgets", *map(str, args.budgets), "--methods", *args.methods,
               "--seed", str(args.seed), "--child-timeout", str(args.child_timeout), "--total-timeout", str(args.total_timeout)]
    if args.require_allocation: command.append("--require-allocation")
    save(output / "plan.json", {"kind": "ns_exo_e6_construction_plan", "actual_execution": False, "argv": command,
         "rows": [{"case": c, "budget": b, "method": m} for c in args.cases for b in args.budgets for m in args.methods],
         "driver": driver, "code": code_identity(), "generation_qualification": None, "pde_qualification": False})
    return 0


if __name__ == "__main__": sys.exit(main())
