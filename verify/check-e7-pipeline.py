#!/usr/bin/env python3
"""No-MPI policy counterexamples for the bounded public E7 batch."""
import copy
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("e7_policy_check", ROOT / "experiments/ddconf/numerics/e7_pipeline.py")
e7 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(e7)


def plan():
    root = Path("/fixture/ns-exo")
    rows = [dict(row, argv=e7.command(root, "e7-fixture", row, "/usr/bin/python3.9", "run"),
                 output=str(root / "runs/ddconf/e7-fixture" / row["run_id"])) for row in e7.order()]
    return dict(kind="ns_exo_e7_public_pipeline_preparation", passed=True, project=str(root),
                campaign="e7-fixture", python="/usr/bin/python3.9", limits=e7.LIMITS,
                expected_cohort=e7.candidate.candidate_tuple(), rows=rows,
                performance_qualified=False, new_MPI=0, new_native_submissions=0)


class Policy(unittest.TestCase):
    def test_three_rotated_rounds_each_have_ras_and_four_combinations(self):
        rows = e7.order()
        self.assertEqual(len(rows), 15)
        self.assertEqual(len({r["run_id"] for r in rows}), 15)
        self.assertEqual(len({rows[i]["label"] for i in (0, 5, 10)}), 3)
        for repeat in (1, 2, 3):
            selected = [r for r in rows if r["repeat"] == repeat]
            self.assertEqual(sum(r["method"] == "ras" for r in selected), 1)
            self.assertEqual({(r["method"], r["composition"]) for r in selected if r["method"] != "ras"},
                             {(method, composition) for method in ("coarse-on", "centerline") for composition in ("additive", "multiplicative")})

    def test_public_commands_use_new_experiment_and_fixed_original_parameters(self):
        value = plan()
        e7.validate_plan(value)
        for row in value["rows"]:
            argv = row["argv"]
            for key, expected in (("--experiment", "E7"), ("--profile", "controlled_rc_graph"),
                                  ("--ranks", "4"), ("--coarse-weight", "1"), ("--phase", "linear")):
                self.assertEqual(argv[argv.index(key)+1], expected)
            self.assertIn("--frozen-export", argv)
            self.assertNotIn("--", argv)

    def test_relaxed_timeouts_cannot_be_presented_as_same_plan(self):
        value = plan()
        value["limits"] = dict(e7.LIMITS, child_seconds=600)
        with self.assertRaisesRegex(ValueError, "plan/cohort"):
            e7.validate_plan(value)

    def test_extra_solver_override_or_removed_export_rejected(self):
        for change in ("tolerance", "export"):
            value = plan()
            if change == "tolerance":
                value["rows"][0]["argv"] += ["--", "-ksp_rtol", ".1"]
            else:
                value["rows"][0]["argv"].remove("--frozen-export")
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "command"):
                e7.validate_plan(value)

    def test_incomplete_order_source_or_wrong_output_rejected(self):
        for change in ("missing", "reorder", "source", "output"):
            value = copy.deepcopy(plan())
            if change == "missing": value["rows"].pop()
            if change == "reorder": value["rows"][0], value["rows"][1] = value["rows"][1], value["rows"][0]
            if change == "source": value["expected_cohort"]["binary_sha256"] = "0"*64
            if change == "output": value["rows"][0]["output"] = "/other/old-run"
            with self.subTest(change=change), self.assertRaises(ValueError):
                e7.validate_plan(value)

    def test_preparation_cannot_claim_execution_or_performance(self):
        for key in ("performance_qualified", "new_MPI", "new_native_submissions"):
            value = plan(); value[key] = True
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "Preparation"):
                e7.validate_plan(value)

    def test_only_declared_composition_and_coarse_axes_are_removed(self):
        left = {"-ksp_rtol": "1e-4", "-bench_composition": "additive", "-mesh_coarse": "same.e"}
        right = {"-ksp_rtol": "1e-4", "-bench_composition": "multiplicative", "-centerline": "graph.txt"}
        self.assertEqual(e7.shared_options(left), e7.shared_options(right))
        right["-ksp_rtol"] = "1e-3"
        self.assertNotEqual(e7.shared_options(left), e7.shared_options(right))

    def test_stored_graph_cannot_hide_removed_zero_entry(self):
        left = {"a": {"a": 1., "b": 0.}, "b": {"b": 1.}}
        right = {"a": {"a": 1.}, "b": {"b": 1.}}
        with self.assertRaisesRegex(ValueError, "including explicit-zero"):
            e7.candidate.complete_stored_graph(left, right)

    def test_bounded_fifteen_child_budget_fits_outer_native(self):
        self.assertLess(120+15*(e7.LIMITS["public_seconds"]+15)+e7.LIMITS["audit_seconds"]+60,
                        e7.LIMITS["controller_seconds"])
        self.assertLess(e7.LIMITS["controller_seconds"], e7.LIMITS["native_seconds"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
