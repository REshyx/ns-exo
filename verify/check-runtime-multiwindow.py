#!/usr/bin/env python3
"""Check every sampler envelope; optional cold hardware-only failed-hand replay."""
import argparse
import collections
import copy
import importlib.util
import json
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value)
    return value


fixture = load("multiwindow_fixtures", ROOT / "verify/check-large-runtime-audit.py")
batch, audit, runtime = fixture.batch, fixture.audit, fixture.tool


def cold(index):
    resolver = audit.Resolver([index]); evidence = runtime.Evidence(audit, resolver)
    app = "/home/share/nsls_chenrl/ns-exo-port-20261119/campaigns/ddconf-large-stabmetric-v1-20261120/ns-exo"
    prefix = app + "/runs/ddconf/controls/linear-p128-hand-001/"
    native = app + "/runs/ddconf/submissions/linear-p128-hand-001/independent-observation-001/"
    def capture(path):
        ref = evidence.capture(path); return ref, evidence.json(ref)
    plan_ref, plan = capture(prefix + "preparation.json")
    _, audit_plan = capture(plan["request"]["files"]["final_plan"]["path"])
    contract = audit_plan["runtime_contract"]
    config_ref, config = capture(prefix + "execution/hardware-probe/config.json")
    result_ref, result = capture(prefix + "execution/hardware-probe/result.json")
    launch_ref, launch = capture(prefix + "execution/hardware-probe/launch/launch-evidence.json")
    assert config_ref["sha256"] == "fdd11d6db402863dfdc9fea7d01efa8e251197c996e3c677b49308641bf6fb6c"
    assert result_ref["sha256"] == "fc8c78875ef70cc83a0772c14b9a0d135923e0458256f36af5d87ae00cf97c44"
    assert launch_ref["sha256"] == "9a7aae8208775433937675b2b6a6e56aa977003e536995c76aab4532cfdb647c"
    expected, review = runtime.validate_contract(contract, evidence)
    ranks, hosts, elections, windows = [], [], [], []
    for name, ref in result["artifacts"].items():
        if name.startswith("worker-records/") and name.endswith(".json"):
            value = evidence.json(ref)
            if Path(name).name.startswith("rank-"): ranks.append(value)
            elif Path(name).name.startswith("host-"): hosts.append(value)
            elif Path(name).name.startswith("election-"): elections.append({"record": value, "fingerprint": ref})
        if name.startswith("launch/runtime-affinity-") and name.endswith(".json"):
            windows.append((ref, evidence.json(ref)))
    aggregate = [entry for _, window in windows for entry in window["ranks"]]
    assert collections.Counter(runtime.signature(x) for x in aggregate) == collections.Counter(runtime.signature(x) for x in launch["runtime_rank_records"])
    assert len(windows) == 2 and len(aggregate) == 256 and collections.Counter(x["rank"] for x in aggregate) == {r: 2 for r in range(128)}
    config["config_sha256"] = config_ref["sha256"]
    observed = runtime.recheck_probe(config, result, launch, ranks, hosts, elections, contract, expected, review, evidence)
    execution = {"native_submission": config["inputs"]["native_submission"]}
    native_ref = runtime.native_probe_observation(config, launch, execution, evidence, 128, 1, "2187175", observed["hosts"], allow_running_core_omission=True)
    value = evidence.json(native_ref)
    handshake = runtime.external.validate(contract, config, execution, value, evidence.json(value["capture_execution"]), evidence.json(value["raw_djob"]), evidence)
    terminal_ref, terminal = capture(native + "native-001.stdout")
    assert terminal_ref["sha256"] == "e19d0832fe1e4b7670f042926f3870184e11b05b22f64d9b13b833d608029540"
    row = terminal["data"]["successData"][0]; assert row["state"] == "FAILED" and row["jobExitCode"] == 1
    _, original = capture(prefix + "execution/solver-execution.json")
    assert original["passed"] is False and len(original["commands"]) == 1 and "Complete actual runtime-affinity" in original["error"]
    _, old_final = capture(native + "linear-final-001.json"); assert old_final["passed"] is False
    assert evidence.unchanged()
    return {"scope": "original 2187175 hardware observation only, reconstructed from every raw window; no main/PDE or original-gate promotion",
            "hardware_observation_reconstructed": True, "raw_windows": [x[0] for x in windows], "runtime_envelopes": len(aggregate), "ranks": 128,
            "hosts": observed["hosts"], "kernel_status": observed["kernel_cpuset_status"], "external_handshake_rechecked": bool(handshake),
            "original_preparation": plan_ref, "original_terminal": terminal_ref, "original_native_state": row["state"],
            "original_controller_passed": False, "original_final_passed": False, "main_attempted": False, "PDE_passed": None,
            "performance_qualified": False, "no_runtime_PID_invented": all("pid" not in x for x in aggregate), "evidence_files": len(evidence.seen)}


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--actual-index", type=Path); args = parser.parse_args(); assert not args.output.exists()
    checks = []
    def twice(stage, d):
        if stage in {"probe-launch", "main-launch"}: d["runtime_rank_records"] += copy.deepcopy(d["runtime_rank_records"])
    def run_case(root, mutation):
        contract, entry, main_launch, directory, cohort = fixture.fixture(root, mutate=mutation, external_mode=True, sdk004=True, unknown_mask=True)
        return runtime.audit_runtime(audit, audit.Resolver(), contract, entry, main_launch, directory, cohort)
    with tempfile.TemporaryDirectory(prefix="runtime-multiwindow-") as temp:
        root = Path(temp)
        result = run_case(root / "single", lambda *_: None); assert result["passed"]
        checks.append({"name": "legacy single window unchanged", "passed": True})
        result = run_case(root / "multi", twice); assert result["passed"] and result["performance_qualified"]
        checks.append({"name": "both probe and main validate every legitimate envelope", "passed": True})
        bad = [("hidden early CPU", lambda d: d["runtime_rank_records"][0]["samples"][0].update(cpus=[99])),
               ("hidden late CPU", lambda d: d["runtime_rank_records"][-1]["samples"][0].update(cpus=[99])),
               ("hidden bad context", lambda d: d["runtime_rank_records"][0]["process_context"]["status_masks"].update(Cpus_allowed_list="99")),
               ("hidden empty samples", lambda d: d["runtime_rank_records"][0].update(samples=[])),
               ("hidden empty context", lambda d: d["runtime_rank_records"][0].update(process_context={})),
               ("hidden foreign host", lambda d: d["runtime_rank_records"][0].update(host="foreign")),
               ("hidden outside interval", lambda d: d["runtime_rank_records"][0]["samples"][0].update(time_ns=1)),
               ("missing logical rank", lambda d: d.update(runtime_rank_records=[x for x in d["runtime_rank_records"] if x["rank"] != 3])),
               ("boolean runtime rank", lambda d: d["runtime_rank_records"][0].update(rank=False)),
               ("duplicate startup process", lambda d: d["rank_records"].append(copy.deepcopy(d["rank_records"][0])))]
        for label, operation in bad:
            for target in ("probe-launch", "main-launch"):
                def mutation(stage, d, operation=operation, target=target):
                    twice(stage, d)
                    if stage == target: operation(d)
                result = run_case(root / (label.replace(" ", "-") + target), mutation)
                assert not result["passed"], label + target
                checks.append({"name": target + ": " + label, "passed": True})
    actual = cold(args.actual_index) if args.actual_index else None
    fixture.save(args.output, {"schema_version": 1, "kind": "ns_exo_multiwindow_runtime_consumer_checks", "passed": True,
        "checks": checks, "scope": "synthetic envelope rejection tests; optional original failed-job hardware cold replay only",
        "actual_hand_hardware_replay": actual, "source": audit.fingerprint(Path(runtime.__file__)), "new_native_operations": 0, "new_MPI_launches": 0})
    print(json.dumps({"passed": True, "checks": len(checks), "actual_hardware_replay": bool(actual), "original_failed_hand_promoted": False}))


if __name__ == "__main__": main()
