#!/usr/bin/env python3
"""Resort a completed cache-reader stream without launching MPI or submitting.

The original reader attempt is immutable. A fresh serial allocation may sort its
closed records, compare every oracle/prewrite/reader byte, and write a new
P-specific admission. Planning never hashes large inputs or record payloads.
"""

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time

import mesh_crypto
import mesh_stream as stream
import mesh_stream_campaign as campaign

CONTROLLER_ROOT = Path(__file__).resolve().parents[2]
MAX_SMALL_BYTES = 16 * 1024**2
GATE_CHECKS = ["raw_native_indexed_records_exact", "topology_labels_geometry_passed",
               "bc_full_inlet_coverage_passed", "frozen_jacobian_rhs_equal",
               "true_residuals_passed", "native_only_producer_proved", "actual_producer_runtime_proved"]
NEGATIVES = {"missing-label", "bad-facet", "changed-coordinate", "ghost-duplicate", "wrong-filehash"}


class Proofs:
    """Fingerprint bounded proof files, never a canonical or rank payload."""
    def __init__(self):
        self.files = {}

    def add(self, path):
        path = Path(path).resolve(strict=True)
        stream.require(path.is_file() and path.stat().st_size <= MAX_SMALL_BYTES,
                       "Proof metadata exceeds the explicit 16MiB bound: " + str(path))
        item = stream.fp(path)
        before = self.files.setdefault(str(path), item)
        stream.require(stream.same(before, item), "Proof metadata changed during preflight: " + str(path))
        return item

    def pin(self, record):
        stream.identity(record, False)
        current = self.add(record["path"])
        stream.require(stream.same(current, record), "Proof metadata hash differs: " + record["path"])
        return current

    def read(self, record):
        return stream.read(self.pin(record)["path"])

    def path(self, path):
        return self.read(self.add(path))

    def unchanged(self):
        changed = []
        for path, before in self.files.items():
            try:
                same = stream.same(before, stream.fp(path))
            except OSError:
                same = False
            if not same:
                changed.append(path)
        return {"passed": not changed, "changed_or_missing": changed,
                "files": list(self.files.values()), "scope": "Bounded proof/source metadata only; payload integrity is checked by sorting/comparison."}


def source_state(root, expected):
    root = Path(root).resolve(strict=True)
    stream.require(re.fullmatch(r"[0-9a-f]{40}", expected or "") is not None, "An exact application commit is required")
    top = stream.entry.capture(["git", "rev-parse", "--show-toplevel"], root)
    stream.require(top["returncode"] == 0 and Path(top["output"].strip()).resolve() == root,
                   "Application root must be the actual Git checkout root")
    state = stream.entry.git_state(root)
    stream.require(state["clean"] is True and state["commit"] == expected,
                   "Explicit frozen application source must be clean and match --application-commit")
    return {"application_root": str(root), "git": state,
            "scope": "Frozen application identity guard only; no FEM or numerical-source execution."}


def validate_serial_receipt(receipt, job_id, requested_memory_mib, reserved_cores):
    stream.require(receipt.get("platform") == "szcs" and receipt.get("status") == "submitted" and
                   str(receipt.get("job_id")) == str(job_id), "Own submitted serial allocation receipt is required")
    stream.require(receipt.get("requested_ranks") == 1 and receipt.get("requested_nodes") == 1 and
                   receipt.get("ranks_per_node") == 1,
                   "Resorting uses one scheduler replica on one node; the reused reader P is a separate identity")
    stream.require(type(receipt.get("reserved_cores_per_rank")) is int and
                   receipt["reserved_cores_per_rank"] >= reserved_cores and
                   type(receipt.get("memory_mb_per_rank")) is int and
                   receipt["memory_mb_per_rank"] >= requested_memory_mib,
                   "Serial allocation lacks the explicit reserved cores or memory")


