#!/usr/bin/env python3
"""Controller-only schema2 fixtures; never geometry or PDE evidence."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ddconf_entry", ROOT / "experiments/ddconf/run.py")
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)


def rejected(function, *args):
    try:
        function(*args)
    except entry.Invalid:
        return
    raise AssertionError("Incomplete streaming admission was accepted")


def main():
    with tempfile.TemporaryDirectory(prefix="ddconf-stream-admission-") as temporary:
        base = Path(temporary)
        root, proofs = base / "project", base / "external-proof-metadata"
        root.mkdir()
        proofs.mkdir()
        source, cache = root / "source.e", root / "topology.h5"
        source.write_bytes(b"CDF\x01metadata-fixture")
        cache.write_bytes(b"\x89HDF\r\n\x1a\nmetadata-fixture")
        (root / "boundary.json").write_text(json.dumps({"version": 1, "inlets": [], "outlet": {}}))

        def fp(path):
            return {"path": str(path), "sha256": entry.digest(path), "bytes": path.stat().st_size}

        def proof(name, value=None):
            path = proofs / (name + ".json")
            path.write_text(json.dumps(value or {"scope": "metadata-fixture-only", "name": name}))
            return fp(path)

        physical = {"sha256": "5" * 64, "labels_registry_sha256": "6" * 64,
                    "records": {"E": 15, "I": 4, "L": 39},
                    "counts": {"vertices": 4, "tetrahedra": 1, "edges": 6, "faces": 4, "boundary_faces": 4},
                    "geometry": {key: True for key in ("passed", "face_incidence_1_or_2", "boundary_covered_once", "positive_volumes", "finite_positive_boundary_area")}}
        def group(role, ranks):
            source_fp = fp(source if role in ("oracle", "prewrite") else cache)
            value = {"schema_version": 1, "kind": "ns_exo_mesh_stream_raw_oracle" if role == "oracle" else "ns_exo_mesh_stream",
                     "passed": True, "contract": "ddconf-mesh-stream-v1", "phase": role,
                     "format": "raw-exodus" if role == "oracle" else "exodus" if role == "prewrite" else "hdf5", "ranks": ranks,
                     "input": source_fp, "input_after": source_fp, "execution": {"scope": "metadata-fixture-only"},
                     "rank_manifests": [{"path": "fixture-rank-" + str(i), "sha256": "b" * 64, "bytes": 1} for i in range(ranks)]}
            if role == "oracle":
                value["independent_raw_netcdf"] = True
            return proof(role + str(ranks), value)

        def sorted_proof(role, ranks, group_fp):
            value = {"schema_version": 1, "kind": "ns_exo_mesh_stream_sorted", "passed": True, "role": role, "ranks": ranks,
                     "format": "raw-exodus" if role == "oracle" else "exodus" if role == "prewrite" else "hdf5",
                     "input": fp(source if role in ("oracle", "prewrite") else cache), "source_stream": group_fp, "bucket_bits": 0,
                     "records": physical["records"], "counts": physical["counts"], "geometry": physical["geometry"],
                     "labels_registry_sha256": physical["labels_registry_sha256"],
                     "streams": {kind: [{"path": "fixture-payload-" + kind, "record_bytes": width, "records": physical["records"][kind],
                                         "bytes": width * physical["records"][kind], "sha256": "a" * 64}]
                                 for kind, width in (("E", 104), ("I", 128), ("L", 120))}}
            return proof("sorted-" + role + str(ranks), value)

        def comparison(name, ranks, sorteds):
            return proof(name, {"schema_version": 2, "kind": "ns_exo_mesh_stream_comparison", "passed": True,
                                "verification_policy": "streaming-exhaustive-v1", "scope": "exhaustive_binary_records_and_geometry",
                                "comparison_method": "exhaustive-bytewise", "reader_ranks": ranks, "expected_reader_ranks": ranks,
                                "oracle": sorteds[0], "prewrite": sorteds[1],
                                "readers": [{**row, "ranks": rank} for row, rank in zip(sorteds[2:], ranks)], "physical": physical})

        oracle, prewrite = group("oracle", 1), group("prewrite", 1)
        readers = [{**group("reader", rank), "format": "hdf5", "ranks": rank} for rank in (1, 2, 4)]
        sorteds = [sorted_proof("oracle", 1, oracle), sorted_proof("prewrite", 1, prewrite)] + [sorted_proof("reader", row["ranks"], row) for row in readers]
        checks = {key: True for key in ("source_unchanged", "cache_unchanged", "physical_topology_coordinates_labels_equal",
                                        "expected_reader_ranks_complete", "producer_and_runtime_match", "raw_oracle_independent",
                                        "exhaustive_record_comparison", "geometry_passed")}
        verification = {"expected_reader_ranks": [1, 2, 4], "reader_ranks": [1, 2, 4],
                        "raw_oracle": oracle, "prewrite": prewrite, "comparison": comparison("comparison", [1, 2, 4], sorteds),
                        "generation_receipt": proof("generation", {"schema_version": 1, "kind": "ns_exo_mesh_cache_generation", "passed": True, "prewrite_stream": prewrite,
                                                                   "single_exodus_load_for_prewrite_and_hdf5_write": True, "source_exodus": fp(source), "source_exodus_after": fp(source), "cache": fp(cache)}),
                        "reader_streams": readers,
                        "proof_files": sorteds,
                        "physical": physical}
        data = {"schema_version": 2, "kind": "ns_exo_mesh_cache_admission", "passed": True,
                "scope": "topology_coordinates_labels_equivalence", "verification_policy": "streaming-exhaustive-v1",
                "dm_name": "ns_exo_topology", "storage_version": "3.0.0", "distribution_name": None,
                "source_exodus": fp(source), "cache": fp(cache), "checks": checks,
                "producer": {"source_commit": "a" * 40, "probe_binary_sha256": "b" * 64,
                             "actual_libpetsc": {"exists": True, "path": "fixture-library", "sha256": "c" * 64, "source": "ldd"},
                             "build_receipt": {"path": "fixture-build", "sha256": "d" * 64, "bytes": 1}},
                "verification": verification}
        admission = root / "admission.json"
        entry.write_json(admission, data)
        case = {"mesh": "topology.h5", "bc_source_mesh": "source.e", "boundary": "boundary.json",
                "mesh_format": "petsc_hdf5", "mesh_name": "ns_exo_topology", "mesh_cache_admission": "admission.json"}
        manifest = {"cases": {"stream": case}, "methods": ["ras"], "profiles": {"controlled": {"argv": []}}}
        files = {"mesh": cache, "bc_source": source}
        entry.check_cache_admission(root, admission, files)
        entry.check_cache_reader_rank(data, 4)
        rejected(entry.check_cache_reader_rank, data, 128)
        identity = entry.mesh_input_identity(root, case, 4)["cache_admission"]
        assert identity["schema_version"] == 2 and identity["selected_reader_proof"]["ranks"] == 4
        records = entry.case_cache_proof_inputs(root, case)
        assert len(records) == 12 and all(Path(row["path"]).is_absolute() for row in records)
        args = SimpleNamespace(case="stream", method="ras", profile="controlled", extra=[], phase="mesh",
                               composition="multiplicative", ranks=4, coarse_weight=1, frozen_export=False)
        entry.solver_argv(root, manifest, args, root / "output")
        args.ranks = 256
        rejected(entry.solver_argv, root, manifest, args, root / "output")

        # An added actual reader expands coverage through a new admission file;
        # neither the original artifact nor its reader claim is overwritten.
        expanded = copy.deepcopy(data)
        expanded["verification"]["reader_ranks"] = expanded["verification"]["expected_reader_ranks"] = [1, 2, 4, 256]
        extra_reader = {**group("reader", 256), "format": "hdf5", "ranks": 256}
        expanded["verification"]["reader_streams"].append(extra_reader)
        expanded["verification"]["proof_files"].append(sorted_proof("reader", 256, extra_reader))
        expanded["verification"]["comparison"] = comparison("comparison-expanded", [1, 2, 4, 256], expanded["verification"]["proof_files"])
        entry.write_json(root / "expanded.json", expanded)
        entry.check_cache_admission(root, root / "expanded.json", files)
        entry.check_cache_reader_rank(expanded, 256)
        rejected(entry.check_cache_reader_rank, entry.read_json(admission), 256)

        mutations = []
        def altered():
            value = copy.deepcopy(data)
            mutations.append(value)
            return value
        altered()["kind"] = "ns_exo_mesh_cache_generation"
        altered()["verification_policy"] = "sampled-hash-only"
        altered()["schema_version"] = 3
        altered()["verification"]["reader_ranks"] = [1, 4]
        altered()["verification"]["expected_reader_ranks"] = [4, 1, 2]
        altered()["verification"]["reader_streams"].pop()
        altered()["verification"]["reader_streams"][0]["format"] = "exodus"
        altered()["verification"].pop("raw_oracle")
        altered()["verification"]["proof_files"] = []
        altered()["verification"]["physical"]["records"]["E"] += 1
        altered()["verification"]["physical"]["records"]["I"] += 1
        altered()["verification"]["physical"]["labels_registry_sha256"] = "missing"
        altered()["verification"]["raw_oracle"] = verification["generation_receipt"]
        altered()["verification"]["comparison"] = verification["generation_receipt"]
        wrong_comparison = entry.read_json(verification["comparison"]["path"])
        wrong_comparison["oracle"] = wrong_comparison["prewrite"]
        altered()["verification"]["comparison"] = proof("comparison-wrong-sort-link", wrong_comparison)
        wrong_generation = entry.read_json(verification["generation_receipt"]["path"])
        wrong_generation["single_exodus_load_for_prewrite_and_hdf5_write"] = False
        altered()["verification"]["generation_receipt"] = proof("generation-second-source-load", wrong_generation)
        wrong_sorted = entry.read_json(sorteds[0]["path"])
        wrong_sorted["labels_registry_sha256"] = "7" * 64
        altered()["verification"]["proof_files"][0] = proof("sorted-wrong-registry", wrong_sorted)
        for name in ("raw_oracle_independent", "exhaustive_record_comparison", "geometry_passed"):
            altered()["checks"][name] = False
        for name in data["verification"]["physical"]["geometry"]:
            altered()["verification"]["physical"]["geometry"][name] = False
        for value in mutations:
            entry.write_json(root / "invalid.json", value)
            rejected(entry.check_cache_admission, root, root / "invalid.json", files)
        before = Path(records[0]["path"]).read_bytes()
        Path(records[0]["path"]).write_bytes(before + b"changed")
        assert not entry.unchanged_files(records, root)["passed"]
        rejected(entry.check_cache_admission, root, admission, files)
        Path(records[0]["path"]).write_bytes(before)
        assert entry.unchanged_files(records, root)["passed"]
    print("PASS schema2 exhaustive identities, external proof closure, actual P coverage, append-only reader expansion and malformed/stale proof rejection")


if __name__ == "__main__":
    main()
