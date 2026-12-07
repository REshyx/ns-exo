#!/usr/bin/env python3
"""Bounded synthetic callback/admission counterexamples; never launch a solver."""
import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import types

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


rc = load("test_rc_ts_admission", ROOT / "experiments/ddconf/numerics/rc_small_transient_admission.py")
controller = load("test_small_ts", ROOT / "experiments/ddconf/numerics/small_transient_validation.py")
checks = []


def accept(name, predicate):
    assert predicate, name
    checks.append({"name": name, "passed": True})


def reject(name, action, token):
    try:
        action()
    except (ValueError, OSError) as error:
        assert token in str(error), (name, str(error))
        checks.append({"name": name, "rejected": True})
    else:
        raise AssertionError(name + " was accepted")


def line(kind, values):
    return "BENCH " + kind + " " + " ".join(k + "=" + str(v) for k, v in values.items())


def fixture(method):
    lines, records = [], {k: [] for k in rc.RECORDS}
    for callback in range(1, 5):
        lines.append("      [timing t=   1.000s +  0.010s] IJacobian begin")
        common = dict(callback=str(callback), matrix="JacP")
        if callback == 1:
            notification = dict(common, outer_seen="1", outer_matched="0", outer_invalidated="0", outer_asm_domains="0",
                inner_post_seen=str(int(method != "ras")), inner_post_matched="0", inner_post_invalidated="0", inner_post_asm_domains="0",
                galerkin_product_matched="0", galerkin_product_dropped="0", galerkin_rebuild_pending="0", coarse_ksp_preserved="0",
                coarse_vectors_preserved="0", physical_coarse_retained=str(int(method == "centerline")), scope="rank_local_known_registry")
            change = dict(common, handler="ns_exo_outer_inner_post_galerkin_v1", preflight="1", commit="1", singleis_setter_called="1", state_order_is_not_qualification="1")
            for kind, row in zip(rc.RECORDS[2:0:-1], (notification, change)):
                records[kind].append(row)
                lines.append(line(kind, row))
        graph = dict(common, enabled="1", owned_row_visits="40", added_unique_entries="8" if callback == 1 else "0", union_performed=str(int(callback == 1)),
            elapsed_min_s="0.01", elapsed_max_s="0.02", policy="controlled_real_cpu_aij_actual_graph_each_callback",
            malloc_counter_scope="new_storage_after_header_replacement" if callback == 1 else "existing_storage_unchanged",
            hwm_available_all="1", min_rank_hwm_bytes="100", max_rank_hwm_bytes="110", sum_rank_hwm_bytes="420", hwm_scope="since_process_start_at_ensure_end")
        records[rc.RECORDS[0]].append(graph)
        lines += [line(rc.RECORDS[0], graph), "      [timing t=   1.020s +  0.020s] IJacobian 0.020s"]
    return "\n".join(lines) + "\n", records