def serial_guard(args, output, proofs):
    stream.require(sys.platform.startswith("linux") and os.environ.get("CCS_JOB_ID"), "--run requires a real Donau allocation")
    receipt = proofs.path(args.allocation_receipt)
    validate_serial_receipt(receipt, os.environ["CCS_JOB_ID"], args.requested_memory_mib, args.reserved_cores)
    scratch = args.scratch_root.resolve(strict=True)
    stream.require(str(scratch).startswith("/home/share/"), "Use a dedicated DTFS campaign tree, never /tmp")
    affinity = sorted(os.sched_getaffinity(0))
    stream.require(len(affinity) >= args.reserved_cores, "Actual parent affinity is below the serial reservation")
    memory = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        if line.startswith(("MemAvailable:", "MemTotal:")):
            key, value, unit = line.split()
            memory[key.rstrip(":")] = int(value) * 1024
    stream.require(memory.get("MemAvailable", 0) > args.requested_memory_mib * 1024**2,
                   "MemAvailable is not above the explicit serial memory request")
    fs = os.statvfs(scratch)
    available = fs.f_bavail * fs.f_frsize
    stream.require(available >= args.disk_limit_bytes, "Filesystem available bytes are below the campaign cap")
    args.allowed_source_links = campaign.tracked_source_links(args.application_root)
    aggregate_bytes, aggregate_files = campaign.tree_bytes(scratch, args.allowed_source_links)
    stream.require(aggregate_bytes <= args.disk_limit_bytes, "Retained campaign data already exceeds the aggregate budget")
    link_file = output / "source-link-allowlist.json"
    stream.save(link_file, {"schema_version": 1, "kind": "ns_exo_frozen_source_link_allowlist",
                           "application_root": str(args.application_root), "links": list(args.allowed_source_links.values()),
                           "scope": "Git-mode120000 frozen source links only; output links forbidden; targets never followed."})
    result = {"schema_version": 1, "kind": "ns_exo_mesh_stream_serial_guard", "passed": True,
              "scope": "One serial allocation and one-node snapshot; not PDE or whole-job memory admission.",
              "scheduler_job_id": os.environ["CCS_JOB_ID"], "host": socket.gethostname(),
              "allocation_receipt": stream.fp(args.allocation_receipt), "new_scheduler_replicas": 1,
              "new_MPI_launches": 0, "reused_reader_ranks": args.reader_ranks,
              "parent_affinity": affinity, "memory_snapshot": memory,
              "requested_memory_bytes": args.requested_memory_mib * 1024**2,
              "filesystem_available_bytes": available, "aggregate_budget_bytes": args.disk_limit_bytes,
              "aggregate_before": {"bytes": aggregate_bytes, "files": aggregate_files},
              "personal_quota_status": "unknown", "cgroup_memory_limit_status": "unknown",
              "source_link_allowlist": stream.fp(link_file)}
    stream.save(output / "resource-guard.json", result)
    return result


def validator_signature(producer):
    stream.require(re.fullmatch(r"[0-9a-f]{40}", str(producer.get("source_commit", ""))) is not None and
                   producer.get("build_source_clean") is True and
                   producer.get("dependencies", {}).get("no_petsc_linked") is True,
                   "Validator must have a clean standalone build without PETSc")
    for name in ["binary", "build_receipt"]:
        stream.identity(producer[name], False)
    nc = producer["dependencies"]["actual_libnetcdf"]
    stream.identity(nc, False)
    stream.require(nc.get("source") == "ldd", "Validator lacks actual ldd netCDF identity")
    mesh_crypto.validate_reports(producer["crypto"], [producer["actual_driver_crypto"]])
    return {"source_commit": producer["source_commit"],
            "binary": {k: producer["binary"][k] for k in ["path", "bytes", "sha256"]},
            "build_receipt": {k: producer["build_receipt"][k] for k in ["path", "bytes", "sha256"]},
            "actual_libnetcdf": {k: nc[k] for k in ["path", "bytes", "sha256", "source"]},
            "crypto": stream.stable_crypto_identity(producer["crypto"])}


def require_current_validator(selected, observed):
    stream.require(validator_signature(observed) == validator_signature(selected),
                   "Small gate did not exercise the selected validator binary/build/libraries")


def sorted_proof(path, role, proofs):
    data, group = stream.load_sorted(proofs.add(path)["path"], role)
    for files in data["streams"].values():
        for item in files:
            stream.identity(item, False)  # Metadata-only preflight; complete bytes are compared later.
    proofs.pin(data["source_stream"])
    for key in ["driver_result", "resource", "cleanup_plan", "cleanup_journal"]:
        proofs.pin(data[key])
    execution = data.get("execution", {})
    stream.require(execution.get("passed") is True and execution.get("exit_code") == 0 and not execution.get("error"),
                   "Canonical stream lacks a completed successful standalone execution")
    for key in ["command", "process_log"]:
        proofs.pin(execution[key])
    if role != "oracle":
        for item in group["rank_manifests"]:
            rank = proofs.read(item)
            proofs.pin(rank["registry"])
    return data, group


