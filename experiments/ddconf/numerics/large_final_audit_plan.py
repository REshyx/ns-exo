#!/usr/bin/env python3
"""Bind a declared large solver matrix to final small metadata, without execution.

This is not cache admission, payload revalidation, submission or numerical
acceptance. The existing batch/run auditors remain the numerical authority.
"""
import argparse
import copy
import datetime
import importlib.util
import json
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


batch = module("final_plan_batch", HERE / "large_batch_audit.py")
audit = batch.audit
hardware = batch.hardware
# Reuse only the existing small schema2 metadata validator, never its solver
# acceptance or selected_inputs/check_cache_admission payload hashing paths.
entry = module("final_plan_entry", HERE.parent / "run.py")
rc_policy = module("final_plan_fixed_rc_policy", HERE.parent / "rc_gate_policy.py")
METHODS = {"ras", "hand", "centerline"}
RANKS = [128, 256]
MAX_METADATA_BYTES = 32 * 1024 * 1024
REVIEWED_PROFILE = "a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948"
ATTEMPT = re.compile(r"(linear|transient)-p(128|256)-(ras|hand|centerline)-([0-9]{3,})")


def require(value, message):
    if not value:
        raise ValueError(message)


def small_fingerprint(path):
    path = Path(path).resolve()
    require(path.is_file() and 0 < path.stat().st_size <= MAX_METADATA_BYTES,
            "Missing or oversized small metadata: " + str(path))
    return audit.fingerprint(path)


def proof(record, resolver=None):
    require(audit.valid_fp(record) and isinstance(record.get("path"), str) and
            record["bytes"] <= MAX_METADATA_BYTES, "Incomplete or oversized small proof identity")
    resolver = resolver or audit.Resolver()
    path = resolver.locate(record["path"])
    require(audit.same_file(small_fingerprint(path), record), "Small proof fingerprint differs: " + record["path"])
    return audit.read(path)


def pinned(path, sha):
    require(isinstance(sha, str) and audit.SHA.fullmatch(sha), "An explicit full metadata SHA256 is required")
    fp = small_fingerprint(path)
    require(fp["sha256"] == sha, "Wrong pinned metadata hash: " + str(path))
    return fp, audit.read(path)


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")


def require_final_admission(admission):
    fixed = {"schema_version": 2, "kind": "ns_exo_mesh_cache_admission", "passed": True,
             "scope": "topology_coordinates_labels_equivalence", "dm_name": "ns_exo_topology",
             "storage_version": "3.0.0", "distribution_name": None, "verification_policy": "streaming-exhaustive-v1"}
    require(all(key in admission and admission[key] == value for key, value in fixed.items()) and admission["passed"] is True,
            "A passed schema2 exhaustive admission, not generation, is required")
    verification = admission["verification"]
    require(verification.get("expected_reader_ranks") == RANKS and verification.get("reader_ranks") == RANKS and
            all(type(p) is int for p in verification["reader_ranks"]), "The final solver certificate must have exactly [128,256] actual readers")
    checks = "source_unchanged cache_unchanged physical_topology_coordinates_labels_equal expected_reader_ranks_complete producer_and_runtime_match raw_oracle_independent exhaustive_record_comparison geometry_passed".split()
    require(all(admission.get("checks", {}).get(key) is True for key in checks), "Incomplete final admission checks")


