#!/usr/bin/env python3
"""Build/plan/run the separate TET4 refiner; never creates a solver DM or hierarchy."""

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE = HERE / "red_refine/tet4_red_refine.cxx"
sys.path.insert(0, str(HERE))
from input_audit import boundary_config, waveform_samples
import input_audit


def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1048576), b""):
            digest.update(block)
    return digest.hexdigest()


def fingerprint(path):
    path = Path(path).resolve(strict=True)
    if not path.is_file():
        raise ValueError("Not a file: " + str(path))
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": sha256(path)}


def write_json(path, data, replace=False):
    payload = json.dumps(data, indent=2, allow_nan=False) + "\n"
    if replace:
        temporary = Path(str(path) + ".tmp")
        with temporary.open("x", encoding="utf-8") as stream:
            stream.write(payload)
        os.replace(str(temporary), str(path))
    else:
        with Path(path).open("x", encoding="utf-8") as stream:
            stream.write(payload)


def capture(argv, cwd=None):
    result = subprocess.run(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            universal_newlines=True, check=False)
    return {"argv": argv, "returncode": result.returncode, "output": result.stdout}


def library_identity(binary):
    evidence = capture(["ldd", str(binary)])
    if evidence["returncode"] != 0 or "not found" in evidence["output"]:
        raise ValueError("Unresolved refiner dependency: " + evidence["output"])
    matches = set(re.findall(r"^\s*libnetcdf\.so[^\s]*\s+=>\s+(/[^\s]+)", evidence["output"], re.MULTILINE))
    if len(matches) != 1:
        raise ValueError("ldd must resolve exactly one actual libnetcdf")
    return {"ldd": evidence, "actual_libnetcdf": dict(fingerprint(matches.pop()), source="ldd")}


def source_state():
    commit = capture(["git", "rev-parse", "HEAD"], cwd=ROOT)
    status = capture(["git", "status", "--porcelain"], cwd=ROOT)
    return {"commit": commit["output"].strip() if commit["returncode"] == 0 else None,
            "status": status["output"], "clean": status["returncode"] == 0 and not status["output"],
            "refiner_source": fingerprint(SOURCE), "wrapper_source": fingerprint(Path(__file__))}


def build(args):
    directory = args.output_dir.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    receipt = {"schema_version": 1, "kind": "ddconf-tet4-red-refine-build", "status": "running",
               "passed": False, "started_utc": stamp(), "source": source_state()}
    write_json(directory / "build.json", receipt)
    try:
        prefix = args.netcdf_prefix
        if prefix is None:
            if not os.environ.get("PETSC_DIR"):
                raise ValueError("Source the platform environment or supply --netcdf-prefix")
            prefix = Path(os.environ["PETSC_DIR"]) / os.environ.get("PETSC_ARCH", "")
        prefix = prefix.resolve(strict=True)
        header = prefix / "include/netcdf.h"
        selected_library = prefix / "lib/libnetcdf.so"
        compiler = shlex.split(args.cxx or os.environ.get("CXX", "c++"))
        if not compiler:
            raise ValueError("Empty C++ compiler")
        receipt["compiler"] = capture(compiler + ["--version"])
        receipt["netcdf_header"] = fingerprint(header)
        receipt["selected_libnetcdf"] = fingerprint(selected_library)
        executable = directory / "tet4-red-refine"
        command = compiler + ["-std=c++17", "-O2", "-Wall", "-Wextra", "-Wpedantic", str(SOURCE),
                              "-I" + str(prefix / "include"), "-L" + str(prefix / "lib"),
                              "-Wl,-rpath," + str(prefix / "lib"), "-lnetcdf", "-o", str(executable)]
        receipt["command"] = command
        result = capture(command)
        (directory / "build.log").write_text(result["output"], encoding="utf-8")
        receipt["exit_code"] = result["returncode"]
        if result["returncode"]:
            raise ValueError("Refiner build failed; see " + str(directory / "build.log"))
        receipt["binary"] = fingerprint(executable)
        receipt["dependencies"] = library_identity(executable)
        if receipt["dependencies"]["actual_libnetcdf"]["sha256"] != receipt["selected_libnetcdf"]["sha256"]:
            raise ValueError("Actual loader-selected libnetcdf differs from selected prefix")
        if receipt["source"]["refiner_source"]["sha256"] != sha256(SOURCE):
            raise ValueError("Refiner source changed during compilation")
        receipt.update(status="passed", passed=True, completed_utc=stamp())
    except (OSError, ValueError) as error:
        receipt.update(status="failed", passed=False, error=str(error), completed_utc=stamp())
    write_json(directory / "build.json", receipt, replace=True)
    print(str(directory / "build.json"))
    if not receipt["passed"]:
        print(receipt.get("error", "Build failed"), file=sys.stderr)
    return 0 if receipt["passed"] else 1


