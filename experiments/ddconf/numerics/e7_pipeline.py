#!/usr/bin/env python3
"""Fifteen public frozen solves, rotated RAS/3D/1D composition pilot.

No submission, numerical modification, fallback, retuning or performance gate.
"""
import argparse
import datetime
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import rc_six_ts_bootstrap as io
import wk_rc_production_pair as candidate
from large_runtime_audit import loader_path

require, read, fp, pin, save = io.require, io.read, io.fp, io.pin, io.save
LIMITS = dict(child_seconds=120, public_seconds=150, controller_seconds=3000,
              native_seconds=3600, audit_seconds=180, preparation_seconds=600)
CONFIGURATIONS = (("ras", "ras", "multiplicative"),
                  ("hand-add", "coarse-on", "additive"),
                  ("hand-mul", "coarse-on", "multiplicative"),
                  ("cl-add", "centerline", "additive"),
                  ("cl-mul", "centerline", "multiplicative"))
AXES = frozenset(("-bench_composition", "-mesh_coarse", "-mesh_coarse_repart",
                  "-centerline", "-centerline_full_pressure", "-bench_coarse_weight",
                  "-bench_frozen_export_prefix", "-options_view_file", "-log_view"))
SDK_FILES = ("numerics/e7_pipeline.py", "numerics/rc_six_ts_bootstrap.py",
             "numerics/wk_rc_production_pair.py", "numerics/large_runtime_audit.py",
             "numerics/large_external_native_audit.py", "runtime_probe_processes.py",
             "runtime_probe_common.py")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def order():
    result = []
    for repeat, offset in enumerate((0, 2, 4), 1):
        for position, config in enumerate(CONFIGURATIONS[offset:] + CONFIGURATIONS[:offset], 1):
            label, method, composition = config
            result.append(dict(repeat=repeat, position=position, label=label,
                               method=method, composition=composition,
                               run_id="rep%d-%s" % (repeat, label)))
    return result


def command(project, campaign, row, python, action):
    return [python, "-B", str(project / "experiments/ddconf/run.py"), "--root", str(project),
            "--manifest", "experiments/ddconf/manifest.json", action, "--experiment", "E7",
            "--case", "y30", "--method", row["method"], "--phase", "linear",
            "--profile", "controlled_rc_graph", "--composition", row["composition"],
            "--coarse-weight", "1", "--platform", "szcs", "--ranks", "4", "--threads", "1",
            "--role", "formal", "--campaign", campaign, "--run-id", row["run_id"],
            "--timeout", str(LIMITS["child_seconds"]), "--frozen-export"]


def shared_options(options):
    return {key: value for key, value in options.items() if key not in AXES}


def unique_pins(records):
    result = {}
    for record in records:
        actual = pin(record)
        require(actual["path"] not in result or result[actual["path"]] == actual, "Conflicting input fingerprints")
        result[actual["path"]] = actual
    return list(result.values())


def validate_plan(plan):
    require(plan.get("kind") == "ns_exo_e7_public_pipeline_preparation" and plan.get("passed") is True
            and plan.get("limits") == LIMITS and plan.get("expected_cohort") == candidate.candidate_tuple(), "Wrong E7 plan/cohort")
    require(len(plan["rows"]) == 15 and [{key: row[key] for key in order()[0]} for row in plan["rows"]] == order(), "Wrong E7 order")
    require(plan.get("performance_qualified") is False and plan.get("new_MPI") == plan.get("new_native_submissions") == 0,
            "Preparation cannot assert execution or performance qualification")
    root = Path(plan["project"])
    for row in plan["rows"]:
        require(row["argv"] == command(root, plan["campaign"], row, plan["python"], "run"), "Public command differs from fixed E7 policy")
        require(Path(row["output"]) == root / "runs/ddconf" / plan["campaign"] / row["run_id"], "Public output differs from fixed E7 policy")


