#!/usr/bin/env python3
"""One fixed P4 validation pilot using the shared solver execution/closure core."""
import argparse
import json
from pathlib import Path
import re
import time

import final_solver_gate as shared

cap, fp, read, save, require, pinned = shared.cap, shared.fp, shared.read, shared.save, shared.require, shared.pinned
SMALL = cap.APP + "/runs/ddconf-small-ts/stabmetric-prepare-001/"
INPUTS = {"manifest": ("manifest.json", 6391, "a1391c20a05491d7e75a57ebd1f6adb7031a1ae1fb4280e2d01228842058cbe7"),
          "cache": ("topology.h5", 1487636, "4c29137a99b801e02d35de0822a49762ef827529086e4fd74c4c002027d95d5f"),
          "admission": ("admission-c5-copy.json", 9731, "b5a02d449bb7f201d3f93cb15311a79042430f711d4e43cc05ef62eab46d31fe")}
LIMITS = dict(prepare=900, hardware_child=90, hardware_postprocess=15, hardware_wrapper=240,
              solver_child=120, public_cli=180, postprocess=120, native=900)
RESOURCES = dict(cores_per_rank=1, memory_mib_per_rank=2048, ranks_per_node=4, exclusive=True, ucx_tls="tcp,sm,self")


def allocation(text, ranks, nodes):
    require((ranks, nodes) == (4, 1), "P4 pilot only")
    rows = [line.split() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    require(rows and all(len(row) >= 3 and row[1].isdigit() and row[2].isdigit() and int(row[1]) == int(row[2]) > 0 for row in rows), "Typed core1 allocation required")
    hosts = {row[0].split(".")[0] for row in rows}
    require(len(hosts) == 1 and sum(int(row[2]) for row in rows) == 4, "Actual pilot allocation must be one host/four cores")
    return {next(iter(hosts)): 4}


def guard(request):
    fixed = dict(project=cap.APP, cohort=cap.COHORT, ranks=4, nodes=1, method="ras", phase="linear", case="y30-ts-cache",
                 experiment="E3", role="validation", profile_name="controlled", composition="multiplicative", coarse_weight=1,
                 extra_argv=[], resources=RESOURCES, deadlines=LIMITS, linear_prerequisite_id=None, expected_native_user="nsls_chenrl")
    require(all(request.get(key) == value for key, value in fixed.items()) and
            all(type(request[key]) is int for key in ("ranks", "nodes", "coarse_weight")) and
            all(type(value) is int for value in request["deadlines"].values()) and
            all(type(request["resources"][key]) is int for key in ("cores_per_rank", "memory_mib_per_rank", "ranks_per_node")), "Fixed small validation policy differs")
    require(request.get("scope") == "small_P4_runtime_integration_only" and request.get("node_list") == "!cn12062", "Pilot scope/node guard differs")
    require(all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,96}", request.get(key, "")) for key in ("campaign", "run_id")) and
            request.get("plan_id") == request["run_id"], "Fresh explicit pilot identities required")


def validate(path, expected_sha=None):
    ref, plan = fp(path), read(path)
    require(expected_sha is None or ref["sha256"] == expected_sha, "Pilot preparation SHA differs")
    require(plan.get("kind") == "ns_exo_small_runtime_pilot_preparation" and plan.get("passed") is True and
            plan.get("cohort") == cap.COHORT and plan["controller"] == fp(__file__), "No passed pinned pilot preparation")
    request = plan["request"]; guard(request)
    for record in plan["input_fingerprints"]: pinned(record)
    declaration = read(plan["declaration"]["path"]); original = dict(request, files={k: v for k, v in request["files"].items() if k != "final_plan"})
    require(declaration.get("request") == original and declaration.get("actual_executions") == 0, "Frozen pilot declaration differs")
    review = read(path.parent / "review-bundle.json")
    require(review.get("passed") is True and cap.same(review.get("preparation"), ref), "Complete original readonly preview required")
    pinned(review["native_preview"])
    require(plan["public_command"] == shared.public_command(request, request["files"]["manifest"], "run") and
            plan["hardware_command"] == shared.hardware_command(request, path.parent / "execution/hardware-probe"), "Pilot stored command differs")
    audit_plan = read(request["files"]["final_plan"]["path"])
    require(len(audit_plan["runs"]) == 1 and audit_plan["runs"][0]["expected"]["role"] == "validation" and
            audit_plan.get("pilot_declaration", {}).get("sha256") == plan["declaration"]["sha256"], "Independent frozen small declaration/plan required")
    return ref, plan


