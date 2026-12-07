#!/usr/bin/env python3
"""Fresh Y65 RAS/.25R/.50R/1R frozen PDE controls at P1/P2/P4.

This external controller reuses the published Dawn8256 binary and the reviewed
compute-system dependency policy. It never builds, submits, retries, changes a
solver tolerance, or promotes the failed original geometry/support batch.
"""
import argparse
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import re
import signal
import socket
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import e7_dawn_math as dawn

io, require, read, fp, pin, save = dawn.io, dawn.require, dawn.read, dawn.fp, dawn.pin, dawn.save
LIMITS = dict(child_seconds=120, public_seconds=145, audit_seconds=180,
              controller_seconds=2400, native_seconds=3000)
RANKS = (1, 2, 4)
FACTORS = ("025", "050", "100")
METHODS = ("ras", "e6-r025", "e6-r050", "e6-r100")
INPUT_CLOSURE = "d2a1f2564e0c370b94bfad7a526f2ee6eec8b0e4dbd91acfe9f15a680f9d21c3"
GEOMETRY_INDEX = "dca382f6512ac44c59d6c3fc0af0426cd62ebac4f51eb5f2bdbeea00d66ef7f4"
FINE = "4af69be5340d281ac9982af9e9f9e56c8692d0955d76856477cfaafc1aaec7cf"
PLC = "beb246a370b29ad05f9f04ce1fdaee83c5a22767fdfd75c20b5fd2266a2fd9d9"
COARSE = dict(zip(FACTORS, (
    "2229604b61e5cc5f77be9b853b2f4bfe4200eabf5e627882c477bbbc72dc3dab",
    "c55197c53c8c5fe2075997f6a53bfd7c6b766a2e1a4b34d4e1fc97e68cefdd3d",
    "9e8b948c45f821f988e0da0523f1b86b0c96e20acdc30b74f5bcec250834e0c5")))
CASE = "y65-retreat"
AXES = frozenset(("-mesh_coarse", "-mesh_coarse_repart", "-bench_coarse_weight",
                  "-bench_frozen_export_prefix", "-options_view_file", "-log_view"))
FROZEN_API = ("load_system", "fingerprint", "keyed_dofs", "physical_matrix", "compare", "residual")


def frozen_api(comparator):
    # These are the actual published 8256 interfaces. read_system_exports was
    # added later and must never be presumed to exist in that frozen APP.
    require(all(callable(getattr(comparator, key, None)) for key in FROZEN_API), "Historical frozen comparator API differs")
    return list(FROZEN_API)


def read_closed_system(comparator, directory, metadata, result):
    """Read exact sealed exports without promoting a rejected public solve.

    Accepted solves use the historical public reader unchanged. For a rejected
    solve, the same public binary/physical-DOF primitives expose its closed
    exports for diagnosis; the caller still requires original public success.
    """
    frozen_api(comparator)
    if result.get("passed") is True:
        return comparator.load_system(directory)
    require(metadata.get("phase") == "linear" and metadata.get("composition") != "compare" and
            metadata.get("frozen_export_requested") is True, "Diagnostic input is not a frozen linear solve")
    proof = result.get("evidence_acceptance", {}).get("frozen_export", {})
    require(proof.get("requested") is True and proof.get("passed") is True, "Rejected solve lacks closed frozen exports")
    expected = {Path(row["path"]).name: row["sha256"] for row in proof.get("files", [])}
    artifacts = [directory / "frozen-jacobian.bin"] + [directory / ("frozen-" + field + "-" + name + ".bin")
                 for field in ("rhs", "solution") for name in ("solution", "x", "y", "z", "component")]
    require(len(proof.get("files", [])) == len(expected) == 11 and all(
        expected.get(path.name) == comparator.fingerprint(path)["sha256"] for path in artifacts),
        "Rejected solve's frozen exports changed or are incomplete")
    rhs, _ = comparator.keyed_dofs(directory / "frozen-rhs")
    solution, _ = comparator.keyed_dofs(directory / "frozen-solution")
    require(list(rhs) == list(solution), "Rejected solve RHS/step physical keys or order differ")
    matrix = comparator.physical_matrix(directory / "frozen-jacobian.bin", list(rhs))
    options = comparator.entry.option_map(metadata["argv"])
    rtol, atol = float(options["-ksp_rtol"]), float(options["-ksp_atol"])
    require(all(math.isfinite(value) and value >= 0 for value in (rtol, atol)), "Rejected solve original tolerances invalid")
    return dict(path=str(directory.resolve()), metadata=metadata, matrix=matrix, rhs=rhs, solution=solution,
                rtol=rtol, atol=atol, options=options, public_result_passed=False,
                files=[comparator.fingerprint(path) for path in [directory / "run.json", directory / "result.json", *artifacts]])