def driver_identity(path):
    path = path.resolve(strict=True)
    receipt_path = path.parent / "build.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    if receipt.get("kind") != "ddconf-tet4-red-refine-build" or receipt.get("passed") is not True or receipt.get("status") != "passed":
        raise ValueError("Refiner requires a passing adjacent build.json")
    if receipt.get("binary", {}).get("sha256") != sha256(path):
        raise ValueError("Refiner binary does not match build receipt")
    if receipt.get("source", {}).get("refiner_source", {}).get("sha256") != sha256(SOURCE):
        raise ValueError("Refiner numerical source does not match build receipt")
    for key in ("selected_libnetcdf", "netcdf_header"):
        item = receipt.get(key, {})
        if not item.get("path") or fingerprint(item["path"])["sha256"] != item.get("sha256"):
            raise ValueError("Build dependency changed: " + key)
    deps = library_identity(path)
    if deps["actual_libnetcdf"]["sha256"] != receipt.get("dependencies", {}).get("actual_libnetcdf", {}).get("sha256"):
        raise ValueError("Runtime libnetcdf differs from refiner build")
    return {"binary": fingerprint(path), "build_receipt": fingerprint(receipt_path), "dependencies": deps}


def closure(boundary):
    boundary = boundary.resolve(strict=True)
    config, roles = boundary_config(boundary)
    if set(config["fields"]) != {"normal"}:
        raise ValueError("Initial refiner only supports normal[3]; amplitude/space-dependent pressure require another transfer contract")
    if config.get("mesh_length_unit") not in ("m", "cm", "mm"):
        raise ValueError("Explicit mesh_length_unit m/cm/mm required; coordinates are never rescaled")
    files = {boundary.name: boundary}
    relative = [config.get("inlet_scale_file"), config.get("outlet", {}).get("parameters")]
    relative += [inlet.get("scale_file") for inlet in config["inlets"]]
    for value in relative:
        if not value:
            continue
        path = Path(value)
        if path.is_absolute() or ".." in path.parts or str(path) == ".":
            raise ValueError("Initial closure copy requires relative files inside boundary directory: " + value)
        source = (boundary.parent / path).resolve(strict=True)
        key = path.as_posix()
        if key in files and files[key] != source:
            raise ValueError("Boundary closure destination collision")
        files[key] = source
    for name in [config.get("inlet_scale_file")] + [inlet.get("scale_file") for inlet in config["inlets"]]:
        if name:
            waveform_samples(boundary.parent / name)
    return config, roles, files


def validate_bindings(plan, roles):
    retained = {side["id"]: side for side in plan["retained_side_sets"]}
    if set(retained) != {item["id"] for _, item in roles}:
        raise ValueError("Boundary manifest must bind every retained SideSet exactly once")
    for _, side in roles:
        if retained[side["id"]]["name"] != side["side_set"]:
            raise ValueError("SideSet ID/name differs from boundary manifest")


def command(args, config, output=None, report=None):
    argv = [str(args.driver.resolve()), "--input", str(args.mesh.resolve()), "--unit", config["mesh_length_unit"],
            "--chunk-cells", str(args.chunk_cells)]
    for name in config["fields"]["normal"]:
        argv += ["--field", name]
    if args.canonicalize_runtime_nonfinite:
        argv += ["--canonicalize-runtime-nonfinite"]
    if output is None:
        argv += ["--plan"]
    else:
        argv += ["--output", str(output), "--report", str(report), "--max-working-mb", str(args.max_working_mb)]
        if args.canonicalize_runtime_nonfinite:
            argv += ["--protected-inlet-nodes", str(output.parent / "source-inlet-nodes.txt")]
    return argv


