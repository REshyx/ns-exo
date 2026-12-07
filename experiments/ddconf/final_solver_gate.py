#!/usr/bin/env python3
"""Prepare/run/finalize one declared large solver; never submit or query jobs.

Actual final [128,256] metadata, same-P capacity and explicit resource budgets
are prerequisites. A draft cannot become a passed preparation or native job.
"""
import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import time
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value)
    return value


# Import the reviewed tracked helper; never vendor a second capacity SDK.
cap = module("final_solver_capacity_utilities", HERE / "mesh_capacity_gate.py")
batch = module("final_solver_batch", HERE / "numerics/large_batch_audit.py")
final_plan = module("final_solver_materializer", HERE / "numerics/large_final_audit_plan.py")
audit, runtime = batch.audit, batch.hardware
require, read, fp, pinned, same, save = cap.require, cap.read, cap.fp, cap.pinned, cap.same, cap.save
CAPACITY_SHA = "31efa0b55d777c354a67d0e18307dc56ea7b60c25f0508eefca90f047cb95624"
# A failed old capacity cannot be relabelled. Register the independently
# reviewed fixed controller only when its exact immutable source is supplied.
CAPACITY_FINALIZERS = {CAPACITY_SHA: "17afc722-sdk002-complete-election-fingerprint"}
# This external SDK's helper is separately pinned below after its source is
# frozen. It does not replace any old immutable capacity-finalizer identity.
CAPACITY_HELPER_SHA = "bccc1a7d0fde4c502576a9993bf1d912e875ef513cb06a216d5c76274598b4c7"
HARDWARE_INDEX_SHA = "c0553982ca9e01c162344112ffd639a9e2ad9e8009c679aec1aa9b978db76a22"
HARDWARE_SOURCE = "5d706cbc15df05fe580b1b0a441e4a0bbcf7440d"
CLASS_SHA = "939f58406a2983d78e78ee9114d5be664bbc8ab54629d23fe617dfd1eb2bcad6"
SUBMIT_SHA = "211c23e8d6be473ebfca4fc5ac0a92e07ae1655fa09b29180804f83ca78c3025"
METHODS = {"ras", "hand", "centerline"}


def observation_policy(request):
    """Two fixed retries only; no caller-selected duration/cohort channel."""
    fixed = {"linear-p256-hand-005": ("hand", 10, "linear-p256-hand-004"),
             "linear-p256-centerline-006": ("centerline", 2, "linear-p256-centerline-002")}
    if request.get("run_id") not in fixed:
        return None
    if cap.rc_policy.validate_selector(request) is not None:
        return None
    method, seconds, parent = fixed[request["run_id"]]
    require(request.get("plan_id") == request["run_id"] and request.get("cohort") == cap.COHORT and
            request.get("phase") == "linear" and request.get("method") == method and
            request.get("ranks") == 256 and request.get("nodes") == 2 and request.get("profile_name") == "controlled",
            "Fixed baseline retry observation policy labels differ")
    return {"schema_version": 1, "kind": "ns_exo_runtime_observation_policy",
            "policy_id": "baseline-p256-" + method + "-" + request["run_id"].rsplit("-", 1)[1] + "-window%d-v1" % seconds,
            "seconds": seconds, "strict_linear_prerequisite": parent, "pool_with_default_2s": seconds == 2}


def require_observation(request, launch):
    policy = observation_policy(request)
    if policy is not None:
        command = launch.get("command")
        require(type(launch.get("runtime_audit_seconds")) in (int, float) and launch["runtime_audit_seconds"] == policy["seconds"] and
                isinstance(command, list) and all(isinstance(x, str) for x in command) and
                [x for x in command if x.startswith("DDCONF_RUNTIME_AUDIT_SECONDS=")] == ["DDCONF_RUNTIME_AUDIT_SECONDS=%d" % policy["seconds"]],
                "Actual public launcher did not receive its fixed observation policy")
    return policy


def validate_request(value):
    policy = cap.rc_policy.validate_selector(value)
    require(value.get("schema_version") == (1 if policy is None else 2) and value.get("kind") == "ns_exo_final_solver_request", "Versioned solver request required")
    require(set(value) == {"schema_version", "kind", "project", "cohort", "ranks", "nodes", "method", "phase", "case", "experiment", "role",
            "profile_name", "composition", "coarse_weight", "extra_argv", "resources", "deadlines", "resource_review_basis", "campaign", "run_id", "plan_id",
            "linear_prerequisite_id", "python", "hardware_sdk", "expected_native_user", "submission_dir", "node_list", "files"} | (set() if policy is None else {"policy_id"}), "Unknown/missing solver request fields")
    require(value.get("cohort") == cap.cohort_for(value) and value.get("ranks") in (128, 256) and type(value["ranks"]) is int and
            type(value.get("nodes")) is int and value["nodes"] == value["ranks"] // 128, "Frozen cohort or exact P/N design differs")
    require(value.get("method") in METHODS and value.get("phase") in {"linear", "transient"} and
            value.get("case") == "fine1-red1-cache" and value.get("experiment") == "E5" and value.get("role") == "formal" and
            value.get("profile_name") == cap.profile_for(value) and value.get("composition") == "multiplicative" and
            type(value.get("coarse_weight")) is int and value["coarse_weight"] == 1,
            "Only the declared original controlled E5 solver is in scope")
    require(value.get("extra_argv") == ([] if value["phase"] == "linear" else ["-ts_max_steps", "3"]), "No unrecorded PETSc override is allowed")
    resources, limits = value.get("resources", {}), value.get("deadlines", {})
    require(set(resources) == {"cores_per_rank", "ranks_per_node", "exclusive", "ucx_tls", "memory_mib_per_rank"} and
            resources.get("cores_per_rank") == 1 and type(resources["cores_per_rank"]) is int and
            type(resources.get("ranks_per_node")) is int and resources["ranks_per_node"] == 128 and
            resources.get("exclusive") is True and resources.get("ucx_tls") == "tcp,sm,self" and
            type(resources.get("memory_mib_per_rank")) is int and 0 < resources["memory_mib_per_rank"] * 128 <= 450000,
            "Actual reviewed positive exclusive/core1 memory budget is required")
    keys = {"prepare", "hardware_child", "hardware_postprocess", "hardware_wrapper", "solver_child", "public_cli", "postprocess", "native"}
    require(set(limits) == keys and all(type(limits[k]) is int and 0 < limits[k] <= 86400 for k in keys), "Explicit finite positive time budgets required; templates cannot execute")
    require(limits["hardware_child"] == 120 and limits["hardware_postprocess"] == (60 if value["ranks"] == 128 else 90) and
            limits["hardware_wrapper"] >= 90 + 120 + 15 + limits["hardware_postprocess"] + 15 and
            limits["public_cli"] > limits["solver_child"] and
            limits["native"] >= limits["hardware_wrapper"] + limits["public_cli"] + limits["postprocess"] + 60,
            "Native/public budgets cannot truncate their unchanged inner stages")
    require(value.get("resource_review_basis") and isinstance(value["resource_review_basis"], str) and "UNREVIEWED" not in value["resource_review_basis"],
            "Limits need an explicit basis from actual same-P capacity, then Root review")
    for key in ("project", "submission_dir", "hardware_sdk", "python"):
        require(isinstance(value.get(key), str) and Path(value[key]).is_absolute(), "Absolute " + key + " required")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,96}", value.get("campaign", "")) and
            re.fullmatch(r"(linear|transient)-p(128|256)-(ras|hand|centerline)-[0-9]{3,}", value.get("run_id", "")) and
            value.get("plan_id") == value["run_id"] and "UNREVIEWED" not in value["campaign"], "Explicit fresh declared run identity required")
    require(value.get("node_list") in (None, "!cn12062"), "Unreviewed node filter")
    require(value.get("expected_native_user") == "nsls_chenrl", "Explicit own native account required")
    require((value.get("linear_prerequisite_id") is not None) == (value["phase"] == "transient"), "Only transient requires an actual strict linear prerequisite")
    require(value["run_id"].startswith("%s-p%d-%s-" % (value["phase"], value["ranks"], value["method"])), "Run identity labels differ")
    qualifiers = {"consumer", "consumer_native", "consumer_profile", "six_ts"} if policy is None else {"rc_qualification"}
    require(set(value.get("files", {})) == {"admission", "manifest", "final_plan", "capacity_final", "profile", "profile_review", "expected_cpu_class",
            "submit_tool"} | qualifiers, "Unknown/missing prerequisite names")
    if policy is not None:
        cap.loader_review_sha(value)


