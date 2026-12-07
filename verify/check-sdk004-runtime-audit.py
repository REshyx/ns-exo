#!/usr/bin/env python3
"""SDK004 explicit source branch and closed actual native representation."""
import argparse
import copy
import importlib.util
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("sdk004_fixtures", ROOT / "verify/check-large-runtime-audit.py")
fixture = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixture)
audit, tool = fixture.audit, fixture.tool


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    assert not args.output.exists()
    checks = []
    raw_root = ROOT / "verify/fixtures/native-running-2186342"
    identities = audit.read(raw_root / "identity.json")
    for row in identities["files"]:
        assert tool.content(audit.fingerprint(raw_root / row["name"]), row)
    running, submitted, terminal = [audit.read(raw_root / name) for name in ("native.stdout", "submission.json", "terminal.stdout")]
    job = running["data"]["successData"][0]
    hosts = [row["execNode"] for row in job["resGroups"][0]["nodeResUsages"]]
    job_id = str(job["jobId"])
    actual = tool.native_allocation(submitted, running, 4, 1, job_id, hosts, terminal_required=False, allow_running_core_omission=True)
    assert "affResource" not in actual["resGroups"][0]["resReq"]
    for name, raw, new_rule in (("SDK003-preserves-actual005-rejection", running, False), ("FAILED-terminal-is-not-replacement-qualification", terminal, True)):
        try:
            tool.native_allocation(submitted, raw, 4, 1, job_id, hosts, terminal_required=False, allow_running_core_omission=new_rule)
            raise AssertionError("Unexpected actual schema acceptance")
        except ValueError:
            checks.append({"name": name, "passed": True, "original005_qualification_passed": False})
    checks.append({"name": "actual005-RUNNING-resource-representation-under-explicit-new-rule", "passed": True,
                   "resource_facts_only": True, "original_attempt_passed": False, "raw_not_mutated": "affResource" not in job["resGroups"][0]["resReq"]})
    for name, change in (
        ("present-core2-contradiction", lambda d: d["resGroups"][0]["resReq"].update(affResource={"core": 2})),
        ("present-empty-affinity-contradiction", lambda d: d["resGroups"][0]["resReq"].update(affResource={})),
        ("present-bool-core-contradiction", lambda d: d["resGroups"][0]["resReq"].update(affResource={"core": True})),
        ("missing-positive-native-flag", lambda d: d.pop("hasResourceAffinityReq")),
        ("known-false-native-flag", lambda d: d.update(hasResourceAffinityReq=False)),
        ("different-actual-cpu-allocation", lambda d: d["resGroups"][0]["resAlloc"].update(cpu=2)),
        ("different-actual-memory", lambda d: d["resGroups"][0]["resAlloc"].update(mem=999)),
        ("different-literal-core-shape", lambda d: d["resGroups"][0].update(affinityRequest=["cpu[count=1]"])),
        ("not-exclusive", lambda d: d.update(exclusive=False)),
    ):
        changed = copy.deepcopy(running); change(changed["data"]["successData"][0])
        try:
            tool.native_allocation(submitted, changed, 4, 1, job_id, hosts, terminal_required=False, allow_running_core_omission=True)
            raise AssertionError(name)
        except ValueError:
            checks.append({"name": name, "passed": True})
    with tempfile.TemporaryDirectory(prefix="sdk004-runtime-") as temporary:
        base = Path(temporary)
        def missing(stage, value):
            if stage == "external-running":
                row = value["data"]["successData"][0]
                row["resGroups"][0]["resReq"].pop("affResource", None)
                row["hasResourceAffinityReq"] = True
        def run(name, additional=lambda s, d: None, passed=False):
            def mutate(stage, value):
                missing(stage, value); additional(stage, value)
            data = fixture.fixture(base / name, mutate, external_mode=True, unknown_mask=True, sdk004=True)
            result = tool.audit_runtime(audit, audit.Resolver(), *data)
            assert result["passed"] is passed and result["performance_qualified"] is passed, (name, result)
            checks.append({"name": name, "passed": True, "synthetic_contract_accepted": result["passed"], "errors": result["errors"]})
        run("SDK004-source-selects-complete-omitted-core-representation", passed=True)
        run("missing-marker-rejected", lambda s, d: d.pop("core_request_evidence_source", None) if s == "external-response" else None)
        run("wrong-marker-rejected", lambda s, d: d.update(core_request_evidence_source="made-up") if s == "external-response" else None)
        run("known-resource-contradiction-is-not-overridden", lambda s, d: d["data"]["successData"][0]["resGroups"][0]["resReq"].update(affResource={"core": 2}) if s == "external-running" else None)
        run("no-main-CPU-coverage-no-qualification", lambda s, d: d["rank_records"][0]["topology"][0].update(socket=9) if s == "main-launch" else None)
        def terminal_omission(stage, value):
            if stage == "terminal":
                row = value["data"]["successData"][0]
                row["resGroups"][0]["resReq"].pop("affResource", None)
                row["hasResourceAffinityReq"] = True
        run("terminal-omission-linked-to-verified-running-proof", terminal_omission, passed=True)
        def bad_terminal(stage, value):
            terminal_omission(stage, value)
            if stage == "terminal": value["data"]["successData"][0]["hasResourceAffinityReq"] = False
        run("terminal-known-affinity-conflict-rejected", bad_terminal)
        def terminal_cpu_conflict(stage, value):
            terminal_omission(stage, value)
            if stage == "terminal": value["data"]["successData"][0]["resGroups"][0]["resAlloc"]["cpu"] = 2
        run("terminal-actual-allocation-conflict-rejected", terminal_cpu_conflict)
        data = fixture.fixture(base / "direct-terminal-proof-controls", terminal_omission, external_mode=True, unknown_mask=True, sdk004=True)
        execution = audit.read(Path(data[1]["execution_path"]))
        cfg = audit.read(Path(execution["probe_config"]["path"]))
        native = audit.read(Path(cfg["inputs"]["native_observation"]["path"]))
        end = audit.read(Path(execution["native_terminal"]["path"]))
        original_submitted = audit.read(Path(execution["native_submission"]["path"]))
        proof = {"job_id": "12345", "observation": cfg["inputs"]["native_observation"], "raw_djob": native["raw_djob"],
                 "raw_native": audit.read(Path(native["raw_djob"]["path"]))}
        for name, supplied in (("terminal-unknown-RUNNING-proof-rejected", None), ("terminal-other-job-RUNNING-proof-rejected", {**proof, "job_id": "99999"})):
            try:
                tool.native_allocation(original_submitted, end, 4, 1, "12345", ["synthetic-host"], allow_running_core_omission=True, verified_running_proof=supplied)
                raise AssertionError(name)
            except ValueError:
                checks.append({"name": name, "passed": True})
    fixture.save(args.output, {"schema_version": 1, "kind": "ns_exo_sdk004_native_representation_audit_fixture", "passed": True,
        "scope": "closed actual005 resource metadata plus synthetic explicit SDK004 full-contract counterexamples; original005 remains failed, no new job/PDE/hardware qualification",
        "checks": checks, "actual_closed_identity": audit.fingerprint(raw_root / "identity.json"),
        "actual005_qualification_passed": False, "new_native_queries": 0, "new_MPI_or_PDE_executions": 0,
        "source": audit.fingerprint(Path(tool.__file__))})
    print("PASS %d SDK004 actual-resource/source/main checks; no execution" % len(checks))


if __name__ == "__main__":
    main()