def declaration(path):
    fp, value = small_fingerprint(path), audit.read(path)
    policy = rc_policy.select(value)
    profile_name = "controlled" if policy is None else rc_policy.PROFILE_NAME
    require(value.get("schema_version") == (1 if policy is None else 2) and value.get("kind") == "ns_exo_prospective_experiment_plan" and
            value.get("status") in {"declared_not_submitted", "awaiting_production_consumer_and_actual_P_admission", "awaiting_actual_P_admission_and_main_capacity"},
            "Requires an active prospective declaration; held historical cohorts cannot be materialized")
    rows = value.get("planned_first_pass", [])
    design = {(p, m, phase) for p in RANKS for m in METHODS for phase in ("linear", "transient")}
    require(len(rows) == 12 and {(r["expected"]["ranks"], r["expected"]["method"], r["expected"]["phase"]) for r in rows} == design,
            "The final solver declaration must cover exactly the twelve P/method/phase combinations")
    root = Path(value["frozen_application"]["root"])
    require(root.is_absolute(), "Application root must be absolute")
    frozen = value["frozen_application"]
    if policy is not None:
        require(all(frozen.get(key) == expected for key, expected in policy["cohort"].items()), "Unreviewed RC frozen tuple")
        rc_declaration_qualifications(value)
    require(re.fullmatch(r"[0-9a-f]{40}", str(frozen.get("source_commit", ""))) is not None and
            all(audit.SHA.fullmatch(str(frozen.get(key, ""))) for key in
                ("numerical_source_sha256", "binary_sha256", "actual_libpetsc_sha256", "source_exodus_sha256", "build_receipt_sha256")),
            "The frozen declaration must contain complete source/binary/library/input identities")
    parents, cases, identifiers = set(), set(), set()
    for row in rows:
        exp, name, directory = row["expected"], row["id"], Path(row["directory"])
        match = ATTEMPT.fullmatch(name)
        require(match is not None and match[4] == "001" and match[1] == exp["phase"] and
                int(match[2]) == exp["ranks"] and match[3] == exp["method"], "First-pass identity differs from its declared labels")
        require(exp.get("profile") == profile_name and exp.get("role") == "formal" and exp.get("threads_per_rank") == 1,
                "Only the declared controlled formal one-thread solver cohort is in scope")
        require(directory.name == name and directory.is_absolute() and directory.parent.parent == root / "runs/ddconf",
                "Solver directories must retain the declared campaign and run names")
        require(name not in identifiers, "Duplicate first-pass identity")
        identifiers.add(name); parents.add(directory.parent); cases.add(exp["case"])
    require(len(parents) == len(cases) == 1, "One final case and campaign are required")
    runtime = value["runtime_design"]
    require(runtime.get("platform") == "szcs" and runtime.get("scaling_layouts") == ["128:1x128", "256:2x128"] and
            runtime.get("threads_per_rank") == 1 and runtime.get("UCX_TLS") == "tcp,sm,self", "Unexpected declared runtime design")
    return fp, value, root.resolve(), next(iter(parents)), next(iter(cases))


def rc_declaration_qualifications(value, resolver=None):
    policy = rc_policy.select(value)
    if policy is None:
        return []
    request = {"schema_version": 2, "policy_id": rc_policy.POLICY_ID, "cohort": policy["cohort"],
               "profile_name": rc_policy.PROFILE_NAME, "files": {"rc_qualification": value.get("rc_qualification")}}
    resolver = resolver or audit.Resolver()
    def pin(record, expected=None):
        require(audit.valid_fp(record) and record["bytes"] <= MAX_METADATA_BYTES and
                (expected is None or record["sha256"] == expected), "Fixed RC small proof descriptor differs")
        actual = small_fingerprint(resolver.locate(record["path"]))
        require(audit.same_file(actual, record), "Fixed RC small proof changed")
        return {key: record[key] for key in ("path", "bytes", "sha256")}
    _, proofs = rc_policy.qualifications(request, pin, lambda path: audit.read(resolver.locate(path)))
    return proofs