def load_owner(sdk, request=None):
    records = [pinned({"path": str(Path(sdk) / "source-index.json"), "bytes": 3463, "sha256": HARDWARE_INDEX_SHA})]
    data = read(records[0]["path"]); require(data.get("source_commit") == HARDWARE_SOURCE, "SDK004 exact source required")
    for row in data["files"]: records.append(pinned(dict(row, path=str(Path(sdk) / row["relative_path"]))))
    if request is not None and cap.rc_policy.select(request) is not None:
        owner, extra = cap.rc_policy.outer_owner(request, None, pinned)
        return owner, records + extra
    owner = module("final_solver_owned_processes", Path(sdk) / "experiments/ddconf/runtime_probe_processes.py").OwnedProcesses
    owner, extra = cap.rc_policy.outer_owner(request, owner, pinned)
    return owner, records + extra


def public_command(request, manifest, action):
    result = [request["python"], str(Path(request["project"]) / "experiments/ddconf/run.py"), "--root", request["project"],
              "--manifest", manifest["path"], action, "--experiment", request["experiment"], "--case", request["case"], "--method", request["method"],
              "--phase", request["phase"], "--profile", cap.profile_for(request), "--composition", "multiplicative", "--coarse-weight", "1",
              "--platform", "szcs", "--ranks", str(request["ranks"]), "--threads", "1", "--role", request["role"],
              "--campaign", request["campaign"], "--run-id", request["run_id"], "--timeout", str(request["deadlines"]["solver_child"])]
    result += (["--", *request["extra_argv"]] if request["extra_argv"] else [])
    # cap.profiled uses command[0] for BENCH_PYTHON.  The inner env must restore
    # the actual Python after that legacy wrapper has run, before launch.sh.
    policy = observation_policy(request)
    return ["/usr/bin/env", "DDCONF_RUNTIME_AUDIT_SECONDS=%d" % policy["seconds"], "BENCH_PYTHON=" + request["python"], *result] if policy is not None else result


def hardware_command(request, output):
    files, limits = request["files"], request["deadlines"]
    return [request["python"], str(Path(request["hardware_sdk"]) / "experiments/ddconf/runtime_probe.py"), "run", "--project", request["project"],
            "--output", str(output), "--ranks", str(request["ranks"]), "--nodes", str(request["nodes"]), "--python", request["python"],
            "--timeout", str(limits["hardware_child"]), "--postprocess-seconds", str(limits["hardware_postprocess"]), "--ucx-tls", "tcp,sm,self",
            "--profile", files["profile"]["path"], "--profile-sha256", cap.PROFILE_SHA, "--loader-review", files["profile_review"]["path"],
            "--loader-review-sha256", cap.loader_review_sha(request), "--expected-cpu-class", files["expected_cpu_class"]["path"],
            "--isolation-policy", "native_exclusive_allocation_v1", "--native-capture-mode", runtime.external.MODE,
            "--native-wait-seconds", "90", "--native-submission", str(Path(request["submission_dir"]) / "submission.json")]