def isolated_controls():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    assert not args.output.exists()
    accept("registry_is_pending", rc.REGISTRATION is None)
    accept("legacy_profile_needs_no_RC_registry", rc.selection("controlled", None) is False)
    reject("caller_cannot_admit_RC_with_passed_boolean", lambda: rc.selection(rc.PROFILE, Path("caller.json")), "pending")
    reject("off_profile_is_not_six_TS_on_qualification", lambda: rc.selection("controlled_rc_graph_off", None), "permits")
    reject("legacy_cannot_receive_RC_proof", lambda: rc.selection("controlled", Path("caller.json")), "Legacy")
    legacy = controller.public_argv(ROOT, ROOT / "manifest.json", "synthetic", "cache", "hand")
    new = controller.public_argv(ROOT, ROOT / "manifest.json", "synthetic", "cache", "hand", profile=rc.PROFILE)
    legacy[legacy.index("--profile") + 1] = rc.PROFILE
    accept("only_fixed_profile_changes_in_public_argv", legacy == new and new[-3:] == ["--", "-ts_max_steps", "3"])
    for method in ("ras", "hand", "centerline"):
        text, records = fixture(method)
        value = rc.coverage(text, records, method)
        accept(method + "_actual_callbacks_not_accepted_steps", value["completed_ijacobian_callbacks"] == 4 and value["graph_growth_notifications"] == 1 and value["no_growth_roles"] == 3)
    text, records = fixture("hand")
    def rewrite(kind, mutation):
        changed = copy.deepcopy(records)
        mutation(changed[kind][0])
        before = line(kind, records[kind][0])
        return text.replace(before, line(kind, changed[kind][0]), 1), changed
    for name, kind, update, token in (
        ("missing_state_independence_ack", "rc_graph_pattern_change", {"state_order_is_not_qualification": "0"}, "registered"),
        ("missing_commit", "rc_graph_pattern_change", {"commit": "0"}, "registered"),
        ("negative_union_count", "rc_graph_preallocation", {"added_unique_entries": "-1"}, "integer"),
        ("numeric_only_claims_union", "rc_graph_preallocation", {"added_unique_entries": "0"}, "cardinality"),
        ("nonfinite_elapsed", "rc_graph_preallocation", {"elapsed_max_s": "nan"}, "numeric"),
        ("inverted_elapsed", "rc_graph_preallocation", {"elapsed_min_s": "1"}, "traversal"),
        ("HWM_not_RSS_or_stage_memory", "rc_graph_preallocation", {"hwm_scope": "current_rss"}, "scope"),
        ("bad_HWM_sum", "rc_graph_preallocation", {"sum_rank_hwm_bytes": "10"}, "bounds"),
        ("globalized_local_counts", "rc_graph_solver_notification", {"scope": "global"}, "scope"),
        ("unmatched_invalidation", "rc_graph_solver_notification", {"outer_invalidated": "1"}, "counts"),
        ("two_distinct_nested_ASMs", "rc_graph_solver_notification", {"inner_post_seen": "2"}, "counts"),
        ("dropped_without_preserved_vectors", "rc_graph_solver_notification", {"galerkin_product_matched": "1", "galerkin_product_dropped": "1", "galerkin_rebuild_pending": "1", "coarse_ksp_preserved": "1"}, "flags"),
        ("physical_on_3D_hand", "rc_graph_solver_notification", {"physical_coarse_retained": "1"}, "mode"),
        ("missing_JacP_role", "rc_graph_preallocation", {"matrix": "Jac"}, "roles"),
        ("skipped_callback", "rc_graph_preallocation", {"callback": "2"}, "callback"),
    ):
        t, r = rewrite(kind, lambda row, u=update: row.update(u))
        reject(name, lambda t=t, r=r: rc.coverage(t, r, "hand"), token)
    reject("raw_receipt_divergence", lambda: rc.coverage(text, {}, "hand"), "receipt")
    reject("unfinished_callback", lambda: rc.coverage(text.rsplit("      [timing", 1)[0], records, "hand"), "complete")
    reject("callback_outside_window", lambda: rc.coverage(line(rc.RECORDS[0], records[rc.RECORDS[0]][0]) + "\n" + text, records, "hand"), "outside")
    reject("duplicate_fields", lambda: rc.coverage(text.replace("enabled=1", "enabled=1 enabled=1", 1), records, "hand"), "Duplicate")
    first = line("rc_graph_solver_notification", records["rc_graph_solver_notification"][0])
    changed = copy.deepcopy(records)
    changed["rc_graph_solver_notification"] = []
    reject("growth_requires_notification", lambda: rc.coverage(text.replace(first + "\n", ""), changed, "hand"), "notification")
    with tempfile.TemporaryDirectory(prefix="ns-exo-rc-small-ts-controls-") as temporary:
        tmp = Path(temporary)
        def save(name, value):
            path = tmp / name
            path.write_text(json.dumps(value) + "\n", encoding="utf-8")
            return rc.fingerprint(path)
        actual = {"code": "success", "data": {"successData": [{"jobId": "123", "state": "SUCCEEDED", "exitCode": 0, "jobExitCode": 0}]}}
        record = save("synthetic-native.json", actual)
        rc.native(record, "123")
        accept("synthetic_SUCCEEDED_0_0_native", True)
        for key, value in (("state", "FAILED"), ("jobId", "124"), ("exitCode", 1), ("jobExitCode", False)):
            broken = copy.deepcopy(actual)
            broken["data"]["successData"][0][key] = value
            bad = save("native-" + key + ".json", broken)
            reject("native_rejects_" + key, lambda b=bad: rc.native(b, "123"), "closure")
        duplicate = tmp / "duplicate.json"
        duplicate.write_text('{"passed":false,"passed":true}')
        reject("duplicate_metadata_key", lambda: rc.read(duplicate), "Duplicate")
        nonfinite = tmp / "nonfinite.json"
        nonfinite.write_text('{"value":1e999}')
        reject("overflow_metadata", lambda: rc.read(nonfinite), "Nonfinite")
        bounded = tmp / "bounded.log"
        bounded.write_bytes(b"abc")
        accept("bounded_log_exact_limit", rc.bounded_text(bounded, 3) == "abc")
        reject("oversized_log_rejected_before_read", lambda: rc.bounded_text(bounded, 2), "bound")
        bounded.write_bytes(b"")
        reject("empty_log_rejected", lambda: rc.bounded_text(bounded), "empty")
        # One completely synthetic registered envelope exercises the closed
        # traversal. This temporary registry never leaves this test module.
        app = tmp / "synthetic-app"
        files = {}
        for name in rc.FILES:
            destination = app / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_text("synthetic source: " + name)
            files[name] = rc.fingerprint(destination)["sha256"]
        cohort = {k: ("1" * 40 if k == "source_commit" else "2" * 64) for k in rc.COHORT_KEYS}
        profile = save("synthetic-profile.json", {"synthetic": "profile"})
        helper = save("synthetic-owner.json", {"synthetic": "owner"})
        filler = save("synthetic-proof.json", {"synthetic": True})
        generic = dict(kind="ns_exo_rc_registered_generic_admission", passed=True, executed_ranks=[1, 2, 4], native_passed=True,
            actual_libpetsc_sha256=cohort["actual_libpetsc_sha256"], platform_profile_sha256=profile["sha256"],
            pde_qualified=False, performance_qualified=False, original_native_terminal=record,
            candidate_headers={name: rc.fingerprint(app / name) for name in rc.FILES[-2:]},
            driver_build=filler, source_index=filler, root_independent_audit=filler)
        generic_ref = save("synthetic-generic.json", generic)
        pair = dict(kind="ns_exo_wk_rc_production_pair_gate", passed=True, expected_cohort=cohort, native_job_id="123", actual_MPI_runs=2,
            native_terminal=record, registered_generic_admission=generic_ref, preparation=filler, original_execution=filler, original_pair_check=filler)
        pair_ref = save("synthetic-pair.json", pair)
        envelope = dict(schema_version=1, kind="ns_exo_rc_small_transient_admission", scope=rc.SCOPE, passed=True,
            expected_cohort=cohort, profile=rc.PROFILE, pde_qualified=False, performance_qualified=False, source_files=files,
            platform_profile=profile, owned_helper=helper, gates={
                "generic_lifecycle": dict(result=generic_ref, native_terminal=record, native_job_id="123"),
                "production_pair": dict(result=pair_ref, native_terminal=record, native_job_id="123")})
        env_ref = save("synthetic-admission.json", envelope)
        previous_env = os.environ.get("NS_EXO_PLATFORM_ENV")
        owner = types.SimpleNamespace(__file__=helper["path"])
        build = {"sha256": cohort["build_receipt_sha256"]}
        try:
            rc.REGISTRATION = dict(admission=env_ref, cohort=cohort, source_files=files, platform_profile=profile, owned_helper=helper)
            os.environ["NS_EXO_PLATFORM_ENV"] = profile["path"]
            accept("closed_synthetic_admission_traverses_both_actual_shaped_gates", rc.admit(env_ref["path"], app, cohort, build, owner) == env_ref)
            wrong = dict(cohort, binary_sha256="3" * 64)
            reject("foreign_FEM_tuple", lambda: rc.admit(env_ref["path"], app, wrong, build, owner), "one reviewed")
            reject("foreign_build_receipt", lambda: rc.admit(env_ref["path"], app, cohort, {"sha256": "3" * 64}, owner), "build receipt")
            destination = app / rc.FILES[-1]
            original = destination.read_bytes()
            destination.write_bytes(original + b"changed")
            reject("source_changed_after_root_registration", lambda: rc.admit(env_ref["path"], app, cohort, build, owner), "source file")
            destination.write_bytes(original)
            os.environ.pop("NS_EXO_PLATFORM_ENV")
            reject("missing_actual_platform_profile", lambda: rc.admit(env_ref["path"], app, cohort, build, owner), "platform profile")
            os.environ["NS_EXO_PLATFORM_ENV"] = profile["path"]
            for name, mutation, token in (
                ("cannot_promote_prerequisite_into_PDE", lambda e: e.update(pde_qualified=True), "scope"),
                ("missing_one_gate", lambda e: e["gates"].pop("production_pair"), "both actual"),
                ("native_job_mismatch", lambda e: e["gates"]["production_pair"].update(native_job_id="124"), "native closure"),
                ("changed_nested_result_bytes", lambda e: e["gates"]["generic_lifecycle"]["result"].update(sha256="0" * 64), "fingerprint"),
            ):
                altered = copy.deepcopy(envelope)
                mutation(altered)
                altered_ref = save(name + ".json", altered)
                rc.REGISTRATION["admission"] = altered_ref
                reject(name, lambda a=altered_ref: rc.admit(a["path"], app, cohort, build, owner), token)
            rc.REGISTRATION["admission"] = env_ref
        finally:
            rc.REGISTRATION = None
            if previous_env is None:
                os.environ.pop("NS_EXO_PLATFORM_ENV", None)
            else:
                os.environ["NS_EXO_PLATFORM_ENV"] = previous_env
        project = tmp / "project"
        project.mkdir()
        output = project / "runs/new/preparation"
        args_prepare = argparse.Namespace(project=project, output=output, profile=rc.PROFILE, rc_qualification=tmp / "caller.json")
        reject("pending_prepare_rejects_before_guard_import_output_or_launch", lambda: controller.prepare(args_prepare), "pending")
        accept("no_output_reserved_by_pending_prepare", not output.exists())
    value = dict(schema_version=1, kind="ns_exo_rc_small_ts_bounded_controls", passed=True, checks=checks,
                 scope="Synthetic only: callback/native/closed admission refusal and public profile boundary; no actual MPI, PDE, scheduler or performance evidence",
                 registration_policy="Only the two independently imported test-module objects use an isolated pending registry; the runtime source literal is not rewritten",
                 new_MPI=0, new_queries=0, new_submissions=0)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")
    print("PASS", len(checks), "bounded RC small-TS controls; zero MPI/query/submit")


def main():
    # The controller imports its own admission-module object. Isolate both
    # objects, so the original pending/forged-proof cases stay meaningful after
    # ROOT registers an actual tuple. No runtime source or deployed module is
    # changed, and neither original dictionary is mutated by a fixture.
    saved = (rc.REGISTRATION, controller.rc.REGISTRATION)
    before = rc.fingerprint(Path(rc.__file__))
    try:
        rc.REGISTRATION = None
        controller.rc.REGISTRATION = None
        isolated_controls()
    finally:
        rc.REGISTRATION, controller.rc.REGISTRATION = saved
        assert rc.same(before, rc.fingerprint(Path(rc.__file__)))


if __name__ == "__main__":
    main()
