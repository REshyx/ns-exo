#!/usr/bin/env python3
"""Small production WK/FEM graph-allocation pair; never submit a native job.

The candidate is a closed source tuple. A missing actual build tuple is a
hard refusal, not a generic caller-supplied qualification channel.
"""
import argparse
import copy
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

# The ef3 source and its held harness remain at their original commits. This
# registered-handler version has no runnable admission until actual closed
# generic 1/2/4 results and a clean, integrated FEM build have been reviewed.
SOURCE = "9d1c360ad75324da1ac157012a55f5d5de7ab115"
SOURCE_FILES = {
    "src/fem/ns_exo_overlap_test.cxx": "c99cb8dcf0787e2e154c5b6755e1652735b0eb0fab788744dbed99050b2847fc",
    "src/fem/centerline_pc.cxx": "3f7d8845559d8f942ac4d9f4357c18129b2f6f055e53e11da162052c85e263a8",
    "src/fem/centerline_pc.hxx": "cf6210cde294e825abebac66b34114ad345c345e365a29c0568f9f23425852c7",
    "src/fem/wk_rc_graph_preallocation.hxx": "eda03ce68c19a5a345bcce210d9d20f29dedd0fd1299634ef708bb7d670f197d",
    "src/fem/fine_pattern_pc.hxx": "602e136c4731675760992ff780eed8d05ce2ee2f9c0bff3b4227f9c18f8eb50c",
}
ACTUAL_BUILD = {
    "numerical_source_sha256": "183999c89bb0135435937ab1f4de83db1acdb5a5e6732aa448e5dfe2b683ad70",
    "binary_sha256": "21498cfc3c8f7166749f20d435e4c6c8385ec975671acce761140fef8ccdbf83",
    "build_receipt_sha256": "231a00aa8e4fdf8a637cc7094743f35466427d8d2b740d0d8717b4aef1500797",
}
REGISTERED_GENERIC_ADMISSION = {
    "bytes": 2383,
    "sha256": "8b73194c175934c7b3f0aeb8cd10186352a0cada4751a297035840da815ffaba",
}
PETSC = "48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502"
PROFILE = "a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948"
LOADER = "d172aac1013d8ef78f77c43dee2442478cfc21adc895c35d1679b79e8db1444d"
ENGINE = "ddab85408a7e7347580071e6b2475cba477c3b2d5ed4d59993c8c2c36c58a2fd"
SOURCE_MESH = "53db875f354bdc01ffe1258b5ac4452e421d26d119289ff862aa89df0ac702e5"
C6_GATE = "fba3eff5b6c40b7f32126af18036e59c8bffe7ebbf852e8d57c03045aea15245"
LIMITS = dict(solver_child_seconds=300, public_wrapper_seconds=420,
              comparison_seconds=180, controller_seconds=1200,
              native_seconds=1800, preparation_seconds=600)
MODES = ("off", "on")
PAIR_PROFILES = {"off": "controlled_rc_graph_off", "on": "controlled_rc_graph"}


def require(value, message):
    if not value:
        raise ValueError(message)


def read(path, limit=4 * 1024**2):
    raw = Path(path).read_bytes()
    require(len(raw) <= limit, "Bounded metadata exceeded")
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, "Duplicate JSON key")
            result[key] = value
        return result
    def invalid(value):
        raise ValueError("Nonfinite JSON: " + value)
    def real(value):
        number = float(value)
        require(math.isfinite(number), "Nonfinite JSON number")
        return number
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid, parse_float=real)


def fp(path, limit=256 * 1024**2):
    path = Path(path)
    before = path.stat()
    require(path.is_file() and before.st_size <= limit, "Bounded file exceeded: " + str(path))
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024**2), b""):
            digest.update(block)
    after = path.stat()
    require((before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_ino, after.st_size, after.st_mtime_ns), "File changed during fingerprint")
    return dict(path=str(path.resolve()), bytes=after.st_size, sha256=digest.hexdigest())


def same(left, right):
    return all(left.get(key) == right.get(key) for key in ("bytes", "sha256"))


def pin(record):
    require(isinstance(record, dict) and isinstance(record.get("path"), str) and
            Path(record["path"]).is_absolute(), "Absolute fingerprint required")
    actual = fp(record["path"])
    require(same(actual, record), "Fingerprint changed: " + record["path"])
    return actual


