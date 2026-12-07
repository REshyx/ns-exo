#!/usr/bin/env python3
"""Fresh, versioned ns-exo experiment entry. Python standard library only."""

import argparse
import collections
import csv
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import shlex
import shutil
import subprocess
import sys
import time

SCHEMA = 1
DEFAULT_ROOT = Path(__file__).resolve().parents[2]
NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,100}$")
OLD_WORK = re.compile(r"^work[0-9]+(?:[-_].*)?$", re.I)
STRUCTURAL = {
    "-mesh", "-bc_source_mesh", "-bc_config", "-mesh_coarse", "-mesh_coarse_repart", "-mesh_repart_both",
    "-mesh_coarsen_serial_first", "-centerline", "-centerline_galerkin", "-centerline_residual",
    "-centerline_full_pressure", "-parmmg_coarsen_levels", "-mesh_coarsen_hsiz", "-mesh_coarsen_hmin_frac",
    "-dm_plex_metric_num_iterations", "-dm_plex_metric_nobalancing", "-bench_phase", "-bench_composition",
    "-bench_coarse_weight", "-bench_replay", "-bench_snapshot_dir", "-bench_snapshot_steps",
    "-bench_frozen_export_prefix",
    "-bench_cycle",
    "-pc_type", "-pc_asm_type", "-pc_asm_dm_subdomains", "-log_view", "-options_view",
    "-options_view_file", "-options_file", "-options_file_yaml", "-options_string", "-skip_petscrc",
    "-ksp_converged_maxits", "-ts_error_if_step_fails",
    "-dm_refine", "-dm_refine_hierarchy", "-dm_coarsen", "-dm_coarsen_hierarchy",
    "-dm_plex_transform_type", "-dm_plex_box_faces", "-dm_plex_filename",
    "-dm_plex_name", "-dm_plex_interpolate", "-dm_plex_create_from_hdf5_xdmf",
    "-dm_plex_hdf5_force_sequential", "-dm_plex_view_hdf5_storage_version", "-dm_plex_distribution_name",
    "-wk_rc_preallocate_graph",
}
RC_GRAPH_PROFILES = {
    "controlled_rc_graph_off": "false",
    "controlled_rc_graph": "true",
}
HIDDEN_ENV = ("PETSC_OPTIONS", "PETSC_OPTIONS_YAML")
# Required observations in the platform transport_environment schema version 1.
# Extra recorded keys remain part of the identity, including future captures.
TRANSPORT_CAPTURE_BASE_KEYS = frozenset((
    "UCX_TLS", "UCX_NET_DEVICES", "UCX_SHM_DEVICES", "UCX_SELF_DEVICES",
    "UCX_UNIFIED_MODE", "UCX_MEMTYPE_CACHE", "UCX_IB_GID_INDEX", "UCX_IB_ADDR_TYPE",
    "UCX_MAX_RNDV_RAILS", "UCX_RNDV_THRESH", "OMPI_MCA_pml", "OMPI_MCA_btl",
    "OMPI_MCA_coll", "OMPI_MCA_coll_hcoll_enable", "OMPI_MCA_coll_ucc_enable",
    "OMPI_MCA_coll_ucg_enable",
))


class Invalid(ValueError):
    pass


def stamp():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def write_json(path, data):
    path = Path(path)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    temp.replace(path)


def read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise Invalid(f"Cannot read JSON {path}: {exc}") from exc


def capture(argv, cwd=None, timeout=20):
    try:
        p = subprocess.run(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, errors="replace", timeout=timeout)
        return {"argv": [str(x) for x in argv], "returncode": p.returncode, "output": p.stdout}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"argv": [str(x) for x in argv], "returncode": None, "error": str(exc)}


def execute(argv, root, env, logfile, timeout):
    """Keep MPI descendants in one process group and retain failure evidence."""
    proc = None
    try:
        with logfile.open("w", encoding="utf-8") as log:
            proc = subprocess.Popen(argv, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT,
                                    start_new_session=os.name == "posix")
            return proc.wait(timeout=timeout if timeout > 0 else None), None
    except (OSError, subprocess.TimeoutExpired, KeyboardInterrupt) as exc:
        if proc is not None and proc.poll() is None:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGTERM)
            else:
                proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                if os.name == "posix":
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
                proc.wait()
        return proc.returncode if proc else None, type(exc).__name__ + ": " + str(exc)


def git_state(root):
    commit = capture(["git", "rev-parse", "HEAD"], root)
    status = capture(["git", "status", "--porcelain", "--untracked-files=normal"], root)
    branch = capture(["git", "symbolic-ref", "-q", "HEAD"], root)
    if commit["returncode"] != 0 or status["returncode"] != 0:
        raise Invalid("A readable Git checkout is required for source provenance")
    name = branch.get("output", "").strip() if branch.get("returncode") == 0 else ""
    if name.startswith("refs/heads/"):
        name = name[len("refs/heads/"):]
    return {"commit": commit["output"].strip(), "branch": name,
            "clean": not status["output"].strip(), "status_porcelain": status["output"]}


