#!/usr/bin/env python3
"""Check observed runtime identities and honest timing cohorts without jobs.

All inputs below are metadata fixtures, never numerical or transport results.
"""

import contextlib
import copy
import io
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/ddconf"))
import campaign
import run as entry


def capture(**settings):
    values = {key: None for key in entry.TRANSPORT_CAPTURE_BASE_KEYS}
    values.update(settings)
    return {"schema_version": 1, "stage": "after_launcher_before_exec",
            "recorded_keys": sorted(values), "values": values}


def launch(layout=(2, 2), manager="drun-pmix", **settings):
    records = []
    for node, ranks in enumerate(layout):
        for _ in range(ranks):
            records.append({"rank": len(records), "host": "fixture-host-" + str(node),
                            "transport_environment": capture(**settings)})
    return {"passed": True, "status": "passed", "actual_ranks": len(records),
            "process_manager": manager, "hosts": ["fixture-host-" + str(n) for n in range(len(layout))],
            "ranks_per_host": {"fixture-host-" + str(n): size for n, size in enumerate(layout)},
            "rank_records": records}


def metadata(run_id="coarse-a", method="coarse-on"):
    return {"schema_version": 1, "kind": "solver", "experiment_id": "E3", "role": "validation",
            "campaign": "fixture", "run_id": run_id, "source": {"commit": "fixture-source"},
            "executable": {"sha256": "fixture-binary"}, "shared_configuration_sha256": "fixture-config",
            "case": "y30", "profile": "controlled", "method": method, "phase": "linear",
            "composition": "multiplicative", "coarse_weight": 1,
            "request": {"platform": "szcs", "ranks": 4, "threads_per_rank": 1}, "status": "passed"}


def result(observed=None, seconds=2):
    value = {"passed": True, "execution": {"wall_seconds": seconds},
             "numerical_acceptance": {"passed": True},
             "records": {"mesh": [{"fine_dofs": "100", "fine_cells": "120", "coarse_dofs": "10",
                                    "coarse_cells": "20", "fine_layout": "fixture-layout"}],
                         "asm": [{"signature": "fixture-subdomains"}], "ready": [{"setup_s": "1"}],
                         "system": [{"t": "0.0005", "shift": "2000", "rhs_norm": "2", "jacobian_probe_norm": "3"}],
                         "linear": [{"iterations": "5"}], "frozen": [{"wall_s": "0.5"}]}}
    if observed is not None:
        value["evidence_acceptance"] = {"passed": True, "launch": {"passed": True, "evidence": observed}}
    return value