def source_inlet_gate(args, config, directory, driver):
    """Never repair an actual inlet's raw data, even in runtime-zero mode."""
    checked = input_audit.audit(SimpleNamespace(mesh=args.mesh, bc=args.bc, target_mesh=None,
        check_inlets=True, ranks=1, ranks_per_node=1, node_memory_mb=args.max_working_mb,
        petsc_config=None, real_bytes=8, int_bytes=4, chunk_size=65536, max_boundary_nodes=2000000))
    write_json(directory / "source-inlet-audit.json", checked)
    if checked.get("status") != "passed" or checked.get("passed") is not True:
        raise ValueError("Raw source inlet audit failed; actual inlet data are never canonicalized")
    library = fingerprint(checked["source_mesh"]["libnetcdf"])
    if library["sha256"] != driver["dependencies"]["actual_libnetcdf"]["sha256"]:
        raise ValueError("Source audit loaded a different libnetcdf from the generator")
    reader = input_audit.Exodus(args.mesh)
    try:
        patches = input_audit.inlet_nodes(reader, reader.header(), config, 2000000)
    finally:
        reader.close()
    protected = sorted(set().union(*(patch["nodes"] for patch in patches.values())))
    if not protected:
        raise ValueError("Source inlet protection cannot be empty")
    with (directory / "source-inlet-nodes.txt").open("x", encoding="ascii") as stream:
        for node in protected:
            stream.write(str(node + 1) + "\n")
    return {"receipt": fingerprint(directory / "source-inlet-audit.json"),
            "protected_nodes": fingerprint(directory / "source-inlet-nodes.txt"),
            "node_count": len(protected), "actual_libnetcdf": library,
            "scope": "strict raw inlet coverage/finite data before any runtime-zero canonicalization"}


def inspect(args, config, roles):
    result = capture(command(args, config))
    if result["returncode"] != 0:
        raise ValueError("Refiner header inspection failed: " + result["output"])
    plan = json.loads(result["output"])
    if plan.get("status") != "planned" or plan.get("generated") is not False:
        raise ValueError("Invalid refiner planning result")
    validate_bindings(plan, roles)
    return plan


def plan(args):
    identity = driver_identity(args.driver)
    config, roles, files = closure(args.bc)
    result = inspect(args, config, roles)
    result.update(driver=identity, boundary_closure={name: fingerprint(path) for name, path in files.items()},
                  source_mesh_stat={"path": str(args.mesh.resolve()), "bytes": args.mesh.stat().st_size,
                                    "sha256": None, "reason": "Plan reads headers only; full source hash deferred to generate"})
    if args.output:
        write_json(args.output, result)
        print(str(args.output.resolve()))
    else:
        print(json.dumps(result, indent=2))
    return 0


