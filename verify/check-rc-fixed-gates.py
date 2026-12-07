#!/usr/bin/env python3
"""Small synthetic RC policy/refusal controls; no application or MPI execution."""
import argparse
import copy
from contextlib import ExitStack, contextmanager
import importlib.util
import json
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


solver = load("rc_fixed_solver_fixture", ROOT / "experiments/ddconf/final_solver_gate.py")
cap, policy, plan = solver.cap, solver.cap.rc_policy, solver.final_plan
plan_fixture = load("rc_fixed_plan_fixture", ROOT / "verify/check-large-final-audit-plan.py")


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(value, indent=2, allow_nan=False) + "\n")
    return cap.fp(path)


@contextmanager
def synthetic_registry(value):
    # Test-only white-box substitution. No CLI/env/request can do this.
    with ExitStack() as stack:
        for module in {policy, plan.rc_policy}:
            stack.enter_context(mock.patch.object(module, "REGISTRATION", copy.deepcopy(value)))
        yield


def registration(directory, cohort=None):
    """Make explicitly synthetic small records, never a real qualification."""
    cohort = cohort or dict(source_commit="e" * 40, numerical_source_sha256="1" * 64,
        binary_sha256="2" * 64, actual_libpetsc_sha256=policy.PETSC_SHA, build_receipt_sha256="3" * 64)
    directory.mkdir(parents=True, exist_ok=True)
    common = directory / "common.py"
    with common.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write("def require(value, message):\n    if not value: raise ValueError(message)\n")
    helper = directory / "owner.py"
    with helper.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write("from runtime_probe_common import require\nclass OwnedProcesses: pass\n")
    source = write(directory / "source-contract.json", {"kind": "ns_exo_rc_reviewed_source_contract", "passed": True,
        "cohort": cohort, "profile_name": policy.PROFILE_NAME, "synthetic_only": True})
    contracts = {}
    for index, name in enumerate(policy.GATES):
        kind, scope = "synthetic-" + name, "small_metadata_fixture_only"
        result = write(directory / (name + ".json"), {"kind": kind, "scope": scope, "passed": True, "synthetic_only": True})
        job = str(9000000 + index)
        terminal = write(directory / (name + "-native.json"), {"data": {"successData": [
            {"jobId": job, "state": "SUCCEEDED", "exitCode": 0, "jobExitCode": 0}]}, "synthetic_only": True})
        contracts[name] = dict(result=result, kind=kind, scope=scope, native_terminal=terminal, native_job_id=job)
    value = dict(cohort=cohort, source_contract=source, gate_contracts=contracts,
                 capacity_finalizer_sha256="4" * 64, owned_processes_source=cap.fp(helper),
                 owned_processes_common=cap.fp(common),
                 owned_processes_regression=write(directory / "cleanup-check.json", {"passed": True, "synthetic_only": True}))
    bundle = dict(schema_version=1, kind="ns_exo_rc_candidate_qualification_bundle", passed=True,
        scope="fixed_registered_rc_candidate_small_qualification", policy_id=policy.POLICY_ID,
        cohort=cohort, qualified_profiles=[policy.PROFILE_NAME], source_contract=source, gate_contracts=contracts,
        **{key: value[key] for key in ("owned_processes_source", "owned_processes_common", "owned_processes_regression")})
    value["qualification_bundle"] = write(directory / "bundle.json", bundle)
    return value


def capacity_request(project, registered, p=128):
    value = cap.template(p, project, policy.POLICY_ID)["request_template"]
    value.update(cohort=copy.deepcopy(registered["cohort"]), campaign="rc-metadata-only-p%d" % p,
        cache=str(project / "unread-cache.h5"), submission_dir=str(project / "runs/submission-absent"), python=sys.executable)
    value["files"]["rc_qualification"] = copy.deepcopy(registered["qualification_bundle"])
    return value


