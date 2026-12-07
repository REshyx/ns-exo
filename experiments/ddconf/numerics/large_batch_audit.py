#!/usr/bin/env python3
"""Read a declared run matrix; retain missing/failed runs and compare like scopes.

No solver/scheduler call, large matrix export or large-input rehash. The plan is
an expected execution list, never evidence that any requested run took place.
"""
import argparse
import datetime
import importlib.util
import itertools
import json
from pathlib import Path

spec = importlib.util.spec_from_file_location("large_audit", Path(__file__).with_name("large_run_audit.py"))
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)
runtime_spec = importlib.util.spec_from_file_location("large_runtime_audit", Path(__file__).with_name("large_runtime_audit.py"))
hardware = importlib.util.module_from_spec(runtime_spec)
runtime_spec.loader.exec_module(hardware)

FILES = ("run.json", "result.json", "solve.log", "options.txt", "launch-evidence.json")
COMMON = {"source_commit", "numerical_source_sha256", "binary_sha256", "build_receipt_sha256", "manifest_sha256", "final_admission_sha256", "actual_libpetsc_sha256", "mesh_format"}
REQUIRED = {"case", "method", "phase", "profile", "role", "ranks"}


def require(value, message):
    if not value:
        raise ValueError(message)


def snapshot(directory):
    return [audit.fingerprint(directory / name) for name in FILES if (directory / name).is_file()]