def contract_from_plan(config, files, cli):
    shared.runtime.external.descriptor(cli)
    require(cli["sha256"] == shared.runtime.external.CLI_SHA256 and cli["bytes"] == shared.runtime.external.CLI_BYTES, "Reviewed login CLI required")
    contract = dict(schema_version=1, kind="ns_exo_final_runtime_contract", mode="require_performance", probe_schema_version=2,
                    witness_protocol="host-exclusive-election-v1", isolation_policy="native_exclusive_allocation_v1", UCX_TLS="tcp,sm,self", threads_per_rank=1,
                    profile=files["profile"], loader_review=files["profile_review"], expected_cpu_class=files["expected_cpu_class"],
                    probe_source_fingerprints=config["source_fingerprints"], native_capture_mode=shared.runtime.external.MODE, native_wait_seconds=90,
                    observer_source=config["source_fingerprints"]["runtime_probe_observer.py"], expected_native_user="nsls_chenrl",
                    observer_cli=cli,
                    scope="P4 validation integration; no large performance or scalability claim")
    return contract


def prepare(args):
    output = cap.fresh(args.output, Path(cap.APP) / "runs"); output.mkdir(parents=True)
    result = {"schema_version": 1, "kind": "ns_exo_small_runtime_pilot_preparation_failure", "passed": False, "commands": [], "scheduler_submitted": False}
    try:
        require(str(args.project.resolve()) == cap.APP, "Only frozen APP4c is in scope")
        submit = cap.BASE + "/ddconf-submit-nodelist-sdk-20261120/sdk-001/experiments/ddconf/platforms/submit.py"
        files = {key: {"path": SMALL + name, "bytes": size, "sha256": sha} for key, (name, size, sha) in INPUTS.items()}
        for key, value in cap.template(128, cap.APP)["request_template"]["files"].items():
            if key in {"profile", "profile_review", *cap.QUAL_SHA}: files[key] = value
        files["submit_tool"] = dict(fp(submit), sha256=shared.SUBMIT_SHA)
        files["expected_cpu_class"] = {"path": cap.APP + "/runs/ddconf/controls/cpu-class-d22-001/expected-cpu-class.json", "bytes": 2035, "sha256": shared.CLASS_SHA}
        request = dict(project=cap.APP, cohort=cap.COHORT, ranks=4, nodes=1, method="ras", phase="linear", case="y30-ts-cache", experiment="E3", role="validation",
                       profile_name="controlled", composition="multiplicative", coarse_weight=1, extra_argv=[], resources=RESOURCES, deadlines=LIMITS,
                       campaign=args.campaign, run_id=args.run_id, plan_id=args.run_id, linear_prerequisite_id=None, python="/usr/bin/python3.9",
                       hardware_sdk=cap.BASE + "/ddconf-runtime-hardware-probe-sdk-20261120/sdk-004", expected_native_user="nsls_chenrl",
                       submission_dir=str(args.submission_dir.resolve()), node_list="!cn12062", scope="small_P4_runtime_integration_only", files=files)
        guard(request); started = time.monotonic()
        require(fp(cap.__file__)["sha256"] == shared.CAPACITY_SHA, "Reviewed helper required")
        owner, proofs = shared.load_owner(request["hardware_sdk"])
        for value in files.values(): proofs.append(pinned(value))
        cap.qualifications(*(read(files[key]["path"]) for key in ("consumer", "consumer_native", "consumer_profile", "six_ts")))
        admission = read(files["admission"]["path"])
        require(admission.get("passed") is True and admission.get("schema_version") == 2 and admission["verification"]["reader_ranks"] == [1, 2, 4] and
                cap.same(admission["cache"], files["cache"]), "Actual C5 small admission/cache required, not a common large certificate")
        _, build = cap.verify_build(Path(cap.APP)); proofs += build
        hardware = shared.hardware_command(request, output / "execution/hardware-probe"); hardware[2] = "plan"
        hpreview = output / "hardware-preview.json"
        step = cap.invoke(owner, cap.profiled(hardware, files["profile"]), cap.APP, hpreview, 60, separate_stderr=True)
        result["commands"].append(step); require(step["passed"], "Actual SDK004 readonly plan failed")
        config = read(hpreview)["config"]
        require(config["native_capture_mode"] == shared.runtime.external.MODE and config["native_wait_seconds"] == 90 and config["timeout_seconds"] == 90 and
                config["postprocess_limit_seconds"] == 15 and config["observation_only"] is False and config["inputs"]["expected_cpu_class"]["sha256"] == shared.CLASS_SHA,
                "Actual SDK004 strict plan differs")
        sdk_common = shared.module("pilot_sdk004_common", Path(request["hardware_sdk"]) / "experiments/ddconf/runtime_probe_common.py")
        cli = sdk_common.fingerprint(Path("/opt/batch/cli/bin/djob"))
        contract = contract_from_plan(config, files, cli)
        shared.runtime.validate_contract(contract, shared.runtime.Evidence(shared.audit, shared.audit.Resolver()))
        directory = cap.fresh(Path(cap.APP) / "runs/ddconf" / args.campaign / args.run_id)
        cap.fresh(request["submission_dir"], Path(cap.APP) / "runs")
        declaration = output / "pilot-declaration.json"
        save(declaration, {"schema_version": 1, "kind": "ns_exo_small_runtime_validation_declaration", "scope": request["scope"], "request": request, "actual_executions": 0})
        canonical = directory.parent / "runtime-evidence" / args.run_id / "runtime-execution.json"
        audit_plan = {"schema_version": 1, "kind": "ns_exo_large_run_audit_plan", "pilot_declaration": fp(declaration), "require_transfer_diagnostics": True,
                      "scope": "Small validation only; generic final_admission_sha256 identity is the original small certificate, not a joint large proof",
                      "expected_cohort": dict(cap.COHORT, mesh_format="petsc_hdf5", manifest_sha256=files["manifest"]["sha256"], final_admission_sha256=files["admission"]["sha256"]),
                      "scaling_layouts": ["4:1x4"], "runtime_contract": contract, "runs": [{"id": args.run_id, "directory": str(directory),
                      "expected": dict(case=request["case"], method="ras", phase="linear", profile="controlled", role="validation", ranks=4, threads_per_rank=1),
                      "runtime_evidence": {"execution_path": str(canonical)}}]}
        save(output / "pilot-audit-plan.json", audit_plan); files["final_plan"] = fp(output / "pilot-audit-plan.json")
        preview = output / "public-preview.json"
        step = cap.invoke(owner, cap.profiled(shared.public_command(request, files["manifest"], "dry-run"), files["profile"]), cap.APP, preview, 180, separate_stderr=True)
        result["commands"].append(step); require(step["passed"], "Actual public validation dry-run failed")
        meta = read(preview)
        require(meta["role"] == "validation" and meta["experiment_id"] == "E3" and meta["case"] == request["case"] and meta["phase"] == "linear" and meta["method"] == "ras" and
                meta["profile"] == "controlled" and meta["composition"] == "multiplicative" and meta["coarse_weight"] == 1 and
                meta["request"] == {"platform": "szcs", "ranks": 4, "threads_per_rank": 1} and
                meta["source"]["commit"] == cap.COHORT["source_commit"] and meta["source"]["clean"] is True and meta["executable"]["sha256"] == cap.COHORT["binary_sha256"] and
                meta["build"]["sha256"] == cap.COHORT["build_receipt_sha256"] and meta["mesh_inputs"]["cache_admission"]["sha256"] == files["admission"]["sha256"], "Actual public preview differs")
        proofs += [fp(hpreview), fp(preview), fp(declaration), files["final_plan"], fp(__file__), fp(shared.__file__), fp(cap.__file__)]
        proofs += [fp(path) for path in (shared.batch.__file__, shared.audit.__file__, shared.runtime.__file__, shared.runtime.external.__file__)]
        proofs += [dict(ref, path=str(Path(cap.APP) / ref["path"])) for ref in meta["inputs"]]
        require(time.monotonic() - started < LIMITS["prepare"], "Preparation deadline exhausted")
        plan = {"schema_version": 1, "kind": "ns_exo_small_runtime_pilot_preparation", "passed": True, "scope": request["scope"], "cohort": cap.COHORT,
                "request": request, "controller": fp(__file__), "declaration": fp(declaration), "input_fingerprints": proofs, "preparation_commands": result["commands"],
                "public_directory": str(directory), "runtime_execution_path": str(canonical), "public_command": shared.public_command(request, files["manifest"], "run"),
                "hardware_command": shared.hardware_command(request, output / "execution/hardware-probe"), "scheduler_submitted": False}
        save(output / "preparation.json", plan)
        return shared.review_native(request, fp(output / "preparation.json"), plan["controller"], output, owner, contract["observer_cli"])
    except BaseException as error:
        result["error"] = type(error).__name__ + ": " + str(error); save(output / "preparation-failed.json", result); return result


