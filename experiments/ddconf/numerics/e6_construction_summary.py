"""Read a terminal E6 construction run and recompute geometry comparisons from its products."""
import argparse
import hashlib
import itertools
import json
from pathlib import Path, PurePosixPath

from e6_geometry import quantiles, require


class Originals:
    def __init__(self, index):
        self.index = None
        if index:
            files = json.loads(Path(index).read_bytes())["files"]
            self.index = {item["remote_path"]: item for item in files}
            require(len(self.index) == len(files), "Duplicate archive path")

    def read(self, path, reference=None):
        path = str(path)
        mapped = self.index[path] if self.index is not None else None
        raw = Path(mapped["archive_path"] if mapped else path).read_bytes()
        proof = {"path": path, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
        if mapped:
            require(all(proof[k] == mapped[k] for k in ("bytes", "sha256")), "Archive mismatch: " + path)
        require(reference is None or reference == proof, "Original reference changed: " + path)
        return raw, proof

    def document(self, path, reference=None):
        raw, proof = self.read(path, reference)
        return json.loads(raw), proof


def read_method(files, directory, record):
    mesh = record["output"]
    files.read(mesh["path"], mesh)
    raw_ref = record["raw_backend_output"]
    raw, _ = files.document(raw_ref["path"], raw_ref)
    inputs = record["input"]
    point_ref = inputs["point_file"]
    table, _ = files.read(point_ref["path"], point_ref)
    points = [tuple(map(float, line.split())) for line in table.splitlines()]
    lookup = {p: i for i, p in enumerate(points)}
    permutation = [lookup[tuple(p)] for p in raw["points"]]
    require(sorted(permutation) == list(range(len(points))) and len(lookup) == len(points), "Point bijection failed")
    cells = {tuple(sorted(permutation[v] for v in tet)) for tet in raw["tetrahedra"]}
    require(len(cells) == len(raw["tetrahedra"]) == record["exodus"]["tetrahedra"], "Cell count changed")
    edges = {pair for tet in cells for pair in itertools.combinations(tet, 2)}
    backend_ref = inputs["backend_input"]
    text, _ = files.read(backend_ref["path"], backend_ref)
    lines = text.splitlines()
    n, f, s = map(int, lines[0].split())
    require(n == len(points) and len(lines) == 1+n+f+s and lines[1:1+n] == table.splitlines(), "Backend input differs")
    segments = {tuple(sorted(map(int, line.split()))) for line in lines[1+n+f:]}
    require(len(segments) == s == inputs["segment_count"], "Prescribed segment count changed")
    require(record["exodus"]["all_elem_side_markers_reconstructed"] and record["exodus"]["coordinate_and_field_bits_equal"]
            and record["inlet_shape_flux"]["passed"], "Output admission differs")
    rows, _ = files.document(directory / "quality-rows.json")
    quality = record["audit"]["quality"]
    require(len(rows) == len(cells) == quality["tetrahedra"], "Quality count differs")
    keys = ("mean_ratio", "minimum_dihedral_degrees", "radius_edge")
    distributions = {k: quantiles([row[k] for row in rows]) for k in keys}
    require(all(distributions[k] == quality["distributions"][k] for k in keys), "Cell quality quantiles differ")
    below_one = sum(row["minimum_dihedral_degrees"] < 1. for row in rows)
    require(below_one == quality["sliver_counts"]["minimum_dihedral_below_1_degree"], "Sliver count differs")
    audit_time, _ = files.document(directory / "audit-tetgen-timing.json")
    require(audit_time["passed"] and len(edges) == record["audit"]["mesh_edges"], "Audit mismatch")
    metrics = {"coarse_vertices": len(points), "surface_vertices": inputs["surface_points"], "coarse_tetrahedra": len(cells),
               "predicted_free_dof": record["free_dof"]["input_derived_prediction"], "actual_petsc_free_dof": record["free_dof"]["actual_petsc"],
               "output": mesh, "point_file": point_ref, "surface_sha256": inputs["PLC_signature"], "quality_distributions": distributions,
               "minimum_dihedral_below_1_degree": below_one, "nonnested_scalar_hat": record["nonnested"],
               "tetgen_kernel_seconds": raw["tetgen_kernel_wall_s"], "tetgen_process_hwm_kib": record["backend_hwm_kib"],
               "geometry_audit_seconds": audit_time["wall_s"], "centroid_coverage": record["audit"]["cell_centroid_source_coverage"]}
    return metrics, (cells, edges, segments)


def summarize(files, plan_path, native_path):
    plan, plan_ref = files.document(plan_path)
    directory = PurePosixPath(plan_path).parent / "products"
    run, run_ref = files.document(directory / "run.json")
    result, result_ref = files.document(directory / "result.json")
    native, native_ref = files.document(native_path)
    jobs = native["data"]["successData"]
    terminal_states = {"SUCCEEDED", "FAILED", "CANCELLED", "CANCELED", "TIMEOUT", "TERMINATED"}
    require(len(jobs) == 1 and jobs[0]["currentOperation"] == "EMPTY" and jobs[0]["state"] in terminal_states,
            "Expected a terminal native job")
    job = jobs[0]
    native_ok = job["state"] == "SUCCEEDED" and [job["exitCode"], job["jobExitCode"]] == [0, 0]
    allocation = run["allocation"]
    require(result["allocation"] == allocation and allocation["job_env"]["CCS_JOB_ID"] == str(job["jobId"])
            and len(allocation["affinity"]) == 1 and all(t == "1" for t in allocation["threads"].values()),
            "Expected this rank on its recorded single-core allocation")
    require(run["code"] == plan["code"] and run["driver"] == plan["driver"] and run["code"]["git_clean"], "Wrong source or driver")
    require(result["solve_passed"] is None and result["fe_admission_passed"] is None, "Unexpected experiment scope")
    planned = [(x["case"], x["budget"], x["method"]) for x in plan["rows"]]
    executed = [(x["case"], x["budget"], x["method"]) for x in result["rows"]]
    require(planned[:len(executed)] == executed and len(set(planned)) == len(planned), "Planned order differs")
    require((len(planned), len(executed), len(planned)-len(executed)) ==
            (result["expected_rows"], result["executed_rows"], result["unexecuted_rows"]), "Incomplete accounting")
    output, mechanisms, meshes = [], [], {}
    for identity, brief in zip(executed, result["rows"]):
        case, budget, method = identity
        group = directory / case / ("K" + str(budget))
        row, row_ref = files.document(group / method / "construction.json")
        require(all(row.get(k) == v for k, v in brief.items()), "Result differs from its method record")
        current = {"case": case, "budget": budget, "method": method, "generation_passed": row["generation_passed"],
                   "error": row.get("error"), "record": row_ref}
        if row["generation_passed"]:
            metrics, mesh = read_method(files, group / method, row)
            current.update(metrics)
            meshes[identity] = (metrics, mesh)
        elif "backend_points" in row:
            current["observed_backend_points"] = row["backend_points"]
        output.append(current)
        if method == "E" and (case, budget, "P") in meshes and identity in meshes:
            p, (p_tets, p_edges, p_segments) = meshes[(case, budget, "P")]
            e, (e_tets, e_edges, segments) = meshes[identity]
            require(not p_segments and p["point_file"] == e["point_file"] and p["surface_sha256"] == e["surface_sha256"], "P/E controls differ")
            require(segments <= e_edges, "Enabled segment missing")
            computed = {"same_ordered_point_file": p["point_file"], "PLC_signature": p["surface_sha256"],
                        "prescribed_edges": len(segments), "already_present_in_P": len(segments & p_edges),
                        "newly_recovered_by_E": len(segments - p_edges), "tet_symmetric_difference": len(p_tets ^ e_tets),
                        "mesh_edge_symmetric_difference": len(p_edges ^ e_edges), "zero_connectivity_effect": p_tets == e_tets}
            observed, proof = files.document(group / "PE-mechanism.json")
            require(computed == observed, "Independent P/E connectivity result differs")
            mechanisms.append({"case": case, "budget": budget, "record": proof, **computed})
    return {"kind": "ns_exo_e6_terminal_geometry_comparison", "job": str(job["jobId"]), "native_state": job["state"],
            "native_exits": [job["exitCode"], job["jobExitCode"]], "native": native_ref, "plan": plan_ref, "run": run_ref,
            "result": result_ref, "source_commit": run["code"]["commit"], "allocation": result["allocation"],
            "generation_passed": result["generation_passed"], "native_and_generation_passed": native_ok and result["generation_passed"] is True,
            "completed_rows": output, "unexecuted_rows": planned[len(executed):],
            "top_error": result["top_error"], "PE": mechanisms, "geometry_controller_seconds": result["controller_wall_s"],
            "fe_admission_passed": None, "solve_passed": None}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--native", required=True, help="Original terminal scheduler JSON")
    parser.add_argument("--archive-index", help="Optional proof-resolution index for an offline copy")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    report = summarize(Originals(args.archive_index), args.plan, args.native)
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(report, out, allow_nan=False, indent=2)
        out.write("\n")
