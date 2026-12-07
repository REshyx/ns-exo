#!/usr/bin/env python3
"""Exercise dual-input metadata and reject incomplete cache admission.

These are controller fixtures, not actual HDF5 files or geometry proofs.
"""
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
    raise AssertionError("Incomplete or untracked mesh input was accepted")


def options(**changes):
    values = dict(case="legacy", method="ras", profile="controlled", extra=[], phase="linear",
                  composition="multiplicative", ranks=4, coarse_weight=1, frozen_export=False)
    values.update(changes)
    return SimpleNamespace(**values)


def main():
    with tempfile.TemporaryDirectory(prefix="ddconf-bc-source-fixture-") as temporary:
        root = Path(temporary)
        (root / "geometry").mkdir()
        (root / "cases").mkdir()
        fine = root / "geometry/fine.e"
        fields = root / "geometry/bc.e"
        cache = root / "geometry/cache.h5"
        fine.write_bytes(b"CDF\x01fixture-original")
        fields.write_bytes(b"CDF\x01fixture-fields")
        cache.write_bytes(b"\x89HDF\r\n\x1a\nfixture-cache")
        (root / "cases/boundary.json").write_text(json.dumps({"version": 1, "inlets": [], "outlet": {}}))
        admission = {"schema_version": 1, "kind": "ns_exo_mesh_cache_admission", "passed": True,
                     "scope": "topology_coordinates_labels_equivalence", "dm_name": "ns_exo_topology",
                     "storage_version": "3.0.0", "distribution_name": None,
                     "source_exodus": {"path": str(fields), "sha256": entry.digest(fields), "bytes": fields.stat().st_size},
                     "cache": {"path": str(cache), "sha256": entry.digest(cache), "bytes": cache.stat().st_size},
                     "checks": {key: True for key in ("source_unchanged", "cache_unchanged", "physical_topology_coordinates_labels_equal", "expected_reader_ranks_complete", "producer_and_runtime_match")},
                     "producer": {"source_commit": "a" * 40, "probe_binary_sha256": "b" * 64,
                                  "actual_libpetsc": {"exists": True, "path": "fixture-lib", "sha256": "c" * 64, "bytes": 1, "source": "ldd"},
                                  "build_receipt": {"path": "fixture-build", "sha256": "d" * 64, "bytes": 1}},
                     "verification": {"reader_ranks": [1, 2, 4],
                                      "probe_receipts": [{"path": "fixture-probe-" + str(i), "sha256": str(i) * 64, "bytes": 1,
                                                          "ranks": ranks, "format": fmt, "passed": True}
                                                         for i, (fmt, ranks) in enumerate((("exodus", 1), ("hdf5", 1), ("hdf5", 2), ("hdf5", 4)), 1)],
                                      "generation_receipt": {"path": "fixture-generation", "sha256": "e" * 64, "bytes": 1},
                                      "physical": {"sha256": "f" * 64}}}
        receipt = root / "geometry/admission.json"
        entry.write_json(receipt, admission)
        base = {"mesh": "geometry/fine.e", "boundary": "cases/boundary.json"}
        cached = {**base, "mesh": "geometry/cache.h5", "bc_source_mesh": "geometry/bc.e",
                  "mesh_format": "petsc_hdf5", "mesh_name": "ns_exo_topology", "mesh_cache_admission": "geometry/admission.json"}
        manifest = {"methods": ["ras"], "profiles": {"controlled": {"argv": []}},
                    "cases": {"legacy": base, "dual-exodus": {**base, "bc_source_mesh": "geometry/bc.e"}, "cache": cached}}

        _, files, closure = entry.selected_inputs(root, manifest, "legacy", "ras")
        assert set(files) == {"mesh", "boundary"} and set(closure) == {fine, root / "cases/boundary.json"}
        identity = entry.mesh_input_identity(root, base)
        assert identity["bc_source_default"] and identity["bc_source_mesh"] == identity["mesh"]
        argv, _, original_hash = entry.solver_argv(root, manifest, options(), root / "run-a")
        assert "-bc_source_mesh" not in argv and "-dm_plex_name" not in argv and "-bench_frozen_export_prefix" not in argv
        argv2, _, same_hash = entry.solver_argv(root, manifest, options(), root / "run-b")
        assert original_hash == same_hash
        _, dual, closure = entry.selected_inputs(root, manifest, "dual-exodus", "ras")
        assert dual["bc_source"] == fields and fields in closure
        argv, closure, _ = entry.solver_argv(root, manifest, options(case="cache"), root / "run-cache")
        assert {fields, cache, receipt}.issubset(closure)
        assert argv[argv.index("-mesh") + 1] == str(cache)
        assert argv[argv.index("-bc_source_mesh") + 1] == str(fields)
        assert argv[argv.index("-dm_plex_name") + 1] == "ns_exo_topology"
        assert not entry.mesh_input_identity(root, cached)["bc_source_default"]

        for key in ("bc_source_mesh", "mesh_cache_admission"):
            invalid = copy.deepcopy(manifest)
            del invalid["cases"]["cache"][key]
            rejected(entry.selected_inputs, root, invalid, "cache", "ras")
        for key, value in (("mesh_format", "automatic"), ("mesh_name", "other_name"), ("bc_source_mesh", ""), ("bc_source_mesh", "../outside.e")):
            invalid = copy.deepcopy(manifest)
            invalid["cases"]["cache"][key] = value
            rejected(entry.selected_inputs, root, invalid, "cache", "ras")
        for key, value in (("kind", "ns_exo_mesh_cache_generation"), ("passed", False), ("storage_version", "1.0.0"),
                           ("dm_name", "other_name"), ("distribution_name", "ranks-4"), ("producer", {}), ("verification", {})):
            invalid = copy.deepcopy(admission)
            invalid[key] = value
            entry.write_json(receipt, invalid)
            rejected(entry.selected_inputs, root, manifest, "cache", "ras")
        for key in admission["checks"]:
            invalid = copy.deepcopy(admission)
            invalid["checks"][key] = False
            entry.write_json(receipt, invalid)
            rejected(entry.selected_inputs, root, manifest, "cache", "ras")
        for change in ("missing-reader", "wrong-reader-list", "no-physical-hash", "no-actual-petsc"):
            invalid = copy.deepcopy(admission)
            if change == "missing-reader":
                invalid["verification"]["probe_receipts"].pop()
            elif change == "wrong-reader-list":
                invalid["verification"]["reader_ranks"] = [1, 4]
            elif change == "no-physical-hash":
                invalid["verification"]["physical"] = {}
            else:
                invalid["producer"].pop("actual_libpetsc")
            entry.write_json(receipt, invalid)
            rejected(entry.selected_inputs, root, manifest, "cache", "ras")
        entry.write_json(receipt, [])
        rejected(entry.selected_inputs, root, manifest, "cache", "ras")
        entry.write_json(receipt, admission)
        for path in (cache, fields):
            original = path.read_bytes()
            path.write_bytes(original + b"mutated")
            rejected(entry.selected_inputs, root, manifest, "cache", "ras")
            path.write_bytes(original)
        unmarked = copy.deepcopy(manifest)
        unmarked["cases"]["cache"] = {**base, "mesh": "geometry/cache.h5"}
        rejected(entry.selected_inputs, root, unmarked, "cache", "ras")

        for flag in ("-bc_source_mesh", "-dm_plex_name", "-dm_plex_create_from_hdf5_xdmf", "-dm_plex_interpolate", "-bench_frozen_export_prefix"):
            rejected(entry.validate_extra, [flag, "untracked"])
            rejected(entry.validate_extra, [flag + "=untracked"])
        hidden = copy.deepcopy(manifest)
        hidden["profiles"]["controlled"]["argv"] = ["-bc_source_mesh", str(fields)]
        rejected(entry.solver_argv, root, hidden, options(), root / "hidden")
        exported, _, export_hash = entry.solver_argv(root, manifest, options(frozen_export=True), root / "exported")
        assert exported[exported.index("-bench_frozen_export_prefix") + 1] == str(root / "exported/frozen")
        assert export_hash != original_hash
        rejected(entry.solver_argv, root, manifest, options(frozen_export=True, phase="mesh"), root / "invalid")
        rejected(entry.solver_argv, root, manifest, options(frozen_export=True, composition="compare"), root / "invalid")
        parsed = entry.parse_arguments(["run", "--platform", "local", "--ranks", "1", "--campaign", "fixture", "--run-id", "one", "--frozen-export"])
        assert parsed.frozen_export
    print("PASS default Exodus fallback metadata, dual closure, admitted cache identity, mutation rejection and tracked frozen diagnostics")


if __name__ == "__main__":
    main()
