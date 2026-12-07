#!/usr/bin/env python3
"""Append one RC-v4 P128 hand005 after its closed pre-worker broker refusal."""
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import re

spec = importlib.util.spec_from_file_location('rc_retry_metadata', Path(__file__).with_name('large_rc_p128_retry_plan.py'))
prior = importlib.util.module_from_spec(spec); spec.loader.exec_module(prior)
require, pinned, same, fingerprint, save = prior.require, prior.pinned, prior.same, prior.fingerprint, prior.save
OLD, NEW, JOB = 'linear-p128-hand-004', 'linear-p128-hand-005', '2192107'
ERROR = 'ValueError: Strict same-allocation probe failed; main not launched'
WAIT = 'ValueError: external login observer wait deadline; no in-allocation CLI fallback'
BROKER_ERROR = 'ValueError: request too old or clock ordering unknown; no late observer'
KEYS = ('parent_plan', 'source_index', 'publication', 'failed_execution', 'failed_terminal', 'failed_final', 'compute_request', 'broker_result')


def clean(value):
    return value.get('owned_cleanup', {}).get('passed') is True and value['owned_cleanup'].get('remaining_running') == []


def revision(refs):
    require(set(refs) == set(KEYS), 'Exactly the original26 plan/software/failure/request/broker proofs required')
    require(same(refs['source_index'], prior.INDEX) and same(refs['publication'], prior.PUBLICATION), 'Exact RC SDK004 publication required')
    data = {k: pinned(v) for k, v in refs.items()}; parent = data['parent_plan']
    ids = {'%s-p%d-%s-001' % (phase, p, m) for phase in ('linear', 'transient') for p in (128, 256) for m in ('ras', 'hand', 'centerline')}
    ids |= {'linear-p%d-%s-%s' % (p, m, n) for p in (128, 256) for m in ('ras', 'hand', 'centerline') for n in ('002', '003')}
    ids |= {'linear-p128-hand-004', 'linear-p128-centerline-004'}
    require(parent.get('schema_version') == 1 and parent.get('kind') == 'ns_exo_large_run_audit_plan' and
            parent.get('policy_id') == prior.POLICY and 'rc_hand005_retry_revision' not in parent and
            len(parent.get('runs', [])) == 26 and {x['id'] for x in parent['runs']} == ids and
            len({x['directory'] for x in parent['runs']}) == 26, 'Original26 rows must remain intact')
    material = parent.get('materialization', {}); runtime = parent.get('runtime_contract', {})
    require(material.get('passed') is True and material.get('actual_final_reader_ranks') == [128, 256] and
            all(parent.get('expected_cohort', {}).get(k) == v for k, v in prior.COHORT.items()) and
            parent.get('scaling_layouts') == ['128:1x128', '256:2x128'] and runtime.get('mode') == 'require_performance' and
            runtime.get('native_capture_mode') == 'external_login_observer_v1' and runtime.get('UCX_TLS') == 'tcp,sm,self' and
            runtime.get('profile', {}).get('sha256') == 'a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948' and
            runtime.get('expected_cpu_class', {}).get('sha256') == '939f58406a2983d78e78ee9114d5be664bbc8ab54629d23fe617dfd1eb2bcad6', 'Strict unchanged joint cohort/runtime required')
    earlier = parent.get('rc_p128_loader_path_retry_revision', {})
    require(earlier.get('passed') is True and earlier.get('preserved_original_rows') == 24 and earlier.get('appended_rows') == 2 and
            earlier.get('baseline_prerequisites', {}).get('hand', {}).get('candidate_linear_id') == OLD,
            'Original001 failures and004 prospective baseline must remain')
    indexed = prior.software(data['source_index'], data['publication'], refs['source_index'], parent)
    original = next(x for x in parent['runs'] if x['id'] == OLD)
    expected = dict(case='fine1-red1-cache', method='hand', phase='linear', profile=prior.PROFILE, role='formal', ranks=128, threads_per_rank=1)
    require(original.get('expected') == expected, 'Only the exact RC-v4 hand/P128 linear row is in scope')
    execution, final = data['failed_execution'], data['failed_final']
    jobs = data['failed_terminal'].get('data', {}).get('successData', [])
    require(data['failed_terminal'].get('code') == 'success' and len(jobs) == 1 and str(jobs[0].get('jobId')) == JOB and
            jobs[0].get('state') == 'FAILED' and type(jobs[0].get('exitCode')) is int and jobs[0]['exitCode'] == 10001 and
            type(jobs[0].get('jobExitCode')) is int and jobs[0]['jobExitCode'] == 1, 'Original own job FAILED/nonzero required')
    commands = execution.get('commands', [])
    require(execution.get('schema_version') == 1 and execution.get('kind') == 'ns_exo_final_solver_execution' and
            execution.get('passed') is False and execution.get('native_job_id') == JOB and execution.get('error') == ERROR and
            len(commands) == 1 and commands[0].get('passed') is False and commands[0].get('exit_code') == 2 and clean(commands[0]) and
            not execution.get('main_launch') and not execution.get('numerical_and_original_evidence_acceptance'), 'Exact pre-main failed probe required')
    hardware_ref = commands[0]['log']; hardware = pinned(hardware_ref); waiting = hardware.get('execution', {})
    require(hardware.get('kind') == 'ns_exo_external_cpu_library_probe' and hardware.get('schema_version') == 2 and hardware.get('passed') is False and
            hardware.get('hardware_observed') is False and hardware.get('cpu_class_status') == 'incomplete' and waiting.get('passed') is False and
            waiting.get('error') == WAIT and clean(waiting) and waiting['owned_cleanup'].get('scope') == 'no child started', 'Actual wait failure without workers required')
    require(final.get('kind') == 'ns_exo_final_solver_final' and final.get('passed') is False and
            final.get('error') == 'ValueError: Original execution/probe/main/controller-stage cleanup not successful', 'Original one-shot finalize must remain failed')
    prep_ref = execution['preparation']; prep = pinned(prep_ref); request = prep.get('request', {}); files = request.get('files', {})
    require(prep.get('kind') == 'ns_exo_final_solver_preparation' and prep.get('passed') is True and prep.get('cohort') == prior.COHORT and
            prep.get('controller', {}).get('sha256') == indexed['experiments/ddconf/final_solver_gate.py']['sha256'] and
            request.get('cohort') == prior.COHORT and request.get('policy_id') == prior.POLICY and request.get('profile_name') == prior.PROFILE and
            request.get('run_id') == request.get('plan_id') == OLD and request.get('ranks') == 128 and request.get('nodes') == 1 and
            request.get('method') == 'hand' and request.get('phase') == 'linear' and request.get('role') == 'formal' and
            request.get('composition') == 'multiplicative' and type(request.get('coarse_weight')) is int and request['coarse_weight'] == 1 and
            request.get('extra_argv') == [] and request.get('linear_prerequisite_id') is None and same(files.get('final_plan', {}), refs['parent_plan']) and
            files.get('manifest', {}).get('sha256') == parent['expected_cohort']['manifest_sha256'] and
            files.get('admission', {}).get('sha256') == parent['expected_cohort']['final_admission_sha256'] and
            Path(request['project'])/'runs/ddconf'/request['campaign']/OLD == Path(original['directory']), 'Original request/cohort/common input differs')
    compute = data['compute_request']; intent = compute.get('source_intent', {})
    digest = hashlib.sha256(json.dumps(intent, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    require(compute.get('schema_version') == 2 and compute.get('kind') == 'ns_exo_external_native_observation_request' and
            compute.get('capture_mode') == 'external_login_observer_v1' and compute.get('scheduler_job_id') == JOB and
            compute.get('ranks') == 128 and compute.get('nodes') == 1 and re.fullmatch('[0-9a-f]{32}', str(compute.get('request_nonce', ''))) and
            type(compute.get('created_ns')) is int and compute['created_ns'] > 0 and compute.get('source_intent_sha256') == digest and
            intent.get('scheduler_job_id') == JOB and intent.get('ranks') == 128 and intent.get('nodes') == 1 and
            intent.get('native_wait_seconds') == 90 and intent.get('native_capture_mode') == 'external_login_observer_v1' and
            intent.get('isolation_policy') == 'native_exclusive_allocation_v1', 'Original typed compute request/unchanged90s wait required')
    broker = data['broker_result']; config_ref = broker['config']; config = pinned(config_ref); ready_ref = broker['ready']; ready = pinned(ready_ref)
    require(broker.get('schema_version') == 1 and broker.get('kind') == 'ns_exo_runtime_probe_queue_broker_result' and broker.get('passed') is False and
            broker.get('job_id') == JOB and broker.get('error') == BROKER_ERROR and
            all(type(broker.get(k)) is int and broker[k] == 0 for k in ('observer_invocations', 'native_queries_by_broker', 'scheduler_submissions')),
            'Original zero-observer broker refusal required')
    require(config.get('kind') == 'ns_exo_runtime_probe_queue_broker_config' and config.get('schema_version') == 1 and
            config.get('app_commit') == prior.COHORT['source_commit'] and config.get('project') == request['project'] and
            config.get('ranks') == 128 and config.get('nodes') == 1 and config.get('request_max_age_seconds') == 60 and
            config.get('observer_wait_seconds') == 90 and config.get('request') == refs['compute_request']['path'] and
            same(config.get('preparation', {}), prep_ref) and same(config.get('final_plan', {}), refs['parent_plan']) and
            ready.get('kind') == 'ns_exo_runtime_probe_queue_broker_ready' and ready.get('passed') is True and
            same(ready.get('config', {}), config_ref) and same(ready.get('preparation', {}), prep_ref), 'Original broker config/READY/preparation linkage differs')
    result = copy.deepcopy(parent); retry = copy.deepcopy(original); directory = Path(original['directory'])
    retry.update(id=NEW, directory=str(directory.with_name(NEW)), plan_origin='explicit_rc_p128_hand_pre_worker_broker_retry')
    retry['runtime_evidence'] = dict(execution_path=str(directory.parent/'runtime-evidence'/NEW/'runtime-execution.json'), status='not_observed_by_protocol_revision')
    result['runs'].append(retry)
    result['rc_hand005_retry_revision'] = dict(schema_version=1, kind='ns_exo_rc_hand005_pre_worker_broker_retry_revision', passed=True,
        scope='Append-only small-proof plan metadata; no solver/capacity/runtime/PDE acceptance', inputs=copy.deepcopy(refs),
        linked_failure_proofs=dict(preparation=prep_ref, hardware=hardware_ref, broker_config=config_ref, broker_READY=ready_ref),
        original_attempt_id=OLD, original_job_id=JOB, original_native_state='FAILED', original_main_attempted=False, original_workers_started=False,
        original_observer_invocations=0, classification='pre_worker_request_age_or_clock_order_guard_refusal_and_compute_wait_expiry',
        clock_skew_established=False, retry_attempt_id=NEW, retry_PDE_passed=None, retry_performance_qualified=False,
        baseline_prerequisite_override=dict(candidate_linear_id=NEW, supersedes_candidate_linear_id=OLD,
            replaces_success_requirement_for=['transient-p128-hand-001', 'linear-p128-hand-002', 'linear-p128-hand-003'],
            requires_actual_strict_linear_pass_before_each_start=True, candidate_currently_accepted=False, timing_repeat_ids_consumed=[],
            request_field_for_transient=dict(linear_prerequisite_id=NEW), original_failures_retained=True),
        preserved_original_rows=26, appended_rows=1, referenced_existing_same_P_capacity=copy.deepcopy(files['capacity_final']),
        unchanged_software_source=prior.SOURCE, unchanged_runtime_consumer=prior.CONSUMER,
        pre_submit_policy=dict(ROOT_review_then_bounded_broker_READY_live_process_and_fresh_heartbeat_required=True,
            actual_request_age_and_clock_policy_requires_ROOT_review=True, compute_wait_seconds_unchanged=90,
            actual_future_broker_or_submission_observed=False),
        new_solver_executions=0, new_native_queries=0, generator=fingerprint(__file__),
        limitations=['FAILED terminal plus age-guard text does not establish clock skew.',
            '005 can become a baseline only after full actual strict acceptance;002/003 remain unused repeats.',
            'Linear repeat prerequisites remain an explicit ROOT read-only check;transient uses gate_transient with explicit005.',
            'No existing geometry/capacity/PDE/runtime proof is requalified by this revision.'])
    require(result['runs'][:26] == parent['runs'] and all(result[k] == v for k, v in parent.items() if k != 'runs'), 'Original26 plan field changed')
    for ref in [*refs.values(), prep_ref, hardware_ref, config_ref, ready_ref]:
        require(same(ref, fingerprint(ref['path'])), 'Original metadata drift during revision')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in KEYS:
        flag = key.replace('_', '-'); parser.add_argument('--'+flag, type=Path, required=True); parser.add_argument('--'+flag+'-sha256', required=True)
    parser.add_argument('--output', type=Path, required=True); args = parser.parse_args()
    try:
        refs = {k: fingerprint(getattr(args, k)) for k in KEYS}
        require(all(refs[k]['sha256'] == getattr(args, k+'_sha256') for k in KEYS), 'Explicit original input SHA differs')
        result = revision(refs); save(args.output, result)
        print(json.dumps(dict(metadata_revision_passed=True, planned_rows=27, output=fingerprint(args.output), new_solver_executions=0))); return 0
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print(json.dumps(dict(passed=False, error=type(exc).__name__+': '+str(exc), new_solver_executions=0))); return 1


if __name__ == '__main__':
    raise SystemExit(main())
