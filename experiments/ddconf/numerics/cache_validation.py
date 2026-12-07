#!/usr/bin/env python3
"""Run one bounded y30 cache correctness pilot inside an existing allocation.

No submission, large mesh, MMS, format fallback or tolerance relaxation.
"""
import argparse
import copy
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run as entry


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-controller", type=Path, required=True)
    parser.add_argument("--cache-driver", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    root = entry.DEFAULT_ROOT
    output = args.output.resolve()
    output.relative_to(root)
    if not os.environ.get("CCS_JOB_ID") or os.environ.get("UCX_TLS") != "sm,self":
        parser.error("requires an existing SZ allocation and explicit UCX_TLS=sm,self")
    output.mkdir(parents=True, exist_ok=False)
    source = entry.git_state(root)
    if not source["clean"]:
        raise entry.Invalid("cache correctness pilot requires clean committed source")
    manifest_path, data = entry.load_manifest(root)
    _, files, closure = entry.selected_inputs(root, data, "y30", "ras")
    inputs = entry.input_records(closure + [manifest_path], root)
    built = entry.build_receipt(root, root / "ns_fem", True)
    summary = {"schema_version": 1, "scope": "mesh-cache-dual-input-correctness-pilot", "passed": False,
               "source": source, "solver_build_receipt": entry.file_fingerprint(root / "build/ddconf-build.json"),
               "cache_controller": entry.file_fingerprint(args.cache_controller), "cache_driver": entry.file_fingerprint(args.cache_driver),
               "initial_inputs": inputs, "commands": [], "limitations": ["No PDE speedup claim; no MMS or large-grid conversion."]}

    def invoke(name, command, environment=None, timeout=210):
        rc, error = entry.execute(command, root, environment or os.environ.copy(), output / (name + ".log"), timeout)
        summary["commands"].append({"name": name, "argv": command, "returncode": rc, "error": error,
                                     "log": entry.file_fingerprint(output / (name + ".log"))})
        entry.write_json(output / "validation.json", summary)
        if rc != 0 or error:
            raise entry.Invalid(name + " failed; preserve its raw evidence")

    try:
        controller = [sys.executable, str(args.cache_controller.resolve())]
        driver = ["--driver", str(args.cache_driver.resolve())]
        source_mesh = str(files["mesh"])
        generated = output / "generated"
        invoke("generate", controller + ["generate", *driver, "--source", source_mesh, "--output", str(generated), "--platform", "szcs", "--timeout", "180"])
        source_probe = output / "source-probe"
        invoke("source-probe", controller + ["probe", *driver, "--input", source_mesh, "--format", "exodus", "--ranks", "1", "--output", str(source_probe), "--platform", "szcs", "--timeout", "120"])
        readers = []
        for ranks in (1, 2, 4):
            target = output / ("cache-probe-p" + str(ranks))
            invoke("cache-probe-p" + str(ranks), controller + ["probe", *driver, "--input", str(generated / "topology.h5"), "--format", "hdf5", "--ranks", str(ranks), "--output", str(target), "--platform", "szcs", "--timeout", "120"])
            readers.append(str(target / "probe.json"))
        admission = output / "admission.json"
        invoke("admission", controller + ["admit", "--generation", str(generated / "generation.json"), "--source-probe", str(source_probe / "probe.json"), "--read-probes", *readers, "--output", str(admission)], timeout=30)
        case = copy.deepcopy(data["cases"]["y30"])
        case.update({"mesh": str((generated / "topology.h5").relative_to(root)), "bc_source_mesh": str(files["mesh"].relative_to(root)),
                     "mesh_format": "petsc_hdf5", "mesh_name": "ns_exo_topology", "mesh_cache_admission": str(admission.relative_to(root))})
        data["cases"]["y30-cache"] = case
        selected_manifest = output / "validation-manifest.json"
        entry.write_json(selected_manifest, data)
        entry.selected_inputs(root, data, "y30-cache", "ras")
        campaign = entry.safe_name(output.name + "-solvers", "campaign")
        audits = []
        for name, case_name in (("audit-exodus", "y30"), ("audit-cache", "y30-cache")):
            launch_dir = output / name
            launch_dir.mkdir()
            options = entry.parse_arguments(["run", "--platform", "szcs", "--ranks", "4", "--campaign", campaign,
                                             "--run-id", name, "--case", case_name, "--method", "ras", "--phase", "mesh", "--role", "validation"])
            argv, audit_closure, _ = entry.solver_argv(root, data, options, launch_dir)
            before = entry.input_records(audit_closure + [selected_manifest], root)
            env = os.environ.copy()
            env["DDCONF_RUN_DIR"] = str(launch_dir)
            command = ["bash", str(root / "experiments/ddconf/platforms/launch.sh"), "szcs", "4", str(root / "ns_fem"), *argv, "-bc_audit_only"]
            invoke(name, command, env, timeout=120)
            evidence = entry.launch_evidence(launch_dir, 4)
            dependency = entry.runtime_dependency_match(evidence["evidence"], built)
            unchanged = entry.unchanged_files(before, root)
            text = (output / (name + ".log")).read_text()
            signatures = [line for line in text.splitlines() if line.startswith(("BC_AUDIT ", "WK_AUDIT "))]
            if not signatures or not evidence["passed"] or not dependency["passed"] or not unchanged["passed"]:
                raise entry.Invalid("BC-only audit lacks signatures, actual PETSc or unchanged input evidence")
            audits.append(signatures)
            entry.write_json(launch_dir / "audit-check.json", {"passed": True, "scope": "bc-source-only-no-topology-load", "argv": argv + ["-bc_audit_only"],
                                                              "inputs_before": before, "inputs_unchanged": unchanged, "runtime_dependencies": dependency,
                                                              "launch": entry.file_fingerprint(launch_dir / "launch-evidence.json"), "signatures": signatures})
        if audits[0] != audits[1]:
            raise entry.Invalid("default/explicit BC source audit signatures differ")
        runs = {}
        for run_id, case_name, phase in (("mesh-cache", "y30-cache", "mesh"), ("frozen-exodus", "y30", "linear"), ("frozen-cache", "y30-cache", "linear")):
            command = [sys.executable, str(root / "experiments/ddconf/run.py"), "--manifest", str(selected_manifest), "run", "--platform", "szcs", "--ranks", "4",
                       "--campaign", campaign, "--run-id", run_id, "--case", case_name, "--method", "ras", "--phase", phase, "--role", "validation", "--timeout", "180"]
            if phase == "linear":
                command.append("--frozen-export")
            invoke(run_id, command)
            target = root / "runs/ddconf" / campaign / run_id
            result = entry.read_json(target / "result.json")
            if result.get("passed") is not True:
                raise entry.Invalid("public solver validation failed")
            runs[run_id] = {"path": str(target), "mesh": result["records"]["mesh"][-1], "result": entry.file_fingerprint(target / "result.json")}
        sizes = {(row["mesh"]["fine_cells"], row["mesh"]["fine_dofs"]) for row in runs.values()}
        if sizes != {("8477", "4432")}:
            raise entry.Invalid("y30 cache/free-DOF counts differ from the original input")
        invoke("compare-frozen", [sys.executable, str(root / "experiments/ddconf/numerics/compare_frozen.py"), "--run-dirs", runs["frozen-exodus"]["path"], runs["frozen-cache"]["path"], "--output", str(output / "frozen-comparison.json")], timeout=30)
        launch_paths = sorted(output.rglob("launch-evidence.json")) + sorted((root / "runs/ddconf" / campaign).rglob("launch-evidence.json"))
        if len(launch_paths) != 10:
            raise entry.Invalid("expected ten distinct child launches; observed " + str(len(launch_paths)))
        for path in launch_paths:
            observed = entry.read_json(path)
            if (observed.get("passed") is not True or len(observed.get("hosts", [])) != 1 or
                    any(row.get("transport_environment", {}).get("values", {}).get("UCX_TLS") != "sm,self" for row in observed.get("rank_records", []))):
                raise entry.Invalid("child launch lacks actual same-node sm,self evidence")
        unchanged = entry.unchanged_files(inputs, root)
        if not unchanged["passed"] or entry.git_state(root) != source:
            raise entry.Invalid("original input or source changed during cache validation")
        summary.update({"passed": True, "bc_audits_equal": True, "geometry_admission": entry.file_fingerprint(admission), "runs": runs,
                        "frozen_comparison": entry.file_fingerprint(output / "frozen-comparison.json"),
                        "launch_evidence": [entry.file_fingerprint(path) for path in launch_paths], "inputs_unchanged": unchanged})
    except (OSError, ValueError, KeyError, entry.Invalid) as error:
        summary["error"] = type(error).__name__ + ": " + str(error)
    entry.write_json(output / "validation.json", summary)
    print(json.dumps({"result": str(output / "validation.json"), "passed": summary["passed"]}))
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