def assets(inputs):
    """Verify exact original bytes; accept geometry, not the old failed batch."""
    require(fp(inputs / "closure.json")["sha256"] == INPUT_CLOSURE, "Retreat original input closure differs")
    closure = read(inputs / "closure.json")
    require(closure.get("kind") == "ns_exo_e6_retreat_y65_k64_inputs" and
            closure.get("original_job_id") == "2193525" and closure.get("original_native_state") == "FAILED" and
            closure.get("original_batch_promoted") is False and
            closure.get("geometry_source_index_sha256") == GEOMETRY_INDEX, "Original failed scope changed")
    records, names = [], set()
    require(isinstance(closure.get("files"), list) and len(closure["files"]) == 28 and
            sum(r["bytes"] for r in closure["files"]) < 16 * 1024**2, "Bounded original input package differs")
    for row in closure["files"]:
        name = row["relative_path"]
        require(isinstance(name, str) and not Path(name).is_absolute() and ".." not in Path(name).parts and
                name not in names and "\\" not in name, "Unsafe or duplicate input package path")
        names.add(name)
        path = inputs / name
        require(not any(p.is_symlink() for p in (path, *path.parents)), "Original input path is a symlink")
        actual = fp(path)
        require(io.same(actual, row), "Original retreat input changed: " + name)
        records.append(actual)
    source = read(inputs / "proofs/source.json")
    require(source["case"] == "y65" and source["source"]["sha256"] == fp(inputs / "fine.e")["sha256"] == FINE
            and source["PLC_signature"] == PLC, "Fine/PLC source differs")
    for row in source["BC_closure"]:
        name = Path(row["path"]).name
        require(io.same(fp(inputs / (name if name == "graph.txt" else "BC/" + name)), row), "Original BC/graph changed")
    require(fp(inputs / "proofs/original-index.json")["sha256"] == GEOMETRY_INDEX, "Original archive index changed")
    original = read(inputs / "proofs/independent-summary.json")
    require(original["native_job_id"] == "2193525" and original["original_controller_passed"] is False and
            original["scientific_readonly_review_completed"] is True and original["PDE_qualified"] is False,
            "Geometry/support proof must not masquerade as PDE success")
    construction = read(inputs / "proofs/construction.json")
    require(construction["generation_passed"] is True and construction["output"]["sha256"] == COARSE["025"] and
            construction["input"]["PLC_signature"] == PLC, "Original .25 construction differs")
    for label, factor in zip(FACTORS, (.25, .5, 1.)):
        row, recipe = read(inputs / label / "row.json"), read(inputs / label / "recipe.json")
        require(row["factor"] == factor and row["generation_passed"] is True and
                fp(inputs / label / "coarse.e")["sha256"] == row["mesh"]["sha256"] == COARSE[label], "Coarse bytes differ")
        require(recipe["factor"] == factor and recipe["budget"] == 64 and recipe["fixed_quotas"] == [22, 22, 19],
                "Retreat budget/branch quotas differ")
        require(row["quality"]["tetrahedra"] == dict(zip(FACTORS, (5230, 5282, 5295)))[label], "Original tet count differs")
        if label == "025":
            require(row["passed"] is False and "calibration differs" in row["error"], "Original .25 failure must be retained")
        else:
            require(row["passed"] is True and row["audit"]["exterior_markers_exact"] is True and
                    row["audit"]["face_incidence_one_or_two"] is True and
                    row["audit"]["point_bijection"]["added_points"] == 0 and
                    row["audit"]["point_bijection"]["all_input_points_used"] is True and
                    row["readback"]["all_elem_side_markers_reconstructed"] is True and
                    row["readback"]["coordinate_and_field_bits_equal"] is True,
                    "Original new geometry audit missing")
    return records


