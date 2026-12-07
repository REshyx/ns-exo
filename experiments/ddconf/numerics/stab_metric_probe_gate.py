#!/usr/bin/env python3
"""Build/preview/run the bounded metric callback gate; never submit a job."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import mesh_stream_campaign as managed
import run as entry


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value)
    return value


audit = module("metric_gate_audit", HERE / "large_run_audit.py")
LEGACY = "551559f4c0081bad3c69f0ac9b3a7b8e1dd6aade"
LEGACY_FILE = "9761085c96fca198570cab585da2eef75d57bf53fe558f8c2adf0962c84551a8"
PHASES = {"pair-forward", "other-DM-reverse-copy-disc", "other-DM-no-boundary-copy", "first-DM-after-other-destroy", "cube-overlap", "stretched-cube-overlap-reverse"}


def require(value, message):
    if not value:
        raise ValueError(message)


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, indent=2, allow_nan=False); stream.write("\n")


def guard(root):
    state = entry.git_state(root)
    require(state.get("clean") is True, "A clean separate application SDK is required")
    built = entry.build_receipt(root, root / "ns_fem", True)
    return state, built


def build(args):
    root, out = args.project.resolve(), args.output.resolve()
    require(root in out.parents and out.relative_to(root).parts[0] == "build" and not out.exists(), "Use a fresh SDK build directory")
    state, built = guard(root)
    out.mkdir(parents=True)
    legacy = out / "legacy-551559f.cxx"
    raw = subprocess.check_output(["git", "show", LEGACY + ":src/fem/ns_exo_overlap_test.cxx"], cwd=root)
    legacy.write_bytes(raw)
    require(entry.digest(legacy) == LEGACY_FILE, "Frozen legacy application source differs")
    commands, binaries, dependencies, logs = [], {}, {}, []
    for name in ("new", "legacy"):
        binary = out / ("metric-probe-" + name)
        cmd = ["make", "-f", "verify/stab-metric-probe.mk", "PROBE_BINARY=" + str(binary)]
        if name == "legacy":
            cmd += ["PROBE_APP_SOURCE=" + str(legacy), "PROBE_LEGACY=1"]
        cmd.append(str(binary)); commands.append(cmd)
        log = out / (name + "-build.log")
        with log.open("x") as stream:
            code = subprocess.run(cmd, cwd=root, stdout=stream, stderr=subprocess.STDOUT, check=False).returncode
        require(code == 0 and binary.is_file(), "Probe compile failed; retain " + str(log))
        binaries[name] = audit.fingerprint(binary)
        dependencies[name] = entry.dependency_evidence(binary, root)
        require(dependencies[name]["ldd"]["returncode"] == 0 and audit.same_file(dependencies[name]["actual_libpetsc"], built["receipt"]["dependencies"]["actual_libpetsc"]), "Actual probe PETSc differs from application build")
        logs.append(audit.fingerprint(log))
    require(entry.git_state(root) == state and entry.build_receipt(root, root / "ns_fem", True)["sha256"] == built["sha256"], "Build changed application source/binary/receipt")
    receipt = {"schema_version": 1, "kind": "ns_exo_stabilization_probe_build", "passed": True,
               "scope": "clean compilation and loader identity only; no actual callback or PDE success",
               "source": state, "application_build": {"path": str(root / built["path"]), "sha256": built["sha256"], "bytes": (root / built["path"]).stat().st_size},
               "numerical_source_sha256": built["receipt"]["source_files"]["sha256"], "application_binary": audit.fingerprint(root / "ns_fem"),
               "legacy_source": audit.fingerprint(legacy), "binaries": binaries, "dependencies": dependencies, "commands": commands, "logs": logs,
               "sources": [audit.fingerprint(root / name) for name in ("src/fem/ns_exo_overlap_test.cxx", "verify/stab-metric-probe.cxx", "verify/stab-metric-probe.mk")],
               "controller": audit.fingerprint(Path(__file__))}
    save(out / "build.json", receipt)
    return receipt


def prepare(args):
    root, out = args.project.resolve(), args.output.resolve()
    require(root in out.parents and not out.exists(), "Use a fresh ignored in-SDK preparation directory")
    require(args.platform_env.is_file(), "The actual platform environment file is required")
    state, built = guard(root)
    require(state["commit"] == args.expected_source and built["receipt"]["source_files"]["sha256"] == args.expected_numerics and
            built["receipt"]["executable"]["sha256"] == args.expected_binary, "Explicit reviewed app/source/numerics/binary pins differ")
    receipt = audit.read(args.probe_build)
    require(receipt.get("passed") is True and receipt.get("kind") == "ns_exo_stabilization_probe_build" and receipt["source"] == state and
            receipt["application_build"]["sha256"] == built["sha256"] and receipt["numerical_source_sha256"] == args.expected_numerics and
            receipt["legacy_source"]["sha256"] == LEGACY_FILE, "Probe compilation receipt differs from this application")
    captures = receipt["sources"] + list(receipt["binaries"].values()) + [receipt["legacy_source"], receipt["application_build"], receipt["application_binary"]]
    require(all(audit.same_file(row, audit.fingerprint(Path(row["path"]))) for row in captures), "Compiled source/binary inputs changed")
    cases = [("positive-p1", 1, "new", [], "positive"), ("positive-p2", 2, "new", [], "positive"), ("positive-p4", 4, "new", [], "positive"),
             ("legacy-equal-volume", 1, "legacy", [], "legacy_counterexample"),
             ("existing-aux", 1, "new", ["-metric_probe_existing_aux"], "api_existing"),
             ("replaced-aux", 1, "new", ["-metric_probe_replace_aux"], "api_replaced"),
             ("unsupported-degree", 1, "new", ["-metric_probe_degree", "2"], "api_degree")]
    if args.mode == "fatal":
        cases = [("missing-aux-fatal", 1, "new", ["-metric_probe_skip_aux"], "fatal_missing")]
    run_out = root / "runs/ddconf-stab-metric-probe" / args.run_id
    require(not run_out.exists() and args.run_id and re.fullmatch(r"[A-Za-z0-9_.-]+", args.run_id), "Fresh bounded run id required")
    rows = []
    for name, ranks, binary, flags, expected in cases:
        rows.append({"id": name, "ranks": ranks, "expected": expected, "timeout_seconds": 90,
                     "directory": str(run_out / name), "binary": receipt["binaries"][binary],
                     "command": ["bash", str(root / "experiments/ddconf/platforms/launch.sh"), "szcs", str(ranks), receipt["binaries"][binary]["path"], "-skip_petscrc", *flags]})
    result = {"schema_version": 1, "kind": "ns_exo_stabilization_probe_plan", "passed": True, "mode": args.mode,
              "scope": "small real-PETSc cell metric helper gate, not nine production weak-form callbacks, BC coverage, PDE or performance proof",
              "project": str(root), "source": state, "numerical_source_sha256": args.expected_numerics, "application_binary_sha256": args.expected_binary,
              "probe_build": audit.fingerprint(args.probe_build), "inputs": captures, "controller": audit.fingerprint(Path(__file__)),
              "imports": [audit.fingerprint(Path(module.__file__)) for module in (managed, entry, audit)],
              "environment": {"NS_EXO_PLATFORM_ENV": str(args.platform_env.resolve()), "DDCONF_THREADS": "1", "OMP_NUM_THREADS": "1", "DDCONF_EXPECT_NODES": "1", "UCX_TLS": "tcp,sm,self"},
              "required_allocation": {"ranks": 1 if args.mode == "fatal" else 4, "nodes": 1, "memory_mb_per_rank": 2048, "exclusive": True,
                                      "timeout_seconds": 180 if args.mode == "fatal" else 900}, "output": str(run_out), "rows": rows}
    out.mkdir(parents=True)
    save(out / "plan.json", result)
    return result


def verify_row(row, code, error, text, launch, build):
    issues = []
    runtime = audit.runtime_identity(launch)
    expected_lib = build["dependencies"]["new"]["actual_libpetsc"]
    if (runtime.get("status") != "known" or runtime.get("actual_ranks") != row["ranks"] or runtime.get("ranks_per_host_shape") != [row["ranks"]] or
            not audit.same_file(launch.get("dependency", {}).get("actual_libpetsc"), expected_lib) or
            any(record.get("executable") != row["binary"]["path"] or record["transport_environment"]["values"].get("UCX_TLS") != "tcp,sm,self" for record in launch.get("rank_records", []))):
        issues.append("actual rank/binary/runtime/library evidence differs")
    if error:
        issues.append(error)
    records = []
    for line in text.splitlines():
        if line.startswith("STAB_METRIC_PROBE phase="):
            records.append(dict(token.split("=", 1) for token in line.split()[1:] if "=" in token))
    if row["expected"] in ("positive", "legacy_counterexample"):
        if len(records) != 6 or {r["phase"] for r in records} != PHASES:
            issues.append("missing complete actual metric callback phases")
        for record in records:
            e = audit.finite(record.get("max_error"))
            cube = "cube" in record["phase"]
            if e is None or e < 0 or audit.integer(record.get("owned_cells")) != (6 if cube else 2) or audit.integer(record.get("callbacks")) is None or int(record["callbacks"]) <= 0:
                issues.append("invalid callback geometry/error observations")
            seen = [audit.integer(token) for token in record.get("seen", "").split(",")]
            if (len(seen) != 6 or any(value is None or value < 0 for value in seen) or
                    sum(value or 0 for value in seen) != audit.integer(record.get("callbacks")) or
                    any((value or 0) < 1 for value in seen[:6 if cube else 2]) or (not cube and any(seen[2:])) or
                    audit.integer(record.get("primary_dofs")) != 24 or audit.integer(record.get("ranks")) != row["ranks"] or
                    audit.integer(record.get("legacy")) != (1 if row["expected"] == "legacy_counterexample" else 0)):
                issues.append("actual per-shape callback/primary-DOF/legacy/rank counters differ")
            if row["expected"] == "positive" and (e is None or e > 1.e-12):
                issues.append("per-cell metric differs from independent analytic reference")
            if row["ranks"] == 4 and not cube and int(record.get("empty_ranks", "0")) < 2:
                issues.append("empty-rank case was not exercised")
            if row["ranks"] > 1 and cube and int(record.get("ghost_cells", "0")) < 1:
                issues.append("ghost-cell case was not exercised")
        if row["expected"] == "positive":
            if code != 0 or "STAB_METRIC_PROBE passed=1 legacy=0 failures=0" not in text or launch.get("passed") is not True:
                issues.append("positive probe did not finish normally")
        elif not code or "STAB_METRIC_PROBE passed=0 legacy=1" not in text or not any((audit.finite(r.get("max_error")) or 0) > 1.e-6 for r in records):
            issues.append("legacy expected metric counterexample was not independently observed")
    else:
        markers = {"api_existing": ("Stabilization metric cannot overwrite an existing auxiliary field", "case=existing-aux"),
                   "api_replaced": ("Stabilization auxiliary field was replaced after setup", "case=replaced-aux"),
                   "api_degree": ("The cellwise stabilization metric is defined for P1 velocity", "case=unsupported-degree"),
                   "fatal_missing": ("Cellwise stabilization requires its P0 tensor auxiliary field",)}
        expected = markers[row["expected"]]
        if not code or not all(marker in text for marker in expected) or "STAB_METRIC_PROBE passed=1" in text:
            issues.append("nonzero startup/runtime error is not the declared exact negative control")
        if row["expected"].startswith("api_") and not re.search(r"STAB_METRIC_PROBE api_exit=[1-9][0-9]* legacy=0", text):
            issues.append("API rejection did not return through graceful Finalize path")
        if row["expected"] == "fatal_missing" and not re.search(r"\bMPI_?ABORT\b", text, re.I):
            issues.append("the declared fatal callback did not report MPI_Abort")
    return {"passed": not issues, "errors": issues, "runtime": runtime, "metric_callback_records": records,
            "scope": row["expected"], "native_terminal_confirmation_required": row["expected"] == "fatal_missing"}


def run(args):
    plan = audit.read(args.plan); root = Path(plan["project"]); out = Path(plan["output"])
    require(plan.get("kind") == "ns_exo_stabilization_probe_plan" and not out.exists(), "A fresh actual probe output is required")
    require(os.environ.get("CCS_JOB_ID") and os.environ.get("CCS_ALLOC_FILE"), "Run only inside the reviewed real Donau allocation")
    require(entry.git_state(root) == plan["source"], "Source changed since preparation")
    require(all(audit.same_file(row, audit.fingerprint(Path(row["path"]))) for row in plan["inputs"] + [plan["controller"], plan["probe_build"]] + plan["imports"]), "Prepared source/binary/import identity changed")
    build = audit.read(plan["probe_build"]["path"]); out.mkdir(parents=True)
    receipt = {"schema_version": 1, "kind": "ns_exo_stabilization_probe_gate", "passed": False, "mode": plan["mode"], "plan": audit.fingerprint(args.plan),
               "scope": plan["scope"], "rows": [], "controller": audit.fingerprint(Path(__file__)), "native_terminal_required": True}
    save(out / "started.json", receipt)
    for row in plan["rows"]:
        child = Path(row["directory"]); child.mkdir(parents=True); (child / "launch").mkdir()
        save(child / "command.json", row)
        env = dict(os.environ, **plan["environment"], DDCONF_RUN_DIR=str(child / "launch"))
        started, error = time.monotonic(), None
        with (child / "solve.log").open("x") as log:
            process = subprocess.Popen(row["command"], cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            owned = managed.OwnedProcesses(process.pid)
            try:
                while process.poll() is None:
                    owned.snapshot()
                    if time.monotonic() - started > row["timeout_seconds"]:
                        error = "child_deadline"; break
                    time.sleep(.2)
            finally:
                owned.snapshot()
                if error or process.poll() is None or owned.running():
                    cleanup = owned.stop(process)
                else:
                    cleanup = {"passed": not owned.errors, "remaining_running": [], "tracking_errors": owned.errors, "known": list(owned.known.values())}
        if not cleanup["passed"]:
            error = error or "owned_process_cleanup_failed"
        launch_path = child / "launch/launch-evidence.json"
        launch = audit.read(launch_path) if launch_path.is_file() else {}
        result = verify_row(row, process.returncode, error, (child / "solve.log").read_text(errors="replace"), launch, build)
        result.update(id=row["id"], exit_code=process.returncode, error=error, wall_seconds=time.monotonic() - started, process_cleanup=cleanup,
                      command=row["command"], log=audit.fingerprint(child / "solve.log"), launch=audit.fingerprint(launch_path) if launch_path.is_file() else None)
        receipt["rows"].append(result); save(child / "result.json", result)
        print(json.dumps({"id": row["id"], "passed": result["passed"], "exit_code": process.returncode}), flush=True)
    receipt["inputs_unchanged"] = all(audit.same_file(row, audit.fingerprint(Path(row["path"]))) for row in plan["inputs"])
    receipt["source_unchanged"] = entry.git_state(root) == plan["source"]
    receipt["passed"] = receipt["inputs_unchanged"] and receipt["source_unchanged"] and all(row["passed"] for row in receipt["rows"])
    save(out / "result.json", receipt)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    compile_ = sub.add_parser("build"); compile_.add_argument("--project", type=Path, required=True); compile_.add_argument("--output", type=Path, required=True)
    prep = sub.add_parser("prepare"); prep.add_argument("--project", type=Path, required=True); prep.add_argument("--output", type=Path, required=True)
    prep.add_argument("--probe-build", type=Path, required=True); prep.add_argument("--run-id", required=True); prep.add_argument("--mode", choices=("main", "fatal"), required=True)
    prep.add_argument("--expected-source", required=True); prep.add_argument("--expected-numerics", required=True); prep.add_argument("--expected-binary", required=True)
    prep.add_argument("--platform-env", type=Path, required=True)
    execute = sub.add_parser("run"); execute.add_argument("--plan", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = build(args) if args.action == "build" else prepare(args) if args.action == "prepare" else run(args)
        print(json.dumps({"passed": result["passed"], "mode": result.get("mode"), "scope": result["scope"]}), flush=True)
        if args.action == "run" and result["mode"] == "fatal":
            return next((row["exit_code"] for row in result["rows"] if row["exit_code"] and row["exit_code"] > 0), 1)
        return 0 if result["passed"] else 1
    except (entry.Invalid, OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        print("metric-probe-gate: " + type(error).__name__ + ": " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
