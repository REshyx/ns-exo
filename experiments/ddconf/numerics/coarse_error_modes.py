"""Measure the same post-RAS error before and after one 1D or 3D coarse correction."""
import argparse
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import run as entry
from large_run_audit import check_linear
from suite import executable_and_launcher, fresh, read_records, run, save


SCOPE = "single-coarse-correction-after-shared-RAS"
STEPS = [0, 2]
METRICS = ("axial", "transverse", "pressure", "residual")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def identity(path):
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": entry.digest(path)}


def settings(manifest, case, stage, paths, output):
    root = entry.DEFAULT_ROOT
    shared = entry.profile_argv(manifest, "controlled_rc_graph")
    changes = {"-ts_max_steps": "3"}
    if stage != "capture":
        # Only the diagnostic reference solve needs the tighter tolerance.
        changes.update({"-ksp_rtol": "1e-11", "-ksp_atol": "1e-13", "-ksp_max_it": "900"})
    for name, value in changes.items():
        require(shared.count(name) == 1, "Ambiguous controlled option " + name)
        shared[shared.index(name) + 1] = value
    flags = ["-skip_petscrc", *shared, "-mesh", str(root / case["mesh"]),
             "-bc_config", str(root / case["boundary"]),
             "-bench_composition", "multiplicative", "-bench_coarse_weight", "1",
             "-bench_snapshot_dir", str(paths["snapshots"]),
             "-bench_snapshot_steps", ",".join(map(str, STEPS)),
             "-options_view_file", str(output / "options.txt"),
             "-log_view", ":" + str(output / "petsc.log")]
    if stage == "hand":
        flags.extend(["-mesh_coarse", str(root / case["coarse_meshes"]["coarse-on"]),
                      "-mesh_coarse_repart", "wrap"])
    else:
        flags.extend(["-centerline", str(root / case["graph"]), "-centerline_full_pressure"])
    if stage == "capture":
        return flags + ["-bench_phase", "transient"]
    return flags + ["-bench_phase", "linear", "-bench_replay",
                    "-bench_error_dir", str(paths["reference"]),
                    "-bench_error_graph", str(root / case["graph"]),
                    "-bench_correction_dir", str(output)]


def measured(log, stage, command):
    records = entry.records_from_text(log)
    checks, errors = check_linear(records.get("linear", []), entry.option_map(command))
    require(not errors, str(errors))
    transient = None
    if stage == "capture":
        accepted = entry.accept_solver(records, "transient", command, 0)
        transient = accepted["transient"]
        require(accepted["passed"] and transient and int(transient["accepted"]) == 3
                and int(transient["rejected"]) == 0
                and math.isclose(float(transient["time"]), .003, rel_tol=0, abs_tol=1e-15),
                "Incomplete capture trajectory")
    elif stage == "centerline":
        require(len(checks) == len(STEPS), "Missing tightly converged reference solutions")
    else:
        require(not checks, "The hand reader solved an additional reference system")
    meshes = records.get("mesh", [])
    require(len(meshes) == 1 and len(meshes[0]["fine_layout"]) == 16, "Missing fine layout")
    event = "BENCH snapshot_write" if stage == "capture" else "BENCH snapshot_read"
    snapshots = read_records(log, event)
    require([row["step"] for row in snapshots] == STEPS, "Unexpected snapshot indices")
    require(all(row["t"] > 0 and row["shift"] > 0 for row in snapshots)
            and snapshots[1]["t"] > snapshots[0]["t"], "Unexpected snapshot times or shifts")
    metrics = read_records(log, "BENCH coarse_error")
    if stage != "capture":
        require([row["step"] for row in metrics] == STEPS, "Missing coarse updates")
        for row in metrics:
            norms = [row[f"{metric}_{window}"] for metric in METRICS for window in ("before", "after")]
            require(all(math.isfinite(value) and value >= 0 for value in norms)
                    and 0 <= row["reference_rel"] <= 1e-8, "Invalid error decomposition")
    return {"snapshot": snapshots, "metrics": metrics, "linear_checks": checks,
            "fine_layout": meshes[0]["fine_layout"], "transient": transient}