def rc_runtime_application(contract, review, root, cohort, build_fp, build):
    """Tie the RC contract to the actual APP, not only its unchanged libraries.

    The unchanged frozen SDK004 already enforces this when planning a probe.
    Reject crossed loader/source contracts during metadata materialization too,
    before any future allocation or large-input public preflight.
    """
    fixed = getattr(rc_policy, "CANDIDATE_LOADER_REVIEW", None)
    require(audit.valid_fp(fixed) and isinstance(fixed.get("path"), str) and Path(fixed["path"]).is_absolute(),
            "RC runtime loader review is not source-registered")
    require(contract.get("loader_review") == fixed, "RC runtime contract uses another loader review")
    require(proof(fixed) == review and review.get("kind") == "ns_exo_szcs_fixed_neon_profile_review" and
            review.get("passed") is True, "RC runtime review does not match its actual fixed original")
    root = Path(root).resolve()
    app = review.get("reviewed_app", {})
    require(app.get("path") == str(root) and app.get("source_commit") == cohort["source_commit"],
            "RC loader review belongs to another APP/source")
    require(build_fp.get("path") == str(root / "build/ddconf-build.json") and
            build_fp.get("sha256") == cohort["build_receipt_sha256"] and
            app.get("build_receipt", {}).get("path") == build_fp["path"] and
            audit.same_file(app.get("build_receipt"), build_fp), "RC loader review belongs to another build receipt")
    require(build.get("passed") is True and build.get("source", {}).get("commit") == cohort["source_commit"] and
            build.get("source_files", {}).get("sha256") == cohort["numerical_source_sha256"], "RC runtime application build/source differs")
    binary = app.get("binary", {})
    binary_path = Path(binary.get("path", ""))
    if not binary_path.is_absolute():
        binary_path = root / binary_path
    require(binary_path == root / "ns_fem" and audit.same_file(binary, build.get("executable")) and
            binary.get("sha256") == cohort["binary_sha256"], "RC loader review belongs to another binary")
    require(audit.same_file(app.get("libpetsc"), build.get("dependencies", {}).get("actual_libpetsc")) and
            app.get("libpetsc", {}).get("sha256") == cohort["actual_libpetsc_sha256"], "RC loader review PETSc differs")
    require(hardware.identity(review.get("profile"), contract.get("profile")) and contract.get("profile", {}).get("sha256") == REVIEWED_PROFILE,
            "RC loader review/profile changed")
    actual = {}
    sources = contract.get("probe_source_fingerprints", {})
    for name in sorted(hardware.APP_SOURCE_NAMES):
        path = root / name.removeprefix("app/")
        ref = sources.get(name)
        require(path.resolve() == path and not path.is_symlink() and audit.valid_fp(ref) and ref.get("path") == str(path) and
                ref.get("resolved_path", ref["path"]) == str(path.resolve()), "RC runtime contract app source belongs to another APP: " + name)
        current = small_fingerprint(path)
        require(audit.same_file(ref, current), "RC runtime contract actual app source differs: " + name)
        actual[name] = current
    return {"scope": "current RC APP/build/binary and source-path metadata binding; not actual runtime or performance qualification",
            "loader_review": fixed, "build": build_fp, "actual_app_source_fingerprints": actual,
            "payloads_rehashed": False, "new_MPI": 0}


