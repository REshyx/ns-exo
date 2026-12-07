#!/usr/bin/env python3
"""Summarize P128/P256 strong scaling from an original formal solver final."""

import argparse
import hashlib
import itertools
import json
import math
from pathlib import Path
from statistics import median


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_json(path, expected=None):
    path = Path(path)
    raw = path.read_bytes()
    proof = {"path": str(path), "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
    if expected is not None:
        require(all(proof[k] == expected[k] for k in ("bytes", "sha256")),
                "The local file differs from the original proof: " + str(path))
    return json.loads(raw), proof


def positive_time(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def transfer_observation(row):
    diagnostics = row.get("transfer_diagnostics", {})
    if diagnostics.get("applicable") is not True or diagnostics.get("complete") is not True:
        return None
    assembly = diagnostics.get("assembly", [])
    transfer = diagnostics.get("transfer", [])
    if len(assembly) != 1 or len(transfer) != 1:
        return None
    zero_rows = str(transfer[0].get("uncorrected_fine_rows"))
    if not zero_rows.isdecimal():
        return None
    return {"fine_zero_rows": int(zero_rows), "projected_vertices": int(assembly[0]["snapped_vertices"]),
            "maximum_projection_coordinate_units": float(assembly[0]["max_snap"])}


def observation(row):
    qualified = row.get("timing_qualified") is True
    time = (row.get("timing") or {}).get("complete_phase_seconds")
    if qualified:
        runtime = row["runtime_contract"]
        require(row["passed"] is True and row["numerical_and_original_evidence_acceptance"] is True
                and runtime["passed"] is True and runtime["performance_qualified"] is True
                and runtime["native_state"] == "SUCCEEDED" and positive_time(time),
                "The qualified row is missing a numerical, native or timing result: " + row["plan_id"])
    return {"id": row["plan_id"], "ranks": row["expected_execution"]["ranks"],
            "path": row["path"], "classification": row["classification"], "timing_qualified": qualified,
            "transfer": transfer_observation(row),
            "accepted_phase_seconds": time if qualified else None,
            "unqualified_observed_phase_seconds": None if qualified else time}


def comparison_map(batch):
    comparisons = {}
    for pair in batch["comparisons"]:
        key = frozenset((pair["left"], pair["right"]))
        require(len(key) == 2 and key not in comparisons, "Duplicate archived pair")
        comparisons[key] = pair
    return comparisons


def observation_seconds(declared, row):
    """Keep distinct sampling windows apart, including original SDK snapshots."""
    policy = declared.get("runtime_observation_policy")
    measured = row.get("actual_launch", {}).get("runtime_audit_seconds")
    require(measured is None or (type(measured) in (int,float) and math.isfinite(measured) and 0 <= measured <= 10),
            "Invalid actual sampling window")
    if policy is None:
        return 2 if measured is None else measured
    seconds = policy.get("seconds")
    require(policy.get("kind") == "ns_exo_runtime_observation_policy" and
            type(seconds) is int and 0 < seconds <= 10 and
            policy.get("pool_with_default_2s") is (seconds == 2),
            "Invalid declared sampling window")
    require(measured is None or measured == seconds or not row.get("timing_qualified"),
            "Qualified timing has a different actual sampling window")
    return seconds


def distribution(observations, comparisons):
    if not observations:
        return {"n": 0, "median_seconds": None, "min_seconds": None, "max_seconds": None}
    for left, right in itertools.combinations(observations, 2):
        if comparisons[frozenset((left["path"], right["path"]))]["timing_repeat_pooling_allowed"] is not True:
            return {"n": len(observations), "median_seconds": None, "min_seconds": None, "max_seconds": None,
                    "reason": "The source audit disallows pooling these repeats."}
    times = [row["accepted_phase_seconds"] for row in observations]
    return {"n": len(times), "median_seconds": median(times), "min_seconds": min(times), "max_seconds": max(times)}


def summarize_group(group, observations, comparisons):
    qualified = {p: [r for r in observations if r["ranks"] == p and r["timing_qualified"]] for p in (128, 256)}
    layouts = {p: distribution(rows, comparisons) for p, rows in qualified.items()}
    pairs = []
    for low, high in itertools.product(qualified[128], qualified[256]):
        pair = comparisons[frozenset((low["path"], high["path"]))]
        ratio = low["accepted_phase_seconds"] / high["accepted_phase_seconds"]
        policy = pair["policy_level_scaling_eligible"] is True
        geometry = pair["same_coarse_geometry_and_counts_eligible"] is True
        require(not geometry or policy, "Inconsistent recorded coarse-work comparison")
        if policy:
            original = pair["policy_level_observed_time_ratio"]
            expected = ratio if pair["left"] == low["path"] else 1 / ratio
            require(positive_time(original) and math.isclose(original, expected, rel_tol=1e-12),
                    "Complete-window ratio differs from the original paired audit")
        errors = pair["physical_errors"] + pair["control_errors"] + pair["runtime_errors"]
        transfers = low["transfer"], high["transfer"]
        distinct_transfer = (all(value is not None for value in transfers)
                             and transfers[0]["fine_zero_rows"] != transfers[1]["fine_zero_rows"])
        pairs.append({"P128_run": low["id"], "P256_run": high["id"],
                      "policy_time_ratio": ratio if policy else None,
                      "same_geometry_and_counts_time_ratio": ratio if geometry else None,
                      "transfer_equality_up_to_renumbering":
                          "ruled_out_by_different_zero_row_counts" if distinct_transfer else "unmeasured",
                      "coarse_work_differences": pair["coarse_workload"]["differences_or_unknowns"],
                      "comparison_errors": errors})
    medians = [layouts[p]["median_seconds"] for p in (128, 256)]
    eligible = (all(value is not None for value in medians) and bool(pairs)
                and all(pair["same_geometry_and_counts_time_ratio"] is not None for pair in pairs))
    speedup = medians[0] / medians[1] if eligible else None
    return {"case": group[0], "profile": group[1], "method": group[2], "phase": group[3],
            "runtime_observation_seconds": group[4] if len(group)>4 else 2,
            "complete_phase_distributions": layouts, "pairwise": pairs,
            "P128_to_P256_time_ratio": speedup,
            "parallel_efficiency": speedup / 2 if speedup is not None else None,
            "planned_repeats_reached": min(layouts[p]["n"] for p in layouts) >= 3 and speedup is not None,
            "observations": observations}


def summarize(final_path, batch_path=None, plan_path=None):
    final, final_fp = load_json(final_path)
    require(final.get("kind") == "ns_exo_final_solver_final" and final.get("passed") is True,
            "Supply an accepted original final with its complete batch snapshot")
    batch_ref = final["full_batch_snapshot"]
    batch, _ = load_json(batch_path or batch_ref["path"], batch_ref)
    plan_ref = batch["plan"]
    plan, _ = load_json(plan_path or plan_ref["path"], plan_ref)
    require(batch["kind"] == "ns_exo_large_run_batch_audit" and batch["plan_unchanged"] is True
            and plan["kind"] == "ns_exo_large_run_audit_plan"
            and batch["expected_cohort"] == plan["expected_cohort"]
            and batch["runtime_contract"] == plan["runtime_contract"]
            and batch["runtime_contract"]["mode"] == "require_performance"
            and batch["scaling_layouts"] == {"128": [128], "256": [128, 128]},
            "A strict P128/P256 formal batch and its original plan are required")
    require(len(batch["runs"]) == len(plan["runs"]) == batch["coverage"]["planned"],
            "Plan and batch coverage differ")
    comparisons = comparison_map(batch)
    groups, ids = {}, set()
    for declared, row in zip(plan["runs"], batch["runs"]):
        rid = declared["id"]
        exp = declared["expected"]
        require(rid == row["plan_id"] and rid not in ids and row["path"] == declared["directory"]
                and row["expected_execution"] == exp and exp["ranks"] in (128, 256),
                "Missing, duplicated or mismatched planned execution: " + rid)
        ids.add(rid)
        group = (exp["case"], exp["profile"], exp["method"], exp["phase"], observation_seconds(declared, row))
        groups.setdefault(group, []).append(observation(row))
    selected = final["selected_run"]
    require(any(row == selected for row in batch["runs"]) and selected.get("timing_qualified") is True,
            "The final does not select a qualified row from this archived batch")
    return {"schema_version": 1, "kind": "ns_exo_formal_strong_scaling_summary",
            "observed_utc": batch["observed_utc"], "final": final_fp, "batch": batch_ref, "plan": plan_ref,
            "cohort": batch["expected_cohort"], "planned_rows": len(ids),
            "fully_qualified_rows": sum(r["timing_qualified"] for rows in groups.values() for r in rows),
            "groups": [summarize_group(group, rows, comparisons) for group, rows in sorted(groups.items())],
            "scope": "Complete frozen KSPSolve or complete three-step TSSolve. Medians use compatible qualified repeats. "
                     "The cross-layout ratio requires matched recorded coarse geometry and counts. "
                     "Different zero-row counts rule out identical transfer operators up to renumbering. "
                     "Equal counts leave operator identity open. RAP identity is unmeasured."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--final", required=True, type=Path, help="Accepted original final containing full_batch_snapshot")
    parser.add_argument("--batch", type=Path, help="Optional archived copy of the pinned batch")
    parser.add_argument("--plan", type=Path, help="Optional archived copy of the pinned plan")
    parser.add_argument("--output", type=Path, help="Fresh output file, defaults to stdout")
    args = parser.parse_args()
    report = json.dumps(summarize(args.final, args.batch, args.plan), indent=2, allow_nan=False)
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(report + "\n")
    else:
        print(report)


if __name__ == "__main__":
    main()