def save(path, value):
    with Path(path).open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def candidate_tuple():
    require(isinstance(SOURCE, str) and re.fullmatch("[0-9a-f]{40}", SOURCE) and
            isinstance(SOURCE_FILES, dict) and set(SOURCE_FILES) == {
                "src/fem/ns_exo_overlap_test.cxx", "src/fem/centerline_pc.cxx", "src/fem/centerline_pc.hxx",
                "src/fem/wk_rc_graph_preallocation.hxx", "src/fem/fine_pattern_pc.hxx"} and
            all(re.fullmatch("[0-9a-f]{64}", str(value)) for value in SOURCE_FILES.values()),
            "Registered candidate source has not been frozen and reviewed")
    require(isinstance(ACTUAL_BUILD, dict) and
            set(ACTUAL_BUILD) == {"numerical_source_sha256", "binary_sha256", "build_receipt_sha256"} and
            all(re.fullmatch("[0-9a-f]{64}", str(value)) for value in ACTUAL_BUILD.values()),
            "Candidate actual clean build tuple is not registered; no qualified preparation can be created")
    return dict(ACTUAL_BUILD, source_commit=SOURCE, actual_libpetsc_sha256=PETSC)


def generic_admission(path):
    require(isinstance(REGISTERED_GENERIC_ADMISSION, dict) and
            set(REGISTERED_GENERIC_ADMISSION) == {"bytes", "sha256"} and
            type(REGISTERED_GENERIC_ADMISSION["bytes"]) is int and REGISTERED_GENERIC_ADMISSION["bytes"] > 0 and
            re.fullmatch("[0-9a-f]{64}", str(REGISTERED_GENERIC_ADMISSION["sha256"])),
            "No actual ROOT-reviewed registered generic 1/2/4 admission is registered; preparation is held")
    record = fp(path)
    require(same(record, REGISTERED_GENERIC_ADMISSION), "The exact registered generic admission is required")
    gate = read(path)
    require(gate.get("kind") == "ns_exo_rc_registered_generic_admission" and gate.get("passed") is True and
            gate.get("executed_ranks") == [1, 2, 4] and gate.get("native_passed") is True and
            gate.get("actual_libpetsc_sha256") == PETSC and gate.get("platform_profile_sha256") == PROFILE and
            gate.get("pde_qualified") is False and gate.get("performance_qualified") is False,
            "Registered generic admission has the wrong actual scope or dependency closure")
    for name in ("src/fem/wk_rc_graph_preallocation.hxx", "src/fem/fine_pattern_pc.hxx"):
        require(gate["candidate_headers"][name]["sha256"] == SOURCE_FILES[name], "Generic driver did not test this candidate header")
        pin(gate["candidate_headers"][name])
    for key in ("driver_build", "source_index", "original_native_terminal", "root_independent_audit"):
        pin(gate[key])
    return record, gate


def finite(value):
    number = float(value)
    require(math.isfinite(number), "Nonfinite diagnostic number")
    return number


def complete_stored_graph(reference, actual):
    """Keep every stored column, including zero entries, in physical DOF order."""
    require(set(reference) == set(actual), "Stored CSR physical row set differs")
    for row in reference:
        require(set(reference[row]) == set(actual[row]), "Stored CSR column graph differs, including explicit-zero positions")
    return {"passed": True, "rows": len(reference),
            "stored_entries": sum(len(row) for row in reference.values()),
            "explicit_zero_entries_reference": sum(value == 0 for row in reference.values() for value in row.values()),
            "scope": "All stored physical row/column keys; not merely union-with-missing-as-zero numerical equivalence"}


