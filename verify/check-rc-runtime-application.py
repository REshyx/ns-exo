#!/usr/bin/env python3
"""Negative crossed APP/review/source bindings, using tiny synthetic metadata."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("rc_runtime_application_controls", ROOT / "experiments/ddconf/numerics/large_final_audit_plan.py")
core = importlib.util.module_from_spec(spec); spec.loader.exec_module(core)


def main():
    parser = argparse.ArgumentParser(); parser.add_argument("--output", required=True, type=Path); args = parser.parse_args()
    checks = []
    def check(name, value):
        assert value, name; checks.append({"name": name, "passed": True})
    def reject(name, action, token):
        try: action()
        except ValueError as error: check(name, token in str(error))
        else: raise AssertionError(name + " unexpectedly accepted")
    with tempfile.TemporaryDirectory(prefix="rc-runtime-binding-fixture-") as temporary:
        root = Path(temporary) / "APP"; (root / "build").mkdir(parents=True)
        cohort = {"source_commit": "a" * 40, "numerical_source_sha256": "b" * 64,
                  "binary_sha256": "c" * 64, "actual_libpetsc_sha256": "d" * 64}
        binary = {"path": "ns_fem", "bytes": 17, "sha256": cohort["binary_sha256"]}
        lib = {"path": str(root / "libpetsc.so"), "bytes": 19, "sha256": cohort["actual_libpetsc_sha256"]}
        build = {"passed": True, "source": {"commit": cohort["source_commit"]}, "source_files": {"sha256": cohort["numerical_source_sha256"]},
                 "executable": binary, "dependencies": {"actual_libpetsc": lib}}
        build_path = root / "build/ddconf-build.json"; build_path.write_text(json.dumps(build)); build_fp = core.small_fingerprint(build_path)
        cohort["build_receipt_sha256"] = build_fp["sha256"]
        profile = {"path": str(Path(temporary) / "fixed-profile.sh"), "bytes": 3602, "sha256": core.REVIEWED_PROFILE}
        review = {"kind": "ns_exo_szcs_fixed_neon_profile_review", "passed": True, "profile": profile,
                  "reviewed_app": {"path": str(root), "source_commit": cohort["source_commit"], "binary": binary,
                                   "build_receipt": build_fp, "libpetsc": lib}}
        sources = {}
        for name in core.hardware.APP_SOURCE_NAMES:
            path = root / name.removeprefix("app/"); path.parent.mkdir(parents=True, exist_ok=True); path.write_text("tiny source " + name)
            sources[name] = core.small_fingerprint(path)
        contract = {"profile": profile, "probe_source_fingerprints": sources}
        review_path = Path(temporary) / "review.json"
        def evaluate(value=None, current_review=None, current_build=None, current_cohort=None):
            actual = copy.deepcopy(review if current_review is None else current_review)
            review_path.write_text(json.dumps(actual)); fixed = core.small_fingerprint(review_path)
            selected = copy.deepcopy(contract if value is None else value)
            selected.setdefault("loader_review", fixed)
            with mock.patch.object(core.rc_policy, "CANDIDATE_LOADER_REVIEW", fixed, create=True):
                return core.rc_runtime_application(selected, actual, root, cohort if current_cohort is None else current_cohort,
                                                   build_fp, build if current_build is None else current_build)
        result = evaluate()
        check("same_current_APP_review_build_binary_source_paths", len(result["actual_app_source_fingerprints"]) == 6 and result["new_MPI"] == 0)
        wrong = copy.deepcopy(contract); wrong["loader_review"] = {"path": str(Path(temporary) / "old-review.json"), "bytes": 1, "sha256": "e" * 64}
        reject("old_review_reference_refused", lambda: evaluate(wrong), "another loader review")
        wrong_review = copy.deepcopy(review); wrong_review["reviewed_app"]["path"] = str(Path(temporary) / "old-APP")
        reject("new_review_for_old_APP_refused", lambda: evaluate(current_review=wrong_review), "another APP/source")
        wrong_review = copy.deepcopy(review); wrong_review["reviewed_app"]["source_commit"] = "f" * 40
        reject("other_reviewed_source_commit_refused", lambda: evaluate(current_review=wrong_review), "another APP/source")
        wrong_review = copy.deepcopy(review); wrong_review["reviewed_app"]["build_receipt"]["sha256"] = "e" * 64
        reject("crossed_build_receipt_refused", lambda: evaluate(current_review=wrong_review), "another build receipt")
        wrong_review = copy.deepcopy(review); wrong_review["reviewed_app"]["binary"]["sha256"] = "e" * 64
        reject("crossed_binary_refused", lambda: evaluate(current_review=wrong_review), "another binary")
        wrong_review = copy.deepcopy(review); wrong_review["reviewed_app"]["libpetsc"]["sha256"] = "e" * 64
        reject("crossed_PETSc_refused", lambda: evaluate(current_review=wrong_review), "PETSc differs")
        wrong_build = copy.deepcopy(build); wrong_build["source_files"]["sha256"] = "e" * 64
        reject("other_numerical_inventory_refused", lambda: evaluate(current_build=wrong_build), "build/source differs")
        name = sorted(sources)[0]
        wrong = copy.deepcopy(contract); wrong["probe_source_fingerprints"][name]["path"] = str(Path(temporary) / "old-APP" / name.removeprefix("app/"))
        reject("new_review_old_APP_source_paths_refused", lambda: evaluate(wrong), "another APP")
        wrong = copy.deepcopy(contract); wrong["probe_source_fingerprints"][name]["sha256"] = "e" * 64
        reject("current_APP_source_content_mismatch_refused", lambda: evaluate(wrong), "actual app source differs")
        wrong = copy.deepcopy(contract); del wrong["probe_source_fingerprints"][name]
        reject("missing_APP_source_refused", lambda: evaluate(wrong), "another APP")
        wrong = copy.deepcopy(contract); wrong["profile"] = dict(profile, sha256="e" * 64)
        reject("changed_profile_refused", lambda: evaluate(wrong), "profile changed")
        with mock.patch.object(core.rc_policy, "CANDIDATE_LOADER_REVIEW", None, create=True):
            reject("unregistered_review_refuses_without_output", lambda: core.rc_runtime_application(contract, review, root, cohort, build_fp, build), "not source-registered")
    value = {"schema_version": 1, "kind": "rc_runtime_application_binding_controls", "passed": True, "checks": checks,
             "scope": "Synthetic metadata/source-path relationships only; not SDK004, loader, compute, PDE or performance qualification",
             "new_MPI": 0, "native_queries": 0, "submissions": 0}
    core.save(args.output, value); print("PASS", len(checks), "crossed application/runtime metadata controls")


if __name__ == "__main__": main()
