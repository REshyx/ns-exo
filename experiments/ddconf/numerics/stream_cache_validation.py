#!/usr/bin/env python3
"""One bounded y30 streaming-cache correctness experiment in an allocation.

This controller submits no jobs and changes no numerical options or tolerances.
The raw oracle and exhaustive comparison are distinct from the PETSc producer.
"""
import argparse
import copy
import json
import os
from pathlib import Path
import shutil
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run as entry
import crypto_receipts


def application_context(project=None, expected_cohort=None):
    """Opt-in consumer checkout; legacy local-project behavior stays available."""
    if (project is None) != (expected_cohort is None):
        raise entry.Invalid("An explicit consumer project and reviewed four-pin cohort are required together")
    root = entry.DEFAULT_ROOT if project is None else Path(project).resolve()
    pins, declaration = None, None
    if project is not None:
        # This shared guard checks the reviewed numerical protocol, actual clean
        # Git source, build closure, binary and loader-selected PETSc content.
        import small_transient_validation as reviewed
        value = reviewed.audit.read(expected_cohort)
        if value.get("schema_version") != 1 or value.get("kind") != "ns_exo_reviewed_application_cohort":
            raise entry.Invalid("Versioned independently reviewed application declaration required")
        pins = reviewed.validate_cohort(value["expected_cohort"])
        reviewed.guard(root, pins)
        declaration = entry.file_fingerprint(Path(expected_cohort).resolve())
    return root, pins, declaration