def diagnostics(text, mode):
    require(mode in MODES, "Unknown pair mode")
    records = []
    for line in text.splitlines():
        if not line.startswith(("BENCH ijac_", "BENCH rc_graph_")):
            continue
        tokens = line.split()
        values = {}
        for token in tokens[2:]:
            require("=" in token, "Malformed production diagnostic record")
            key, value = token.split("=", 1)
            require(key not in values, "Duplicate production diagnostic field")
            values[key] = value
        records.append((tokens[1], values))
    expected = [("ijac_callback", "begin", None)]
    for stage in ("wk_update", "fem"):
        expected += [("ijac_stage", "begin", stage), ("ijac_stage", "end", stage)]
    expected += [("ijac_matrix", None, "after_fem")]
    if mode == "on":
        expected += [("rc_graph_solver_notification", None, None), ("rc_graph_pattern_change", None, None),
                     ("rc_graph_preallocation", None, None), ("ijac_matrix", None, "after_rc_graph_preallocation")]
    for stage in ("rc_insert", "rc_assembly"):
        expected += [("ijac_stage", "begin", stage), ("ijac_stage", "end", stage)]
    expected += [("ijac_matrix", None, "after_rc_assembly"), ("ijac_callback", "end", None), ("ijac_coverage", "limit_reached", None)]
    require([(kind, row.get("event"), row.get("stage")) for kind, row in records] == expected,
            "Production callback/stage/graph boundaries do not match the reviewed source")
    for kind, row in records:
        if not kind.startswith("rc_graph_"):
            require(row.get("diagnostic") == "1", "Production stage is not the bounded diagnostic")
        if kind in {"ijac_callback", "ijac_stage", "ijac_matrix"} or kind.startswith("rc_graph_"):
            require(row.get("callback") == "1", "Extra or mismatched production callback")
        if kind == "ijac_callback":
            require(row.get("callback_limit") == "1", "Changed diagnostic cap")
        elif kind == "ijac_stage":
            matrix = "none" if row["stage"] == "wk_update" else "Jac_JacP" if row["stage"] == "fem" else "JacP"
            require(row.get("matrix") == matrix, "Production stage matrix role differs")
            if row["event"] == "end":
                require(0 <= finite(row["elapsed_min_s"]) <= finite(row["elapsed_max_s"]), "Bad stage elapsed bounds")
                require(row.get("scope") == "local_work_excludes_end_reductions", "Unknown stage timing scope")
            else:
                require(row.get("clock") == "rank_local_no_entry_barrier", "Unknown stage clock")
        elif kind == "ijac_matrix":
            require(row.get("matrix") == "JacP" and row.get("mat_type_rank0") == "mpiaij" and
                    row.get("assembled_all") == row.get("getinfo_supported_all") == "1" and
                    row.get("info_status") == "measured" and row.get("scope") == "assembled_cumulative", "Unassembled or unsupported matrix observer")
            require(not any("memory" in key or "rss" in key for key in row), "MatInfo is not RSS")
            for name in ("mallocs", "nz_used", "nz_allocated"):
                low, high, total = (finite(row[name + "_" + suffix]) for suffix in ("min", "max", "sum"))
                require(0 <= low <= high <= total, "Invalid cumulative matrix summary")
        elif kind == "rc_graph_pattern_change":
            require(row.get("matrix") == "JacP" and row.get("handler") == "ns_exo_outer_inner_post_galerkin_v1" and
                    all(row.get(key) == "1" for key in ("preflight", "commit", "singleis_setter_called", "state_order_is_not_qualification")),
                    "Missing actual registered-handler completion; counter ordering is not qualification")
        elif kind == "rc_graph_solver_notification":
            require(row.get("matrix") == "JacP" and row.get("scope") == "rank_local_known_registry" and row.get("outer_seen") == "1",
                    "Unknown production solver notification scope or outer registry")
            # This one cold frozen RAS matrix is assembled before KSPSetOperators.
            # Its preexisting outer PC must not be reset for an unrelated Mat.
            fields = ("outer_matched", "outer_invalidated", "outer_asm_domains", "inner_post_seen", "inner_post_matched",
                      "inner_post_invalidated", "inner_post_asm_domains", "galerkin_product_matched", "galerkin_product_dropped",
                      "galerkin_rebuild_pending", "coarse_ksp_preserved", "coarse_vectors_preserved", "physical_coarse_retained")
            require(all(row.get(key) == "0" for key in fields), "Cold frozen RAS must not invalidate an unrelated or invented coarse consumer")
        elif kind == "rc_graph_preallocation":
            require(row.get("enabled") == "1" and row.get("matrix") == "JacP" and
                    row.get("policy") == "controlled_real_cpu_aij_actual_graph_each_callback" and
                    row.get("union_performed") == "1" and int(row["added_unique_entries"]) > 0 and int(row["owned_row_visits"]) > 0,
                    "This positive fixture must actually exercise a nonempty WK graph union")
            require(row.get("malloc_counter_scope") == "new_storage_after_header_replacement" and
                    row.get("hwm_scope") == "since_process_start_at_ensure_end" and row.get("hwm_available_all") == "1",
                    "Unknown graph/counter/HWM scope")
            require(0 <= finite(row["elapsed_min_s"]) <= finite(row["elapsed_max_s"]), "Bad graph elapsed bounds")
            low, high, total = (int(row[key]) for key in ("min_rank_hwm_bytes", "max_rank_hwm_bytes", "sum_rank_hwm_bytes"))
            require(0 < low <= high and 4 * low <= total <= 4 * high, "Invalid P4 HWM summary")
        elif kind == "ijac_coverage":
            require(row.get("traced_callbacks") == "1", "Diagnostic coverage cap not closed")
    matrices = {row["stage"]: row for kind, row in records if kind == "ijac_matrix"}
    if mode == "on":
        graph = next(row for kind, row in records if kind == "rc_graph_preallocation")
        used = lambda stage: finite(matrices[stage]["nz_used_sum"])
        require(used("after_rc_graph_preallocation") - used("after_fem") == int(graph["added_unique_entries"]),
                "Reported graph union differs from the complete assembled stored-entry increment")
        require(used("after_rc_graph_preallocation") == used("after_rc_assembly"),
                "RC insertion added graph locations missing from the preallocation")
    return {"passed": True, "mode": mode, "records": records,
            "scope": "Named production WK union and explicit cold-frozen notifications; generic warm factorization is a separate prerequisite, not measured by this log"}


