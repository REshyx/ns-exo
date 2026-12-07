#!/usr/bin/env python3
"""Replay a real 1D graph identity and deliberately synthetic counterexamples."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("large_audit", ROOT / "experiments/ddconf/numerics/large_run_audit.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("A new result path is required")
    directory = args.fixture
    for declared in audit.read(directory / "index.json"):
        assert audit.same_file(audit.fingerprint(directory / declared["path"].rsplit("/", 1)[1]), declared)
    meta = audit.read(directory / "run.json")
    recorded_source = next(row for row in meta["build"]["receipt"]["source_files"]["files"] if row["path"] == "src/fem/centerline_pc.cxx")
    reviewed_source = audit.fingerprint(ROOT / "src/fem/centerline_pc.cxx")
    assert audit.same_file(recorded_source, reviewed_source)
    text = (directory / "solve.log").read_text(encoding="utf-8")
    options = audit.option_map(meta["argv"])
    effective = audit.saved_options(directory / "options.txt")
    records = audit.bench_records(text)
    mesh, transfer = records["mesh"][-1], records["transfer"][-1]
    observed = audit.centerline_geometry(meta, options, effective, text, mesh, transfer)
    assert observed["status"] == "known_input_graph_basis", observed
    definition = observed["definition"]
    assert definition["kind"] == "graph_1d_coarse_space"
    assert definition["actual_modes"] == {"search": "bvh", "velocity_basis": "nodal", "operator": "1D Stokes beta=0", "pressure_support": "lumen", "gamma_printed": 1.0.hex()}
    assert definition["actual_graph_counts"] == {"nodes": 76, "segments": 75, "terminals": 3, "inlets": 1, "outlets": 2, "dofs": 154}
    assert definition["graph"]["sha256"] == "f7b9e24ab76c330d71331c7ae99e9df9649c23b232284afbbc1cbbe5bf87e959"
    assert "tetrahedral" in observed["scope"]

    def probe(m=meta, o=options, e=effective, t=text, counts=mesh, tr=transfer):
        return audit.centerline_geometry(m, o, e, t, counts, tr)
    cases = []
    def different(name, result):
        assert result["status"] == "known_input_graph_basis" and result["identity"] != observed["identity"], result
        cases.append({"fixture": name, "outcome": "different_known_identity"})
    def unknown(name, result):
        assert result["identity"] is None and result["status"] == "unknown_graph_basis" and result.get("reason"), result
        cases.append({"fixture": name, "outcome": "unknown_never_inferred"})

    changed = copy.deepcopy(meta)
    old = str(options["-centerline"]).removeprefix(audit.project_root(meta) + "/")
    graph = next(row for row in changed["inputs"] if row["path"] == old)
    graph["sha256"] = "0" * 64
    different("same-counts-changed-graph-bytes", probe(m=changed))
    changed = copy.deepcopy(meta)
    graph = next(row for row in changed["inputs"] if row["path"] == old)
    graph["path"] = "geometry/same-bytes-relocated-graph.txt"
    assert probe(m=changed, o={**options, "-centerline": audit.project_root(meta) + "/" + graph["path"]})["identity"] == observed["identity"]
    cases.append({"fixture": "path-relocation-same-graph-bytes", "outcome": "same_identity"})
    different("same-graph-segment-basis", probe(e={**effective, "-centerline_velocity_basis": "segment"}, t=text.replace("velocity_basis=nodal", "velocity_basis=segment")))
    different("same-graph-bin-search", probe(e={**effective, "-centerline_search": "bin24"}, t=text.replace("search=bvh", "search=bin24")))
    different("same-graph-galerkin", probe(e={**effective, "-centerline_galerkin": True}, t=text.replace("operator=1D Stokes beta=0", "operator=Galerkin E^T J E")))
    different("same-graph-disk-pressure-support", probe(e={**effective, "-centerline_full_pressure": False}, t=text.replace("pressure support=lumen", "pressure support=inscribed disk")))
    different("same-graph-changed-gamma", probe(e={**effective, "-centerline_gamma": "2"}, t=text.replace("gamma=1.", "gamma=2.")))
    unknown("missing-runtime-basis", probe(t="\n".join(line for line in text.splitlines() if not line.startswith("centerline modes:"))))
    unknown("conflicting-runtime-basis", probe(t=text + "\ncenterline modes: search=bvh velocity_basis=segment\n"))
    unknown("runtime-option-basis-mismatch", probe(e={**effective, "-centerline_velocity_basis": "segment"}))
    unknown("runtime-option-operator-mismatch", probe(e={**effective, "-centerline_galerkin": True}))
    unknown("runtime-option-pressure-mismatch", probe(e={**effective, "-centerline_full_pressure": False}))
    unknown("actual-coarse-count-mismatch", probe(tr={**transfer, "coarse_dofs": "155"}))
    unknown("missing-actual-transfer-count", probe(tr={}))
    unknown("actual-fine-count-mismatch", probe(counts={**mesh, "fine_dofs": "4433"}))
    changed = copy.deepcopy(meta)
    next(row for row in changed["inputs"] if row["path"] == old).pop("sha256")
    unknown("missing-graph-fingerprint", probe(m=changed))

    # Direct comparison-contract fixtures, explicitly not P128/P256 executions.
    left = {"path": "synthetic-layout-left", "passed": True, "phase": "linear", "mesh": mesh,
            "system": {"t": "0", "shift": "2000", "rhs_norm": ".34128732018213737"},
            "provenance": {"identity": {"scope": "synthetic comparison contract"}},
            "configuration": {"method": "centerline", "graph_and_modes": definition},
            "runtime": {"status": "known", "actual_ranks": 128, "actual_hosts_count": 1, "ranks_per_host_shape": [128], "transport_sha256": "1" * 64, "fingerprint_sha256": "2" * 64},
            "coarse_workload": {"cells": 75, "dofs": 154, "counts_kind": "graph_segments_and_1d_dofs", "geometry": observed},
            "timing": {"complete_phase_seconds": 2.0}}
    right = copy.deepcopy(left)
    right["path"] = "synthetic-layout-right"
    right["runtime"].update(actual_ranks=256, actual_hosts_count=2, ranks_per_host_shape=[128, 128], fingerprint_sha256="3" * 64)
    right["timing"]["complete_phase_seconds"] = 1.0
    layout = {128: [128], 256: [128, 128]}
    compared = audit.compare_runs(left, right, layout)
    assert compared["strict_same_coarse_work_time_ratio"] == 2.0 and not compared["timing_repeat_pooling_allowed"]
    assert audit.compare_runs(left, right)["policy_level_observed_time_ratio"] is None
    bad = copy.deepcopy(right)
    bad["coarse_workload"]["geometry"] = {"status": "unknown_graph_basis", "identity": None}
    compared = audit.compare_runs(left, bad, layout)
    assert compared["policy_level_observed_time_ratio"] == 2.0 and compared["strict_same_coarse_work_time_ratio"] is None
    bad = copy.deepcopy(right)
    bad["coarse_workload"]["dofs"] = 155
    compared = audit.compare_runs(left, bad, layout)
    assert compared["policy_level_observed_time_ratio"] == 2.0 and compared["strict_same_coarse_work_time_ratio"] is None
    bad = copy.deepcopy(right)
    bad["coarse_workload"]["counts_kind"] = "tetrahedra_and_3d_free_dofs"
    assert audit.compare_runs(left, bad, layout)["strict_same_coarse_work_time_ratio"] is None
    bad = copy.deepcopy(right)
    bad["runtime"]["ranks_per_host_shape"] = [64, 192]
    assert audit.compare_runs(left, bad, layout)["policy_level_observed_time_ratio"] is None
    bad = copy.deepcopy(right)
    bad["passed"] = False
    assert audit.compare_runs(left, bad, layout)["policy_level_observed_time_ratio"] is None
    scaling_checks = ["known_graph_and_actual_counts_allow_declared_layout_strict_ratio", "different_layouts_never_repeat_pool", "undeclared_cross_node_design_refused", "unknown_graph_allows_policy_only", "changed_actual_dofs_allows_policy_only", "graph_segments_not_tetrahedron_count", "wrong_actual_layout_refused", "failed_time_never_ratio_denominator"]
    result = {"schema_version": 1, "kind": "ns_exo_centerline_audit_identity_fixture", "passed": True,
              "scope": "real small graph metadata identity plus synthetic counterexamples; no new MPI or PDE result",
              "source": {"script": audit.fingerprint(Path(__file__)), "auditor": audit.fingerprint(ROOT / "experiments/ddconf/numerics/large_run_audit.py")},
              "real_inputs": [audit.fingerprint(directory / name) for name in ("run.json", "solve.log", "options.txt", "index.json")],
              "centerline_source_binding": {"actual_build_inventory": recorded_source, "current_reviewed_source": reviewed_source, "same_bytes": True},
              "real_observed": observed, "synthetic_cases": cases, "synthetic_scaling_contract_checks": scaling_checks,
              "limitations": ["Graph bytes are identified by captured run input fingerprints, not a new large-file scan.", "Strict cross-P work also requires actual coarse counts and all physical/runtime/control gates; a graph identity alone proves no timing ratio."]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print("PASS real y30 graph identity, %d bounded metadata counterexamples and %d synthetic scaling controls" % (len(cases), len(scaling_checks)))


if __name__ == "__main__":
    main()