def rows(root, manifest, campaign, python):
    result = []
    # Each P has all four methods. Rotate the first method; these remain single
    # shared-node mathematical observations, never a strong-scaling timing set.
    for ranks, shift in zip(RANKS, (0, 2, 3)):
        methods = METHODS[shift:] + METHODS[:shift]
        for method in methods:
            label = ("ras" if method == "ras" else method.removeprefix("e6-")) + "-p" + str(ranks)
            argv = [python, "-B", str(root / "experiments/ddconf/run.py"), "--root", str(root), "--manifest", str(manifest),
                    "run", "--experiment", "E6", "--case", CASE, "--method", method, "--phase", "linear",
                    "--profile", "controlled", "--composition", "multiplicative", "--coarse-weight", "1",
                    "--platform", "dawn", "--ranks", str(ranks), "--threads", "1", "--role", "validation",
                    "--campaign", campaign, "--run-id", label, "--timeout", str(LIMITS["child_seconds"]), "--frozen-export"]
            result.append(dict(run_id=label, ranks=ranks, method=method, argv=argv,
                               output=str(root / "runs/ddconf" / campaign / label)))
    return result


def validate_plan(plan):
    root, manifest = Path(plan["project"]), Path(plan["manifest"]["path"])
    require(plan.get("kind") == "ns_exo_e6_retreat_PDE_preparation" and plan.get("passed") is True and
            plan.get("limits") == LIMITS and plan["source"]["commit"] == dawn.SOURCE and plan["source"]["clean"] is True,
            "Wrong fixed PDE preparation/source")
    require([{key: row[key] for key in ("run_id", "ranks", "method", "argv", "output")} for row in plan["rows"]] ==
            rows(root, manifest, plan["campaign"], plan["python"]), "P1/P2/P4 fixed twelve-run policy differs")
    require(plan.get("performance_qualified") is False and plan.get("new_MPI") == 0 and
            plan.get("original_geometry_batch_promoted") is False and plan.get("RC_graph_preallocation") is False,
            "Preparation must not promote an old failure, RC source, execution or performance")
    require(plan.get("dependency_policy") == dawn.library_policy(plan["libraries"]), "Compute dependency policy differs")


def prepare(args):
    started = time.monotonic()
    root, inputs, output = args.project.resolve(), args.inputs.resolve(), args.output.absolute()
    io.fresh_output(output, root)
    require(inputs.is_relative_to(root / "runs") and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{1,80}", args.campaign),
            "New root-local inputs and explicit campaign required")
    entry, state, built = dawn.application(root)
    comparator = dawn.load("retreat_prepare_historical_comparator", root / "experiments/ddconf/numerics/compare_frozen.py")
    api = frozen_api(comparator)
    records = assets(inputs)
    output.mkdir(parents=True)
    manifest = read(root / "experiments/ddconf/manifest.json")
    manifest["methods"] = list(METHODS)
    relative = inputs.relative_to(root).as_posix()
    manifest["cases"] = {CASE: dict(unit="cm", mesh=relative + "/fine.e", boundary=relative + "/BC/boundary.json",
        coarse_meshes={"e6-r" + label: relative + "/" + label + "/coarse.e" for label in FACTORS},
        provenance=dict(kind="original_2193525_retreat_coarse_bytes", closure=fp(inputs / "closure.json"),
                        original_batch_passed=False, source_geometry_only=True, new_PDE_passed=None))}
    destination = inputs / "manifest.json"
    save(destination, manifest)
    owner = dawn.load("e6_retreat_prepare_owned", HERE.parent / "runtime_probe_processes.py")
    library = dawn.libraries(root, output, "prepare", owner, started + 420)
    pins = records + [fp(inputs / "closure.json"), fp(destination), fp(args.python)]
    pins += [fp(HERE / name) for name in ("e6_retreat_pde.py", "e7_dawn_math.py", "rc_six_ts_bootstrap.py")]
    pins += [fp(HERE.parent / name) for name in ("runtime_probe_processes.py", "runtime_probe_common.py")]
    pins += [fp(root / name) for name in ("ns_fem", "build/ddconf-build.json", "dawn-env.sh", "experiments/ddconf/run.py",
             "experiments/ddconf/manifest.json", "experiments/ddconf/numerics/compare_frozen.py", "experiments/ddconf/numerics/compare_dofs.py")]
    pins += [fp(root / row["path"]) for row in built["source_files"]["files"]]
    pins += [pin(built["dependencies"][name]) for name in ("petscvariables", "petscconf")]
    prepared = []
    for row in rows(root, destination, args.campaign, args.python):
        require(not Path(row["output"]).exists(), "Original PDE output exists")
        argv = row["argv"].copy(); argv[argv.index("run")] = "dry-run"
        execution = io.invoke(owner.OwnedProcesses, argv, root, output / (row["run_id"] + "-preview"), 30, started + 420)
        save(output / (row["run_id"] + "-preview-execution.json"), execution)
        require(execution["passed"], "Actual public preview failed")
        preview = read(execution["stdout"]["path"])
        require(preview["source"] == state and preview["phase"] == "linear" and preview["profile"] == "controlled" and
                preview["experiment_id"] == "E6" and preview["frozen_export_requested"] is True and
                preview["method"] == row["method"] and preview["request"]["ranks"] == row["ranks"], "Actual public preview differs")
        pins += [dict(record, path=str(root / record["path"])) for record in preview["inputs"]]
        prepared.append(dict(row, preview=fp(execution["stdout"]["path"])))
    value = dict(kind="ns_exo_e6_retreat_PDE_preparation", passed=True, project=str(root), source=state,
                 inputs=str(inputs), input_closure=fp(inputs / "closure.json"), manifest=fp(destination),
                 campaign=args.campaign, python=args.python, rows=prepared,
                 pins=list({row["path"]: pin(row) for row in pins}.values()), libraries=library["libraries"],
                 dependency_policy=dawn.library_policy(library["libraries"]), limits=LIMITS,
                 historical_frozen_API=api,
                 preparation_seconds=time.monotonic() - started, new_MPI=0, original_geometry_batch_promoted=False,
                 performance_qualified=False, RC_graph_preallocation=False,
                 engineering_policy="Dawn8256 original controlled RC-off; only actual retreat coarse input changes",
                 scope="Twelve fresh original-target frozen Y65 controls; not TS, patient or performance qualification")
    validate_plan(value)
    save(output / "preparation.json", value)
    return value


