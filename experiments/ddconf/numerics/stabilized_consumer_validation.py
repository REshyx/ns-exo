#!/usr/bin/env python3
"""Fresh small production consumers of an already admitted immutable cache.

This controller never submits a scheduler job and never converts/revalidates a
large mesh. The reused C5 layer proves input storage identity; every numerical
consumer in this gate must execute again with the reviewed repaired application.
"""
import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


ts = module("consumer_reviewed_ts_support", HERE / "small_transient_validation.py")
entry, batch, audit = ts.entry, ts.batch, ts.audit
require, save = ts.require, ts.save
NUMERICS = "f623735c2cf65f4f2ef41fa40f12265afd29e04089b8c041fe6ac945d6f374c6"
SOURCE_SHA = "53db875f354bdc01ffe1258b5ac4452e421d26d119289ff862aa89df0ac702e5"
TLS = "tcp,sm,self"
DIRECTION_LIMIT = 1.e-7  # Existing verify/check-ablation-sampling.py strict limit.
MAX_SMALL_INPUT = 64 * 1024**2
PHYSICAL_SCOPE = "new_stabilized_small_production_consumers_of_admitted_cache"


def unchanged(records):
    return all(audit.same_file(row, audit.fingerprint(Path(row["path"]))) for row in records)


def pinned(record):
    require(audit.valid_fp(record) and isinstance(record.get("path"), str), "Missing proof fingerprint")
    path = Path(record["path"])
    require(audit.same_file(record, audit.fingerprint(path)), "Proof fingerprint differs: " + str(path))
    require(path.stat().st_size <= 4 * 1024**2, "Expected a small metadata proof")
    return audit.read(path)


def reviewed_pins(path):
    declaration = audit.read(path)
    require(declaration.get("schema_version") == 1 and declaration.get("kind") == "ns_exo_reviewed_application_cohort",
            "An explicit reviewed application cohort declaration is required")
    pins = ts.validate_cohort(declaration["expected_cohort"])
    require(pins["numerical_source_sha256"] == NUMERICS, "Only the repaired per-cell stabilization source is in this gate")
    return pins


def geometry_layer(gate, source, cache, admission, generation):
    """Pure semantic checks. Old C5 consumer artifacts are deliberately unused."""
    require(gate.get("schema_version") == 1 and gate.get("kind") == "ns_exo_mesh_stream_backend_gate" and
            gate.get("passed") is True and gate.get("scope") == "small_raw_native_indexed_and_physical_system_equivalence",
            "A passed pinned C5 small backend proof is required")
    indexed = gate.get("indexed", {})
    require(admission.get("schema_version") == 2 and admission.get("kind") == "ns_exo_mesh_cache_admission" and
            admission.get("passed") is True and admission.get("verification_policy") == "streaming-exhaustive-v1" and
            admission.get("scope") == "topology_coordinates_labels_equivalence", "A schema2 exhaustive geometry admission is required")
    verification = admission.get("verification", {})
    require(verification.get("reader_ranks") == [1, 2, 4] and verification.get("expected_reader_ranks") == [1, 2, 4] and
            verification.get("physical", {}).get("counts", {}).get("tetrahedra") == 8477,
            "Only the C5 y30 small 1/2/4-reader geometry proof is reusable")
    require(source.get("sha256") == SOURCE_SHA and source.get("bytes") == 265480 and
            audit.same_file(source, indexed.get("source_exodus")) and audit.same_file(source, admission.get("source_exodus")) and
            audit.same_file(cache, admission.get("cache")) and 0 < cache.get("bytes", 0) < MAX_SMALL_INPUT,
            "Source/cache bytes differ from the admitted small input")
    require(generation.get("kind") == "ns_exo_mesh_cache_generation" and generation.get("passed") is True and
            generation.get("reader_backend") == "indexed" and generation.get("stream_builtin_key_reuse") is True and
            indexed.get("stream_builtin_key_reuse") is True and
            generation.get("single_exodus_load_for_prewrite_and_hdf5_write") is True and
            audit.same_file(generation.get("source_exodus"), source) and audit.same_file(generation.get("cache"), cache) and
            audit.same_file(verification.get("generation_receipt"), indexed.get("generation")),
            "The selected cache must be the same indexed/reuse C5 generation")
    return {"scope": "reused input geometry/storage proof only; no new stream execution or numerical result",
            "previous_consumer_results_used": False, "reader_ranks": [1, 2, 4],
            "physical_sha256": verification["physical"]["sha256"], "source": source, "cache": cache}


