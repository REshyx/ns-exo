#!/usr/bin/env python3
"""One five-method mathematical control using the already-built Dawn8256.

Original controlled/RC-off policy; never a timing cohort with SZ RC-on.
No build, submission, scheduler query, automatic retry or numerical override.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import signal
import socket
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import rc_six_ts_bootstrap as io

require, read, fp, pin, save = io.require, io.read, io.fp, io.pin, io.save
SOURCE = "8256b5b437e8d7264873ec7c9696a386649cb120"
NUMERICAL = "1a1e0c186ebbea34cf380c27d9695b7f550df69db236c9dae4e97f0bc117f813"
BINARY = "7240558721884af3a82dce59f0b6aebeb0b5ac146d349d654b272339d419100e"
BUILD = "32a045df4c4b1cbc6f010a9ab0aec559b0c139bd29c3238b0950728b21993e02"
PETSC = "664904d19e7732bbcf81ec0a10fc1ecc8c9ef7ca6fd4165b70e19be76a0e6f31"
LIMITS = dict(child_seconds=120, public_seconds=145, audit_seconds=120,
              controller_seconds=1000, native_seconds=1200)
CONFIGURATIONS = (("ras", "ras", "multiplicative"), ("hand-add", "coarse-on", "additive"),
                  ("hand-mul", "coarse-on", "multiplicative"), ("cl-add", "centerline", "additive"),
                  ("cl-mul", "centerline", "multiplicative"))
AXES = frozenset(("-bench_composition", "-mesh_coarse", "-mesh_coarse_repart", "-centerline",
                  "-centerline_full_pressure", "-bench_coarse_weight", "-bench_frozen_export_prefix",
                  "-options_view_file", "-log_view"))
DEPENDENCY_MODE = "compute-host-system-libraries-v2"
SYSTEM_ROOTS = ("/lib64/", "/usr/lib64/")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def application(root):
    sys.path.insert(0, str(root / "experiments/ddconf"))
    sys.path.insert(0, str(root / "experiments/ddconf/numerics"))
    entry = load("e7_dawn_public", root / "experiments/ddconf/run.py")
    state = entry.git_state(root)
    require(state["commit"] == SOURCE and state["clean"] is True, "Only clean Dawn8256 is supported")
    require(fp(root / "ns_fem")["sha256"] == BINARY and fp(root / "build/ddconf-build.json")["sha256"] == BUILD,
            "Actual Dawn reused build/bin differ")
    built = read(root / "build/ddconf-build.json")
    require(built["passed"] is True and built["source_files"]["sha256"] == built["source_files_after"]["sha256"] == NUMERICAL
            and entry.numerical_sources(root)["sha256"] == NUMERICAL, "Dawn numerical source inventory differs")
    require(pin(built["dependencies"]["actual_libpetsc"])["sha256"] == PETSC, "Dawn PETSc differs")
    manifest = read(root / "experiments/ddconf/manifest.json")
    require("controlled_rc_graph" not in manifest["profiles"] and
            "-wk_rc_preallocate_graph" not in manifest["profiles"]["controlled"]["argv"], "Dawn control is explicitly RC-off")
    return entry, state, built


def rows(root, campaign, python):
    result = []
    for label, method, composition in CONFIGURATIONS:
        argv = [python, "-B", str(root / "experiments/ddconf/run.py"), "--root", str(root), "--manifest",
                "experiments/ddconf/manifest.json", "run", "--experiment", "E7", "--case", "y30", "--method", method,
                "--phase", "linear", "--profile", "controlled", "--composition", composition, "--coarse-weight", "1",
                "--platform", "dawn", "--ranks", "4", "--threads", "1", "--role", "formal", "--campaign", campaign,
                "--run-id", label, "--timeout", "120", "--frozen-export"]
        result.append(dict(run_id=label, method=method, composition=composition, argv=argv,
                           output=str(root / "runs/ddconf" / campaign / label)))
    return result


def validate_plan(plan):
    root = Path(plan["project"])
    require(plan.get("kind") == "ns_exo_e7_dawn_math_preparation" and plan.get("passed") is True and
            plan.get("limits") == LIMITS and plan["source"]["commit"] == SOURCE and plan["source"]["clean"] is True,
            "Wrong fixed Dawn plan/source")
    require([{key: row[key] for key in ("run_id", "method", "composition", "argv", "output")}
             for row in plan["rows"]] == rows(root, plan["campaign"], plan["python"]), "Dawn fixed five-run policy differs")
    require(plan.get("performance_qualified") is False and plan.get("timings_pool_with_SZ") is False and plan.get("new_MPI") == 0,
            "Dawn mathematical preparation is not execution or performance qualification")
    require(plan.get("dependency_policy") == library_policy(plan.get("libraries", {})),
            "Explicit compute dependency cohort policy differs")


def system_record(record):
    # Only the node's established system-library paths can select a new compute
    # profile. Shared PETSc/MPI/ScaLAPACK dependencies retain their original pin.
    return all(isinstance(record.get(key), str) and record[key].startswith(SYSTEM_ROOTS)
               for key in ("path", "observed_ldd_path"))


def library_policy(records):
    require(isinstance(records, dict) and records and
            any(name.startswith("libpetsc.so") for name in records) and
            any(name.startswith("libmpi.") for name in records), "Missing prepared PETSc/MPI dependency table")
    protected = sorted(name for name, record in records.items() if not system_record(record))
    return dict(mode=DEPENDENCY_MODE, protected_names=protected,
                compute_system_names=sorted(set(records)-set(protected)),
                compute_stability="Exact full path/content table before and after every public run",
                login_system_equivalence_required=False, performance_qualified=False)


def dependency_comparison(actual, prepared, policy, compute=None):
    require(policy == library_policy(prepared), "Dawn dependency policy is not the explicit reviewed v2 policy")
    changed = {name: dict(prepared=prepared.get(name), actual=actual.get(name))
               for name in sorted(set(prepared) | set(actual)) if prepared.get(name) != actual.get(name)}
    errors = []
    if set(actual) != set(prepared):
        errors.append("Dawn dynamically resolved library names differ")
    for name in policy["protected_names"]:
        if actual.get(name) != prepared[name]:
            errors.append("Protected shared numerical dependency differs: " + name)
    for name in policy["compute_system_names"]:
        if not system_record(actual.get(name, {})):
            errors.append("Compute system dependency escaped declared node paths: " + name)
    if compute is not None and actual != compute:
        errors.append("Compute dependency cohort changed within the five-run allocation")
    return dict(passed=not errors, errors=errors, changes_from_preparation=changed,
                compute_cohort_sha256=hashlib.sha256(json.dumps(actual, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
                scope=DEPENDENCY_MODE)


def libraries(root, output, label, owner, deadline, expected=None, policy=None, compute=None):
    execution = io.invoke(owner.OwnedProcesses, ["/usr/bin/ldd", str(root / "ns_fem")], root,
                          output / (label + "-ldd"), 30, deadline)
    value = dict(passed=False, libraries={}, execution=execution, host=socket.gethostname(),
                 native_job_id=os.environ.get("SLURM_JOB_ID"), scope=DEPENDENCY_MODE)
    snapshot = output / (label + "-libraries.json")
    try:
        require(execution["passed"], "Dawn actual ldd failed")
        text = Path(execution["stdout"]["path"]).read_text()
        require("not found" not in text, "Unresolved Dawn dependency")
        for line in text.splitlines():
            match = re.match(r"\s*(\S+)\s+=>\s+(/\S+)\s+\(", line)
            if match:
                require(match[1] not in value["libraries"], "Duplicate Dawn ldd name")
                value["libraries"][match[1]] = dict(fp(match[2]), observed_ldd_path=match[2], source="ldd")
        petsc = [record for name, record in value["libraries"].items() if name.startswith("libpetsc.so")]
        require(len(petsc) == 1 and petsc[0]["sha256"] == PETSC and any(name.startswith("libmpi.") for name in value["libraries"]),
                "Dawn actual PETSc/MPI library missing")
        if expected is not None:
            value["comparison"] = dependency_comparison(value["libraries"], expected, policy, compute)
            require(value["comparison"]["passed"], "; ".join(value["comparison"]["errors"]))
        value["passed"] = True
    except (ValueError, OSError, KeyError, TypeError) as error:
        value["error"] = type(error).__name__+": "+str(error)
    finally:
        # Save even rejected or partially observed tables. The original v1
        # failure lost this evidence by raising before serializing the table.
        save(snapshot, value)
    require(value["passed"], "Dawn library snapshot rejected: " + str(snapshot) + ": " + value.get("error", "unknown"))
    return dict(value, snapshot=fp(snapshot))


def prepare(args):
    started = time.monotonic()
    root, output = args.project.resolve(), args.output.absolute()
    io.fresh_output(output, root)
    entry, state, built = application(root)
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{1,80}", args.campaign), "Explicit new campaign required")
    output.mkdir(parents=True)
    owner = load("e7_dawn_owned", HERE.parent / "runtime_probe_processes.py")
    library = libraries(root, output, "prepare", owner, started+300)
    pins = [fp(HERE / name) for name in ("e7_dawn_math.py", "rc_six_ts_bootstrap.py")]
    pins += [fp(HERE.parent / name) for name in ("runtime_probe_processes.py", "runtime_probe_common.py")]
    pins += [fp(root / name) for name in ("ns_fem", "build/ddconf-build.json", "dawn-env.sh", "experiments/ddconf/manifest.json",
              "experiments/ddconf/run.py", "experiments/ddconf/numerics/compare_frozen.py", "experiments/ddconf/numerics/compare_dofs.py")]
    pins.append(fp(args.python))
    pins += [fp(root / record["path"]) for record in built["source_files"]["files"]]
    pins += [pin(built["dependencies"][name]) for name in ("petscvariables", "petscconf")]
    conf = Path(built["dependencies"]["petscvariables"]["path"]).read_text()
    blas = dict(petscvariables=pin(built["dependencies"]["petscvariables"]),
                selected_lines=[line for line in conf.splitlines() if line.startswith(("BLASLAPACK_LIB =", "FBLASLAPACK_LIB ="))],
                actual_dynamic_blas_names=sorted(name for name in library["libraries"] if "blas" in name.lower() or "lapack" in name.lower()),
                scope="Configure observation plus exact libpetsc ELF identity; not a reconstructed historical archive-link proof")
    prepared = []
    for row in rows(root, args.campaign, args.python):
        require(not Path(row["output"]).exists(), "Original public output exists")
        argv = row["argv"].copy(); argv[argv.index("run")] = "dry-run"
        execution = io.invoke(owner.OwnedProcesses, argv, root, output / (row["run_id"] + "-preview"), 45, started+300)
        save(output / (row["run_id"] + "-preview-execution.json"), execution)
        require(execution["passed"], "Dawn public preview failed")
        preview = read(execution["stdout"]["path"])
        require(preview["source"] == state and preview["phase"] == "linear" and preview["profile"] == "controlled"
                and preview["experiment_id"] == "E7" and preview["frozen_export_requested"] is True, "Dawn preview differs")
        pins += [dict(record, path=str(root / record["path"])) for record in preview["inputs"]]
        prepared.append(dict(row, preview=fp(execution["stdout"]["path"])))
    pins = list({record["path"]: pin(record) for record in pins}.values())
    value = dict(kind="ns_exo_e7_dawn_math_preparation", passed=True, project=str(root), source=state,
                 campaign=args.campaign, python=args.python, rows=prepared, pins=pins, libraries=library["libraries"],
                 dependency_policy=library_policy(library["libraries"]), blaslapack=blas,
                 limits=LIMITS, preparation_seconds=time.monotonic()-started, new_MPI=0,
                 engineering_policy="Dawn8256 original controlled, RC graph preallocation absent/off",
                 performance_qualified=False, timings_pool_with_SZ=False)
    validate_plan(value)
    save(output / "preparation.json", value)
    return value


def check(plan, executions):
    validate_plan(plan)
    root = Path(plan["project"])
    require(len(executions) == 5 and [{key: row[key] for key in ("run_id", "method", "composition", "argv", "output")}
            for row in plan["rows"]] == rows(root, plan["campaign"], plan["python"]), "Dawn fixed five-run policy differs")
    entry = application(root)[0]
    comparator = load("e7_dawn_frozen_compare", root / "experiments/ddconf/numerics/compare_frozen.py")
    reference, result, compute = None, [], None
    for row, execution in zip(plan["rows"], executions):
        record = dict(run_id=row["run_id"], passed=False, execution=execution)
        path = Path(row["output"])
        try:
            require(execution["passed"], "Original Dawn public entry failed")
            dependencies = execution["dependency_observations"]
            observed = []
            for phase in ("before", "after"):
                snapshot = read(pin(dependencies[phase])["path"])
                require(snapshot["passed"] is True and snapshot["native_job_id"] == os.environ["SLURM_JOB_ID"],
                        "Missing actual per-run Dawn dependency snapshot")
                if compute is None:
                    compute = snapshot["libraries"]
                compared = dependency_comparison(snapshot["libraries"], plan["libraries"], plan["dependency_policy"], compute)
                require(compared["passed"], "Dawn compute dependencies differ across actual runs")
                observed.append(dict(snapshot=dependencies[phase], host=snapshot["host"], comparison=compared))
            require(observed[0]["host"] == observed[1]["host"], "Dawn dependency observations moved hosts")
            system = comparator.load_system(path)
            meta, preview, actual = system["metadata"], read(row["preview"]["path"]), read(path / "result.json")
            require(meta["argv"] == preview["argv"] and meta["inputs"] == preview["inputs"] and
                    meta["source"] == meta["source_after"] == plan["source"] and meta["executable"]["sha256"] == BINARY,
                    "Dawn original public identity closure differs")
            require(meta["method"] == row["method"] and meta["composition"] == row["composition"] and meta["profile"] == "controlled"
                    and meta["experiment_id"] == "E7", "Actual Dawn method/profile differs")
            launch = entry.launch_evidence(path, 4)
            require(launch["passed"] is True and len(launch["evidence"]["hosts"]) == 1 and
                    str(launch["evidence"]["scheduler"]["job_id"]) == os.environ["SLURM_JOB_ID"] and
                    actual["evidence_acceptance"]["runtime_dependencies"]["passed"] is True, "Dawn actual launch/dependency failed")
            require(comparator.residual(system, system["solution"])["passed"], "Dawn original true residual failed")
            graph = None
            if reference is not None:
                require({k:v for k,v in reference["options"].items() if k not in AXES} ==
                        {k:v for k,v in system["options"].items() if k not in AXES}, "Undeclared Dawn physics/options change")
                require(reference["matrix"].keys() == system["matrix"].keys() and
                        all(reference["matrix"][key].keys() == system["matrix"][key].keys() for key in reference["matrix"]),
                        "Dawn complete stored graph differs, including zeros")
                graph = comparator.compare(reference, system, 1.e-11, 1.e-12)
                require(graph["passed"], "Dawn J/RHS or four own/cross true targets differ")
            else:
                reference = system
            records = actual["records"]
            require(len(records["linear"]) == len(records["frozen"]) == len(records["ready"]) == len(records["system"]) == 1,
                    "Missing Dawn original solve/stage windows")
            require(records["linear"][0]["composition"] == ("none" if row["method"] == "ras" else row["composition"]), "Dawn actual composition differs")
            require(launch["evidence"]["hosts"] == [observed[0]["host"]], "Dawn dependency host differs from actual MPI hosts")
            record.update(passed=True, dependency_observations=observed,
                          launch=fp(path / "launch-evidence.json"), hosts=launch["evidence"]["hosts"],
                          linear=records["linear"], frozen=records["frozen"], ready=records["ready"], system=records["system"],
                          mesh=records["mesh"], transfer=records.get("transfer", []), comparison=graph, files=system["files"],
                          local_applications_per_outer_PC_apply_source_contract=1 if row["composition"] == "additive" or row["method"] == "ras" else 2,
                          cumulative_local_applications_measured=False)
        except (ValueError, OSError, KeyError, TypeError) as error:
            record["error"] = type(error).__name__+": "+str(error)
        result.append(record)
    return dict(kind="ns_exo_e7_dawn_five_math_check", passed=all(row["passed"] for row in result), rows=result,
                performance_qualified=False, timings_pool_with_SZ=False,
                scope="Dawn RC-off only: full stored J graph, physical J/RHS and own/cross original true residuals; no cross-platform timing claim")


def run(args):
    started = time.monotonic()
    require(fp(args.preparation)["sha256"] == args.preparation_sha256, "Dawn prepared identity changed")
    plan = read(args.preparation)
    require(plan.get("kind") == "ns_exo_e7_dawn_math_preparation" and plan["passed"] is True and plan["limits"] == LIMITS,
            "Wrong Dawn mathematical plan")
    validate_plan(plan)
    root, output = Path(plan["project"]), args.output.absolute()
    io.fresh_output(output, root)
    require(os.environ.get("SLURM_JOB_ID") and os.environ.get("SLURM_NTASKS") == "4"
            and os.environ.get("SLURM_CPUS_PER_TASK") == "1" and os.environ.get("SLURM_JOB_NUM_NODES") == "1", "Actual shared P4/N1/core1 allocation required")
    require(all(os.environ.get(name) == "1" for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")), "Fixed one thread required")
    before = application(root)[1]
    require(before == plan["source"], "Actual Dawn source changed")
    output.mkdir(parents=True)
    owner = load("e7_dawn_runtime_owned", HERE.parent / "runtime_probe_processes.py")
    deadline = started+LIMITS["controller_seconds"]
    value = dict(kind="ns_exo_e7_dawn_math_execution", passed=False, source_before=before,
                 preparation=fp(args.preparation), host=socket.gethostname(), native_job_id=os.environ["SLURM_JOB_ID"],
                 parent_affinity=sorted(os.sched_getaffinity(0)), commands=[], limits=LIMITS,
                 performance_qualified=False, timings_pool_with_SZ=False, RC_graph_preallocation=False)
    previous = signal.getsignal(signal.SIGALRM)
    def alarm(_n, _f):
        signal.setitimer(signal.ITIMER_REAL, 0)
        raise TimeoutError("Dawn E7 finite controller1000s")
    signal.signal(signal.SIGALRM, alarm)
    signal.setitimer(signal.ITIMER_REAL, max(.001, deadline-time.monotonic()))
    try:
        value["pins_before"] = [pin(record) for record in plan["pins"]]
        value["libraries_before"] = libraries(root, output, "before", owner, deadline, plan["libraries"], plan["dependency_policy"])
        compute = value["libraries_before"]["libraries"]
        value["compute_dependency_cohort"] = value["libraries_before"]["comparison"]["compute_cohort_sha256"]
        cpu = Path("/proc/cpuinfo").read_bytes()
        require(len(cpu) <= 4*1024**2, "Bounded Dawn CPU observation exceeded")
        (output / "cpuinfo.txt").write_bytes(cpu)
        for row in plan["rows"]:
            require(time.monotonic() < deadline, "No new Dawn child after total deadline")
            dependencies_before = libraries(root, output, row["run_id"]+"-before", owner, deadline,
                                            plan["libraries"], plan["dependency_policy"], compute)
            execution = io.invoke(owner.OwnedProcesses, row["argv"], root, output / row["run_id"], LIMITS["public_seconds"], deadline)
            value["commands"].append(execution)
            dependencies_after = libraries(root, output, row["run_id"]+"-after", owner, deadline,
                                           plan["libraries"], plan["dependency_policy"], compute)
            execution["dependency_observations"] = dict(before=dependencies_before["snapshot"], after=dependencies_after["snapshot"])
            save(output / (row["run_id"]+"-execution.json"), execution)
        save(output / "commands.json", value["commands"])
        argv = [sys.executable, "-B", str(Path(__file__).resolve()), "check", "--preparation", str(args.preparation),
                "--execution", str(output / "commands.json"), "--output", str(output / "math-check.json")]
        value["audit_execution"] = io.invoke(owner.OwnedProcesses, argv, root, output / "audit", LIMITS["audit_seconds"], deadline)
        value["math_check"] = fp(output / "math-check.json") if (output / "math-check.json").is_file() else None
        value["libraries_after"] = libraries(root, output, "after", owner, deadline, plan["libraries"], plan["dependency_policy"], compute)
        value["pins_after"] = [pin(record) for record in plan["pins"]]
        value["source_after"] = application(root)[1]
        require(value["source_after"] == before and time.monotonic() < deadline, "Dawn source changed or deadline expired")
        value["passed"] = value["audit_execution"]["passed"] and all(row["passed"] for row in value["commands"])
    except BaseException as error:
        value["error"] = type(error).__name__+": "+str(error)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        value["wall_seconds"] = time.monotonic()-started
        value["not_executed"] = [row["run_id"] for row in plan["rows"][len(value["commands"]):]]
        save(output / "result.json", value)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--project", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--campaign", required=True)
    p.add_argument("--python", required=True)
    p = sub.add_parser("run")
    p.add_argument("--preparation", type=Path, required=True)
    p.add_argument("--preparation-sha256", required=True)
    p.add_argument("--output", type=Path, required=True)
    p = sub.add_parser("check")
    p.add_argument("--preparation", type=Path, required=True)
    p.add_argument("--execution", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "prepare": value = prepare(args)
    elif args.action == "run": value = run(args)
    else:
        value = check(read(args.preparation), read(args.execution))
        save(args.output, value)
    print(json.dumps(dict(passed=value["passed"], error=value.get("error"))))
    return 0 if value["passed"] else 1


if __name__ == "__main__": raise SystemExit(main())