def metadata(request):
    """Reject missing final proofs before any large input or binary scan."""
    cap.rc_policy.validate_selector(request)
    files = request.get("files", {})
    admission_fp = pinned(files.get("admission")); admission = read(admission_fp["path"])
    final_plan.require_final_admission(admission)
    manifest_fp, plan_fp = pinned(files.get("manifest")), pinned(files.get("final_plan"))
    manifest, plan = read(manifest_fp["path"]), read(plan_fp["path"])
    require(plan.get("kind") == "ns_exo_large_run_audit_plan" and plan.get("materialization", {}).get("passed") is True and
            plan["materialization"].get("actual_final_reader_ranks") == [128, 256], "Actual materialized final solver plan required")
    expected = dict(cap.cohort_for(request), manifest_sha256=manifest_fp["sha256"], final_admission_sha256=admission_fp["sha256"], mesh_format="petsc_hdf5")
    require(plan.get("policy_id") == request.get("policy_id"), "Final plan/request policy differs")
    require(plan.get("expected_cohort") == expected and plan.get("scaling_layouts") == ["128:1x128", "256:2x128"], "Final plan common manifest/admission/cohort differs")
    matches = [row for row in plan["runs"] if row["id"] == request["plan_id"]]
    labels = dict(case=request["case"], method=request["method"], phase=request["phase"], profile=cap.profile_for(request), role="formal", ranks=request["ranks"], threads_per_rank=1)
    directory = Path(request["project"]) / "runs/ddconf" / request["campaign"] / request["run_id"]
    require(len(matches) == 1 and matches[0]["expected"] == labels and matches[0]["directory"] == str(directory), "Request differs from its declared final plan row")
    require(matches[0].get("runtime_evidence", {}).get("execution_path") == str(directory.parent / "runtime-evidence" / request["run_id"] / "runtime-execution.json"),
            "Runtime proof must retain the materializer's unique canonical path")
    policy = observation_policy(request)
    if policy is not None:
        require(matches[0].get("runtime_observation_policy") == policy, "Declared fixed observation policy missing or changed")
        prior = [entry for entry in batch.audit_plan(Path(plan_fp["path"]))["runs"]
                 if entry["plan_id"] == policy["strict_linear_prerequisite"]]
        require(len(prior) == 1 and prior[0].get("passed") is True and prior[0].get("timing_qualified") is True and
                prior[0].get("numerical_and_original_evidence_acceptance") is True,
                "Original same-P/method strict linear prerequisite failed")
    proofs = [admission_fp, manifest_fp, plan_fp]
    for key, record in plan["materialization"]["inputs"].items(): proofs.append(pinned(record))
    if request.get("policy_id") is not None:
        source = pinned(plan["materialization"].get("rc_policy_source"))
        require(same(source, fp(final_plan.rc_policy.__file__)), "Materialized RC policy source changed")
        proofs.append(source)
        proofs += [pinned(record) for record in plan["materialization"].get("rc_qualification_proofs", [])]
    require(same(plan["materialization"]["inputs"]["manifest"], manifest_fp) and same(plan["materialization"]["inputs"]["admission"], admission_fp), "Materialized metadata linkage differs")
    declared_fp, declaration, app_root, run_root, case_name = final_plan.declaration(Path(plan["materialization"]["inputs"]["declaration"]["path"]))
    require(declaration.get("policy_id") == request.get("policy_id"), "Declaration/request policy differs")
    require(same(declared_fp, plan["materialization"]["inputs"]["declaration"]) and app_root == Path(request["project"]).resolve() and
            run_root == directory.parent and case_name == request["case"], "Actual prospective declaration belongs to another APP/campaign/case")
    if request.get("policy_id") is not None:
        require(plan["materialization"].get("rc_qualification_proofs") == final_plan.rc_declaration_qualifications(declaration),
                "Materialized RC originals closure differs")
    rows = {entry["id"]: entry for entry in plan["runs"]}
    require(len(rows) == len(plan["runs"]) and len({entry["directory"] for entry in plan["runs"]}) == len(rows) and
            all(row["id"] in rows and rows[row["id"]]["expected"] == row["expected"] and rows[row["id"]]["directory"] == row["directory"]
                for row in declaration["planned_first_pass"]), "The complete twelve declared rows must remain, including missing/failed attempts")
    runtime_contract = plan["runtime_contract"]
    _, loader_review = runtime.validate_contract(runtime_contract, runtime.Evidence(audit, audit.Resolver()))
    require(runtime_contract.get("mode") == "require_performance" and runtime_contract.get("native_capture_mode") == runtime.external.MODE and
            runtime.external_source_review(runtime_contract["probe_source_fingerprints"])["name"] == "sdk004-5d706cbc" and
            runtime_contract["expected_cpu_class"]["sha256"] == CLASS_SHA and runtime_contract["profile"]["sha256"] == cap.PROFILE_SHA and
            runtime_contract["loader_review"]["sha256"] == cap.loader_review_sha(request) and runtime_contract["expected_native_user"] == request["expected_native_user"], "Exact reviewed strict SDK004 runtime contract required")
    require(same(pinned(files.get("profile"), cap.PROFILE_SHA), runtime_contract["profile"]) and
            same(pinned(files.get("profile_review"), cap.loader_review_sha(request)), runtime_contract["loader_review"]) and
            same(pinned(files.get("expected_cpu_class"), CLASS_SHA), runtime_contract["expected_cpu_class"]), "Runtime inputs differ")
    root = Path(request["project"]); base = read(root / "experiments/ddconf/manifest-large-v4.json")
    cap.rc_policy.validate_profile(base, request)
    actual_cohort, actual_inputs, _ = final_plan.final_metadata(SimpleNamespace(manifest=Path(manifest_fp["path"]),
        manifest_sha256=manifest_fp["sha256"], admission_sha256=admission_fp["sha256"],
        base_manifest="experiments/ddconf/manifest-large-v4.json", base_case="fine1-red1"), declaration, root, request["case"])
    require(actual_cohort == expected, "Actual final metadata differs from materialized final cohort")
    if request.get("policy_id") is not None:
        current_runtime = final_plan.rc_runtime_application(runtime_contract, loader_review, root, actual_cohort,
                                                           actual_inputs["build"], read(actual_inputs["build"]["path"]))
        require(current_runtime == plan["materialization"].get("rc_runtime_application"),
                "Materialized application runtime evidence differs from the current build")
    proofs += list(actual_inputs.values())
    case = manifest["cases"][request["case"]]
    cap.protected_manifest(base, manifest, dict(request, original_case="fine1-red1"), root / case["bc_source_mesh"], root / case["mesh"], admission_fp)
    return admission, plan, matches[0], proofs


def capacity_prerequisite(request, admission):
    final_fp = pinned(request["files"].get("capacity_final")); final = read(final_fp["path"])
    require(final.get("kind") == "ns_exo_mesh_capacity_final" and final.get("passed") is True and final.get("capacity_gate_passed") is True and
            final.get("linear_success") is None and final.get("transient_success") is None, "Actual same-P finalized construction capacity required")
    prep_fp = pinned(final["preparation"]); prep = read(prep_fp["path"])
    require(prep.get("cohort") == cap.cohort_for(request) and prep["request"]["ranks"] == request["ranks"] and prep["request"]["project"] == request["project"] and
            prep["request"].get("policy_id") == request.get("policy_id") and prep["request"].get("profile_name") == cap.profile_for(request) and
            all(same(prep["actual_source_cache_identities"][key], admission[key]) for key in ("source_exodus", "cache")), "Capacity used another P/cohort/source/cache")
    cap.rc_policy.require_capacity_finalizer(request, prep["controller"]["sha256"], CAPACITY_FINALIZERS)
    pinned(prep["controller"]); pinned(final["native_terminal"])
    hwm = final.get("actual_capacity", {}).get("complete_hwm", {}).get("max_rank_hwm_bytes")
    require(type(hwm) is int and hwm > 0 and request["resources"]["memory_mib_per_rank"] * 1024**2 >= hwm,
            "Proposed solver memory is below the measured same-P mesh rank HWM; sufficiency above this lower bound is still not assumed")
    return final_fp, final, prep_fp, prep