def direction_check(text):
    prefix = "directional Jacobian check:"
    lines = [line for line in text.splitlines() if line.startswith(prefix)]
    pattern = r"^directional Jacobian check: shift=(\S+) \|\|FD\|\|=(\S+) \|\|Jv-FD\|\|=(\S+) relative=(\S+)$"
    result = {"passed": False, "lines": lines, "strict_relative_limit": DIRECTION_LIMIT,
              "finite_difference_h_source": 1.e-6, "scope": "one actual production directional derivative, not a full Jacobian proof"}
    if len(lines) != 1:
        result["error"] = "Expected one actual first-Jacobian directional check"
        return result
    match = re.fullmatch(pattern, lines[0])
    values = [audit.finite(value) for value in match.groups()] if match else []
    if len(values) != 4 or any(value is None for value in values):
        result["error"] = "Nonfinite or malformed directional check"
        return result
    shift, norm, error, relative = values
    # Printed values use %g; the independently reconstructed ratio has rounding.
    consistent = abs(relative - error / norm) <= 3.e-5 * max(relative, error / norm, 1.e-300) if norm > 0 else False
    result.update(shift=shift, fd_norm=norm, error_norm=error, relative=relative, printed_ratio_consistent=consistent,
                  passed=shift > 0 and norm > 0 and error >= 0 and relative >= 0 and relative < DIRECTION_LIMIT and consistent)
    return result


def coordinate_sample(text):
    """Retain the optional rank-local sample without calling it global coverage."""
    rows = [{"checked": int(a), "mismatches": int(b), "rank": int(c)} for a, b, c in re.findall(
        r"^BcDataVerifyMeshCoords: checked (\d+) vertices, mismatches (\d+) \(rank (\d+)\)$", text, re.M)]
    return {"passed": not any(row["mismatches"] > 0 for row in rows), "observed": bool(rows), "rows": rows,
            "scope": "optional rank-local sample, at most 20 local vertices on rank0; never global BC verification"}


def bc_source_equivalence(texts):
    """Check the actual compiled BC_AUDIT grammar, including its wk subrecord.

    This gate is restricted to the byte-pinned y30 source and boundary closure.
    It does not infer boundary-topology equivalence from a source-only audit.
    """
    result = {"passed": False, "scope": "BC-source-only signatures; no topology load or global runtime sample claim", "stores": [], "errors": []}
    if len(texts) != 2:
        result["errors"].append("Expected the default and explicit-source audits")
        return result
    field = re.compile(r"^BC_AUDIT (inlet|wall|outlet) id=(\d+) inlet=(\d+) faces=(\d+) nodes=(\d+) profile=([0-9a-f]{16}) times=(\d+) waveform=([0-9a-f]{16}) scale=(\S+)$")
    wk = re.compile(r"^BC_AUDIT wk id=(\d+) Rp=(\S+) Rd=(\S+) C=(\S+) L=(\S+) Pv=(\S+) Pd0=(\S+)$")
    for text in texts:
        signatures = [line for line in text.splitlines() if line.startswith("BC_AUDIT ")]
        errors, fields, outlets, models = [], [], [], []
        if len(signatures) != 7 or len(set(signatures)) != len(signatures):
            errors.append("Expected seven distinct actual y30 BC_AUDIT records")
        for line in signatures:
            match = field.fullmatch(line)
            if match:
                role, identifier, number, faces, nodes, profile, times, waveform, scale = match.groups()
                values = {"role": role, "id": int(identifier), "inlet": int(number), "faces": int(faces), "nodes": int(nodes),
                          "profile": profile, "times": int(times), "waveform": waveform, "scale": audit.finite(scale)}
                if values["scale"] is None or values["faces"] <= 0 or values["nodes"] <= 0 or (role == "inlet" and values["times"] <= 0):
                    errors.append("Invalid field/waveform signature")
                fields.append(values)
                continue
            match = wk.fullmatch(line)
            if match:
                values = {"id": int(match[1]), **{key: audit.finite(value) for key, value in zip(("Rp", "Rd", "C", "L", "Pv", "Pd0"), match.groups()[1:])}}
                if (any(values[key] is None for key in ("Rp", "Rd", "C", "L", "Pv", "Pd0")) or
                        (all(values[key] is not None for key in ("Rp", "Rd", "C", "L")) and
                         (values["Rp"] < 0 or values["Rd"] <= 0 or values["C"] <= 0 or values["L"] < 0))):
                    errors.append("Invalid RC parameter signature")
                outlets.append(values)
                continue
            if line == "BC_AUDIT outlet_model=rc consistent=1":
                models.append(line)
            else:
                errors.append("Unexpected BC_AUDIT record grammar")
        if sorted((row["role"], row["id"], row["inlet"]) for row in fields) != [("inlet", 11, 1), ("outlet", 101, 0), ("outlet", 102, 0), ("wall", 21, 0)]:
            errors.append("Incomplete or duplicated byte-pinned y30 boundary role set")
        if sorted(row["id"] for row in outlets) != [101, 102] or len(models) != 1:
            errors.append("Missing/duplicated actual BC_AUDIT wk records or RC model declaration")
        result["stores"].append({"passed": not errors, "signatures": signatures, "fields": fields, "wk": outlets, "errors": errors})
    if result["stores"][0]["signatures"] != result["stores"][1]["signatures"]:
        result["errors"].append("Default and explicit BC source signatures differ")
    result["passed"] = not result["errors"] and all(row["passed"] for row in result["stores"])
    return result


