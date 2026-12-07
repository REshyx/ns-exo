#!/usr/bin/env python3
"""Preview staged E3/E5 batches; execute a selected batch only with --run."""

import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

import run as entry


def set_option(argv, key, value):
    """Apply an explicit named profile overlay without changing any other option."""
    result = []
    skip = False
    for i, token in enumerate(argv):
        if skip:
            skip = False
            continue
        if token == key:
            if i + 1 < len(argv) and not argv[i + 1].startswith("-"):
                skip = True
            continue
        if token.startswith(key + "="):
            continue
        result.append(token)
    return result + [key, str(value)]


def selected(available, requested, label):
    chosen = list(available if requested is None else requested)
    if not chosen or len(chosen) != len(set(chosen)):
        raise entry.Invalid(f"Select a nonempty, duplicate-free {label} list")
    if any(value not in available for value in chosen):
        raise entry.Invalid(f"Unsupported {label}; allowed values are {available}")
    return chosen


def load_plan(root, args):
    matrix_path = entry.in_root(root, args.matrix)
    matrix = entry.read_json(matrix_path)
    if matrix.get("schema_version") != 1:
        raise entry.Invalid("Unsupported matrix schema")
    try:
        stage = matrix["stages"][args.stage]
    except KeyError as exc:
        raise entry.Invalid("Unknown stage; choose " + ", ".join(matrix.get("stages", {}))) from exc
    manifest_path, manifest = entry.load_manifest(root, args.manifest)
    cases = selected(stage["cases"], args.cases, "case")
    methods = selected(stage["methods"], args.methods, "method")
    ranks = selected(stage["ranks"], args.ranks, "rank")
    phases = selected(stage["phases"] if args.phase is None else [args.phase], None, "phase")
    # E3 may explicitly run setup/transient instead of its default frozen-linear pilot.
    if args.phase and args.phase not in ("setup", "mesh", "linear", "transient"):
        raise entry.Invalid("Unsupported phase")
    if stage["experiment_id"] == "E5" and any(phase not in ("setup", "linear") for phase in phases):
        raise entry.Invalid("This E5 pilot supports separate setup and frozen-linear measurements")
    profiles = selected(matrix["profiles"], args.profiles, "profile")
    if args.repeats < 1 or args.timeout < 0:
        raise entry.Invalid("Repeats must be positive and timeout nonnegative")
    if args.run:
        if args.ranks is None or len(ranks) != 1:
            raise entry.Invalid("Execution requires exactly one explicit --ranks value inside its allocation")
        if stage.get("requires_explicit_phase_for_execution") and args.phase is None:
            raise entry.Invalid("E5 execution requires an explicit --phase setup or --phase linear")
        if stage["experiment_id"] == "E5" and args.phase not in ("setup", "linear"):
            raise entry.Invalid("This E5 pilot separates setup and frozen-linear scopes")
        if args.role == "formal" and not entry.git_state(root)["clean"]:
            raise entry.Invalid("Run formal batches from a clean immutable campaign checkout")
    resolved = copy.deepcopy(manifest)
    for profile in profiles:
        overlay = matrix["profiles"][profile]
        base = manifest["profiles"].get(overlay["base"])
        if base is None:
            raise entry.Invalid(f"Missing base profile {overlay['base']}")
        options = list(base["argv"])
        for key, value in overlay["set_options"].items():
            if key not in ("-sub_pc_factor_levels", "-bench_post_ilu_levels"):
                raise entry.Invalid("Campaign overlays may only select explicit smoother fill; create a reviewed solver profile for other changes")
            if not str(value).isdigit():
                raise entry.Invalid("Smoother fill must be a nonnegative integer")
            options = set_option(options, key, value)
        resolved["profiles"][profile] = {"description": overlay["description"], "argv": options}
    entry.safe_name(args.campaign, "campaign")
    entry.safe_name(args.batch_id, "batch ID")
    batch_dir = entry.output_path(root, args.campaign, args.batch_id).parent / "batches" / args.batch_id
    resolved_path = batch_dir / "resolved-manifest.json"
    children = []
    for rank in ranks:
        for case in cases:
            if case not in manifest["cases"]:
                raise entry.Invalid("Missing committed case " + case)
            for phase in phases:
                for profile in profiles:
                    for repeat in range(1, args.repeats + 1):
                        for method in methods:
                            if method not in manifest["methods"]:
                                raise entry.Invalid("Method missing from common manifest: " + method)
                            if method == "parmmg" and rank < 2:
                                raise entry.Invalid("ParMMG needs at least two ranks")
                            case_data = manifest["cases"][case]
                            if method not in ("ras", "centerline", "parmmg") and method not in case_data.get("coarse_meshes", {}):
                                raise entry.Invalid(f"Case {case} has no {method} input; no substitute is allowed")
                            identity = f"{args.stage}-{case}-{method}-{profile}-{phase}-np{rank}-rep{repeat}"
                            entry.safe_name(identity, "child run ID")
                            command = [sys.executable, str(root / "experiments/ddconf/run.py"), "--root", str(root),
                                       "--manifest", str(resolved_path), "run", "--experiment", stage["experiment_id"],
                                       "--case", case, "--method", method, "--phase", phase,
                                       "--composition", "multiplicative", "--profile", profile,
                                       "--platform", args.platform, "--ranks", str(rank), "--threads", "1",
                                       "--campaign", args.campaign, "--run-id", identity, "--role", args.role,
                                       "--timeout", str(args.timeout)]
                            if args.steps is not None:
                                if phase != "transient" or args.steps < 1:
                                    raise entry.Invalid("--steps is only valid with a positive --phase transient request")
                                command += ["--", "-ts_max_steps", str(args.steps)]
                            children.append({"run_id": identity, "experiment_id": stage["experiment_id"],
                                             "case": case, "method": method, "profile": profile, "phase": phase,
                                             "ranks": rank, "repeat": repeat, "argv": command,
                                             "output": str(root / "runs/ddconf" / args.campaign / identity),
                                             "measurement_scope": "construction-only" if phase in ("setup", "mesh") else "frozen-linear" if phase == "linear" else "time-integration"})
    plan = {"schema_version": 1, "kind": "ddconf_batch_plan", "mode": "execute" if args.run else "preview",
            "stage": args.stage, "campaign": args.campaign, "batch_id": args.batch_id,
            "role": args.role, "platform": args.platform, "source": entry.git_state(root),
            "matrix": {"path": str(matrix_path.relative_to(root)), "sha256": entry.digest(matrix_path)},
            "base_manifest": {"path": str(manifest_path.relative_to(root)), "sha256": entry.digest(manifest_path)},
            "batch_directory": str(batch_dir), "resolved_manifest": resolved,
            "mesh_scope": stage["mesh_scope"], "scaling_kind": stage["scaling_kind"],
            "limitations": matrix["limitations"], "review_before_execution": stage.get("review_before_execution", []),
            "requested_resources": {str(rank): matrix.get("szcs_resources", {}).get(str(rank)) for rank in ranks},
            "children": children}
    fingerprint = dict(plan)
    fingerprint.pop("mode")
    plan["plan_sha256"] = hashlib.sha256(json.dumps(fingerprint, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    return plan


def execute_plan(root, plan, invoke=None):
    """Invoke every selected child once, retaining failures and continuing in order."""
    directory = Path(plan["batch_directory"])
    for child in plan["children"]:
        if Path(child["output"]).exists():
            raise entry.Invalid("A selected child output already exists: " + child["output"])
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "logs").mkdir()
    entry.write_json(directory / "plan.json", plan)
    entry.write_json(directory / "resolved-manifest.json", plan["resolved_manifest"])
    receipt = {"schema_version": 1, "kind": "ddconf_batch_execution", "plan_sha256": plan["plan_sha256"],
               "stage": plan["stage"], "campaign": plan["campaign"], "batch_id": plan["batch_id"],
               "status": "running", "started_utc": entry.stamp(), "children": []}
    entry.write_json(directory / "batch.json", receipt)
    for child in plan["children"]:
        log_path = directory / "logs" / (child["run_id"] + ".log")
        started = time.monotonic()
        error = None
        try:
            if invoke is None:
                with log_path.open("x", encoding="utf-8") as log:
                    process = subprocess.run(child["argv"], cwd=root, stdout=log, stderr=subprocess.STDOUT)
                    code = process.returncode
            else:
                code = invoke(child, log_path)
        except OSError as exc:
            code, error = None, str(exc)
        child_result = Path(child["output"]) / "result.json"
        try:
            verdict = entry.read_json(child_result) if child_result.is_file() else {}
        except entry.Invalid as exc:
            verdict, error = {}, str(exc)
        accepted = code == 0 and verdict.get("passed") is True
        receipt["children"].append({"run_id": child["run_id"], "profile": child["profile"],
                                     "exit_code": code, "accepted": accepted, "error": error,
                                     "wall_seconds": time.monotonic() - started,
                                     "result_path": str(child_result), "invocation_log": str(log_path)})
        entry.write_json(directory / "batch.json", receipt)
    receipt["passed"] = all(item["accepted"] for item in receipt["children"])
    receipt["status"] = "passed" if receipt["passed"] else "completed_with_failures"
    receipt["completed_utc"] = entry.stamp()
    entry.write_json(directory / "batch.json", receipt)
    return receipt


def finite(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def summarize_plan(plan):
    rows, details = [], []
    for child in plan["children"]:
        path = Path(child["output"])
        receipt_errors = []
        try:
            metadata = entry.read_json(path / "run.json") if (path / "run.json").is_file() else {}
            result = entry.read_json(path / "result.json") if (path / "result.json").is_file() else {}
        except entry.Invalid as exc:
            metadata, result = {}, {}
            receipt_errors.append(str(exc))
        details.append((metadata, result))
        records = result.get("records", {})
        mesh = records.get("mesh", [{}])[-1]
        transfer = records.get("transfer", [{}])[-1]
        ready = records.get("ready", [{}])[-1]
        solves = records.get("linear", [])
        frozen = records.get("frozen", [{}])[-1]
        transient = records.get("transient", [{}])[-1]
        memory = records.get("memory", [{}])[-1]
        remote = records.get("transfer_remote", [{}])[-1]
        assembly = records.get("transfer_assembly", [{}])[-1]
        observed = result.get("evidence_acceptance", {}).get("launch", {}).get("evidence") or {}
        identity_errors = list(receipt_errors)
        for key in ("case", "method", "profile", "phase"):
            if metadata and metadata.get(key) != child[key]:
                identity_errors.append("recorded " + key + " differs from the batch plan")
        if metadata and metadata.get("request", {}).get("ranks") != child["ranks"]:
            identity_errors.append("recorded ranks differ from the batch plan")
        accepted = result.get("passed") is True and metadata.get("status") == "passed" and not identity_errors
        coarse = finite(transfer.get("coarse_dofs", mesh.get("coarse_dofs")))
        if child["method"] == "ras" and metadata:
            coarse = 0
        row = {"run_id": child["run_id"], "role": metadata.get("role", plan["role"]),
               "source_commit": metadata.get("source", {}).get("commit"),
               "case": child["case"], "profile": child["profile"], "method": child["method"],
               "phase": child["phase"], "measurement_scope": child["measurement_scope"],
               "platform": metadata.get("request", {}).get("platform", plan["platform"]),
               "ranks": child["ranks"], "hosts": observed.get("hosts", []),
               "executable_sha256": metadata.get("executable", {}).get("sha256"),
               "shared_configuration_sha256": metadata.get("shared_configuration_sha256"),
               "fine_dofs": finite(mesh.get("fine_dofs")), "coarse_dofs": coarse,
               "fine_layout": mesh.get("fine_layout"), "asm_signature": records.get("asm", [{}])[-1].get("signature"),
               "coarse_cells": finite(mesh.get("coarse_cells")),
               "max_rank_hwm_bytes": finite(memory.get("max_rank_hwm_bytes")),
               "sum_rank_hwm_bytes": finite(memory.get("sum_rank_hwm_bytes")),
               "transfer_snapped_vertices": finite(assembly.get("snapped_vertices")),
               "transfer_remote_queries": finite(remote.get("queries")),
               "transfer_remote_unresolved": finite(remote.get("unresolved")),
               "transfer_remote_payload_bytes": finite(remote.get("bytes")),
               "status": metadata.get("status", "not_started"), "passed": accepted,
               "formal_accepted": accepted and metadata.get("role") == "formal",
               "linear_iterations": sum(int(x.get("iterations", "0")) for x in solves) if solves else None,
               "setup_seconds": finite(ready.get("setup_s")), "transfer_seconds": finite(transfer.get("wall_s")),
               "frozen_solve_with_pc_setup_seconds": finite(frozen.get("wall_s")) if child["phase"] == "linear" else None,
               "transient_seconds": finite(transient.get("wall_s")) if child["phase"] == "transient" else None,
               "process_seconds": finite(result.get("execution", {}).get("wall_seconds")),
               "numerical_errors": result.get("numerical_acceptance", {}).get("errors", []), "path": str(path)}
        row["identity_errors"] = identity_errors
        row.update(entry.runtime_summary(metadata, result))
        rows.append(row)
    controls = [(m, r) for m, r in details if m.get("method") == "ras"]
    for row, (metadata, result) in zip(rows, details):
        candidates = [(m, r) for m, r in controls if m.get("case") == row["case"]
                      and m.get("phase") == row["phase"] and m.get("request", {}).get("ranks") == row["ranks"]]
        comparisons = [(m, entry.comparable(metadata, result, m, r)) for m, r in candidates]
        row.update(entry.comparison_summary(comparisons, missing="no measured RAS control in selected batch"))
    groups = {}
    fields = ("role", "source_commit", "executable_sha256", "shared_configuration_sha256", "case", "profile", "method", "phase", "measurement_scope", "platform", "ranks", "fine_dofs", "fine_layout", "asm_signature", "coarse_dofs", "coarse_cells",
              "performance_cohort", "runtime_identity_status", "runtime_identity_sha256", "process_manager",
              "transport_environment_status", "actual_hosts_count", "ranks_per_host_shape")
    for row in rows:
        if not all(row.get(field) for field in ("source_commit", "executable_sha256", "shared_configuration_sha256", "fine_layout")):
            # No inferred equality when provenance needed for repeat pooling is absent.
            row["performance_cohort"] = "unknown:" + plan["campaign"] + ":" + row["run_id"]
        key = tuple(row.get(field) for field in fields)
        groups.setdefault(key, []).append(row)
    grouped = []
    timing = ("setup_seconds", "transfer_seconds", "frozen_solve_with_pc_setup_seconds", "transient_seconds", "process_seconds")
    for key, members in groups.items():
        eligible = [row for row in members if row["passed"] and row["source_commit"] is not None and row["coarse_dofs"] is not None]
        summary = {**dict(zip(fields, key)), "runs": len(members), "accepted_runs": len(eligible),
                   "failed_or_incomplete_runs": sum(not row["passed"] for row in members),
                   "run_ids": [row["run_id"] for row in members],
                   "performance_repeat_pooling": members[0]["runtime_identity_status"] == "known" and not members[0]["performance_cohort"].startswith("unknown:"),
                   "timing": {}}
        for field in timing:
            values = [row[field] for row in eligible if row[field] is not None]
            summary["timing"][field] = ({"count": len(values), "median": statistics.median(values), "min": min(values), "max": max(values)} if values else None)
        grouped.append(summary)
    return {"schema_version": 1, "stage": plan["stage"], "campaign": plan["campaign"],
            "mesh_scope": plan["mesh_scope"], "scaling_kind": plan["scaling_kind"],
            "limitations": plan["limitations"], "rows": rows, "groups": grouped}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=entry.DEFAULT_ROOT)
    parser.add_argument("--matrix", default="experiments/ddconf/matrix.json")
    parser.add_argument("--manifest")
    parser.add_argument("--stage", required=True)
    parser.add_argument("--campaign", required=True)
    parser.add_argument("--batch-id", default="preview")
    parser.add_argument("--platform", choices=["local", "dawn", "szcs"], default="szcs")
    parser.add_argument("--ranks", type=int, nargs="+")
    parser.add_argument("--cases", nargs="+")
    parser.add_argument("--methods", nargs="+")
    parser.add_argument("--profiles", nargs="+", default=["controlled"])
    parser.add_argument("--phase", choices=["setup", "mesh", "linear", "transient"])
    parser.add_argument("--steps", type=int)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--timeout", type=int, default=0)
    parser.add_argument("--role", choices=["formal", "validation", "probe"], default="formal")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true", help="Execute sequentially in an existing allocation; never submit jobs")
    mode.add_argument("--summarize", action="store_true", help="Summarize only the selected new child run IDs")
    args = parser.parse_args(argv)
    try:
        root = args.root.resolve()
        if args.run and args.batch_id == "preview":
            raise entry.Invalid("Execution requires an explicit unique --batch-id")
        plan = load_plan(root, args)
        if args.summarize:
            print(json.dumps(summarize_plan(plan), indent=2, ensure_ascii=False))
            return 0
        if not args.run:
            print(json.dumps(plan, indent=2, ensure_ascii=False))
            return 0
        receipt = execute_plan(root, plan)
        summary = summarize_plan(plan)
        entry.write_json(Path(plan["batch_directory"]) / "summary.json", summary)
        print(json.dumps({"batch_directory": plan["batch_directory"], "status": receipt["status"],
                          "children": len(receipt["children"]), "accepted": sum(x["accepted"] for x in receipt["children"])}))
        return 0 if receipt["passed"] else 1
    except (entry.Invalid, OSError, ValueError, KeyError) as exc:
        print("ddconf-campaign: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