def audit_plan(path, archive_indices=()):
    before = audit.fingerprint(path)
    plan = audit.read(path)
    require(plan.get("schema_version") == 1 and plan.get("kind") == "ns_exo_large_run_audit_plan", "Requires a versioned explicit run audit plan")
    expected = plan.get("expected_cohort", {})
    require(isinstance(expected, dict) and {"source_commit", "numerical_source_sha256", "binary_sha256"}.issubset(expected) and not set(expected) - COMMON,
            "Expected cohort must explicitly pin source/numerical-source/binary; unknown cohort keys are refused")
    for key, value in expected.items():
        if key == "source_commit":
            require(isinstance(value, str) and audit.re.fullmatch("[0-9a-f]{40}", value), "Invalid expected source commit")
        elif key == "mesh_format":
            require(value in {"exodus", "petsc_hdf5"}, "Invalid expected mesh format")
        else:
            require(isinstance(value, str) and audit.SHA.fullmatch(value), "Invalid expected cohort SHA: " + key)
    declarations = plan.get("scaling_layouts", [])
    require(isinstance(declarations, list) and all(isinstance(value, str) for value in declarations), "Scaling layouts must be explicit P:NxR strings")
    layouts = dict(audit.scaling_layout(value) for value in declarations)
    require(len(layouts) == len(declarations), "Duplicate P layout declaration")
    entries = plan.get("runs")
    require(isinstance(entries, list) and entries, "An explicit nonempty expected execution list is required")
    identifiers, directories = set(), set()
    for entry in entries:
        require(isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"], "Each planned run needs an id")
        directory, exp = Path(entry.get("directory", "")), entry.get("expected", {})
        require(directory.is_absolute() and isinstance(exp, dict) and REQUIRED.issubset(exp) and not set(exp) - REQUIRED - {"threads_per_rank"}, "Each run needs an absolute directory and complete expected case/method/phase/profile/role/ranks")
        require(all(isinstance(exp[key], str) and exp[key] for key in REQUIRED - {"ranks"}) and type(exp["ranks"]) is int and exp["ranks"] > 0, "Invalid expected run labels/ranks")
        require(exp["phase"] in {"mesh", "setup", "linear", "transient"} and exp["role"] in {"formal", "validation", "development"}, "Invalid planned scope/role")
        require(entry["id"] not in identifiers and str(directory) not in directories, "Duplicate planned id or directory")
        identifiers.add(entry["id"]); directories.add(str(directory))
        if exp["role"] == "formal":
            require(expected.get("mesh_format") == "petsc_hdf5" and "final_admission_sha256" in expected and exp["ranks"] in layouts,
                    "Formal large audit requires the pinned final cache admission and an explicit actual-layout design")
    require(type(plan.get("require_transfer_diagnostics", True)) is bool, "require_transfer_diagnostics must be boolean")
    resolver, rows, grouped, actual_executions = audit.Resolver(archive_indices), [], {}, {}
    runtime_contract = plan.get("runtime_contract")
    if runtime_contract is not None:
        hardware.validate_contract(runtime_contract, hardware.Evidence(audit, resolver))
        require(COMMON.issubset(expected), "Strict runtime plans require the complete source/build/manifest/admission/library cohort")
    for entry in entries:
        directory, exp = Path(entry["directory"]), entry["expected"]
        captured = snapshot(directory)
        row = audit.audit_run(directory, resolver)
        independent = row["passed"]
        errors = []
        observed = {key: row.get(key) for key in ("case", "method", "phase", "role")}
        observed.update(profile=row.get("configuration", {}).get("profile"), ranks=row.get("actual_launch", {}).get("ranks"),
                        threads_per_rank=row.get("requested", {}).get("threads_per_rank"))
        errors.extend("expected execution differs: " + key for key in exp if observed.get(key) != exp[key])
        identity = row.get("provenance", {}).get("identity") or {}
        identity = {**identity, "actual_libpetsc_sha256": identity.get("libraries", {}).get("actual_libpetsc", {}).get("sha256")}
        errors.extend("expected cohort differs or is missing: " + key for key in expected if identity.get(key) != expected[key])
        launch_sha = next((item["sha256"] for item in captured if Path(item["path"]).name == "launch-evidence.json"), None)
        if launch_sha in actual_executions:
            errors.append("actual launch evidence reuses another planned entry: " + actual_executions[launch_sha])
        elif launch_sha is not None:
            actual_executions[launch_sha] = entry["id"]
        if captured != snapshot(directory):
            errors.append("run evidence changed during the read-only audit")
        runtime = row.get("runtime", {})
        declared = layouts.get(exp["ranks"])
        if declared is not None and (runtime.get("status") != "known" or runtime.get("ranks_per_host_shape") != declared):
            errors.append("actual runtime shape is unknown or differs from the declared design")
        if (plan.get("require_transfer_diagnostics", True) and row.get("transfer_diagnostics", {}).get("complete") is not True):
            errors.append("required transfer/fallback evidence is missing or inconsistent")
        if exp["phase"] in {"linear", "transient"} and row.get("solver_observations", {}).get("source_inferred", {}).get("status") != "reviewed_source":
            errors.append("this auditor has no reviewed solver-default/startup contract for the actual source")
        row.update(plan_id=entry["id"], expected_execution=exp, independent_run_acceptance=independent,
                   execution_contract={"passed": not errors, "errors": errors, "observed": observed}, snapshot_before=captured)
        if errors:
            row["passed"] = False
            row["errors"].extend(errors)
            if independent:
                row["classification"] = "execution_or_diagnostic_contract_mismatch"
        if runtime_contract is not None:
            row["numerical_and_original_evidence_acceptance"] = row["passed"]
            try:
                main_launch = audit.read(directory / "launch-evidence.json")
            except (OSError, ValueError):
                main_launch = {}
            qualification = hardware.audit_runtime(audit, resolver, runtime_contract, entry.get("runtime_evidence", {}),
                                                   main_launch, row.get("recorded_run_directory") or entry["directory"], expected)
            row["runtime_contract"] = qualification
            row["timing_qualified"] = row["passed"] and qualification["performance_qualified"]
            if not qualification["passed"] or (runtime_contract["mode"] == "require_performance" and not row["timing_qualified"]):
                if row["passed"]:
                    row["classification"] = "runtime_hardware_or_library_contract_failure"
                row["passed"] = False
                row["errors"].extend(qualification["errors"] or ["Explicit performance qualification is incomplete"])
        rows.append(row)
        grouped.setdefault((exp["case"], exp["method"], exp["phase"], exp["profile"]), []).append(row)
    comparisons = [{"group": dict(zip(("case", "method", "phase", "profile"), key)), **audit.compare_runs(left, right, layouts)}
                   for key, group in grouped.items() for left, right in itertools.combinations(group, 2)]
    after = audit.fingerprint(path)
    return {"schema_version": 1, "kind": "ns_exo_large_run_batch_audit", "passed": before == after and all(row["passed"] for row in rows),
            "scope": "declared run snapshot, independent numerical/evidence acceptance and conservative like-scope comparisons",
            "observed_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "plan": before, "plan_unchanged": before == after,
            "auditor_sources": [audit.fingerprint(Path(__file__)), audit.fingerprint(Path(audit.__file__))] +
                               ([audit.fingerprint(Path(hardware.__file__)), audit.fingerprint(Path(hardware.external.__file__))] if runtime_contract is not None else []),
            "archive_indices": resolver.indices,
            "expected_cohort": expected, "scaling_layouts": {str(key): value for key, value in layouts.items()},
            **({"runtime_contract": runtime_contract,
                "runtime_coverage": {"independent_original_runs_accepted": sum(row.get("numerical_and_original_evidence_acceptance") is True for row in rows),
                                     "small_hardware_contracts_passed": sum(row["runtime_contract"]["passed"] is True for row in rows),
                                     "timing_qualified": sum(row["timing_qualified"] is True for row in rows)}} if runtime_contract is not None else {}),
            "coverage": {"planned": len(rows), "independently_accepted": sum(row["independent_run_acceptance"] for row in rows), "fully_accepted": sum(row["passed"] for row in rows)},
            "runs": rows, "comparisons": comparisons,
            "limitations": ["The plan declares expected work; it is never evidence of execution or completion.",
                            "Missing/incomplete/failed rows are retained. Snapshot rejection does not assert that a live scheduler job has terminated.",
                            "No MPI, solver/profile change, new large-file scan or big-J export is performed.",
                            "Source-inferred defaults and option intent do not substitute for actual runtime child-solver views."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True)
    parser.add_argument("--archive-index", type=Path, action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new audit path; never overwrite prior evidence")
    try:
        report = audit_plan(args.plan.resolve(), args.archive_index)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, argparse.ArgumentTypeError) as error:
        report = {"schema_version": 1, "kind": "ns_exo_large_run_batch_audit", "passed": False, "error": type(error).__name__ + ": " + str(error)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "passed": report["passed"], "coverage": report.get("coverage")}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