def nullspace_linear_checks(suite, directory):
    checks = []
    expected = {"-physics": "ns", "-dt": ".01", "-nu": ".1", "-vel_petscspace_degree": "1", "-pres_petscspace_degree": "1",
                "-stabilization": "true", "-ksp_type": "gmres", "-ksp_rtol": "1e-10", "-ksp_atol": "1e-12",
                "-ksp_pc_side": "right", "-ksp_norm_type": "unpreconditioned", "-pc_type": "asm",
                "-sub_pc_type": "lu", "-sub_pc_factor_mat_solver_type": "mumps"}
    for run in suite["runs"]:
        model = run["model"]
        command = run["launch"]["argv"]
        options = audit.option_map(command[command.index("-skip_petscrc"):])
        require(all(options.get(key) == value for key, value in expected.items()) and options.get("-outlet_bc") == model,
                "Production pressure diagnostic options differ from its existing protocol")
        path = directory / "products" / (model + ".log")
        rows = audit.bench_records(path.read_text(errors="replace")).get("linear", [])
        require(len(rows) == 1, "Expected one actual production diagnostic frozen solve")
        row = rows[0]
        rhs, residual = audit.finite(row.get("rhs_norm")), audit.finite(row.get("true_residual"))
        target = max(1.e-12, 1.e-10 * rhs) if rhs is not None and rhs >= 0 else None
        relative = residual / rhs if residual is not None and rhs is not None and rhs > 0 else residual
        valid = (target is not None and residual is not None and 0 <= residual <= target * (1 + 1.e-6) and
                 row.get("reason") in audit.LEGAL_KSP and row.get("passed") == "1" and
                 audit.relative_equal(audit.finite(row.get("target")), target, rtol=1.e-12, atol=1.e-15) and
                 audit.relative_equal(audit.finite(row.get("true_relative")), relative))
        checks.append({"model": model, "passed": bool(valid), "original_rtol": 1.e-10, "original_atol": 1.e-12,
                       "rhs_norm": rhs, "true_residual": residual, "independent_target": target, "reason": row.get("reason"),
                       "log": audit.fingerprint(path), "scope": "original explicit diagnostic target; no inferred iteration-cap claim"})
    return checks


def actual_launch(path, built):
    observed = entry.launch_evidence(path.parent, 4)
    evidence = observed["evidence"] or {}
    dependency = entry.runtime_dependency_match(evidence, built)
    ranks = evidence.get("rank_records", [])
    good = (observed["passed"] and dependency["passed"] and evidence.get("actual_ranks") == 4 and
            len(evidence.get("hosts", [])) == 1 and evidence.get("process_manager") == "drun-pmix" and
            len(ranks) == 4 and all(row.get("transport_environment", {}).get("values", {}).get("UCX_TLS") == TLS for row in ranks))
    return {"passed": bool(good), "receipt": audit.fingerprint(path), "runtime_dependencies": dependency,
            "runtime_identity": entry.runtime_identity(evidence), "actual_ranks": evidence.get("actual_ranks"),
            "hosts": evidence.get("hosts"), "process_manager": evidence.get("process_manager")}


def public_command(root, manifest, campaign, storage, action="run"):
    return [sys.executable, str(root / "experiments/ddconf/run.py"), "--root", str(root), "--manifest", str(manifest), action,
            "--platform", "szcs", "--ranks", "4", "--threads", "1", "--role", "validation", "--campaign", campaign,
            "--run-id", "frozen-" + storage, "--experiment", "E3", "--case", "y30-consumer-" + storage,
            "--method", "ras", "--profile", "controlled", "--phase", "linear", "--composition", "multiplicative",
            "--coarse-weight", "1", "--timeout", "180", "--frozen-export", "--", "-check_jacobian_direction"]