def numerical_sources(root):
    tracked = capture(["git", "ls-files", "-z", "--", "Makefile", "src", "config/petsc"], root)
    if tracked["returncode"] != 0:
        raise Invalid("Cannot inventory numerical source files")
    names = sorted(x for x in tracked["output"].split("\0") if x)
    if "Makefile" not in names or not any(x.startswith("src/") for x in names):
        raise Invalid("Numerical source inventory must contain Makefile and src/")
    files = [{"path": name, "sha256": digest(root / name), "bytes": (root / name).stat().st_size} for name in names]
    canonical = json.dumps(files, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return {"sha256": hashlib.sha256(canonical).hexdigest(), "files": files}


def unchanged_files(records, root):
    changes = []
    for record in records:
        path = Path(record["path"])
        if not path.is_absolute():
            path = root / path
        try:
            same = path.is_file() and digest(path) == record["sha256"]
        except OSError:
            same = False
        if not same:
            changes.append(record["path"])
    return {"passed": not changes, "changed_or_missing": changes}


def build_receipt(root, exe, required):
    path = root / "build/ddconf-build.json"
    if not path.is_file():
        if required:
            raise Invalid("Formal solver runs require build/ddconf-build.json; run experiments/ddconf/build.py after sourcing the platform environment")
        return {"present": False, "validated": False}
    receipt = read_json(path)
    errors = []
    if receipt.get("schema_version") != SCHEMA or receipt.get("passed") is not True or receipt.get("status") != "passed":
        errors.append("build did not complete with a valid passed receipt")
    if receipt.get("source_files", {}).get("sha256") != numerical_sources(root)["sha256"]:
        errors.append("current numerical sources differ from the built source collection")
    if receipt.get("executable", {}).get("sha256") != digest(exe):
        errors.append("ns_fem does not match the built executable")
    dependencies = receipt.get("dependencies", {}).get("files", [])
    if not isinstance(dependencies, list) or len(dependencies) < 3:
        errors.append("build receipt lacks PETSc configuration/library fingerprints")
        dependencies = []
    deps_check = unchanged_files(dependencies, root)
    if not deps_check["passed"]:
        errors.append("built PETSc dependency files have changed or disappeared")
    named = receipt.get("dependencies", {})
    for key in ("petscconf", "petscvariables", "libpetsc", "actual_libpetsc"):
        if not valid_fingerprint(named.get(key)):
            errors.append("build receipt lacks a valid " + key + " fingerprint")
    actual = named.get("actual_libpetsc", {})
    if actual.get("source") != "ldd":
        errors.append("build receipt actual PETSc library was not resolved from ldd")
    if actual.get("sha256") != named.get("libpetsc", {}).get("sha256"):
        errors.append("build PETSc prefix library differs from the library actually resolved by ldd")
    if valid_fingerprint(actual) and not unchanged_files([actual], root)["passed"]:
        errors.append("PETSc library resolved during the build has changed or disappeared")
    if required and errors:
        raise Invalid("Invalid build receipt: " + "; ".join(errors))
    return {"present": True, "validated": not errors, "errors": errors,
            "path": str(path.relative_to(root)), "sha256": digest(path), "receipt": receipt}


def in_root(root, path, require=True):
    raw = Path(path)
    candidate = (raw if raw.is_absolute() else root / raw).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise Invalid(f"Path is outside this ns-exo checkout: {candidate}") from exc
    if require and not candidate.is_file():
        raise Invalid(f"Required file is missing: {candidate}")
    return candidate


def executable_path(root, value):
    path = in_root(root, value or "ns_fem")
    relative = path.relative_to(root.resolve())
    if path.name != "ns_fem" or OLD_WORK.match(root.name) or any(OLD_WORK.match(part) for part in relative.parts):
        raise Invalid("Use this checkout's ns_fem, never an archived work* executable")
    if not os.access(path, os.X_OK):
        raise Invalid(f"Solver is not executable: {path}")
    return path


def load_manifest(root, value=None):
    path = in_root(root, value or "experiments/ddconf/manifest.json")
    data = read_json(path)
    if data.get("schema_version") != SCHEMA:
        raise Invalid(f"Unsupported manifest schema in {path}")
    for key, kind in (("experiments", dict), ("cases", dict), ("profiles", dict), ("tools", dict), ("methods", list)):
        if not isinstance(data.get(key), kind):
            raise Invalid(f"manifest.{key} must be {kind.__name__}")
    return path, data


def boundary_inputs(root, path):
    boundary = read_json(path)
    if boundary.get("version") != 1:
        raise Invalid(f"Unsupported boundary version: {path}")
    result = [path]
    entries = [boundary.get("inlet_scale_file"), boundary.get("outlet", {}).get("parameters")]
    entries.extend(x.get("scale_file") for x in boundary.get("inlets", []))
    for entry in entries:
        if entry:
            if not isinstance(entry, str):
                raise Invalid(f"Boundary input path must be a string: {path}")
            result.append(in_root(root, path.parent / entry))
    return result


def check_mesh(path):
    with path.open("rb") as src:
        magic = src.read(8)
    if not (magic[:4] in (b"CDF\x01", b"CDF\x02", b"CDF\x05") or magic == b"\x89HDF\r\n\x1a\n"):
        raise Invalid(f"Not a NetCDF/Exodus mesh (possibly a Windows symlink text): {path}")


def cache_receipt_identity(value):
    return (isinstance(value, dict) and isinstance(value.get("path"), str) and bool(value["path"])
            and isinstance(value.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", value["sha256"]) is not None
            and type(value.get("bytes")) is int and value["bytes"] > 0)


def stream_cache_proof_inputs(root, data):
    """Freeze small proof receipts; exhaustive payload identity is in them.

    Proof JSON may live beside an immutable external conversion campaign. It is
    read-only provenance, distinct from the in-project mesh/BC input paths.
    """
    verification = data["verification"]
    named = [(key, verification.get(key)) for key in ("raw_oracle", "prewrite", "comparison", "generation_receipt")]
    named += [("reader_p" + str(row["ranks"]), row) for row in verification["reader_streams"]]
    named += [("proof_file_" + str(i), row) for i, row in enumerate(verification["proof_files"])]
    unique = {}
    for role, record in named:
        if not cache_receipt_identity(record):
            raise Invalid("Streaming admission has incomplete " + role + " receipt identity")
        path = Path(record["path"])
        path = (path if path.is_absolute() else root / path).resolve()
        if not path.is_file() or path.stat().st_size != record["bytes"] or digest(path) != record["sha256"]:
            raise Invalid("Streaming proof receipt changed or disappeared: " + str(path))
        if str(path) in unique:
            if unique[str(path)]["sha256"] != record["sha256"]:
                raise Invalid("Conflicting streaming proof identities")
            unique[str(path)]["roles"].append(role)
        else:
            unique[str(path)] = {"path": str(path), "sha256": record["sha256"], "bytes": record["bytes"], "roles": [role]}
    return [unique[key] for key in sorted(unique)]


def check_stream_proof_semantics(root, data):
    verification = data["verification"]
    contract = "ddconf-mesh-stream-v1"

    def load(record, kind, schema):
        path = Path(record["path"])
        path = path if path.is_absolute() else root / path
        value = read_json(path)
        if (not isinstance(value, dict) or type(value.get("schema_version")) is not int
                or value["schema_version"] != schema or value.get("kind") != kind or value.get("passed") is not True):
            raise Invalid("Streaming proof has wrong kind/schema/success: " + str(path))
        return value

    def same_file(left, right):
        return isinstance(left, dict) and all(left.get(key) == right[key] for key in ("sha256", "bytes"))

    def input_matches(value, expected):
        if not same_file(value.get("input"), expected) or not same_file(value.get("input_after"), expected):
            raise Invalid("Streaming receipt does not bind unchanged source/cache input")

    raw = load(verification["raw_oracle"], "ns_exo_mesh_stream_raw_oracle", 1)
    if (raw.get("contract") != contract or raw.get("phase") != "oracle" or raw.get("format") != "raw-exodus"
            or type(raw.get("ranks")) is not int or raw["ranks"] != 1 or raw.get("independent_raw_netcdf") is not True
            or not isinstance(raw.get("execution"), dict) or not raw["execution"]):
        raise Invalid("Streaming raw oracle is not an independent raw Exodus receipt")
    input_matches(raw, data["source_exodus"])
    groups = {("oracle", 1): (verification["raw_oracle"], data["source_exodus"])}
    for record, phase, format_name, expected_input in [(verification["prewrite"], "prewrite", "exodus", data["source_exodus"])] + [
            (row, "reader", "hdf5", data["cache"]) for row in verification["reader_streams"]]:
        value = load(record, "ns_exo_mesh_stream", 1)
        ranks = value.get("ranks")
        if (value.get("contract") != contract or value.get("phase") != phase or value.get("format") != format_name
                or type(ranks) is not int or ranks < 1 or not isinstance(value.get("execution"), dict) or not value["execution"]
                or not isinstance(value.get("rank_manifests"), list) or len(value["rank_manifests"]) != ranks
                or not all(cache_receipt_identity(row) for row in value["rank_manifests"])
                or (phase == "prewrite" and ranks != 1)
                or (phase == "reader" and ranks != record["ranks"])):
            raise Invalid("Streaming prewrite/reader receipt role or actual rank identity differs")
        input_matches(value, expected_input)
        groups[(phase, ranks)] = (record, expected_input)
    generated = load(verification["generation_receipt"], "ns_exo_mesh_cache_generation", 1)
    if (not same_file(generated.get("prewrite_stream"), verification["prewrite"])
            or generated.get("single_exodus_load_for_prewrite_and_hdf5_write") is not True
            or not same_file(generated.get("source_exodus"), data["source_exodus"])
            or not same_file(generated.get("source_exodus_after"), data["source_exodus"])
            or not same_file(generated.get("cache"), data["cache"])):
        raise Invalid("Generation did not bind this same-load prewrite stream")
    comparison = load(verification["comparison"], "ns_exo_mesh_stream_comparison", 2)
    if (comparison.get("verification_policy") != "streaming-exhaustive-v1"
            or comparison.get("scope") != "exhaustive_binary_records_and_geometry" or comparison.get("comparison_method") != "exhaustive-bytewise"
            or comparison.get("expected_reader_ranks") != verification["expected_reader_ranks"]
            or comparison.get("reader_ranks") != verification["reader_ranks"] or comparison.get("physical") != verification["physical"]):
        raise Invalid("Streaming comparison is not the declared exhaustive bytewise/geometry proof")
    seen, bucket_bits, sorted_refs = set(), None, {}
    for record in verification["proof_files"]:
        value = load(record, "ns_exo_mesh_stream_sorted", 1)
        role, ranks = value.get("role"), value.get("ranks")
        if not isinstance(role, str) or type(ranks) is not int or (role, ranks) not in groups or (role, ranks) in seen:
            raise Invalid("Missing, duplicate or unrelated streaming sorted-proof role")
        seen.add((role, ranks))
        sorted_refs[(role, ranks)] = record
        group, expected_input = groups[(role, ranks)]
        expected_format = "raw-exodus" if role == "oracle" else "exodus" if role == "prewrite" else "hdf5"
        if value.get("format") != expected_format or not same_file(value.get("input"), expected_input) or not same_file(value.get("source_stream"), group):
            raise Invalid("Sorted streaming proof is not tied to the declared raw/prewrite/reader stream")
        if type(value.get("bucket_bits")) is not int or not 0 <= value["bucket_bits"] <= 6:
            raise Invalid("Sorted streaming proof lacks bucket configuration")
        if bucket_bits is None:
            bucket_bits = value["bucket_bits"]
        elif bucket_bits != value["bucket_bits"]:
            raise Invalid("Sorted proofs use different bucket configurations")
        if not all(isinstance(value.get(key), dict) for key in ("records", "counts", "geometry", "streams")):
            raise Invalid("Sorted proof count/geometry/stream metadata is incomplete")
        if any(value.get("records", {}).get(key) != verification["physical"]["records"][key] for key in ("E", "I", "L")):
            raise Invalid("Sorted-proof exhaustive record counts differ")
        if any(value.get("counts", {}).get(key) != verification["physical"]["counts"][key] for key in ("vertices", "edges", "faces", "tetrahedra", "boundary_faces")):
            raise Invalid("Sorted-proof physical entity counts differ")
        if value.get("labels_registry_sha256") != verification["physical"]["labels_registry_sha256"]:
            raise Invalid("Sorted-proof label registry differs from the exhaustive comparison")
        for key in ("passed", "face_incidence_1_or_2", "boundary_covered_once", "positive_volumes", "finite_positive_boundary_area"):
            if value.get("geometry", {}).get(key) is not True:
                raise Invalid("Sorted-proof geometry did not pass: " + key)
        for kind, width in (("E", 104), ("I", 128), ("L", 120)):
            streams = value.get("streams", {}).get(kind)
            if (not isinstance(streams, list) or len(streams) != 1 << value["bucket_bits"]
                    or not all(isinstance(row, dict) and type(row.get("record_bytes")) is int and row["record_bytes"] == width and type(row.get("records")) is int and row["records"] >= 0
                               and isinstance(row.get("path"), str) and row["path"]
                               and row.get("bytes") == width * row["records"] and isinstance(row.get("sha256"), str)
                               and re.fullmatch(r"[0-9a-f]{64}", row["sha256"]) is not None for row in streams)
                    or sum(row["records"] for row in streams) != verification["physical"]["records"][kind]):
                raise Invalid("Sorted proof lacks fixed-width exhaustive " + kind + " bucket identities")
    if seen != groups.keys():
        raise Invalid("Streaming proof_files do not cover raw oracle, prewrite and all actual readers")
    compared_readers = comparison.get("readers", [])
    if (not same_file(comparison.get("oracle"), sorted_refs[("oracle", 1)])
            or not same_file(comparison.get("prewrite"), sorted_refs[("prewrite", 1)])
            or not isinstance(compared_readers, list) or len(compared_readers) != len(verification["reader_ranks"])
            or not all(isinstance(row, dict) and type(row.get("ranks")) is int for row in compared_readers)
            or sorted(row.get("ranks", -1) for row in compared_readers) != verification["reader_ranks"]
            or not all(same_file(row, sorted_refs[("reader", row["ranks"])]) for row in compared_readers)):
        raise Invalid("Exhaustive comparison does not bind all declared sorted proof files")


def check_stream_cache_verification(root, data):
    if data.get("verification_policy") != "streaming-exhaustive-v1":
        raise Invalid("Schema2 cache admission requires streaming-exhaustive-v1")
    verification = data["verification"]
    expected, actual = verification.get("expected_reader_ranks"), verification.get("reader_ranks")
    if (not isinstance(expected, list) or not expected or not all(type(rank) is int and rank > 0 for rank in expected)
            or expected != sorted(set(expected)) or not isinstance(actual, list)
            or not all(type(rank) is int for rank in actual) or actual != expected):
        raise Invalid("Streaming expected/actual reader ranks must be the same explicit sorted unique list")
    readers = verification.get("reader_streams")
    if (not isinstance(readers, list) or len(readers) != len(actual)
            or not all(cache_receipt_identity(row) and row.get("format") == "hdf5" and type(row.get("ranks")) is int for row in readers)
            or sorted(row["ranks"] for row in readers) != actual):
        raise Invalid("Streaming admission lacks complete actual reader proof identities")
    if not isinstance(verification.get("proof_files"), list) or not verification["proof_files"]:
        raise Invalid("Streaming admission lacks exhaustive comparison proof files")
    physical = verification.get("physical", {})
    geometry = physical.get("geometry", {}) if isinstance(physical, dict) else {}
    for key in ("passed", "face_incidence_1_or_2", "boundary_covered_once", "positive_volumes", "finite_positive_boundary_area"):
        if not isinstance(geometry, dict) or geometry.get(key) is not True:
            raise Invalid("Streaming geometry check not passed: " + key)
    for key in ("sha256", "labels_registry_sha256"):
        if re.fullmatch(r"[0-9a-f]{64}", str(physical.get(key, ""))) is None:
            raise Invalid("Streaming physical identity missing " + key)
    counts, records = physical.get("counts", {}), physical.get("records", {})
    if (not isinstance(counts, dict) or not isinstance(records, dict)
            or not all(type(counts.get(key)) is int and counts[key] > 0 for key in ("vertices", "tetrahedra", "edges", "faces", "boundary_faces"))
            or not all(type(records.get(key)) is int and records[key] > 0 for key in ("E", "I", "L"))):
        raise Invalid("Streaming proof must record exhaustive TET4/entity/incidence/label counts")
    if (records["E"] != sum(counts[key] for key in ("vertices", "edges", "faces", "tetrahedra"))
            or records["I"] != 4 * counts["tetrahedra"] or records["I"] != 2 * counts["faces"] - counts["boundary_faces"] or records["L"] < 2 * records["E"]):
        raise Invalid("Streaming exhaustive record counts contradict TET4 incidence identities")
    stream_cache_proof_inputs(root, data)
    check_stream_proof_semantics(root, data)


def check_cache_reader_rank(data, ranks):
    if data.get("schema_version") == 2 and ranks not in data["verification"]["reader_ranks"]:
        raise Invalid("Schema2 cache has no actual reader proof for requested ranks=" + str(ranks))


def case_cache_proof_inputs(root, case):
    if case.get("mesh_format") != "petsc_hdf5":
        return []
    data = read_json(in_root(root, case["mesh_cache_admission"]))
    return stream_cache_proof_inputs(root, data) if data.get("schema_version") == 2 else []


def check_cache_admission(root, path, files):
    """Require physical cache equivalence, not merely a successful conversion."""
    data = read_json(path)
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int:
        raise Invalid("Cache admission must be a versioned JSON object")
    schema = data.get("schema_version")
    if schema not in (1, 2):
        raise Invalid("Unsupported cache admission schema")
    identity = {"schema_version": schema, "kind": "ns_exo_mesh_cache_admission", "passed": True,
                "scope": "topology_coordinates_labels_equivalence", "dm_name": "ns_exo_topology",
                "storage_version": "3.0.0", "distribution_name": None}
    for key, expected in identity.items():
        if key not in data or data[key] != expected or (key == "passed" and data[key] is not True):
            raise Invalid("Cache admission has invalid " + key + ": " + str(path))
    checks = data.get("checks", {})
    for key in ("source_unchanged", "cache_unchanged", "physical_topology_coordinates_labels_equal", "expected_reader_ranks_complete", "producer_and_runtime_match"):
        if not isinstance(checks, dict) or checks.get(key) is not True:
            raise Invalid("Cache admission lacks a passed " + key + " check")
    if schema == 2:
        for key in ("raw_oracle_independent", "exhaustive_record_comparison", "geometry_passed"):
            if checks.get(key) is not True:
                raise Invalid("Streaming cache admission lacks a passed " + key + " check")
    for key, input_key in (("source_exodus", "bc_source"), ("cache", "mesh")):
        fingerprint = data.get(key, {})
        current = files[input_key]
        if (not isinstance(fingerprint, dict) or not isinstance(fingerprint.get("path"), str) or not fingerprint["path"] or
                fingerprint.get("sha256") != digest(current) or fingerprint.get("bytes") != current.stat().st_size):
            raise Invalid("Cache admission does not match actual " + key + " input")
    producer, verification = data.get("producer"), data.get("verification")
    if not isinstance(producer, dict) or not producer or not isinstance(verification, dict) or not verification:
        raise Invalid("Cache admission is missing producer/verification provenance")
    actual_petsc = producer.get("actual_libpetsc", {})
    if (not isinstance(producer.get("source_commit"), str) or re.fullmatch(r"[0-9a-f]{40}", producer["source_commit"]) is None
            or not isinstance(producer.get("probe_binary_sha256"), str) or re.fullmatch(r"[0-9a-f]{64}", producer["probe_binary_sha256"]) is None
            or not cache_receipt_identity(producer.get("build_receipt")) or not valid_fingerprint(actual_petsc)
            or actual_petsc.get("source") != "ldd"):
        raise Invalid("Cache admission lacks built probe/source/actual PETSc identities")
    if schema == 2:
        check_stream_cache_verification(root, data)
        return data
    probes = verification.get("probe_receipts", [])
    if (verification.get("reader_ranks") != [1, 2, 4] or not all(type(rank) is int for rank in verification.get("reader_ranks", []))
            or not isinstance(probes, list) or len(probes) != 4
            or not all(cache_receipt_identity(row) and row.get("passed") is True and isinstance(row.get("format"), str) and type(row.get("ranks")) is int for row in probes)
            or {(row.get("format"), row.get("ranks")) for row in probes} != {("exodus", 1), ("hdf5", 1), ("hdf5", 2), ("hdf5", 4)}
            or not cache_receipt_identity(verification.get("generation_receipt"))
            or not isinstance(verification.get("physical"), dict)
            or re.fullmatch(r"[0-9a-f]{64}", str(verification["physical"].get("sha256", ""))) is None):
        raise Invalid("Cache admission lacks complete 1/2/4-rank physical-equivalence proof identities")
    return data


def mesh_input_identity(root, case, requested_ranks=None):
    source = case.get("bc_source_mesh", case["mesh"])
    result = {"mesh_format": case.get("mesh_format", "exodus"),
              "mesh": str(in_root(root, case["mesh"]).relative_to(root)),
              "bc_source_mesh": str(in_root(root, source).relative_to(root)),
              "bc_source_default": "bc_source_mesh" not in case,
              "mesh_name": case.get("mesh_name", "ns_exo_topology" if case.get("mesh_format") == "petsc_hdf5" else None)}
    if "mesh_cache_admission" in case:
        path = in_root(root, case["mesh_cache_admission"])
        admission = read_json(path)
        verification = admission.get("verification", {})
        result["cache_admission"] = {"path": str(path.relative_to(root)), "sha256": digest(path),
                                     "schema_version": admission.get("schema_version"), "scope": admission.get("scope"),
                                     "verification_policy": admission.get("verification_policy"),
                                     "reader_ranks": verification.get("reader_ranks")}
        if admission.get("schema_version") == 2:
            result["cache_admission"]["expected_reader_ranks"] = verification.get("expected_reader_ranks")
            if requested_ranks is not None:
                check_cache_reader_rank(admission, requested_ranks)
                result["cache_admission"]["selected_reader_proof"] = next(row for row in verification["reader_streams"] if row["ranks"] == requested_ranks)
    return result


def selected_inputs(root, manifest, case_name, method):
    try:
        case = manifest["cases"][case_name]
    except KeyError as exc:
        raise Invalid(f"Unknown case {case_name}") from exc
    if method not in manifest["methods"]:
        raise Invalid(f"Unknown method {method}")
    mesh_format = case.get("mesh_format", "exodus")
    if mesh_format not in ("exodus", "petsc_hdf5"):
        raise Invalid("mesh_format must be exodus or petsc_hdf5")
    for key in ("bc_source_mesh", "mesh_name", "mesh_cache_admission"):
        if key in case and (not isinstance(case[key], str) or not case[key]):
            raise Invalid("case." + key + " must be a nonempty string")
    files = {"mesh": in_root(root, case["mesh"]), "boundary": in_root(root, case["boundary"])}
    if "bc_source_mesh" in case:
        files["bc_source"] = in_root(root, case["bc_source_mesh"])
        check_mesh(files["bc_source"])
    if mesh_format == "petsc_hdf5":
        if "bc_source" not in files or "mesh_cache_admission" not in case:
            raise Invalid("PETSc HDF5 requires explicit bc_source_mesh and mesh_cache_admission")
        if case.get("mesh_name", "ns_exo_topology") != "ns_exo_topology":
            raise Invalid("Admitted PETSc HDF5 must use mesh_name ns_exo_topology")
        with files["mesh"].open("rb") as stream:
            if stream.read(8) != b"\x89HDF\r\n\x1a\n":
                raise Invalid("PETSc HDF5 cache lacks the HDF5 signature")
        files["cache_admission"] = in_root(root, case["mesh_cache_admission"])
        check_cache_admission(root, files["cache_admission"], files)
    elif "mesh_name" in case or "mesh_cache_admission" in case or files["mesh"].suffix.lower() == ".h5":
        raise Invalid("PETSc HDF5 fields/files require explicit mesh_format petsc_hdf5")
    if method == "centerline":
        files["graph"] = in_root(root, case.get("graph", "__missing_graph__"))
    elif method not in ("ras", "parmmg"):
        mesh = case.get("coarse_meshes", {}).get(method)
        if not mesh:
            raise Invalid(f"Case {case_name} has no {method} coarse mesh; no substitution is allowed")
        files["coarse"] = in_root(root, mesh)
    check_mesh(files["mesh"])
    if "coarse" in files:
        check_mesh(files["coarse"])
    closure = list(files.values()) + boundary_inputs(root, files["boundary"])
    return case, files, sorted(set(closure))


def validate_extra(extra):
    if extra and extra[0] == "--":
        extra = extra[1:]
    for value in extra:
        if value.split("=", 1)[0] in STRUCTURAL:
            raise Invalid(f"Option {value} changes experiment structure or evidence; use a named profile or manifest")
    for key in HIDDEN_ENV:
        if os.environ.get(key, "").strip():
            raise Invalid(f"Unset {key}; put all options in the recorded profile or command")
    return extra


def profile_argv(data, name):
    try:
        profile = data["profiles"][name]
        shared = list(profile["argv"])
    except KeyError as exc:
        raise Invalid(f"Unknown profile {name}") from exc
    if not all(isinstance(x, str) for x in shared):
        raise Invalid("Profile argv must contain strings")
    graph_flags = [x for x in shared if x.split("=", 1)[0] == "-wk_rc_preallocate_graph"]
    if name in RC_GRAPH_PROFILES or graph_flags:
        if name not in RC_GRAPH_PROFILES or len(graph_flags) != 1:
            raise Invalid("RC graph allocation requires one fixed controlled_rc_graph[_off] profile")
        expected = RC_GRAPH_PROFILES[name]
        baseline = data["profiles"].get("controlled", {}).get("argv")
        policy = "rc_graph_preallocation_" + ("on" if expected == "true" else "off")
        if not isinstance(baseline, list) or shared != baseline + ["-wk_rc_preallocate_graph", expected] or profile.get("construction_policy") != policy:
            raise Invalid("RC graph profile must preserve the complete controlled argv and its declared allocation policy")
    return shared


def solver_argv(root, data, args, output):
    cycle = getattr(args, "cycle", None)
    if cycle is not None:
        if args.experiment != "E7" or args.phase != "linear":
            raise Invalid("Explicit cycles currently require E7 initial frozen linear systems")
        if ((cycle in ("ras", "ras2") and args.method != "ras") or
                (cycle not in ("ras", "ras2") and args.method not in ("coarse-on", "centerline"))):
            raise Invalid("Cycle and declared local/3D/1D method disagree")
        if args.composition != ("additive" if cycle == "additive" else "multiplicative"):
            raise Invalid("Cycle and composition family conflict")
    case, files, closure = selected_inputs(root, data, args.case, args.method)
    if "cache_admission" in files:
        check_cache_reader_rank(read_json(files["cache_admission"]), args.ranks)
    shared = profile_argv(data, args.profile)
    extra = validate_extra(args.extra)
    if any(x.split("=", 1)[0] in {"-ksp_converged_maxits", "-options_file"} for x in shared):
        raise Invalid("Profiles cannot hide iteration-limit failures or load unrecorded option files")
    input_flags = {"-mesh", "-bc_source_mesh", "-bc_config", "-dm_plex_filename", "-dm_plex_name",
                   "-dm_plex_create_from_hdf5_xdmf", "-dm_plex_hdf5_force_sequential", "-dm_plex_view_hdf5_storage_version", "-dm_plex_distribution_name"}
    if any(x.split("=", 1)[0] in input_flags for x in shared):
        raise Invalid("Mesh/BC/cache input options belong to the recorded case, not a solver profile")
    if any(x.split("=", 1)[0] == "-bench_frozen_export_prefix" for x in shared):
        raise Invalid("Use --frozen-export for recorded diagnostic files; profiles cannot override its prefix")
    if any(x.split("=", 1)[0] == "-bench_cycle" for x in shared):
        raise Invalid("Use --cycle for the explicit recorded cycle; profiles cannot hide it")
    shared += ["-mesh", str(files["mesh"]), "-bc_config", str(files["boundary"]),
               "-bench_phase", args.phase, "-bench_composition", args.composition]
    if cycle is not None:
        shared += ["-bench_cycle", cycle]
        unsupported = {"-bench_post_ilu_levels", "-centerline_residual", "-centerline_diagnostic",
                       "-bench_replay", "-bench_snapshot_dir", "-bench_snapshot_steps"}
        if any(x.split("=", 1)[0] in unsupported for x in shared + extra):
            raise Invalid("Explicit-cycle pilot disallows separate post, adaptive correction, steady/TS or replay overrides")
        if option_map(shared + extra).get("-physics", "ns") != "ns":
            raise Invalid("Explicit-cycle pilot supports initial frozen NS systems only")
    if "bc_source" in files:
        shared += ["-bc_source_mesh", str(files["bc_source"])]
    if case.get("mesh_format") == "petsc_hdf5":
        shared += ["-dm_plex_name", "ns_exo_topology"]
    coarse = []
    if args.method == "centerline":
        coarse = ["-centerline", str(files["graph"]), "-centerline_full_pressure"]
    elif args.method == "parmmg":
        if args.ranks < 2:
            raise Invalid("ParMMG requires at least two MPI ranks")
        coarse = ["-parmmg_coarsen_levels", "1", "-mesh_coarsen_hsiz", str(case["parmmg_hsiz"]),
                  "-mesh_coarsen_hmin_frac", "0.8", "-dm_plex_metric_num_iterations", "1",
                  "-dm_plex_metric_nobalancing", "true"]
    elif "coarse" in files:
        coarse = ["-mesh_coarse", str(files["coarse"]), "-mesh_coarse_repart", "wrap"]
    if args.method != "ras":
        coarse += ["-bench_coarse_weight", str(args.coarse_weight)]
    shared += extra
    export = bool(getattr(args, "frozen_export", False))
    if export and (args.phase != "linear" or args.composition == "compare"):
        raise Invalid("--frozen-export requires one frozen linear solve, not composition compare")
    diagnostics = ["-bench_frozen_export_prefix", str(output / "frozen")] if export else []
    options = ["-skip_petscrc"] + shared + coarse + diagnostics + ["-options_view_file", str(output / "options.txt"),
                                 "-log_view", ":" + str(output / "petsc.log")]
    # Shared identity excludes the intentional coarse-space difference and output paths.
    identity = hashlib.sha256(json.dumps(shared + (["diagnostic:frozen-export"] if export else []), separators=(",", ":")).encode()).hexdigest()
    return options, closure, identity


def input_records(paths, root):
    return [{"path": str(p.relative_to(root)), "bytes": p.stat().st_size, "sha256": digest(p)} for p in paths]


def file_fingerprint(path, source=None):
    path = Path(path)
    if not path.is_file():
        return {"path": str(path), "exists": False, "source": source}
    return {"path": str(path), "resolved_path": str(path.resolve()), "exists": True,
            "sha256": digest(path), "bytes": path.stat().st_size, "source": source}


def valid_fingerprint(value):
    return (isinstance(value, dict) and value.get("exists") is True
            and isinstance(value.get("path"), str) and bool(value["path"])
            and isinstance(value.get("sha256"), str)
            and re.fullmatch(r"[0-9a-f]{64}", value["sha256"]) is not None)


def actual_petsc_from_ldd(report):
    """Resolve the library the dynamic loader selected, independently of PETSC_DIR."""
    if not isinstance(report, dict):
        return {"exists": False, "source": "ldd", "error": "missing ldd report"}
    text = report.get("output", report.get("stdout", ""))
    if not isinstance(text, str):
        return {"exists": False, "source": "ldd", "error": "missing ldd output"}
    found = []
    for line in text.splitlines():
        match = re.match(r"\s*libpetsc[^\s/]*\.so[^\s]*\s+=>\s+(\S+)", line)
        if match:
            if match.group(1).startswith("/"):
                found.append(match.group(1))
            continue
        match = re.match(r"\s*(/\S*/libpetsc[^\s/]*\.so[^\s]*)\s+\(", line)
        if match:
            found.append(match.group(1))
    unique = {str(Path(path).resolve()): path for path in found}
    if len(unique) != 1:
        return {"exists": False, "source": "ldd", "candidates": found,
                "error": "ldd did not resolve exactly one PETSc shared library"}
    return file_fingerprint(next(iter(unique.values())), source="ldd")


def dependency_evidence(exe, root):
    evidence = {"ldd": capture(["ldd", str(exe)], root), "files": [], "environment": {}}
    for key in ("PETSC_DIR", "PETSC_ARCH", "NS_EXO_PETSC_DIR", "NS_EXO_PETSC_ARCH", "NS_EXO_PLATFORM_ENV",
                "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        if key in os.environ:
            evidence["environment"][key] = os.environ[key]
    petsc = os.environ.get("PETSC_DIR", os.environ.get("NS_EXO_PETSC_DIR"))
    if petsc:
        prefix = Path(petsc) / os.environ.get("PETSC_ARCH", os.environ.get("NS_EXO_PETSC_ARCH", ""))
        for key, rel in (("petscconf", "include/petscconf.h"), ("petscvariables", "lib/petsc/conf/petscvariables"),
                         ("libpetsc", "lib/libpetsc.so")):
            path = prefix / rel
            evidence[key] = file_fingerprint(path, source="PETSC_DIR")
            if evidence[key]["exists"]:
                evidence["files"].append(evidence[key])
    evidence["actual_libpetsc"] = actual_petsc_from_ldd(evidence["ldd"])
    env = os.environ.get("NS_EXO_PLATFORM_ENV")
    if env and Path(env).is_file():
        evidence["platform_env_sha256"] = digest(Path(env))
    return evidence


def runtime_dependency_match(launch, built):
    errors = []
    runtime = launch.get("dependency", {}) if isinstance(launch, dict) else {}
    expected = built.get("receipt", {}).get("dependencies", {})
    runtime = runtime if isinstance(runtime, dict) else {}
    expected = expected if isinstance(expected, dict) else {}
    if built.get("validated") is not True:
        errors.append("no validated build receipt for runtime dependency comparison")
    for key in ("petscconf", "petscvariables", "libpetsc", "actual_libpetsc"):
        a, b = runtime.get(key), expected.get(key)
        if not valid_fingerprint(a):
            errors.append("runtime is missing a valid " + key + " fingerprint")
        elif not valid_fingerprint(b):
            errors.append("build is missing a valid " + key + " fingerprint")
        elif a["sha256"] != b["sha256"]:
            errors.append("runtime " + key + " differs from the build")
    actual = runtime.get("actual_libpetsc", {})
    actual = actual if isinstance(actual, dict) else {}
    if actual.get("source") != "ldd":
        errors.append("runtime actual PETSc library was not resolved from ldd")
    resolved = actual_petsc_from_ldd(runtime.get("ldd", {}))
    if not valid_fingerprint(resolved):
        errors.append("runtime ldd does not independently identify a readable PETSc library")
    elif resolved.get("sha256") != actual.get("sha256") or resolved.get("resolved_path") != actual.get("resolved_path"):
        errors.append("runtime ldd library path/content does not match its actual-library receipt")
    if actual.get("sha256") != runtime.get("libpetsc", {}).get("sha256"):
        errors.append("runtime PETSc prefix differs from the actual loader-selected library")
    return {"passed": not errors, "errors": errors,
            "build_actual_libpetsc": expected.get("actual_libpetsc"), "runtime_actual_libpetsc": actual}


def records_from_text(text):
    records = {}
    for line in text.splitlines():
        if line.startswith("BENCH "):
            parts = line.split()
            if len(parts) > 1:
                records.setdefault(parts[1], []).append(dict(x.split("=", 1) for x in parts[2:] if "=" in x))
    return records


def number(record, key):
    try:
        value = float(record[key])
    except (KeyError, TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def accept_solver(records, phase, options, returncode, requested_ranks=None):
    errors = []
    if returncode != 0:
        errors.append(f"process exit {returncode}")
    if not records.get("ready"):
        errors.append("missing BENCH ready")
    solves = records.get("linear", [])
    checks = []
    for solve in solves:
        real, target, relative = (number(solve, k) for k in ("true_residual", "target", "true_relative"))
        good = (solve.get("passed") == "1" and solve.get("reason", "").startswith("CONVERGED_")
                and solve.get("reason") != "CONVERGED_ITS" and real is not None and target is not None
                and target > 0 and relative is not None and real <= target * (1 + 1e-6))
        checks.append({"passed": good, "record": solve})
    if phase in ("linear", "transient") and not solves:
        errors.append("missing independently checkable linear residual records")
    if any(not check["passed"] for check in checks):
        errors.append("a linear solve failed the explicit residual acceptance")
    transient = records.get("transient", [])
    if phase == "transient":
        if not transient:
            errors.append("missing BENCH transient")
        else:
            last = transient[-1]
            if not last.get("reason", "").startswith("CONVERGED_"):
                errors.append("time integration did not converge")
            if number(last, "solution_norm") is None or number(last, "time") is None:
                errors.append("nonfinite time-integration result")
            effective = option_map(options)
            steps = int(effective.get("-ts_max_steps", "1"))
            final_time = float(effective.get("-ts_max_time", "inf"))
            accepted = number(last, "accepted")
            time_value = number(last, "time")
            if not ((accepted is not None and accepted >= steps) or
                    (time_value is not None and time_value >= final_time * (1 - 1e-10))):
                errors.append("requested TS endpoint was not reached")
    cycle = option_map(options).get("-bench_cycle")
    cycle_check = accept_cycle_counts(records, cycle, requested_ranks) if cycle is not None else None
    if cycle_check is not None and not cycle_check["passed"]:
        errors.append("actual cycle action counts failed: " + "; ".join(cycle_check["errors"]))
    return {"passed": not errors, "scope": "solver_" + phase,
            "errors": errors, "linear_checks": checks, "transient": transient[-1] if transient else None,
            "cycle_counts": cycle_check}


def accept_cycle_counts(records, cycle, requested_ranks):
    errors = []
    keys = ("started", "apply", "local_pre", "local_post", "coarse", "fine_residual_matmult",
            "restriction", "coarse_solve", "prolongation")
    local_only = cycle in ("ras", "ras2")
    def integer(row, name):
        value = row.get(name)
        if not isinstance(value, str) or re.fullmatch(r"[0-9]{1,18}", value) is None:
            raise Invalid("Missing/invalid actual action count: " + name)
        return int(value)
    def counts_match(row):
        values = {key: integer(row, key) for key in keys}
        calls = values["apply"]
        expected = dict(started=calls, apply=calls, local_pre=calls,
                        local_post=calls if cycle in ("ras2", "pre-coarse-post") else 0,
                        coarse=0 if local_only else calls,
                        fine_residual_matmult=(2 if cycle == "pre-coarse-post" else 1 if cycle in ("ras2", "pre-coarse") else 0)*calls,
                        restriction=0 if local_only else calls, coarse_solve=0 if local_only else calls,
                        prolongation=0 if local_only else calls)
        if values != expected or row.get("passed") != "1":
            raise Invalid("Measured cycle work disagrees with the fixed composition")
        return values
    try:
        if type(requested_ranks) is not int or requested_ranks <= 0:
            raise Invalid("Explicit-cycle observations need the declared public MPI size")
        if cycle not in ("ras", "ras2", "additive", "pre-coarse", "pre-coarse-post"):
            raise Invalid("Unknown explicit cycle")
        config = records.get("cycle_config", [])
        if (len(config) != 1 or config[0].get("cycle") != cycle or config[0].get("local_factor_policy") != "reuse"
                or config[0].get("coarse_present") != ("0" if local_only else "1") or config[0].get("eager_blocks") != "1"):
            raise Invalid("Missing actual explicit-cycle configuration")
        aggregates = records.get("cycle", [])
        if len(aggregates) != 2 or {row.get("scope") for row in aggregates} != {"solve", "lifetime"}:
            raise Invalid("Need both original solve-delta and lifetime cycle observations")
        for scope in ("solve", "lifetime"):
            aggregate = next(row for row in aggregates if row["scope"] == scope)
            ranks = integer(aggregate, "ranks")
            observed = [row for row in records.get("cycle_rank", []) if row.get("scope") == scope]
            if ranks != requested_ranks or not 0 < ranks <= 2048 or len(observed) != ranks or sorted(integer(row, "rank") for row in observed) != list(range(ranks)):
                raise Invalid("Missing/duplicate actual rank cycle observations")
            if aggregate.get("cycle") != cycle or aggregate.get("passed") != "1" or aggregate.get("solve") != "1":
                raise Invalid("Actual cycle/solve identity differs")
            values = []
            for row in observed:
                if row.get("cycle") != cycle or integer(row, "ranks") != ranks or row.get("solve") != "1":
                    raise Invalid("Actual per-rank cycle identity differs")
                values.append(counts_match(row))
            for key in keys:
                actual = [v[key] for v in values]
                if (integer(aggregate, key+"_min"), integer(aggregate, key+"_max"), integer(aggregate, key+"_sum")) != (min(actual), max(actual), sum(actual)):
                    raise Invalid("Cycle aggregate differs from complete per-rank observations")
        if len(records.get("cycle_rank", [])) != 2*integer(aggregates[0], "ranks"):
            raise Invalid("Unexpected extra cycle observation scopes")
        for rank in range(requested_ranks):
            phases={row["scope"]:row for row in records["cycle_rank"] if integer(row,"rank")==rank}
            if any(integer(phases["lifetime"],key)<integer(phases["solve"],key) for key in keys):
                raise Invalid("Lifetime counters decreased below the observed solve delta")
    except (Invalid, KeyError, StopIteration, TypeError) as error:
        errors.append(str(error))
    return {"passed": not errors, "errors": errors, "cycle": cycle,
            "scope": "Actual successful action calls; setup requests are not factor event counts"}


def option_map(argv):
    result = {}
    for i, x in enumerate(argv):
        if x.startswith("-") and not re.match(r"^-[0-9.]", x):
            if "=" in x:
                key, value = x.split("=", 1)
            else:
                key, value = x, argv[i + 1] if i + 1 < len(argv) and not argv[i + 1].startswith("-") else "true"
            result[key] = value
    return result


def safe_name(value, what):
    if not NAME.fullmatch(value):
        raise Invalid(f"Invalid {what}: use simple letters, digits, periods, hyphens and underscores")
    return value


def output_path(root, campaign, run_id):
    return in_root(root, root / "runs" / "ddconf" / safe_name(campaign, "campaign") /
                   safe_name(run_id, "run ID"), require=False)


def launch_evidence(output, requested):
    path = output / "launch-evidence.json"
    if not path.is_file():
        return {"passed": False, "errors": ["missing launch-evidence.json"], "evidence": None}
    try:
        data = read_json(path)
    except Invalid as exc:
        return {"passed": False, "errors": [str(exc)], "evidence": None}
    actual = data.get("actual_ranks")
    errors = []
    if actual != requested:
        errors.append(f"actual_ranks={actual}, requested={requested}")
    if data.get("passed") is not True or data.get("status") not in ("passed", "completed", "succeeded"):
        errors.append("platform rejected its launch or affinity evidence")
    hosts = data.get("hosts")
    if not isinstance(hosts, (list, dict)) or not hosts or (isinstance(hosts, list) and not all(isinstance(x, str) and x for x in hosts)):
        errors.append("missing observed host identities")
    return {"passed": not errors, "errors": errors, "evidence": data}


def runtime_identity(launch):
    """Identity of observed launch configuration, never the requested environment.

    This describes process-manager/environment/layout settings, not UCX's final
    selected wire transport or hardware equivalence. Old missing captures stay
    unknown and do not change numerical acceptance.
    """
    launch = launch if isinstance(launch, dict) else {}
    notes = []
    manager = launch.get("process_manager")
    if not isinstance(manager, str) or not manager.strip() or manager.lower() == "unknown":
        manager = None
        notes.append("process manager was not recorded")
    actual = launch.get("actual_ranks")
    valid_count = isinstance(actual, int) and not isinstance(actual, bool) and actual > 0
    records = launch.get("rank_records", [])
    records = records if isinstance(records, list) else []
    if any(not isinstance(record, dict) for record in records):
        notes.append("actual rank records contain malformed entries")
    records = [record for record in records if isinstance(record, dict)]
    ranks = [record.get("rank") for record in records]
    complete_ranks = valid_count and len(records) == actual and all(isinstance(r, int) and not isinstance(r, bool) for r in ranks) and sorted(ranks) == list(range(actual))
    if not complete_ranks:
        notes.append("complete actual rank records are missing")
    hosts = [record.get("host") for record in records]
    complete_hosts = complete_ranks and all(isinstance(host, str) and host for host in hosts)
    if not complete_hosts:
        notes.append("complete actual per-rank host observations are missing")
    counts = dict(collections.Counter(hosts)) if complete_hosts else launch.get("ranks_per_host", {})
    valid_layout = (valid_count and isinstance(counts, dict) and bool(counts) and
                    all(isinstance(h, str) and h and isinstance(n, int) and not isinstance(n, bool) and n > 0 for h, n in counts.items()) and sum(counts.values()) == actual)
    recorded_counts = launch.get("ranks_per_host")
    if valid_layout and complete_hosts and isinstance(recorded_counts, dict) and counts != recorded_counts:
        valid_layout = False
        notes.append("rank records disagree with ranks_per_host")
    if not valid_layout:
        notes.append("observed node layout is incomplete")
    shapes = collections.Counter()
    captures_by_host = collections.defaultdict(collections.Counter)
    transport_values = []
    for record in records:
        capture = record.get("transport_environment")
        if not isinstance(capture, dict) or type(capture.get("schema_version")) is not int or capture["schema_version"] != 1 or capture.get("stage") != "after_launcher_before_exec":
            notes.append("actual per-rank transport environment was not recorded")
            continue
        keys, values = capture.get("recorded_keys"), capture.get("values")
        if (not isinstance(keys, list) or not keys or not all(isinstance(k, str) for k in keys) or
                len(set(keys)) != len(keys) or not TRANSPORT_CAPTURE_BASE_KEYS.issubset(keys) or not isinstance(values, dict) or
                set(keys) != set(values) or not all(v is None or isinstance(v, str) for v in values.values())):
            notes.append("transport capture has an incomplete key/value contract")
            continue
        keys = sorted(keys)
        shape = {"recorded_keys": keys, "values": {key: values[key] for key in keys}}
        encoded = json.dumps(shape, sort_keys=True, separators=(",", ":"))
        shapes[encoded] += 1
        if complete_hosts:
            captures_by_host[record["host"]][encoded] += 1
        transport_values.extend(values.values())
    capture_complete = complete_ranks and sum(shapes.values()) == actual
    # Preserve heterogeneous settings' association with nodes, but not hostnames.
    node_environments = [{"ranks": sum(items.values()),
                          "transport_configurations": [{**json.loads(key), "ranks": count} for key, count in sorted(items.items())]}
                         for items in captures_by_host.values()]
    canonical = {"schema_version": 1, "process_manager": manager,
                 "node_layout": {"actual_ranks": actual if valid_count else None,
                                 "actual_hosts_count": len(counts) if valid_layout else None,
                                 "ranks_per_host_shape": sorted(counts.values()) if valid_layout else None},
                 "transport_configurations": [{**json.loads(key), "ranks": count} for key, count in sorted(shapes.items())],
                 "node_environment_shapes": sorted(node_environments, key=lambda row: json.dumps(row, sort_keys=True))}
    known = manager is not None and valid_layout and capture_complete and not notes
    fingerprint = hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode()).hexdigest() if known else None
    return {"schema_version": 1, "status": "known" if known else "unknown", "fingerprint_sha256": fingerprint,
            "process_manager": manager or "unknown",
            "transport_environment_status": ("recorded_default" if all(v is None for v in transport_values) else "recorded_override") if capture_complete else "unknown",
            "actual_hosts_count": canonical["node_layout"]["actual_hosts_count"],
            "ranks_per_host_shape": canonical["node_layout"]["ranks_per_host_shape"],
            "canonical": canonical, "notes": sorted(set(notes)),
            "scope": "Observed process environment and node-layout shape; not final UCX wire transport or host hardware identity."}


def combine_runtime_identities(identities):
    if identities and all(x.get("status") == "known" for x in identities) and len({x["fingerprint_sha256"] for x in identities}) == 1:
        return {**identities[0], "launch_count": len(identities)}
    return {"schema_version": 1, "status": "mixed" if identities and all(x.get("status") == "known" for x in identities) else "unknown",
            "fingerprint_sha256": None, "process_manager": "unknown", "transport_environment_status": "unknown",
            "actual_hosts_count": None, "ranks_per_host_shape": None, "launch_count": len(identities),
            "launch_identities": identities, "notes": ["No single fully observed runtime configuration across these launches"]}


def result_runtime_identity(meta, result):
    evidence = result.get("evidence_acceptance", {})
    evidence = evidence if isinstance(evidence, dict) else {}
    if "launch" in evidence:
        observed = evidence.get("launch")
        return runtime_identity(observed.get("evidence") if isinstance(observed, dict) else None)
    checks = evidence.get("runtime_dependencies", [])
    if isinstance(checks, list) and checks and all(isinstance(x, dict) and isinstance(x.get("runtime_identity"), dict) for x in checks):
        return combine_runtime_identities([x["runtime_identity"] for x in checks])
    runs = result.get("numerical_acceptance", {}).get("receipt", {}).get("runs", [])
    if isinstance(runs, list) and runs:
        return combine_runtime_identities([runtime_identity(row.get("launch", {}).get("launch_evidence"))
                                           if isinstance(row, dict) and isinstance(row.get("launch"), dict) else runtime_identity(None)
                                           for row in runs])
    if meta.get("kind") == "tool" and not meta.get("executable"):
        return {"schema_version": 1, "status": "not_applicable", "fingerprint_sha256": None,
                "process_manager": "not_applicable", "transport_environment_status": "not_applicable",
                "actual_hosts_count": None, "ranks_per_host_shape": None, "notes": ["No solver MPI launch"]}
    return runtime_identity(None)


def runtime_summary(meta, result):
    identity = result_runtime_identity(meta, result)
    # Unknown legacy runs retain their time observations, but never pool repeats.
    cohort = identity.get("fingerprint_sha256") if identity["status"] == "known" else "unknown:" + str(meta.get("campaign", "")) + ":" + str(meta.get("run_id", "missing"))
    return {"runtime_identity_status": identity["status"], "runtime_identity_sha256": identity.get("fingerprint_sha256"),
            "process_manager": identity.get("process_manager", "unknown"),
            "transport_environment_status": identity.get("transport_environment_status", "unknown"),
            "actual_hosts_count": identity.get("actual_hosts_count"),
            "ranks_per_host_shape": json.dumps(identity.get("ranks_per_host_shape")),
            "performance_cohort": cohort}


def run_solver(root, manifest_path, data, args, preview=False):
    exe = executable_path(root, args.executable)
    source = git_state(root)
    if args.role == "formal" and not source["clean"]:
        raise Invalid("Formal runs require a clean committed source tree; use --role validation during development")
    output = output_path(root, args.campaign, args.run_id)
    options, closure, shared_identity = solver_argv(root, data, args, output)
    closure = sorted(set(closure + [manifest_path]))
    built = build_receipt(root, exe, required=args.role == "formal")
    launcher = in_root(root, "experiments/ddconf/platforms/launch.sh")
    command = ["bash", str(launcher), args.platform, str(args.ranks), str(output / "solver"), *options]
    metadata = {"schema_version": SCHEMA, "kind": "solver", "experiment_id": args.experiment,
                "role": args.role, "campaign": args.campaign, "run_id": args.run_id,
                "case": args.case, "method": args.method, "phase": args.phase,
                "mesh_inputs": mesh_input_identity(root, data["cases"][args.case], args.ranks),
                "cache_proof_inputs": case_cache_proof_inputs(root, data["cases"][args.case]),
                "frozen_export_requested": bool(getattr(args, "frozen_export", False)),
                "composition": args.composition, "cycle": getattr(args, "cycle", None), "coarse_weight": args.coarse_weight, "profile": args.profile,
                "source": source, "manifest": {"path": str(manifest_path.relative_to(root)), "sha256": digest(manifest_path)},
                "executable": {"source_path": str(exe.relative_to(root)), "sha256": digest(exe)},
                "build": built,
                "inputs": input_records(closure, root), "shared_configuration_sha256": shared_identity,
                "request": {"platform": args.platform, "ranks": args.ranks, "threads_per_rank": args.threads},
                "argv": options, "command": command, "output": str(output)}
    if preview:
        print(json.dumps(metadata, indent=2, ensure_ascii=False))
        return 0
    output.mkdir(parents=True, exist_ok=False)
    shutil.copy2(exe, output / "solver")
    if digest(output / "solver") != metadata["executable"]["sha256"]:
        raise Invalid("Executable changed while freezing the run; keep the failed directory and build again")
    metadata["started_utc"] = stamp()
    metadata["dependencies"] = dependency_evidence(output / "solver", root)
    metadata["status"] = "running"
    write_json(output / "run.json", metadata)
    write_json(output / "command.json", command)
    (output / "inputs.sha256").write_text("".join(x["sha256"] + "  " + x["path"] + "\n" for x in metadata["inputs"] + metadata["cache_proof_inputs"]), encoding="utf-8")
    env = os.environ.copy()
    env.update({"DDCONF_RUN_DIR": str(output), "DDCONF_EXECUTABLE": str(output / "solver"),
                "OMP_NUM_THREADS": str(args.threads), "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"})
    start = time.monotonic()
    returncode, run_error = execute(command, root, env, output / "solve.log", args.timeout)
    elapsed = time.monotonic() - start
    records = records_from_text((output / "solve.log").read_text(encoding="utf-8", errors="replace"))
    acceptance = accept_solver(records, args.phase, options, returncode, args.ranks)
    if run_error:
        acceptance["passed"] = False
        acceptance["errors"].append(run_error)
    launch = launch_evidence(output, args.ranks)
    runtime_check = runtime_dependency_match(launch["evidence"], built)
    runtime_required = args.role == "formal" or built.get("validated") is True
    options_present = (output / "options.txt").is_file() and (output / "options.txt").stat().st_size > 0
    final_source = git_state(root)
    source_unchanged = source == final_source
    inputs_unchanged = unchanged_files(metadata["inputs"], root)
    proofs_unchanged = unchanged_files(metadata["cache_proof_inputs"], root)
    executable_unchanged = digest(output / "solver") == metadata["executable"]["sha256"]
    export_files = [output / "frozen-jacobian.bin"] + [output / ("frozen-" + field + "-" + component + ".bin")
                    for field in ("rhs", "solution") for component in ("solution", "x", "y", "z", "component")]
    export_present = not metadata["frozen_export_requested"] or all(path.is_file() and path.stat().st_size > 0 for path in export_files)
    evidence_ok = (launch["passed"] and options_present and source_unchanged and inputs_unchanged["passed"]
                   and proofs_unchanged["passed"] and executable_unchanged and export_present and (runtime_check["passed"] or not runtime_required))
    result = {"schema_version": SCHEMA, "run_id": args.run_id, "experiment_id": args.experiment, "role": args.role,
              "passed": acceptance["passed"] and evidence_ok, "scope": acceptance["scope"],
              "execution": {"exit_code": returncode, "error": run_error, "wall_seconds": elapsed},
              "numerical_acceptance": acceptance,
              "evidence_acceptance": {"passed": evidence_ok, "options_saved": options_present,
                                      "source_unchanged": source_unchanged, "launch": launch},
              "records": records, "completed_utc": stamp()}
    result["evidence_acceptance"].update({"input_unchanged": inputs_unchanged["passed"],
                                           "input_changes": inputs_unchanged["changed_or_missing"],
                                           "cache_proofs_unchanged": proofs_unchanged["passed"],
                                           "cache_proof_changes": proofs_unchanged["changed_or_missing"],
                                           "executable_unchanged": executable_unchanged,
                                           "runtime_dependencies_required": runtime_required,
                                           "runtime_dependencies": runtime_check,
                                           "frozen_export": {"requested": metadata["frozen_export_requested"], "passed": export_present,
                                                             "files": input_records(export_files, root) if metadata["frozen_export_requested"] and export_present else []}})
    result["runtime_identity"] = runtime_identity(launch["evidence"])
    metadata["runtime_identity"] = result["runtime_identity"]
    metadata.update({"status": "passed" if result["passed"] else "failed", "completed_utc": result["completed_utc"],
                     "source_after": final_source, "process_exit": returncode})
    write_json(output / "run.json", metadata)
    write_json(output / "result.json", result)
    print(json.dumps({"output": str(output), "passed": result["passed"], "exit_code": returncode}))
    return 0 if result["passed"] else 1


def tool_run(root, manifest_path, data, args):
    try:
        spec = data["tools"][args.name]
    except KeyError as exc:
        raise Invalid(f"Unknown tool {args.name}; available: {', '.join(data['tools']) or '(none registered)'}") from exc
    source = git_state(root)
    if args.role == "formal" and not source["clean"]:
        raise Invalid("Formal tools require a clean source tree")
    exe = executable_path(root, args.executable) if spec.get("requires_solver", True) else None
    built = build_receipt(root, exe, required=args.role == "formal") if exe else None
    output = output_path(root, args.campaign, args.run_id)
    template = {"root": str(root), "run_dir": str(output), "ranks": str(args.ranks), "platform": args.platform,
                "executable": str(output / "solver") if exe else "", "python": sys.executable}
    argv = [str(x).format(**template) for x in spec["argv"]] + validate_extra(args.extra)
    required = [in_root(root, x) for x in spec.get("required_files", [])] + [manifest_path]
    external_inputs = []
    for key in ("DDCONF_TETGEN_DRIVER",):
        value = os.environ.get(key)
        if value:
            path = Path(value).resolve()
            if not path.is_file():
                raise Invalid(f"Environment input {key} is missing: {path}")
            external_inputs.append({"environment": key, "path": str(path), "sha256": digest(path), "bytes": path.stat().st_size})
    metadata = {"schema_version": SCHEMA, "kind": "tool", "experiment_id": spec["experiment_id"],
                "run_id": args.run_id, "campaign": args.campaign, "role": args.role,
                "source": source, "manifest": {"path": str(manifest_path), "sha256": digest(manifest_path)},
                "request": {"platform": args.platform, "ranks": args.ranks, "threads_per_rank": args.threads},
                "tool": args.name, "command": argv, "inputs": input_records(required, root),
                "external_inputs": external_inputs,
                "build": built,
                "expected_scope": spec["expected_scope"], "status": "running", "started_utc": stamp()}
    output.mkdir(parents=True, exist_ok=False)
    if exe:
        shutil.copy2(exe, output / "solver")
        metadata["executable"] = {"source_path": str(exe), "sha256": digest(exe)}
        metadata["dependencies"] = dependency_evidence(exe, root)
    write_json(output / "run.json", metadata)
    write_json(output / "command.json", argv)
    env = os.environ.copy()
    env.update({"DDCONF_RUN_DIR": str(output), "DDCONF_EXECUTABLE": template["executable"],
                "OMP_NUM_THREADS": str(args.threads), "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"})
    start = time.monotonic()
    rc, error = execute(argv, root, env, output / "tool.log", args.timeout)
    receipt_path = output / "products" / "result.json"
    try:
        receipt = read_json(receipt_path) if receipt_path.is_file() else {}
    except Invalid as exc:
        receipt = {}
        error = str(exc)
    numerical_passed = rc == 0 and receipt.get("passed") is True and receipt.get("scope") == spec["expected_scope"]
    final_source = git_state(root)
    source_unchanged = source == final_source
    input_check = unchanged_files(metadata["inputs"] + metadata["external_inputs"], root)
    executable_unchanged = not exe or digest(output / "solver") == metadata["executable"]["sha256"]
    evidence_passed = source_unchanged and input_check["passed"] and executable_unchanged
    runtime_checks = []
    runtime_required = bool(exe) and (args.role == "formal" or built.get("validated") is True)
    if exe:
        launch_paths = sorted((output / "products").rglob("launch-evidence.json"))
        for launch_path in launch_paths:
            observed = launch_evidence(launch_path.parent, args.ranks)
            check = runtime_dependency_match(observed["evidence"], built)
            runtime_checks.append({"path": str(launch_path), "launch_passed": observed["passed"],
                                   "passed": observed["passed"] and check["passed"], "dependency_match": check,
                                   "runtime_identity": runtime_identity(observed["evidence"])})
        expected_launches = len(receipt.get("runs", []))
        runtime_passed = (bool(runtime_checks) and all(c["passed"] for c in runtime_checks)
                          and (expected_launches == 0 or len(runtime_checks) == expected_launches))
        if runtime_required and not runtime_passed:
            evidence_passed = False
    result = {"schema_version": SCHEMA, "experiment_id": spec["experiment_id"], "role": args.role,
              "run_id": args.run_id, "scope": spec["expected_scope"],
              "passed": numerical_passed and evidence_passed and error is None,
              "execution": {"exit_code": rc, "error": error, "wall_seconds": time.monotonic() - start},
              "numerical_acceptance": {"passed": numerical_passed, "receipt": receipt},
              "evidence_acceptance": {"passed": evidence_passed, "source_unchanged": source_unchanged,
                                      "input_unchanged": input_check["passed"],
                                      "input_changes": input_check["changed_or_missing"], "executable_unchanged": executable_unchanged,
                                      "runtime_dependencies_required": runtime_required, "runtime_dependencies": runtime_checks},
              "completed_utc": stamp()}
    result["runtime_identity"] = result_runtime_identity(metadata, result)
    metadata["runtime_identity"] = result["runtime_identity"]
    metadata.update({"status": "passed" if result["passed"] else "failed", "completed_utc": result["completed_utc"], "source_after": final_source})
    write_json(output / "result.json", result)
    write_json(output / "run.json", metadata)
    print(json.dumps({"output": str(output), "passed": result["passed"], "exit_code": rc}))
    return 0 if result["passed"] else 1


def comparable(meta, result, reference_meta, reference_result):
    """Keep controlled numerical comparisons separate from performance settings.

    Physical-system checks compare the recorded fine-system diagnostics; they do
    not prove bitwise matrix equality. Runtime fields never change legacy passed.
    """
    errors, physical_errors = [], []
    for key in ("kind", "experiment_id", "case", "phase", "composition", "cycle", "coarse_weight",
                "profile", "shared_configuration_sha256"):
        if key not in meta or key not in reference_meta:
            message = "missing configuration identity " + key
        elif meta[key] != reference_meta[key]:
            message = "different " + key
        else:
            continue
        errors.append(message)
        if key in ("kind", "case", "phase"):
            physical_errors.append(message)
    if meta.get("source", {}).get("commit") != reference_meta.get("source", {}).get("commit"):
        errors.append("different source commit")
    if meta.get("request") != reference_meta.get("request"):
        errors.append("different platform/rank/thread request")
    lhs, rhs = result.get("records", {}), reference_result.get("records", {})
    pairs = [("mesh", "fine_cells"), ("mesh", "fine_dofs"), ("mesh", "fine_layout")]
    if meta.get("phase") in ("linear", "transient"):
        pairs.append(("asm", "signature"))
    for group, key in pairs:
        left = lhs.get(group, [{}])[-1].get(key)
        right = rhs.get(group, [{}])[-1].get(key)
        if left is None or right is None:
            message = "missing measured " + group + "." + key
        elif left != right:
            message = "different measured " + group + "." + key
        else:
            continue
        errors.append(message)
        if group == "mesh":
            physical_errors.append(message)
    if meta.get("phase") == "linear":
        left = lhs.get("system", [{}])[-1]
        right = rhs.get("system", [{}])[-1]
        for key in ("t", "shift", "rhs_norm", "jacobian_probe_norm"):
            a, b = number(left, key), number(right, key)
            if a is None or b is None:
                message = "missing measured system." + key
            elif not math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-13):
                message = "different measured system." + key
            else:
                continue
            errors.append(message)
            physical_errors.append(message)
    performance_errors, unknowns = list(errors), []
    binary = meta.get("executable", {}).get("sha256")
    reference_binary = reference_meta.get("executable", {}).get("sha256")
    if not binary or not reference_binary:
        unknowns.append("executable hash was not recorded")
    elif binary != reference_binary:
        performance_errors.append("different executable hash")
    actual, reference = result_runtime_identity(meta, result), result_runtime_identity(reference_meta, reference_result)
    if actual["status"] != "known" or reference["status"] != "known":
        unknowns.append("actual runtime configuration was not fully recorded")
    elif actual["fingerprint_sha256"] != reference["fingerprint_sha256"]:
        performance_errors.append("different actual process manager, transport environment or node-layout shape")
    performance_status = "not_comparable" if performance_errors else "unknown" if unknowns else "comparable"
    return {"passed": not errors, "errors": errors,
            "physical_system_passed": not physical_errors, "physical_system_errors": physical_errors,
            "performance_passed": performance_status == "comparable", "performance_status": performance_status,
            "performance_errors": performance_errors + unknowns,
            "runtime_identity_sha256": actual.get("fingerprint_sha256"),
            "reference_runtime_identity_sha256": reference.get("fingerprint_sha256")}


def comparison_summary(comparisons, missing="no matching RAS control", reference_on_failure=False):
    """Select physical, controlled and performance references independently."""
    numerical = next(((m, c) for m, c in comparisons if c["passed"]), None)
    physical = next(((m, c) for m, c in comparisons if c["physical_system_passed"]), None)
    performance = next(((m, c) for m, c in comparisons if c["performance_passed"]), None)
    first = comparisons[0] if comparisons else None
    uncertain = next(((m, c) for m, c in comparisons if c["performance_status"] == "unknown"), None)
    performance_candidate = performance or uncertain or first
    return {"numerically_comparable_to_ras": "yes" if numerical else "no" if comparisons else "unknown",
            "ras_reference": numerical[0].get("run_id") if numerical else first[0].get("run_id") if first and reference_on_failure else None,
            "comparison_errors": [] if numerical else first[1]["errors"] if first else [missing],
            "physical_system_comparable_to_ras": "yes" if physical else "no" if comparisons else "unknown",
            "physical_system_ras_reference": physical[0].get("run_id") if physical else None,
            "physical_system_comparison_errors": [] if physical else first[1]["physical_system_errors"] if first else [missing],
            "performance_comparable_to_ras": "yes" if performance else "unknown" if uncertain or not comparisons else "no",
            "performance_ras_reference": performance_candidate[0].get("run_id") if performance_candidate else None,
            "performance_comparison_errors": [] if performance else performance_candidate[1]["performance_errors"] if performance_candidate else [missing]}


def summarize(root, args):
    campaign = root / "runs" / "ddconf" / safe_name(args.campaign, "campaign")
    rows, all_runs = [], []
    for path in sorted(campaign.glob("*/run.json")):
        meta = read_json(path)
        result_path = path.with_name("result.json")
        result = read_json(result_path) if result_path.is_file() else {}
        all_runs.append((meta, result))
        records = result.get("records", {})
        mesh = records.get("mesh", [{}])[-1]
        transfer = records.get("transfer", [{}])[-1]
        solves = records.get("linear", [])
        rows.append({"run_id": meta["run_id"], "experiment_id": meta["experiment_id"], "role": meta["role"],
                     "case": meta.get("case", ""), "method": meta.get("method", meta.get("tool", "")),
                     "phase": meta.get("phase", result.get("scope", "")), "platform": meta["request"]["platform"],
                     "ranks": meta["request"]["ranks"], "source_commit": meta["source"]["commit"],
                     "status": meta["status"], "numerical_passed": result.get("numerical_acceptance", {}).get("passed"),
                     "evidence_passed": result.get("evidence_acceptance", {}).get("passed"),
                     "formal_accepted": meta["role"] == "formal" and result.get("passed") is True,
                     "fine_cells": mesh.get("fine_cells"), "fine_dofs": mesh.get("fine_dofs"),
                     "coarse_cells": mesh.get("coarse_cells"), "coarse_dofs": transfer.get("coarse_dofs", mesh.get("coarse_dofs")),
                     "fine_layout": mesh.get("fine_layout"), "asm_signature": records.get("asm", [{}])[-1].get("signature"),
                     "linear_solves": len(solves), "linear_iterations": sum(int(s.get("iterations", "0")) for s in solves),
                     "wall_seconds": result.get("execution", {}).get("wall_seconds"), "path": str(path.parent)})
        rows[-1].update(runtime_summary(meta, result))
    controls = [(m, r) for m, r in all_runs if m.get("kind") == "solver" and m.get("method") == "ras"]
    for row, (meta, result) in zip(rows, all_runs):
        candidates = [(m, r) for m, r in controls if m.get("case") == meta.get("case") and
                      m.get("request") == meta.get("request") and m.get("phase") == meta.get("phase")]
        comparisons = [(m, comparable(meta, result, m, r)) for m, r in candidates]
        row.update(comparison_summary(comparisons, reference_on_failure=True))
    if args.format == "json":
        print(json.dumps({"schema_version": SCHEMA, "campaign": args.campaign, "runs": rows}, indent=2, ensure_ascii=False))
    elif rows:
        writer = csv.DictWriter(sys.stdout, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    else:
        raise Invalid(f"No new ddconf runs in {campaign}")
    return 0


def parse_arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--manifest")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("list", help="List planned experiments, inputs, methods and registered numerical tools")
    check = sub.add_parser("check", help="Check input closure and current executable without running a solver")
    check.add_argument("--case", default="y30")
    check.add_argument("--method", default="ras")
    check.add_argument("--executable")
    for action in ("dry-run", "run", "tool"):
        p = sub.add_parser(action)
        if action == "tool":
            p.add_argument("name")
        else:
            p.add_argument("--experiment", choices=["E3", "E4", "E5", "E6", "E7"], default="E3")
            p.add_argument("--case", default="y30")
            p.add_argument("--method", default="ras")
            p.add_argument("--phase", choices=["setup", "mesh", "linear", "transient"], default="linear")
            p.add_argument("--composition", choices=["additive", "multiplicative"], default="multiplicative")
            p.add_argument("--cycle", choices=["ras", "ras2", "additive", "pre-coarse", "pre-coarse-post"],
                           help="Explicit E7 fixed-work pilot; omitting preserves legacy composition")
            p.add_argument("--coarse-weight", type=float, default=1)
            p.add_argument("--profile", default="controlled")
            p.add_argument("--frozen-export", action="store_true", help="Save the frozen J/RHS/step and physical DOF coordinates for correctness checks")
        p.add_argument("--platform", choices=["local", "dawn", "szcs"], required=True)
        p.add_argument("--ranks", type=int, required=True)
        p.add_argument("--threads", type=int, default=1)
        p.add_argument("--campaign", required=True)
        p.add_argument("--run-id", required=True)
        p.add_argument("--role", choices=["formal", "validation", "probe"], default="formal")
        p.add_argument("--executable")
        p.add_argument("--timeout", type=int, default=0, help="Launcher timeout in seconds; 0 lets scheduler enforce its limit")
        p.epilog = "Append recorded nonstructural solver/tool overrides after --."
    summary = sub.add_parser("summarize", help="Summarize only the new runs/ddconf campaign")
    summary.add_argument("--campaign", required=True)
    summary.add_argument("--format", choices=["json", "csv"], default="json")
    command = list(sys.argv[1:] if argv is None else argv)
    separator = command.index("--") if "--" in command else len(command)
    args = parser.parse_args(command[:separator])
    if getattr(args, "cycle", None) is not None:
        expected = "additive" if args.cycle == "additive" else "multiplicative"
        explicit = any(x == "--composition" or x.startswith("--composition=") for x in command[:separator])
        if explicit and args.composition != expected:
            parser.error("--cycle conflicts with --composition")
        args.composition = expected
    args.extra = command[separator+1:]
    if args.extra and args.action not in ("dry-run", "run", "tool"):
        parser.error("Overrides after -- apply only to dry-run, run and tool")
    return args


def main(argv=None):
    args = parse_arguments(argv)
    try:
        root = args.root.resolve()
        if args.action == "summarize":
            return summarize(root, args)
        path, data = load_manifest(root, args.manifest)
        if args.action == "list":
            print(json.dumps(data, indent=2, ensure_ascii=False))
            return 0
        if args.action == "check":
            _, _, closure = selected_inputs(root, data, args.case, args.method)
            exe = executable_path(root, args.executable)
            print(json.dumps({"schema_version": SCHEMA, "passed": True, "case": args.case, "method": args.method,
                              "mesh_inputs": mesh_input_identity(root, data["cases"][args.case]),
                              "cache_proof_inputs": case_cache_proof_inputs(root, data["cases"][args.case]),
                              "source": git_state(root), "executable_sha256": digest(exe), "inputs": input_records(closure, root)}, indent=2))
            return 0
        if args.ranks <= 0 or args.threads <= 0 or args.timeout < 0:
            raise Invalid("Ranks and threads must be positive; timeout must be nonnegative")
        if args.action == "tool":
            return tool_run(root, path, data, args)
        if not math.isfinite(args.coarse_weight) or args.coarse_weight <= 0:
            raise Invalid("Coarse weight must be finite and positive")
        return run_solver(root, path, data, args, preview=args.action == "dry-run")
    except (Invalid, FileExistsError, OSError, KeyError, ValueError) as exc:
        print(f"ddconf: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