def graph_equal(left, right):
    return left["matrix"].keys() == right["matrix"].keys() and all(
        left["matrix"][key].keys() == right["matrix"][key].keys() for key in left["matrix"])


def same_fine(left, right):
    require({k: v for k, v in left["options"].items() if k not in AXES} ==
            {k: v for k, v in right["options"].items() if k not in AXES} and
            left["metadata"]["shared_configuration_sha256"] == right["metadata"]["shared_configuration_sha256"] and
            left["metadata"]["executable"]["sha256"] == right["metadata"]["executable"]["sha256"] == dawn.BINARY,
            "Fine physics/configuration/executable changed")


def check(plan, executions):
    validate_plan(plan)
    root = Path(plan["project"])
    entry = dawn.application(root)[0]
    cmp = dawn.load("e6_retreat_frozen_compare", root / "experiments/ddconf/numerics/compare_frozen.py")
    require(len(executions) == 12, "All twelve original execution receipts required")
    result, systems, compute = [], {}, None
    for row, execution in zip(plan["rows"], executions):
        record = dict(run_id=row["run_id"], method=row["method"], ranks=row["ranks"], passed=False, execution=execution)
        try:
            require(execution["argv"] == row["argv"], "Original execution command changed")
            observed_hosts = []
            for phase in ("before", "after"):
                snapshot = read(pin(execution["dependency_observations"][phase])["path"])
                require(snapshot["passed"] is True and snapshot["native_job_id"] == os.environ["SLURM_JOB_ID"],
                        "Original actual compute dependency snapshot missing")
                if compute is None:
                    compute = snapshot["libraries"]
                require(dawn.dependency_comparison(snapshot["libraries"], plan["libraries"], plan["dependency_policy"], compute)["passed"],
                        "Compute dependency content changed")
                observed_hosts.append(snapshot["host"])
            path = Path(row["output"])
            meta, actual, preview = read(path / "run.json"), read(path / "result.json"), read(row["preview"]["path"])
            require(meta["argv"] == preview["argv"] and meta["inputs"] == preview["inputs"] and
                    meta["source"] == meta["source_after"] == plan["source"] and meta["executable"]["sha256"] == dawn.BINARY and
                    meta["build"]["sha256"] == dawn.BUILD and meta["method"] == row["method"] and meta["phase"] == "linear" and
                    meta["composition"] == "multiplicative" and meta["profile"] == "controlled" and meta["experiment_id"] == "E6" and
                    meta["campaign"] == plan["campaign"] and meta["run_id"] == row["run_id"] and
                    meta["request"]["ranks"] == row["ranks"],
                    "Original public identity closure differs")
            launch = entry.launch_evidence(path, row["ranks"])
            require(launch["passed"] and str(launch["evidence"]["scheduler"]["job_id"]) == os.environ["SLURM_JOB_ID"] and
                    observed_hosts[0] == observed_hosts[1] and launch["evidence"]["hosts"] == [observed_hosts[0]],
                    "Actual P/host/binding/dependency launch proof differs")
            # Preserve a failed solve's complete frozen system for diagnosis.
            # Reading it is not acceptance of its public or numerical result.
            system = read_closed_system(cmp, path, meta, actual)
            require(len(system["rhs"]) == 5705, "Actual Y65 physical DOF count differs")
            systems[row["run_id"]] = system
            records = actual["records"]
            require(all(len(records.get(k, [])) == 1 for k in ("mesh", "asm", "ready", "system", "linear", "frozen")),
                    "Original single frozen solve records missing")
            residual = cmp.residual(system, system["solution"])
            record.update(public_passed=actual["passed"], original_records=records, original_true_residual=residual,
                          physical_free_DOF=len(system["rhs"]), stored_CSR_entries=sum(map(len, system["matrix"].values())),
                          complete_first_KSPSolve_seconds=float(records["frozen"][0]["wall_s"]),
                          nested_linear_hook_seconds=float(records["linear"][0]["wall_s"]),
                          ready_setup_seconds=float(records["ready"][0]["setup_s"]),
                          system_assembly_seconds=float(records["system"][0]["assembly_s"]))
            require(execution["passed"] is True and actual["passed"] is True and residual["passed"],
                    "Original public/solver/true residual rejected; retained without threshold changes")
            record["passed"] = True
        except (OSError, ValueError, KeyError, TypeError) as error:
            record["error"] = type(error).__name__ + ": " + str(error)
        result.append(record)
    comparisons = []
    for left, right in itertools.combinations(plan["rows"], 2):
        same_p = left["ranks"] == right["ranks"]
        same_method = left["method"] == right["method"]
        if not (same_p or same_method):
            continue
        pair = dict(left=left["run_id"], right=right["run_id"], same_P=same_p, passed=False)
        try:
            a, b = systems[left["run_id"]], systems[right["run_id"]]
            same_fine(a, b)
            pair.update(complete_stored_graph_equal_including_zeros=graph_equal(a, b), **cmp.compare(a, b, 1.e-11, 1.e-12))
            if same_p:
                require(pair["complete_stored_graph_equal_including_zeros"], "Same-P stored graph changed")
        except (OSError, ValueError, KeyError, TypeError) as error:
            pair.update(passed=False, error=type(error).__name__ + ": " + str(error))
        comparisons.append(pair)
    require(len(comparisons) == 30, "Twelve-run full same-P/same-method comparison policy differs")
    return dict(kind="ns_exo_e6_retreat_PDE_check", passed=all(r["passed"] for r in result + comparisons),
                rows=result, comparisons=comparisons, same_P_full_pairs=18, cross_P_same_method_pairs=12,
                own_cross_residual_evaluations=4 * len(comparisons), performance_qualified=False,
                original_geometry_batch_promoted=False, RC_graph_preallocation=False,
                scope="Actual fresh frozen systems and original targets; complete CSR retained; no inference from transfer support alone")