def bootstrap(request, preparation, controller):
    text = ('set -euo pipefail\nprintf "%s  %s\\n" "$2" "$1" | sha256sum --check --status -\n'
            'export NS_EXO_PLATFORM_ENV="$1"\nsource "$1"\nunset PETSC_OPTIONS PETSC_OPTIONS_YAML\n'
            'export UCX_TLS=tcp,sm,self OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1\n'
            'export BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 BENCH_PYTHON="$3"\n'
            'printf "%s  %s\\n" "$5" "$4" | sha256sum --check --status -\n'
            'for attempt in {1..30}; do test -s "$8" && break; sleep 1; done\ntest -s "$8"\n'
            'exec "$3" "$4" run --preparation "$6" --preparation-sha256 "$7"')
    policy = observation_policy(request)
    if policy is not None:
        text = text.replace('printf "%s  %s\\n" "$5"', 'export DDCONF_RUNTIME_AUDIT_SECONDS=%d\nprintf "%%s  %%s\\n" "$5"' % policy["seconds"], 1)
    return ["bash", "-c", text, "ddconf-final-solver", request["files"]["profile"]["path"], cap.PROFILE_SHA, request["python"],
            controller["path"], controller["sha256"], preparation["path"], preparation["sha256"], str(Path(request["submission_dir"]) / "submission.json")]


def review_native(request, preparation_fp, controller, output, owner, observer_cli):
    """Read-only adapter preview for an already validated, typed caller. Never submits."""
    submit = pinned(request["files"]["submit_tool"], SUBMIT_SHA)
    native = [request["python"], submit["path"], "--platform", "szcs", "--ranks", str(request["ranks"]), "--nodes", str(request["nodes"]),
              "--ranks-per-node", str(request["resources"]["ranks_per_node"]), "--cores-per-rank", "1", "--memory-mb-per-rank", str(request["resources"]["memory_mib_per_rank"]),
              "--timeout-seconds", str(request["deadlines"]["native"]), "--exclusive", "--queue", "q_hpcapp", "--name", request["run_id"],
              "--project", request["project"], "--submission-dir", request["submission_dir"], "--platform-env", request["files"]["profile"]["path"]]
    if request.get("node_list"): native += ["--node-list", request["node_list"]]
    boot = bootstrap(request, preparation_fp, controller)
    preview = output / "native-preview.json"
    step = cap.invoke(owner, native + ["--dry-run", "--", *boot], request["project"], preview, 30, separate_stderr=True)
    native_preview = read(preview)
    require(step["passed"] and native_preview.get("status") == "dry_run" and native_preview.get("requested_command") == boot and
            native_preview.get("requested_ranks") == request["ranks"] and native_preview.get("requested_nodes") == request["nodes"] and
            native_preview.get("ranks_per_node") == request["resources"]["ranks_per_node"] and native_preview.get("memory_mb_per_rank") == request["resources"]["memory_mib_per_rank"] and
            native_preview.get("reserved_cores_per_rank") == 1 and native_preview.get("resource_kind") == "core" and
            native_preview.get("exclusive") is True and native_preview.get("timeout_seconds") == request["deadlines"]["native"], "Native adapter preview differs")
    observer = [request["python"], str(Path(request["hardware_sdk"]) / "experiments/ddconf/runtime_probe_observer.py"),
                "--request", str(output / "execution/hardware-probe/native-allocation/request.json"), "--expected-submission", str(Path(request["submission_dir"]) / "submission.json"),
                "--expected-job-id", "{ACTUAL_OWN_JOB_ID}", "--ranks", str(request["ranks"]), "--nodes", str(request["nodes"]), "--expected-project", request["project"],
                "--expected-app-commit", cap.cohort_for(request)["source_commit"], "--cli", observer_cli["path"],
                "--cli-sha256", runtime.external.CLI_SHA256, "--wait-seconds", "90"]
    result = {"schema_version": 1, "kind": "ns_exo_final_solver_review_bundle", "passed": True, "ready_to_review": True,
              "preparation": preparation_fp, "native_preview": fp(preview), "native_preview_execution": step, "submit_only_after_root_review_command": native + ["--", *boot],
              "root_login_observer_draft": observer, "observer_job_id_must_be_actual_submission": True, "scheduler_submitted": False}
    save(output / "review-bundle.json", result); return result