def final_metadata(args, declared, root, case_name):
    manifest_path = entry.in_root(root, args.manifest)
    manifest_fp, manifest = pinned(manifest_path, args.manifest_sha256)
    provenance_path = manifest_path.with_suffix(manifest_path.suffix + ".provenance.json")
    provenance_fp, provenance = small_fingerprint(provenance_path), audit.read(provenance_path)
    require(provenance.get("schema_version") == 1 and provenance.get("kind") == "ns_exo_admitted_case_manifest" and
            provenance.get("passed") is True and provenance.get("new_case") == case_name and
            provenance.get("original_case") == args.base_case and provenance.get("unchanged_profiles_and_methods") is True,
            "A passed actual cache_case.py manifest provenance is required")
    base_path = entry.in_root(root, args.base_manifest)
    base_fp, base = small_fingerprint(base_path), audit.read(base_path)
    if rc_policy.select(declared) is not None:
        rc_policy.validate_profile(base, {"schema_version": 2, "policy_id": rc_policy.POLICY_ID})
    require(audit.same_file(base_fp, provenance.get("base_manifest")), "Base manifest provenance changed")
    require(manifest.get("schema_version") == 1 and manifest.get("profiles") == base.get("profiles") and
            manifest.get("methods") == base.get("methods") and METHODS.issubset(manifest["methods"]),
            "Profiles and method policies must remain the original declared ones")
    original, case = base["cases"][args.base_case], manifest["cases"][case_name]
    require(original.get("mesh_format", "exodus") == "exodus" and case.get("mesh_format") == "petsc_hdf5" and
            case.get("mesh_name") == "ns_exo_topology" and case.get("bc_source_mesh") == original["mesh"], "Wrong dual-input case mapping")
    restored = {key: value for key, value in case.items() if key not in {"mesh_format", "mesh_name", "bc_source_mesh", "mesh_cache_admission"}}
    restored["mesh"] = original["mesh"]
    require(restored == original and manifest["cases"].get(args.base_case) == original, "Cache mapping changed original case physics or coarse inputs")
    admission_path = entry.in_root(root, case["mesh_cache_admission"])
    admission_fp, admission = pinned(admission_path, args.admission_sha256)
    require(audit.same_file(provenance.get("admission"), admission_fp) and provenance.get("reader_ranks") == RANKS,
            "Manifest provenance is not tied to the final [128,256] certificate")
    require_final_admission(admission)
    verification = admission["verification"]
    # Guard byte budgets before invoking the reusable metadata-only validator.
    refs = [verification.get(k) for k in ("raw_oracle", "prewrite", "comparison", "generation_receipt")]
    refs += verification.get("reader_streams", []) + verification.get("proof_files", [])
    for record in refs:
        proof(record)
    entry.check_stream_cache_verification(root, admission)
    closure = entry.stream_cache_proof_inputs(root, admission)
    recorded = provenance.get("proof_inputs", [])
    require({(x["path"], x["sha256"], x["bytes"]) for x in closure} ==
            {(x["path"], x["sha256"], x["bytes"]) for x in recorded}, "Manifest provenance lost or changed streaming proof metadata")
    frozen = declared["frozen_application"]
    require(audit.valid_fp(admission.get("cache")) and audit.valid_fp(admission.get("source_exodus")) and
            admission["source_exodus"]["sha256"] == frozen["source_exodus_sha256"], "Admitted source identity differs from the declaration")
    for key, case_key in (("cache", "mesh"), ("source_exodus", "bc_source_mesh")):
        path = entry.in_root(root, case[case_key])
        captured = [x for x in provenance["inputs"] if entry.in_root(root, x["path"]) == path]
        require(len(captured) == 1 and audit.same_file(captured[0], admission[key]) and path.stat().st_size == admission[key]["bytes"],
                "Mapped payload size/captured identity differs; this helper does not rehash payloads")
    producer = admission["producer"]
    tool_build = proof(producer["build_receipt"])
    require(re.fullmatch(r"[0-9a-f]{40}", str(producer.get("source_commit", ""))) is not None and
            audit.SHA.fullmatch(str(producer.get("probe_binary_sha256", ""))) and
            audit.valid_fp(producer.get("actual_libpetsc")) and producer["actual_libpetsc"].get("source") == "ldd" and
            tool_build.get("schema_version") == 1 and tool_build.get("passed") is True and tool_build.get("kind") == "ns_exo_mesh_cache_build" and
            tool_build.get("source", {}).get("commit") == producer.get("source_commit") and
            tool_build.get("binary", {}).get("sha256") == producer.get("probe_binary_sha256") and
            audit.same_file(tool_build.get("dependencies", {}).get("actual_libpetsc"), producer.get("actual_libpetsc")) and
            producer["actual_libpetsc"]["sha256"] == frozen["actual_libpetsc_sha256"], "Cache producer/build/actual PETSc metadata differs")
    readers = []
    layouts = dict(audit.scaling_layout(x) for x in declared["runtime_design"]["scaling_layouts"])
    for ref in verification["reader_streams"]:
        group = proof(ref)
        launch_ref = group["execution"]["launch_evidence"]
        launch = proof(launch_ref)
        runtime = audit.runtime_identity(launch)
        p = ref["ranks"]
        require(launch.get("passed") is True and launch.get("status") == "passed" and runtime.get("status") == "known" and
                runtime.get("actual_ranks") == p and runtime.get("ranks_per_host_shape") == layouts[p] and
                all(row["transport_environment"]["values"].get("UCX_TLS") == declared["runtime_design"]["UCX_TLS"] for row in launch["rank_records"]),
                "Actual final reader rank/transport/layout metadata differs from the declared design")
        readers.append({"ranks": p, "stream": ref, "launch": launch_ref, "runtime": runtime})
    build_path = root / "build/ddconf-build.json"
    build_fp, built = small_fingerprint(build_path), audit.read(build_path)
    inventory = built.get("source_files", {})
    require(built.get("schema_version") == 1 and built.get("passed") is True and built.get("status") == "passed" and
            built.get("source", {}).get("clean") is True and built.get("source") == built.get("source_after") and
            built["source"]["commit"] == frozen["source_commit"] and inventory.get("files") and
            audit.signature(inventory["files"]) == inventory.get("sha256") == frozen["numerical_source_sha256"] and
            inventory == built.get("source_files_after") and built.get("executable", {}).get("sha256") == frozen["binary_sha256"] and
            built.get("dependencies", {}).get("actual_libpetsc", {}).get("sha256") == frozen["actual_libpetsc_sha256"] and
            build_fp["sha256"] == frozen["build_receipt_sha256"], "Passed application build metadata differs from the frozen declaration")
    inputs = {"manifest": manifest_fp, "manifest_provenance": provenance_fp, "admission": admission_fp, "base_manifest": base_fp, "build": build_fp}
    cohort = {key: frozen[key] for key in ("source_commit", "numerical_source_sha256", "binary_sha256", "actual_libpetsc_sha256")}
    cohort.update(mesh_format="petsc_hdf5", final_admission_sha256=admission_fp["sha256"], manifest_sha256=manifest_fp["sha256"], build_receipt_sha256=build_fp["sha256"])
    return cohort, inputs, readers


