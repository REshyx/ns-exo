#!/usr/bin/env python3
"""Original observation windows and job identities across solver plan revisions."""
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "experiments/ddconf/numerics"))
import large_closed_scaling as tool


def fixture(folder, seconds=2, declared=2, native_job=123, passed=True, complete_peak=20):
    folder.mkdir()
    index = []
    def file(name, original, data):
        b = (data if isinstance(data, str) else json.dumps(data, sort_keys=True)).encode()
        path = folder / name
        path.write_bytes(b)
        ref = dict(path=original, bytes=len(b), sha256=hashlib.sha256(b).hexdigest())
        index.append(dict(remote_path=original, bytes=len(b), sha256=ref["sha256"], archive_path=str(path)))
        return ref
    run_id = "linear-p128-hand-001"
    public = "/runs/fine/" + run_id
    control = "/controls/" + run_id
    observation = control + "/independent-observation-123"
    exp = dict(case="patient", phase="linear", ranks=128, method="hand", profile="fixed", role="formal")
    contract = dict(mode="require_performance")
    cohort = dict(source_commit="cohort")
    entry = dict(id=run_id, directory=public, expected=exp)
    if declared is not None:
        entry["runtime_observation_policy"] = dict(kind="ns_exo_runtime_observation_policy",
            seconds=declared, pool_with_default_2s=declared == 2)
    plan = file("plan", "/plan.json", dict(kind="ns_exo_large_run_audit_plan", runtime_contract=contract,
        expected_cohort=cohort, scaling_layouts=["128:1x128", "256:2x128"], runs=[entry]))
    request = dict(run_id=run_id, files=dict(final_plan=plan), **exp)
    prep = file("prep", control+"/preparation.json", dict(passed=True, request=request, cohort=cohort,
                                                         public_directory=public))
    native = file("native", observation+"/native.stdout", dict(data=dict(successData=[dict(jobId=native_job,
        state="SUCCEEDED" if passed else "FAILED", currentOperation="EMPTY", exitCode=0, jobExitCode=0)])))
    launch = file("launch", public+"/launch-evidence.json", dict(passed=True, scheduler=dict(job_id=123),
        actual_ranks=128, hosts=["node"], runtime_audit_seconds=seconds))
    memory = [dict(stage=name, available="1", min_rank_hwm_bytes="5", max_rank_hwm_bytes=str(peak),
                   sum_rank_hwm_bytes=str(peak*128-5)) for name, peak in (("ready", 10), ("complete", complete_peak))]
    result = file("result", public+"/result.json", dict(passed=True, records=dict(memory=memory)))
    log = file("log", public+"/solve.log", "".join("BENCH memory "+" ".join(f"{k}={v}" for k,v in record.items())+"\n"
                                                   for record in memory))
    row = dict(plan_id=run_id, path=public, actual_launch={}, expected_execution=exp, passed=True,
               classification="accepted", numerical_and_original_evidence_acceptance=True, timing_qualified=True,
               runtime_contract=dict(scheduler_job_id=123, hosts=["node"], passed=True,
                                     performance_qualified=True, native_state="SUCCEEDED"),
               snapshot_before=[launch,result,log], timing=dict(complete_phase_seconds=24.0))
    batch = file("batch", "/batch.json", dict(kind="ns_exo_large_run_batch_audit", plan=plan, plan_unchanged=True,
        expected_cohort=cohort, runtime_contract=contract, scaling_layouts={"128":[128], "256":[128,128]},
        coverage=dict(planned=1), runs=[row]))
    final = file("final", observation+"/formal-final.json", dict(kind="ns_exo_final_solver_final", passed=passed,
        performance_qualified=passed, runtime_contract_passed=passed, numerical_and_original_evidence_acceptance=passed,
        classification="closed", preparation=prep, native_terminal=native, full_batch_snapshot=batch, selected_run=row))
    archive = folder/"index.json"
    archive.write_text(json.dumps(dict(files=index)), encoding="utf-8")
    return dict(preparation=prep, native=native, final=final), archive


def rejects(runs, expected, include_memory=False):
    try:
        tool.summarize(runs, include_memory)
    except ValueError as error:
        assert expected in str(error), error
    else:
        raise AssertionError("Invalid closed execution accepted")


with TemporaryDirectory() as temp:
    root = Path(temp)
    old = fixture(root/"original", declared=None)
    report = tool.summarize([old])
    assert report["fully_qualified_rows"] == 1 and report["groups"][0]["runtime_observation_seconds"] == 2
    assert report["groups"][0]["P128_to_P256_time_ratio"] is None
    rank_memory = tool.summarize([old], include_memory=True)["executions"][0]["rank_memory"]["stages"]
    assert rank_memory["complete"]["max_rank_hwm_bytes"] == 20
    rejects([fixture(root/"declining", complete_peak=8)], "Cumulative process high-water usage decreased", True)
    longer = tool.summarize([fixture(root/"longer", seconds=10, declared=10)])
    assert longer["groups"][0]["runtime_observation_seconds"] == 10
    rejects([fixture(root/"mismatch", seconds=2, declared=10)], "different actual sampling window")
    rejects([fixture(root/"changed-default", seconds=10, declared=None)], "Declared window differs")
    rejects([fixture(root/"different-native", native_job=456)], "does not select this execution")
    rejects([old, old], "Duplicate job")
    rejected = tool.summarize([fixture(root/"rejected", passed=False)])
    assert rejected["closed_executions"] == 1 and rejected["fully_qualified_rows"] == 0 and not rejected["groups"]
    receipt, index = fixture(root/"tampered")
    (index.parent/"launch").write_bytes(b"{}")
    rejects([(receipt, index)], "Archived proof changed")
print(json.dumps(dict(passed=True, checks=11)))