def prepare(args):
    started = time.monotonic()
    root, output = args.project.resolve(), args.output.absolute()
    io.fresh_output(output, root)
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,80}", args.campaign), "Fresh explicit campaign required")
    entry, state, built = candidate.application(root)
    require(fp(args.profile)["sha256"] == candidate.PROFILE, "Fixed NEON profile required")
    review_fp = fp(args.loader_review)
    require(review_fp["sha256"] == "ce459175af2188d482bb737bb3fe1eb7d7ca0494b9f9b033b82e4bfcf439c780", "Candidate v4 loader-review003 required")
    review = read(args.loader_review)
    require(review["passed"] is True, "Loader review not passed")
    libraries = {}
    for record in candidate.field_fingerprints(review):
        if "/HPCKit/" in record["path"] and ".so" in Path(record["path"]).name:
            actual = pin(record)
            libraries[Path(record["path"]).name] = dict(actual, resolved_path=actual["path"])
    require(set(libraries) == io.KML, "Exactly seven actual NEON libraries required")
    output.mkdir(parents=True)
    cap = load("e7_profile_wrapper", root / "experiments/ddconf/mesh_capacity_gate.py")
    owner = load("e7_preparation_owner", HERE.parent / "runtime_probe_processes.py")
    pins = [fp(HERE.parent / name) for name in SDK_FILES]
    pins += [fp(root / "ns_fem"), fp(root / "build/ddconf-build.json"), fp(args.profile), review_fp]
    pins += [fp(root / row["path"]) for row in built["source_files"]["files"]]
    # Execution/read-only comparison sources, distinct from the frozen FEM.
    pins += [fp(root / name) for name in ("experiments/ddconf/run.py", "experiments/ddconf/manifest.json",
              "experiments/ddconf/numerics/compare_frozen.py", "experiments/ddconf/numerics/compare_dofs.py")]
    pins += list(libraries.values())
    prepared = []
    for row in order():
        path = output / (row["run_id"] + "-preview.json")
        argv = command(root, args.campaign, row, args.python, "dry-run")
        remaining = LIMITS["preparation_seconds"] - (time.monotonic() - started)
        require(remaining > 0, "Preparation deadline exhausted")
        result = io.invoke(owner.OwnedProcesses, cap.profiled(argv, fp(args.profile)), root, path,
                           min(45, remaining), started + LIMITS["preparation_seconds"])
        save(output / (row["run_id"] + "-preview-execution.json"), result)
        require(result["passed"], "Public preview failed: " + row["run_id"])
        preview_path = Path(result["stdout"]["path"])
        preview = read(preview_path)
        require(preview["source"] == state and preview["experiment_id"] == "E7" and preview["role"] == "formal"
                and preview["phase"] == "linear" and preview["method"] == row["method"]
                and preview["composition"] == row["composition"] and preview["profile"] == "controlled_rc_graph"
                and preview["frozen_export_requested"] is True, "Wrong public preview")
        require(not Path(preview["output"]).exists(), "Original public output already exists")
        pins += [dict(record, path=str(root / record["path"])) for record in preview["inputs"]]
        prepared.append(dict(row, argv=command(root, args.campaign, row, args.python, "run"),
                             output=preview["output"], preview=fp(preview_path), preview_execution=fp(output / (row["run_id"] + "-preview-execution.json"))))
    value = dict(schema_version=1, kind="ns_exo_e7_public_pipeline_preparation", passed=True,
                 project=str(root), source=state, expected_cohort=candidate.candidate_tuple(),
                 python=args.python, campaign=args.campaign, profile=fp(args.profile), loader_review=review_fp,
                 seven_libraries=libraries, actual_libpetsc=built["dependencies"]["actual_libpetsc"],
                 limits=LIMITS, rows=prepared, pins=unique_pins(pins), controller=fp(__file__),
                 preparation_seconds=time.monotonic() - started, new_MPI=0, new_native_submissions=0,
                 performance_qualified=False, scope="15 fresh public frozen solves; composition pipeline comparison only",
                 limitations=["Multiplicative performs an additional local application; this does not isolate coarse-space effect.",
                              "No SDK004 same-allocation hardware/performance qualification is issued."])
    validate_plan(value)
    save(output / "preparation.json", value)
    return value