def validator_gate(args, selected, proofs):
    gate = proofs.path(args.validator_gate)
    stream.require(gate.get("schema_version") == 1 and gate.get("kind") == "ns_exo_mesh_stream_backend_gate" and
                   gate.get("scope") == "small_raw_native_indexed_and_physical_system_equivalence" and gate.get("passed") is True and
                   all(gate.get("checks", {}).get(key) is True for key in GATE_CHECKS),
                   "A complete passed small backend/validator gate is required")
    indexed = gate["indexed"]
    admission = proofs.read(indexed["admission"])
    stream.require(admission.get("kind") == "ns_exo_mesh_cache_admission" and admission.get("schema_version") == 2 and
                   admission.get("verification_policy") == stream.POLICY and admission.get("passed") is True,
                   "Small validator gate lacks schema2 admission")
    verification = admission["verification"]
    stream.require(verification.get("reader_ranks") == verification.get("expected_reader_ranks") == [1, 2, 4],
                   "Small validator gate needs the actual 1/2/4 reader controls")
    comparison = proofs.read(verification["comparison"])
    stream.require(comparison.get("kind") == "ns_exo_mesh_stream_comparison" and comparison.get("passed") is True and
                   comparison.get("comparison_method") == "exhaustive-bytewise" and comparison.get("verification_policy") == stream.POLICY and
                   comparison.get("reader_ranks") == comparison.get("expected_reader_ranks") == [1, 2, 4],
                   "Small validator gate lacks complete bytewise comparison")
    wanted = validator_signature(selected)
    refs = [("oracle", indexed["raw_oracle_sorted"]), ("prewrite", indexed["prewrite_sorted"])]
    refs += [("reader", item) for item in comparison["readers"]]
    stream.require(len(refs) == 5 and stream.same(comparison["oracle"], refs[0][1]) and
                   stream.same(comparison["prewrite"], refs[1][1]), "Small gate canonical proof references differ")
    observed_readers, reference = [], None
    for role, item in refs:
        data, _ = sorted_proof(proofs.pin(item)["path"], role, proofs)
        stream.require(data["counts"]["tetrahedra"] <= 20000, "The current-validator gate must be a bounded small example")
        require_current_validator(selected, data["execution"]["producer"])
        if reference is None:
            reference = data
        stream.require(all(data[key] == reference[key] for key in ["counts", "records", "labels_registry", "bucket_bits"]),
                       "Small gate canonical record/registry metadata differ")
        if role == "reader":
            stream.require(item.get("ranks") == data["ranks"], "Small gate actual reader rank differs from its reference")
            observed_readers.append(data["ranks"])
    reference_bytes = sum(item["bytes"] for files in reference["streams"].values() for item in files)
    stream.require(sorted(observed_readers) == [1, 2, 4] and comparison.get("bytes_compared") == 4 * reference_bytes and
                   comparison.get("physical", {}).get("records") == reference["records"] and
                   comparison.get("physical", {}).get("counts") == reference["counts"], "Small full-byte comparison coverage is inconsistent")
    validation = proofs.read(gate["validation"])
    negatives = validation.get("negative_controls", [])
    stream.require(validation.get("passed") is True and len(negatives) == 5 and
                   {row.get("mutation") for row in negatives} == NEGATIVES and
                   all(row.get("rejected") is True for row in negatives), "Current validator lacks the five native data-negative controls")
    for row in negatives:
        failure = proofs.read(row["diagnostic"])
        commands = [item for item in validation.get("commands", []) if item.get("name") == "negative-sort-" + row["mutation"]]
        stream.require(len(commands) == 1 and commands[0].get("returncode") == 1 and commands[0].get("error") is None,
                       "Negative control must be a completed data rejection")
        command = commands[0]["argv"]
        python_command(command, args.validator_script, "sort")
        stream.require("--driver" in command and Path(command[command.index("--driver") + 1]).resolve() == args.validator_driver.resolve(),
                       "Negative controls used another validator")
        stream.require(failure.get("kind") == "ns_exo_mesh_stream_driver_failure" and failure.get("passed") is False and
                       failure.get("partial_retained") is True and failure.get("error_code") == row.get("error_code") and
                       failure.get("error_code") not in [None, "validation_or_runtime_error", "process_failure_without_data_diagnostic"],
                       "Negative control is not a specific native data diagnostic")
    return {"gate": proofs.add(args.validator_gate), "validator_identity": wanted,
            "small_sorted_controls": 5, "negative_controls": sorted(NEGATIVES), "scope": "Current utility small correctness gate only; no large admission."}


