#!/usr/bin/env python3
"""Metadata-only controls for the separately scoped Dawn RC-off math batch."""
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("e7_dawn_check", ROOT / "experiments/ddconf/numerics/e7_dawn_math.py")
dawn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dawn)


def dependencies():
    def record(path, sha="a"*64):
        return dict(path=path, observed_ldd_path=path, bytes=100, sha256=sha, source="ldd")
    return {"libpetsc.so.3.025": record("/shared/petsc/libpetsc.so", dawn.PETSC),
            "libmpi.so.12": record("/shared/petsc/libmpi.so"),
            "libscalapack.so": record("/shared/petsc/libscalapack.so"),
            "libc.so.6": record("/usr/lib64/libc.so")}


def plan():
    root = Path("/fixture/ns-exo")
    return dict(kind="ns_exo_e7_dawn_math_preparation", passed=True, limits=dawn.LIMITS,
                source=dict(commit=dawn.SOURCE, clean=True), project=str(root), campaign="dawn-e7-math",
                python="/fixture/python", rows=dawn.rows(root, "dawn-e7-math", "/fixture/python"),
                performance_qualified=False, timings_pool_with_SZ=False, new_MPI=0,
                libraries=dependencies(), dependency_policy=dawn.library_policy(dependencies()))


class DawnPolicy(unittest.TestCase):
    def test_fixed_five_old_controlled_methods(self):
        value = plan(); dawn.validate_plan(value)
        self.assertEqual(len(value["rows"]), 5)
        self.assertEqual(sum(row["method"] == "ras" for row in value["rows"]), 1)
        for row in value["rows"]:
            argv = row["argv"]
            self.assertEqual(argv[argv.index("--platform")+1], "dawn")
            self.assertEqual(argv[argv.index("--profile")+1], "controlled")
            self.assertIn("--frozen-export", argv)
            self.assertNotIn("-wk_rc_preallocate_graph", argv)

    def test_sixth_or_missing_or_reordered_row_rejected(self):
        for mode in ("extra", "missing", "reorder"):
            value = copy.deepcopy(plan())
            if mode == "extra": value["rows"].append(value["rows"][0])
            if mode == "missing": value["rows"].pop()
            if mode == "reorder": value["rows"].reverse()
            with self.subTest(mode=mode), self.assertRaises(ValueError): dawn.validate_plan(value)

    def test_new_source_or_dirty_old_source_rejected(self):
        for key, change in (("commit", "9d1c360ad75324da1ac157012a55f5d5de7ab115"), ("clean", False)):
            value = copy.deepcopy(plan()); value["source"][key] = change
            with self.subTest(key=key), self.assertRaises(ValueError): dawn.validate_plan(value)

    def test_hidden_numerical_or_rc_override_rejected(self):
        for extra in (["--", "-ksp_rtol", ".1"], ["--", "-wk_rc_preallocate_graph", "true"]):
            value = copy.deepcopy(plan()); value["rows"][0]["argv"] += extra
            with self.subTest(extra=extra), self.assertRaises(ValueError): dawn.validate_plan(value)

    def test_no_cross_platform_performance_pool(self):
        for key in ("performance_qualified", "timings_pool_with_SZ", "new_MPI"):
            value = copy.deepcopy(plan()); value[key] = True
            with self.subTest(key=key), self.assertRaises(ValueError): dawn.validate_plan(value)

    def test_original_child_budget_and_four_real_cores(self):
        value = plan()
        for row in value["rows"]:
            argv = row["argv"]
            self.assertEqual(argv[argv.index("--ranks")+1], "4")
            self.assertEqual(argv[argv.index("--threads")+1], "1")
            self.assertEqual(argv[argv.index("--timeout")+1], "120")
        self.assertLess(60+5*(145+10)+120+30, dawn.LIMITS["controller_seconds"])
        self.assertLess(dawn.LIMITS["controller_seconds"], dawn.LIMITS["native_seconds"])

    def test_explicit_compute_os_cohort_keeps_original_numerical_libraries(self):
        before = dependencies(); actual = copy.deepcopy(before)
        actual["libc.so.6"].update(path="/usr/lib64/libc-2.17.so", sha256="b"*64)
        checked = dawn.dependency_comparison(actual, before, dawn.library_policy(before))
        self.assertTrue(checked["passed"])
        self.assertEqual(set(checked["changes_from_preparation"]), {"libc.so.6"})
        self.assertNotEqual(checked["compute_cohort_sha256"],
                            dawn.dependency_comparison(before, before, dawn.library_policy(before))["compute_cohort_sha256"])
        self.assertTrue(dawn.dependency_comparison(actual, before, dawn.library_policy(before), actual)["passed"])

    def test_protected_petsc_mpi_and_scalapack_changes_are_never_system_exceptions(self):
        for name in ("libpetsc.so.3.025", "libmpi.so.12", "libscalapack.so"):
            for key, replacement in (("path", "/usr/lib64/replacement.so"), ("bytes", 101), ("sha256", "b"*64)):
                before = dependencies(); actual = copy.deepcopy(before); actual[name][key] = replacement
                with self.subTest(name=name, key=key):
                    self.assertFalse(dawn.dependency_comparison(actual, before, dawn.library_policy(before))["passed"])

    def test_no_new_library_or_system_path_escape_or_within_job_change(self):
        before = dependencies()
        for mode in ("new", "missing", "escape", "compute-change"):
            actual = copy.deepcopy(before)
            if mode == "new": actual["libblas.so"] = copy.deepcopy(actual["libmpi.so.12"])
            if mode == "missing": del actual["libc.so.6"]
            if mode == "escape": actual["libc.so.6"]["path"] = "/unreviewed/libc.so"
            if mode == "compute-change": actual["libc.so.6"]["sha256"] = "b"*64
            with self.subTest(mode=mode):
                self.assertFalse(dawn.dependency_comparison(actual, before, dawn.library_policy(before), before)["passed"])

    def test_v1_or_weakened_policy_is_not_accepted(self):
        for mode in ("missing", "protect-only-petsc", "allow-login-equivalence"):
            value = plan()
            if mode == "missing": del value["dependency_policy"]
            if mode == "protect-only-petsc": value["dependency_policy"]["protected_names"] = ["libpetsc.so.3.025"]
            if mode == "allow-login-equivalence": value["dependency_policy"]["mode"] = "legacy"
            with self.subTest(mode=mode), self.assertRaises(ValueError): dawn.validate_plan(value)

    def test_rejected_actual_table_is_saved_before_exception(self):
        before = dependencies(); actual = copy.deepcopy(before); actual["libmpi.so.12"]["sha256"] = "b"*64
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory); stdout = output/"ldd.stdout"
            stdout.write_text("".join(name+" => "+row["observed_ldd_path"]+" (0x1)\n" for name,row in actual.items()))
            execution = dict(passed=True, stdout=dict(path=str(stdout)))
            fingerprints = {row["observed_ldd_path"]: {k:v for k,v in row.items() if k in ("path", "bytes", "sha256")} for row in actual.values()}
            with mock.patch.object(dawn.io, "invoke", return_value=execution), mock.patch.object(dawn, "fp", side_effect=lambda path:fingerprints[str(path)]):
                with self.assertRaisesRegex(ValueError, "library snapshot rejected"):
                    dawn.libraries(Path("/fixture"), output, "rejected", types.SimpleNamespace(OwnedProcesses=object), 123,
                                   before, dawn.library_policy(before))
            saved=json.loads((output/"rejected-libraries.json").read_text())
            self.assertFalse(saved["passed"])
            self.assertEqual(saved["libraries"], actual)
            self.assertFalse(saved["comparison"]["passed"])
            self.assertIn("Protected shared numerical dependency differs: libmpi", saved["error"])


if __name__ == "__main__": unittest.main(verbosity=2)