def prepare(args):
    request = read(args.request)
    cap.rc_policy.select(request) # No directory/process/payload work for an unregistered RC source.
    output = cap.fresh(args.output, Path(request.get("project", "")) / "runs"); output.mkdir(parents=True)
    failure = {"schema_version": 1, "kind": "ns_exo_final_solver_preparation_failure", "passed": False, "ready_to_review": False,
               "scheduler_submitted": False, "commands": [], "actual_solver_executions": 0}
    try:
        require(fp(cap.__file__)["sha256"] == CAPACITY_HELPER_SHA, "Unreviewed generic capacity-helper source")
        validate_request(request)
        started = time.monotonic()
        def remaining():
            seconds = int(request["deadlines"]["prepare"] - (time.monotonic() - started)) - 10
            require(seconds > 0, "Whole preparation deadline exhausted")
            return seconds
        admission, plan, row, proofs = metadata(request)
        capacity_fp, capacity, cprep_fp, cprep = capacity_prerequisite(request, admission)
        owner, sdk_proofs = load_owner(request["hardware_sdk"], request); proofs += sdk_proofs
        for key, sha in [("profile", cap.PROFILE_SHA), ("profile_review", cap.loader_review_sha(request))]: proofs.append(pinned(request["files"].get(key), sha))
        _, qualifier_proofs = cap.qualification_proofs(request); proofs += qualifier_proofs
        # Reproduce finalized capacity with its original immutable controller;
        # the separate Python avoids mixing SDK002 global imports with SDK004.
        check = output / "capacity-recheck.json"
        cmd = [request["python"], cprep["controller"]["path"], "finalize", "--preparation", cprep_fp["path"],
               "--native-terminal", capacity["native_terminal"]["path"], "--native-terminal-sha256", capacity["native_terminal"]["sha256"], "--output", str(check)]
        step = cap.invoke(owner, cmd, request["project"], output / "capacity-recheck.log", remaining()); failure["commands"].append(step)
        require(step["passed"] and read(check).get("capacity_gate_passed") is True, "Independent same-P capacity re-finalization rejected")
        proofs += [capacity_fp, cprep_fp, fp(check)]
        if observation_policy(request) is not None:
            proofs.append(fp("/usr/bin/env"))
        if request["phase"] == "transient":
            gate = output / "linear-prerequisite.json"
            result = final_plan.gate_transient(SimpleNamespace(plan=Path(request["files"]["final_plan"]["path"]), linear_id=request["linear_prerequisite_id"],
                    transient_id=request["plan_id"], archive_index=[], output=gate))
            save(gate, result); require(result["passed"] is True, "Corresponding same-P/method strict original linear prerequisite failed")
            proofs += [fp(gate), result["batch_snapshot"]]
        _, build_proofs = cap.verify_build(Path(request["project"]), request); proofs += build_proofs
        hardware_preview = output / "hardware-preview.json"
        hardware = hardware_command(request, output / "execution/hardware-probe"); hardware[2] = "plan"
        step = cap.invoke(owner, cap.profiled(hardware, request["files"]["profile"]), request["project"], hardware_preview,
                          min(60, remaining()), separate_stderr=True)
        failure["commands"].append(step); require(step["passed"], "Actual SDK004 readonly plan rejected")
        observed_config = read(hardware_preview)["config"]
        require(observed_config.get("source_fingerprints") == plan["runtime_contract"]["probe_source_fingerprints"] and
                observed_config.get("native_capture_mode") == runtime.external.MODE and observed_config.get("observation_only") is False and
                observed_config["inputs"]["expected_cpu_class"]["sha256"] == CLASS_SHA, "Actual SDK004 plan differs from the final strict source/class contract")
        proofs.append(fp(hardware_preview))
        public = cap.fresh(row["directory"]); cap.fresh(request["submission_dir"], Path(request["project"]) / "runs")
        cap.fresh(row["runtime_evidence"]["execution_path"], Path(request["project"]) / "runs")
        command = public_command(request, request["files"]["manifest"], "dry-run")
        preview = output / "public-preview.json"
        step = cap.invoke(owner, cap.profiled(command, request["files"]["profile"]), request["project"], preview, remaining(), separate_stderr=True)
        failure["commands"].append(step); require(step["passed"], "Actual public formal dry-run rejected")
        meta = read(preview)
        require(meta.get("phase") == request["phase"] and meta.get("method") == request["method"] and meta.get("role") == "formal" and
                meta.get("experiment_id") == "E5" and meta.get("profile") == cap.profile_for(request) and meta.get("composition") == "multiplicative" and meta.get("coarse_weight") == 1 and
                meta["request"] == {"platform": "szcs", "ranks": request["ranks"], "threads_per_rank": 1}, "Actual preview changed scope or controls")
        cohort = cap.cohort_for(request)
        require(meta["source"]["commit"] == cohort["source_commit"] and meta["source"]["clean"] is True and
                meta["executable"]["sha256"] == cohort["binary_sha256"] and meta["build"]["sha256"] == cohort["build_receipt_sha256"] and
                meta["manifest"]["sha256"] == request["files"]["manifest"]["sha256"] and
                meta["mesh_inputs"]["cache_admission"]["sha256"] == request["files"]["admission"]["sha256"], "Actual preview source/build/input identity differs")
        require(not any("export" in key for key in audit.option_map(meta["argv"])), "Large field/matrix export is outside this entry")
        proofs += [fp(args.request), fp(preview), fp(__file__), fp(cap.__file__), fp(cap.rc_policy.__file__), pinned(request["files"]["submit_tool"], SUBMIT_SHA)]
        for path in (batch.__file__, audit.__file__, runtime.__file__, runtime.external.__file__, final_plan.__file__): proofs.append(fp(path))
        proofs += [dict(ref, path=str(Path(request["project"]) / ref["path"])) for ref in meta["inputs"]
                   if ref["path"] not in {meta["mesh_inputs"]["mesh"], meta["mesh_inputs"]["bc_source_mesh"]}]
        for ref in proofs: pinned(ref)
        remaining()
        prep = {"schema_version": 1, "kind": "ns_exo_final_solver_preparation", "passed": True, "scope": "one reviewed public solver, no submission or actual acceptance",
                "request": request, "controller": fp(__file__), "request_fingerprint": fp(args.request), "cohort": cap.cohort_for(request),
                "input_fingerprints": proofs, "public_directory": str(public), "runtime_execution_path": row["runtime_evidence"]["execution_path"],
                "public_command": public_command(request, request["files"]["manifest"], "run"),
                "hardware_command": hardware_command(request, output / "execution/hardware-probe"), "preparation_commands": failure["commands"],
                "hash_budget_scope": "public dry-run/run own actual payload hashing; controller adds no source/cache payload scan", "scheduler_submitted": False}
        path = output / "preparation.json"; save(path, prep); preparation_fp = fp(path)
        return review_native(request, preparation_fp, prep["controller"], output, owner, plan["runtime_contract"]["observer_cli"])
    except BaseException as error:
        failure["error"] = type(error).__name__ + ": " + str(error); save(output / "preparation-failed.json", failure); return failure


def validate_preparation(path, expected_sha=None):
    reference = fp(path); require(expected_sha is None or reference["sha256"] == expected_sha, "Preparation SHA differs")
    plan = read(path); require(plan.get("schema_version") == 1 and plan.get("kind") == "ns_exo_final_solver_preparation" and plan.get("passed") is True, "No passed preparation")
    request = plan["request"]; validate_request(request)
    review = read(path.parent / "review-bundle.json")
    require(review.get("kind") == "ns_exo_final_solver_review_bundle" and review.get("passed") is True and
            same(review.get("preparation"), reference), "Incomplete/failed native-preview preparation is not executable")
    pinned(review["native_preview"])
    require(plan["controller"] == fp(__file__) and plan["cohort"] == cap.cohort_for(request), "Controller/cohort changed")
    for record in plan["input_fingerprints"]: pinned(record)
    require(plan["public_command"] == public_command(request, request["files"]["manifest"], "run") and
            plan["hardware_command"] == hardware_command(request, path.parent / "execution/hardware-probe"), "Stored command was edited")
    metadata(request); return reference, plan