def application(project):
    project = Path(project).resolve()
    expected = candidate_tuple()
    sys.path.insert(0, str(project / "experiments/ddconf"))
    sys.path.insert(0, str(project / "experiments/ddconf/numerics"))
    entry = load_module("wk_production_public", project / "experiments/ddconf/run.py")
    state = entry.git_state(project)
    require(state["clean"] is True and state["commit"] == SOURCE, "Wrong or dirty candidate APP")
    for name, sha in SOURCE_FILES.items():
        require(fp(project / name)["sha256"] == sha, "Candidate FEM/header source differs")
    built = read(project / "build/ddconf-build.json")
    require(built.get("passed") is True and built["source"]["commit"] == SOURCE and
            fp(project / "build/ddconf-build.json")["sha256"] == expected["build_receipt_sha256"] and
            built["source_files"]["sha256"] == built["source_files_after"]["sha256"] == expected["numerical_source_sha256"] and
            fp(project / "ns_fem")["sha256"] == built["executable"]["sha256"] == expected["binary_sha256"], "Actual candidate build tuple differs")
    require(pin(built["dependencies"]["actual_libpetsc"])["sha256"] == PETSC, "Candidate actual PETSc differs")
    for row in built["source_files"]["files"]:
        require(fp(project / row["path"])["sha256"] == row["sha256"], "Built numerical source changed")
    return entry, state, built


def field_fingerprints(value):
    found = []
    if isinstance(value, dict):
        if isinstance(value.get("path"), str) and type(value.get("bytes")) is int and isinstance(value.get("sha256"), str):
            found.append(value)
        for child in value.values():
            found += field_fingerprints(child)
    elif isinstance(value, list):
        for child in value:
            found += field_fingerprints(child)
    return found


