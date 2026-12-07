#!/usr/bin/env python3
"""Typed pilot/large separation and shared execution adapter controls; no MPI."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/ddconf"))
import small_runtime_pilot as pilot


def main():
    p = argparse.ArgumentParser(description=__doc__); p.add_argument("--output", type=Path, required=True); args = p.parse_args()
    checks = []
    def check(name, value):
        if not value: raise AssertionError(name)
        checks.append({"name": name, "passed": True})
    def reject(name, fn):
        try: fn()
        except (ValueError, OSError, KeyError, TypeError): check(name, True)
        else: raise AssertionError("Accepted " + name)
    request = dict(project=pilot.cap.APP, cohort=pilot.cap.COHORT, ranks=4, nodes=1, method="ras", phase="linear", case="y30-ts-cache", experiment="E3",
        role="validation", profile_name="controlled", composition="multiplicative", coarse_weight=1, extra_argv=[], resources=pilot.RESOURCES,
        deadlines=pilot.LIMITS, linear_prerequisite_id=None, expected_native_user="nsls_chenrl", scope="small_P4_runtime_integration_only", node_list="!cn12062",
        campaign="fixture-only-not-executed", run_id="ras-linear-001", plan_id="ras-linear-001")
    pilot.guard(request); check("fixed validation-only protocol accepted without any preparation", True)
    for name, change in [("formal role", lambda d: d.update(role="formal")), ("E5 scope", lambda d: d.update(experiment="E5")),
        ("large P128", lambda d: d.update(ranks=128)), ("bool coarse weight", lambda d: d.update(coarse_weight=True)),
        ("changed controlled tolerance", lambda d: d.update(extra_argv=["-ksp_rtol", ".5"])),
        ("different method", lambda d: d.update(method="hand")), ("transient scope", lambda d: d.update(phase="transient")),
        ("different geometry", lambda d: d.update(case="fine1-red1-cache")), ("different numeric source", lambda d: d["cohort"].update(numerical_source_sha256="0" * 64)),
        ("different budget", lambda d: d["deadlines"].update(native=901))]:
        value = copy.deepcopy(request); change(value); reject(name, lambda value=value: pilot.guard(value))
    check("actual typed allocation can list four core1 rows on the same host", pilot.allocation("cn1 1 1\ncn1 1 1\ncn1 1 1\ncn1 1 1\n", 4, 1) == {"cn1": 4})
    for text in ("cn1 4 3\n", "cn1 2 2\ncn2 2 2\n", "cn1 128 128\n", "cn1 -4 -4\n"):
        reject("wrong allocation " + repr(text), lambda text=text: pilot.allocation(text, 4, 1))
    cold = pilot.read(ROOT / "verify/fixtures/small-runtime-login-cli-001.json")
    config = {"source_fingerprints": {"runtime_probe_observer.py": cold["observer_source"]}}
    files = {key: {} for key in ("profile", "profile_review", "expected_cpu_class")}
    contract = pilot.contract_from_plan(config, files, cold["cli"])
    check("actual complete login CLI descriptor is carried unchanged", contract["observer_cli"] == cold["cli"])
    for label, mutate in [("actual prepare001 missing resolved_path", lambda d: d.pop("resolved_path")),
                          ("relative resolved path", lambda d: d.update(resolved_path="djob")),
                          ("bool CLI size", lambda d: d.update(bytes=True)),
                          ("different CLI SHA", lambda d: d.update(sha256="0" * 64))]:
        value = copy.deepcopy(cold["cli"]); mutate(value)
        reject(label, lambda value=value: pilot.contract_from_plan(config, files, value))
    with tempfile.TemporaryDirectory(prefix="small-runtime-adapter-") as name:
        root = Path(name).resolve(); prep = root / "preparation.json"; prep.write_bytes(b'{"fixture_only":true}\n')
        shared = pilot.shared
        reject("large CLI still refuses P4", lambda: shared.validate_request(shared.template(128, "ras", "linear", root) | {"ranks": 4, "nodes": 1}))
        def no_policy(*_): raise ValueError("explicit pilot validation rejected fixture before a process")
        args0 = SimpleNamespace(preparation=prep, preparation_sha256=pilot.fp(prep)["sha256"])
        with mock.patch.object(shared, "load_owner", side_effect=AssertionError("No process/SDK import")):
            reject("shared run invokes explicit policy before a process", lambda: shared.run(args0, validator=no_policy, entrypoint=pilot.__file__))
            stage = shared.execute_stage(args0, validator=no_policy, allocation_check=pilot.allocation)
        check("shared execution adapter refuses before every launch", stage["passed"] is False and stage["commands"] == [])
        final = shared.finalize(SimpleNamespace(preparation=prep, native_terminal=root / "absent", native_terminal_sha256="0" * 64, output=root / "final.json"),
                                validator=no_policy, allocation_check=pilot.allocation, entrypoint=pilot.__file__)
        check("shared finalize explicit policy preserves failed nonqualification", final["passed"] is False and final["performance_qualified"] is False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    pilot.save(args.output, {"schema_version": 1, "kind": "ns_exo_small_runtime_pilot_protocol_checks", "passed": True, "checks": checks,
        "actual_preparation_passed": False, "actual_MPI_launches": 0, "actual_scheduler_operations": 0,
        "sources": [pilot.fp(pilot.__file__), pilot.fp(pilot.shared.__file__)]})
    print(json.dumps({"passed": True, "checks": len(checks), "actual_MPI_launches": 0}))


if __name__ == "__main__": main()
