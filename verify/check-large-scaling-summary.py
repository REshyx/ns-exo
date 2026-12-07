#!/usr/bin/env python3
"""Check exclusion of failed timings and orientation of recorded scaling comparisons."""

import importlib.util
import itertools
import json
from pathlib import Path


path = Path(__file__).resolve().parents[1] / "experiments/ddconf/numerics/large_scaling_summary.py"
spec = importlib.util.spec_from_file_location("large_scaling_summary", path)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)
group = ("test", "controlled", "hand", "linear", 2)


def row(name, ranks, seconds, passed=True):
    return tool.observation({
        "plan_id": name, "path": "/" + name, "expected_execution": {"ranks": ranks},
        "classification": "accepted" if passed else "linear_nonconvergence_or_breakdown",
        "passed": passed, "timing_qualified": passed, "numerical_and_original_evidence_acceptance": passed,
        "runtime_contract": {"passed": passed, "performance_qualified": passed, "native_state": "SUCCEEDED"},
        "timing": {"complete_phase_seconds": seconds}})


def comparison(a, b, geometry=True, repeat=True):
    return {"left": a["path"], "right": b["path"], "policy_level_scaling_eligible": True,
            "policy_level_observed_time_ratio": a["accepted_phase_seconds"] / b["accepted_phase_seconds"],
            "same_coarse_geometry_and_counts_eligible": geometry, "timing_repeat_pooling_allowed": repeat,
            "coarse_workload": {"differences_or_unknowns": [] if geometry else ["geometry differs"]},
            "physical_errors": [], "control_errors": [], "runtime_errors": []}


def observed_transfer(zero_rows):
    return tool.transfer_observation({"transfer_diagnostics": {
        "complete": True, "applicable": True,
        "assembly": [{"snapped_vertices": "8", "max_snap": "0.25"}],
        "transfer": [{"uncorrected_fine_rows": str(zero_rows)}]}})


def analyze(rows, pairs):
    return tool.summarize_group(group, rows, tool.comparison_map({"comparisons": pairs}))


slow, fast = row("128a", 128, 100), row("256a", 256, 40)
failed = row("failed", 128, 9000, False)
empty = analyze([failed, fast], [])
assert empty["P128_to_P256_time_ratio"] is None and not empty["pairwise"]
assert empty["observations"][0]["unqualified_observed_phase_seconds"] == 9000
reverse = analyze([failed, fast, slow], [comparison(fast, slow)])
assert reverse["P128_to_P256_time_ratio"] == 2.5 and reverse["parallel_efficiency"] == 1.25
assert reverse["planned_repeats_reached"] is False and reverse["complete_phase_distributions"][128]["n"] == 1
assert reverse["pairwise"][0]["transfer_equality_up_to_renumbering"] == "unmeasured"
transfer_low = dict(slow, transfer=observed_transfer(3))
transfer_high = dict(fast, transfer=observed_transfer(2))
different_rows = analyze([transfer_low, transfer_high], [comparison(transfer_low, transfer_high)])
assert different_rows["P128_to_P256_time_ratio"] == 2.5
assert different_rows["pairwise"][0]["transfer_equality_up_to_renumbering"] == "ruled_out_by_different_zero_row_counts"
equal_rows = analyze([transfer_low, dict(transfer_high, transfer=observed_transfer(3))], [comparison(slow, fast)])
assert equal_rows["pairwise"][0]["transfer_equality_up_to_renumbering"] == "unmeasured"
different = analyze([slow, fast], [comparison(slow, fast, geometry=False)])
assert different["P128_to_P256_time_ratio"] is None and different["pairwise"][0]["policy_time_ratio"] == 2.5
repeats = [slow, fast, row("128b", 128, 120), row("256b", 256, 50),
           row("128c", 128, 110), row("256c", 256, 45)]
records = [comparison(a, b) for a, b in itertools.combinations(repeats, 2)]
pooled = analyze(repeats, records)
assert pooled["planned_repeats_reached"] and pooled["P128_to_P256_time_ratio"] == 110 / 45
next(p for p in records if (p["left"], p["right"]) == ("/128a", "/128b"))["timing_repeat_pooling_allowed"] = False
incompatible = analyze(repeats, records)
assert incompatible["complete_phase_distributions"][128]["median_seconds"] is None
assert incompatible["P128_to_P256_time_ratio"] is None and len(incompatible["pairwise"]) == 9
bad_ratio = comparison(fast, slow)
bad_ratio["policy_level_observed_time_ratio"] = 2.5
try:
    analyze([slow, fast], [bad_ratio])
except ValueError as error:
    assert "differs" in str(error)
else:
    raise AssertionError("A reversed stored ratio was accepted")
window = {"kind": "ns_exo_runtime_observation_policy", "seconds": 10, "pool_with_default_2s": False}
assert tool.observation_seconds({}, {}) == 2
assert tool.observation_seconds({"runtime_observation_policy": window}, {}) == 10
assert tool.observation_seconds({"runtime_observation_policy": dict(window,seconds=2,pool_with_default_2s=True)}, {}) == 2
for policy, actual in [(dict(window,pool_with_default_2s=True),10),(window,2)]:
    try:
        tool.observation_seconds({"runtime_observation_policy": policy},
                                 {"timing_qualified": True, "actual_launch": {"runtime_audit_seconds": actual}})
    except ValueError:
        pass
    else:
        raise AssertionError("Mismatched repeat window was accepted")
standalone = tool.summarize_group((*group[:4],10), [fast], {})
assert standalone["runtime_observation_seconds"]==10 and standalone["P128_to_P256_time_ratio"] is None
print(json.dumps({"passed": True, "cases": 14, "scope": "synthetic timing, sampling-window and transfer-summary checks"}))