def prepare(args):
    started = time.monotonic()
    def remaining():
        seconds = int(LIMITS["preparation_seconds"] - (time.monotonic() - started)) - 10
        require(seconds > 0, "Whole production preparation deadline exhausted")
        return seconds
    root = args.project.resolve()
    generic_record, _ = generic_admission(args.generic_gate)
    entry, state, built = application(root)
    output = args.output.resolve()
    require(output.is_relative_to(root / "runs") and not output.exists(), "Use a fresh control directory inside candidate runs")
    require(fp(args.engine_template)["sha256"] == ENGINE and fp(args.profile)["sha256"] == PROFILE and
            fp(args.loader_review)["sha256"] == LOADER and fp(args.c6_gate)["sha256"] == C6_GATE,
            "Frozen execution engine/profile/C6 input proof differs")
    c6 = read(args.c6_gate)
    require(c6.get("passed") is True and c6["indexed"]["source_exodus"]["sha256"] == SOURCE_MESH, "C6 geometry proof differs")
    _, manifest = entry.load_manifest(root, str(args.manifest))
    _, base = entry.load_manifest(root, "experiments/ddconf/manifest.json")
    case = manifest["cases"][args.case]
    expected = copy.deepcopy(base)
    projected = dict(base["cases"]["y30"])
    for key in ("mesh", "mesh_format", "mesh_name", "bc_source_mesh", "mesh_cache_admission"):
        projected[key] = case[key]
    expected["cases"][args.case] = projected
    expected["title"] = base.get("title", "ns-exo experiment") + " / admitted cache"
    require(manifest == expected and case["mesh_format"] == "petsc_hdf5" and case["mesh_name"] == "ns_exo_topology", "Manifest changed original physics/cases/profiles")
    require(fp(root / case["bc_source_mesh"])["sha256"] == SOURCE_MESH and
            fp(root / case["mesh_cache_admission"])["sha256"] == c6["indexed"]["admission"]["sha256"], "C6 source/admission bytes changed")
    admission = read(root / case["mesh_cache_admission"])
    require(fp(root / case["mesh"])["sha256"] == admission["cache"]["sha256"] and 4 in admission["verification"]["reader_ranks"], "Same-byte C6 cache/P4 reader proof required")
    require(re.fullmatch("[A-Za-z0-9][A-Za-z0-9_.-]{1,80}", args.campaign) is not None, "Explicit fresh campaign required")
    output.mkdir(parents=True)
    result = {"schema_version": 1, "kind": "ns_exo_wk_rc_production_pair_preparation", "passed": False,
              "solver_or_mpi_executed_during_preparation": False, "performance_qualified": False}
    try:
        cap = load_module("wk_pair_process_helper", root / "experiments/ddconf/mesh_capacity_gate.py")
        owner = load_module("wk_pair_owned", root / "experiments/ddconf/runtime_probe_processes.py").OwnedProcesses
        bootstrap = output / "bootstrap.py"
        checker = output / "pair-checker.py"
        bootstrap.write_bytes(args.engine_template.read_bytes())
        checker.write_bytes(Path(__file__).read_bytes())
        pins = [fp(path) for path in (args.manifest, args.c6_gate, args.profile, args.loader_review, args.engine_template, args.generic_gate,
                                      root / "build/ddconf-build.json", root / "ns_fem", bootstrap, checker)]
        pins += [pin(built["dependencies"]["actual_libpetsc"])]
        pins += [fp(root / row["path"]) for row in built["source_files"]["files"]]
        # Same seven shared-library file contents as the frozen NEON loader proof.
        libraries = {}
        for row in field_fingerprints(read(args.loader_review)):
            if "/HPCKit/" in row["path"] and ".so" in Path(row["path"]).name:
                actual = pin(row)
                libraries[actual["path"]] = actual
        require(len(libraries) == 7, "Complete seven-library NEON content witness required")
        pins += list(libraries.values())
        previews, commands, directories = {}, {}, {}
        for mode in MODES:
            run_id = "wk-graph-" + mode
            directory = root / "runs/ddconf" / args.campaign / run_id
            require(not directory.exists(), "Prior public run exists; never retry or overwrite")
            common = [args.python, str(root / "experiments/ddconf/run.py"), "--root", str(root), "--manifest", str(args.manifest.resolve()),
                      "dry-run", "--experiment", "E3", "--case", args.case, "--method", "ras", "--phase", "linear", "--profile", PAIR_PROFILES[mode],
                      "--composition", "multiplicative", "--coarse-weight", "1", "--platform", "szcs", "--ranks", "4", "--threads", "1",
                      "--role", "validation", "--campaign", args.campaign, "--run-id", run_id, "--timeout", "300", "--frozen-export", "--",
                      "-bench_ijacobian_stages", "true", "-bench_ijacobian_stage_calls", "1"]
            step = cap.invoke(owner, cap.profiled(common, fp(args.profile)), str(root), output / (mode + "-public-preview.json"), remaining(), separate_stderr=True)
            require(step["passed"], "Actual public dry-run failed: " + mode)
            preview = read(output / (mode + "-public-preview.json"))
            require(preview["source"]["commit"] == SOURCE and preview["source"]["clean"] is True and preview["executable"]["sha256"] == ACTUAL_BUILD["binary_sha256"] and
                    preview["phase"] == "linear" and preview["method"] == "ras" and preview["role"] == "validation" and
                    preview["profile"] == PAIR_PROFILES[mode] and preview["frozen_export_requested"] is True,
                    "Actual preview differs from the exact candidate workload")
            pins += [dict(row, path=str(root / row["path"])) for row in preview["inputs"]]
            pins += preview["cache_proof_inputs"]
            previews[mode] = dict(stdout=fp(output / (mode + "-public-preview.json")), execution=step)
            commands[mode] = ["run" if token == "dry-run" else token for token in common]
            directories[mode] = str(directory)
        pins = list({(row["path"], row["sha256"]): pin(row) for row in pins}.values())
        remaining()
        result.update(passed=True, project=str(root), source_commit=SOURCE, expected_cohort=candidate_tuple(), binary_sha256=ACTUAL_BUILD["binary_sha256"],
                      petsc_sha256=PETSC, build_receipt=fp(root / "build/ddconf-build.json"), case=args.case, python=args.python,
                      budgets=LIMITS, pins=pins, previews=previews, public_commands=commands, runs=directories,
                      checker=fp(checker), bootstrap=fp(bootstrap), C6_gate=fp(args.c6_gate), registered_generic_admission=generic_record,
                      manifest=fp(args.manifest), profile=fp(args.profile), loader_review=fp(args.loader_review),
                      source_state=state, preparation_wall_seconds=time.monotonic() - started,
                      scope="Exact candidate software and two production previews only; no PDE qualification or submission")
        save(output / "preparation.json", result)
        return result
    except BaseException as error:
        result["error"] = type(error).__name__ + ": " + str(error)
        save(output / "preparation-failed.json", result)
        return result