def python_command(command, script, subcommand):
    stream.require(isinstance(command, list) and len(command) >= 3 and
                   Path(command[0]).name.startswith("python"), "Expected a direct Python command, without a shell or MPI launcher")
    index = 1
    while index < len(command) and command[index] in ["-B", "-u"]:
        index += 1
    stream.require(index + 1 < len(command) and Path(command[index]).resolve() == Path(script).resolve() and
                   command[index + 1] == subcommand, "Command used a different Python script/action")
    return command


def option(command, name):
    stream.require(command.count(name) == 1 and command.index(name) + 1 < len(command), "Missing/duplicate command option: " + name)
    return command[command.index(name) + 1]


def closed_boundary(args, boundary, boundary_record, group_record, group):
    if args.reader_execution_kind == "embedded-stream":
        stream.require(not args.run and stream.same(boundary_record, group_record),
                       "Embedded execution is an explicit small-plan-only mode; formal resume requires the closed allocation-stage receipt")
        return "embedded-completed-reader-execution-plan-only"
    stream.require(boundary.get("name") == "reader" and boundary.get("passed") is True and boundary.get("exit_code") == 0 and
                   boundary.get("error") is None and boundary.get("process_cleanup", {}).get("passed") is True and
                   not boundary.get("process_cleanup", {}).get("remaining_running"), "Closed outer reader stage or process cleanup failed")
    command = python_command(boundary.get("command"), args.cache_script, "probe")
    stream.require(int(option(command, "--ranks")) == args.reader_ranks and option(command, "--format") == "hdf5" and
                   Path(option(command, "--driver")).resolve() == args.cache_driver.resolve() and
                   Path(option(command, "--input")).resolve() == Path(group["input"]["path"]).resolve() and
                   Path(option(command, "--output")).resolve() == args.reader_stream.resolve().parent and "--stream" in command,
                   "Closed outer stage did not run this exact reader stream/cache/producer/P")
    return "completed-allocation-reader-stage"


def closed_reader(args, prepared, proofs):
    group_record = proofs.add(args.reader_stream)
    group, reg, files, checked = stream.group_stream(args.reader_stream)
    stream.require(group["phase"] == "reader" and group["format"] == "hdf5" and group["ranks"] == args.reader_ranks,
                   "Reused reader actual P/phase/format differs from the explicit request")
    stream.require(stream.same(group["input"], prepared["cache"]) and stream.same(group["input_after"], prepared["cache"]),
                   "Reused reader belongs to another cache")
    execution = group.get("execution", {})
    stream.require(execution.get("passed") is True and execution.get("exit_code") == 0 and
                   execution.get("error") is None and execution.get("crypto_error") is None,
                   "Reused MPI reader did not complete with exit zero")
    launch_record = proofs.add(args.reader_launch)
    stream.require(stream.same(launch_record, execution["launch_evidence"]), "Explicit closed launch receipt differs from the stream")
    launch = proofs.read(launch_record)
    stream.require(launch.get("passed") is True and launch.get("status") == "passed" and
                   launch.get("actual_ranks") == args.reader_ranks and isinstance(launch.get("hosts"), list) and launch["hosts"] and
                   all(launch.get("checks", {}).get(key) is True for key in
                       ["binding_passed", "launcher_exit_zero", "rank_count_matches", "transport_environment_delivered"]) and
                   launch.get("binding_check", {}).get("passed") is True and
                   launch.get("transport_environment_check", {}).get("passed") is True,
                   "Reused reader lacks completed actual rank, binding, environment and exit evidence")
    producer = stream.launch_proof(group)
    reports = execution.get("driver_reports", [])
    stream.require(len(reports) == args.reader_ranks and sorted(row.get("rank") for row in reports) == list(range(args.reader_ranks)) and
                   all(row.get("passed") is True and row.get("fully_interpolated") is True and
                       row.get("dm_name") == "ns_exo_topology" and row.get("storage_version") == "3.0.0" and
                       row.get("distribution_name") is None and row.get("reader_backend") == "petsc_hdf5" for row in reports),
                   "Actual completed cache-driver rank reports are incomplete")
    boundary_record = proofs.add(args.reader_execution)
    boundary = proofs.read(boundary_record)
    boundary_kind = closed_boundary(args, boundary, boundary_record, group_record, group)
    for item in group["rank_manifests"]:
        rank = proofs.read(item)
        proofs.pin(rank["registry"])
    for key in ["command", "process_log", "launch_evidence"]:
        proofs.pin(execution[key])
    proofs.pin(producer["build_receipt"])
    return {"stream": group_record, "outer_execution": boundary_record, "execution_kind": boundary_kind,
            "launch": launch_record, "actual_ranks": args.reader_ranks, "actual_hosts": launch["hosts"],
            "producer": producer, "records": {kind: sum(item["records"] for key, item in files if key == kind) for kind in stream.WIDTHS},
            "owned_tets_checked": checked, "new_MPI_launches": 0}, group