def libraries(plan, root, output, label, owner, deadline):
    result = io.invoke(owner.OwnedProcesses, ["/usr/bin/ldd", str(root / "ns_fem")], root,
                       output / (label + "-ldd"), 30, deadline)
    require(result["passed"], "Actual compute ldd failed")
    parsed = {}
    for line in Path(result["stdout"]["path"]).read_text().splitlines():
        match = re.match(r"\s*(\S+)\s+=>\s+(/\S+)\s+\(", line)
        if match:
            require(match[1] not in parsed, "Duplicate actual ldd library")
            parsed[match[1]] = match[2]
    expected = dict(plan["seven_libraries"])
    petsc = [name for name in parsed if name.startswith("libpetsc.so")]
    require(len(petsc) == 1, "Ambiguous actual PETSc")
    expected[petsc[0]] = plan["actual_libpetsc"]
    require({name for name, path in parsed.items() if "/kml/gcc/" in path} == io.KML, "Wrong compute seven-library set")
    actual = {}
    for name, record in expected.items():
        require(name in parsed and loader_path(parsed[name]) == loader_path(record["path"]), "Compute loader path differs: " + name)
        observed = fp(parsed[name])
        require(io.same(observed, record) and observed["path"] == record.get("resolved_path", record["path"]), "Compute real library identity differs: " + name)
        actual[name] = dict(observed, observed_ldd_path=parsed[name])
    return dict(libraries=actual, ldd_execution=result)


def check_rows(plan, root, results, public_module):
    validate_plan(plan)
    require(len(results) == 15, "Partial execution: missing rows remain unexecuted")
    comparator = load("e7_frozen_comparator", root / "experiments/ddconf/numerics/compare_frozen.py")
    reference, summary, compared = None, [], 0
    for row, execution in zip(plan["rows"], results):
        record = dict(row, execution=execution, passed=False)
        directory = Path(row["output"])
        try:
            require(execution["passed"], "Public process failed or not executed")
            result, metadata = read(directory / "result.json"), read(directory / "run.json")
            preview = read(row["preview"]["path"])
            require(metadata["argv"] == preview["argv"] and metadata["inputs"] == preview["inputs"]
                    and metadata["command"] == preview["command"], "Reviewed public command/input changed")
            require(metadata["experiment_id"] == "E7" and metadata["case"] == "y30" and metadata["phase"] == "linear"
                    and metadata["method"] == row["method"] and metadata["composition"] == row["composition"]
                    and metadata["role"] == "formal" and metadata["profile"] == "controlled_rc_graph", "Wrong E7 workload")
            require(metadata["source"] == metadata["source_after"] == plan["source"]
                    and metadata["executable"]["sha256"] == candidate.ACTUAL_BUILD["binary_sha256"]
                    and metadata["build"]["sha256"] == candidate.ACTUAL_BUILD["build_receipt_sha256"], "Source/build closure failed")
            for key in ("source_unchanged", "input_unchanged", "cache_proofs_unchanged", "executable_unchanged"):
                require(result["evidence_acceptance"][key] is True, "Public identity closure failed: " + key)
            require(result["evidence_acceptance"]["runtime_dependencies"]["passed"] is True, "Public runtime dependencies failed")
            launch = public_module.launch_evidence(directory, 4)
            require(launch["passed"] and len(launch["evidence"]["hosts"]) == 1
                    and launch["evidence"]["scheduler"]["job_id"] == str(os.environ["CCS_JOB_ID"])
                    and launch["evidence"]["transport_environment_check"]["passed"], "Actual single-allocation launch failed")
            require(all(r["transport_environment"]["values"]["UCX_TLS"] == "tcp,sm,self" for r in launch["evidence"]["rank_records"]), "Actual TCP environment differs")
            system = comparator.load_system(directory)
            expected_composition = "none" if row["method"] == "ras" else row["composition"]
            linear = result["records"]["linear"]
            require(len(linear) == 1 and linear[0]["composition"] == expected_composition, "Actual composition differs")
            exports = list(directory.glob("frozen-*.bin"))
            require(len(exports) == 11 and max(p.stat().st_size for p in exports) <= 32 * 1024**2, "Incomplete/oversized frozen exports")
            require(comparator.residual(system, system["solution"])["passed"], "Independent original true residual failed")
            if reference is None:
                reference = system
                record["system_comparison"] = dict(passed=True, scope="First accepted physical reference")
            else:
                require(shared_options(system["options"]) == shared_options(reference["options"]), "Undeclared solver or physics difference")
                graph = candidate.complete_stored_graph(reference["matrix"], system["matrix"])
                physical = comparator.compare(reference, system, 1.e-11, 1.e-12)
                require(physical["passed"], "Independent J/RHS or four own/cross true residuals failed")
                record["system_comparison"] = dict(stored_graph=graph, physical=physical, passed=True)
                compared += 1
            records = result["records"]
            require(all(len(records.get(key, [])) == 1 for key in ("ready", "system", "frozen")), "Missing complete setup/assembly/frozen timing windows")
            record.update(passed=True, launch=fp(directory / "launch-evidence.json"), hosts=launch["evidence"]["hosts"],
                          true_residual=comparator.residual(system, system["solution"]), files=system["files"],
                          linear=linear[0], ready=records.get("ready", []), system=records.get("system", []),
                          frozen=records.get("frozen", []), transfer=records.get("transfer", []), memory=records.get("memory", []),
                          public_process_seconds=result.get("execution", {}).get("wall_seconds"))
        except (ValueError, KeyError, OSError, TypeError) as error:
            record["error"] = type(error).__name__ + ": " + str(error)
            for name in ("run.json", "result.json", "solve.log", "launch-evidence.json"):
                path = directory / name
                if path.is_file():
                    record.setdefault("retained_partial", []).append(fp(path))
        summary.append(record)
    require(len(summary) == 15, "Do not report unexecuted rows as completed")
    return dict(kind="ns_exo_e7_pipeline_physical_check", passed=all(r["passed"] for r in summary),
                rows=summary, completed_rows=sum(bool(r["passed"]) for r in summary), compared_pairs=compared,
                performance_qualified=False, scope="Full stored CSR/J/RHS plus original own/cross true targets for accepted solves",
                timing_note="ready/setup, system assembly and complete frozen solve are distinct source windows; linear monitor is nested in frozen and must not be added to it.")