def check(path):
    plan = read(path)
    require(plan.get("kind") == "ns_exo_wk_rc_production_pair_preparation" and plan.get("passed") is True and
            plan["expected_cohort"] == candidate_tuple() and plan["solver_or_mpi_executed_during_preparation"] is False, "Wrong or unqualified prepared pair")
    root = Path(plan["project"])
    generic_record, _ = generic_admission(plan["registered_generic_admission"]["path"])
    require(same(generic_record, plan["registered_generic_admission"]), "Prepared generic prerequisite changed")
    entry, state, _ = application(root)
    require(plan["C6_gate"]["sha256"] == C6_GATE, "Production pair must retain the original exhaustive C6 input proof")
    pin(plan["C6_gate"])
    original_c6 = read(plan["C6_gate"]["path"])
    for record in plan["pins"]:
        pin(record)
    comparator = load_module("wk_physical_system_comparator", root / "experiments/ddconf/numerics/compare_frozen.py")
    systems, logs, launches, options, matrices = [], {}, [], [], []
    for mode in MODES:
        directory = Path(plan["runs"][mode])
        result = read(directory / "result.json")
        artifacts = list(directory.glob("frozen-*.bin"))
        require(len(artifacts) == 11 and all(p.stat().st_size <= 32 * 1024**2 for p in artifacts) and
                sum(p.stat().st_size for p in artifacts) <= 64 * 1024**2, "Exactly eleven bounded production exports required")
        system = comparator.load_system(directory)
        metadata = system["metadata"]
        preview = read(plan["previews"][mode]["stdout"]["path"])
        require(metadata["argv"] == preview["argv"] and metadata["command"] == preview["command"] and
                metadata["inputs"] == preview["inputs"] and metadata["cache_proof_inputs"] == preview["cache_proof_inputs"], "Actual argv/input differs from reviewed public preview")
        require(metadata["source"] == metadata["source_after"] and metadata["source"]["clean"] is True and metadata["source"]["commit"] == SOURCE and
                metadata["executable"]["sha256"] == ACTUAL_BUILD["binary_sha256"] and metadata["build"]["sha256"] == ACTUAL_BUILD["build_receipt_sha256"], "Source/build/bin changed")
        require(metadata["method"] == "ras" and metadata["phase"] == "linear" and metadata["role"] == "validation" and metadata["profile"] == PAIR_PROFILES[mode] and
                metadata["experiment_id"] == "E3" and metadata["case"] == plan["case"] and
                metadata["request"] == {"platform": "szcs", "ranks": 4, "threads_per_rank": 1}, "Wrong production workload")
        require(metadata["manifest"]["sha256"] == plan["manifest"]["sha256"] and
                metadata["mesh_inputs"]["cache_admission"]["sha256"] == original_c6["indexed"]["admission"]["sha256"] and
                any(row["sha256"] == SOURCE_MESH for row in metadata["inputs"]), "Original C6 cache/source closure differs")
        require(all(result["evidence_acceptance"][key] is True for key in ("source_unchanged", "input_unchanged", "cache_proofs_unchanged", "executable_unchanged")) and
                result["evidence_acceptance"]["runtime_dependencies"]["passed"] is True, "Original public content/dependency closure failed")
        linear = result["records"]["linear"]
        require(len(linear) == 1 and linear[0]["composition"] == "none" and linear[0]["reason"] in
                {"CONVERGED_RTOL", "CONVERGED_ATOL", "CONVERGED_HAPPY_BREAKDOWN"} and int(linear[0]["passed"]) == 1, "Missing legal completed RAS KSP")
        bnorm = finite(linear[0]["rhs_norm"])
        target = max(finite(system["options"]["-ksp_atol"]), finite(system["options"]["-ksp_rtol"]) * bnorm)
        require(bnorm > 0 and finite(linear[0]["true_residual"]) <= (1 + 1.e-6) * target, "Independent original linear target failed")
        mesh = result["records"]["mesh"]
        require(len(mesh) == 1 and mesh[0]["fine_cells"] == "8477" and int(mesh[0]["fine_dofs"]) == len(system["rhs"]) and mesh[0]["coarse_cells"] == "0", "Not the small production y30 fixture")
        launch = entry.launch_evidence(directory, 4)
        require(launch["passed"] is True and len(launch["evidence"]["hosts"]) == 1 and
                launch["evidence"]["dependency"]["actual_libpetsc"]["sha256"] == PETSC and
                launch["evidence"]["transport_environment_check"]["passed"] is True and
                all(row["transport_environment"]["values"]["UCX_TLS"] == "tcp,sm,self" for row in launch["evidence"]["rank_records"]), "Actual launch/PETSc/TCP mismatch")
        require(launch["evidence"]["scheduler_containment"]["all_observed_ranks_in_job_cgroup"] is True, "Missing own-job rank containment")
        text_path = directory / "solve.log"
        require(text_path.stat().st_size <= 4 * 1024**2, "Small production log cap exceeded")
        logs[mode] = diagnostics(text_path.read_text(), mode)
        launches.append(dict(proof=fp(directory / "launch-evidence.json"), job_id=str(launch["evidence"]["scheduler"]["job_id"]), hosts=launch["evidence"]["hosts"]))
        systems.append(system)
        options.append(system["options"])
        matrices.append(comparator.read_csr(directory / "frozen-jacobian.bin"))
    require(launches[0]["job_id"] == launches[1]["job_id"] and launches[0]["hosts"] == launches[1]["hosts"], "Pair did not execute in one native allocation")
    ignored = {"-wk_rc_preallocate_graph", "-options_view_file", "-log_view", "-bench_frozen_export_prefix"}
    require(options[0].get("-wk_rc_preallocate_graph") == "false" and options[1].get("-wk_rc_preallocate_graph") == "true" and
            {k:v for k,v in options[0].items() if k not in ignored} == {k:v for k,v in options[1].items() if k not in ignored}, "Only the reviewed WK toggle may differ")
    require(all(row.get("-bench_ijacobian_stages") == "true" and row.get("-bench_ijacobian_stage_calls") == "1" for row in options), "Both sides need the same bounded observer")
    graph = complete_stored_graph(systems[0]["matrix"], systems[1]["matrix"])
    physical = comparator.compare(systems[0], systems[1], 1.e-11, 1.e-12)
    require(physical["passed"] is True, "Complete stored J values/RHS or four original own/cross residual targets failed")
    return dict(schema_version=1, kind="ns_exo_wk_rc_production_pair_check", passed=True, performance_qualified=False,
                scope="One small production RAS on/off graph union, complete stored CSR and physical J/RHS/constraints/true residuals; no old4c or transient equivalence inferred",
                preparation=fp(path), expected_cohort=candidate_tuple(), source=state, native_job_id=launches[0]["job_id"],
                registered_generic_admission=generic_record,
                launches=launches, diagnostics=logs, stored_graph=graph, physical_comparison=physical,
                raw_CSR_arrays_equal=matrices[0] == matrices[1], exported_files=[s["files"] for s in systems],
                limitations=["Small first callback is not multistep typed-history/coarse-PC qualification.", "Approximate steps use four true-residual checks; step differences are diagnostic only."])