def command_plan(args, prepared, previous):
    output = args.output.resolve()
    shared = ["--buffer-mib", str(args.buffer_mib), "--disk-limit-bytes", str(args.disk_limit_bytes),
              "--bucket-bits", str(args.bucket_bits), "--progress-seconds", str(args.progress_seconds), "--timeout", "{timeout}"]
    sort = [sys.executable, str(args.validator_script.resolve()), "sort", "--driver", str(args.validator_driver.resolve()),
            "--input", str(args.reader_stream.resolve()), "--output", str(output / "reader-sorted")] + shared
    expected = sorted(previous + [args.reader_ranks])
    stream.require(len(expected) == len(set(expected)), "Each actual reader P may appear only once")
    compare = [sys.executable, str(args.validator_script.resolve()), "compare", "--oracle", prepared["oracle_sorted"]["path"],
               "--prewrite", prepared["prewrite_sorted"]["path"]]
    for path in list(args.previous_reader) + [output / "reader-sorted/sorted.json"]:
        compare += ["--reader", str(path.resolve())]
    compare += ["--expected-reader-ranks", ",".join(map(str, expected)), "--output", str(output / "comparison.json")]
    admit = [sys.executable, str(args.validator_script.resolve()), "admit", "--comparison", str(output / "comparison.json"),
             "--generation", prepared["generation"]["path"], "--output", str(output / "admission-candidate.json")]
    return [("sort-reader", sort, args.sort_seconds), ("comparison", compare, args.comparison_seconds),
            ("admission", admit, args.admission_seconds)], expected


