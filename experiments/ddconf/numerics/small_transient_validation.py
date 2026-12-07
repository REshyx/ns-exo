#!/usr/bin/env python3
"""Six real tiny TS runs against a separately pinned application checkout."""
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
entry = module("entry", HERE.parent / "run.py")
batch = module("batch", HERE / "large_batch_audit.py")
audit = batch.audit
rc = module("small_transient_rc_admission", HERE / "rc_small_transient_admission.py")
APP = "551559f4c0081bad3c69f0ac9b3a7b8e1dd6aade"
BINARY = "df6b27f7426718b447794a7ffef25f65bd970e7e8c45fdbfeeb73bfe8235f8ce"
METHODS = ("ras", "hand", "centerline")
LEGACY_COHORT = {"source_commit": APP, "numerical_source_sha256": audit.REVIEWED_NUMERICS,
                 "binary_sha256": BINARY, "actual_libpetsc_sha256": audit.REVIEWED_PETSC}


def require(value, message):
    if not value:
        raise ValueError(message)


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    require(not path.exists(), "New evidence path required: " + str(path))
    path.write_bytes((json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode())


def validate_cohort(pins):
    require(isinstance(pins, dict) and set(pins) == set(LEGACY_COHORT), "Exactly four explicit application identities are required")
    require(re.fullmatch(r"[0-9a-f]{40}", str(pins["source_commit"])) is not None and
            all(audit.SHA.fullmatch(str(pins[key])) for key in pins if key != "source_commit"), "Invalid application identity")
    require(pins["numerical_source_sha256"] in audit.REVIEWED_SOURCE_CONTRACTS and pins["actual_libpetsc_sha256"] == audit.REVIEWED_PETSC,
            "The numerical source and PETSc protocol must be independently reviewed before this gate")
    return pins


def guard(project, pins=None):
    pins = validate_cohort(LEGACY_COHORT if pins is None else pins)
    state = entry.git_state(project)
    built = audit.read(project / "build/ddconf-build.json")
    require(state.get("clean") is True and state.get("commit") == pins["source_commit"] and built.get("passed") is True, "Clean, freshly built pinned source is required")
    require(built["source_files"]["sha256"] == pins["numerical_source_sha256"] and built["executable"]["sha256"] == pins["binary_sha256"] and audit.fingerprint(project / "ns_fem")["sha256"] == pins["binary_sha256"],
            "Unexpected application math/binary identity")
    require(built["dependencies"]["actual_libpetsc"]["sha256"] == pins["actual_libpetsc_sha256"], "Unexpected actual PETSc")
    require(entry.build_receipt(project, project / "ns_fem", True).get("validated") is True, "Current application build closure is invalid")
    return state, built


def owned_module():
    if str(HERE.parent) not in sys.path:
        sys.path.insert(0, str(HERE.parent))
    result = module("small_transient_owned_campaign", HERE.parent / "mesh_stream_campaign.py")
    require(callable(result.OwnedProcesses.snapshot) and callable(result.OwnedProcesses.stop), "Owned cleanup API is incomplete")
    return result


def public_argv(root, manifest, campaign, storage, method, operation="run", profile="controlled"):
    return [sys.executable, str(root / "experiments/ddconf/run.py"), "--root", str(root), "--manifest", str(manifest), operation,
            "--platform", "szcs", "--ranks", "4", "--threads", "1", "--role", "validation", "--campaign", campaign,
            "--run-id", storage + "-" + method + "-steps3", "--experiment", "E3", "--case", "y30-ts-" + storage, "--method", method,
            "--profile", profile, "--phase", "transient", "--composition", "multiplicative", "--coarse-weight", "1", "--timeout", "120", "--", "-ts_max_steps", "3"]


def unchanged(records):
    return all(audit.same_file(record, audit.fingerprint(Path(record["path"]))) for record in records)


def prepare(args):
    root, out = args.project.resolve(), args.output.resolve()
    require(not out.exists() and root in out.parents, "Use a fresh ignored preparation directory inside the small project")
    profile = getattr(args, "profile", "controlled")
    qualification = getattr(args, "rc_qualification", None)
    rc_enabled = rc.selection(profile, qualification)
    pins = dict(LEGACY_COHORT)
    cohort_record = None
    if getattr(args, "expected_cohort", None):
        declaration = audit.read(args.expected_cohort)
        require(declaration.get("schema_version") == 1 and declaration.get("kind") == "ns_exo_reviewed_application_cohort", "Versioned reviewed cohort declaration required")
        pins = declaration["expected_cohort"]
        cohort_record = audit.fingerprint(args.expected_cohort)
    validate_cohort(pins)
    campaign = getattr(args, "campaign", "small-ts-v9-p4-20261120")
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,100}", campaign) is not None, "Invalid fresh campaign name")
    state, built = guard(root, pins)
    owner = owned_module()  # Full imports must pass before reserving outputs or scheduling.
    rc_record = rc.admit(qualification, root, {**pins, "build_receipt_sha256": audit.fingerprint(root / "build/ddconf-build.json")["sha256"]},
                        audit.fingerprint(root / "build/ddconf-build.json"), owner) if rc_enabled else None
    base = audit.read(root / "experiments/ddconf/manifest.json")
    if rc_enabled:
        require(base["profiles"][profile].get("construction_policy") == "rc_graph_preallocation_on" and
                base["profiles"][profile]["argv"] == base["profiles"]["controlled"]["argv"] + ["-wk_rc_preallocate_graph", "true"],
                "RC profile must preserve the complete controlled argv plus the fixed graph flag")
    admission = audit.read(args.admission)
    require(admission.get("passed") is True and admission.get("schema_version") == 2 and admission["verification"]["reader_ranks"] == [1, 2, 4] and
            admission["verification"]["physical"]["counts"]["tetrahedra"] == 8477, "This gate only copies the admitted C5 y30 cache")
    require(audit.same_file(audit.fingerprint(args.cache), admission["cache"]) and args.cache.stat().st_size < 64 * 1024 * 1024, "C5 cache bytes differ or payload is not tiny")
    require(audit.same_file(audit.fingerprint(root / "geometry/y30/fine.e"), admission["source_exodus"]), "Original y30 source differs")
    originals = [audit.fingerprint(args.cache), audit.fingerprint(args.admission)]
    out.mkdir(parents=True)
    cache, cert = out / "topology.h5", out / "admission-c5-copy.json"
    shutil.copyfile(args.cache, cache); shutil.copyfile(args.admission, cert)
    require(audit.same_file(originals[0], audit.fingerprint(cache)) and audit.same_file(originals[1], audit.fingerprint(cert)) and unchanged(originals), "Cache/admission copy was not byte-identical")
    native = copy.deepcopy(base["cases"]["y30"])
    # Packaged 3D coarse-on exercises the hand implementation; it is not a new
    # patient mesh or equal-budget Steiner construction ablation.
    native["coarse_meshes"]["hand"] = native["coarse_meshes"]["coarse-on"]
    cached = copy.deepcopy(native)
    cached.update(mesh=cache.relative_to(root).as_posix(), mesh_format="petsc_hdf5", mesh_name="ns_exo_topology",
                  bc_source_mesh=native["mesh"], mesh_cache_admission=cert.relative_to(root).as_posix())
    data = copy.deepcopy(base)
    data["cases"] = {"y30-ts-exodus": native, "y30-ts-cache": cached}
    manifest = out / "manifest.json"
    save(manifest, data)
    previews = []
    for storage in ("exodus", "cache"):
        for method in METHODS:
            command = public_argv(root, manifest, campaign, storage, method, profile=profile)
            response = subprocess.run(public_argv(root, manifest, campaign, storage, method, "dry-run", profile), cwd=root,
                                      capture_output=True, text=True, check=False)
            require(response.returncode == 0, "Actual APP CLI preview failed: " + response.stderr)
            metadata = json.loads(response.stdout)
            opts = audit.option_map(metadata["argv"])
            require(metadata["source"]["commit"] == pins["source_commit"] and metadata["request"]["ranks"] == 4 and
                    metadata["profile"] == profile and metadata["experiment_id"] == "E3" and metadata["method"] == method and
                    opts["-dt"] == "0.001" and opts["-ts_max_steps"] == "3" and opts["-ksp_max_it"] == "600" and
                    opts["-snes_max_it"] == "20" and opts["-sub_pc_factor_levels"] == "1", "Actual CLI preview differs from the reviewed protocol")
            require(opts.get("-wk_rc_preallocate_graph") == ("true" if rc_enabled else None), "RC flag differs from the selected fixed profile")
            name = storage + "-" + method
            save(out / (name + "-command.json"), command); save(out / (name + "-preview.json"), metadata)
            previews.append({"storage": storage, "method": method, "command": command,
                             "command_receipt": audit.fingerprint(out / (name + "-command.json")), "preview": audit.fingerprint(out / (name + "-preview.json"))})
    inputs, proofs = [manifest], []
    for name in data["cases"]:
        for method in METHODS:
            _, _, closure = entry.selected_inputs(root, data, name, method)
            inputs.extend(closure)
        proofs.extend(entry.case_cache_proof_inputs(root, data["cases"][name]))
    captures = [audit.fingerprint(path) for path in sorted(set(map(Path, inputs)))]
    require(entry.git_state(root) == state and unchanged(captures + originals), "Preparation changed source or inputs")
    result = {"schema_version": 1, "kind": "ns_exo_small_transient_preparation", "passed": True,
              "project": str(root), "source": state, "build": audit.fingerprint(root / "build/ddconf-build.json"), "binary": built["executable"],
              "original_c5_inputs": originals, "copied_cache": audit.fingerprint(cache), "copied_admission": audit.fingerprint(cert),
              "manifest": audit.fingerprint(manifest), "inputs": captures, "proof_inputs": proofs,
              "controller": audit.fingerprint(Path(__file__)), "hand_input_scope": "packaged y30 coarse-on through the 3D hand path; no new geometric ablation",
              "expected_cohort": pins, "expected_cohort_receipt": cohort_record, "campaign": campaign, "planned_runs": previews,
              "startup_import": {"owned_helper": audit.fingerprint(Path(owner.__file__)),
                                 "netcdf_python_helper": audit.fingerprint(HERE.parents[2] / "tools/exodus_netcdf.py")},
              "scope": "preparation only; six TS runs not yet executed"}
    if rc_enabled:
        result.update(profile=profile, rc_qualification=rc_record, rc_admission_helper=audit.fingerprint(Path(rc.__file__)))
    save(out / "preparation.json", result)
    print(json.dumps({"preparation": str(out / "preparation.json"), "passed": True}), flush=True)
    return 0