def corrupt_group(group_path, target, mode):
    """Clone one-rank prewrite payload; make one declared data mutation."""
    group = entry.read_json(group_path)
    if group.get("ranks") != 1 or group.get("phase") != "prewrite":
        raise entry.Invalid("Negative fixture needs the original one-rank prewrite stream")
    target.mkdir(parents=True, exist_ok=False)
    manifest = entry.read_json(Path(group["rank_manifests"][0]["path"]))
    for kind in ("E", "I", "L"):
        source = Path(manifest["streams"][kind]["path"])
        destination = target / (kind + ".bin")
        shutil.copyfile(source, destination)
        manifest["streams"][kind]["path"] = str(destination)
    registry = target / "registry.json"
    shutil.copyfile(manifest["registry"]["path"], registry)
    manifest["registry"] = entry.file_fingerprint(registry)
    kind = "L" if mode == "missing-label" else "I" if mode == "bad-facet" else "E"
    path = Path(manifest["streams"][kind]["path"])
    width = {"E": 104, "I": 128, "L": 120}[kind]
    payload = bytearray(path.read_bytes())
    if mode == "missing-label":
        labels = entry.read_json(registry)["labels"]
        label = next(i for i, value in enumerate(labels) if value["name"] == "Face Sets")
        offset = next(i for i in range(0, len(payload), width)
                      if payload[i] == 2 and struct.unpack_from("<I", payload, i + 104)[0] == label)
        del payload[offset:offset + width]
    elif mode == "bad-facet":
        # A finite but different face, with a valid lexicographic key.
        vertices = [list(struct.unpack_from("<3d", payload, 8 + 24 * i)) for i in range(3)]
        vertices[0][0] += .125
        for i, xyz in enumerate(sorted(vertices)):
            struct.pack_into("<3d", payload, 8 + 24 * i, *xyz)
    elif mode in ("changed-coordinate", "wrong-filehash"):
        offset = next(i for i in range(0, len(payload), width) if payload[i] == 0)
        struct.pack_into("<d", payload, offset + 8, struct.unpack_from("<d", payload, offset + 8)[0] + .125)
    elif mode == "ghost-duplicate":
        payload.extend(payload[:width])
    else:
        raise entry.Invalid("Unknown negative fixture: " + mode)
    path.write_bytes(payload)
    if mode != "wrong-filehash":
        manifest["streams"][kind].update(entry.file_fingerprint(path))
        manifest["streams"][kind]["records"] = len(payload) // width
    manifest_path = target / "manifest.json"
    entry.write_json(manifest_path, manifest)
    group["rank_manifests"] = [entry.file_fingerprint(manifest_path)]
    entry.write_json(target / "stream.json", group)
    return target / "stream.json"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-controller", type=Path, required=True)
    parser.add_argument("--cache-driver", type=Path, required=True)
    parser.add_argument("--stream-controller", type=Path, required=True)
    parser.add_argument("--stream-driver", type=Path, required=True)
    parser.add_argument("--geometry-probe", type=Path, required=True)
    parser.add_argument("--exodus-reader", choices=("native", "indexed"), default="native")
    parser.add_argument("--stream-builtin-key-reuse", action="store_true",
                        help="Also generate/sort a same-binary non-reuse baseline before testing reuse")
    parser.add_argument("--native-reference", type=Path,
                        help="Immutable previously accepted native prewrite sorted.json for three-way comparison")
    parser.add_argument("--project", type=Path, help="Separate clean, frozen numerical consumer checkout; requires --expected-cohort")
    parser.add_argument("--expected-cohort", type=Path, help="Reviewed source/numerical-source/binary/actual-PETSc four-pin declaration")
    parser.add_argument("--transport", choices=("sm,self", "tcp,sm,self"), default="sm,self",
                        help="Explicit observed transport environment; historical default stays sm,self")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root, expected_cohort, cohort_declaration = application_context(args.project, args.expected_cohort)
    output = args.output.resolve()
    output.relative_to(root)
    if not os.environ.get("CCS_JOB_ID") or os.environ.get("UCX_TLS") != args.transport:
        parser.error("requires an existing SZ allocation and explicit UCX_TLS=" + args.transport)
    if args.exodus_reader == "indexed" and args.native_reference is None:
        parser.error("indexed pilot requires an immutable native prewrite reference")
    output.mkdir(parents=True, exist_ok=False)
    source = entry.git_state(root)
    controller_source = entry.git_state(entry.DEFAULT_ROOT)
    if not source["clean"] or not controller_source["clean"]:
        raise entry.Invalid("Streaming correctness pilot requires clean committed application and controller source")
    manifest_path, data = entry.load_manifest(root)
    _, files, closure = entry.selected_inputs(root, data, "y30", "ras")
    inputs = entry.input_records(closure + [manifest_path], root)
    built = entry.build_receipt(root, root / "ns_fem", True)
    tools = [args.cache_controller, args.cache_driver, args.cache_driver.parent / "build.json",
             args.stream_controller, args.stream_driver, args.stream_driver.parent / "build.json", args.geometry_probe,
             args.cache_controller.resolve().parents[2] / "verify/cache-geometry-api.cxx",
             args.geometry_probe.parent / "geometry.mk", args.geometry_probe.parent / "geometry-build.log"]
    tool_inputs = [entry.file_fingerprint(path.resolve()) for path in tools]
    if cohort_declaration is not None:
        tool_inputs.append(cohort_declaration)
    summary = {"schema_version": 1, "scope": "streaming-cache-y30-exhaustive-and-frozen-system-pilot", "passed": False,
               "source": source, "solver_build_receipt": entry.file_fingerprint(root / "build/ddconf-build.json"),
               "application_project": str(root), "application_expected_cohort": expected_cohort,
               "application_cohort_declaration": cohort_declaration, "controller_source": controller_source,
               "controller": entry.file_fingerprint(Path(__file__).resolve()),
               "controller_project": str(entry.DEFAULT_ROOT), "transport_environment_requested": args.transport,
               "tool_inputs": tool_inputs, "initial_inputs": inputs, "commands": [],
               "exodus_reader_requested": args.exodus_reader, "stream_builtin_key_reuse_requested": args.stream_builtin_key_reuse,
               "limits": {"stream_bytes_per_rank": 1073741824, "stream_bytes_global": 1073741824,
                          "external_sort_buffer_mib": 128, "external_sort_disk_bytes": 2147483648},
               "limitations": ["Small y30 correctness only; not large-cache admission, PDE scalability or acceleration.",
                               "Reader proofs concern direct HDF5 load; solver repartition/overlap is separately recorded."]}

    def invoke(name, command, environment=None, timeout=210, expected_failure=False):
        rc, error = entry.execute(command, root, environment or os.environ.copy(), output / (name + ".log"), timeout)
        row = {"name": name, "argv": command, "returncode": rc, "error": error,
               "log": entry.file_fingerprint(output / (name + ".log")), "expected_failure": expected_failure}
        summary["commands"].append(row)
        entry.write_json(output / "validation.json", summary)
        if error or (not expected_failure and rc != 0) or (expected_failure and rc not in (1, 2)):
            if expected_failure and rc == 0:
                return True
            raise entry.Invalid(name + " failed outside the declared data-validation outcome")
        if rc == 0 and (name == "oracle" or name.startswith("sort-")):
            native_output = Path(command[command.index("--output") + 1])
            summary["crypto_acceptance"]["validator_operations"].append(crypto_receipts.validator_operation(native_output, summary["crypto_acceptance"]["validator_build"]))
        return rc == 0

    try:
        summary["crypto_acceptance"] = {"passed": False, "sha256_backend": "openssl-evp", "optimization": "O2",
                                         "cache_build": crypto_receipts.build(args.cache_driver.parent / "build.json", "ns_exo_mesh_cache_build"),
                                         "validator_build": crypto_receipts.build(args.stream_driver.parent / "build.json", "ns_exo_mesh_stream_build"),
                                         "cache_groups": [], "validator_operations": []}
        reference_inputs = []
        if args.native_reference is not None:
            native_sorted = entry.read_json(args.native_reference)
            native_group_path = Path(native_sorted["source_stream"]["path"])
            native_generation = native_group_path.parent / "generation.json"
            native_generation_data = entry.read_json(native_generation)
            if (native_sorted.get("role") != "prewrite" or native_sorted.get("format") != "exodus" or native_sorted.get("ranks") != 1 or
                    native_sorted.get("passed") is not True or native_generation_data.get("passed") is not True or
                    native_generation_data.get("source_exodus", {}).get("sha256") != entry.digest(files["mesh"])):
                raise entry.Invalid("Native reference is not the preserved successful same-input prewrite")
            reference_inputs = [entry.file_fingerprint(path) for path in (args.native_reference, native_group_path, native_generation)]
            summary["native_reference_inputs"] = reference_inputs
        inlet_audit = output / "inlet-coverage.json"
        invoke("input-audit", [sys.executable, str(root / "experiments/ddconf/input_audit.py"), "--mesh", str(files["mesh"]),
                               "--bc", str(files["boundary"]), "--check-inlets", "--ranks", "4", "--ranks-per-node", "4",
                               "--node-memory-mb", "8192", "--output", str(inlet_audit)], timeout=120)
        inlet_coverage = entry.read_json(inlet_audit)
        if inlet_coverage.get("checks", {}).get("inlet_coverage", {}).get("passed") is not True:
            raise entry.Invalid("Complete raw inlet field/coordinate coverage did not pass")
        geometry_launch = output / "geometry-api"
        geometry_launch.mkdir()
        environment = os.environ.copy()
        environment["DDCONF_RUN_DIR"] = str(geometry_launch)
        invoke("geometry-api", ["bash", str(root / "experiments/ddconf/platforms/launch.sh"), "szcs", "1", str(args.geometry_probe.resolve()),
                                "-skip_petscrc", "-geometry_input", str(files["mesh"])], environment, timeout=120)
        geometry_evidence = entry.launch_evidence(geometry_launch, 1)
        geometry_dependency = entry.runtime_dependency_match(geometry_evidence["evidence"], built)
        geometry_rows = [dict(item.split("=", 1) for item in line.split()[1:])
                         for line in (output / "geometry-api.log").read_text().splitlines() if line.startswith("CACHE_GEOMETRY_API ")]
        observed_cases = {row["case"]: row for row in geometry_rows if "case" in row}
        if (not geometry_evidence["passed"] or not geometry_dependency["passed"] or
                len(geometry_rows) != 6 or geometry_rows[-1].get("passed") != "1" or
                set(observed_cases) != {"positive", "inverted", "zero", "nonfinite", "source_all_cells"}):
            raise entry.Invalid("Actual PETSc geometry API regression did not complete")
        all_cells = observed_cases["source_all_cells"]
        if any(all_cells.get(key) != value for key, value in {"checked": "8477", "positive": "8477", "null_J_zero": "8477", "zero": "0", "negative": "0", "nonfinite": "0"}.items()):
            raise entry.Invalid("Full-J y30 determinant counts are not all strictly positive")
        summary["geometry_api"] = {"passed": True, "cases": observed_cases, "runtime_dependencies": geometry_dependency,
                                   "launch": entry.file_fingerprint(geometry_launch / "launch-evidence.json")}
        cache = [sys.executable, str(args.cache_controller.resolve())]
        cache_driver = ["--driver", str(args.cache_driver.resolve())]
        stream = [sys.executable, str(args.stream_controller.resolve())]
        stream_driver = ["--driver", str(args.stream_driver.resolve())]
        sort_limits = ["--buffer-mib", "128", "--disk-limit-bytes", "2147483648", "--bucket-bits", "6"]
        def check_implementation(group_path, backend, reuse):
            group = entry.read_json(group_path)
            if args.exodus_reader == "indexed" or args.stream_builtin_key_reuse:
                if (group.get("reader_backend") != backend or group.get("execution", {}).get("reader_backend") != backend or
                        not group.get("execution", {}).get("driver_reports") or
                        any(row.get("reader_backend") != backend for row in group["execution"]["driver_reports"])):
                    raise entry.Invalid("Actual stream backend differs from the requested implementation")
            if args.stream_builtin_key_reuse and (group.get("stream_builtin_key_reuse") is not reuse or
                    any(row.get("stream_builtin_key_reuse") is not reuse for row in group["execution"]["driver_reports"])):
                raise entry.Invalid("Actual builtin key reuse differs from the requested control")
            summary.setdefault("observed_stream_implementations", []).append({"group": entry.file_fingerprint(Path(group_path)), "backend": backend, "builtin_key_reuse": reuse})
            summary["crypto_acceptance"]["cache_groups"].append(crypto_receipts.cache_group(group_path, summary["crypto_acceptance"]["cache_build"]))
        def stream_options(name, reuse=None):
            command = ["--stream", "--scratch", str(output / (name + "-payload")), "--stream-max-bytes", "1073741824",
                       "--stream-total-max-bytes", "1073741824", "--stream-buffer-bytes", "65536"]
            return command + (["--stream-builtin-key-reuse"] if (args.stream_builtin_key_reuse if reuse is None else reuse) else [])
        oracle = output / "oracle"
        invoke("oracle", stream + ["oracle", *stream_driver, "--source", str(files["mesh"]), "--output", str(oracle), *sort_limits], timeout=180)
        conversion_options = ["--exodus-reader", args.exodus_reader] if args.exodus_reader != "native" else []
        builtin_baseline = None
        if args.stream_builtin_key_reuse:
            baseline_generated, builtin_baseline = output / "builtin-baseline-generated", output / "builtin-baseline-sorted"
            invoke("generate-builtin-baseline", cache + ["generate", *cache_driver, "--source", str(files["mesh"]), "--output", str(baseline_generated), "--platform", "szcs", "--timeout", "180", *conversion_options, *stream_options("builtin-baseline", False)])
            baseline_prewrite = entry.read_json(baseline_generated / "generation.json")["prewrite_stream"]["path"]
            check_implementation(baseline_prewrite, args.exodus_reader, False)
            invoke("sort-builtin-baseline", stream + ["sort", *stream_driver, "--input", baseline_prewrite, "--output", str(builtin_baseline), *sort_limits], timeout=180)
        generated = output / "generated"
        invoke("generate", cache + ["generate", *cache_driver, "--source", str(files["mesh"]), "--output", str(generated), "--platform", "szcs", "--timeout", "180", *conversion_options, *stream_options("prewrite")])
        prewrite = Path(entry.read_json(generated / "generation.json")["prewrite_stream"]["path"])
        check_implementation(prewrite, args.exodus_reader, args.stream_builtin_key_reuse)
        prewrite_sorted = output / "prewrite-sorted"
        invoke("sort-prewrite", stream + ["sort", *stream_driver, "--input", str(prewrite), "--output", str(prewrite_sorted), *sort_limits], timeout=180)
        readers = []
        for ranks in (1, 2, 4):
            name = "cache-reader-p" + str(ranks)
            target, sorted_target = output / name, output / (name + "-sorted")
            invoke(name, cache + ["probe", *cache_driver, "--input", str(generated / "topology.h5"), "--format", "hdf5", "--ranks", str(ranks), "--output", str(target), "--platform", "szcs", "--timeout", "120", *stream_options(name)])
            check_implementation(target / "stream.json", "petsc_hdf5", args.stream_builtin_key_reuse)
            invoke("sort-" + name, stream + ["sort", *stream_driver, "--input", str(target / "stream.json"), "--output", str(sorted_target), *sort_limits], timeout=180)
            readers.append(sorted_target / "sorted.json")
        comparison = output / "comparison.json"
        compare_base = stream + ["compare", "--oracle", str(oracle / "sorted.json")]
        for reader in readers:
            compare_base += ["--reader", str(reader)]
        compare_base += ["--expected-reader-ranks", "1,2,4"]
        invoke("compare", compare_base + ["--prewrite", str(prewrite_sorted / "sorted.json"), "--output", str(comparison)], timeout=180)
        if args.native_reference is not None:
            reference_comparison = output / "native-reference-comparison.json"
            invoke("compare-native-reference", compare_base + ["--prewrite", str(args.native_reference.resolve()), "--output", str(reference_comparison)], timeout=180)
            summary["native_reference_comparison"] = entry.file_fingerprint(reference_comparison)
        if builtin_baseline is not None:
            baseline_comparison = output / "builtin-baseline-comparison.json"
            invoke("compare-builtin-baseline", compare_base + ["--prewrite", str(builtin_baseline / "sorted.json"), "--output", str(baseline_comparison)], timeout=180)
            summary["builtin_baseline"] = {"generation": entry.file_fingerprint(output / "builtin-baseline-generated/generation.json"),
                                           "sorted": entry.file_fingerprint(builtin_baseline / "sorted.json"), "comparison": entry.file_fingerprint(baseline_comparison)}
        admission = output / "admission.json"
        invoke("admit", stream + ["admit", "--comparison", str(comparison), "--generation", str(generated / "generation.json"), "--output", str(admission)], timeout=90)
        admitted = entry.check_cache_admission(root, admission, {"mesh": generated / "topology.h5", "bc_source": files["mesh"]})
        entry.check_cache_reader_rank(admitted, 4)
        try:
            entry.check_cache_reader_rank(admitted, 128)
        except entry.Invalid:
            summary["unproven_rank_128_rejected"] = True
        else:
            raise entry.Invalid("A P4 cache proof incorrectly admitted P128")
        negatives = []
        negative_codes = {"missing-label": {"boundary_coverage"},
                          # The E-face coverage check precedes missing-I-face validation:
                          # changing I can expose an unlabelled degree-one original face.
                          "bad-facet": {"boundary_coverage", "bad_incidence", "incidence_entity_mismatch", "nonmanifold_incidence", "nonmanifold_geometry", "degenerate_geometry"},
                          "changed-coordinate": {"label_entity_mismatch", "noncanonical_record"},
                          "ghost-duplicate": {"duplicate_owned_entity"}, "wrong-filehash": {"input_hash_mismatch"}}
        for mode in ("missing-label", "bad-facet", "changed-coordinate", "ghost-duplicate", "wrong-filehash"):
            group = corrupt_group(prewrite, output / ("negative-" + mode), mode)
            target = output / ("negative-" + mode + "-sorted")
            sorted_ok = invoke("negative-sort-" + mode, stream + ["sort", *stream_driver, "--input", str(group), "--output", str(target), *sort_limits], timeout=180, expected_failure=True)
            failure_path = target / "failure.json"
            if sorted_ok or not failure_path.is_file() or summary["commands"][-1]["returncode"] != 1:
                raise entry.Invalid("Modified stream lacks its expected native data rejection: " + mode)
            failure = entry.read_json(failure_path)
            if (failure.get("schema_version") != 1 or failure.get("kind") != "ns_exo_mesh_stream_driver_failure" or
                    failure.get("passed") is not False or failure.get("partial_retained") is not True or
                    failure.get("error_code") not in negative_codes[mode]):
                raise entry.Invalid("Negative control failed for an unexpected reason: " + mode)
            negatives.append({"mutation": mode, "rejected": True, "rejected_at": "sort", "error_code": failure["error_code"],
                              "diagnostic": entry.file_fingerprint(failure_path), "group": entry.file_fingerprint(group)})
        summary["negative_controls"] = negatives
        case = copy.deepcopy(data["cases"]["y30"])
        case.update({"mesh": str((generated / "topology.h5").relative_to(root)), "bc_source_mesh": str(files["mesh"].relative_to(root)),
                     "mesh_format": "petsc_hdf5", "mesh_name": "ns_exo_topology", "mesh_cache_admission": str(admission.relative_to(root))})
        data["cases"]["y30-stream-cache"] = case
        selected_manifest = output / "validation-manifest.json"
        entry.write_json(selected_manifest, data)
        entry.selected_inputs(root, data, "y30-stream-cache", "ras")
        proof_inputs = entry.case_cache_proof_inputs(root, case)
        campaign = entry.safe_name(output.name + "-solvers", "campaign")
        audits = []
        for name, case_name in (("audit-exodus", "y30"), ("audit-cache", "y30-stream-cache")):
            launch_dir = output / name
            launch_dir.mkdir()
            options = entry.parse_arguments(["run", "--platform", "szcs", "--ranks", "4", "--campaign", campaign,
                                             "--run-id", name, "--case", case_name, "--method", "ras", "--phase", "mesh", "--role", "validation"])
            argv, audit_closure, _ = entry.solver_argv(root, data, options, launch_dir)
            before = entry.input_records(audit_closure + [selected_manifest], root)
            env = os.environ.copy()
            env["DDCONF_RUN_DIR"] = str(launch_dir)
            invoke(name, ["bash", str(root / "experiments/ddconf/platforms/launch.sh"), "szcs", "4", str(root / "ns_fem"), *argv, "-bc_audit_only"], env, timeout=120)
            evidence = entry.launch_evidence(launch_dir, 4)
            dependency = entry.runtime_dependency_match(evidence["evidence"], built)
            unchanged = entry.unchanged_files(before, root)
            signatures = [line for line in (output / (name + ".log")).read_text().splitlines() if line.startswith(("BC_AUDIT ", "WK_AUDIT "))]
            if not signatures or not evidence["passed"] or not dependency["passed"] or not unchanged["passed"]:
                raise entry.Invalid("BC-only audit lacks signatures, actual PETSc or unchanged inputs")
            audits.append(signatures)
            entry.write_json(launch_dir / "audit-check.json", {"passed": True, "scope": "bc-source-only-no-topology-load", "argv": argv + ["-bc_audit_only"],
                                                              "inputs_before": before, "inputs_unchanged": unchanged, "runtime_dependencies": dependency,
                                                              "launch": entry.file_fingerprint(launch_dir / "launch-evidence.json"), "signatures": signatures})
        if audits[0] != audits[1]:
            raise entry.Invalid("Default and explicit BC source audit signatures differ")
        bc_equivalence = output / "bc-equivalence.json"
        entry.write_json(bc_equivalence, {"schema_version": 1, "passed": True, "scope": "complete_inlet_coverage_and_bc_source_equivalence",
                                         "source_exodus": entry.file_fingerprint(files["mesh"]), "inlet_coverage": entry.file_fingerprint(inlet_audit),
                                         "checks": {"all_inlet_coordinates_and_fields_finite_exact": True, "bc_audits_equal": True},
                                         "default_audit": entry.file_fingerprint(output / "audit-exodus/audit-check.json"),
                                         "explicit_audit": entry.file_fingerprint(output / "audit-cache/audit-check.json")})
        summary["bc_equivalence"] = entry.file_fingerprint(bc_equivalence)
        runs = {}
        for run_id, case_name, phase in (("mesh-cache", "y30-stream-cache", "mesh"), ("frozen-exodus", "y30", "linear"), ("frozen-cache", "y30-stream-cache", "linear")):
            command = [sys.executable, str(root / "experiments/ddconf/run.py"), "--manifest", str(selected_manifest), "run", "--platform", "szcs", "--ranks", "4",
                       "--campaign", campaign, "--run-id", run_id, "--case", case_name, "--method", "ras", "--phase", phase, "--role", "validation", "--timeout", "180"]
            if phase == "linear":
                command.append("--frozen-export")
            invoke(run_id, command)
            target = root / "runs/ddconf" / campaign / run_id
            result = entry.read_json(target / "result.json")
            if result.get("passed") is not True:
                raise entry.Invalid("Public solver validation failed")
            runs[run_id] = {"path": str(target), "mesh": result["records"]["mesh"][-1], "result": entry.file_fingerprint(target / "result.json")}
        if {(row["mesh"]["fine_cells"], row["mesh"]["fine_dofs"]) for row in runs.values()} != {("8477", "4432")}:
            raise entry.Invalid("y30 cache/free-DOF counts differ from the original input")
        invoke("compare-frozen", [sys.executable, str(root / "experiments/ddconf/numerics/compare_frozen.py"), "--run-dirs", runs["frozen-exodus"]["path"], runs["frozen-cache"]["path"], "--output", str(output / "frozen-comparison.json")], timeout=30)
        launch_paths = sorted(output.rglob("launch-evidence.json")) + sorted((root / "runs/ddconf" / campaign).rglob("launch-evidence.json"))
        expected_launches = 11 if args.stream_builtin_key_reuse else 10
        if len(launch_paths) != expected_launches:
            raise entry.Invalid("Expected " + str(expected_launches) + " distinct child launches; observed " + str(len(launch_paths)))
        for path in launch_paths:
            observed = entry.read_json(path)
            if (observed.get("passed") is not True or len(observed.get("hosts", [])) != 1 or not observed.get("rank_records") or
                    any(row.get("transport_environment", {}).get("values", {}).get("UCX_TLS") != args.transport for row in observed["rank_records"])):
                raise entry.Invalid("Child launch lacks actual same-node " + args.transport + " evidence")
        unchanged, proofs_unchanged = entry.unchanged_files(inputs, root), entry.unchanged_files(proof_inputs, root)
        tools_unchanged, references_unchanged = entry.unchanged_files(tool_inputs, root), entry.unchanged_files(reference_inputs, root)
        if (not all(row["passed"] for row in (unchanged, proofs_unchanged, tools_unchanged, references_unchanged)) or
                entry.git_state(root) != source or entry.git_state(entry.DEFAULT_ROOT) != controller_source):
            raise entry.Invalid("Input, proof, tool or source changed during validation")
        if (len(summary["crypto_acceptance"]["cache_groups"]) != 4 + int(args.stream_builtin_key_reuse) or
                len(summary["crypto_acceptance"]["validator_operations"]) != 5 + int(args.stream_builtin_key_reuse)):
            raise entry.Invalid("Successful native EVP operation/rank identities are incomplete")
        summary["crypto_acceptance"]["passed"] = True
        summary.update({"passed": True, "bc_audits_equal": True, "geometry_admission": entry.file_fingerprint(admission), "runs": runs,
                        "proof_inputs": proof_inputs, "proofs_unchanged": proofs_unchanged, "tools_unchanged": tools_unchanged, "native_references_unchanged": references_unchanged,
                        "frozen_comparison": entry.file_fingerprint(output / "frozen-comparison.json"),
                        "launch_evidence": [entry.file_fingerprint(path) for path in launch_paths], "inputs_unchanged": unchanged})
    except (OSError, ValueError, KeyError, TypeError, StopIteration, entry.Invalid) as error:
        summary["error"] = type(error).__name__ + ": " + str(error)
    entry.write_json(output / "validation.json", summary)
    print(json.dumps({"result": str(output / "validation.json"), "passed": summary["passed"]}))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
