"""Compare same-layout first frozen Jacobian assembly in two terminal 37M jobs."""
import argparse
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re

from large_run_audit import bench_records, option_map


def require(value, message):
    if not value:
        raise ValueError(message)


def normalize_argv(run, graph):
    args = run["argv"][:]
    switch = "-wk_rc_preallocate_graph"
    require(args.count(switch) == int(graph), "Unexpected graph policy")
    if graph:
        i = args.index(switch)
        require(args[i+1] == "true", "Graph switch is disabled")
        del args[i:i+2]
    physical = {i["path"]: (i["bytes"], i["sha256"]) for i in run["inputs"]}
    for i, word in enumerate(args):
        if not word.startswith(("/", ":/")):
            continue
        path = word.lstrip(":")
        flag = args[i-1]
        if flag in ("-options_view_file", "-log_view"):
            expected = "options.txt" if flag == "-options_view_file" else "petsc.log"
            require(PurePosixPath(path).name == expected, "Unknown PETSc output")
            args[i] = expected
        else:
            matches = [v for k, v in physical.items() if path == k or path.endswith("/"+k)]
            require(len(matches) == 1, "Missing or ambiguous physical input for " + flag)
            args[i] = list(matches[0])
    return args


def parse_run(paths, graph):
    run_bytes, log_bytes, native_bytes = [Path(p).read_bytes() for p in paths]
    run = json.loads(run_bytes)
    job, = json.loads(native_bytes)["data"]["successData"]
    require(job["state"] in ("SUCCEEDED", "FAILED") and job["currentOperation"] == "EMPTY", "Missing native terminal")
    require(run["phase"] == "linear" and run["status"] in ("completed", "passed", "failed")
            and run["source"]["clean"] and run["source"] == run["source_after"], "Expected a closed frozen run")
    require(run["profile"] == ("controlled_rc_graph" if graph else "controlled"), "Wrong public profile")
    require(run["runtime_identity"]["status"] == "known" and run["dependencies"]["actual_libpetsc"]["exists"], "Unknown runtime")
    options = option_map(run["argv"])
    directory = PurePosixPath(options["-options_view_file"]).parent
    require(directory.name == run["run_id"] and PurePosixPath(options["-log_view"].lstrip(":")).parent == directory,
            "Wrong public run directory")
    log = log_bytes.decode("utf-8")
    records = bench_records(log)
    system, = records["system"]
    linear, = records["linear"]
    mesh, = records["mesh"]
    require(mesh["fine_cells"] == "37563960" and mesh["fine_dofs"] == "23151328", "Wrong fine problem")
    ijac = re.findall(r"^\s*\[timing [^\]]+\] IJacobian ([0-9]+\.[0-9]+)s\s*$", log, re.M)
    require(len(ijac) == 1, "Expected one completed first Jacobian callback")
    assembly = float(system["assembly_s"])
    jacobian = float(ijac[0])
    require(math.isfinite(assembly) and 0 < jacobian <= assembly, "Unusable assembly clocks")
    graph_rows = records.get("rc_graph_preallocation", [])
    require(len(graph_rows) == int(graph), "Inconsistent graph instrumentation")
    if graph:
        event = graph_rows[0]
        require(event["enabled"] == event["callback"] == event["union_performed"] == "1"
                and event["matrix"] == "JacP" and int(event["added_unique_entries"]) > 0, "Missing graph expansion")
    true_residual, target = float(linear["true_residual"]), float(linear["target"])
    require(math.isfinite(true_residual) and target > 0 and math.isfinite(target), "Invalid residual values")
    native_hosts = [n["execNode"] for group in job.get("resGroups", []) for n in group.get("nodeResUsages", [])]
    proofs = {name: {"path": str(directory / name), "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
              for name, raw in (("run.json", run_bytes), ("solve.log", log_bytes))}
    result = {"job": str(job["jobId"]), "state": job["state"], "exits": [job["exitCode"], job["jobExitCode"]],
              "native_hosts": native_hosts, "native_raw_sha256": hashlib.sha256(native_bytes).hexdigest(),
              "source_commit": run["source"]["commit"], "executable": run["executable"], "actual_process_exit": run["process_exit"],
              "originals": proofs, "mesh": mesh, "system": system, "first_jacobian_seconds": jacobian,
              "frozen_assembly_seconds": assembly, "graph_preallocation": graph_rows, "linear": linear,
              "observed_true_residual_within_target": true_residual <= target}
    physical = {i["path"]: [i["bytes"], i["sha256"]] for i in run["inputs"] if i["path"].startswith(("cases/", "geometry/"))}
    cache = [i for i in run["inputs"] if i["path"] == run["mesh_inputs"]["mesh"]]
    require(len(cache) == 1 and run["mesh_inputs"]["mesh_format"] == "petsc_hdf5", "Missing selected topology cache")
    policy = {"case": run["case"], "method": run["method"], "layout": run["request"], "composition": run["composition"],
              "physical_inputs": physical, "topology_cache": [cache[0]["bytes"], cache[0]["sha256"]],
              "coarse_weight": run["coarse_weight"], "libpetsc": run["dependencies"]["actual_libpetsc"]["sha256"],
              "runtime": run["runtime_identity"]["fingerprint_sha256"], "argv": normalize_argv(run, graph)}
    return result, policy


def compare(baseline, candidate):
    first, policy = parse_run(baseline, False)
    second, other = parse_run(candidate, True)
    differing = [k for k in policy if policy[k] != other[k]]
    require(not differing, "Different study settings: " + ", ".join(differing))
    require(first["mesh"] == second["mesh"], "Different mesh layout")
    for k in ("t", "shift", "rhs_norm", "jacobian_probe_norm"):
        require(math.isclose(float(first["system"][k]), float(second["system"][k]), rel_tol=1e-12, abs_tol=1e-14),
                "Frozen system scalar differs: " + k)
    return {"kind": "ns_exo_same_layout_frozen_assembly_comparison", "scope": "Observed first-callback and frozen-system assembly clocks; one job per build.",
            "method": policy["method"], "ranks": policy["layout"]["ranks"], "matching_physical_inputs": policy["physical_inputs"],
            "matching_cache_bytes_sha256": policy["topology_cache"], "matching_libpetsc_sha256": policy["libpetsc"],
            "matching_runtime_fingerprint": policy["runtime"], "baseline": first, "preallocated": second,
            "observed_first_jacobian_time_ratio": first["first_jacobian_seconds"]/second["first_jacobian_seconds"],
            "observed_frozen_assembly_time_ratio": first["frozen_assembly_seconds"]/second["frozen_assembly_seconds"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("baseline", "candidate"):
        parser.add_argument("--" + name, nargs=3, metavar=("RUN", "SOLVE_LOG", "TERMINAL_NATIVE"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = compare(args.baseline, args.candidate)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
