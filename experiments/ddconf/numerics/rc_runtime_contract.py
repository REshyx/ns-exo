#!/usr/bin/env python3
"""Bind a new RC strict contract to two actual SDK004 make_plan originals.

No probe, native query or solver is run. The unchanged SDK004 code and old
strict protocol are reused, while the new source-registered loader review and
actual current-APP source fingerprints replace their old-APP counterparts.
"""
import argparse
import copy
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("rc_contract_original_materializer", HERE / "large_final_audit_plan.py")
core = importlib.util.module_from_spec(spec); spec.loader.exec_module(core)
BASE_SHA = "eb49846af20cb94109f75ca89e70e4ba48ef423969ee915eb4eb6a8dcc29956d"


def construct(base, plans, root, cohort, build_fp, build):
    require = core.require
    require(base.get("mode") == "require_performance" and base.get("isolation_policy") == "native_exclusive_allocation_v1" and
            base.get("native_capture_mode") == core.hardware.external.MODE and base.get("native_wait_seconds") == 90 and
            base.get("expected_native_user") == "nsls_chenrl" and base.get("UCX_TLS") == "tcp,sm,self" and base.get("threads_per_rank") == 1,
            "Original strict SDK004 protocol cannot change")
    require(core.hardware.external_source_review(base["probe_source_fingerprints"])["name"] == "sdk004-5d706cbc", "Only the original reviewed SDK004 is in scope")
    selected = getattr(core.rc_policy, "CANDIDATE_LOADER_REVIEW", None)
    require(core.audit.valid_fp(selected), "Current candidate loader review is not registered")
    require(len(plans) == 2, "Actual P128 and P256 make_plan originals required")
    sources, common_inputs = None, None
    for p, plan in zip((128, 256), plans):
        config = plan.get("config", {})
        require(plan.get("kind") == "ns_exo_external_runtime_probe_plan" and plan.get("schema_version") == 2 and plan.get("passed") is True and
                plan.get("scheduler_submission") is False and plan.get("requires_native_allocation") is True,
                "Actual SDK004 plan-only schema required")
        require(config.get("project") == str(root) and config.get("app_commit") == cohort["source_commit"] and
                config.get("ranks") == p and type(config["ranks"]) is int and config.get("nodes") == p // 128 and
                config.get("isolation_policy") == base["isolation_policy"] and config.get("native_capture_mode") == base["native_capture_mode"] and
                config.get("native_wait_seconds") == 90 and config.get("observation_only") is False and config.get("ucx_tls") == "tcp,sm,self",
                "SDK004 current APP/P/layout or strict protocol differs")
        require(config.get("timeout_seconds") == 120 and config.get("postprocess_limit_seconds") == (60 if p == 128 else 90),
                "Keep the reviewed finite P-specific probe limits")
        inputs = config.get("inputs", {})
        for key, expected in (("profile", base["profile"]), ("loader_review", selected), ("expected_cpu_class", base["expected_cpu_class"]),
                              ("build_receipt", build_fp), ("app_executable", dict(build["executable"], path=str(root / "ns_fem")))):
            require(core.hardware.identity(inputs.get(key), expected), "SDK004 input differs: " + key)
        stable = {key: inputs[key] for key in ("profile", "loader_review", "expected_cpu_class", "build_receipt", "app_executable", "worker_python")}
        if sources is None:
            sources, common_inputs = config["source_fingerprints"], stable
        else:
            require(sources == config.get("source_fingerprints") and common_inputs == stable,
                    "P128/P256 plan common input or source fingerprints differ")
        command = plan.get("command", [])
        require(command == [str(root / "experiments/ddconf/platforms/launch.sh"), "szcs", str(p), inputs["worker_python"]["resolved_path"],
                            config["source_fingerprints"]["runtime_probe_worker.py"]["path"], "--config", str(Path(config["output"]) / "config.json"),
                            "--config-sha256", "{CONFIG_SHA256}"], "SDK004 planned command differs")
    contract = copy.deepcopy(base)
    contract["loader_review"] = copy.deepcopy(selected)
    contract["probe_source_fingerprints"] = copy.deepcopy(sources)
    expected, review = core.hardware.validate_contract(contract, core.hardware.Evidence(core.audit, core.audit.Resolver()))
    require(all(plan["config"].get("expected_cpu_class") == expected and plan["config"].get("libraries") == review.get("seven_libraries")
                for plan in plans), "Actual SDK004 expected class or library map differs from fixed originals")
    binding = core.rc_runtime_application(contract, review, root, cohort, build_fp, build)
    return contract, binding


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-contract", type=Path, required=True)
    parser.add_argument("--base-contract-sha256", required=True)
    parser.add_argument("--probe-plan128", type=Path, required=True)
    parser.add_argument("--probe-plan128-sha256", required=True)
    parser.add_argument("--probe-plan256", type=Path, required=True)
    parser.add_argument("--probe-plan256-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True, help="Fresh current-APP runs directory")
    args = parser.parse_args()
    selected = core.rc_policy.registered()
    core.require(args.base_contract_sha256 == BASE_SHA, "Use the original pinned strict contract as protocol source")
    before = []
    def pinned(path, sha):
        record, value = core.pinned(path, sha); before.append(record); return value
    base = pinned(args.base_contract, args.base_contract_sha256)
    plans = [pinned(args.probe_plan128, args.probe_plan128_sha256), pinned(args.probe_plan256, args.probe_plan256_sha256)]
    root = Path(plans[0]["config"]["project"]).resolve()
    core.require(args.output.is_absolute() and args.output.resolve().is_relative_to(root / "runs") and not args.output.exists(), "Fresh current APP runs output required")
    build_fp = core.small_fingerprint(root / "build/ddconf-build.json"); build = core.proof(build_fp); before.append(build_fp)
    binary = core.small_fingerprint(root / "ns_fem"); before.append(binary)
    core.require(binary["sha256"] == selected["cohort"]["binary_sha256"] and core.audit.same_file(binary, build["executable"]), "Actual current binary differs")
    contract, binding = construct(base, plans, root, selected["cohort"], build_fp, build)
    core.require(all(core.audit.same_file(ref, core.small_fingerprint(ref["path"])) for ref in before), "Contract construction inputs changed")
    args.output.mkdir(parents=True)
    core.save(args.output / "runtime-contract.json", contract)
    result = {"schema_version": 1, "kind": "ns_exo_rc_strict_runtime_contract_construction", "passed": True,
              "scope": "actual current-APP SDK004 make_plan plus metadata contract binding only; no compute or runtime qualification",
              "cohort": selected["cohort"], "inputs": before, "current_application_binding": binding,
              "contract": core.small_fingerprint(args.output / "runtime-contract.json"),
              "generator": core.small_fingerprint(Path(__file__)), "new_MPI": 0, "native_queries": 0, "submissions": 0,
              "compute_qualified": False, "performance_qualified": False}
    core.save(args.output / "construction.json", result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__": main()