def probe_replay(request, plan, directory):
    contract = read(request["files"]["final_plan"]["path"])["runtime_contract"]
    evidence = runtime.Evidence(audit, audit.Resolver())
    config_fp = fp(directory / "config.json"); config, probe = read(config_fp["path"]), read(directory / "result.json")
    launch = read(directory / "launch/launch-evidence.json")
    expected, review = runtime.validate_contract(contract, evidence)
    ranks, witnesses, elections = [], [], []
    for name, record in probe["artifacts"].items():
        if name.startswith("worker-records/") and name.endswith(".json"):
            value = evidence.json(record)
            if Path(name).name.startswith("rank-"): ranks.append(value)
            elif Path(name).name.startswith("host-"): witnesses.append(value)
            elif Path(name).name.startswith("election-"): elections.append({"record": value, "fingerprint": record})
    config["config_sha256"] = config_fp["sha256"]
    observed = runtime.recheck_probe(config, probe, launch, ranks, witnesses, elections, contract, expected, review, evidence)
    execution = {"native_submission": config["inputs"]["native_submission"]}
    native_ref = runtime.native_probe_observation(config, launch, execution, evidence, request["ranks"], request["nodes"], observed["job_id"], observed["hosts"], allow_running_core_omission=True)
    native = evidence.json(native_ref)
    handshake = runtime.external.validate(contract, config, execution, native, evidence.json(native["capture_execution"]), evidence.json(native["raw_djob"]), evidence)
    require(probe.get("hardware_qualification_passed") is True and observed["expected_matches"] and evidence.unchanged(), "Strict actual hardware/native proof failed")
    return probe, config, launch, observed, handshake


def execute_stage(args, validator=None, allocation_check=None):
    validator, allocation_check = validator or validate_preparation, allocation_check or cap.allocation_shape
    started = time.monotonic()
    output = cap.fresh(args.preparation.parent / "execution"); output.mkdir()
    receipt = {"schema_version": 1, "kind": "ns_exo_final_solver_execution", "passed": False, "commands": [],
               "native_job_id": os.environ.get("CCS_JOB_ID"), "native_terminal_required": True, "native_terminal": {"status": "pending_external_collection"}}
    plan = None
    try:
        preparation_fp, plan = validator(args.preparation, args.preparation_sha256); request = plan["request"]
        if observation_policy(request) is not None:
            require(os.environ.get("DDCONF_RUNTIME_AUDIT_SECONDS") == str(observation_policy(request)["seconds"]), "Native bootstrap observation policy was not delivered")
        require(os.environ.get("CCS_JOB_ID") and Path(os.environ.get("CCS_ALLOC_FILE", "/nonexistent")).is_file(), "Actual Donau allocation required")
        owner, _ = load_owner(request["hardware_sdk"], request)
        submission_fp = fp(Path(request["submission_dir"]) / "submission.json"); submission = read(submission_fp["path"])
        require(str(submission.get("job_id")) == os.environ["CCS_JOB_ID"] and submission.get("requested_command") == bootstrap(request, preparation_fp, plan["controller"]) and
                submission.get("requested_ranks") == request["ranks"] and submission.get("requested_nodes") == request["nodes"] and
                submission.get("resource_kind") == "core" and submission.get("reserved_cores_per_rank") == 1 and submission.get("exclusive") is True and
                submission.get("memory_mb_per_rank") == request["resources"]["memory_mib_per_rank"] and submission.get("timeout_seconds") == request["deadlines"]["native"], "Actual own submission differs")
        receipt.update(preparation=preparation_fp, submission=submission_fp, allocation=cap.snapshot_file(os.environ["CCS_ALLOC_FILE"], output / "allocation.txt", 256 * 1024))
        allocation_check((output / "allocation.txt").read_text(), request["ranks"], request["nodes"])
        if request["phase"] == "transient":
            gate = output / "linear-prerequisite-recheck.json"
            prerequisite = final_plan.gate_transient(SimpleNamespace(plan=Path(request["files"]["final_plan"]["path"]),
                linear_id=request["linear_prerequisite_id"], transient_id=request["plan_id"], archive_index=[], output=gate))
            save(gate, prerequisite); require(prerequisite["passed"] is True, "Actual linear prerequisite changed before transient; no probe/main launched")
            receipt["linear_prerequisite_recheck"] = fp(gate)
        step = cap.invoke(owner, cap.profiled(plan["hardware_command"], request["files"]["profile"]), request["project"], output / "hardware.log", request["deadlines"]["hardware_wrapper"])
        receipt["commands"].append(step); require(step["passed"], "Strict same-allocation probe failed; main not launched")
        hroot = output / "hardware-probe"; probe, config, probe_launch, observed, handshake = probe_replay(request, plan, hroot)
        receipt["probe_proof"] = {key: fp(hroot / name) for key, name in (("result", "result.json"), ("config", "config.json"), ("launch", "launch/launch-evidence.json"))}
        receipt["external_handshake"] = handshake
        require(request["deadlines"]["native"] - (time.monotonic() - started) >= request["deadlines"]["public_cli"] + request["deadlines"]["postprocess"] + 30,
                "Remaining native budget cannot cover unchanged public wrapper; main was not launched")
        cap.fresh(plan["public_directory"])
        step = cap.invoke(owner, cap.profiled(plan["public_command"], request["files"]["profile"]), request["project"], output / "public-solver.log", request["deadlines"]["public_cli"])
        receipt["commands"].append(step); require(step["passed"], "Original public solver failed; no retry")
        main = Path(plan["public_directory"]); main_launch = read(main / "launch-evidence.json")
        rows = runtime.launch_rows(main_launch, request["ranks"], observed["hosts"], os.environ["CCS_JOB_ID"], "tcp,sm,self")
        policy = require_observation(request, main_launch)
        if policy is not None:
            receipt["runtime_observation_policy"] = policy
        require(all(observed["coverage"].get((row["host"], runtime.topology(row)[0])) == runtime.topology(row)[1:] for row in rows.values()), "Main actual physical CPU was not observed")
        independent = audit.audit_run(main, audit.Resolver())
        require(independent.get("passed") is True and independent["phase"] == request["phase"] and independent["levels"]["linear_passed"] is True and
                (request["phase"] == "linear" or independent["levels"]["three_step_transient_passed"] is True), "Original numerical/evidence gates failed")
        save(output / "numerical-audit.json", independent)
        receipt["numerical_and_original_evidence_acceptance"] = True
        receipt["main_launch"] = fp(main / "launch-evidence.json")
        receipt["public_proofs"] = {name: fp(main / name) for name in batch.FILES}
        for record in plan["input_fingerprints"]: pinned(record)
        require(same(fp(os.environ["CCS_ALLOC_FILE"]), receipt["allocation"]["snapshot"]), "Allocation drift")
        receipt["passed"] = True
    except BaseException as error:
        receipt["error"] = type(error).__name__ + ": " + str(error)
    save(output / "solver-stage.json", receipt)
    return receipt


