#!/usr/bin/env python3
"""Derive a backend gate from completed small experiments; no MPI or solver.

The legacy native controller may have failed only at metadata admission. Its
independently successful stream comparison is retained with that failed status.
"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run as entry

NATIVE_COMMIT = "b7a99e14a4e0d2e7270ca4704432af36d72f7cf4"
NATIVE_BINARY = "7c409f420abdd3ae1429eb494511e7f616d2f954a2f9322813fc07304c7589c2"


def require(condition, message):
    if not condition:
        raise entry.Invalid(message)


def same(left, right):
    return all(left.get(key) == right.get(key) for key in ("sha256", "bytes"))


def pinned(record):
    require(entry.cache_receipt_identity(record), "Incomplete proof identity")
    current = entry.file_fingerprint(Path(record["path"]))
    require(current.get("exists") is True and same(record, current), "Proof changed: " + record["path"])
    return entry.read_json(Path(record["path"]))


def successful(record):
    value = pinned(record)
    require(value.get("passed") is True, "Proof did not pass: " + record["path"])
    return value


def produce(validation_path):
    validation_record = entry.file_fingerprint(validation_path)
    validation = successful(validation_record)
    require(validation.get("scope") == "streaming-cache-y30-exhaustive-and-frozen-system-pilot" and
            validation.get("exodus_reader_requested") == "indexed", "Requires the completed indexed small experiment")
    for key in ("inputs_unchanged", "proofs_unchanged", "tools_unchanged", "native_references_unchanged", "geometry_api"):
        require(validation.get(key, {}).get("passed") is True, "Validation lacks successful " + key)
    require(validation.get("bc_audits_equal") is True and validation.get("unproven_rank_128_rejected") is True,
            "BC equality or strict actual-reader gate did not pass")
    negatives = validation.get("negative_controls", [])
    require({row.get("mutation") for row in negatives} == {"missing-label", "bad-facet", "changed-coordinate", "ghost-duplicate", "wrong-filehash"}
            and len(negatives) == 5 and all(row.get("rejected") is True for row in negatives), "Five native data rejections are required")
    for row in negatives:
        diagnostic = pinned(row["diagnostic"])
        commands = [command for command in validation["commands"] if command["name"] == "negative-sort-" + row["mutation"]]
        require(diagnostic.get("kind") == "ns_exo_mesh_stream_driver_failure" and diagnostic.get("passed") is False and
                diagnostic.get("partial_retained") is True and diagnostic.get("error_code") == row["error_code"] and
                diagnostic["error_code"] != "validation_or_runtime_error" and len(commands) == 1 and
                commands[0]["returncode"] == 1 and commands[0].get("error") is None, "Native rejection diagnostic differs")
    directory = validation_path.parent
    admission_record = validation["geometry_admission"]
    admission = successful(admission_record)
    generation_record = admission["verification"]["generation_receipt"]
    generation = successful(generation_record)
    explicit_crypto = generation.get("execution", {}).get("producer", {}).get("sha256_backend")
    if explicit_crypto is not None or "crypto_acceptance" in validation:
        require(explicit_crypto == "openssl-evp" and validation.get("crypto_acceptance", {}).get("passed") is True,
                "New EVP producer requires successful actual-child/build crypto acceptance")
    require(generation.get("reader_backend") == "indexed" and generation.get("single_exodus_load_for_prewrite_and_hdf5_write") is True,
            "Indexed generation was not explicitly observed in this conversion")
    reuse = validation.get("stream_builtin_key_reuse_requested")
    require(type(reuse) is bool and generation.get("stream_builtin_key_reuse") is reuse,
            "Builtin reuse control is missing or differs from generation")
    prewrite_record = admission["verification"]["prewrite"]
    prewrite = successful(prewrite_record)
    require(prewrite.get("reader_backend") == "indexed" and prewrite.get("stream_builtin_key_reuse") is reuse,
            "Observed indexed prewrite implementation differs")
    source = generation["source_exodus"]
    source_path, cache_path = Path(source["path"]), Path(generation["cache"]["path"])
    entry.check_cache_admission(entry.DEFAULT_ROOT, Path(admission_record["path"]), {"mesh": cache_path, "bc_source": source_path})
    require(admission["verification"]["reader_ranks"] == [1, 2, 4], "This small gate requires actual 1/2/4 readers")
    current_comparison_record = admission["verification"]["comparison"]
    current_comparison = successful(current_comparison_record)
    native_reference_record = validation["native_reference_comparison"]
    three_way = successful(native_reference_record)
    require(three_way.get("comparison_method") == "exhaustive-bytewise" and
            three_way.get("physical") == current_comparison["physical"], "Three-way records/geometry differ")
    native_sorted_record = three_way["prewrite"]
    native_sorted = successful(native_sorted_record)
    native_group_record = native_sorted["source_stream"]
    native_group = successful(native_group_record)
    native_generation_record = entry.file_fingerprint(Path(native_group_record["path"]).parent / "generation.json")
    native_generation = successful(native_generation_record)
    native_source = native_generation["source_exodus"]
    require(same(native_source, source) and same(native_generation["prewrite_stream"], native_group_record),
            "Native reference belongs to another source or conversion")
    native_comparison_record = entry.file_fingerprint(Path(native_sorted_record["path"]).parents[1] / "comparison.json")
    native_comparison = successful(native_comparison_record)
    require(same(native_comparison["prewrite"], native_sorted_record) and
            native_comparison.get("physical") == current_comparison["physical"], "Old native exhaustive comparison differs")
    successful(native_comparison["oracle"])
    native_producer = native_group["producer"]
    require(native_producer.get("source_commit") == NATIVE_COMMIT and native_producer.get("probe_binary_sha256") == NATIVE_BINARY,
            "Legacy native backend must be the specifically audited native-only producer")
    native_build = successful(native_producer["build_receipt"])
    require(native_build["source"]["commit"] == NATIVE_COMMIT and native_build["source"]["clean"] is True and
            native_build["binary"]["sha256"] == NATIVE_BINARY and same(entry.file_fingerprint(Path(native_build["binary"]["path"])), native_build["binary"]),
            "Pinned native-only source/build/binary identity changed")
    native_sources = [row for row in native_build["source_files"] if Path(row["path"]).name == "mesh_cache.cxx"]
    require(len(native_sources) == 1 and entry.unchanged_files(native_sources, entry.DEFAULT_ROOT)["passed"],
            "Native-only implementation source changed")
    native_text = Path(native_sources[0]["path"]).read_text()
    require("DMPlexCreateFromFile(" in native_text and "cache_exodus_reader" not in native_text and "IndexedExodus" not in native_text,
            "The pinned implementation is not the reviewed native-only Exodus loader")
    native_command_record = entry.file_fingerprint(Path(native_group_record["path"]).parent / "command.json")
    command = pinned(native_command_record)
    require(isinstance(command, list) and command[4] == native_build["binary"]["path"] and "-cache_exodus_reader" not in command and
            "-cache_format" in command and command[command.index("-cache_format") + 1] == "exodus", "Native command/backend identity differs")
    if reuse:
        baseline = validation.get("builtin_baseline", {})
        baseline_generation = successful(baseline["generation"])
        baseline_comparison = successful(baseline["comparison"])
        require(baseline_generation.get("reader_backend") == "indexed" and baseline_generation.get("stream_builtin_key_reuse") is False and
                baseline_comparison.get("physical") == current_comparison["physical"] and
                baseline_generation["execution"]["producer"]["probe_binary_sha256"] == generation["execution"]["producer"]["probe_binary_sha256"],
                "Same-binary indexed non-reuse control did not pass")
    bc_record, frozen_record = validation["bc_equivalence"], validation["frozen_comparison"]
    bc, frozen = successful(bc_record), successful(frozen_record)
    require(same(bc["source_exodus"], source) and bc["checks"]["all_inlet_coordinates_and_fields_finite_exact"] is True and
            bc["checks"]["bc_audits_equal"] is True, "Full BC source/inlet proof differs")
    inlet = successful(bc["inlet_coverage"])
    require(inlet["checks"]["inlet_coverage"]["passed"] is True, "Complete raw inlet coverage failed")
    require(successful(bc["default_audit"])["signatures"] == successful(bc["explicit_audit"])["signatures"], "Default/cache BC signatures differ")
    require(frozen.get("rtol") == 1.e-11 and frozen.get("atol") == 1.e-12 and len(frozen.get("comparisons", [])) == 1,
            "Frozen system gate uses unreviewed tolerances or missing comparisons")
    comparison = frozen["comparisons"][0]
    require(comparison.get("matrix_failing_entries") == 0 and comparison.get("rhs_passed") is True and
            comparison.get("residuals") and all(row.get("passed") is True for row in comparison["residuals"].values()),
            "Jacobian/RHS or original own/cross true residual target failed")
    for system in frozen["inputs"]:
        require(entry.unchanged_files(system["files"], entry.DEFAULT_ROOT)["passed"], "Frozen exported system changed")
    native_run_record = validation["runs"]["frozen-exodus"]["result"]
    cached_run_record = validation["runs"]["frozen-cache"]["result"]
    for record in (native_run_record, cached_run_record):
        run = successful(record)
        require(run.get("numerical_acceptance", {}).get("passed") is True and run.get("evidence_acceptance", {}).get("passed") is True,
                "Public physical-system run did not pass numerical/evidence checks")
    checks = {key: True for key in ("raw_native_indexed_records_exact", "topology_labels_geometry_passed", "bc_full_inlet_coverage_passed",
                                    "frozen_jacobian_rhs_equal", "true_residuals_passed", "native_only_producer_proved", "actual_producer_runtime_proved")}
    return {"schema_version": 1, "kind": "ns_exo_mesh_stream_backend_gate", "passed": True,
            "scope": "small_raw_native_indexed_and_physical_system_equivalence", "checks": checks,
            "native": {"source_exodus": native_source, "raw_oracle_sorted": native_comparison["oracle"], "prewrite_sorted": native_sorted_record,
                       "record_comparison": native_comparison_record, "producer": native_producer, "native_only_source_files": native_sources,
                       "command": native_command_record, "implementation_assertion": "only-DMPlexCreateFromFile-for-exodus",
                       "original_controller_status": "failed_metadata_admission_preserved"},
            "indexed": {"source_exodus": source, "raw_oracle_sorted": current_comparison["oracle"], "prewrite_sorted": current_comparison["prewrite"],
                        "generation": generation_record, "admission": admission_record, "stream_builtin_key_reuse": reuse,
                        "observed_proof": prewrite_record},
            "physical_system": {"bc_audit": bc_record, "frozen_comparison": frozen_record, "native_run": native_run_record, "cached_run": cached_run_record},
            "three_way_comparison": native_reference_record, "builtin_baseline": validation.get("builtin_baseline"), "validation": validation_record,
            "crypto_acceptance": validation.get("crypto_acceptance"),
            "limitations": ["Small-case backend correctness only; no large input admission, memory fit, speedup or PDE scalability is inferred.",
                            "The failed native controller is retained; only its separately successful exhaustive stream layer is reused."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--validation", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("A new gate path is required; never overwrite prior evidence")
    try:
        result = produce(args.validation.resolve())
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        result = {"schema_version": 1, "kind": "ns_exo_mesh_stream_backend_gate", "passed": False, "error": type(error).__name__ + ": " + str(error)}
    entry.write_json(args.output, result)
    print(json.dumps({"output": str(args.output), "passed": result["passed"]}))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