def solver_request(project, registered, p=128, method="ras", phase="linear"):
    value = solver.template(p, method, phase, project, policy.POLICY_ID)
    value.update(cohort=copy.deepcopy(registered["cohort"]), campaign="rc-metadata-only", python=sys.executable,
        hardware_sdk=str(project / "unread-sdk"), resource_review_basis="synthetic finite-budget protocol control only")
    value["resources"]["memory_mib_per_rank"] = 3072
    value["deadlines"].update(prepare=1800, hardware_child=120, hardware_postprocess=60 if p == 128 else 90,
        hardware_wrapper=390, solver_child=7200, public_cli=8400, postprocess=120, native=9600)
    value["files"]["rc_qualification"] = copy.deepcopy(registered["qualification_bundle"])
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(); assert not args.output.exists()
    checks = []
    def check(name, condition):
        if not condition: raise AssertionError(name)
        checks.append({"name": name, "passed": True})
    def reject(name, function, token=None):
        try: function()
        except (ValueError, OSError, KeyError, TypeError) as error:
            check(name, token is None or token in str(error))
        else: raise AssertionError("Unexpected acceptance: " + name)
    def changed(value, action):
        result = copy.deepcopy(value); action(result); return result
    source_registry = copy.deepcopy(policy.REGISTRATION)
    with tempfile.TemporaryDirectory(prefix="rc-fixed-gates-") as temporary:
        tmp = Path(temporary).resolve(); project = tmp / "project"; (project / "runs").mkdir(parents=True)
        check("solver and plan import the same source registration", plan.rc_policy.REGISTRATION == source_registry)
        legacy_cap = cap.template(128, project)["request_template"]
        legacy_cap.update(campaign="legacy-metadata", cache=str(project / "unread.h5"), submission_dir=str(project / "runs/legacy-sub"), python=sys.executable)
        cap.validate_request(legacy_cap)
        check("legacy selector/cohort/profile do not require RC registration", policy.select(legacy_cap) is None and cap.profile_for(legacy_cap) == "controlled")
        for selector in ({"schema_version": 2}, {"schema_version": 1, "policy_id": policy.POLICY_ID},
                         {"schema_version": 2, "policy_id": "caller-defined"}, {"schema_version": True, "policy_id": policy.POLICY_ID}):
            reject("unknown or absent explicit schema selector " + str(selector), lambda selector=selector: policy.select(selector), "RC_POLICY_UNQUALIFIED")
        for kind in ("capacity", "solver"):
            value = (cap.template(128, project, policy.POLICY_ID)["request_template"] if kind == "capacity" else
                     solver.template(128, "ras", "linear", project, policy.POLICY_ID))
            check(kind + " template is explicitly unqualified", value["cohort"] is None and value["files"]["rc_qualification"] is None and
                value["profile_name"] == policy.PROFILE_NAME and not any(k in value["files"] for k in cap.QUAL_SHA))
            path = tmp / (kind + "-unknown-request.json"); write(path, value); out = project / "runs" / (kind + "-never-created")
            module = cap if kind == "capacity" else solver
            with synthetic_registry(None), mock.patch.object(cap, "invoke", side_effect=AssertionError("No process allowed")), \
                 mock.patch.object(cap, "verify_build", side_effect=AssertionError("No build/payload read allowed")):
                reject(kind + " None refuses before directory/process/payload", lambda: module.prepare(SimpleNamespace(request=path, output=out)), "RC_POLICY_UNQUALIFIED")
            check(kind + " unregistered preparation creates no output", not out.exists())
        path = tmp / "unknown-declaration.json"; write(path, {"schema_version": 2, "policy_id": policy.POLICY_ID})
        with synthetic_registry(None):
            reject("unregistered materializer refuses before other metadata", lambda: plan.create_plan(SimpleNamespace(declaration=path)), "RC_POLICY_UNQUALIFIED")
        reg = registration(tmp / "synthetic-proofs")
        for name, mutate in [
            ("missing generic", lambda d: d["gate_contracts"].pop("generic_lifecycle")),
            ("unreviewed library", lambda d: d["cohort"].update(actual_libpetsc_sha256="0" * 64)),
            ("unknown registry option", lambda d: d.update(allow_old_consumer=True)),
            ("boolean proof bytes", lambda d: d["source_contract"].update(bytes=True)),
            ("missing common pin", lambda d: d.pop("owned_processes_common")),
            ("missing helper regression", lambda d: d.pop("owned_processes_regression")),
            ("missing native job", lambda d: d["gate_contracts"]["six_ts"].pop("native_job_id")),
            ("non-digest finalizer", lambda d: d.update(capacity_finalizer_sha256="unreviewed")),
        ]:
            with synthetic_registry(changed(reg, mutate)):
                reject(name, policy.registered, "RC_POLICY_UNQUALIFIED")
        with synthetic_registry(reg):
            for p in (128, 256):
                value = capacity_request(project, reg, p); cap.validate_request(value)
                command = cap.command_for(project, tmp / "unread-manifest.json", value, "run")
                check("RC capacity P%d keeps mesh-only controls" % p, command[command.index("--profile") + 1] == policy.PROFILE_NAME and
                    command[command.index("--phase") + 1] == "mesh" and value["deadlines"] == cap.deadlines(p))
            request = capacity_request(project, reg)
            review = {"path": str(tmp / "candidate-loader.json"), "bytes": 9713, "sha256": "e" * 64}
            with mock.patch.object(cap.rc_policy, "CANDIDATE_LOADER_REVIEW", review):
                for ranks in (128, 256):
                    trial = capacity_request(project, reg, ranks)
                    argv = cap.hardware_command(trial, tmp / "hardware")
                    check("candidate loader review in SDK002 P%d" % ranks,
                          argv[argv.index("--loader-review") + 1] == review["path"] and
                          argv[argv.index("--loader-review-sha256") + 1] == review["sha256"])
                wrong = copy.deepcopy(trial)
                wrong["files"]["profile_review"] = legacy_cap["files"]["profile_review"]
                reject("baseline loader cannot authorize candidate build", lambda: cap.loader_review_sha(wrong), "candidate loader")
                wrong["files"]["profile_review"] = dict(review, path=str(tmp / "copy.json"))
                reject("candidate loader descriptor includes its actual path", lambda: cap.loader_review_sha(wrong), "candidate loader")
                check("legacy retains original loader review", cap.loader_review_sha(legacy_cap) == cap.REVIEW_SHA)
            def mesh_audit(cohort):
                identity = {k: cohort[k] for k in ("source_commit", "numerical_source_sha256", "binary_sha256", "build_receipt_sha256")}
                identity["libraries"] = {"actual_libpetsc": {"sha256": cohort["actual_libpetsc_sha256"]}}
                return {"passed": True, "runs": [{"passed": True, "phase": "mesh", "method": "ras",
                    "provenance": {"identity": identity}, "levels": {"construction_completed": True,
                    "linear_applicable": False, "linear_passed": None, "three_step_transient_passed": None}}]}
            meta = {"phase": "mesh", "method": "ras", "role": "formal", "experiment_id": "E5"}
            mesh_result = {"passed": True, "records": {"mesh": [{"fine_cells": 2, "fine_dofs": 5}],
                "ready": [{"setup_s": 0.1}], "memory": [{"stage": "complete", "available": "1",
                "min_rank_hwm_bytes": 80, "max_rank_hwm_bytes": 120, "sum_rank_hwm_bytes": 200}]}}
            for label, selected, cohort in (("registered", request, reg["cohort"]), ("legacy", legacy_cap, cap.COHORT)):
                metrics = cap.capacity_metrics(meta, mesh_result, mesh_audit(cohort), 2, selected)
                check(label + " capacity accepts its observed mesh identity", metrics["free_dofs"] == 5 and metrics["large_pde_success"] is None)
                foreign = cap.COHORT if label == "registered" else reg["cohort"]
                reject(label + " capacity rejects other application", lambda: cap.capacity_metrics(meta, mesh_result, mesh_audit(foreign), 2, selected), "wrong actual cohort")
                for field in policy.COHORT_KEYS:
                    wrong = dict(cohort, **{field: "0" * len(cohort[field])})
                    reject(label + " capacity rejects altered " + field, lambda: cap.capacity_metrics(meta, mesh_result, mesh_audit(wrong), 2, selected), "wrong actual")
            for name, mutate in [("caller override", lambda d: d.update(qualifier_override=True)),
                ("legacy qualifier injection", lambda d: d["files"].update(consumer=reg["qualification_bundle"])),
                ("old cohort", lambda d: d.update(cohort=cap.COHORT)),
                ("off profile", lambda d: d.update(profile_name="controlled_rc_graph_off"))]:
                reject("RC capacity " + name, lambda mutate=mutate: cap.validate_request(changed(request, mutate)))
            for p in (128, 256):
                for method in ("ras", "hand", "centerline"):
                    for phase in ("linear", "transient"):
                        value = solver_request(project, reg, p, method, phase); solver.validate_request(value)
                        command = solver.public_command(value, {"path": str(tmp / "unread-manifest.json")}, "run")
                        check("RC request labels only P%d %s %s" % (p, method, phase), command[command.index("--profile") + 1] == policy.PROFILE_NAME and
                            value["extra_argv"] == ([] if phase == "linear" else ["-ts_max_steps", "3"]))
            for name, mutate in [("caller source", lambda d: d["cohort"].update(source_commit="a" * 40)),
                ("arbitrary QUAL", lambda d: d["files"].update(QUAL=True)),
                ("profile flag override", lambda d: d.update(extra_argv=["-wk_rc_preallocate_graph", "false"])),
                ("P256 old layout", lambda d: d.update(ranks=256))]:
                reject("RC formal " + name, lambda mutate=mutate: solver.validate_request(changed(solver_request(project, reg), mutate)))
            baseline = {"profiles": {"controlled": {"argv": ["-ksp_rtol", "1e-6"]}, policy.PROFILE_NAME:
                {"argv": ["-ksp_rtol", "1e-6", "-wk_rc_preallocate_graph", "true"], "construction_policy": "rc_graph_preallocation_on"}}}
            policy.validate_profile(baseline, request)
            for name, mutate in [("changed tolerance", lambda d: d["profiles"][policy.PROFILE_NAME]["argv"].__setitem__(1, "1e-3")),
                ("missing flag", lambda d: d["profiles"][policy.PROFILE_NAME].update(argv=["-ksp_rtol", "1e-6"])),
                ("wrong policy label", lambda d: d["profiles"][policy.PROFILE_NAME].update(construction_policy="off"))]:
                reject(name, lambda mutate=mutate: policy.validate_profile(changed(baseline, mutate), request))
            summary, refs = policy.qualifications(request, cap.pinned, cap.read)
            check("fixed synthetic bundle originals are all independently fingerprinted", summary["large_pde_success"] is None and len(refs) == 13)
            reject("old finalizer cannot unlock new RC source", lambda: policy.require_capacity_finalizer(request, solver.CAPACITY_SHA, solver.CAPACITY_FINALIZERS))
            policy.require_capacity_finalizer(request, reg["capacity_finalizer_sha256"], solver.CAPACITY_FINALIZERS)
            reject("caller substituted bundle cannot unlock policy", lambda: policy.qualifications(changed(request,
                lambda d: d["files"]["rc_qualification"].update(sha256="0" * 64)), cap.pinned, cap.read))
            common = load("rc_synthetic_actual_common", Path(reg["owned_processes_common"]["path"]))
            sentinel = object()
            with mock.patch.dict(sys.modules, {"runtime_probe_common": common}):
                owner, refs = policy.outer_owner(request, sentinel, cap.pinned)
                check("RC outer helper verifies actual common and fixed source", owner is not sentinel and len(refs) == 3)
                other = tmp / "different-common.py"; other.write_text("def require(*args): pass\n", encoding="utf-8")
                wrong = load("rc_synthetic_wrong_common", other)
                with mock.patch.dict(sys.modules, {"runtime_probe_common": wrong}):
                    reject("same-named imported common with wrong actual bytes", lambda: policy.outer_owner(request, sentinel, cap.pinned))
            check("legacy outer owner is unchanged without imports", policy.outer_owner(legacy_cap, sentinel, cap.pinned) == (sentinel, []))
        # Re-seal ONLY synthetic registry records to reach each semantic
        # refusal, rather than merely detecting a changed file SHA at entry.
        for number, (label, area, mutate) in enumerate([
            ("root bundle false", "bundle", lambda d: d.update(passed=False)),
            ("root bundle wrong kind", "bundle", lambda d: d.update(kind="old-consumer")),
            ("root bundle off profile", "bundle", lambda d: d.update(qualified_profiles=["controlled_rc_graph_off"])),
            ("source review false", "source_contract", lambda d: d.update(passed=False)),
            ("source review another cohort", "source_contract", lambda d: d["cohort"].update(binary_sha256="a" * 64)),
            ("source review legacy profile", "source_contract", lambda d: d.update(profile_name="controlled")),
            ("helper regression false", "owned_processes_regression", lambda d: d.update(passed=False)),
            ("generic result false", "result", lambda d: d.update(passed=False)),
            ("generic result wrong scope", "result", lambda d: d.update(scope="software-only")),
            ("generic native failed", "native", lambda d: d["data"]["successData"][0].update(state="FAILED")),
            ("generic native other job", "native", lambda d: d["data"]["successData"][0].update(jobId="1")),
            ("generic native boolean exit", "native", lambda d: d["data"]["successData"][0].update(exitCode=False)),
            ("generic native missing job exit", "native", lambda d: d["data"]["successData"][0].pop("jobExitCode")),
            ("generic native multiple jobs", "native", lambda d: d["data"]["successData"].append(copy.deepcopy(d["data"]["successData"][0]))),
        ]):
            malformed = registration(tmp / ("malformed-%02d" % number))
            if area == "bundle": ref = malformed["qualification_bundle"]
            elif area in ("result", "native"):
                ref = malformed["gate_contracts"]["generic_lifecycle"]["result" if area == "result" else "native_terminal"]
            else: ref = malformed[area]
            data = cap.read(ref["path"]); mutate(data); new = write(Path(ref["path"]), data)
            if area != "bundle":
                if area in ("result", "native"):
                    malformed["gate_contracts"]["generic_lifecycle"]["result" if area == "result" else "native_terminal"] = new
                else: malformed[area] = new
                bundle = cap.read(malformed["qualification_bundle"]["path"])
                for key in ("source_contract", "owned_processes_regression", "gate_contracts"): bundle[key] = malformed[key]
                new = write(Path(malformed["qualification_bundle"]["path"]), bundle)
            malformed["qualification_bundle"] = new
            with synthetic_registry(malformed):
                reject("semantic fixed proof refusal: " + label,
                    lambda: policy.qualifications(capacity_request(project, malformed), cap.pinned, cap.read))
        # Same-byte geometry is reusable, but the source/profile/P of the
        # actual capacity and its reviewed finalizer may never be reused from
        # f623. This is metadata compatibility only, never a fake finalization.
        fresh_reg = registration(tmp / "capacity-protocol")
        fake_controller = tmp / "capacity-protocol/finalizer-not-executed.py"
        fake_controller.write_text("# synthetic metadata only; never executed\n", encoding="utf-8")
        fresh_reg["capacity_finalizer_sha256"] = cap.fp(fake_controller)["sha256"]
        with synthetic_registry(fresh_reg):
            request = solver_request(project, fresh_reg)
            identities = {"cache": {"bytes": 2, "sha256": "a" * 64}, "source_exodus": {"bytes": 1, "sha256": "b" * 64}}
            prep = {"cohort": fresh_reg["cohort"], "request": {"ranks": 128, "project": str(project),
                "policy_id": policy.POLICY_ID, "profile_name": policy.PROFILE_NAME}, "controller": cap.fp(fake_controller),
                "actual_source_cache_identities": identities}
            prep_path = tmp / "capacity-protocol/preparation.json"
            native = write(tmp / "capacity-protocol/native-not-a-real-job.json", {"synthetic_only": True})
            final = {"kind": "ns_exo_mesh_capacity_final", "passed": True, "capacity_gate_passed": True,
                "linear_success": None, "transient_success": None, "preparation": write(prep_path, prep), "native_terminal": native,
                "actual_capacity": {"complete_hwm": {"max_rank_hwm_bytes": 1024}}}
            def compatibility(value):
                final["preparation"] = write(prep_path, value)
                request["files"]["capacity_final"] = write(tmp / "capacity-protocol/final.json", final)
                return solver.capacity_prerequisite(request, identities)
            check("new-source same-P capacity metadata can map same-byte geometry only", compatibility(prep)[3]["cohort"] == fresh_reg["cohort"])
            for label, mutate in [("old tuple", lambda d: d.update(cohort=cap.COHORT)),
                ("other P", lambda d: d["request"].update(ranks=256)),
                ("old profile", lambda d: d["request"].update(profile_name="controlled")),
                ("missing policy", lambda d: d["request"].pop("policy_id")),
                ("old finalizer", lambda d: d["controller"].update(sha256=solver.CAPACITY_SHA))]:
                reject("new-source capacity prerequisite rejects " + label, lambda mutate=mutate: compatibility(changed(prep, mutate)))
        # The full existing materializer fixtures validate its legacy genuine
        # metadata composition. Here only RC declaration/profile/row and proof
        # closure routing are isolated; the unavailable app metadata is mocked.
        create, family, admission_path, _, _, _ = plan_fixture.fixture(tmp / "plan-routing", external_mode=True, sdk004=True)
        declared = cap.read(create.declaration)
        trial_root = family.parents[2]
        build_path = trial_root / "build/ddconf-build.json"
        build = cap.read(build_path)
        build["dependencies"]["actual_libpetsc"]["sha256"] = policy.PETSC_SHA
        binary_path = trial_root / "ns_fem"
        binary_path.write_bytes(b"synthetic application fixture")
        build["executable"] = cap.fp(binary_path)
        build_ref = write(build_path, build)
        cohort = {k: declared["frozen_application"][k] for k in policy.COHORT_KEYS}
        cohort.update(actual_libpetsc_sha256=policy.PETSC_SHA, binary_sha256=build["executable"]["sha256"],
                      build_receipt_sha256=build_ref["sha256"])
        runtime = cap.read(create.runtime_contract)
        review = cap.read(runtime["loader_review"]["path"])
        review["reviewed_app"] = dict(path=str(trial_root), source_commit=cohort["source_commit"],
                                      build_receipt=build_ref, binary=build["executable"], libpetsc=build["dependencies"]["actual_libpetsc"])
        runtime["loader_review"] = write(tmp / "synthetic-current-app-loader.json", review)
        for name in plan.hardware.APP_SOURCE_NAMES:
            target = trial_root / name.removeprefix("app/")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(Path(runtime["probe_source_fingerprints"][name]["path"]).read_bytes())
            runtime["probe_source_fingerprints"][name] = dict(cap.fp(target), resolved_path=str(target.resolve()))
        create.runtime_contract_sha256 = write(create.runtime_contract, runtime)["sha256"]
        reg2 = registration(tmp / "plan-synthetic-proofs", cohort)
        declared.update(schema_version=2, policy_id=policy.POLICY_ID, rc_qualification=reg2["qualification_bundle"])
        declared["frozen_application"].update(cohort)
        for row in declared["planned_first_pass"]: row["expected"]["profile"] = policy.PROFILE_NAME
        write(create.declaration, declared)
        inputs = {"manifest": cap.fp(create.manifest), "admission": cap.fp(admission_path),
                  "build": cap.fp(family.parent.parent.parent / "build/ddconf-build.json")}
        expected = dict(cohort, mesh_format="petsc_hdf5", manifest_sha256=inputs["manifest"]["sha256"], final_admission_sha256=inputs["admission"]["sha256"])
        with synthetic_registry(reg2), mock.patch.object(plan.rc_policy, "CANDIDATE_LOADER_REVIEW", runtime["loader_review"]), \
                mock.patch.object(plan, "final_metadata", return_value=(expected, inputs, [])):
            result = plan.create_plan(create)
            check("synthetic materialization binds its actual application sources",
                  result["materialization"]["rc_runtime_application"]["loader_review"] == runtime["loader_review"])
            check("RC materializer preserves exactly all twelve profile-bound rows", len(result["runs"]) == 12 and result["policy_id"] == policy.POLICY_ID and
                all(r["expected"]["profile"] == policy.PROFILE_NAME for r in result["runs"]) and result["materialization"]["new_solver_executions"] == 0)
            check("RC closure keeps Python leaves out of JSON metadata inputs", len(result["materialization"]["rc_qualification_proofs"]) == 13 and
                "rc_policy_source" not in result["materialization"]["inputs"])
            plan_path = tmp / "synthetic-plan.json"; write(plan_path, result)
            observed = {"runs": [{"plan_id": "linear-p128-ras-001", "passed": False}]}
            options = SimpleNamespace(plan=plan_path, linear_id="linear-p128-ras-001", transient_id="transient-p128-ras-001",
                                      archive_index=[], output=tmp / "linear-refused.json")
            with mock.patch.object(plan.batch, "audit_plan", return_value=observed):
                refused = plan.gate_transient(options)
            check("failed same-P RC linear still blocks transient", refused["passed"] is False)
            bad = copy.deepcopy(result); bad.pop("policy_id"); write(plan_path, bad)
            reject("RC plan cannot lose explicit policy marker", lambda: plan.gate_transient(options), "policy differs")
        check("all synthetic substitutions restored the source registration",
              policy.REGISTRATION == plan.rc_policy.REGISTRATION == source_registry)
    report = {"schema_version": 1, "kind": "ns_exo_rc_fixed_gate_synthetic_checks", "passed": True,
        "checks": checks, "checks_count": len(checks), "production_registry": source_registry,
        "source_registration_present": source_registry is not None,
        "scope": "synthetic small metadata routing and refusal only; no actual RC qualification or large preparation",
        "actual_new_cohort_qualified": False, "new_MPI_launches": 0, "new_native_submissions": 0,
        "new_scheduler_queries": 0, "large_payload_reads": 0,
        "sources": [cap.fp(p) for p in (cap.__file__, solver.__file__, plan.__file__, policy.__file__, __file__)]}
    args.output.parent.mkdir(parents=True, exist_ok=True); cap.save(args.output, report)
    print(json.dumps({"passed": True, "checks": len(checks), "actual_new_cohort_qualified": False}))


if __name__ == "__main__": main()
