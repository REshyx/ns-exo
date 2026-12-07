"""Compare physical outlet histories between two independently closed builds at the same MPI layout."""
import argparse
import json
from pathlib import Path

import large_run_audit as audit
from large_closed_scaling import require
from large_graph_assembly_comparison import normalize_argv
from large_outlet_trajectories import coefficients, difference, read_run
from rc_small_transient_admission import coverage


def checked_run(receipt, index, table, graph):
    history = read_run(receipt, index, table, coefficients(table))
    resolver = audit.Resolver([index])
    public = resolver.proof(history["public_run"])
    final = resolver.proof(history["original_final"])
    selected = final["selected_run"]
    expected_profile = "controlled_rc_graph" if graph else "controlled"
    require(public["profile"] == expected_profile and public["role"] == "formal"
            and public["source"]["clean"] and public["source"] == public["source_after"],
            "Unexpected public profile or modified source")
    require(public["runtime_identity"]["status"] == "known" and selected["timing_qualified"]
            and selected["transient"]["time"] and selected["mesh"]["fine_dofs"] == "23151328",
            "Missing accepted runtime, physical endpoint or fine layout")
    physical = {item["path"]: [item["bytes"], item["sha256"]] for item in public["inputs"]
                if item["path"].startswith(("cases/", "geometry/"))}
    cache = next(item for item in public["inputs"] if item["path"] == public["mesh_inputs"]["mesh"])
    require(public["mesh_inputs"]["mesh_format"] == "petsc_hdf5", "Unexpected mesh representation")
    policy = {"case": public["case"], "phase": public["phase"], "method": public["method"],
              "layout": public["request"], "composition": public["composition"],
              "coarse_weight": public["coarse_weight"], "physical_inputs": physical,
              "cache": [cache["bytes"], cache["sha256"]], "argv": normalize_argv(public, graph),
              "runtime_fingerprint": public["runtime_identity"]["fingerprint_sha256"],
              "libpetsc": history["cohort"]["actual_libpetsc_sha256"], "mesh": selected["mesh"]}
    return history, policy, selected


def graph_callbacks(history, selected, index):
    resolver = audit.Resolver([index])
    public_result = next(ref for ref in selected["snapshot_before"] if ref["path"].endswith("/result.json"))
    result = resolver.proof(public_result)
    log = resolver.locate(history["log"]["path"])
    require(audit.same_file(audit.fingerprint(log), history["log"]), "Archived solver log changed")
    report = coverage(log.read_text(encoding="utf8"), result["records"], history["method"])
    rows = []
    for callback in report["callbacks"]:
        for role in callback["roles"]:
            observed = role["graph"]
            rows.append({"callback": callback["callback"], "matrix": role["matrix"],
                         "added_unique_entries": role["added_unique_entries"],
                         "owned_row_visits": int(observed["owned_row_visits"]),
                         "performed_union": role["union_performed"],
                         "max_rank_seconds": float(observed["elapsed_max_s"])})
    return {"job": history["job"], "method": history["method"], "ranks": history["ranks"],
            "actual_callbacks": report["completed_ijacobian_callbacks"],
            "graph_growth_notifications": report["graph_growth_notifications"],
            "no_growth_roles": report["no_growth_roles"], "callbacks": rows,
            "public_result": public_result, "original_log": history["log"], "original_final": history["original_final"],
            "cohort": history["cohort"], "scope": "Preallocation graph per actual Jacobian callback. Times are the slowest rank in each graph check."}


def compare(baseline, preallocated, table):
    left, policy, left_run = checked_run(*baseline, table, False)
    right, other, right_run = checked_run(*preallocated, table, True)
    differences = [key for key in policy if policy[key] != other[key]]
    require(not differences, "Unmatched patient controls: " + ", ".join(differences))
    require(left["job"] != right["job"] and left["cohort"]["binary_sha256"] != right["cohort"]["binary_sha256"],
            "Two independently closed builds required")
    steps = []
    for a, b in zip(left["accepted_steps"], right["accepted_steps"]):
        require(a["step"] == b["step"] and a["time"] == b["time"]
                and [x["face_set"] for x in a["outlets"]] == [x["face_set"] for x in b["outlets"]],
                "Outlet or time coordinates differ")
        steps.append({"step": a["step"], "time": a["time"], "baseline_total_Q": a["total_outlet_Q"],
                      "preallocated_total_Q": b["total_outlet_Q"],
                      "Q_difference": difference(a["outlets"], b["outlets"], "Q"),
                      "P_difference": difference(a["outlets"], b["outlets"], "P"),
                      "baseline_max_RC_defect_over_print_bound": a["max_RC_defect_over_print_bound"],
                      "preallocated_max_RC_defect_over_print_bound": b["max_RC_defect_over_print_bound"]})
    require(len(steps) == 3, "Three accepted endpoints required")
    runs = []
    for history, selected in ((left, left_run), (right, right_run)):
        runs.append({key: history[key] for key in ("job", "method", "ranks", "cohort", "public_run", "log", "original_final")})
        runs[-1]["TSSolve"] = selected["transient"]
    return {"kind": "ns_exo_matched_preallocation_patient_trajectories", "schema_version": 1,
            "runs": runs, "controls": policy, "steps": steps,
            "preallocated_graph": graph_callbacks(right, right_run, preallocated[1]),
            "scope": "Same method and MPI layout, three accepted BDF2 endpoints. Relative outlet errors use the baseline as reference. Intervals include per-outlet print rounding. Wall times describe these two runs."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", nargs=2, type=Path, metavar=("RECEIPT", "INDEX"),
                        help="Include a matched baseline build in the outlet comparison")
    parser.add_argument("--preallocated", nargs=2, type=Path, required=True, metavar=("RECEIPT", "INDEX"))
    parser.add_argument("--outlets", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.baseline:
        result = compare(args.baseline, args.preallocated, args.outlets)
    else:
        history, _, selected = checked_run(*args.preallocated, args.outlets, True)
        result = graph_callbacks(history, selected, args.preallocated[1])
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(result, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print(json.dumps({"output": str(args.output), "preallocated_job": result.get("job") or result["preallocated_graph"]["job"]}))


if __name__ == "__main__":
    main()