def finalize(args):
    plan = read(args.preparation)
    result = check(args.preparation)
    execution = read(args.preparation.parent / "execution/bootstrap-result.json")
    prepared = fp(args.preparation)
    require(same(execution.get("preparation", {}), prepared) and
            execution.get("scheduled_preparation_sha256") == prepared["sha256"], "Engine executed a different preparation")
    require(execution.get("passed") is True and len(execution["commands"]) == 3 and all(row["passed"] is True and
            row["owned_cleanup"]["passed"] is True and row["owned_cleanup"]["remaining_running"] == [] for row in execution["commands"]), "Original engine/cleanup failed")
    expected_commands = [plan["public_commands"][mode] for mode in MODES] + [[plan["python"], str(args.preparation.parent / "pair-checker.py"),
        "--preparation", str(args.preparation), "--output", str(args.preparation.parent / "execution/pair-result.json")]]
    require([row["argv"] for row in execution["commands"]] == expected_commands, "Executed commands differ from the reviewed pair")
    for key in ("source_before", "source_after"):
        require(execution[key]["commit"] == SOURCE and execution[key]["clean"] is True, "Engine candidate source changed")
    for key in ("pins_before", "pins_after"):
        observed = {row["path"]: row for row in execution[key]}
        require(len(observed) == len(execution[key]) == len(plan["pins"]) and
                all(same(observed.get(row["path"], {}), row) for row in plan["pins"]), "Engine did not preserve every input/source/library content pin")
    original_check = read(args.preparation.parent / "execution/pair-result.json")
    require(original_check.get("kind") == "ns_exo_wk_rc_production_pair_check" and original_check.get("passed") is True and
            same(original_check.get("preparation", {}), prepared), "Missing original complete production checker")
    terminal = fp(args.native_terminal)
    require(terminal["sha256"] == args.native_terminal_sha256, "Native terminal fingerprint differs")
    raw = read(args.native_terminal)
    jobs = raw.get("data", {}).get("successData", [])
    require(raw.get("code") == "success" and len(jobs) == 1 and str(jobs[0].get("jobId")) == result["native_job_id"] and
            jobs[0].get("state") == "SUCCEEDED" and jobs[0].get("exitCode") == jobs[0].get("jobExitCode") == 0, "Actual same native job did not succeed")
    result.update(kind="ns_exo_wk_rc_production_pair_gate", native_terminal=terminal,
                  original_execution=fp(args.preparation.parent / "execution/bootstrap-result.json"),
                  original_pair_check=fp(args.preparation.parent / "execution/pair-result.json"), actual_MPI_runs=2)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("prepare")
    for key in ("project", "manifest", "output", "engine-template", "profile", "loader-review", "c6-gate", "generic-gate"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--case", required=True); p.add_argument("--campaign", required=True)
    p.add_argument("--python", default=sys.executable)
    for action in ("check", "finalize"):
        p = sub.add_parser(action); p.add_argument("--preparation", type=Path, required=True); p.add_argument("--output", type=Path, required=True)
        if action == "finalize":
            p.add_argument("--native-terminal", type=Path, required=True); p.add_argument("--native-terminal-sha256", required=True)
    argv = sys.argv[1:]
    # The unchanged frozen generic engine invokes its checker with these flags.
    if argv and argv[0] == "--preparation":
        argv = ["check", *argv]
    args = parser.parse_args(argv)
    try:
        require(args.action == "prepare" or not args.output.exists(), "Never overwrite a gate or failure")
        result = prepare(args) if args.action == "prepare" else check(args.preparation) if args.action == "check" else finalize(args)
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as error:
        result = dict(schema_version=1, kind="ns_exo_wk_rc_production_pair_failure", passed=False,
                      performance_qualified=False, error=type(error).__name__ + ": " + str(error))
    if args.action != "prepare":
        save(args.output, result)
    print(json.dumps({"passed": result["passed"], "kind": result["kind"], "error": result.get("error")}))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