def run(args, validator=None, entrypoint=None):
    """Own the controller stage too, so closure records a real child exit."""
    _, plan = (validator or validate_preparation)(args.preparation, args.preparation_sha256)
    request = plan["request"]; output = cap.fresh(args.preparation.parent / "execution")
    owner, _ = load_owner(request["hardware_sdk"], request)
    before = fp(request["files"]["profile"]["path"])
    command = [request["python"], str(Path(entrypoint or __file__).resolve()), "_execute", "--preparation", str(args.preparation),
               "--preparation-sha256", args.preparation_sha256]
    step = cap.invoke(owner, command, request["project"], args.preparation.parent / "controller-stage.log", request["deadlines"]["native"] - 30)
    output.mkdir(exist_ok=True)
    stage = output / "solver-stage.json"
    receipt = read(stage) if stage.is_file() else {"schema_version": 1, "kind": "ns_exo_final_solver_execution", "passed": False,
              "native_job_id": os.environ.get("CCS_JOB_ID"), "commands": [], "error": "controller stage did not produce its original receipt"}
    after = fp(request["files"]["profile"]["path"])
    good = receipt.get("passed") is True and step["passed"] is True and same(before, after) and before["sha256"] == cap.PROFILE_SHA
    closure = {"schema_version": 2, "kind": "ns_exo_runtime_profile_bootstrap_closure", "scheduler_job_id": receipt["native_job_id"],
               "passed": good, "consumer_exit_code": step.get("exit_code"), "bootstrap_exit_code": step.get("exit_code"),
               "error": receipt.get("error") or step.get("error"), "main_launch": receipt.get("main_launch"),
               "probe_result": receipt.get("probe_proof", {}).get("result"), "profile_before": before, "profile_after": after,
               "owned_controller_stage": step, "exit_scope": "actual owned controller-stage process; enclosing native terminal remains mandatory"}
    save(output / "profile-closure.json", closure)
    receipt.update(passed=good, profile_closure=fp(output / "profile-closure.json"), owned_controller_stage=step)
    save(output / "solver-execution.json", receipt)
    pending = {"schema_version": 1, "kind": "ns_exo_solver_runtime_execution", "status": "pending_external_native_terminal", "passed": False,
               "scheduler_job_id": receipt["native_job_id"], "execution": fp(output / "solver-execution.json"), "native_terminal": {"status": "pending_external_collection"},
               "main_run_directory": plan["public_directory"], "main_launch": receipt.get("main_launch"), "native_submission": receipt.get("submission"),
               "probe_result": receipt.get("probe_proof", {}).get("result"), "probe_config": receipt.get("probe_proof", {}).get("config"),
               "probe_launch": receipt.get("probe_proof", {}).get("launch"), "profile_closure": receipt["profile_closure"]}
    save(output / "runtime-execution-pending.json", pending)
    return receipt


def finalize(args, validator=None, allocation_check=None, entrypoint=None):
    output = cap.fresh(args.output); output.parent.mkdir(parents=True, exist_ok=True)
    result = {"schema_version": 1, "kind": "ns_exo_final_solver_final", "passed": False, "performance_qualified": False,
              "numerical_and_original_evidence_acceptance": None, "runtime_contract_passed": None,
              "classification": "missing_or_mismatched_original_evidence"}
    try:
        preparation_fp, plan = (validator or validate_preparation)(args.preparation); request = plan["request"]
        path = args.preparation.parent / "execution/solver-execution.json"; execution = read(path)
        require(execution.get("passed") is True and same(execution.get("preparation"), preparation_fp) and len(execution["commands"]) == 2 and
                all(step.get("passed") is True and step.get("owned_cleanup", {}).get("passed") is True for step in execution["commands"]) and
                execution.get("owned_controller_stage", {}).get("passed") is True and execution["owned_controller_stage"].get("owned_cleanup", {}).get("passed") is True,
                "Original execution/probe/main/controller-stage cleanup not successful")
        for step, command in zip(execution["commands"], (plan["hardware_command"], plan["public_command"])):
            require(step.get("command") == cap.profiled(command, request["files"]["profile"]), "Original actual stage command differs")
        require(execution["owned_controller_stage"].get("command") == [request["python"], str(Path(entrypoint or __file__).resolve()), "_execute",
                "--preparation", str(args.preparation), "--preparation-sha256", preparation_fp["sha256"]], "Original controller-stage argv differs")
        for step in [*execution["commands"], execution["owned_controller_stage"]]:
            pinned(step["log"])
            if "stderr" in step: pinned(step["stderr"])
        for reference in execution["public_proofs"].values(): pinned(reference)
        allocation = pinned(execution["allocation"]["snapshot"])
        require(same(allocation, execution["allocation"]["observed_source"]), "Original allocation snapshot identity differs")
        (allocation_check or cap.allocation_shape)(Path(allocation["path"]).read_text(), request["ranks"], request["nodes"])
        native_fp = pinned({"path": str(args.native_terminal.resolve()), "bytes": args.native_terminal.stat().st_size, "sha256": args.native_terminal_sha256})
        runtime_path = cap.fresh(plan["runtime_execution_path"], Path(request["project"]) / "runs"); runtime_path.parent.mkdir(parents=True, exist_ok=True)
        complete = {"schema_version": 1, "kind": "ns_exo_solver_runtime_execution", "scheduler_job_id": execution["native_job_id"],
                    "main_run_directory": plan["public_directory"], "main_launch": pinned(execution["main_launch"]),
                    "probe_result": pinned(execution["probe_proof"]["result"]), "probe_config": pinned(execution["probe_proof"]["config"]),
                    "probe_launch": pinned(execution["probe_proof"]["launch"]), "native_submission": pinned(execution["submission"]),
                    "native_terminal": native_fp, "profile_closure": pinned(execution["profile_closure"])}
        candidate = output.with_name(output.stem + "-runtime-candidate.json"); save(candidate, complete)
        contract = read(request["files"]["final_plan"]["path"])["runtime_contract"]
        main = read(Path(plan["public_directory"]) / "launch-evidence.json")
        policy = require_observation(request, main)
        candidate_audit = runtime.audit_runtime(audit, audit.Resolver(), contract, {"execution_path": str(candidate)}, main,
                                               plan["public_directory"], read(request["files"]["final_plan"]["path"])["expected_cohort"])
        candidate_audit_path = output.with_name(output.stem + "-runtime-candidate-audit.json"); save(candidate_audit_path, candidate_audit)
        result.update(runtime_contract_passed=candidate_audit["passed"], classification="runtime_hardware_or_library_contract_failure",
                      runtime_candidate_audit=fp(candidate_audit_path))
        require(candidate_audit["passed"] is True and candidate_audit["performance_qualified"] is True, "Actual native/runtime candidate failed; canonical proof was not published")
        numerical = audit.audit_run(Path(plan["public_directory"]), audit.Resolver())
        result.update(numerical_and_original_evidence_acceptance=numerical["passed"], classification=numerical.get("classification", "numerical_or_original_evidence_failure"))
        require(numerical["passed"] is True and numerical["phase"] == request["phase"], "Original numerical acceptance failed; canonical proof was not published")
        # Check the expected case/method/profile/cohort and all retained rows
        # with this candidate before publishing its predeclared canonical path.
        candidate_plan = copy.deepcopy(read(request["files"]["final_plan"]["path"]))
        selected_entries = [row for row in candidate_plan["runs"] if row["id"] == request["plan_id"]]
        require(len(selected_entries) == 1, "Selected original plan row is not unique")
        selected_entries[0]["runtime_evidence"]["execution_path"] = str(candidate)
        candidate_plan_path = output.with_name(output.stem + "-candidate-plan.json"); save(candidate_plan_path, candidate_plan)
        candidate_batch = batch.audit_plan(candidate_plan_path)
        candidate_batch_path = output.with_name(output.stem + "-candidate-batch.json"); save(candidate_batch_path, candidate_batch)
        result.update(candidate_batch_snapshot=fp(candidate_batch_path), classification="execution_or_diagnostic_contract_mismatch")
        selected = [row for row in candidate_batch["runs"] if row["plan_id"] == request["plan_id"]]
        require(len(selected) == 1 and selected[0]["passed"] is True and selected[0].get("timing_qualified") is True and
                selected[0].get("numerical_and_original_evidence_acceptance") is True, "Selected expected execution/cohort failed; canonical proof was not published")
        save(runtime_path, complete)
        snapshot = batch.audit_plan(Path(request["files"]["final_plan"]["path"]))
        snapshot_path = output.with_name(output.stem + "-batch.json"); save(snapshot_path, snapshot)
        selected = [row for row in snapshot["runs"] if row["plan_id"] == request["plan_id"]]
        require(len(selected) == 1 and selected[0]["passed"] is True and selected[0].get("timing_qualified") is True and
                selected[0].get("numerical_and_original_evidence_acceptance") is True, "Selected original numerical/runtime/native gate failed")
        result.update(passed=True, performance_qualified=True, numerical_and_original_evidence_acceptance=True, classification="accepted_requested_scope",
                      preparation=preparation_fp, execution=fp(path), runtime_execution=fp(runtime_path), native_terminal=native_fp,
                      phase=request["phase"], selected_run=selected[0], full_batch_snapshot=fp(snapshot_path),
                      runtime_candidate_audit=fp(candidate_audit_path),
                      other_failed_or_missing_rows_retained=True, full_batch_passed=snapshot["passed"],
                      scope="one actual controlled solver with strict same-allocation proof; no other row, universal scaling or matrix identity inferred")
        if policy is not None:
            result.update(runtime_observation_policy=policy, timing_pooling_with_default_2s_qualified=policy["pool_with_default_2s"])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error: result["error"] = type(error).__name__ + ": " + str(error)
    save(output, result); return result


