#!/usr/bin/env python3
"""Independently replay a closed small external CPU/native probe, no queries.

A passed probe replay is never main CPU coverage, PDE or scaling acceptance.
"""
import argparse
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("external_probe_replay_batch", HERE / "large_batch_audit.py")
batch = importlib.util.module_from_spec(spec); spec.loader.exec_module(batch)
audit, runtime = batch.audit, batch.hardware


def replay(args):
    resolver = audit.Resolver(args.archive_index)
    evidence = runtime.Evidence(audit, resolver)
    references = {name: evidence.capture(str(getattr(args, name))) for name in ("config", "result", "launch", "native_terminal")}
    config, original, launch = [evidence.json(references[name]) for name in ("config", "result", "launch")]
    native_fp = config["inputs"]["native_observation"]
    native = evidence.json(native_fp)
    contract = {"schema_version": 1, "kind": "ns_exo_final_runtime_contract", "mode": "require_performance", "probe_schema_version": 2,
                "witness_protocol": runtime.PROTOCOL, "isolation_policy": "native_exclusive_allocation_v1",
                "native_capture_mode": runtime.external.MODE, "native_wait_seconds": 90,
                "UCX_TLS": "tcp,sm,self", "threads_per_rank": 1, "profile": config["inputs"]["profile"], "loader_review": config["inputs"]["loader_review"],
                "expected_cpu_class": config["inputs"]["expected_cpu_class"], "probe_source_fingerprints": config["source_fingerprints"],
                "observer_source": config["source_fingerprints"]["runtime_probe_observer.py"], "observer_cli": native["observer"]["cli"],
                "expected_native_user": args.expected_native_user}
    runtime.require(contract["expected_cpu_class"]["sha256"] == args.expected_cpu_class_sha256 and
                    contract["profile"]["sha256"] == args.profile_sha256 and contract["loader_review"]["sha256"] == args.loader_review_sha256,
                    "Actual probe differs from the explicitly predeclared class/profile/review")
    expected, review = runtime.validate_contract(contract, evidence)
    ranks, witnesses, elections = [], [], []
    for name, fp in original["artifacts"].items():
        if name.startswith("worker-records/") and name.endswith(".json"):
            value = evidence.json(fp)
            if Path(name).name.startswith("rank-"): ranks.append(value)
            elif Path(name).name.startswith("host-"): witnesses.append(value)
            elif Path(name).name.startswith("election-"): elections.append({"record": value, "fingerprint": fp})
            else: raise ValueError("Unexpected retained worker diagnostic")
    config["config_sha256"] = references["config"]["sha256"]
    observed = runtime.recheck_probe(config, original, launch, ranks, witnesses, elections, contract, expected, review, evidence)
    selected = runtime.external_source_review(contract["probe_source_fingerprints"])
    runtime.require(observed["job_id"] == args.job_id, "Actual probe belongs to another declared native job")
    execution = {"native_submission": config["inputs"]["native_submission"]}
    checked_native = runtime.native_probe_observation(config, launch, execution, evidence, observed["ranks"], observed["nodes"], args.job_id, observed["hosts"],
                        allow_running_core_omission=selected["running_core_omission"])
    raw_running = evidence.json(native["raw_djob"])
    handshake = runtime.external.validate(contract, config, execution, native, evidence.json(native["capture_execution"]), raw_running, evidence)
    running_proof = {"job_id": args.job_id, "observation": checked_native, "raw_djob": native["raw_djob"], "raw_native": raw_running}
    terminal = evidence.json(references["native_terminal"])
    actual = runtime.native_allocation(evidence.json(execution["native_submission"]), terminal, observed["ranks"], observed["nodes"], args.job_id, observed["hosts"],
                        allow_running_core_omission=selected["running_core_omission"],
                        verified_running_proof=running_proof if selected["running_core_omission"] else None)
    declaration = audit.read(args.declaration)["frozen_application"]
    build = evidence.json(config["inputs"]["build_receipt"])
    runtime.require(config["app_commit"] == declaration["source_commit"] and
                    config["inputs"]["app_executable"]["sha256"] == declaration["binary_sha256"] and
                    config["inputs"]["build_receipt"]["sha256"] == declaration["build_receipt_sha256"] and
                    build["source_files"]["sha256"] == declaration["numerical_source_sha256"] and
                    build["dependencies"]["actual_libpetsc"]["sha256"] == declaration["actual_libpetsc_sha256"],
                    "Observed application identity differs from the reviewed frozen declaration")
    runtime.require(observed["homogeneous"] and observed["expected_matches"] and original["hardware_qualification_passed"] is True and
                    original["isolation_evidence"]["passed"] is True and evidence.unchanged(), "Small actual resource qualification did not close")
    omitted_terminal = "affResource" not in actual["resGroups"][0]["resReq"]
    return {"schema_version": 1, "kind": "ns_exo_external_probe_independent_small_resource_audit", "passed": True,
        "scope": "closed same-job small CPU/library/native-observer resource qualification; no main-solver CPU coverage, PDE or scaling acceptance",
        "actual_job_id": args.job_id, "native_terminal_state": actual["state"], "actual_ranks": observed["ranks"], "actual_hosts": observed["hosts"],
        "small_probe_hardware_qualification_passed": True, "kernel_cpuset_status": observed["kernel_cpuset_status"],
        "isolation_policy": contract["isolation_policy"], "observed_cpu_classes": observed["classes"], "reviewed_probe_implementation": selected["name"],
        "native_core_request_evidence_source": native.get("core_request_evidence_source"),
        "terminal_core_request_scope": {"redundant_affResource_absent": omitted_terminal,
            "evidence_source": "same_job_verified_RUNNING_and_terminal_actual_core_allocation" if omitted_terminal else "terminal_explicit_affResource_core1",
            "verified_running_observation": checked_native, "verified_running_raw": native["raw_djob"], "affResource_invented": False},
        "external_handshake": handshake, "same_job_main_cpu_coverage_observed": False, "main_PDE_executions": 0, "performance_scaling_qualified": False,
        "new_native_queries": 0, "new_MPI_or_PDE_executions": 0, "starts_child_processes": False,
        "original_small_evidence_unchanged": True, "small_files_read": len(evidence.seen), "small_bytes_read": evidence.total,
        "proofs": {**references, "native_observation": checked_native, "declaration": audit.fingerprint(args.declaration)},
        "archive_indices": resolver.indices, "auditor_sources": [audit.fingerprint(Path(__file__)), audit.fingerprint(Path(runtime.__file__)), audit.fingerprint(Path(runtime.external.__file__))]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("config", "result", "launch", "native-terminal"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--archive-index", type=Path, action="append", default=[])
    parser.add_argument("--job-id", required=True)
    parser.add_argument("--expected-native-user", required=True)
    parser.add_argument("--expected-cpu-class-sha256", required=True)
    parser.add_argument("--profile-sha256", default="a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948")
    parser.add_argument("--loader-review-sha256", default="d172aac1013d8ef78f77c43dee2442478cfc21adc895c35d1679b79e8db1444d")
    parser.add_argument("--declaration", type=Path, default=HERE.parent / "plans/large-stabmetric-v1-first-pass.json")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists(): parser.error("Use a new audit path; prior failures/observations are immutable")
    try:
        result = replay(args)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        result = {"schema_version": 1, "kind": "ns_exo_external_probe_independent_small_resource_audit", "passed": False,
                  "error": type(error).__name__ + ": " + str(error), "actual_job_id": args.job_id,
                  "main_PDE_executions": 0, "performance_scaling_qualified": False}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False); stream.write("\n")
    print(json.dumps({"output": str(args.output), "passed": result["passed"], "scope": result.get("scope"), "error": result.get("error")}))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
