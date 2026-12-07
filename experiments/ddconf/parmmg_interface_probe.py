#!/usr/bin/env python3
"""Build/plan a small external geometry probe; never submits or starts MPI."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess

import global_containment as common
from parmmg_interface_audit import Invalid, fingerprint, require

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
V6_SOURCE = "ac1b9875d6f0697d6f706abc9c97a7ea791a97e5"
V6_MAIN_SHA = "bd288cb92e6702150cd2bf12ebd6a69927137e495236d72b5df7cc1d8fdf1f9c"
ACTUAL_PETSC_SHA = "48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502"


def write(path, value):
    with Path(path).open("x", encoding="utf-8", newline="\n") as f:
        json.dump(value, f, indent=2, allow_nan=False)
        f.write("\n")


def extract_function(data, name):
    """Keep complete original function bytes, ignoring braces inside literals/comments."""
    start = re.search(rb"static PetscErrorCode " + name.encode() + rb"\([^)]*\)\s*\{", data)
    require(start is not None, "Pinned production function missing")
    tokens = re.finditer(rb'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|[{}]',
                         data[start.start():], re.S)
    depth = 0
    for token in tokens:
        if token.group() == b"{":
            depth += 1
        elif token.group() == b"}":
            depth -= 1
            if depth == 0:
                return data[start.start():start.start()+token.end()]
    raise Invalid("Unbalanced production function")


def sources():
    return [fingerprint(p) for p in (Path(__file__), HERE/"parmmg_interface_audit.py",
            ROOT/"verify/parmmg-interface-probe.cxx", HERE/"global_containment.py",
            HERE/"runtime_probe_common.py", HERE/"runtime_probe_processes.py")]


def build(args):
    state = common.git_state(ROOT)
    require(state["tracked_clean"], "Commit actual utility source before build")
    before = sources()
    for pin in before:
        relative = Path(pin["path"]).relative_to(ROOT).as_posix()
        data = subprocess.check_output(["git", "show", state["commit"]+":"+relative], cwd=ROOT)
        require(hashlib.sha256(data).hexdigest() == pin["sha256"], "Utility differs from exact Git blob")
    project = args.project.resolve(strict=True)
    app_state = common.git_state(project)
    require(app_state["tracked_clean"] and app_state["commit"] == V6_SOURCE, "Only frozen v6 source is admitted")
    main = project/"src/fem/ns_exo_overlap_test.cxx"
    require(fingerprint(main)["sha256"] == V6_MAIN_SHA, "Pinned v6 production main differs")
    data = main.read_bytes()
    chunks = [extract_function(data, name) for name in ("MeshCountCells", "CoarsenMeshParMMG")]
    require(not args.output.exists(), "Fresh utility build directory required")
    args.output.mkdir(parents=True)
    include = args.output.resolve()/"coarsen-source.inc"
    include.write_bytes(b"\n\n".join(chunks)+b"\n")
    compiler = shutil.which("mpicxx")
    pkg_config = shutil.which("pkg-config")
    require(compiler and pkg_config, "Explicit PETSc environment with mpicxx/pkg-config required")
    flags = subprocess.run([pkg_config, "--cflags", "--libs", "PETSc"], capture_output=True,
                           text=True, timeout=15)
    require(flags.returncode == 0, "PETSc pkg-config failed")
    binary = args.output.resolve()/"parmmg_interface_probe"
    command = [compiler, "-std=c++17", "-O2", "-fno-fast-math", "-ffp-contract=off",
               "-Wall", "-Wextra", "-MD", "-MF", str(args.output.resolve()/"actual.d"),
               "-I"+str(args.output.resolve()), str(ROOT/"verify/parmmg-interface-probe.cxx"),
               "-o", str(binary)] + shlex.split(flags.stdout)
    execution = common.owned(command, ROOT, args.output/"build.log", 180)
    result = {"schema_version": 1, "kind": "ns_exo_parmmg_interface_probe_build", "passed": False,
              "source": state, "source_files": before, "production_source": app_state,
              "production_main": fingerprint(main), "extracted_include": fingerprint(include),
              "function_sha256": {name: hashlib.sha256(chunk).hexdigest() for name, chunk in
                                      zip(("MeshCountCells", "CoarsenMeshParMMG"), chunks)},
              "command": execution, "pkg_config_stdout": flags.stdout, "compiler": fingerprint(compiler),
              "scope": "exact_v6_hsiz_one_level_body_geometry_only",
              "actual_mpi_executed": False, "pde_qualified": False, "performance_qualified": False}
    try:
        require(execution["passed"], "Original compilation or owned-process cleanup failed")
        dependency_text = (args.output/"actual.d").read_text().replace("\\\n", " ")
        deps = sorted(set(shlex.split(dependency_text.split(": ", 1)[1])))
        result["compiler_dependencies"] = [fingerprint(p) for p in deps]
        loader = subprocess.run(["ldd", str(binary)], capture_output=True, text=True, timeout=15)
        require(loader.returncode == 0 and "not found" not in loader.stdout, "Probe loader failed")
        result["ldd_stdout"] = loader.stdout
        linked = []
        for line in loader.stdout.splitlines():
            match = re.match(r"\s*(\S+)\s+=>\s+(/\S+)\s+\(", line)
            if match:
                linked.append(dict(soname=match[1], **fingerprint(match[2])))
        result["linked_libraries"] = linked
        actual = [x for x in linked if x["soname"].startswith("libpetsc.")]
        require(len(actual) == 1 and actual[0]["sha256"] == ACTUAL_PETSC_SHA,
                "Actual installed PETSc differs from reviewed geometry reader/adapter")
        result["binary"] = fingerprint(binary)
        require(sources() == before and common.git_state(project) == app_state and
                fingerprint(main) == result["production_main"], "Source changed during build")
        result["passed"] = True
    except Exception as exc:
        result["error"] = type(exc).__name__+": "+str(exc)
    write(args.output/"build.json", result)
    return result


def identity(driver):
    build_file = driver.parent/"build.json"
    build = json.loads(build_file.read_bytes())
    require(build.get("kind") == "ns_exo_parmmg_interface_probe_build" and build.get("passed") is True,
            "Actual successful build required")
    require(build["binary"] == fingerprint(driver) and build["source_files"] == sources(),
            "Probe binary/utility source changed")
    for pin in build["compiler_dependencies"]:
        require(fingerprint(pin["path"]) == pin, "Actual compiler dependency changed")
    for pin in build["linked_libraries"]:
        require(all(fingerprint(pin["path"])[k] == pin[k] for k in ("path", "bytes", "sha256")),
                "Actual linked library changed")
    return build, fingerprint(build_file)


def plan(args):
    build, build_fp = identity(args.driver.resolve(strict=True))
    require(args.mesh.stat().st_size < 16*1024*1024, "Small geometry only; large meshes forbidden")
    boundary = json.loads(args.boundary.read_bytes())
    require(boundary.get("mesh_length_unit") == "cm", "Explicit original cm boundary authority required")
    essential = sorted(x["id"] for k in ("inlets", "walls") for x in boundary[k])
    require(essential and all(type(x) is int and x > 0 for x in essential) and
            len(essential) == len(set(essential)), "Invalid original essential-face union")
    require(not args.output.exists(), "Fresh probe plan directory required")
    args.output.mkdir(parents=True)
    require(math_finite_positive(args.hsiz) and args.hsiz == .23, "Only reviewed small hsiz=.23 policy")
    rows = []
    policies = [(1, 1, True)] + [(p, n, b) for p in (2, 4) for n, b in
                                 ((1, True), (1, False), (3, True), (3, False))]
    for p, iterations, no_balance in policies:
        name = "p%d-niter%d-nobal%d" % (p, iterations, no_balance)
        snapshot = args.output.resolve()/"intended-execution"/name
        argv = [str(args.driver.resolve()), "-skip_petscrc", "-probe_output", str(snapshot),
                "-dm_plex_filename", str(args.mesh.resolve()), "-petscpartitioner_type", "parmetis",
                "-mesh_coarsen_hsiz", str(args.hsiz), "-mesh_coarsen_hmin_frac", "0.8",
                "-dm_plex_metric_num_iterations", str(iterations),
                "-dm_plex_metric_nobalancing", "true" if no_balance else "false",
                "-dm_plex_metric_no_surf", "false", "-probe_essential_ids", ",".join(map(str, essential))]
        rows.append({"id": name, "ranks": p, "backend": "serial-mmg-control" if p == 1 else "parmmg",
                     "intended_program_argv": argv, "status": "not_executed",
                     "child_timeout_seconds": 120, "snapshots": ["before", "adapted", "overlap"]})
    result = {"schema_version": 1, "kind": "ns_exo_parmmg_interface_probe_plan", "passed": True,
              "scope": "small_geometry_measurement_plan_only", "ready_for_native_submission": False,
              "build": build_fp, "driver": build["binary"], "source_files": sources(),
              "inputs": {"mesh": fingerprint(args.mesh), "boundary": fingerprint(args.boundary)},
              "essential_face_ids": essential, "rows": rows,
              "resource_proposal": {"max_ranks": 4, "max_nodes": 2, "cores_per_rank": 1,
                                    "memory_mb_per_rank": 2048, "native_timeout_seconds": 1800,
                                    "controller_timeout_seconds": 1500, "postprocess_timeout_seconds": 120,
                                    "child_timeout_seconds": 120, "disk_cap_bytes": 4*1024**3,
                                    "transport": "tcp,sm,self", "scope": "proposal_requires_root_review"},
              "actual_mpi_executed": False, "pde_qualified": False, "performance_qualified": False,
              "missing_execution_closure": ["immutable launcher/owner/profile source publication",
                  "native resource review and submission preview", "actual per-rank source/input/library before-after",
                  "original native terminal, child cleanup and all snapshot comparisons"],
              "limitations": ["P1 is serial MMG, not a one-rank ParMMG measurement.",
                  "Probe uses original coarsen body but a separate read-only snapshot/P1-DOF instrument.",
                  "A policy contrast need not change interfaces; observed counts decide."]}
    write(args.output/"plan.json", result)
    return result


def math_finite_positive(x):
    import math
    return math.isfinite(x) and x > 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("build")
    p.add_argument("--project", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p = sub.add_parser("plan")
    p.add_argument("--driver", type=Path, required=True)
    p.add_argument("--mesh", type=Path, required=True)
    p.add_argument("--boundary", type=Path, required=True)
    p.add_argument("--hsiz", type=float, default=.23)
    p.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build(args) if args.action == "build" else plan(args)
    print(json.dumps({"passed": result["passed"], "kind": result["kind"],
                      "error": result.get("error"), "actual_mpi_executed": False}))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