def make_plan(args, proofs):
    application = source_state(args.application_root, args.application_commit)
    state = stream.entry.git_state(CONTROLLER_ROOT)
    stream.require(state["clean"] is True, "Commit the resume controller and its helpers before planning or execution")
    controller_sources = [proofs.add(Path(module.__file__)) for module in
                          [sys.modules[__name__], campaign, stream, mesh_crypto, stream.entry, campaign.input_audit]]
    prepared_record = proofs.add(args.prepared)
    prepared = proofs.read(prepared_record)
    stream.require(prepared.get("kind") == "ns_exo_mesh_stream_prepared" and prepared.get("passed") is True,
                   "A passed prepared source/prewrite baseline is required")
    for key in ["source_exodus", "cache"]:
        stream.identity(prepared[key], args.run)
    for key in ["generation", "oracle_sorted", "prewrite_sorted", "baseline"]:
        proofs.pin(prepared[key])
    generation = proofs.read(prepared["generation"])
    stream.require(generation.get("kind") == "ns_exo_mesh_cache_generation" and generation.get("passed") is True and
                   generation.get("single_exodus_load_for_prewrite_and_hdf5_write") is True and
                   stream.same(generation["source_exodus"], prepared["source_exodus"]) and stream.same(generation["cache"], prepared["cache"]),
                   "Prepared cache/source/generation identities differ")
    baseline = proofs.read(prepared["baseline"])
    stream.require(baseline.get("passed") is True and baseline.get("comparison_method") == "exhaustive-bytewise" and
                   baseline.get("kind") in ["ns_exo_mesh_stream_baseline", "ns_exo_mesh_stream_comparison"] and
                   stream.same(baseline["oracle"], prepared["oracle_sorted"]) and stream.same(baseline["prewrite"], prepared["prewrite_sorted"]),
                   "Prepared baseline lacks exact raw/prewrite comparison")
    oracle, _ = sorted_proof(prepared["oracle_sorted"]["path"], "oracle", proofs)
    prewrite, prewrite_group = sorted_proof(prepared["prewrite_sorted"]["path"], "prewrite", proofs)
    stream.require(stream.same(oracle["input"], prepared["source_exodus"]) and stream.same(prewrite["input"], prepared["source_exodus"]) and
                   stream.same(generation["prewrite_stream"], prewrite["source_stream"]) and
                   oracle["records"] == prewrite["records"] and oracle["labels_registry"] == prewrite["labels_registry"] and
                   oracle["bucket_bits"] == prewrite["bucket_bits"] == args.bucket_bits,
                   "Prepared canonical source/labels/partition policy differs")
    canonical_bytes = sum(item["bytes"] for files in oracle["streams"].values() for item in files)
    stream.require(baseline.get("bytes_compared", 0) >= canonical_bytes, "Prepared raw/prewrite baseline is incomplete")
    current_validator = stream.driver_identity(args.validator_driver)
    current_build = proofs.read(current_validator["build_receipt"])
    stream.require(any(stream.same(proofs.add(args.validator_script), item) for item in current_build["source_files"]),
                   "Selected validator wrapper is outside its successful source/build closure")
    gate = validator_gate(args, current_validator, proofs)
    cache = campaign.selected_cache_producer(args)
    stream.require(stream.stable_producer_identity(cache) == stream.stable_producer_identity(generation["execution"]["producer"]) ==
                   stream.stable_producer_identity(stream.launch_proof(prewrite_group)), "Prepared and current cache producer/runtime identities differ")
    reused, group = closed_reader(args, prepared, proofs)
    stream.require(stream.stable_producer_identity(reused["producer"]) == stream.stable_producer_identity(cache) and
                   reused["records"] == oracle["records"] and reused["owned_tets_checked"] == oracle["counts"]["tetrahedra"],
                   "Closed reader producer or complete owned record coverage differs from the prepared baseline")
    previous = []
    for path in args.previous_reader:
        data, previous_group = sorted_proof(path, "reader", proofs)
        stream.require(stream.same(data["input"], prepared["cache"]) and
                       stream.stable_producer_identity(stream.launch_proof(previous_group)) == stream.stable_producer_identity(cache),
                       "Previous reader belongs to another cache or producer/runtime")
        previous.append(data["ranks"])
    original = [proofs.add(path) for path in args.original_attempt_evidence]
    commands, expected = command_plan(args, prepared, previous)
    pairs = len(expected) + 1  # prewrite plus every actual reader
    return {"schema_version": 1, "kind": "ns_exo_mesh_stream_resume_plan", "passed_preflight": True,
            "plan_only": not args.run, "application": application,
            "controller": {"git": state, "files": controller_sources, "python": sys.executable, "python_version": sys.version},
            "prepared": prepared_record, "source_exodus": prepared["source_exodus"], "cache": prepared["cache"],
            "generation": prepared["generation"], "reused_reader": reused, "previous_reader_ranks": previous,
            "expected_reader_ranks": expected, "new_scheduler_replicas": 1, "new_MPI_launches": 0,
            "new_source_DMPlex_loads": 0, "new_cache_reads_via_MPI": 0,
            "validator": current_validator, "current_validator_small_gate": gate,
            "current_cache_producer_identity": stream.stable_producer_identity(cache),
            "original_attempt_evidence": original, "original_attempts_modified": False,
            "canonical_bytes": canonical_bytes, "comparison_pairs": pairs,
            "comparison_bytes_counted": pairs * canonical_bytes, "comparison_actual_payload_reads": 2 * pairs * canonical_bytes,
            "large_input_hashes_rechecked": bool(args.run), "large_integrity_hashes_deferred_to_run": not args.run,
            "proof_files": list(proofs.files.values()), "scratch_root": str(args.scratch_root.resolve()),
            "aggregate_cap_bytes": args.disk_limit_bytes, "aggregate_cap_scope": "Budget monitoring and boundary checks, not filesystem quota; all retained attempt files under the campaign are counted.",
            "requested_serial_cores": args.reserved_cores, "requested_serial_memory_mib": args.requested_memory_mib,
            "total_seconds": args.total_seconds, "steps": [{"name": name, "command": command, "stage_max_seconds": seconds} for name, command, seconds in commands],
            "scope": "Fresh serial resort/comparison/admission of a previously completed MPI reader; no new MPI or PDE experiment."}