def main():
    parser = argparse.ArgumentParser(description=__doc__); sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("prepare"); p.add_argument("--project", type=Path, default=Path(cap.APP)); p.add_argument("--output", type=Path, required=True)
    p.add_argument("--campaign", required=True); p.add_argument("--run-id", default="ras-linear-001"); p.add_argument("--submission-dir", type=Path, required=True)
    for name in ("run", "_execute", "finalize"):
        p = sub.add_parser(name); p.add_argument("--preparation", type=Path, required=True)
        if name != "finalize": p.add_argument("--preparation-sha256", required=True)
        else:
            p.add_argument("--native-terminal", type=Path, required=True); p.add_argument("--native-terminal-sha256", required=True); p.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "prepare": result = prepare(args)
    elif args.action == "run": result = shared.run(args, validator=validate, entrypoint=__file__)
    elif args.action == "_execute": result = shared.execute_stage(args, validator=validate, allocation_check=allocation)
    else: result = shared.finalize(args, validator=validate, allocation_check=allocation, entrypoint=__file__)
    print(json.dumps({"passed": result["passed"], "kind": result["kind"], "scope": "small_P4_runtime_integration_only", "error": result.get("error")}))
    return 0 if result["passed"] else 1


if __name__ == "__main__": raise SystemExit(main())
