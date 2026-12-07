#!/usr/bin/env python3
"""Bounded protocol/CSR counterexamples; never import PETSc or run MPI."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/ddconf/numerics"))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


tool = load("wk_production_gate_controls", ROOT / "experiments/ddconf/numerics/wk_rc_production_pair.py")
comparison = load("wk_independent_frozen_reference", ROOT / "experiments/ddconf/numerics/compare_frozen.py")


def log(mode):
    values = ["BENCH ijac_callback diagnostic=1 callback=1 event=begin callback_limit=1"]
    def stage(name, matrix):
        return ["BENCH ijac_stage diagnostic=1 callback=1 stage=%s matrix=%s event=begin clock=rank_local_no_entry_barrier" % (name, matrix),
                "BENCH ijac_stage diagnostic=1 callback=1 stage=%s matrix=%s event=end elapsed_min_s=.01 elapsed_max_s=.02 scope=local_work_excludes_end_reductions" % (name, matrix)]
    def matrix(name, used):
        return "BENCH ijac_matrix diagnostic=1 callback=1 stage=%s matrix=JacP mat_type_rank0=mpiaij assembled_all=1 getinfo_supported_all=1 info_status=measured scope=assembled_cumulative mallocs_min=0 mallocs_max=0 mallocs_sum=0 nz_used_min=10 nz_used_max=50 nz_used_sum=%d nz_allocated_min=10 nz_allocated_max=50 nz_allocated_sum=200" % (name, used)
    values += stage("wk_update", "none") + stage("fem", "Jac_JacP") + [matrix("after_fem", 100)]
    if mode == "on":
        values += ["BENCH rc_graph_solver_notification callback=1 matrix=JacP outer_seen=1 outer_matched=0 outer_invalidated=0 outer_asm_domains=0 inner_post_seen=0 inner_post_matched=0 inner_post_invalidated=0 inner_post_asm_domains=0 galerkin_product_matched=0 galerkin_product_dropped=0 galerkin_rebuild_pending=0 coarse_ksp_preserved=0 coarse_vectors_preserved=0 physical_coarse_retained=0 scope=rank_local_known_registry",
                   "BENCH rc_graph_pattern_change callback=1 matrix=JacP handler=ns_exo_outer_inner_post_galerkin_v1 preflight=1 commit=1 singleis_setter_called=1 state_order_is_not_qualification=1",
                   "BENCH rc_graph_preallocation enabled=1 callback=1 matrix=JacP owned_row_visits=64 added_unique_entries=12 union_performed=1 elapsed_min_s=.02 elapsed_max_s=.03 policy=controlled_real_cpu_aij_actual_graph_each_callback malloc_counter_scope=new_storage_after_header_replacement hwm_available_all=1 min_rank_hwm_bytes=1024 max_rank_hwm_bytes=2048 sum_rank_hwm_bytes=6000 hwm_scope=since_process_start_at_ensure_end",
                   matrix("after_rc_graph_preallocation", 112)]
    values += stage("rc_insert", "JacP") + stage("rc_assembly", "JacP") + [matrix("after_rc_assembly", 112),
        "BENCH ijac_callback diagnostic=1 callback=1 event=end callback_limit=1", "BENCH ijac_coverage diagnostic=1 event=limit_reached traced_callbacks=1"]
    return "\n".join(values) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    checks = []
    def test(name, value): checks.append(dict(name=name, passed=bool(value)))
    def reject(name, function):
        try: function()
        except (ValueError, KeyError, struct.error): test(name, True)
        else: test(name, False)
    # The current release is deliberately held. These inert source/build values
    # below exercise validation, never declare an actual compiler/MPI result.
    contract = (tool.SOURCE, tool.SOURCE_FILES, tool.ACTUAL_BUILD, tool.REGISTERED_GENERIC_ADMISSION)
    tool.SOURCE = tool.SOURCE_FILES = tool.ACTUAL_BUILD = tool.REGISTERED_GENERIC_ADMISSION = None
    reject("pending_source_is_not_qualified", tool.candidate_tuple)
    reject("missing_actual_generic_admission_refuses_before_path_read", lambda: tool.generic_admission(Path("/not-a-gate")))
    tool.SOURCE = "1" * 40
    tool.SOURCE_FILES = {name: "1" * 64 for name in (
        "src/fem/ns_exo_overlap_test.cxx", "src/fem/centerline_pc.cxx", "src/fem/centerline_pc.hxx",
        "src/fem/wk_rc_graph_preallocation.hxx", "src/fem/fine_pattern_pc.hxx")}
    tool.ACTUAL_BUILD = {"numerical_source_sha256": "2" * 64, "binary_sha256": "3" * 64, "build_receipt_sha256": "4" * 64}
    test("synthetic_closed_source_tuple_shape_only", tool.candidate_tuple()["source_commit"] == "1" * 40)
    original = tool.ACTUAL_BUILD
    try:
        tool.ACTUAL_BUILD = None
        reject("missing_actual_build_refused", tool.candidate_tuple)
    finally:
        tool.ACTUAL_BUILD = original
    for mode in tool.MODES:
        test(mode + "_named_production_log", tool.diagnostics(log(mode), mode)["passed"])
    source = log("on")
    for name, bad in [
        ("old13_observer_is_not_new_on_qualification", log("off")),
        ("missing_graph_counter", source.replace("BENCH rc_graph_preallocation", "IGNORED rc_graph_preallocation")),
        ("missing_solver_notification", source.replace("BENCH rc_graph_solver_notification", "IGNORED rc_graph_solver_notification")),
        ("missing_handler_commit", source.replace("commit=1", "commit=0")),
        ("unknown_handler", source.replace("handler=ns_exo_outer_inner_post_galerkin_v1", "handler=unknown")),
        ("unexpected_unrelated_outer_reset", source.replace("outer_invalidated=0", "outer_invalidated=1")),
        ("missing_counter_order_scope", source.replace("state_order_is_not_qualification=1", "state_order_is_not_qualification=0")),
        ("missing_after_graph_matrix", "\n".join(x for x in source.splitlines() if "stage=after_rc_graph_preallocation" not in x)),
        ("graph_noop_not_positive_coverage", source.replace("added_unique_entries=12", "added_unique_entries=0")),
        ("wrong_graph_increment", source.replace("added_unique_entries=12", "added_unique_entries=11")),
        ("bad_matrix_assembled", source.replace("assembled_all=1", "assembled_all=0")),
        ("bad_graph_scope", source.replace("new_storage_after_header_replacement", "total_all_reallocations")),
        ("nonfinite_graph_time", source.replace("elapsed_min_s=.02", "elapsed_min_s=nan")),
        ("bad_hwm_sum", source.replace("sum_rank_hwm_bytes=6000", "sum_rank_hwm_bytes=2000")),
        ("duplicate_callback_hidden", source + source),
        ("bad_callback", source.replace("callback=1", "callback=2")),
        ("extra_unrecognized_window", source + "BENCH ijac_unrecognized diagnostic=1 callback=1\n"),
    ]:
        reject(name, lambda bad=bad: tool.diagnostics(bad, "on"))
    reject("off_unexpected_new_graph_work", lambda: tool.diagnostics(source, "off"))
    a, b = (0., 0., 0., 3), (1., 0., 0., 3)
    matrix = {a: {a: 2., b: 0.}, b: {a: 0., b: 3.}}
    system = dict(matrix=matrix, rhs={a: 2., b: 3.}, solution={a: 1., b: 1.}, rtol=1.e-4, atol=1.e-6)
    missing_zero = copy.deepcopy(system)
    del missing_zero["matrix"][a][b]
    test("independent_numeric_comparator_would_accept_missing_zero", comparison.compare(system, missing_zero, 1.e-11, 1.e-12)["passed"])
    reject("complete_stored_graph_rejects_missing_explicit_zero", lambda: tool.complete_stored_graph(matrix, missing_zero["matrix"]))
    test("complete_stored_graph_positive", tool.complete_stored_graph(matrix, copy.deepcopy(matrix))["explicit_zero_entries_reference"] == 2)
    changed = copy.deepcopy(system); changed["matrix"][a][a] = 2.01
    test("same_graph_changed_value_rejected_by_full_physical_comparison", not comparison.compare(system, changed, 1.e-11, 1.e-12)["passed"])
    wrong_step = copy.deepcopy(system); wrong_step["solution"][a] = 1.01
    test("same_matrix_bad_step_rejected_by_own_cross_original_targets", not comparison.compare(system, wrong_step, 1.e-11, 1.e-12)["passed"])
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        csr = folder / "complete.bin"
        csr.write_bytes(struct.pack(">4i2i4i4d", 1211216, 2, 2, 4, 2, 2, 0, 1, 0, 1, 2., 0., 0., 3.))
        decoded = comparison.physical_matrix(csr, [a, b])
        test("real_PETSc_binary_all_stored_entries_decoded", decoded == matrix)
        csr.write_bytes(csr.read_bytes()[:-1])
        reject("truncated_export_refused", lambda: comparison.read_csr(csr))
        f = folder / "proof.json"; f.write_text('{"x":1e309}')
        reject("overflow_JSON_refused", lambda: tool.read(f))
        f.write_text('{"x":1,"x":2}')
        reject("duplicate_JSON_key_refused", lambda: tool.read(f))
        r = tool.fp(f); f.write_text('{"x":3}')
        reject("changed_proof_content_refused", lambda: tool.pin(r))
        # Exact ROOT admission is a separate closed metadata prerequisite. This
        # synthetic fixture tests its protocol, not the truth of a native run.
        original_headers = dict(tool.SOURCE_FILES)
        pin = tool.fp(f)
        for name in ("src/fem/wk_rc_graph_preallocation.hxx", "src/fem/fine_pattern_pc.hxx"):
            tool.SOURCE_FILES[name] = pin["sha256"]
        gate = dict(kind="ns_exo_rc_registered_generic_admission", passed=True, executed_ranks=[1, 2, 4], native_passed=True,
            actual_libpetsc_sha256=tool.PETSC, platform_profile_sha256=tool.PROFILE, pde_qualified=False, performance_qualified=False,
            candidate_headers={name: pin for name in ("src/fem/wk_rc_graph_preallocation.hxx", "src/fem/fine_pattern_pc.hxx")},
            driver_build=pin, source_index=pin, original_native_terminal=pin, root_independent_audit=pin)
        admission = folder / "synthetic-generic-admission.json"
        def generic_trial(value):
            admission.write_text(json.dumps(value))
            record = tool.fp(admission)
            tool.REGISTERED_GENERIC_ADMISSION = {key: record[key] for key in ("bytes", "sha256")}
            return tool.generic_admission(admission)
        test("synthetic_generic_metadata_protocol_only", generic_trial(gate)[1]["executed_ranks"] == [1, 2, 4])
        for name, update in (("generic_missing_P4", dict(executed_ranks=[1, 2])), ("generic_native_failure", dict(native_passed=False)),
                             ("generic_cannot_claim_PDE", dict(pde_qualified=True)), ("generic_wrong_PETSc", dict(actual_libpetsc_sha256="0" * 64))):
            bad = copy.deepcopy(gate); bad.update(update)
            reject(name, lambda bad=bad: generic_trial(bad))
        bad = copy.deepcopy(gate); bad["candidate_headers"]["src/fem/fine_pattern_pc.hxx"] = dict(pin, sha256="0" * 64)
        reject("generic_wrong_shared_header", lambda: generic_trial(bad))
        generic_trial(gate)
        admission.write_text(json.dumps(dict(gate, passed=False)))
        reject("changed_generic_admission_content", lambda: tool.generic_admission(admission))
        tool.SOURCE_FILES = original_headers
        # Isolate the terminal protocol. This stub explicitly does not prove a
        # real matrix/run; the production checker is exercised by the real gate.
        control = folder / "control"; (control / "execution").mkdir(parents=True)
        proof = tool.fp(f)
        prepared = control / "preparation.json"
        plan = dict(public_commands=dict(off=["off-public"], on=["on-public"]), python="python3", pins=[proof])
        tool.save(prepared, plan)
        prepared_fp = tool.fp(prepared)
        commands = [["off-public"], ["on-public"], ["python3", str(control / "pair-checker.py"), "--preparation", str(prepared),
            "--output", str(control / "execution/pair-result.json")]]
        engine = dict(preparation=prepared_fp, scheduled_preparation_sha256=prepared_fp["sha256"], passed=True,
            commands=[dict(argv=a, passed=True, owned_cleanup=dict(passed=True, remaining_running=[])) for a in commands],
            source_before=dict(commit=tool.SOURCE, clean=True), source_after=dict(commit=tool.SOURCE, clean=True), pins_before=[proof], pins_after=[proof])
        pair = dict(kind="ns_exo_wk_rc_production_pair_check", passed=True, preparation=prepared_fp)
        native = dict(code="success", data=dict(successData=[dict(jobId="42", state="SUCCEEDED", exitCode=0, jobExitCode=0)]))
        original_check = tool.check
        try:
            tool.check = lambda path: dict(pair, native_job_id="42", performance_qualified=False)
            def terminal_trial(e=engine, n=native, c=pair):
                for path, value in [(control / "execution/bootstrap-result.json", e), (control / "execution/pair-result.json", c), (control / "native.json", n)]:
                    path.write_text(json.dumps(value))
                return tool.finalize(SimpleNamespace(preparation=prepared, native_terminal=control / "native.json",
                    native_terminal_sha256=tool.fp(control / "native.json")["sha256"]))
            test("synthetic_terminal_protocol_only_positive", terminal_trial()["passed"])
            def bad_engine(name, mutate):
                e = copy.deepcopy(engine); mutate(e)
                reject(name, lambda: terminal_trial(e=e))
            def bad_native(name, mutate):
                n = copy.deepcopy(native); mutate(n["data"]["successData"][0])
                reject(name, lambda: terminal_trial(n=n))
            bad_native("FAILED_native_never_promoted", lambda x: x.update(state="FAILED", exitCode=10001, jobExitCode=1))
            bad_native("foreign_native_job_refused", lambda x: x.update(jobId="43"))
            bad_native("nonzero_native_job_exit_refused", lambda x: x.update(jobExitCode=1))
            bad_engine("wrong_scheduled_preparation_refused", lambda x: x.update(scheduled_preparation_sha256="0" * 64))
            bad_engine("hidden_bad_cleanup_not_deduplicated", lambda x: x["commands"][1]["owned_cleanup"].update(remaining_running=[123]))
            bad_engine("different_executed_argv_refused", lambda x: x["commands"][0].update(argv=["other-public"]))
            bad_engine("missing_before_library_pin_refused", lambda x: x.update(pins_before=[]))
            bad_engine("foreign_after_source_refused", lambda x: x["source_after"].update(commit="0" * 40))
            old = dict(pair, kind="ns_exo_ijacobian_stage_pair_check")
            reject("old_generic_checker_not_production_gate", lambda: terminal_trial(c=old))
        finally:
            tool.check = original_check
    tool.SOURCE, tool.SOURCE_FILES, tool.ACTUAL_BUILD, tool.REGISTERED_GENERIC_ADMISSION = contract
    report = dict(schema_version=1, kind="ns_exo_wk_rc_production_pair_controls", passed=all(x["passed"] for x in checks), checks=checks,
                  scope="Synthetic bounded protocol/complete-CSR counterexamples only; actual candidate production on/off has not run", actual_MPI=0, actual_native_queries=0,
                  actual_native_submissions=0, actual_production_pair_qualified=False)
    tool.save(args.output, report)
    print(json.dumps(dict(passed=report["passed"], checks=len(checks), output=str(args.output))))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
