#!/usr/bin/env python3
"""Replay real small evidence, then test clearly synthetic failure artifacts."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("large_audit", ROOT / "experiments/ddconf/numerics/large_run_audit.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def save(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--real-linear", type=Path, required=True)
    parser.add_argument("--real-mesh", type=Path, required=True)
    parser.add_argument("--archive-index", type=Path, action="append", default=[])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    resolver = audit.Resolver(args.archive_index)
    real_linear, real_mesh = audit.audit_run(args.real_linear, resolver), audit.audit_run(args.real_mesh, resolver)
    assert real_linear["passed"], real_linear["errors"]
    assert real_mesh["passed"] and real_mesh["levels"]["linear_passed"] is None
    assert real_linear["levels"]["three_step_transient_passed"] is None
    overflow_checks, overflow_errors = audit.check_linear([{"solve": "1", "iterations": "1", "reason": "CONVERGED_RTOL", "rhs_norm": "1e308", "true_residual": "1", "true_relative": "1e-308", "target": "inf", "passed": "1", "wall_s": "1"}],
                                                         {"-ksp_rtol": "1e308", "-ksp_atol": "1e-6", "-ksp_max_it": "600"})
    assert overflow_errors and overflow_checks[0]["independent_target"] is None
    results = []
    with tempfile.TemporaryDirectory(prefix="ddconf-large-audit-fixtures-") as temporary:
        base = Path(temporary)
        def fixture(name):
            directory = base / name
            directory.mkdir()
            for filename in ("run.json", "result.json", "solve.log", "options.txt", "launch-evidence.json"):
                shutil.copyfile(args.real_linear / filename, directory / filename)
            return directory

        def change_linear(directory, function):
            result = audit.read(directory / "result.json")
            row = copy.deepcopy(result["records"]["linear"][0])
            function(row)
            result["records"]["linear"] = [row]
            lines = (directory / "solve.log").read_text().splitlines()
            lines = [("BENCH linear " + " ".join(key + "=" + value for key, value in row.items())) if line.startswith("BENCH linear ") else line for line in lines]
            (directory / "solve.log").write_text("\n".join(lines) + "\n")
            save(directory / "result.json", result)

        def rejected(name, mutation, contains):
            directory = fixture(name)
            mutation(directory)
            row = audit.audit_run(directory, resolver)
            assert not row["passed"] and any(contains in message for message in row["errors"]), row
            results.append({"fixture": name, "rejected": True, "classification": row["classification"]})

        def bad_norm(row):
            norm = 10 * float(row["target"])
            row["true_residual"], row["true_relative"] = str(norm), str(norm / float(row["rhs_norm"]))
        rejected("forged-passed-residual", lambda path: change_linear(path, bad_norm), "original target")
        def fake_target(row):
            bad_norm(row)
            row["target"] = "1"
        rejected("forged-displayed-target", lambda path: change_linear(path, fake_target), "displayed target")
        rejected("iteration-cap-reason", lambda path: change_linear(path, lambda row: row.update(reason="CONVERGED_ITS")), "KSP reason")
        rejected("invented-convergence-reason", lambda path: change_linear(path, lambda row: row.update(reason="CONVERGED_FAKE")), "KSP reason")
        rejected("nan-residual", lambda path: change_linear(path, lambda row: row.update(true_residual="nan", true_relative="nan")), "nonfinite")
        rejected("nan-estimated-residual", lambda path: change_linear(path, lambda row: row.update(estimated_residual="nan")), "estimated residual")
        def remove_linear(path):
            result = audit.read(path / "result.json")
            result["records"]["linear"] = []
            save(path / "result.json", result)
            (path / "solve.log").write_text("\n".join(line for line in (path / "solve.log").read_text().splitlines() if not line.startswith("BENCH linear ")) + "\n")
        rejected("missing-linear-solve", remove_linear, "missing independently")
        def stale_result(path):
            result = audit.read(path / "result.json")
            result["records"]["linear"][0]["true_residual"] = "1"
            save(path / "result.json", result)
        rejected("raw-log-disagrees-with-json", stale_result, "raw BENCH/result")
        def timeout(path):
            result = audit.read(path / "result.json")
            result.update(passed=False)
            result["execution"].update(exit_code=124, error="TimeoutExpired: fixture")
            save(path / "result.json", result)
        rejected("deadline-not-math-failure", timeout, "process did not complete")
        timeout_row = audit.audit_run(base / "deadline-not-math-failure", resolver)
        assert timeout_row["classification"] == "runtime_deadline"
        warning = fixture("successful-with-benign-ucx-warning")
        with (warning / "solve.log").open("a") as stream:
            stream.write("UCX warning: optional retry timeout setting ignored; communication completed\n")
        warning_row = audit.audit_run(warning, resolver)
        assert warning_row["passed"] and warning_row["classification"] == "passed"
        def dynamic_ew(path):
            meta, result, launch = (audit.read(path / filename) for filename in ("run.json", "result.json", "launch-evidence.json"))
            meta["argv"].append("-snes_ksp_ew")
            meta["command"].append("-snes_ksp_ew")
            launch["command"].append("-snes_ksp_ew")
            result["evidence_acceptance"]["launch"]["evidence"] = launch
            for filename, value in (("run.json", meta), ("result.json", result), ("launch-evidence.json", launch)):
                save(path / filename, value)
            with (path / "options.txt").open("a") as stream:
                stream.write("-snes_ksp_ew # (source: command line)\n")
        rejected("unmeasured-dynamic-ksp-tolerance", dynamic_ew, "dynamic KSP tolerances")
        def wrong_admission(path):
            meta = audit.read(path / "run.json")
            name = meta["mesh_inputs"]["cache_admission"]["path"]
            next(row for row in meta["inputs"] if row["path"] == name)["sha256"] = "0" * 64
            save(path / "run.json", meta)
        rejected("stale-final-admission", wrong_admission, "fingerprint differs")
        def changed_system(path, key, value):
            result = audit.read(path / "result.json")
            row = result["records"]["system"][0]
            row[key] = value
            lines = [("BENCH system " + " ".join(key + "=" + value for key, value in row.items())) if line.startswith("BENCH system ") else line for line in (path / "solve.log").read_text().splitlines()]
            (path / "solve.log").write_text("\n".join(lines) + "\n")
            save(path / "result.json", result)
        rejected("wrong-frozen-halfstep", lambda path: changed_system(path, "t", "0.001"), "startup t/shift")
        rejected("wrong-frozen-shift", lambda path: changed_system(path, "shift", "1000"), "startup t/shift")
        rejected("ras-claimed-coarse-composition", lambda path: change_linear(path, lambda row: row.update(composition="multiplicative")), "active composition")
        def relaxed_actual_target(path):
            meta, result, launch = (audit.read(path / filename) for filename in ("run.json", "result.json", "launch-evidence.json"))
            for argv in (meta["argv"], meta["command"], launch["command"]):
                argv.extend(["-ksp_rtol", "1"])
            result["evidence_acceptance"]["launch"]["evidence"] = launch
            for filename, value in (("run.json", meta), ("result.json", result), ("launch-evidence.json", launch)):
                save(path / filename, value)
            with (path / "options.txt").open("a") as stream:
                stream.write("-ksp_rtol 1 # (source: command line)\n")
            def loosen(row):
                bad_norm(row)
                row["target"] = row["rhs_norm"]
            change_linear(path, loosen)
        rejected("relaxed-actual-argv-cannot-replace-profile-target", relaxed_actual_target, "frozen profile -ksp_rtol")

        def transient_fixture(name, **changes):
            path = fixture(name)
            meta, result, launch = (audit.read(path / filename) for filename in ("run.json", "result.json", "launch-evidence.json"))
            old = meta["argv"]
            new = list(old)
            new[new.index("-bench_phase") + 1] = "transient"
            new[new.index("-ts_max_steps") + 1] = "3"
            export = new.index("-bench_frozen_export_prefix")
            del new[export:export + 2]
            meta.update(phase="transient", argv=new, frozen_export_requested=False, role="synthetic_validation_fixture")
            meta["command"] = meta["command"][:5] + new
            launch["command"] = launch["command"][:-len(old)] + new
            result.update(scope="solver_transient", role="synthetic_validation_fixture")
            result["evidence_acceptance"]["launch"]["evidence"] = launch
            final = {"reason": "CONVERGED_ITS", "accepted": "3", "rejected": "0", "newton_iterations": "1", "linear_iterations": "23", "time": "0.003", "solution_norm": "1", "wall_s": "1"}
            snes_lines = changes.pop("_snes_lines", ["Nonlinear solve converged due to CONVERGED_FNORM_RELATIVE iterations 1"] + ["Nonlinear solve converged due to CONVERGED_FNORM_ABS iterations 0"] * 3)
            final.update(changes)
            result["records"].update(system=[], frozen=[], transient=[final])
            lines = [line for line in (path / "solve.log").read_text().splitlines() if not line.startswith(("BENCH system ", "BENCH frozen "))]
            lines.append("BENCH transient " + " ".join(key + "=" + value for key, value in final.items()))
            lines.extend(snes_lines)
            (path / "solve.log").write_text("\n".join(lines) + "\n")
            lines = []
            for line in (path / "options.txt").read_text().splitlines():
                if line.startswith("-bench_frozen_export_prefix "):
                    continue
                if line.startswith("-bench_phase "):
                    line = "-bench_phase transient # (source: command line)"
                if line.startswith("-ts_max_steps "):
                    line = "-ts_max_steps 3 # (source: command line)"
                lines.append(line)
            (path / "options.txt").write_text("\n".join(lines) + "\n")
            for filename, value in (("run.json", meta), ("result.json", result), ("launch-evidence.json", launch)):
                save(path / filename, value)
            return audit.audit_run(path, resolver)
        good = transient_fixture("synthetic-protocol-positive")
        assert good["passed"], good["errors"]
        assert good["snes_checks"]["passed"] and len(good["snes_checks"]["reason_lines"]) == 4
        for name, changes in (("two-steps", {"accepted": "2"}), ("one-rejection", {"rejected": "1"}),
                              ("wrong-endpoint", {"time": "0.0015"}), ("nan-solution", {"solution_norm": "nan"}),
                              ("failed-ts", {"reason": "DIVERGED_NONLINEAR_SOLVE"})):
            checked = transient_fixture(name, **changes)
            assert not checked["passed"] and checked["levels"]["three_step_transient_passed"] is False
            results.append({"fixture": name, "rejected": True, "classification": checked["classification"]})
        normal = ["Nonlinear solve converged due to CONVERGED_FNORM_RELATIVE iterations 1"] + ["Nonlinear solve converged due to CONVERGED_FNORM_ABS iterations 0"] * 3
        for name, changes in (("missing-all-snes-reasons", {"_snes_lines": []}),
                              ("missing-zero-iteration-startup-reason", {"_snes_lines": normal[:-1]}),
                              ("masked-negative-snes-reason", {"_snes_lines": normal + ["Nonlinear solve did not converge due to DIVERGED_LINE_SEARCH iterations 0"]}),
                              ("snes-iteration-limit-not-norm-convergence", {"_snes_lines": [line.replace("CONVERGED_FNORM_RELATIVE", "CONVERGED_ITS") for line in normal]}),
                              ("snes-user-convergence-unmeasured", {"_snes_lines": [line.replace("CONVERGED_FNORM_RELATIVE", "CONVERGED_USER") for line in normal]}),
                              ("malformed-snes-reason", {"_snes_lines": normal + ["Nonlinear solve converged due to CONVERGED_FNORM_ABS iterations unknown"]}),
                              ("snes-newton-counter-disagrees", {"newton_iterations": "2"}),
                              ("outer-ksp-counter-disagrees", {"linear_iterations": "24"})):
            checked = transient_fixture(name, **changes)
            assert not checked["passed"] and checked["snes_checks"]["passed"] is False
            results.append({"fixture": name, "rejected": True, "classification": checked["classification"]})

    # Synthetic comparison rows exercise declared layouts, not actual P128/P256 runs.
    a, b = copy.deepcopy(real_linear), copy.deepcopy(real_linear)
    a["runtime"].update(actual_ranks=128, actual_hosts_count=1, ranks_per_host_shape=[128], fingerprint_sha256="1" * 64)
    b["runtime"].update(actual_ranks=256, actual_hosts_count=2, ranks_per_host_shape=[128, 128], fingerprint_sha256="2" * 64)
    b["mesh"]["fine_layout"] = "different-partition"
    b["system"]["jacobian_probe_norm"] = "999"
    a["timing"]["complete_phase_seconds"], b["timing"]["complete_phase_seconds"] = 2., 1.
    layouts = {128: [128], 256: [128, 128]}
    declared = audit.compare_runs(a, b, layouts)
    assert declared["strict_same_coarse_work_time_ratio"] == 2 and not declared["timing_repeat_pooling_allowed"]
    assert not audit.compare_runs(a, b)["policy_level_scaling_eligible"]
    cl_a, cl_b = copy.deepcopy(a), copy.deepcopy(b)
    for row in (cl_a, cl_b):
        row["method"] = "centerline"
        row["configuration"]["method"] = "centerline"
        row["coarse_workload"] = {"cells": 1, "dofs": 10, "geometry": {"status": "unknown_generated_geometry", "identity": None}}
    cl = audit.compare_runs(cl_a, cl_b, layouts)
    assert cl["policy_level_observed_time_ratio"] == 2 and cl["strict_same_coarse_work_time_ratio"] is None
    cl_b["coarse_workload"]["dofs"] = 11
    assert audit.compare_runs(cl_a, cl_b, layouts)["policy_level_observed_time_ratio"] == 2
    b["passed"] = False
    assert audit.compare_runs(a, b, layouts)["policy_level_observed_time_ratio"] is None
    b["passed"] = True
    b["runtime"]["transport_sha256"] = "changed"
    assert audit.compare_runs(a, b, layouts)["policy_level_observed_time_ratio"] is None
    report = {"schema_version": 1, "kind": "ns_exo_large_run_audit_fixture_check", "passed": True,
              "scope": "real small evidence replay plus explicitly synthetic counterexamples; no large-run success",
              "real_runs": [{"path": row["path"], "passed": row["passed"], "phase": row["phase"]} for row in (real_linear, real_mesh)],
              "negative_controls": results, "benign_warning_preserves_success": True,
              "synthetic_three_step_protocol_positive": True, "declared_layout_and_policy_vs_strict_coarse_checks": True}
    if args.output:
        save(args.output, report)
    print("PASS real small construction/linear replay; %d synthetic failures, strict three-step endpoint, layout design, coarse unknowns and no failed-time speedup" % len(results))


if __name__ == "__main__":
    main()