def main():
    default = launch()
    known = entry.runtime_identity(default)
    assert known["status"] == "known" and known["transport_environment_status"] == "recorded_default"
    assert known["actual_hosts_count"] == 2 and known["ranks_per_host_shape"] == [2, 2]
    assert "fixture-host" not in json.dumps(known["canonical"])
    changed = launch(UCX_TLS="sm,self")
    assert entry.runtime_identity(changed)["fingerprint_sha256"] != known["fingerprint_sha256"]
    assert entry.runtime_identity(changed)["transport_environment_status"] == "recorded_override"
    for alternative in (launch((4,)), launch(manager="mpirun"), launch(UCX_TEST_EXTRA="enabled")):
        assert entry.runtime_identity(alternative)["fingerprint_sha256"] != known["fingerprint_sha256"]
    renamed = copy.deepcopy(default)
    renamed["ranks_per_host"] = {"other-a": 2, "other-b": 2}
    renamed["hosts"] = ["other-a", "other-b"]
    for record in renamed["rank_records"]:
        record["host"] = "other-a" if record["rank"] < 2 else "other-b"
    assert entry.runtime_identity(renamed)["fingerprint_sha256"] == known["fingerprint_sha256"]

    # Requested settings cannot fill missing actual records; neither can a saved
    # top-level fingerprint that lacks the observations from which it was made.
    requested = copy.deepcopy(default)
    requested["transport_environment_requested"] = capture(UCX_TLS="sm,self")
    assert entry.runtime_identity(requested)["fingerprint_sha256"] == known["fingerprint_sha256"]
    for record in requested["rank_records"]:
        del record["transport_environment"]
    assert entry.runtime_identity(requested)["status"] == "unknown"
    stale = result()
    stale["runtime_identity"] = known
    assert entry.result_runtime_identity(metadata(), stale)["status"] == "unknown"
    for mode in ("missing-rank", "duplicate-rank", "missing-host", "extra-invalid-record", "missing-key", "wrong-stage", "layout-disagrees"):
        malformed = copy.deepcopy(default)
        if mode == "missing-rank":
            malformed["rank_records"].pop()
        elif mode == "duplicate-rank":
            malformed["rank_records"][0]["rank"] = 1
        elif mode == "missing-host":
            del malformed["rank_records"][0]["host"]
        elif mode == "extra-invalid-record":
            malformed["rank_records"].append(None)
        elif mode == "missing-key":
            item = malformed["rank_records"][0]["transport_environment"]
            item["recorded_keys"].remove("UCX_NET_DEVICES")
            del item["values"]["UCX_NET_DEVICES"]
        elif mode == "wrong-stage":
            malformed["rank_records"][0]["transport_environment"]["stage"] = "controller_requested"
        else:
            malformed["ranks_per_host"] = {"fixture-host-0": 4}
        assert entry.runtime_identity(malformed)["status"] == "unknown", mode

    # Different extra settings are valid per rank. Their distribution across
    # nodes matters, while node names themselves do not.
    heterogeneous = copy.deepcopy(default)
    heterogeneous["rank_records"][0]["transport_environment"] = capture(UCX_EXTRA_SETTING="on")
    heterogeneous["rank_records"][1]["transport_environment"] = capture(UCX_EXTRA_SETTING="on")
    spread = copy.deepcopy(heterogeneous)
    spread["rank_records"][1]["transport_environment"] = capture()
    spread["rank_records"][2]["transport_environment"] = capture(UCX_EXTRA_SETTING="on")
    assert entry.runtime_identity(heterogeneous)["status"] == "known"
    assert entry.runtime_identity(heterogeneous)["fingerprint_sha256"] != entry.runtime_identity(spread)["fingerprint_sha256"]

    meta, reference = metadata(), metadata("ras", "ras")
    old = entry.comparable(meta, result(), reference, result())
    assert old["passed"] and old["physical_system_passed"] and old["performance_status"] == "unknown"
    observed = result(default)
    mismatch = entry.comparable(meta, result(changed), reference, observed)
    assert mismatch["passed"] and mismatch["physical_system_passed"] and mismatch["performance_status"] == "not_comparable"
    same = entry.comparable(meta, observed, reference, result(renamed))
    assert same["passed"] and same["performance_passed"]
    profile = copy.deepcopy(meta)
    profile["profile"] = "robust-ilu3"
    profile["shared_configuration_sha256"] = "other-smoother-config"
    overlay = entry.comparable(profile, observed, reference, observed)
    assert overlay["physical_system_passed"] and not overlay["passed"] and not overlay["performance_passed"]
    other_binary = copy.deepcopy(meta)
    other_binary["executable"]["sha256"] = "other-binary"
    binary = entry.comparable(other_binary, observed, reference, observed)
    assert binary["passed"] and binary["physical_system_passed"] and binary["performance_status"] == "not_comparable"
    other_system = copy.deepcopy(observed)
    other_system["records"]["system"][-1]["shift"] = "1000"
    assert not entry.comparable(meta, other_system, reference, observed)["physical_system_passed"]
    other_asm = copy.deepcopy(observed)
    other_asm["records"]["asm"][-1]["signature"] = "other-subdomains"
    asm = entry.comparable(meta, other_asm, reference, observed)
    assert asm["physical_system_passed"] and not asm["passed"]
    selected = entry.comparison_summary([(metadata("ras-other", "ras"), mismatch), (reference, same)])
    assert selected["performance_ras_reference"] == "ras" and selected["performance_comparable_to_ras"] == "yes"
    assert entry.combine_runtime_identities([known, known])["status"] == "known"
    assert entry.combine_runtime_identities([known, entry.runtime_identity(changed)])["status"] == "mixed"
    assert entry.result_runtime_identity({"kind": "tool"}, {})["status"] == "not_applicable"
    assert entry.result_runtime_identity(meta, {"evidence_acceptance": {"runtime_dependencies": [None]}})["status"] == "unknown"

    with tempfile.TemporaryDirectory(prefix="ns-exo-runtime-fixture-") as temporary:
        root = Path(temporary)
        plan = {"children": [], "role": "validation", "platform": "szcs", "stage": "fixture",
                "campaign": "fixture", "mesh_scope": "fixture", "scaling_kind": "none", "limitations": []}
        for run_id, method in (("ras", "ras"), ("coarse-a", "coarse-on"), ("coarse-b", "coarse-on")):
            output = root / "runs/ddconf/fixture" / run_id
            output.mkdir(parents=True)
            entry.write_json(output / "run.json", metadata(run_id, method))
            entry.write_json(output / "result.json", result(default, seconds=2 if run_id != "coarse-b" else 4))
            plan["children"].append({"run_id": run_id, "case": "y30", "method": method, "profile": "controlled",
                                     "phase": "linear", "ranks": 4, "measurement_scope": "frozen-linear", "output": str(output)})
        grouped = campaign.summarize_plan(plan)
        assert len(grouped["groups"]) == 2
        pooled = next(group for group in grouped["groups"] if group["method"] == "coarse-on")
        assert pooled["runs"] == 2 and pooled["timing"]["process_seconds"]["median"] == 3
        assert pooled["performance_repeat_pooling"]
        assert all(row["performance_comparable_to_ras"] == "yes" for row in grouped["rows"])

        path = root / "runs/ddconf/fixture/coarse-b/result.json"
        for alternative, label in ((launch(UCX_TLS="sm,self"), "no"), (launch((4,)), "no"), (requested, "unknown"), (None, "unknown")):
            entry.write_json(path, result(alternative, seconds=4))
            split = campaign.summarize_plan(plan)
            assert len(split["groups"]) == 3 and all(row["passed"] for row in split["rows"])
            row = split["rows"][-1]
            assert row["numerically_comparable_to_ras"] == "yes" and row["physical_system_comparable_to_ras"] == "yes"
            assert row["performance_comparable_to_ras"] == label
        # Multiple legacy repeats are separate even though all observed timings
        # and the former numerical acceptance remain available.
        entry.write_json(root / "runs/ddconf/fixture/coarse-a/result.json", result())
        legacy = campaign.summarize_plan(plan)
        assert len(legacy["groups"]) == 3
        assert sum(group["accepted_runs"] for group in legacy["groups"]) == 3
        assert all(not group["performance_repeat_pooling"] for group in legacy["groups"] if group["method"] == "coarse-on")

        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            assert entry.summarize(root, SimpleNamespace(campaign="fixture", format="json")) == 0
        summary = json.loads(output.getvalue())
        assert all(row["numerically_comparable_to_ras"] == "yes" for row in summary["runs"])
        assert {row["runtime_identity_status"] for row in summary["runs"]} == {"known", "unknown"}
    print("PASS actual runtime capture, hostname-independent layout/transport identity, separate physical/performance comparisons, legacy acceptance and unpooled unknown timings")


if __name__ == "__main__":
    main()