def run(args):
    started = time.monotonic()
    require(fp(args.preparation)["sha256"] == args.preparation_sha256, "Preparation fingerprint changed")
    plan, output = read(args.preparation), args.output.absolute()
    root = Path(plan["project"])
    validate_plan(plan)
    io.fresh_output(output, root)
    allocation = Path(os.environ.get("CCS_ALLOC_FILE", "/missing"))
    require(allocation.is_file() and allocation.stat().st_size < 1024**2 and os.environ.get("CCS_JOB_ID"), "Actual allocation required")
    submission = read(args.submission)
    require(str(submission.get("job_id")) == os.environ["CCS_JOB_ID"] and submission.get("status") == "submitted"
            and all(submission.get(key) == expected for key, expected in {
                "requested_ranks": 4, "requested_nodes": 1, "ranks_per_node": 4,
                "reserved_cores_per_rank": 1, "memory_mb_per_rank": 2048,
                "exclusive": True, "timeout_seconds": LIMITS["native_seconds"]}.items()), "Actual submission/job resources differ")
    require(os.environ.get("NS_EXO_PLATFORM_ENV") == plan["profile"]["path"] and os.environ.get("UCX_TLS") == "tcp,sm,self"
            and all(os.environ.get(key) == "1" for key in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")), "Actual profile/threads/TCP differ")
    before = candidate.application(root)[1]
    require(before == plan["source"], "Wrong candidate source")
    output.mkdir(parents=True)
    owner = load("e7_runtime_owner", HERE.parent / "runtime_probe_processes.py")
    deadline = started + LIMITS["controller_seconds"]
    value = dict(kind="ns_exo_e7_public_pipeline_execution", passed=False, preparation=fp(args.preparation),
                 native_job_id=os.environ["CCS_JOB_ID"], host=socket.gethostname(), parent_affinity=sorted(os.sched_getaffinity(0)),
                 submission=fp(args.submission),
                 source_before=before, limits=LIMITS, commands=[], performance_qualified=False,
                 scope="Fifteen rotated small public frozen solves in one allocation; pipeline diagnostic timings")
    previous = signal.getsignal(signal.SIGALRM)
    def alarm(_n, _f):
        signal.setitimer(signal.ITIMER_REAL, 0)
        raise TimeoutError("E7 finite total controller3000s")
    signal.signal(signal.SIGALRM, alarm)
    signal.setitimer(signal.ITIMER_REAL, max(.001, deadline-time.monotonic()))
    try:
        value["pins_before"] = [pin(record) for record in plan["pins"]]
        value["libraries_before"] = libraries(plan, root, output, "before", owner, deadline)
        (output / "allocation.txt").write_bytes(allocation.read_bytes())
        cpu = Path("/proc/cpuinfo").read_bytes()
        require(len(cpu) <= 4 * 1024**2, "Bounded CPU observation exceeded")
        (output / "cpuinfo.txt").write_bytes(cpu)
        for row in plan["rows"]:
            require(time.monotonic() < deadline, "No new child after the original total deadline")
            result = io.invoke(owner.OwnedProcesses, row["argv"], root, output / row["run_id"], LIMITS["public_seconds"], deadline)
            value["commands"].append(result)
            save(output / (row["run_id"] + "-execution.json"), result)
        entry, _, _ = candidate.application(root)
        # Independent auditing gets its own finite child, preserving outer cleanup.
        audit = [sys.executable, "-B", str(Path(__file__).resolve()), "check", "--preparation", str(args.preparation), "--execution", str(output / "commands.json"), "--output", str(output / "physical-check.json")]
        save(output / "commands.json", value["commands"])
        value["audit_execution"] = io.invoke(owner.OwnedProcesses, audit, root, output / "audit", LIMITS["audit_seconds"], deadline)
        physical_path = output / "physical-check.json"
        check = read(physical_path) if physical_path.is_file() else {"passed": False}
        if physical_path.is_file():
            value["physical_check"] = fp(physical_path)
        value["libraries_after"] = libraries(plan, root, output, "after", owner, deadline)
        require(value["libraries_before"]["libraries"] == value["libraries_after"]["libraries"], "Compute libraries changed")
        value["pins_after"] = [pin(record) for record in plan["pins"]]
        value["source_after"] = candidate.application(root)[1]
        require(value["source_after"] == before and time.monotonic() < deadline, "Source changed or total deadline exceeded")
        value["passed"] = value["audit_execution"]["passed"] and check["passed"] and all(r["passed"] for r in value["commands"])
        if not value["passed"]:
            value["error"] = "One or more original public solves or the independent physical check failed; original rows retained"
    except BaseException as error:
        value["error"] = type(error).__name__ + ": " + str(error)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        value["wall_seconds"] = time.monotonic() - started
        value["not_executed"] = [row["run_id"] for row in plan["rows"][len(value["commands"]):]]
        value["finished_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        save(output / "result.json", value)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--project", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--campaign", required=True)
    p.add_argument("--profile", type=Path, required=True)
    p.add_argument("--loader-review", type=Path, required=True)
    p.add_argument("--python", default="/usr/bin/python3.9")
    p = sub.add_parser("run")
    p.add_argument("--preparation", type=Path, required=True)
    p.add_argument("--preparation-sha256", required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--submission", type=Path, required=True)
    p = sub.add_parser("check")
    p.add_argument("--preparation", type=Path, required=True)
    p.add_argument("--execution", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "prepare":
        value = prepare(args)
    elif args.action == "run":
        value = run(args)
    else:
        plan = read(args.preparation)
        root = Path(plan["project"])
        entry = candidate.application(root)[0]
        value = check_rows(plan, root, read(args.execution), entry)
        save(args.output, value)
    print(json.dumps(dict(passed=value["passed"], scope=value.get("scope"), error=value.get("error"))))
    return 0 if value["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