def create_plan(args):
    declared_fp, declared, root, run_root, case = declaration(args.declaration)
    policy = rc_policy.select(declared)
    profile_name = "controlled" if policy is None else rc_policy.PROFILE_NAME
    cohort, inputs, readers = final_metadata(args, declared, root, case)
    runtime_fp, runtime = pinned(args.runtime_contract, args.runtime_contract_sha256)
    _, review = hardware.validate_contract(runtime, hardware.Evidence(audit, audit.Resolver()))
    rc_runtime = None
    if policy is not None:
        rc_runtime = rc_runtime_application(runtime, review, root, cohort, inputs["build"], proof(inputs["build"]))
    require(runtime["UCX_TLS"] == declared["runtime_design"]["UCX_TLS"], "Runtime contract differs from the prospective transport design")
    require(runtime["profile"]["sha256"] == REVIEWED_PROFILE, "This final corrected-metric matrix requires the reviewed fixed NEON profile bytes")
    require(declared["runtime_design"].get("fixed_NEON_profile_sha256", REVIEWED_PROFILE) == REVIEWED_PROFILE,
            "The declaration changed its reviewed runtime profile")
    # This helper binds actual small metadata only. It cannot pre-accept a
    # future per-job probe, solver result, capacity gate or native allocation.
    inputs["runtime_contract"] = runtime_fp
    runs = [{"id": row["id"], "directory": row["directory"], "expected": copy.deepcopy(row["expected"]), "plan_origin": "declared_first_pass"}
            for row in declared["planned_first_pass"]]
    known = {row["id"] for row in runs}
    def add(name, origin):
        match = ATTEMPT.fullmatch(name)
        require(match is not None and int(match[4]) >= 1, "Malformed solver attempt name")
        if name in known:
            return
        phase, p, method, _ = match.groups()
        runs.append({"id": name, "directory": str(run_root / name), "expected": {"case": case, "method": method, "phase": phase,
                     "profile": profile_name, "role": "formal", "ranks": int(p), "threads_per_rank": 1}, "plan_origin": origin})
        known.add(name)
    allowed = declared["timing_repeat_rule"]["additional_repeat_ids"]
    for repeat in args.linear_repeats:
        require(repeat in allowed, "Repeat is not part of the preserved prospective rule")
        for p in RANKS:
            for method in sorted(METHODS):
                add("linear-p%d-%s-%s" % (p, method, repeat), "predeclared_linear_repeat")
    discovered = []
    if run_root.is_dir():
        for path in sorted(run_root.iterdir()):
            if not path.is_dir():
                continue
            if ATTEMPT.fullmatch(path.name):
                add(path.name, "discovered_attempt_retained_without_acceptance_filter")
                discovered.append(path.name)
            else:
                require(not (path / "run.json").is_file(), "Unclassified public run directory; supply an explicit separately reviewed plan: " + str(path))
    inputs["declaration"] = declared_fp
    rc_proofs = []
    if policy is not None:
        rc_proofs = rc_declaration_qualifications(declared)
    for row in runs:
        row["runtime_evidence"] = {"execution_path": str(run_root / "runtime-evidence" / row["id"] / "runtime-execution.json"),
                                   "status": "not_observed_by_materializer"}
    require(all(audit.same_file(fp, small_fingerprint(fp["path"])) for fp in inputs.values()), "Plan input metadata changed during materialization")
    result = {"schema_version": 1, "kind": "ns_exo_large_run_audit_plan", "expected_cohort": cohort,
            "scaling_layouts": declared["runtime_design"]["scaling_layouts"], "require_transfer_diagnostics": True,
            "runtime_contract": runtime, "runs": runs,
            "materialization": {"schema_version": 1, "kind": "ns_exo_final_solver_audit_materialization", "passed": True,
                "scope": "declared solver plan plus small metadata/proof identities; no payload revalidation or PDE execution",
                "inputs": inputs, "actual_final_reader_ranks": RANKS, "readers": readers, "discovered_attempt_directories": discovered,
                "actual_future_runtime_evidence_observed": False, "solver_executions_accepted_by_materializer": 0,
                "generator": small_fingerprint(Path(__file__)), "new_solver_executions": 0,
                "limitations": ["Original cache/source payload bytes and current executable are not rehashed by this helper; each public run and independent audit must verify their full captured closure.",
                                "Missing/failed attempts remain in the matrix; producing a plan proves no execution or completion.",
                                "Early mesh capacity and its [128] admission belong to a separate plan, never these twelve solver rows."]}}
    if policy is not None:
        result["policy_id"] = rc_policy.POLICY_ID
        result["materialization"]["rc_policy_source"] = small_fingerprint(rc_policy.__file__)
        result["materialization"]["rc_qualification_proofs"] = rc_proofs
        result["materialization"]["rc_runtime_application"] = rc_runtime
    return result