def run_case(args, manifest, name, launcher, runs, result):
    root = entry.DEFAULT_ROOT
    case = manifest["cases"][name]
    directory = args.output / name
    directory.mkdir()
    paths = {key: directory / key for key in ("snapshots", "reference")}
    for path in paths.values():
        path.mkdir()
    inputs = set()
    for method in ("centerline", "coarse-on"):
        _, _, closure = entry.selected_inputs(root, manifest, name, method)
        inputs.update(closure)
    result["inputs"] = entry.input_records(sorted(inputs), root)
    stages, artifacts = result["stages"], result["shared_artifacts"]
    before = None
    for stage in ("capture", "centerline", "hand"):
        output = directory / stage
        output.mkdir()
        flags = settings(manifest, case, stage, paths, output)
        receipt, log = run(launcher + flags, output, "solver", timeout=args.timeout)
        runs.append({"case": name, "stage": stage, "command": receipt["argv"], "exit": receipt["exit"],
                     "launch": receipt["launch_evidence_path"]})
        require(receipt["exit"] == 0, f"{name}/{stage} exited {receipt['exit']}")
        launch = receipt["launch_evidence"]
        require(launch and launch["passed"] and launch["actual_ranks"] == args.ranks, "Missing MPI ranks")
        report = measured(log, stage, flags)
        if stage == "capture":
            files = [paths["snapshots"] / f"step_{step}.bin" for step in STEPS]
            artifacts["matrices_and_rhs"] = [identity(path) for path in files]
        else:
            captured = stages["capture"]
            require(report["snapshot"] == captured["snapshot"] and report["fine_layout"] == captured["fine_layout"],
                    "Snapshot stage, physical time, shift or fine layout changed")
            files = [output / f"step_{step}-{field}.bin" for step in STEPS
                     for field in ("solution", "x", "y", "z", "component")]
            common = [[row["reference_rel"], *[row[f"{metric}_before"] for metric in METRICS]]
                      for row in report["metrics"]]
            if stage == "centerline":
                before = common
                artifacts["reference_RAS_and_residual"] = [
                    identity(paths["reference"] / f"step_{step}.bin") for step in STEPS]
            else:
                require(common == before, "Readers disagree on the error before coarse correction")
        require(all(path.stat().st_size > 0 for path in files), "Empty numerical output")
        report["products"] = [identity(path) for path in files]
        stages[stage] = report
    for group in artifacts.values():
        require(all(identity(Path(ref["path"])) == ref for ref in group), "A shared artifact changed")
    require(entry.unchanged_files(result["inputs"], root)["passed"], "Physical inputs changed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--ranks", type=int, required=True)
    parser.add_argument("--platform", choices=("local", "dawn", "szcs"), required=True)
    parser.add_argument("--cases", nargs="+", choices=("y30", "y65"), default=["y30", "y65"])
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--executable")
    args = parser.parse_args()
    require(args.ranks >= 1 and args.timeout > 0 and len(args.cases) == len(set(args.cases)), "Invalid request")
    args.output = args.output.resolve()
    fresh(args.output)
    result = {"schema_version": 1, "experiment_id": "E7", "scope": SCOPE, "passed": False,
              "runs": [], "cases": {}, "errors": []}
    try:
        _, launcher = executable_and_launcher(args)
        manifest = entry.read_json(entry.DEFAULT_ROOT / "experiments/ddconf/manifest.json")
        for name in args.cases:
            case = {"passed": False, "stages": {}, "shared_artifacts": {}}
            result["cases"][name] = case
            try:
                run_case(args, manifest, name, launcher, result["runs"], case)
                case["passed"] = True
            except (OSError, ValueError, KeyError) as exc:
                case["error"] = str(exc)
                result["errors"].append(f"{name}: {exc}")
            save(args.output / "result.json", result)
        result["passed"] = all(case["passed"] for case in result["cases"].values())
    except (OSError, ValueError, KeyError) as exc:
        result["errors"].append(str(exc))
    save(args.output / "result.json", result)
    print(json.dumps({"passed": result["passed"], "runs": len(result["runs"]), "errors": result["errors"]}))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
