#!/usr/bin/env python3
"""Small protocol/refusal controls, never an actual large solver qualification."""
import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value)
    return value


gate = load("final_solver_fixture", ROOT / "experiments/ddconf/final_solver_gate.py")
plan_fixture = load("final_plan_fixture", ROOT / "verify/check-large-final-audit-plan.py")


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(value, indent=2, allow_nan=False) + "\n").encode())
    return gate.fp(path)


def reviewed_request(project, p=128, method="ras", phase="linear"):
    request = gate.template(p, method, phase, project)
    request.update(python=sys.executable, campaign="small-protocol-only", hardware_sdk=str(project / "sdk-absent"),
                   submission_dir=str(project / "runs/submission-absent"), resource_review_basis="synthetic protocol control, not a reviewed actual resource budget")
    request["resources"]["memory_mib_per_rank"] = 3072
    request["deadlines"].update(prepare=600, hardware_child=120, hardware_postprocess=60 if p == 128 else 90,
        hardware_wrapper=330 if p == 128 else 360, solver_child=900, public_cli=1000, postprocess=300, native=1800)
    return request


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(); assert not args.output.exists()
    checks = []
    def check(name, value):
        if not value: raise AssertionError(name)
        checks.append({"name": name, "passed": True})
    def reject(name, function, text=None):
        try: function()
        except (ValueError, OSError, KeyError, TypeError) as error:
            check(name, text is None or text in str(error))
        else: raise AssertionError("Unexpected acceptance: " + name)
    def changed(value, mutate):
        result = copy.deepcopy(value); mutate(result); return result

    with tempfile.TemporaryDirectory(prefix="ddconf-final-solver-protocol-") as name:
        tmp = Path(name).resolve(); project = tmp / "project"; (project / "runs").mkdir(parents=True)
        request = reviewed_request(project)
        check("external capacity helper is exact separately pinned source, not an old finalizer relabel", gate.fp(gate.cap.__file__)["sha256"] == gate.CAPACITY_HELPER_SHA and
              gate.CAPACITY_SHA in gate.CAPACITY_FINALIZERS and gate.CAPACITY_HELPER_SHA not in gate.CAPACITY_FINALIZERS)
        check("old failed capacity source is not registered", "bac28b64a889adb67ee5be7cc0248ec65f6852c98004c6e8b07219ab559d8985" not in gate.CAPACITY_FINALIZERS)
        reject("template has no executable budgets", lambda: gate.validate_request(gate.template(128, "ras", "linear", project)))
        for p in (128, 256):
            for method in ("ras", "hand", "centerline"):
                for phase in ("linear", "transient"):
                    value = reviewed_request(project, p, method, phase); gate.validate_request(value)
                    command = gate.public_command(value, {"path": str(tmp / "manifest-absent.json")}, "run")
                    opts = gate.audit.option_map(command[command.index("--timeout") + 2:])
                    check("draft-command-%d-%s-%s-never-executed" % (p, method, phase),
                          command.count("run") == 1 and command[command.index("--phase") + 1] == phase and
                          command[command.index("--profile") + 1] == "controlled" and command[command.index("--ranks") + 1] == str(p) and
                          (opts.get("-ts_max_steps") == "3") == (phase == "transient"))
        for name, mutation in [
            ("unknown request key", lambda d: d.update(fallback=True)),
            ("different numerical source", lambda d: d["cohort"].update(numerical_source_sha256="0" * 64)),
            ("P256 single-node layout", lambda d: d.update(ranks=256)),
            ("boolean rank", lambda d: d.update(ranks=True)),
            ("boolean ppn", lambda d: d["resources"].update(ranks_per_node=True)),
            ("zero memory", lambda d: d["resources"].update(memory_mib_per_rank=0)),
            ("unknown resource override", lambda d: d["resources"].update(gpu=1)),
            ("unbounded native deadline", lambda d: d["deadlines"].update(native=0)),
            ("outer truncates unchanged inner budgets", lambda d: d["deadlines"].update(native=100)),
            ("changed hardware wait/launch contract", lambda d: d["deadlines"].update(hardware_child=121)),
            ("unreviewed resource rationale", lambda d: d.update(resource_review_basis="UNREVIEWED")),
            ("relaxed KSP option", lambda d: d.update(extra_argv=["-ksp_rtol", ".5"])),
            ("large J export option", lambda d: d.update(extra_argv=["-bench_frozen_export_prefix", "large"])),
            ("nondeclared profile", lambda d: d.update(profile_name="diagnostic_tight_ts")),
            ("weight zero", lambda d: d.update(coarse_weight=0)),
            ("changed cycle", lambda d: d.update(composition="additive")),
            ("RAS mesh capacity masquerades as solver", lambda d: d.update(phase="mesh")),
            ("unrelated method in run identity", lambda d: d.update(run_id="linear-p128-hand-001", plan_id="linear-p128-hand-001")),
            ("linear cannot inherit transient prerequisite", lambda d: d.update(linear_prerequisite_id="linear-p128-ras-001")),
            ("unknown prerequisite key", lambda d: d["files"].update(old_consumer=True)),
        ]: reject(name, lambda mutation=mutation: gate.validate_request(changed(request, mutation)))

        # No real admission exists here. Assert rejection before build, SDK,
        # payload hash, public CLI, or any subprocess. Failed preparation stays.
        early = gate.read(ROOT / "verify/fixtures/capacity-small-cache-union-admission.json")
        early["verification"].update(reader_ranks=[128], expected_reader_ranks=[128])
        generation = {"schema_version": 1, "kind": "ns_exo_mesh_cache_generation", "passed": True}
        for label, record in [("missing", {"path": str(tmp / "absent.json"), "bytes": 1, "sha256": "0" * 64}),
                              ("early128", write(tmp / "early128.json", early)),
                              ("generation", write(tmp / "generation.json", generation))]:
            value = copy.deepcopy(request); value["files"]["admission"] = record
            path = tmp / (label + "-request.json"); write(path, value)
            out = project / "runs" / (label + "-refused")
            with mock.patch.object(gate.cap, "invoke", side_effect=AssertionError("No process allowed")), \
                 mock.patch.object(gate.cap, "verify_build", side_effect=AssertionError("No binary/payload scan allowed")), \
                 mock.patch.object(gate, "load_owner", side_effect=AssertionError("No SDK import needed")):
                result = gate.prepare(SimpleNamespace(request=path, output=out))
            check(label + " final prerequisite preserved refusal before every process", result["passed"] is False and result["commands"] == [] and
                  (out / "preparation-failed.json").is_file() and not (out / "preparation.json").exists() and not (out / "native-preview.json").exists())

        # Isolated synthetic capacity metadata exercises the narrow early-[128]
        # compatibility rule. It is NOT finalization, a capacity result or PDE.
        native = write(tmp / "fixture-terminal.json", {"synthetic": True})
        source, cache = {"bytes": 1, "sha256": "1" * 64}, {"bytes": 2, "sha256": "2" * 64}
        prep = {"cohort": gate.cap.COHORT, "request": {"ranks": 128, "project": str(project), "profile_name": "controlled"}, "controller": gate.fp(gate.cap.__file__),
                "actual_source_cache_identities": {"source_exodus": source, "cache": cache}, "admission_scope": "fixture earlier [128] only"}
        prep_fp = write(tmp / "fixture-capacity-preparation.json", prep)
        final = {"kind": "ns_exo_mesh_capacity_final", "passed": True, "capacity_gate_passed": True, "linear_success": None, "transient_success": None,
                 "preparation": prep_fp, "native_terminal": native, "actual_capacity": {"complete_hwm": {"max_rank_hwm_bytes": 1024}}}
        final_path = tmp / "fixture-capacity-final.json"
        def capacity_call(value=final, req=request, data=None):
            record = write(final_path, value); candidate = copy.deepcopy(req); candidate["files"]["capacity_final"] = record
            # This source is NOT an actual capacity finalizer. Substitute it
            # only inside this small synthetic protocol fixture; the real
            # legacy registry above must keep its reviewed immutable 31ef pin.
            with mock.patch.dict(gate.CAPACITY_FINALIZERS, {prep["controller"]["sha256"]: "synthetic-metadata-only"}):
                return gate.capacity_prerequisite(candidate, data or {"source_exodus": source, "cache": cache})
        check("same bytes early capacity is metadata compatible without claiming actual capacity", capacity_call()[3]["admission_scope"].endswith("only"))
        reject("failed capacity row cannot unlock solver", lambda: capacity_call(changed(final, lambda d: d.update(passed=False))))
        reject("construction cannot claim linear success", lambda: capacity_call(changed(final, lambda d: d.update(linear_success=True))))
        reject("other P capacity does not unlock solver", lambda: capacity_call(req=reviewed_request(project, 256)))
        reject("changed cache identity does not unlock solver", lambda: capacity_call(data={"source_exodus": source, "cache": {**cache, "sha256": "3" * 64}}))
        reject("capacity HWM lower bound cannot be ignored", lambda: capacity_call(changed(final, lambda d: d["actual_capacity"]["complete_hwm"].update(max_rank_hwm_bytes=4 * 1024**3))))

        # Compose the existing real validators on SMALL synthetic metadata,
        # with all fixture pins explicitly substituted. No process/PDE exists.
        create, family, admission_path, _, source_path, cache_path = plan_fixture.fixture(tmp / "full-small-metadata", external_mode=True, sdk004=True)
        declared = gate.read(create.declaration); declared["status"] = "declared_not_submitted"
        write(create.declaration, declared)  # Synthetic active declaration, never the real pending one.
        manifest = gate.read(create.manifest); base = gate.read(family.parent.parent.parent / "experiments/ddconf/manifest-large-v4.json")
        manifest["title"] = base.get("title", "ns-exo experiment") + " / admitted cache"
        create.manifest_sha256 = write(create.manifest, manifest)["sha256"]
        plan = plan_fixture.tool.create_plan(create); plan_fp = write(tmp / "synthetic-materialized-plan.json", plan)
        value = reviewed_request(family.parent.parent.parent); value["campaign"] = family.name
        value["files"].update(admission=gate.fp(admission_path), manifest=gate.fp(create.manifest), final_plan=plan_fp,
            profile=plan["runtime_contract"]["profile"], profile_review=plan["runtime_contract"]["loader_review"], expected_cpu_class=plan["runtime_contract"]["expected_cpu_class"])
        cohort = {key: plan["expected_cohort"][key] for key in gate.cap.COHORT}
        forbidden = {source_path.resolve(), cache_path.resolve()}; original_fp = gate.cap.fp
        def bounded_no_payload(path, *argv, **kwargs):
            assert Path(path).resolve() not in forbidden, "Controller scanned a source/cache payload"
            return original_fp(path, *argv, **kwargs)
        with mock.patch.object(gate.cap, "COHORT", cohort), mock.patch.object(gate, "CLASS_SHA", value["files"]["expected_cpu_class"]["sha256"]), \
             mock.patch.object(gate.cap, "PROFILE_SHA", value["files"]["profile"]["sha256"]), mock.patch.object(gate.cap, "REVIEW_SHA", value["files"]["profile_review"]["sha256"]), \
             mock.patch.object(gate, "fp", side_effect=bounded_no_payload), mock.patch.object(gate.cap, "fp", side_effect=bounded_no_payload):
            proof = gate.metadata(value)
            check("composed small final metadata validates without controller payload scan or solver", proof[2]["id"] == "linear-p128-ras-001")
            for label, mutation in [("other campaign", lambda d: d.update(campaign="another-campaign")),
                                    ("wrong final manifest pin", lambda d: d["files"]["manifest"].update(sha256="0" * 64))]:
                reject(label, lambda mutation=mutation: gate.metadata(changed(value, mutation)))
            changed_plan = copy.deepcopy(plan); changed_plan["runs"] = changed_plan["runs"][:1]
            one = copy.deepcopy(value); one["files"]["final_plan"] = write(tmp / "omitted-eleven-rows.json", changed_plan)
            reject("cannot hide eleven missing or failed planned rows", lambda: gate.metadata(one), "complete twelve")

        # These entry-level failure cases cannot publish canonical runtime proof.
        absent = project / "no-preparation.json"
        output = project / "runs/finalize-refused.json"
        result = gate.finalize(SimpleNamespace(preparation=absent, native_terminal=tmp / "none", native_terminal_sha256="0" * 64, output=output))
        check("missing preparation leaves final failed and performance false", result["passed"] is False and result["performance_qualified"] is False)

        # Mock only the unavailable external evidence and process boundary.
        # The real orchestration runs, but no successful preparation, MPI,
        # solver result, native resource proof or qualification is fabricated.
        allocation = tmp / "actual-allocation-fixture.txt"; allocation.write_bytes(b"fixture-host 128 128\n")
        for number, mode in enumerate(("linear-prerequisite-failed", "probe-command-failed", "raw-probe-rejected")):
            root = project / "runs" / ("stage-refusal-%d" % number); root.mkdir()
            req = reviewed_request(project, phase="transient" if number == 0 else "linear")
            req["files"]["profile"] = {"path": str(tmp / "never-sourced-profile.sh"), "sha256": gate.cap.PROFILE_SHA}
            req["submission_dir"] = str(root / "submission"); (root / "submission").mkdir()
            prep_path = root / "preparation.json"; prep_ref = write(prep_path, {"fixture_only": True})
            plan = {"request": req, "controller": gate.fp(gate.__file__), "hardware_command": ["never-executed-probe"],
                    "public_command": ["never-executed-public-solver"]}
            submission = {"job_id": "fixture-own-job", "requested_command": gate.bootstrap(req, prep_ref, plan["controller"]),
                          "requested_ranks": 128, "requested_nodes": 1, "resource_kind": "core", "reserved_cores_per_rank": 1,
                          "exclusive": True, "memory_mb_per_rank": 3072, "timeout_seconds": 1800}
            write(root / "submission/submission.json", submission)
            step = {"passed": number == 2, "owned_cleanup": {"passed": True}, "exit_code": 0 if number == 2 else 1}
            with mock.patch.dict(os.environ, {"CCS_JOB_ID": "fixture-own-job", "CCS_ALLOC_FILE": str(allocation)}), \
                 mock.patch.object(gate, "validate_preparation", return_value=(prep_ref, plan)), \
                 mock.patch.object(gate, "load_owner", return_value=(object, [])), \
                 mock.patch.object(gate.final_plan, "gate_transient", return_value={"passed": False}), \
                 mock.patch.object(gate.cap, "invoke", return_value=step) as invoked, \
                 mock.patch.object(gate, "probe_replay", side_effect=ValueError("raw witness missing, generic passed is insufficient")):
                result = gate.execute_stage(SimpleNamespace(preparation=prep_path, preparation_sha256=prep_ref["sha256"]))
            check(mode + " launches no main", result["passed"] is False and
                  invoked.call_count == (0 if number == 0 else 1) and not (root / "execution/numerical-audit.json").exists())

        # Candidate failure must not poison the canonical predeclared proof.
        final_root = project / "runs/finalize-candidate-refusals"; final_root.mkdir()
        request = reviewed_request(project); request["files"]["final_plan"] = write(final_root / "plan.json", {"runtime_contract": {}, "expected_cohort": {}})
        request["files"]["profile"] = {"path": str(tmp / "never-sourced-profile.sh"), "sha256": gate.cap.PROFILE_SHA}
        prep_ref = write(final_root / "preparation.json", {"fixture_only": True})
        canonical = final_root / "canonical-not-published/runtime-execution.json"
        main = final_root / "public"; main.mkdir()
        launch = write(main / "launch-evidence.json", {"fixture_only": True})
        ref = write(final_root / "generic-fixture.json", {"fixture_only": True})
        plan = {"request": request, "runtime_execution_path": str(canonical), "public_directory": str(main),
                "hardware_command": ["never-executed-probe"], "public_command": ["never-executed-solver"]}
        stage = {"passed": True, "owned_cleanup": {"passed": True}, "log": ref,
                 "command": [request["python"], str(Path(gate.__file__).resolve()), "_execute", "--preparation", prep_ref["path"], "--preparation-sha256", prep_ref["sha256"]]}
        write(final_root / "execution/solver-execution.json", {"passed": True, "preparation": prep_ref,
            "commands": [{"passed": True, "owned_cleanup": {"passed": True}, "command": gate.cap.profiled(command, request["files"]["profile"]), "log": ref}
                         for command in (plan["hardware_command"], plan["public_command"])],
            "owned_controller_stage": stage, "native_job_id": "fixture-job", "public_proofs": {"fixture-only": ref},
            "allocation": {"snapshot": gate.fp(allocation), "observed_source": gate.fp(allocation)},
            "main_launch": launch, "probe_proof": {"result": ref, "config": ref, "launch": ref}, "submission": ref, "profile_closure": ref})
        for number, qualified in enumerate((False, True)):
            with mock.patch.object(gate, "validate_preparation", return_value=(prep_ref, plan)), \
                 mock.patch.object(gate.runtime, "audit_runtime", return_value={"passed": qualified, "performance_qualified": qualified}) as runtime_called, \
                 mock.patch.object(gate.audit, "audit_run", return_value={"passed": False, "classification": "fixture-numerical-rejection"}) as numerical_called:
                result = gate.finalize(SimpleNamespace(preparation=Path(prep_ref["path"]), native_terminal=Path(ref["path"]),
                    native_terminal_sha256=ref["sha256"], output=final_root / ("refused-%d.json" % number)))
            check(("raw runtime" if not qualified else "numerical") + " candidate rejection retains false gate and no canonical publication",
                  result["passed"] is False and result["performance_qualified"] is False and not canonical.exists() and
                  runtime_called.call_count == 1 and numerical_called.call_count == int(qualified))
    report = {"schema_version": 1, "kind": "ns_exo_final_solver_controller_protocol_checks", "passed": True,
              "scope": "small protocol/refusal and composed metadata fixtures only", "checks": checks,
              "new_scheduler_queries": 0, "new_scheduler_submissions": 0, "new_MPI_launches": 0, "large_payload_scans": 0,
              "actual_preparation_passed": False, "actual_capacity_passed": False, "actual_large_solver_passed": False,
              "sources": [gate.fp(gate.__file__), gate.fp(gate.cap.__file__)]}
    args.output.parent.mkdir(parents=True, exist_ok=True); gate.save(args.output, report)
    print(json.dumps({"passed": True, "checks": len(checks), "actual_large_solver_passed": False}))


if __name__ == "__main__": main()