def generate(args):
    directory = args.output_dir.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    receipt = {"schema_version": 1, "kind": "ddconf-tet4-red-refine-generation", "status": "running", "passed": False,
               "started_utc": stamp(), "scope": "solver-input-construction-only", "source": source_state()}
    write_json(directory / "receipt.json", receipt)
    try:
        config, roles, files = closure(args.bc)
        receipt["driver"] = driver_identity(args.driver)
        planning = inspect(args, config, roles)
        write_json(directory / "plan.json", planning)
        allocation = {key: os.environ.get(key) for key in ("CCS_JOB_ID", "CCS_ALLOC_FILE", "SLURM_JOB_ID", "SLURM_JOB_NODELIST") if os.environ.get(key)}
        receipt["allocation_environment"] = allocation
        if planning["source_tetrahedra"] > 100000:
            if not args.allow_large_generation or not (allocation.get("CCS_JOB_ID") or allocation.get("SLURM_JOB_ID")):
                raise ValueError("Above 100000 source tetrahedra requires --allow-large-generation inside a recognized compute allocation")
        source = fingerprint(args.mesh)
        before = {name: fingerprint(path) for name, path in files.items()}
        receipt.update(source_mesh=source, boundary_closure_before=before)
        receipt["canonicalize_runtime_nonfinite"] = args.canonicalize_runtime_nonfinite
        if args.canonicalize_runtime_nonfinite:
            receipt["runtime_policy_reference"] = {"source": fingerprint(ROOT / "src/common/bc_data.cxx"),
                "rule": "BcDataReadExodusLocal normal component = isfinite(source value) ? source value : 0 before P1 transfer"}
        receipt["source_inlet_gate"] = source_inlet_gate(args, config, directory, receipt["driver"])
        boundary = directory / "boundary"
        boundary.mkdir()
        for name, path in files.items():
            target = boundary / name
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists():
                raise ValueError("Boundary closure destination exists")
            shutil.copyfile(str(path), str(target))
        output = directory / "mesh.e"
        argv = command(args, config, output, directory / "construction.json")
        receipt["argv"] = argv
        start = time.monotonic()
        result = capture(argv)
        (directory / "generation.log").write_text(result["output"], encoding="utf-8")
        receipt["execution"] = {"exit_code": result["returncode"], "wall_seconds": time.monotonic() - start}
        if result["returncode"]:
            raise ValueError("Refinement failed; partial mesh and log retained")
        report = json.loads((directory / "construction.json").read_text(encoding="utf-8"))
        if report.get("passed") is not True or report.get("status") != "passed" or report.get("generated") is not True:
            raise ValueError("Missing explicit construction acceptance")
        if report["mapped_parent_faces"] != planning["source_side_faces"] or report["target_tetrahedra"] != 8 * planning["source_tetrahedra"]:
            raise ValueError("Construction count checks did not match plan")
        receipt["source_mesh_after"] = fingerprint(args.mesh)
        receipt["boundary_closure_after"] = {name: fingerprint(path) for name, path in files.items()}
        receipt["copied_closure"] = {name: fingerprint(boundary / name) for name in files}
        receipt["driver_after"] = driver_identity(args.driver)
        if source["sha256"] != receipt["source_mesh_after"]["sha256"] or before != receipt["boundary_closure_after"]:
            raise ValueError("Source mesh or boundary closure changed during construction")
        if receipt["source"]["refiner_source"]["sha256"] != sha256(SOURCE) or receipt["source"]["wrapper_source"]["sha256"] != sha256(Path(__file__)):
            raise ValueError("Refiner sources changed during construction")
        for name in files:
            if before[name]["sha256"] != receipt["copied_closure"][name]["sha256"]:
                raise ValueError("Copied boundary closure is not byte identical")
        for key, filename in (("receipt", "source-inlet-audit.json"), ("protected_nodes", "source-inlet-nodes.txt")):
            if receipt["source_inlet_gate"][key]["sha256"] != sha256(directory / filename):
                raise ValueError("Source inlet gate evidence changed during construction")
        if args.canonicalize_runtime_nonfinite and receipt["runtime_policy_reference"]["source"]["sha256"] != sha256(ROOT / "src/common/bc_data.cxx"):
            raise ValueError("Referenced runtime BC reader source changed during construction")
        receipt.update(status="passed", passed=True, completed_utc=stamp(), output_mesh=fingerprint(output),
                       output_boundary=str(boundary / args.bc.name), construction=report,
                       numerical_acceptance={"status": "not_run", "passed": False,
                           "required_before_solver": ["Audit generated mesh against its own BC source with input_audit --check-inlets",
                                                      "Validate selected FE correctness, actual nodes/free DOFs and measured memory before E3/E5"]})
    except (OSError, ValueError, KeyError) as error:
        receipt.update(status="failed", passed=False, error=str(error), completed_utc=stamp())
    write_json(directory / "receipt.json", receipt, replace=True)
    print(str(directory / "receipt.json"))
    if not receipt["passed"]:
        print(receipt.get("error", "Construction failed"), file=sys.stderr)
    return 0 if receipt["passed"] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    build_parser = commands.add_parser("build", help="Build separate non-MPI refiner and dependency receipt")
    build_parser.add_argument("--output-dir", type=Path, required=True)
    build_parser.add_argument("--cxx")
    build_parser.add_argument("--netcdf-prefix", type=Path)
    for name in ("plan", "generate"):
        cmd = commands.add_parser(name)
        cmd.add_argument("--mesh", type=Path, required=True)
        cmd.add_argument("--bc", type=Path, required=True)
        cmd.add_argument("--driver", type=Path, required=True)
        cmd.add_argument("--chunk-cells", type=int, default=65536)
        cmd.add_argument("--canonicalize-runtime-nonfinite", action="store_true",
            help="Opt in to existing BcData isfinite?value:0 semantics outside strictly audited raw inlets")
        if name == "plan":
            cmd.add_argument("--output", type=Path)
        else:
            cmd.add_argument("--output-dir", type=Path, required=True)
            cmd.add_argument("--max-working-mb", type=int, required=True)
            cmd.add_argument("--allow-large-generation", action="store_true")
    args = parser.parse_args(argv)
    try:
        if getattr(args, "chunk_cells", 1) < 1 or getattr(args, "max_working_mb", 1) < 1:
            raise ValueError("Chunk and memory counts must be positive")
        return {"build": build, "plan": plan, "generate": generate}[args.action](args)
    except (OSError, ValueError, KeyError) as error:
        print("ddconf-red-refine: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