def tool_command(root, manifest, campaign):
    return [sys.executable, str(root / "experiments/ddconf/run.py"), "--root", str(root), "--manifest", str(manifest),
            "tool", "e0-nullspace", "--platform", "szcs", "--ranks", "4", "--threads", "1", "--role", "validation",
            "--campaign", campaign, "--run-id", "e0-nullspace", "--timeout", "945"]


def import_receipts(owner):
    sdk = HERE.parents[2]
    paths = {Path(value.__file__).resolve() for value in (ts, batch, audit, entry, owner)}
    paths.update([Path(__file__).resolve(), Path(sys.executable).resolve(), sdk / "tools/exodus_netcdf.py"])
    for value in list(sys.modules.values()):
        file = getattr(value, "__file__", None)
        if file:
            path = Path(file).resolve()
            if sdk in path.parents and path.suffix == ".py":
                paths.add(path)
    paths.update([HERE / "compare_frozen.py", HERE / "compare_dofs.py", HERE.parent / "input_audit.py"])
    return [audit.fingerprint(path) for path in sorted(paths)]


def prepare(args):
    root, out = args.project.resolve(), args.output.resolve()
    require(not out.exists() and root in out.parents, "Use a fresh ignored preparation directory inside the reviewed project")
    pins = reviewed_pins(args.expected_cohort)
    state, built = ts.guard(root, pins)
    sdk_state = entry.git_state(HERE.parents[2])
    require(sdk_state.get("clean") is True, "The controller SDK must be a separate clean frozen checkout")
    owner = ts.owned_module()  # Complete campaign/netCDF imports before reserving outputs or scheduling.
    app = module("actual_consumer_application_entry", root / "experiments/ddconf/run.py")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}", args.campaign) is not None, "Invalid campaign")
    require(audit.SHA.fullmatch(args.geometry_gate_sha256) and audit.fingerprint(args.geometry_gate)["sha256"] == args.geometry_gate_sha256,
            "C5 geometry gate must have the reviewed exact SHA256")
    gate = audit.read(args.geometry_gate)
    indexed = gate.get("indexed", {})
    admission, generation = pinned(indexed.get("admission")), pinned(indexed.get("generation"))
    cache = Path(admission["cache"]["path"])
    source = root / "geometry/y30/fine.e"
    reused = geometry_layer(gate, audit.fingerprint(source), audit.fingerprint(cache), admission, generation)
    originals = [audit.fingerprint(path) for path in (args.geometry_gate, cache, Path(indexed["admission"]["path"]), Path(indexed["generation"]["path"]), args.expected_cohort)]
    out.mkdir(parents=True)
    copied_cache, copied_admission = out / "topology.h5", out / "admission-c5-copy.json"
    shutil.copyfile(cache, copied_cache); shutil.copyfile(indexed["admission"]["path"], copied_admission)
    require(audit.same_file(audit.fingerprint(cache), audit.fingerprint(copied_cache)) and
            audit.same_file(indexed["admission"], audit.fingerprint(copied_admission)), "Copy must preserve admitted bytes")
    data = copy.deepcopy(audit.read(root / "experiments/ddconf/manifest.json"))
    original_profile = copy.deepcopy(data["profiles"]["controlled"])
    native = copy.deepcopy(data["cases"]["y30"])
    cached = copy.deepcopy(native)
    cached.update(mesh=copied_cache.relative_to(root).as_posix(), mesh_format="petsc_hdf5", mesh_name="ns_exo_topology",
                  bc_source_mesh=native["mesh"], mesh_cache_admission=copied_admission.relative_to(root).as_posix())
    data["cases"] = {"y30-consumer-exodus": native, "y30-consumer-cache": cached}
    require(data["profiles"]["controlled"] == original_profile, "The controlled profile must remain unchanged")
    manifest = out / "manifest.json"; save(manifest, data)
    rows, inputs, proof_inputs = [], [manifest], []
    runtime_output = out / "execution"
    for storage in ("exodus", "cache"):
        command = public_command(root, manifest, args.campaign, storage)
        response = subprocess.run(public_command(root, manifest, args.campaign, storage, "dry-run"), cwd=root, capture_output=True, text=True)
        require(response.returncode == 0, "Actual APP public CLI preview failed: " + response.stderr)
        preview = json.loads(response.stdout)
        options = audit.option_map(preview["argv"])
        require(preview["source"]["commit"] == pins["source_commit"] and preview["request"]["ranks"] == 4 and
                preview["experiment_id"] == "E3" and preview["profile"] == "controlled" and preview["phase"] == "linear" and
                preview["method"] == "ras" and preview["frozen_export_requested"] is True and "-check_jacobian_direction" in options and
                options["-dt"] == "0.001" and audit.normalized(options["-stabilization"]) is True and options["-vel_petscspace_degree"] == "1" and
                options["-pres_petscspace_degree"] == "1" and options["-ksp_rtol"] == "1e-4" and options["-ksp_atol"] == "1e-6",
                "Actual APP preview differs from the reviewed stabilized production protocol")
        save(out / ("frozen-" + storage + "-command.json"), command)
        save(out / ("frozen-" + storage + "-preview.json"), preview)
        rows.append({"id": "frozen-" + storage, "kind": "public-frozen", "command": command, "outer_timeout_seconds": 205,
                     "directory": str(root / "runs/ddconf" / args.campaign / ("frozen-" + storage)),
                     "preview": audit.fingerprint(out / ("frozen-" + storage + "-preview.json")), "storage": storage})
        case_name = "y30-consumer-" + storage
        launch_dir = runtime_output / ("bc-" + storage)
        opts = app.parse_arguments(["run", "--platform", "szcs", "--ranks", "4", "--threads", "1", "--campaign", args.campaign,
                                    "--run-id", "bc-" + storage, "--experiment", "E3", "--case", case_name, "--method", "ras",
                                    "--profile", "controlled", "--phase", "mesh", "--role", "validation"])
        argv, closure, _ = app.solver_argv(root, data, opts, launch_dir)
        bc_command = ["bash", str(root / "experiments/ddconf/platforms/launch.sh"), "szcs", "4", str(root / "ns_fem"), *argv, "-bc_audit_only"]
        save(out / ("bc-" + storage + "-command.json"), bc_command)
        rows.append({"id": "bc-" + storage, "kind": "bc-source-only", "command": bc_command, "outer_timeout_seconds": 125,
                     "directory": str(launch_dir), "storage": storage})
        inputs.extend(closure)
        proof_inputs.extend(app.case_cache_proof_inputs(root, data["cases"][case_name]))
    command = tool_command(root, manifest, args.campaign)
    opts = app.parse_arguments(command[2:])
    require(opts.action == "tool" and opts.name == "e0-nullspace" and not opts.extra, "Unexpected public tool arguments")
    spec = data["tools"]["e0-nullspace"]
    directory = root / "runs/ddconf" / args.campaign / "e0-nullspace"
    template = {"root": str(root), "run_dir": str(directory), "ranks": "4", "platform": "szcs", "executable": str(directory / "solver"), "python": sys.executable}
    expanded = [part.format(**template) for part in spec["argv"]]
    require(spec["experiment_id"] == "E0" and spec["expected_scope"] == "pressure-nullspace-diagnostic-pilot" and
            expanded[-2:] == ["--timeout", "300"], "Use the existing three-model diagnostic without altered tolerances/timeouts")
    save(out / "e0-nullspace-command.json", command)
    save(out / "e0-nullspace-preview.json", {"kind": "tool-command-expansion-only", "executed": False, "command": command,
                                            "tool_command": expanded, "source": state, "expected_scope": spec["expected_scope"],
                                            "three_models": ["traction", "dirichlet", "rc"], "ranks": 4, "threads": 1})
    rows.insert(0, {"id": "e0-nullspace", "kind": "public-tool", "command": command, "outer_timeout_seconds": 970,
                    "directory": str(directory), "preview": audit.fingerprint(out / "e0-nullspace-preview.json")})
    for name in spec.get("required_files", []): inputs.append(root / name)
    captures = [audit.fingerprint(path) for path in sorted(set(map(Path, inputs)))]
    imports = import_receipts(owner)
    require(entry.git_state(root) == state and unchanged(captures + originals + imports), "Source, inputs or imports changed during preparation")
    plan = {"schema_version": 1, "kind": "ns_exo_stabilized_consumer_preparation", "passed": True, "executed": False,
            "scope": "preparation only; no new numerical consumer has run", "project": str(root), "output": str(runtime_output),
            "expected_cohort": pins, "cohort_declaration": audit.fingerprint(args.expected_cohort), "source": state,
            "build": audit.fingerprint(root / "build/ddconf-build.json"), "binary": built["executable"], "controller": audit.fingerprint(Path(__file__)), "controller_source": sdk_state,
            "manifest": audit.fingerprint(manifest), "profiles_unchanged": True, "original_c5_inputs": originals,
            "reused_geometry": reused, "copied_cache": audit.fingerprint(copied_cache), "copied_admission": audit.fingerprint(copied_admission),
            "inputs": captures, "proof_inputs": proof_inputs, "startup_import": imports, "campaign": args.campaign, "rows": rows,
            "environment": {"UCX_TLS": TLS, "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"},
            "resources": {"ranks": 4, "nodes": 1, "ranks_per_node": 4, "memory_mib_per_rank": 2048, "exclusive": True, "native_wall_seconds": 1800},
            "expected_mpi_launches": 7, "direction_limit_strict": DIRECTION_LIMIT, "frozen_comparison": {"rtol": 1.e-11, "atol": 1.e-12}}
    save(out / "preparation.json", plan)
    print(json.dumps({"preparation": str(out / "preparation.json"), "passed": True, "executed": False}), flush=True)
    return 0


