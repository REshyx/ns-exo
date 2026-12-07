#!/usr/bin/env python3
"""SDK003 synthetic source/handshake/main-coverage integration, no execution."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("sdk003_runtime_fixtures", ROOT / "verify/check-large-runtime-audit.py")
fixture = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixture)
audit, tool = fixture.audit, fixture.tool


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    assert not args.output.exists()
    checks = []
    with tempfile.TemporaryDirectory(prefix="sdk003-runtime-audit-") as temporary:
        base = Path(temporary)
        def check(name, mutate=lambda s, d: None, passed=False, qualified=False, observation=False):
            data = fixture.fixture(base / name, mutate, external_mode=True, unknown_mask=True, observation=observation)
            result = tool.audit_runtime(audit, audit.Resolver(), *data)
            assert result["passed"] is passed and result["performance_qualified"] is qualified, (name, result)
            checks.append({"name": name, "passed": True, "synthetic_contract_accepted": result["passed"], "synthetic_performance_qualified": result["performance_qualified"], "errors": result["errors"]})
            return result
        accepted = check("explicit-reviewed-sdk003-native-main-contract", passed=True, qualified=True)
        assert accepted["external_native_observer"]["capture_mode"] == "external_login_observer_v1"
        assert accepted["external_native_observer"]["cross_host_clock_order_assumed"] is False
        check("observation-only-no-performance", passed=True, observation=True)
        def on(stage, change):
            return lambda current, value: change(value) if stage == current else None
        controls = [
            ("sdk003-not-auto-whitelisted-as-sdk002", "contract", lambda d: [d.pop(key) for key in ("native_capture_mode", "native_wait_seconds", "observer_source", "observer_cli", "expected_native_user")]),
            ("external-policy-not-implicit", "contract", lambda d: d.update(isolation_policy="kernel_effective_cpuset_v1")),
            ("observer-declaration-source-drift", "contract", lambda d: d.update(observer_source={**d["observer_source"], "sha256": "0" * 64})),
            ("unreviewed-producer", "config", lambda d: d["source_fingerprints"].update(extra=d["source_fingerprints"]["runtime_probe.py"])),
            ("request-other-native-job", "external-request", lambda d: d.update(scheduler_job_id="99999")),
            ("request-stale-fp-in-response", "external-response", lambda d: d["request"].update(sha256="0" * 64)),
            ("request-source-intent-drift", "external-request", lambda d: d["source_intent"].update(app_commit="b" * 40)),
            ("request-bad-canonical-sha", "external-request", lambda d: d.update(source_intent_sha256="0" * 64)),
            ("worker-native-request-not-closed", "worker", lambda d: d["inputs_after"].pop("native_request")),
            ("query-nonce-other-attempt", "external-query", lambda d: d.update(request_nonce="0" * 32)),
            ("query-created-event-other-attempt", "external-query", lambda d: d.update(request_created_ns=1)),
            ("query-other-observer-pid", "external-query", lambda d: d["observer"].update(pid=1)),
            ("response-other-observer-user", "external-response", lambda d: d["observer"].update(user="foreign")),
            ("raw-running-job-other-user", "external-running", lambda d: d["data"]["successData"][0].update(user="foreign")),
            ("query-retained-owned-child", "external-query", lambda d: d["owned_cleanup"].update(passed=False, remaining_running=[{"pid": 1}])),
            ("source-worker-python-scope-misreported", "external-response", lambda d: d["source_input_scope"].update(compute_local_not_rehashed={})),
            ("main-another-allocation", "main-launch", lambda d: d["scheduler"].update(job_id="99999")),
            ("main-unwitnessed-core", "main-launch", lambda d: d["rank_records"][0]["topology"][0].update(socket=9)),
            ("native-known-affinity-conflict", "external-running", lambda d: d["data"]["successData"][0]["resGroups"][0]["resReq"].update(affResource={"core": 2})),
            ("SDK3-missing-affResource-stays-rejected", "external-running", lambda d: d["data"]["successData"][0]["resGroups"][0]["resReq"].pop("affResource")),
        ]
        for name, stage, change in controls:
            check(name, on(stage, change))
        # A new producer map cannot be inferred from the mere protocol string.
        legacy_data = fixture.fixture(base / "old-source-under-new-mode", unknown_mask=True)
        contract = copy.deepcopy(legacy_data[0])
        contract.update(native_capture_mode=tool.external.MODE, native_wait_seconds=90, observer_source={"path": "missing"},
                        observer_cli={"path": "missing"}, expected_native_user="nsls_chenrl")
        try:
            tool.validate_contract(contract, tool.Evidence(audit, audit.Resolver()))
            raise AssertionError("Old source accepted under new source protocol")
        except ValueError:
            checks.append({"name": "SDK002-not-relabelled-as-SDK003", "passed": True})
    fixture.save(args.output, {"schema_version": 1, "kind": "ns_exo_sdk003_runtime_audit_fixture", "passed": True,
        "scope": "bounded synthetic source/CPU/native/main-coverage protocol controls; no actual job, native query, worker, PDE or hardware qualification",
        "reviewed_utility_source_commit": "9510a763aaf57a3bc13bceb369609e26b3f261e5", "checks": checks,
        "new_native_queries": 0, "new_MPI_or_PDE_executions": 0,
        "sources": [audit.fingerprint(Path(__file__)), audit.fingerprint(Path(tool.__file__)), audit.fingerprint(Path(tool.external.__file__))]})
    print("PASS %d SDK003 source/handshake/main protocol controls; no execution" % len(checks))


if __name__ == "__main__":
    main()