def template(ranks, method, phase, project, policy_id=None):
    value = {"schema_version": 1, "kind": "ns_exo_final_solver_request", "project": str(Path(project).absolute()), "cohort": cap.COHORT,
            "ranks": ranks, "nodes": ranks // 128, "method": method, "phase": phase, "case": "fine1-red1-cache", "experiment": "E5", "role": "formal",
            "profile_name": "controlled", "composition": "multiplicative", "coarse_weight": 1, "extra_argv": [] if phase == "linear" else ["-ts_max_steps", "3"],
            "resources": {"cores_per_rank": 1, "memory_mib_per_rank": None, "ranks_per_node": 128, "exclusive": True, "ucx_tls": "tcp,sm,self"},
            "deadlines": {key: None for key in ("prepare", "hardware_child", "hardware_postprocess", "hardware_wrapper", "solver_child", "public_cli", "postprocess", "native")},
            "resource_review_basis": "UNREVIEWED actual same-P capacity required", "campaign": "UNREVIEWED", "run_id": "%s-p%d-%s-001" % (phase, ranks, method),
            "plan_id": "%s-p%d-%s-001" % (phase, ranks, method), "linear_prerequisite_id": None if phase == "linear" else "linear-p%d-%s-001" % (ranks, method),
            "python": "/usr/bin/python3.9", "hardware_sdk": cap.BASE + "/ddconf-runtime-hardware-probe-sdk-20261120/sdk-004", "expected_native_user": "nsls_chenrl",
            "submission_dir": str(Path(project).absolute() / "runs/ddconf/submissions/UNREVIEWED"), "node_list": "!cn12062",
            "files": {key: None for key in ("admission", "manifest", "final_plan", "capacity_final", "profile", "profile_review", "expected_cpu_class", "submit_tool", "consumer", "consumer_native", "consumer_profile", "six_ts")}}
    if policy_id is not None:
        require(policy_id == cap.rc_policy.POLICY_ID, "Unknown solver template policy")
        value = cap.rc_policy.template_selector(value)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__); sub = parser.add_subparsers(dest="action", required=True)
    draft = sub.add_parser("template"); draft.add_argument("--project", default=cap.APP); draft.add_argument("--ranks", type=int, choices=(128, 256), required=True)
    draft.add_argument("--method", choices=sorted(METHODS), required=True); draft.add_argument("--phase", choices=("linear", "transient"), required=True)
    draft.add_argument("--policy-id", choices=(cap.rc_policy.POLICY_ID,))
    create = sub.add_parser("prepare"); create.add_argument("--request", type=Path, required=True); create.add_argument("--output", type=Path, required=True)
    execute = sub.add_parser("run"); execute.add_argument("--preparation", type=Path, required=True); execute.add_argument("--preparation-sha256", required=True)
    internal = sub.add_parser("_execute", help=argparse.SUPPRESS); internal.add_argument("--preparation", type=Path, required=True); internal.add_argument("--preparation-sha256", required=True)
    end = sub.add_parser("finalize"); end.add_argument("--preparation", type=Path, required=True); end.add_argument("--native-terminal", type=Path, required=True)
    end.add_argument("--native-terminal-sha256", required=True); end.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "template": print(json.dumps(template(args.ranks, args.method, args.phase, args.project, args.policy_id), indent=2)); return 0
    result = {"prepare": prepare, "run": run, "_execute": execute_stage, "finalize": finalize}[args.action](args)
    print(json.dumps({"passed": result["passed"], "kind": result["kind"], "error": result.get("error")})); return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