@contextmanager
def application_context(root):
    old = campaign.ROOT
    campaign.ROOT = Path(root).resolve()
    try:
        yield
    finally:
        campaign.ROOT = old


def validate_paths(args):
    stream.require(args.reader_ranks > 0 and args.reserved_cores > 0 and args.requested_memory_mib > 0 and
                   1 <= args.buffer_mib <= 4096 and 0 <= args.bucket_bits <= 6 and 1 <= args.progress_seconds <= 300 and
                   args.disk_limit_bytes >= 1024**2 and args.total_seconds > 60 and
                   min(args.sort_seconds, args.comparison_seconds, args.admission_seconds) > 0,
                   "Explicit positive bounds and a finite allocation-wide deadline are required")
    for path in [args.output, args.application_root]:
        campaign.no_link_ancestors(path, args.scratch_root)
    stream.require(campaign.below(args.output, args.application_root / "runs") and campaign.below(args.output, args.scratch_root) and
                   campaign.below(args.reader_stream, args.scratch_root) and campaign.below(args.application_root, args.scratch_root) and
                   not args.output.exists(), "Fresh resume output must be under frozen application runs and the same monitored campaign as the old reader")
    if args.plan_output:
        campaign.no_link_ancestors(args.plan_output, args.scratch_root)
        stream.require(not args.plan_output.exists() and not campaign.below(args.plan_output, args.output),
                       "Plan-only receipt needs its own fresh path outside the prospective output")
    stream.require(args.run or args.plan_output is not None, "Planning requires --plan-output; prospective run output stays uncreated")
    stream.require(not args.run or args.allocation_receipt is not None, "Execution requires an explicit own serial allocation receipt")
    stream.require(not args.run or args.reader_execution_kind == "allocation-stage",
                   "Embedded stream execution may only be used for an explicit read-only small plan")


def resume(args):
    args.controller_started_monotonic = time.monotonic()
    validate_paths(args)
    args.application_root = args.application_root.resolve(strict=True)
    proofs = Proofs()
    output, runner = args.output.resolve(), None
    with application_context(args.application_root):
        if args.run:
            output.mkdir(parents=True, exist_ok=False)
            stream.save(output / "request.json", {"kind": "ns_exo_mesh_stream_resume_request", "argv": sys.argv,
                                                "new_MPI_launches": 0, "reused_reader_ranks": args.reader_ranks})
        try:
            if args.run:
                serial_guard(args, output, proofs)
            plan = make_plan(args, proofs)
            if not args.run:
                stream.save(args.plan_output, plan)
                return plan
            stream.save(output / "plan.json", plan)
            runner = campaign.AllocationRunner(args, output)
            for step in plan["steps"]:
                runner.run(step["name"], step["command"], step["stage_max_seconds"])
            metadata_check = proofs.unchanged()
            application_after = source_state(args.application_root, args.application_commit)
            controller_after = stream.entry.git_state(CONTROLLER_ROOT)
            source_unchanged = application_after == plan["application"] and controller_after == plan["controller"]["git"]
            current_validator = stream.driver_identity(args.validator_driver)
            validator_unchanged = validator_signature(current_validator) == validator_signature(plan["validator"])
            cache_unchanged = stream.stable_producer_identity(campaign.selected_cache_producer(args)) == plan["current_cache_producer_identity"]
            for key in ["source_exodus", "cache"]:
                stream.identity(plan[key])
            admission = stream.read(output / "admission-candidate.json")
            stream.require(admission.get("passed") is True and admission.get("verification_policy") == stream.POLICY and
                           admission.get("verification", {}).get("expected_reader_ranks") == plan["expected_reader_ranks"] ==
                           admission.get("verification", {}).get("reader_ranks"), "Fresh strict P-specific admission did not pass")
            stream.require(metadata_check["passed"] and source_unchanged and validator_unchanged and cache_unchanged,
                           "Resume inputs/source/tools changed during execution; new admission is not accepted by this attempt")
            # Keep the validator's candidate even on failure; publish a distinct
            # fresh exact copy only after every controller identity guard passed.
            with (output / "admission-candidate.json").open("rb") as source, (output / "admission.json").open("xb") as target:
                while True:
                    block = source.read(1024**2)
                    if not block:
                        break
                    target.write(block)
            stream.require(stream.same(stream.fp(output / "admission-candidate.json"), stream.fp(output / "admission.json")),
                           "Published admission differs from the guarded validator candidate")
            result = {"schema_version": 1, "kind": "ns_exo_mesh_stream_resume_result", "passed": True,
                      "scope": plan["scope"], "new_MPI_launches": 0, "new_scheduler_replicas": 1,
                      "reused_reader_ranks": args.reader_ranks, "expected_reader_ranks": plan["expected_reader_ranks"],
                      "plan": stream.fp(output / "plan.json"), "admission": stream.fp(output / "admission.json"),
                      "comparison": stream.fp(output / "comparison.json"), "reader_sorted": stream.fp(output / "reader-sorted/sorted.json"),
                      "reused_reader": plan["reused_reader"], "original_attempts_modified": False,
                      "input_metadata_unchanged": metadata_check, "large_source_and_cache_hashes_unchanged": True,
                      "application_source_unchanged": source_unchanged, "validator_unchanged": validator_unchanged,
                      "cache_producer_unchanged": cache_unchanged, "steps": runner.steps,
                      "wall_seconds": time.monotonic() - args.controller_started_monotonic}
            stream.save(output / "result.json", result)
            return result
        except BaseException as error:
            if args.run and output.is_dir() and not (output / "controller-failure.json").exists():
                stream.save(output / "controller-failure.json", {"schema_version": 1, "kind": "ns_exo_mesh_stream_resume_failure",
                            "passed": False, "error": type(error).__name__ + ": " + str(error), "partial_retained": True,
                            "new_MPI_launches": 0, "reused_reader_ranks": args.reader_ranks, "original_attempts_modified": False,
                            "steps": runner.steps if runner is not None else [],
                            "wall_seconds": time.monotonic() - args.controller_started_monotonic})
            raise
        finally:
            if runner is not None:
                runner.progress.close()


