#!/usr/bin/env python3
"""Real small batch replay plus clearly synthetic execution/transfer failures."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("batch", ROOT / "experiments/ddconf/numerics/large_batch_audit.py")
batch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(batch)
audit = batch.audit


def save(path, value):
    path.write_bytes((json.dumps(value, indent=2, allow_nan=False) + "\n").encode())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--real-linear", type=Path, required=True)
    parser.add_argument("--real-mesh", type=Path, required=True)
    parser.add_argument("--archive-index", type=Path, action="append", default=[])
    parser.add_argument("--real-hand", type=Path, help="Optional already-recorded tiny 3D coarse log/run/result/options directory")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    real_output = args.output.with_name(args.output.stem + "-real.json")
    assert not args.output.exists() and not real_output.exists()
    resolver = audit.Resolver(args.archive_index)
    real = audit.audit_run(args.real_linear, resolver)
    assert real["passed"] and real["role"] == "validation"
    identity = real["provenance"]["identity"]
    entries = []
    for name, path in (("small-real-linear", args.real_linear), ("small-real-mesh", args.real_mesh)):
        meta = audit.read(path / "run.json")
        entries.append({"id": name, "directory": str(path.resolve()), "expected": {**{key: meta[key] for key in ("case", "method", "phase", "profile", "role")}, "ranks": meta["request"]["ranks"], "threads_per_rank": meta["request"]["threads_per_rank"]}})
    plan = {"schema_version": 1, "kind": "ns_exo_large_run_audit_plan", "expected_cohort": {key: identity[key] for key in ("source_commit", "numerical_source_sha256", "binary_sha256", "build_receipt_sha256", "final_admission_sha256", "mesh_format")},
            "scaling_layouts": ["4:1x4"], "require_transfer_diagnostics": True, "runs": entries}
    plan["expected_cohort"]["actual_libpetsc_sha256"] = identity["libraries"]["actual_libpetsc"]["sha256"]
    controls = []
    with tempfile.TemporaryDirectory(prefix="ddconf-batch-audit-") as temporary:
        directory = Path(temporary)
        def run(name, value):
            path = directory / (name + ".json")
            save(path, value)
            return batch.audit_plan(path, args.archive_index)
        positive = run("positive-small-validation", plan)
        assert positive["passed"] and positive["coverage"] == {"planned": 2, "independently_accepted": 2, "fully_accepted": 2}
        assert positive["comparisons"] == []  # mesh and linear never mixed
        save(real_output, positive)
        def rejected(name, mutation, contains):
            value = copy.deepcopy(plan)
            mutation(value)
            result = run(name, value)
            assert not result["passed"] and any(contains in error for row in result["runs"] for error in row["errors"]), result
            controls.append({"fixture": name, "rejected": True, "retained_rows": len(result["runs"]), "coverage": result["coverage"]})
        def missing(value):
            row = copy.deepcopy(value["runs"][0]); row.update(id="missing-planned-run", directory=str(directory / "never-produced")); value["runs"].append(row)
        rejected("missing-run-kept", missing, "No such file")
        rejected("wrong-expected-role", lambda value: value["runs"][0]["expected"].update(role="formal"), "expected execution differs: role")
        rejected("wrong-cohort-binary", lambda value: value["expected_cohort"].update(binary_sha256="0" * 64), "expected cohort differs or is missing: binary_sha256")
        rejected("wrong-final-admission", lambda value: value["expected_cohort"].update(final_admission_sha256="0" * 64), "expected cohort differs or is missing: final_admission_sha256")
        rejected("wrong-actual-layout", lambda value: value.update(scaling_layouts=["4:2x2"]), "actual runtime shape")
        alias = directory / "same-execution-copied"
        alias.mkdir()
        for name in batch.FILES:
            shutil.copyfile(args.real_linear / name, alias / name)
        def duplicate(value):
            row = copy.deepcopy(value["runs"][0]); row.update(id="copied-same-actual-launch", directory=str(alias)); value["runs"].append(row)
        rejected("copied-execution-not-new-repeat", duplicate, "actual launch evidence reuses")
        bad = copy.deepcopy(plan); bad["runs"][1]["id"] = bad["runs"][0]["id"]
        try:
            run("duplicate-plan-id", bad)
            raise AssertionError("Duplicate plan id accepted")
        except ValueError as error:
            assert "Duplicate" in str(error)
        controls.append({"fixture": "duplicate-plan-id", "rejected": True})
    # These transfer records are synthetic counterexamples, not measured geometry.
    stats = {"transfer_remote": [{"moved_vertices": "10", "queries": "12", "repaired": "4", "unresolved": "6", "request_bytes": "100", "response_bytes": "200", "bytes": "300", "bbox_logical_bytes": "576", "counts_logical_bytes": "48", "bbox_ranks": "4", "comm_max_seconds": "0.01", "total_max_seconds": "0.02"}],
             "transfer_assembly": [{"owner_rows": "1", "vertex_p1": "1", "owned_vertices": "20", "snapped_vertices": "6", "max_snap": ".05", "min_weight": "-1e-12"}]}
    assert audit.transfer_diagnostics("hand", "linear", stats, "", 4)["complete"]
    for name, table, key, value in (("remote-count-arithmetic", "transfer_remote", "repaired", "11"), ("remote-byte-arithmetic", "transfer_remote", "bytes", "301"),
                                    ("snap-unresolved-disagree", "transfer_assembly", "snapped_vertices", "5"), ("generic-path-not-owner-p1", "transfer_assembly", "owner_rows", "0"),
                                    ("nonfinite-snap", "transfer_assembly", "max_snap", "nan"), ("wrong-bbox-rank-count", "transfer_remote", "bbox_ranks", "2"),
                                    ("invalid-barycentric-weight", "transfer_assembly", "min_weight", "-2e-6")):
        bad = copy.deepcopy(stats); bad[table][0][key] = value
        result = audit.transfer_diagnostics("hand", "linear", bad, "", 4)
        assert result["complete"] is False and result["errors"], result
        controls.append({"fixture": name, "rejected": True})
    missing = audit.transfer_diagnostics("hand", "linear", {}, "", 4)
    assert missing["complete"] is False
    controls.append({"fixture": "missing-transfer-kept-unknown", "rejected": True})
    real_transfer = None
    if args.real_hand:
        directory = args.real_hand
        meta, result = audit.read(directory / "run.json"), audit.read(directory / "result.json")
        text = (directory / "solve.log").read_text(encoding="utf-8")
        records = audit.bench_records(text)
        for key in ("transfer_remote", "transfer_assembly", "transfer"):
            assert records[key] == result["records"][key]
        sources = {row["path"]: row for row in meta["build"]["receipt"]["source_files"]["files"]}
        bound = []
        for name in ("src/fem/mesh_transfer.cxx", "src/fem/mesh_transfer_remote.cxx"):
            current = audit.fingerprint(ROOT / name)
            assert audit.same_file(sources[name], current)
            bound.append({"recorded": sources[name], "reviewed": current})
        parsed = audit.transfer_diagnostics(meta["method"], meta["phase"], records, text, meta["request"]["ranks"])
        assert parsed["complete"] and int(parsed["assembly"][0]["snapped_vertices"]) == 1291
        real_transfer = {"scope": "parser/source binding to an existing tiny independent tetra coarse measurement, no new solve or big-hand success", "parsed": parsed,
                         "sources": bound, "inputs": [audit.fingerprint(directory / name) for name in ("run.json", "result.json", "solve.log", "options.txt", "index.json")]}
    report = {"schema_version": 1, "kind": "ns_exo_large_batch_audit_fixture", "passed": True,
              "scope": "two real small validation runs plus bounded synthetic metadata counterexamples; no new MPI or large success",
              "real_replay": audit.fingerprint(real_output), "counterexamples": controls,
              "nonzero_remaining_projection_reported_without_global_outside_claim": True,
              "observed_inferred_intent_separate": real["solver_observations"],
              "real_transfer_replay": real_transfer,
              "sources": [audit.fingerprint(Path(__file__)), audit.fingerprint(Path(batch.__file__)), audit.fingerprint(Path(audit.__file__))]}
    save(args.output, report)
    print("PASS two real small runs and %d execution/transfer counterexamples" % len(controls))


if __name__ == "__main__":
    main()