def gate_transient(args):
    plan = audit.read(args.plan)
    material = plan.get("materialization", {})
    require(material.get("kind") == "ns_exo_final_solver_audit_materialization" and material.get("passed") is True and
            material.get("actual_final_reader_ranks") == RANKS, "Use a materialized final solver plan")
    resolver = audit.Resolver(args.archive_index)
    metadata = {key: proof(record, resolver) for key, record in material["inputs"].items()}
    policy = rc_policy.select(metadata["declaration"])
    profile_name = "controlled" if policy is None else rc_policy.PROFILE_NAME
    require(plan.get("policy_id") == (None if policy is None else rc_policy.POLICY_ID), "Plan/declaration policy differs")
    if policy is not None:
        # Recheck the pinned originals in this read-only, small metadata gate.
        # No missing row or old qualified source is promoted by a new profile.
        expected_proofs = rc_declaration_qualifications(metadata["declaration"], resolver)
        require(material.get("rc_qualification_proofs") == expected_proofs, "RC qualification closure differs")
        for record in expected_proofs:
            require(audit.same_file(record, small_fingerprint(resolver.locate(record["path"]))), "RC original proof changed")
        require(audit.same_file(material.get("rc_policy_source"), small_fingerprint(rc_policy.__file__)),
                "RC policy source changed")
    cohort = plan["expected_cohort"]
    require_final_admission(metadata["admission"])
    frozen = metadata["declaration"]["frozen_application"]
    for key in ("source_commit", "numerical_source_sha256", "binary_sha256", "actual_libpetsc_sha256"):
        require(cohort.get(key) == frozen[key], "Plan cohort no longer matches its frozen declaration: " + key)
    require(cohort.get("mesh_format") == "petsc_hdf5", "Final solver scope requires admitted HDF5")
    require(plan.get("runtime_contract") == metadata["runtime_contract"] and plan["runtime_contract"]["mode"] == "require_performance",
            "The formal transient prerequisite requires the same explicitly strict runtime contract")
    for key, label in (("manifest_sha256", "manifest"), ("final_admission_sha256", "admission"), ("build_receipt_sha256", "build")):
        require(cohort.get(key) == material["inputs"][label]["sha256"], "Plan cohort is no longer bound to its actual metadata")
    entries = {row["id"]: row for row in plan["runs"]}
    linear, transient = entries[args.linear_id], entries[args.transient_id]
    left, right = linear["expected"], transient["expected"]
    require(left["phase"] == "linear" and right["phase"] == "transient" and
            {k: v for k, v in left.items() if k != "phase"} == {k: v for k, v in right.items() if k != "phase"},
            "The prerequisite must be the same P/method/case/profile/role/thread cohort")
    declared_cases = {row["expected"]["case"] for row in metadata["declaration"]["planned_first_pass"]}
    require(left["case"] in declared_cases and left["profile"] == profile_name and left["role"] == "formal" and
            left["ranks"] in RANKS and left["method"] in METHODS and left.get("threads_per_rank") == 1,
            "The requested prerequisite is outside the preserved final solver declaration")
    report = batch.audit_plan(args.plan, args.archive_index)
    observed = next(row for row in report["runs"] if row["plan_id"] == args.linear_id)
    accepted = (observed.get("passed") is True and observed.get("independent_run_acceptance") is True and
                observed.get("execution_contract", {}).get("passed") is True and observed.get("phase") == "linear" and
                observed.get("levels", {}).get("linear_passed") is True and len(observed.get("linear_checks", [])) == 1 and
                all(row.get("passed") is True for row in observed["linear_checks"]) and
                observed.get("runtime_contract", {}).get("performance_qualified") is True)
    batch_path = args.output.with_name(args.output.stem + "-batch-snapshot.json")
    save(batch_path, report)
    return {"schema_version": 1, "kind": "ns_exo_transient_linear_precondition", "passed": accepted,
            "observed_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "scope": "read-only strict actual linear prerequisite; no transient execution or capacity acceptance inferred",
            "plan": small_fingerprint(args.plan), "expected_cohort": cohort, "linear_plan_id": args.linear_id, "transient_plan_id": args.transient_id,
            "linear": observed, "batch_snapshot": small_fingerprint(batch_path),
            "future_or_failed_other_rows_retained": True, "unexecuted_transient_blocks_this_prerequisite": False,
            "limitations": ["A passed linear prerequisite does not prove transient convergence, mesh capacity or resource availability.",
                            "The complete batch may still fail because pending/failed rows are preserved; a failed elapsed time never becomes a speedup denominator."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("create", help="Materialize the final twelve solver rows from actual metadata")
    create.add_argument("--declaration", type=Path, default=HERE.parent / "plans/large-stabmetric-v1-first-pass.json")
    create.add_argument("--manifest", type=Path, required=True)
    create.add_argument("--manifest-sha256", required=True)
    create.add_argument("--admission-sha256", required=True)
    create.add_argument("--runtime-contract", type=Path, required=True)
    create.add_argument("--runtime-contract-sha256", required=True)
    create.add_argument("--base-manifest", default="experiments/ddconf/manifest-large-v4.json")
    create.add_argument("--base-case", default="fine1-red1")
    create.add_argument("--linear-repeats", nargs="*", default=[], help="Optionally predeclare 002/003, including still-missing rows")
    gate = sub.add_parser("gate-transient", help="Independently audit one exact linear prerequisite; no submission")
    gate.add_argument("--plan", type=Path, required=True)
    gate.add_argument("--linear-id", required=True)
    gate.add_argument("--transient-id", required=True)
    gate.add_argument("--archive-index", type=Path, action="append", default=[])
    for command in (create, gate):
        command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        require(not args.output.exists(), "Use a new output; prior plans/gates must never be overwritten")
        if args.action == "gate-transient":
            require(not args.output.with_name(args.output.stem + "-batch-snapshot.json").exists(), "Prior batch snapshot must not be overwritten")
        result = create_plan(args) if args.action == "create" else gate_transient(args)
        save(args.output, result)
        passed = result.get("passed", True)
        print(json.dumps({"output": str(args.output.resolve()), "passed": passed, "planned_runs": len(result.get("runs", [])), "new_solver_executions": 0}))
        return 0 if passed else 1
    except (entry.Invalid, OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, argparse.ArgumentTypeError) as error:
        print("large-final-audit-plan: " + type(error).__name__ + ": " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