def parse(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ["application-root", "prepared", "reader-stream", "reader-execution", "reader-launch",
                 "validator-script", "validator-driver", "validator-gate", "cache-script", "cache-driver", "output", "scratch-root"]:
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--application-commit", required=True)
    parser.add_argument("--reader-ranks", type=int, required=True)
    parser.add_argument("--reader-execution-kind", choices=["allocation-stage", "embedded-stream"], default="allocation-stage",
                        help="embedded-stream is only for a bounded read-only plan; --run requires the outer closed allocation-stage receipt")
    parser.add_argument("--previous-reader", type=Path, action="append", default=[])
    parser.add_argument("--original-attempt-evidence", type=Path, action="append", default=[])
    parser.add_argument("--plan-output", type=Path)
    parser.add_argument("--allocation-receipt", type=Path)
    parser.add_argument("--reserved-cores", type=int, default=16)
    parser.add_argument("--requested-memory-mib", type=int, default=65536)
    parser.add_argument("--disk-limit-bytes", type=int, default=1024**4)
    parser.add_argument("--buffer-mib", type=int, default=256)
    parser.add_argument("--bucket-bits", type=int, default=6)
    parser.add_argument("--progress-seconds", type=float, default=30)
    parser.add_argument("--total-seconds", type=int, default=7200)
    parser.add_argument("--sort-seconds", type=int, default=4500)
    parser.add_argument("--comparison-seconds", type=int, default=1800)
    parser.add_argument("--admission-seconds", type=int, default=120)
    parser.add_argument("--run", action="store_true")
    return parser.parse_args(argv)


def main(argv=None):
    args = parse(argv)
    def terminate(signum, frame):
        raise InterruptedError("Controller received signal " + str(signum))
    signal.signal(signal.SIGTERM, terminate)
    try:
        result = resume(args)
        print(json.dumps({"passed": result.get("passed", result.get("passed_preflight")), "plan_only": not args.run,
                          "output": str(args.output), "plan_output": str(args.plan_output) if args.plan_output else None,
                          "new_MPI_launches": 0, "reused_reader_ranks": args.reader_ranks}))
        return 0
    except (Exception, KeyboardInterrupt) as error:
        print(json.dumps({"passed": False, "error": type(error).__name__ + ": " + str(error), "new_MPI_launches": 0}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