def run(args):
    started = time.monotonic()
    require(fp(args.preparation)["sha256"] == args.preparation_sha256, "Prepared identity changed")
    plan = read(args.preparation)
    validate_plan(plan)
    root, output = Path(plan["project"]), args.output.absolute()
    io.fresh_output(output, root)
    require(os.environ.get("SLURM_JOB_ID") and os.environ.get("SLURM_NTASKS") == "4" and
            os.environ.get("SLURM_CPUS_PER_TASK") == "1" and os.environ.get("SLURM_JOB_NUM_NODES") == "1",
            "Actual shared P4/N1/core1 allocation required; children use P1/P2/P4")
    require(all(os.environ.get(name) == "1" for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")),
            "Single-thread numerical libraries required")
    before = dawn.application(root)[1]
    require(before == plan["source"], "Dawn source changed")
    output.mkdir(parents=True)
    owner = dawn.load("e6_retreat_runtime_owned", HERE.parent / "runtime_probe_processes.py")
    deadline = started + LIMITS["controller_seconds"]
    value = dict(kind="ns_exo_e6_retreat_PDE_execution", passed=False, source_before=before,
                 preparation=fp(args.preparation), host=socket.gethostname(), native_job_id=os.environ["SLURM_JOB_ID"],
                 parent_affinity=sorted(os.sched_getaffinity(0)), commands=[], limits=LIMITS,
                 performance_qualified=False, original_geometry_batch_promoted=False, RC_graph_preallocation=False)
    previous = signal.getsignal(signal.SIGALRM)
    def alarm(_n, _f):
        signal.setitimer(signal.ITIMER_REAL, 0)
        raise TimeoutError("Y65 retreat original finite controller2400s")
    signal.signal(signal.SIGALRM, alarm)
    signal.setitimer(signal.ITIMER_REAL, max(.001, deadline - time.monotonic()))
    try:
        value["pins_before"] = [pin(record) for record in plan["pins"]]
        assets(Path(plan["inputs"]))
        value["libraries_before"] = dawn.libraries(root, output, "before", owner, deadline, plan["libraries"], plan["dependency_policy"])
        compute = value["libraries_before"]["libraries"]
        cpu = Path("/proc/cpuinfo").read_bytes()
        require(len(cpu) <= 4 * 1024**2, "Bounded CPU observation exceeded")
        (output / "cpuinfo.txt").write_bytes(cpu)
        for row in plan["rows"]:
            require(time.monotonic() < deadline, "No new child after total deadline")
            dependencies_before = dawn.libraries(root, output, row["run_id"] + "-before", owner, deadline,
                                                plan["libraries"], plan["dependency_policy"], compute)
            execution = io.invoke(owner.OwnedProcesses, row["argv"], root, output / row["run_id"], LIMITS["public_seconds"], deadline)
            value["commands"].append(execution)
            dependencies_after = dawn.libraries(root, output, row["run_id"] + "-after", owner, deadline,
                                               plan["libraries"], plan["dependency_policy"], compute)
            execution["dependency_observations"] = dict(before=dependencies_before["snapshot"], after=dependencies_after["snapshot"])
            save(output / (row["run_id"] + "-execution.json"), execution)
        save(output / "commands.json", value["commands"])
        argv = [sys.executable, "-B", str(Path(__file__).resolve()), "check", "--preparation", str(args.preparation),
                "--execution", str(output / "commands.json"), "--output", str(output / "math-check.json")]
        value["audit_execution"] = io.invoke(owner.OwnedProcesses, argv, root, output / "audit", LIMITS["audit_seconds"], deadline)
        value["math_check"] = fp(output / "math-check.json") if (output / "math-check.json").is_file() else None
        value["libraries_after"] = dawn.libraries(root, output, "after", owner, deadline, plan["libraries"], plan["dependency_policy"], compute)
        value["pins_after"] = [pin(record) for record in plan["pins"]]
        value["source_after"] = dawn.application(root)[1]
        require(value["source_after"] == before and time.monotonic() < deadline, "Source changed or deadline expired")
        value["passed"] = value["audit_execution"]["passed"] and all(row["passed"] for row in value["commands"])
    except BaseException as error:
        value["error"] = type(error).__name__ + ": " + str(error)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        value["wall_seconds"] = time.monotonic() - started
        value["not_executed"] = [row["run_id"] for row in plan["rows"][len(value["commands"]):]]
        save(output / "result.json", value)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("prepare")
    for name in ("project", "inputs", "output"):
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--campaign", required=True)
    p.add_argument("--python", required=True)
    p = sub.add_parser("run")
    p.add_argument("--preparation", type=Path, required=True)
    p.add_argument("--preparation-sha256", required=True)
    p.add_argument("--output", type=Path, required=True)
    p = sub.add_parser("check")
    for name in ("preparation", "execution", "output"):
        p.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    if args.action == "prepare":
        value = prepare(args)
    elif args.action == "run":
        value = run(args)
    else:
        value = check(read(args.preparation), read(args.execution))
        save(args.output, value)
    print(json.dumps(dict(passed=value["passed"], error=value.get("error"))))
    return 0 if value["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
