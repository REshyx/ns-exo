#!/usr/bin/env python3
"""Finite policy and physical comparison controls; no MPI or scheduler calls."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("retreat_pde_controls", ROOT / "experiments/ddconf/numerics/e6_retreat_pde.py")
pilot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pilot)


def plan():
    root = Path("/fixture/ns-exo")
    manifest = root / "runs/ddconf/inputs/manifest.json"
    def record(path):
        return dict(path=path, observed_ldd_path=path, bytes=10, sha256="a" * 64, source="ldd")
    libraries = {"libpetsc.so": record("/shared/libpetsc.so"), "libmpi.so.12": record("/shared/libmpi.so"),
                 "libc.so.6": record("/usr/lib64/libc.so")}
    return dict(kind="ns_exo_e6_retreat_PDE_preparation", passed=True, project=str(root),
                manifest=dict(path=str(manifest)), source=dict(commit=pilot.dawn.SOURCE, clean=True),
                campaign="e6-y65-retreat-fixture", python="/fixture/python",
                rows=pilot.rows(root, manifest, "e6-y65-retreat-fixture", "/fixture/python"), limits=pilot.LIMITS,
                performance_qualified=False, new_MPI=0, original_geometry_batch_promoted=False,
                RC_graph_preallocation=False, libraries=libraries, dependency_policy=pilot.dawn.library_policy(libraries))


def system():
    return dict(options={"-mesh": "fine.e", "-mesh_coarse": "025.e", "-ksp_rtol": "0.0001",
                         "-bench_composition": "multiplicative"},
                metadata=dict(shared_configuration_sha256="identity", executable=dict(sha256=pilot.dawn.BINARY)),
                matrix={"a": {"a": 2., "b": 0.}, "b": {"b": 3.}})


class RetreatPolicy(unittest.TestCase):
    def test_twelve_fresh_solve_rows_each_P_and_same_original_controlled(self):
        p = plan(); pilot.validate_plan(p)
        self.assertEqual(len({row["run_id"] for row in p["rows"]}), 12)
        for ranks in pilot.RANKS:
            group = [row for row in p["rows"] if row["ranks"] == ranks]
            self.assertEqual({r["method"] for r in group}, set(pilot.METHODS))
            for row in group:
                argv = row["argv"]
                for option, value in (("--ranks", str(ranks)), ("--composition", "multiplicative"),
                                      ("--profile", "controlled"), ("--timeout", "120"), ("--threads", "1")):
                    self.assertEqual(argv[argv.index(option) + 1], value)
                self.assertIn("--frozen-export", argv)

    def test_no_source_dirty_RC_or_performance_scope_substitution(self):
        changes = [("source", dict(commit="9d1c360", clean=True)), ("source", dict(commit=pilot.dawn.SOURCE, clean=False)),
                   ("performance_qualified", True), ("original_geometry_batch_promoted", True),
                   ("RC_graph_preallocation", True), ("new_MPI", 1)]
        for key, value in changes:
            p = plan(); p[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError): pilot.validate_plan(p)

    def test_no_missing_extra_reordered_or_relabeled_P_method(self):
        for mode in ("missing", "extra", "reordered", "rank", "method", "output"):
            p = plan()
            if mode == "missing": p["rows"].pop()
            elif mode == "extra": p["rows"].append(p["rows"][0])
            elif mode == "reordered": p["rows"].reverse()
            else: p["rows"][0][dict(rank="ranks", method="method", output="output")[mode]] = "wrong"
            with self.subTest(mode=mode), self.assertRaises(ValueError): pilot.validate_plan(p)

    def test_hidden_tolerance_or_algorithm_or_extra_refinement_rejected(self):
        for extra in (["--", "-ksp_rtol", ".1"], ["--", "-dm_refine", "1"], ["--cycle", "pre-coarse"]):
            p = plan(); p["rows"][0]["argv"] += extra
            with self.subTest(extra=extra), self.assertRaises(ValueError): pilot.validate_plan(p)

    def test_outer_limits_cannot_silently_change_and_cover_all_children(self):
        p = plan(); p["limits"] = dict(pilot.LIMITS, child_seconds=121)
        with self.assertRaises(ValueError): pilot.validate_plan(p)
        self.assertLess(120 + 12 * (145 + 15) + 180 + 60, pilot.LIMITS["controller_seconds"])
        self.assertLess(pilot.LIMITS["controller_seconds"], pilot.LIMITS["native_seconds"])

    def test_node_dependency_policy_preserves_shared_numerical_libraries(self):
        p = plan(); p["dependency_policy"]["protected_names"] = []
        with self.assertRaises(ValueError): pilot.validate_plan(p)

    def test_complete_same_P_and_same_method_pair_count(self):
        rows = plan()["rows"]
        same_P, cross_P = [], []
        import itertools
        for a, b in itertools.combinations(rows, 2):
            if a["ranks"] == b["ranks"]: same_P.append((a, b))
            elif a["method"] == b["method"]: cross_P.append((a, b))
        self.assertEqual(len(same_P), 18)
        self.assertEqual(len(cross_P), 12)
        self.assertEqual(4 * (len(same_P) + len(cross_P)), 120)

    def test_only_coarse_and_output_axes_may_differ(self):
        a, b = system(), system()
        b["options"]["-mesh_coarse"] = "100.e"
        b["options"]["-bench_frozen_export_prefix"] = "new-output"
        pilot.same_fine(a, b)
        for option in ("-ksp_rtol", "-bench_composition", "-mesh", "-new_physics"):
            c = copy.deepcopy(b); c["options"][option] = "changed"
            with self.subTest(option=option), self.assertRaises(ValueError): pilot.same_fine(a, c)

    def test_executable_or_shared_fine_identity_change_rejected(self):
        for key in ("executable", "shared_configuration_sha256"):
            a, b = system(), system()
            b["metadata"][key] = dict(sha256="wrong") if key == "executable" else "changed"
            with self.subTest(key=key), self.assertRaises(ValueError): pilot.same_fine(a, b)

    def test_full_graph_includes_zero_entries(self):
        a, b = system(), system()
        self.assertTrue(pilot.graph_equal(a, b))
        del b["matrix"]["a"]["b"]
        self.assertFalse(pilot.graph_equal(a, b))

    def test_historical_interface_without_new_reader_is_supported(self):
        old = types.SimpleNamespace(**{key: mock.Mock() for key in pilot.FROZEN_API})
        self.assertFalse(hasattr(old, "read_system_exports"))
        self.assertEqual(pilot.frozen_api(old), list(pilot.FROZEN_API))
        old.load_system.return_value = "accepted-historical-system"
        self.assertEqual(pilot.read_closed_system(old, Path("fixture"), {}, dict(passed=True)), "accepted-historical-system")
        old.load_system.assert_called_once_with(Path("fixture"))
        del old.physical_matrix
        with self.assertRaises(ValueError): pilot.frozen_api(old)

    def test_rejected_solve_is_read_only_through_sealed_old_primitives(self):
        spec = importlib.util.spec_from_file_location("retreat_frozen_fixture", ROOT / "verify/check-ddconf-frozen-compare.py")
        fixture = importlib.util.module_from_spec(spec); spec.loader.exec_module(fixture)
        check = fixture.check
        old = types.SimpleNamespace(**{key: getattr(check, key) for key in pilot.FROZEN_API}, entry=check.entry)
        self.assertFalse(hasattr(old, "read_system_exports"))
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary) / "original"
            accepted = fixture.fixture(directory, [0, 1])
            result = json.loads((directory / "result.json").read_bytes())
            metadata = json.loads((directory / "run.json").read_bytes())
            result["passed"] = False
            (directory / "result.json").write_text(json.dumps(result))
            original = (directory / "result.json").read_bytes()
            with self.assertRaises(ValueError): old.load_system(directory)
            diagnostic = pilot.read_closed_system(old, directory, metadata, result)
            self.assertEqual(diagnostic["matrix"], accepted["matrix"])
            self.assertEqual(diagnostic["rhs"], accepted["rhs"])
            self.assertEqual(diagnostic["solution"], accepted["solution"])
            self.assertFalse(diagnostic["public_result_passed"])
            self.assertEqual((directory / "result.json").read_bytes(), original)
            missing = copy.deepcopy(result); missing["evidence_acceptance"]["frozen_export"]["files"].pop()
            with self.assertRaises(ValueError): pilot.read_closed_system(old, directory, metadata, missing)
            (directory / "frozen-jacobian.bin").write_bytes(b"modified after closure")
            with self.assertRaises(ValueError): pilot.read_closed_system(old, directory, metadata, result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