def invoke(owner, root, out, name, command, timeout, env):
    started, error = time.monotonic(), None
    log_path = out / (name + ".log")
    save(out / (name + "-actual-command.json"), command)
    with log_path.open("x") as log:
        process = subprocess.Popen(command, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        owned = owner.OwnedProcesses(process.pid)
        try:
            while process.poll() is None:
                owned.snapshot()
                if time.monotonic() - started > timeout:
                    error = "controller_child_deadline"; break
                time.sleep(.2)
        except (OSError, ValueError, subprocess.SubprocessError) as failure:
            error = type(failure).__name__ + ": " + str(failure)
        finally:
            try: owned.snapshot()
            except Exception as failure: error = error or "ownership snapshot failed: " + str(failure)
            if error or process.poll() is None or owned.running():
                cleanup = owned.stop(process)
                error = error or "owned descendants outlived wrapper"
            else:
                cleanup = {"passed": not owned.errors, "remaining_running": [], "tracking_errors": owned.errors,
                           "remote_process_exit_independently_verified": False}
    return {"id": name, "command": command, "exit_code": process.returncode, "error": error, "cleanup": cleanup,
            "passed": process.returncode == 0 and error is None and cleanup["passed"], "wall_seconds": time.monotonic() - started,
            "log": audit.fingerprint(log_path)}


def execute(args):
    plan = audit.read(args.preparation)
    require(plan.get("kind") == "ns_exo_stabilized_consumer_preparation" and plan.get("passed") is True and plan.get("executed") is False,
            "A passed unexecuted preparation is required")
    root, out = Path(plan["project"]), Path(plan["output"])
    require(not out.exists() and root in out.parents and os.environ.get("CCS_JOB_ID") and os.environ.get("CCS_ALLOC_FILE") and
            os.environ.get("UCX_TLS") == TLS, "Use the reviewed real four-rank allocation, fresh output and explicit TCP transport")
    state, built_raw = ts.guard(root, plan["expected_cohort"])
    owner = ts.owned_module()
    records = plan["inputs"] + plan["original_c5_inputs"] + plan["startup_import"] + [plan["build"], plan["controller"], plan["cohort_declaration"]]
    require(state == plan["source"] and entry.git_state(HERE.parents[2]) == plan["controller_source"] and unchanged(records) and unchanged(plan["proof_inputs"]),
            "Prepared source/input/proof/import/build identities changed")
    built = entry.build_receipt(root, root / "ns_fem", True)
    out.mkdir(parents=True)
    receipt = {"schema_version": 1, "kind": "ns_exo_stabilized_numeric_consumer_gate", "passed": False, "scope": PHYSICAL_SCOPE,
               "preparation": audit.fingerprint(args.preparation), "source": state, "expected_cohort": plan["expected_cohort"],
               "controller_source": plan["controller_source"], "native_job_id": os.environ["CCS_JOB_ID"], "native_terminal_required": True,
               "reused_geometry": plan["reused_geometry"], "previous_consumer_results_used": False, "commands": [], "checks": {},
               "limitations": ["Reused C5 input proof is not a newly executed stream reader or a P128/P256 proof.",
                               "This gate uses the RAS frozen system; the separate six-run TS gate exercises RAS/hand/1D centerline.",
                               "Directional finite difference checks one direction at the first production Jacobian.",
                               "BC-only signatures and complete raw inlet coverage do not make the runtime coordinate sample a global BC proof.",
                               "No speedup claim, no full solution equality and no large PDE result."]}
    save(out / "started.json", receipt)
    started = time.monotonic()
    env = dict(os.environ, **plan["environment"])
    data = audit.read(plan["manifest"]["path"])
    native_case = data["cases"]["y30-consumer-exodus"]
    inlet = out / "inlet-coverage.json"
    command = [sys.executable, str(root / "experiments/ddconf/input_audit.py"), "--mesh", str(root / native_case["mesh"]),
               "--bc", str(root / native_case["boundary"]), "--check-inlets", "--ranks", "4", "--ranks-per-node", "4",
               "--node-memory-mb", "8192", "--output", str(inlet)]
    receipt["commands"].append(invoke(owner, root, out, "input-audit", command, 90, env))
    for row in plan["rows"]:
        remaining = 1700 - (time.monotonic() - started)
        if remaining <= 30:
            receipt["commands"].append({"id": row["id"], "passed": False, "error": "allocation_controller_deadline_before_launch", "executed": False})
            continue
        row_env = env.copy()
        if row["kind"] == "bc-source-only":
            directory = Path(row["directory"]); directory.mkdir(parents=True)
            row_env["DDCONF_RUN_DIR"] = str(directory)
        result = invoke(owner, root, out, row["id"], row["command"], min(row["outer_timeout_seconds"], remaining - 20), row_env)
        receipt["commands"].append(result)
        print(json.dumps({"id": row["id"], "passed": result["passed"], "exit_code": result["exit_code"]}), flush=True)
    try:
        require(all(row["passed"] for row in receipt["commands"]), "One or more fresh consumer commands failed; all available raw results are retained")
        inlet_data = audit.read(inlet)
        require(inlet_data.get("passed") is True and inlet_data.get("checks", {}).get("inlet_coverage", {}).get("passed") is True,
                "Complete raw inlet coordinate/field coverage did not pass")
        receipt["checks"]["raw_inlet_coverage"] = {"passed": True, "receipt": audit.fingerprint(inlet)}
        tool_dir = root / "runs/ddconf" / plan["campaign"] / "e0-nullspace"
        tool_meta, tool_result = audit.read(tool_dir / "run.json"), audit.read(tool_dir / "result.json")
        suite = tool_result.get("numerical_acceptance", {}).get("receipt", {})
        require(tool_meta.get("source") == state and tool_meta.get("executable", {}).get("sha256") == plan["expected_cohort"]["binary_sha256"] and
                tool_result.get("passed") is True and suite.get("passed") is True and suite.get("scope") == "pressure-nullspace-diagnostic-pilot" and
                len(suite.get("runs", [])) == 3 and {row.get("model") for row in suite["runs"]} == {"traction", "dirichlet", "rc"} and
                all(row.get("passed") is True for row in suite["runs"]), "New production pressure/nullspace consumers did not all pass")
        receipt["checks"]["pressure_nullspace"] = {"passed": True, "run": audit.fingerprint(tool_dir / "run.json"), "result": audit.fingerprint(tool_dir / "result.json"),
                                                   "scope": "three actual stabilized production outlet models on a generated small box"}
        nullspace_checks = nullspace_linear_checks(suite, tool_dir)
        require(len(nullspace_checks) == 3 and all(row["passed"] for row in nullspace_checks), "An original-target production diagnostic true residual failed")
        receipt["checks"]["pressure_nullspace"]["independent_linear_checks"] = nullspace_checks
        signatures = bc_source_equivalence([(out / ("bc-" + storage + ".log")).read_text(errors="replace") for storage in ("exodus", "cache")])
        receipt["checks"]["bc_source_equivalence"] = signatures
        require(signatures["passed"], "Default/explicit BC-source grammar, completeness or signatures differ")
        reports, directories = [], []
        for storage in ("exodus", "cache"):
            common = {**plan["expected_cohort"], "build_receipt_sha256": plan["build"]["sha256"], "mesh_format": "exodus" if storage == "exodus" else "petsc_hdf5"}
            if storage == "cache": common["final_admission_sha256"] = plan["copied_admission"]["sha256"]
            directory = root / "runs/ddconf" / plan["campaign"] / ("frozen-" + storage)
            audit_plan = {"schema_version": 1, "kind": "ns_exo_large_run_audit_plan", "expected_cohort": common, "scaling_layouts": ["4:1x4"],
                          "require_transfer_diagnostics": True, "runs": [{"id": "frozen-" + storage, "directory": str(directory),
                          "expected": {"case": "y30-consumer-" + storage, "method": "ras", "phase": "linear", "profile": "controlled", "role": "validation", "ranks": 4, "threads_per_rank": 1}}]}
            plan_path = out / ("frozen-" + storage + "-audit-plan.json"); save(plan_path, audit_plan)
            report = batch.audit_plan(plan_path); save(out / ("frozen-" + storage + "-audit.json"), report)
            require(report.get("passed") is True and len(report.get("runs", [])) == 1, "Independent original-profile frozen solve audit failed: " + storage)
            row = report["runs"][0]
            require(row.get("mesh", {}).get("fine_cells") == "8477" and row.get("mesh", {}).get("fine_dofs") == "4432", "Actual y30 cells/free DOFs differ")
            log = (directory / "solve.log").read_text(errors="replace")
            direction, sample = direction_check(log), coordinate_sample(log)
            save(out / ("direction-" + storage + ".json"), direction)
            require(direction["passed"], "Actual production Jacobian direction failed the existing strict limit: " + storage)
            require(sample["passed"], "Runtime BC coordinate sample observed a mismatch: " + storage)
            reports.append({"storage": storage, "passed": True, "audit": audit.fingerprint(out / ("frozen-" + storage + "-audit.json")),
                            "direction": audit.fingerprint(out / ("direction-" + storage + ".json")), "run": audit.fingerprint(directory / "run.json"),
                            "result": audit.fingerprint(directory / "result.json"), "bc_coordinate_sample": sample})
            directories.append(directory)
        receipt["checks"]["new_frozen_consumers"] = {"passed": True, "runs": reports}
        compare_path = out / "frozen-comparison.json"
        compare = [sys.executable, str(HERE / "compare_frozen.py"), "--run-dirs", *map(str, directories), "--output", str(compare_path)]
        compared = invoke(owner, root, out, "compare-frozen", compare, 45, env); receipt["commands"].append(compared)
        result = audit.read(compare_path)
        require(compared["passed"] and result.get("passed") is True and result.get("rtol") == 1.e-11 and result.get("atol") == 1.e-12 and
                len(result.get("comparisons", [])) == 1 and len(result["comparisons"][0].get("residuals", {})) == 4,
                "Physical J/RHS or original-target own/cross true residual comparison failed")
        receipt["checks"]["frozen_physical_system_equivalence"] = {"passed": True, "receipt": audit.fingerprint(compare_path)}
    except (OSError, ValueError, KeyError, TypeError, StopIteration, entry.Invalid) as failure:
        receipt["error"] = type(failure).__name__ + ": " + str(failure)
    launch_paths = sorted(out.rglob("launch-evidence.json")) + sorted((root / "runs/ddconf" / plan["campaign"]).rglob("launch-evidence.json"))
    launches = []
    for path in launch_paths:
        try: launches.append(actual_launch(path, built))
        except (OSError, ValueError, KeyError, TypeError) as failure:
            launches.append({"passed": False, "path": str(path), "error": str(failure)})
    receipt["launches"] = launches
    receipt["source_unchanged"] = entry.git_state(root) == state and entry.git_state(HERE.parents[2]) == plan["controller_source"]
    receipt["inputs_unchanged"] = unchanged(records) and unchanged(plan["proof_inputs"])
    receipt["passed"] = ("error" not in receipt and len(receipt["checks"]) == 5 and all(row.get("passed") is True for row in receipt["checks"].values()) and
                         all(row["passed"] for row in receipt["commands"]) and len(launches) == 7 and all(row["passed"] for row in launches) and
                         receipt["source_unchanged"] and receipt["inputs_unchanged"])
    save(out / "consumer-gate.json", receipt)
    print(json.dumps({"gate": str(out / "consumer-gate.json"), "passed": receipt["passed"], "actual_launches": len(launches)}), flush=True)
    return 0 if receipt["passed"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--project", type=Path, required=True); p.add_argument("--expected-cohort", type=Path, required=True)
    p.add_argument("--geometry-gate", type=Path, required=True); p.add_argument("--geometry-gate-sha256", required=True)
    p.add_argument("--output", type=Path, required=True); p.add_argument("--campaign", required=True)
    p = sub.add_parser("run"); p.add_argument("--preparation", type=Path, required=True)
    args = parser.parse_args()
    return prepare(args) if args.action == "prepare" else execute(args)


if __name__ == "__main__":
    raise SystemExit(main())
