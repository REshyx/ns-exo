#!/usr/bin/env python3
"""Synthetic small-metadata controls; no cache, MPI or P128/P256 success proof."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("final_audit_plan", ROOT / "experiments/ddconf/numerics/large_final_audit_plan.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
audit = tool.audit
runtime_spec = importlib.util.spec_from_file_location("final_runtime_fixture", ROOT / "verify/check-large-runtime-audit.py")
runtime_fixture = importlib.util.module_from_spec(runtime_spec)
runtime_spec.loader.exec_module(runtime_fixture)


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(value, indent=2, allow_nan=False) + "\n").encode())
    return audit.fingerprint(path)


def fixture(directory, wrong_reader_layout=False, external_mode=False, sdk004=False):
    project = directory / "project"
    source = project / "geometry/patient/cm/clipAndRemeshFine1_red1_cm.e"
    cache = project / "runs/inputs/topology.h5"
    source.parent.mkdir(parents=True); cache.parent.mkdir(parents=True)
    source.write_bytes(b"CDF\x01synthetic-metadata-only")
    cache.write_bytes(b"\x89HDF\r\n\x1a\nsynthetic-metadata-only")
    src, h5 = audit.fingerprint(source), audit.fingerprint(cache)
    app_source, binary, lib = "a" * 40, "b" * 64, {"path": "fixture-only-libpetsc", "bytes": 100, "sha256": "c" * 64, "source": "ldd"}
    inventory = {"files": [{"path": "fixture-only.cxx", "bytes": 1, "sha256": "d" * 64}]}
    inventory["sha256"] = audit.signature(inventory["files"])
    state = {"commit": app_source, "clean": True}
    app_build = save(project / "build/ddconf-build.json", {"schema_version": 1, "passed": True, "status": "passed", "source": state,
         "source_after": state, "source_files": inventory, "source_files_after": inventory,
         "executable": {"sha256": binary}, "dependencies": {"actual_libpetsc": lib}})
    producer_build = save(directory / "proofs/tool-build.json", {"schema_version": 1, "kind": "ns_exo_mesh_cache_build", "passed": True,
         "source": {"commit": "e" * 40}, "binary": {"sha256": "f" * 64}, "dependencies": {"actual_libpetsc": lib}})
    producer = {"source_commit": "e" * 40, "probe_binary_sha256": "f" * 64, "actual_libpetsc": lib, "build_receipt": producer_build}
    physical = {"sha256": "5" * 64, "labels_registry_sha256": "6" * 64,
                "records": {"E": 15, "I": 4, "L": 39}, "counts": {"vertices": 4, "tetrahedra": 1, "edges": 6, "faces": 4, "boundary_faces": 4},
                "geometry": {key: True for key in ("passed", "face_incidence_1_or_2", "boundary_covered_once", "positive_volumes", "finite_positive_boundary_area")}}
    def group(role, p):
        execution = {"scope": "synthetic-metadata-only"}
        if role == "reader":
            keys = sorted(audit.BASE_TRANSPORT_KEYS)
            capture = {"schema_version": 1, "stage": "after_launcher_before_exec", "recorded_keys": keys,
                       "values": {key: "tcp,sm,self" if key == "UCX_TLS" else None for key in keys}}
            launch = {"passed": True, "status": "passed", "actual_ranks": p, "process_manager": "drun-pmix",
                      "rank_records": [{"rank": rank, "host": "synthetic-host-%d" % (0 if wrong_reader_layout and p == 256 else rank // 128), "transport_environment": capture} for rank in range(p)]}
            execution["launch_evidence"] = save(directory / ("proofs/launch-p%d.json" % p), launch)
        value = {"schema_version": 1, "kind": "ns_exo_mesh_stream_raw_oracle" if role == "oracle" else "ns_exo_mesh_stream", "passed": True,
                 "contract": "ddconf-mesh-stream-v1", "phase": role, "ranks": p,
                 "format": "raw-exodus" if role == "oracle" else "exodus" if role == "prewrite" else "hdf5",
                 "input": src if role in ("oracle", "prewrite") else h5, "input_after": src if role in ("oracle", "prewrite") else h5,
                 "execution": execution, "rank_manifests": [{"path": "synthetic-rank-%d" % i, "bytes": 1, "sha256": "1" * 64} for i in range(p)]}
        if role == "oracle":
            value["independent_raw_netcdf"] = True
        return save(directory / ("proofs/%s%d.json" % (role, p)), value)
    oracle, prewrite = group("oracle", 1), group("prewrite", 1)
    readers = [{**group("reader", p), "ranks": p, "format": "hdf5"} for p in (128, 256)]
    sorted_refs = []
    for role, p, ref in [("oracle", 1, oracle), ("prewrite", 1, prewrite)] + [("reader", row["ranks"], row) for row in readers]:
        value = {"schema_version": 1, "kind": "ns_exo_mesh_stream_sorted", "passed": True, "role": role, "ranks": p,
                 "format": "raw-exodus" if role == "oracle" else "exodus" if role == "prewrite" else "hdf5", "source_stream": ref,
                 "input": src if role in ("oracle", "prewrite") else h5, "bucket_bits": 0,
                 **{key: physical[key] for key in ("records", "counts", "geometry", "labels_registry_sha256")},
                 "streams": {key: [{"path": "unread-synthetic-payload", "record_bytes": width, "records": physical["records"][key],
                                    "bytes": width * physical["records"][key], "sha256": "2" * 64}] for key, width in (("E", 104), ("I", 128), ("L", 120))}}
        sorted_refs.append(save(directory / ("proofs/sorted-%s%d.json" % (role, p)), value))
    comparison = save(directory / "proofs/comparison.json", {"schema_version": 2, "kind": "ns_exo_mesh_stream_comparison", "passed": True,
        "verification_policy": "streaming-exhaustive-v1", "scope": "exhaustive_binary_records_and_geometry", "comparison_method": "exhaustive-bytewise",
        "reader_ranks": [128, 256], "expected_reader_ranks": [128, 256], "oracle": sorted_refs[0], "prewrite": sorted_refs[1],
        "readers": [{**row, "ranks": p} for row, p in zip(sorted_refs[2:], (128, 256))], "physical": physical})
    generation = save(directory / "proofs/generation.json", {"schema_version": 1, "kind": "ns_exo_mesh_cache_generation", "passed": True,
        "prewrite_stream": prewrite, "single_exodus_load_for_prewrite_and_hdf5_write": True, "source_exodus": src, "source_exodus_after": src, "cache": h5})
    admission_path = project / "runs/inputs/admission-final.json"
    admission = {"schema_version": 2, "kind": "ns_exo_mesh_cache_admission", "passed": True, "scope": "topology_coordinates_labels_equivalence",
        "verification_policy": "streaming-exhaustive-v1", "dm_name": "ns_exo_topology", "storage_version": "3.0.0", "distribution_name": None,
        "source_exodus": src, "cache": h5, "producer": producer,
        "checks": {key: True for key in "source_unchanged cache_unchanged physical_topology_coordinates_labels_equal expected_reader_ranks_complete producer_and_runtime_match raw_oracle_independent exhaustive_record_comparison geometry_passed".split()},
        "verification": {"reader_ranks": [128, 256], "expected_reader_ranks": [128, 256], "raw_oracle": oracle, "prewrite": prewrite,
            "comparison": comparison, "generation_receipt": generation, "reader_streams": readers, "proof_files": sorted_refs, "physical": physical}}
    admission_fp = save(admission_path, admission)
    base = audit.read(ROOT / "experiments/ddconf/manifest-large-v4.json")
    base_path = project / "experiments/ddconf/manifest-large-v4.json"
    base_fp = save(base_path, base)
    manifest = copy.deepcopy(base)
    manifest["cases"]["fine1-red1-cache"] = {**base["cases"]["fine1-red1"], "mesh": "runs/inputs/topology.h5", "bc_source_mesh": base["cases"]["fine1-red1"]["mesh"],
        "mesh_format": "petsc_hdf5", "mesh_name": "ns_exo_topology", "mesh_cache_admission": "runs/inputs/admission-final.json"}
    manifest_path = project / "runs/inputs/manifest-final.json"
    manifest_fp = save(manifest_path, manifest)
    provenance_path = manifest_path.with_suffix(".json.provenance.json")
    save(provenance_path, {"schema_version": 1, "kind": "ns_exo_admitted_case_manifest", "passed": True, "base_manifest": base_fp,
        "new_case": "fine1-red1-cache", "original_case": "fine1-red1", "unchanged_profiles_and_methods": True,
        "admission": admission_fp, "reader_ranks": [128, 256], "inputs": [src, h5, admission_fp],
        "proof_inputs": tool.entry.stream_cache_proof_inputs(project, admission)})
    declared = audit.read(ROOT / "experiments/ddconf/plans/large-stabmetric-v1-first-pass.json")
    # This is an active synthetic fixture, independent of the live plan's
    # changing pending/held status. The real declaration is never edited.
    declared["status"] = "declared_not_submitted"
    declared["frozen_application"] = {"root": str(project), "source_commit": app_source, "numerical_source_sha256": inventory["sha256"],
        "binary_sha256": binary, "actual_libpetsc_sha256": lib["sha256"], "source_exodus_sha256": src["sha256"], "build_receipt_sha256": app_build["sha256"]}
    family = project / "runs/ddconf/large-v9-tcp-001"
    for row in declared["planned_first_pass"]:
        row["directory"] = str(family / row["id"])
    declared_path = directory / "declaration.json"
    save(declared_path, declared)
    runtime, *_ = runtime_fixture.fixture(directory / "runtime", external_mode=external_mode, sdk004=sdk004, unknown_mask=external_mode)
    runtime_path = directory / "runtime-contract.json"
    runtime_fp = save(runtime_path, runtime)
    args = SimpleNamespace(declaration=declared_path, manifest=manifest_path, manifest_sha256=manifest_fp["sha256"], admission_sha256=admission_fp["sha256"],
        base_manifest=str(base_path), base_case="fine1-red1", linear_repeats=[], runtime_contract=runtime_path, runtime_contract_sha256=runtime_fp["sha256"])
    return args, family, admission_path, provenance_path, source, cache


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    require_new = not args.output.exists()
    assert require_new
    controls = []
    with tempfile.TemporaryDirectory(prefix="large-final-plan-fixture-") as temporary:
        directory = Path(temporary)
        create, family, admission, provenance, source, cache = fixture(directory)
        original_fp, original_digest = audit.fingerprint, tool.entry.digest
        def no_payload_fp(path):
            assert Path(path).resolve() not in {source.resolve(), cache.resolve()}, "Payload scan is forbidden in the materializer"
            return original_fp(path)
        def no_payload_digest(path):
            assert Path(path).resolve() not in {source.resolve(), cache.resolve()}, "Public payload digest path was called"
            return original_digest(path)
        with mock.patch.object(audit, "fingerprint", side_effect=no_payload_fp), mock.patch.object(tool.entry, "digest", side_effect=no_payload_digest):
            plan = tool.create_plan(create)
            assert len(plan["runs"]) == 12 and plan["materialization"]["new_solver_executions"] == 0
            assert all(row["expected"]["phase"] in {"linear", "transient"} for row in plan["runs"])
        controls.append({"name": "synthetic-final-metadata-twelve-rows-no-payload-scan", "passed": True})
        sdk004_args, *_ = fixture(directory / "sdk004-explicit-final-metadata", external_mode=True, sdk004=True)
        explicit = tool.create_plan(sdk004_args)
        assert len(explicit["runs"]) == 12 and explicit["runtime_contract"]["native_capture_mode"] == "external_login_observer_v1"
        assert explicit["materialization"]["actual_future_runtime_evidence_observed"] is False
        controls.append({"name": "explicit-sdk004-final-plan-remains-unexecuted-metadata", "passed": True})
        def rejected(name, mutation):
            built = family.parent.parent.parent / "build/ddconf-build.json"
            before = {p: p.read_bytes() for p in [create.declaration, create.manifest, admission, provenance, built]}
            changed = copy.copy(create)
            mutation(changed)
            try:
                tool.create_plan(changed)
                raise AssertionError("Accepted invalid fixture: " + name)
            except (ValueError, KeyError, OSError, tool.entry.Invalid):
                controls.append({"name": name, "rejected": True})
            finally:
                for path, data in before.items():
                    path.write_bytes(data)
        rejected("wrong-manifest-pin", lambda x: setattr(x, "manifest_sha256", "0" * 64))
        rejected("wrong-admission-pin", lambda x: setattr(x, "admission_sha256", "0" * 64))
        rejected("wrong-runtime-contract-pin", lambda x: setattr(x, "runtime_contract_sha256", "0" * 64))
        def mutate_admission(x, mutation):
            value = audit.read(admission); mutation(value)
            fp = save(admission, value); x.admission_sha256 = fp["sha256"]
            value = audit.read(provenance); value["admission"] = fp; save(provenance, value)
        rejected("generation-is-not-admission", lambda x: mutate_admission(x, lambda v: v.update(kind="ns_exo_mesh_cache_generation")))
        rejected("early-128-certificate-excluded", lambda x: mutate_admission(x, lambda v: v["verification"].update(reader_ranks=[128], expected_reader_ranks=[128])))
        rejected("toy-reader-set-excluded", lambda x: mutate_admission(x, lambda v: v["verification"].update(reader_ranks=[1, 2, 4], expected_reader_ranks=[1, 2, 4])))
        rejected("failed-admission", lambda x: mutate_admission(x, lambda v: v.update(passed=False)))
        rejected("wrong-small-comparison-hash", lambda x: mutate_admission(x, lambda v: v["verification"]["comparison"].update(sha256="0" * 64)))
        rejected("declared-source-identity-differs", lambda x: mutate_admission(x, lambda v: v["source_exodus"].update(sha256="0" * 64)))
        rejected("unpassed-manifest-provenance", lambda x: save(provenance, {**audit.read(provenance), "passed": False}))
        rejected("missing-manifest-provenance", lambda x: provenance.unlink())
        def changed_binary(x):
            path = family.parent.parent.parent / "build/ddconf-build.json"
            value = audit.read(path); value["executable"]["sha256"] = "0" * 64; save(path, value)
        rejected("different-built-binary", changed_binary)
        def changed_profile(x):
            value = audit.read(x.manifest); value["profiles"]["controlled"]["argv"] += ["-ksp_rtol", "0.5"]
            x.manifest_sha256 = save(x.manifest, value)["sha256"]
        rejected("changed-profile-refused", changed_profile)
        rejected("undeclared-repeat-refused", lambda x: setattr(x, "linear_repeats", ["004"]))
        comparison = Path(audit.read(admission)["verification"]["comparison"]["path"])
        original = comparison.read_bytes(); comparison.write_bytes(original + b" ")
        rejected("stale-proof-content-refused", lambda x: None)
        comparison.write_bytes(original)
        bad_layout, *_ = fixture(directory / "wrong-layout", wrong_reader_layout=True)
        try:
            tool.create_plan(bad_layout)
            raise AssertionError("Different actual reader layout accepted")
        except ValueError as error:
            assert "reader rank/transport/layout" in str(error)
            controls.append({"name": "actual-reader-layout-differs", "rejected": True})
        family.mkdir(parents=True)
        (family / "linear-p128-ras-002").mkdir()  # even pre-MPI/no run.json remains
        expanded = tool.create_plan(create)
        assert len(expanded["runs"]) == 13 and next(x for x in expanded["runs"] if x["id"].endswith("ras-002"))["plan_origin"].startswith("discovered_attempt")
        repeats = copy.copy(create); repeats.linear_repeats = ["002", "003"]
        assert len(tool.create_plan(repeats)["runs"]) == 24
        controls.append({"name": "failed-pre-mpi-attempt-and-future-repeats-retained", "passed": True})
        unknown = family / "unclassified-public-run"; unknown.mkdir(); save(unknown / "run.json", {"kind": "solver"})
        rejected("unclassified-public-run-not-silently-hidden", lambda x: None)
        (unknown / "run.json").unlink(); unknown.rmdir()
        plan_path = directory / "materialized.json"; save(plan_path, plan)
        gate_args = SimpleNamespace(plan=plan_path, linear_id="linear-p128-ras-001", transient_id="transient-p128-ras-001", archive_index=[], output=directory / "gate-positive.json")
        # This is explicitly a mocked gate unit test, not any actual P128 run.
        row = {"plan_id": gate_args.linear_id, "passed": True, "independent_run_acceptance": True, "phase": "linear",
               "execution_contract": {"passed": True}, "levels": {"linear_passed": True}, "linear_checks": [{"passed": True}],
               "runtime_contract": {"performance_qualified": True}}
        report = {"passed": False, "runs": [row, {"plan_id": gate_args.transient_id, "passed": False, "classification": "metadata_incomplete"}]}
        with mock.patch.object(tool.batch, "audit_plan", return_value=report):
            assert tool.gate_transient(gate_args)["passed"]
        controls.append({"name": "mocked-strict-linear-prerequisite-not-blocked-by-future-transient", "passed": True})
        for number, mutation in enumerate((lambda v: v.update(passed=False), lambda v: v.update(independent_run_acceptance=False),
                lambda v: v["execution_contract"].update(passed=False), lambda v: v["levels"].update(linear_passed=False),
                lambda v: v["linear_checks"].clear(), lambda v: v["linear_checks"][0].update(passed=False),
                lambda v: v["runtime_contract"].update(performance_qualified=False)), 1):
            bad = copy.deepcopy(report); mutation(bad["runs"][0])
            gate_args.output = directory / ("gate-negative-%d.json" % number)
            with mock.patch.object(tool.batch, "audit_plan", return_value=bad):
                assert tool.gate_transient(gate_args)["passed"] is False
            controls.append({"name": "mocked-nonstrict-linear-prerequisite-%d" % number, "rejected": True})
        gate_args.transient_id = "transient-p256-ras-001"
        try:
            tool.gate_transient(gate_args)
            raise AssertionError("Wrong-P prerequisite accepted")
        except ValueError:
            controls.append({"name": "wrong-P-prerequisite", "rejected": True})
        absent = audit.bc_coordinate_sample("unrelated legacy log\n")
        assert absent["observed"] is False and absent["no_observed_mismatch"] is None and not absent["errors"]
        zero = audit.bc_coordinate_sample("BcDataVerifyMeshCoords: checked 20 vertices, mismatches 0 (rank 0)\n")
        assert zero["records"][0]["checked"] == 20 and zero["no_observed_mismatch"] is True and zero["global_bc_coverage_proved"] is False
        bad = audit.bc_coordinate_sample("BcDataVerifyMeshCoords: checked 20 vertices, mismatches 1 (rank 0)\n")
        assert bad["errors"] and bad["no_observed_mismatch"] is False
        controls.append({"name": "optional-bc-sample-absent-zero-and-mismatch-not-global-coverage", "passed": True})
    save(args.output, {"schema_version": 1, "kind": "ns_exo_final_audit_plan_fixture", "passed": True,
         "scope": "synthetic bounded metadata and mocked gate selection; no cache geometry, actual P reader or PDE evidence",
         "controls": controls, "sources": [audit.fingerprint(Path(__file__)), audit.fingerprint(Path(tool.__file__)),
                                            audit.fingerprint(Path(tool.batch.__file__)), audit.fingerprint(Path(audit.__file__))]})
    print("PASS %d synthetic metadata/gate controls; no MPI" % len(controls))


if __name__ == "__main__":
    main()
