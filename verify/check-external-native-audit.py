#!/usr/bin/env python3
"""Small synthetic handshake controls; no CLI, worker, MPI or PDE execution."""
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("external_audit_fixture_batch", ROOT / "experiments/ddconf/numerics/large_batch_audit.py")
batch = importlib.util.module_from_spec(spec); spec.loader.exec_module(batch)
audit, runtime, tool = batch.audit, batch.hardware, batch.hardware.external


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(value, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode())
    return {**audit.fingerprint(path), "resolved_path": str(path.resolve())}


def fixture(root, mutate=lambda stage, value: None):
    def record(path, value, stage):
        value = copy.deepcopy(value); mutate(stage, value)
        fp = save(path, value)
        return fp, value
    app, job = root / "app", "12345"
    output = app / "runs/observe"
    native = output / "native-allocation"
    native.mkdir(parents=True)
    source_path = root / "observer-source.txt"
    source_path.write_text("source bytes only; never executed\n")
    source = {**audit.fingerprint(source_path), "resolved_path": str(source_path.resolve())}
    cli = {"path": "/opt/batch/cli/bin/djob", "resolved_path": "/opt/batch/cli/bin/djob", "bytes": tool.CLI_BYTES, "sha256": tool.CLI_SHA256}
    contract = {"native_capture_mode": tool.MODE, "isolation_policy": "native_exclusive_allocation_v1", "native_wait_seconds": 90,
                "observer_source": source, "observer_cli": cli, "expected_native_user": "nsls_chenrl"}
    mutate("contract", contract)
    submission_fp, _ = record(root / "native/submission.json", {"job_id": job, "status": "submitted"}, "submission")
    snapshot_fp, _ = record(native / "submission.json", {"job_id": job, "status": "submitted"}, "snapshot")
    allocation = native / "allocation.txt"; allocation.write_bytes(b"host1 4 4\n")
    allocation_fp = {**audit.fingerprint(allocation), "resolved_path": str(allocation.resolve())}
    worker = {"path": "/usr/bin/python3.9", "resolved_path": "/usr/bin/python3.9", "bytes": 123, "sha256": "e" * 64}
    config = {"schema_version": 2, "kind": "ns_exo_external_cpu_library_probe_config", "witness_protocol": tool.PROTOCOL,
              "scheduler_job_id": job, "ranks": 4, "nodes": 1, "app_commit": "a" * 40,
              "project": str(app), "output": str(output), "native_capture_mode": tool.MODE, "native_wait_seconds": 90,
              "isolation_policy": "native_exclusive_allocation_v1", "requested_native_submission": submission_fp["path"],
              "source_fingerprints": {"runtime_probe_observer.py": source},
              "inputs": {"worker_python": worker, "app_executable": source, "build_receipt": source, "profile": source, "loader_review": source},
              "unicode_scope": "bounded source intent 海"}
    intent = copy.deepcopy(config)
    request = {"schema_version": 2, "kind": "ns_exo_external_native_observation_request", "capture_mode": tool.MODE,
               "witness_protocol": tool.PROTOCOL, "request_nonce": "abcdef0123456789" * 2, "created_ns": 999999999999,
               "scheduler_job_id": job, "ranks": 4, "nodes": 1, "requested_native_submission": submission_fp["path"],
               "submission": submission_fp, "submission_snapshot": snapshot_fp,
               "allocation_file_observed": allocation_fp, "allocation_snapshot": allocation_fp,
               "source_intent": intent,
               "source_intent_sha256": hashlib.sha256(json.dumps(intent, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest(),
               "expected_observer_cli": cli}
    request_fp, request = record(native / "request.json", request, "request")
    native_fp, raw = record(native / "native.stdout", {"data": {"successData": [{"jobId": job, "state": "RUNNING", "user": "nsls_chenrl"}]}}, "raw")
    observer = {"host": "login-test", "pid": 1234, "uid": 1001, "user": "nsls_chenrl", "source": source, "cli": cli}
    capture = {"schema_version": 2, "kind": "ns_exo_native_allocation_query", "capture_mode": tool.MODE,
               "passed": True,
               "request": request_fp, "request_nonce": request["request_nonce"], "request_created_ns": request["created_ns"],
               "source_intent_sha256": request["source_intent_sha256"], "command": [cli["path"], "-ll", "-J", job],
               "observer": observer, "started_ns": 100, "finished_ns": 200}
    capture_fp, capture = record(native / "capture-execution.json", capture, "capture")
    observation = {"schema_version": 2, "kind": "ns_exo_native_allocation_observation", "capture_mode": tool.MODE,
                   "passed": True,
                   "request": request_fp, "request_nonce": request["request_nonce"], "request_created_ns": request["created_ns"],
                   "source_intent_sha256": request["source_intent_sha256"], "observer": observer, "collected_ns": 201,
                   "submission_snapshot": snapshot_fp, "allocation_snapshot": allocation_fp, "allocation_file_observed": allocation_fp,
                   "capture_execution": capture_fp, "raw_djob": native_fp,
                   "source_input_scope": {"shared_inputs_verified": sorted(key for key in intent["inputs"] if key != "worker_python"),
                                          "compute_local_not_rehashed": {"worker_python": worker}}}
    observation_fp, observation = record(native / "observation.json", observation, "response")
    config["inputs"].update(native_submission=submission_fp, native_observation=observation_fp, native_request=request_fp)
    config["config_sha256"] = "0" * 64  # injected audit cache; not source intent
    mutate("config", config)
    execution = {"native_submission": submission_fp}
    return contract, config, execution, observation, capture, raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    assert not args.output.exists()
    checks = []
    with tempfile.TemporaryDirectory(prefix="external-native-audit-") as temporary:
        base = Path(temporary)
        def check(name, mutation=lambda s, d: None, passed=False):
            data = fixture(base / name, mutation)
            ev = runtime.Evidence(audit, audit.Resolver())
            error, result = None, None
            try:
                tool.validate_contract_fields(data[0], data[1]["source_fingerprints"], ev)
                result = tool.validate(*data, ev)
                accepted = True
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as failure:
                accepted, error = False, type(failure).__name__ + ": " + str(failure)
            assert accepted is passed, (name, error, result)
            checks.append({"name": name, "passed": True, "handshake_accepted": accepted, "error": error})
            return result
        positive = check("source-intent-UTF8-and-unsynchronized-host-clocks", passed=True)
        assert positive["cross_host_clock_order_assumed"] is False and positive["compute_local_interpreter_rehashed_on_login"] is False
        def on(stage, operation):
            return lambda where, value: operation(value) if where == stage else None
        controls = [
            ("unknown-explicit-mode", "contract", lambda d: d.update(native_capture_mode="default")),
            ("wrong-native-policy", "contract", lambda d: d.update(isolation_policy="kernel_effective_cpuset_v1")),
            ("unreviewed-wait-budget", "contract", lambda d: d.update(native_wait_seconds=999)),
            ("unreviewed-cli-content", "contract", lambda d: d["observer_cli"].update(sha256="0" * 64)),
            ("missing-predeclared-account", "contract", lambda d: d.pop("expected_native_user")),
            ("request-short-nonce", "request", lambda d: d.update(request_nonce="a" * 31)),
            ("request-uppercase-nonce", "request", lambda d: d.update(request_nonce="A" * 32)),
            ("request-no-creation-event", "request", lambda d: d.update(created_ns=0)),
            ("request-other-job", "request", lambda d: d.update(scheduler_job_id="99999")),
            ("request-other-P", "request", lambda d: d.update(ranks=8)),
            ("request-boolean-N", "request", lambda d: d.update(nodes=True)),
            ("request-other-submission", "request", lambda d: d.update(requested_native_submission="/other/submission.json")),
            ("wrong-intent-hash", "request", lambda d: d.update(source_intent_sha256="0" * 64)),
            ("intent-drift-not-hash-only", "request", lambda d: d["source_intent"].update(app_commit="b" * 40)),
            ("config-value-vs-type-drift", "config", lambda d: d.update(nodes=True)),
            ("final-config-extra-native-field", "config", lambda d: d.update(unrecorded_override=True)),
            ("config-different-wait", "config", lambda d: d.update(native_wait_seconds=91)),
            ("config-missing-request-proof", "config", lambda d: d["inputs"].pop("native_request")),
            ("query-nonce-mismatch", "capture", lambda d: d.update(request_nonce="0" * 32)),
            ("query-creation-mismatch", "capture", lambda d: d.update(request_created_ns=1)),
            ("query-intent-mismatch", "capture", lambda d: d.update(source_intent_sha256="0" * 64)),
            ("query-different-command", "capture", lambda d: d["command"].__setitem__(-1, "99999")),
            ("query-events-reversed-on-login", "capture", lambda d: d.update(started_ns=300)),
            ("response-old-mode", "response", lambda d: d.update(capture_mode="in_allocation_cli_v1")),
            ("response-nonce-mismatch", "response", lambda d: d.update(request_nonce="0" * 32)),
            ("response-collected-before-query-end", "response", lambda d: d.update(collected_ns=1)),
            ("response-observer-source-drift", "response", lambda d: d["observer"]["source"].update(sha256="0" * 64)),
            ("response-other-observer-user", "response", lambda d: d["observer"].update(user="somebody")),
            ("response-other-observer-PID", "response", lambda d: d["observer"].update(pid=0)),
            ("response-local-interpreter-claim", "response", lambda d: d["source_input_scope"].update(compute_local_not_rehashed={})),
            ("response-shared-inputs-missing", "response", lambda d: d["source_input_scope"].update(shared_inputs_verified=[])),
            ("native-other-owner", "raw", lambda d: d["data"]["successData"][0].update(user="another")),
            ("native-other-job", "raw", lambda d: d["data"]["successData"][0].update(jobId="99999")),
            ("native-was-not-running", "raw", lambda d: d["data"]["successData"][0].update(state="PENDING")),
        ]
        for name, stage, operation in controls:
            check(name, on(stage, operation))
    save(args.output, {"schema_version": 1, "kind": "ns_exo_external_native_handshake_audit_fixture", "passed": True,
                       "scope": "synthetic small request/response facts and codec counterexamples only; no source-family, native resource, worker, main or PDE qualification",
                       "checks": checks, "new_processes_started": 0, "new_native_queries": 0, "new_MPI_or_PDE_executions": 0,
                       "source": audit.fingerprint(Path(tool.__file__))})
    print("PASS %d explicit external-handshake controls; no native query or compute" % len(checks))


if __name__ == "__main__":
    main()