def execute(args):
    prep = audit.read(args.preparation)
    require(prep.get("passed") is True, "A passed preparation is required")
    root, out = Path(prep["project"]), args.output.resolve()
    require(not out.exists() and root in out.parents and os.environ.get("UCX_TLS") == "tcp,sm,self", "Fresh output and explicit tcp,sm,self required")
    profile = prep.get("profile", "controlled")
    rc_ref = prep.get("rc_qualification")
    rc_enabled = rc.selection(profile, rc_ref["path"] if rc_ref else None)
    pins = prep.get("expected_cohort", LEGACY_COHORT)
    state, built = guard(root, pins)
    require(state == prep["source"] and unchanged(prep["inputs"] + prep["original_c5_inputs"] + [prep["build"], prep["copied_cache"], prep["copied_admission"], prep["controller"]]), "Prepared identities changed")
    campaign = prep.get("campaign", "small-ts-v9-p4-20261120")
    owner = owned_module()
    if rc_enabled:
        rc_current = rc.admit(rc_ref["path"], root, {**pins, "build_receipt_sha256": prep["build"]["sha256"]}, prep["build"], owner)
        require(audit.same_file(rc_current, rc_ref) and unchanged([prep["rc_admission_helper"]]), "RC admission or helper changed after preparation")
    import_records = list(prep.get("startup_import", {}).values())
    if prep.get("expected_cohort_receipt"):
        import_records.append(prep["expected_cohort_receipt"])
    require(unchanged(import_records), "Reviewed cohort/import dependencies changed")
    out.mkdir(parents=True)
    receipt = {"schema_version": 1, "kind": "ns_exo_small_transient_validation", "passed": False,
               "scope": "six tiny three-step storage/method executions, not P128/P256 or complete-field equality",
               "preparation": audit.fingerprint(args.preparation), "controller": audit.fingerprint(Path(__file__)),
               "source": state, "commands": [], "runs": [], "limitations": ["Final norms are diagnostics, not a physical-field equality test.", "3D hand uses the packaged y30 coarse-on input."]}
    plans = {}
    try:
        for storage in ("exodus", "cache"):
            common = {**pins, "build_receipt_sha256": prep["build"]["sha256"],
                      "mesh_format": "exodus" if storage == "exodus" else "petsc_hdf5"}
            if storage == "cache":
                common["final_admission_sha256"] = prep["copied_admission"]["sha256"]
            plan = {"schema_version": 1, "kind": "ns_exo_large_run_audit_plan", "expected_cohort": common,
                    "scaling_layouts": ["4:1x4"], "require_transfer_diagnostics": True, "runs": []}
            for method in METHODS:
                run_id = storage + "-" + method + "-steps3"
                directory = root / "runs/ddconf" / campaign / run_id
                argv = public_argv(root, prep["manifest"]["path"], campaign, storage, method, profile=profile)
                if prep.get("planned_runs"):
                    selected = next(item for item in prep["planned_runs"] if item["storage"] == storage and item["method"] == method)
                    require(selected["command"] == argv and unchanged([selected["command_receipt"], selected["preview"]]), "Command differs from the reviewed actual APP preview")
                start = time.monotonic(); error, cleanup = None, None
                with (out / (run_id + ".log")).open("w") as log:
                    process = subprocess.Popen(argv, cwd=root, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                    owned = owner.OwnedProcesses(process.pid)
                    try:
                        while process.poll() is None:
                            owned.snapshot()
                            if time.monotonic() - start > 145:
                                error = "controller wait exceeded145s; raw retained"
                                break
                            try: process.wait(timeout=.25)
                            except subprocess.TimeoutExpired: pass
                    except (OSError, ValueError, subprocess.SubprocessError) as failure:
                        error = type(failure).__name__ + ": " + str(failure)
                    finally:
                        try:
                            owned.snapshot()
                        except Exception as failure:
                            error = error or "ownership snapshot failed: " + str(failure)
                        if error or process.poll() is None or owned.running():
                            cleanup = owned.stop(process)
                            error = error or "owned descendants outlived public wrapper"
                        if owned.errors:
                            error = error or "local process ownership tracking failed"
                        if cleanup is None:
                            cleanup = {"passed": not owned.errors, "remaining_running": [], "tracking_errors": owned.errors,
                                       "remote_process_exit_independently_verified": False}
                receipt["commands"].append({"run_id": run_id, "argv": argv, "returncode": process.returncode, "error": error, "cleanup": cleanup,
                                            "remote_process_exit_independently_verified": False, "seconds": time.monotonic() - start, "log": audit.fingerprint(out / (run_id + ".log"))})
                expected = {"case": "y30-ts-" + storage, "method": method, "phase": "transient", "profile": profile, "role": "validation", "ranks": 4, "threads_per_rank": 1}
                plan["runs"].append({"id": run_id, "directory": str(directory), "expected": expected})
                print(json.dumps({"run_id": run_id, "returncode": process.returncode, "error": error}), flush=True)
            plans[storage] = plan
        for storage, plan in plans.items():
            plan_path = out / (storage + "-plan.json"); save(plan_path, plan)
            report = batch.audit_plan(plan_path)
            save(out / (storage + "-audit.json"), report)
            for row in report["runs"]:
                receipt["runs"].append(row)
        if rc_enabled:
            receipt.update(profile=profile, rc_qualification=rc_ref, rc_admission_helper=prep["rc_admission_helper"])
            for row in receipt["runs"]:
                try:
                    directory = Path(row["path"])
                    text = rc.bounded_text(directory / "solve.log")
                    result = audit.read(directory / "result.json")
                    row["rc_callback_coverage"] = rc.coverage(text, result.get("records", {}), row.get("method"))
                except (OSError, ValueError, KeyError, TypeError) as error:
                    row["passed"] = False
                    row["rc_callback_coverage"] = {"passed": False, "error": type(error).__name__ + ": " + str(error)}
                    row.setdefault("errors", []).append("RC callback coverage failed: " + str(error))
        pairs = []
        data = audit.read(Path(prep["manifest"]["path"]))
        bc = None
        physical_options = None
        for row in receipt["runs"]:
            require(row.get("mesh", {}).get("fine_cells") == "8477" and row.get("mesh", {}).get("fine_dofs") == "4432", "Actual tiny cells/DOFs changed")
            meta = audit.read(Path(row["path"]) / "run.json")
            source = audit.input_record(meta, meta["mesh_inputs"]["bc_source_mesh"])
            source = {key: source[key] for key in ("bytes", "sha256")}
            boundary = [{"path": value["path"], "bytes": value["bytes"], "sha256": value["sha256"]} for value in meta["inputs"] if value["path"].startswith("cases/boundary/y30/")]
            identity = {"source": source, "boundary_inputs": sorted(boundary, key=lambda value: value["path"])}
            physics = audit.physics_options(audit.option_map(meta["argv"]))
            require((bc is None or bc == identity) and (physical_options is None or physics == physical_options), "BC source/waveforms or controlled physics differ")
            bc, physical_options = identity, physics
            launch = audit.read(Path(row["path"]) / "launch-evidence.json")
            require(launch.get("actual_ranks") == 4 and len(launch.get("hosts", [])) == 1 and launch.get("passed") is True and
                    all(rank["transport_environment"]["values"]["UCX_TLS"] == "tcp,sm,self" for rank in launch["rank_records"]), "Actual ranks/transport are not the declared tiny gate")
        for method in METHODS:
            a, b = [next(row for row in receipt["runs"] if row.get("method") == method and row.get("case") == "y30-ts-" + storage) for storage in ("exodus", "cache")]
            av, bv = audit.finite((a.get("transient") or {}).get("solution_norm")), audit.finite((b.get("transient") or {}).get("solution_norm"))
            pairs.append({"method": method, "exodus_passed": a["passed"], "cache_passed": b["passed"], "end_norm_exodus": av, "end_norm_cache": bv,
                          "absolute_norm_difference_diagnostic_only": abs(av - bv) if av is not None and bv is not None else None, "scope": "no full physical-field or tight solution-equality claim"})
        receipt.update(pairs=pairs, bc_source_and_waveform_identity=bc, shared_physics_options=physical_options,
                       inputs_unchanged=unchanged(prep["inputs"] + prep["original_c5_inputs"] + [prep["build"], prep["controller"]] +
                                                  ([rc_ref, prep["rc_admission_helper"]] if rc_enabled else [])))
        require(entry.git_state(root) == state, "Application source changed")
        receipt["passed"] = (len(receipt["runs"]) == 6 and all(row["passed"] and row.get("snes_checks", {}).get("passed") for row in receipt["runs"]) and
                             all(row["returncode"] == 0 and row["error"] is None for row in receipt["commands"]) and receipt["inputs_unchanged"])
    except (OSError, ValueError, KeyError, TypeError, StopIteration, entry.Invalid) as error:
        receipt["error"] = type(error).__name__ + ": " + str(error)
    save(out / "transient-gate.json", receipt)
    print(json.dumps({"gate": str(out / "transient-gate.json"), "passed": receipt["passed"], "runs": len(receipt["runs"])}), flush=True)
    return 0 if receipt["passed"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--project", type=Path, required=True); p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--admission", type=Path, required=True); p.add_argument("--output", type=Path, required=True)
    p.add_argument("--expected-cohort", type=Path, help="Explicit independently reviewed source/binary/numerics/PETSc declaration; legacy551 is the default")
    p.add_argument("--campaign", default="small-ts-v9-p4-20261120")
    p.add_argument("--profile", choices=("controlled", rc.PROFILE), default="controlled")
    p.add_argument("--rc-qualification", type=Path, help="Exact ROOT-registered actual generic/pair/build admission for the RC-on profile")
    p = sub.add_parser("run")
    p.add_argument("--preparation", type=Path, required=True); p.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    return prepare(args) if args.command == "prepare" else execute(args)


if __name__ == "__main__":
    raise SystemExit(main())
