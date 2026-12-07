#!/usr/bin/env python3
"""Synthetic failures/parent; exact published RC SDK004 is a cold input."""
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path); module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module); return module
tool = load('hand005_metadata', ROOT/'experiments/ddconf/numerics/large_rc_hand005_retry_plan.py')
old_test = load('old_rc_retry_controls', ROOT/'verify/check-rc-p128-retry-plan.py')


def fixture(root, index_ref, pub_ref):
    previous, write = old_test.fixture(root, index_ref, pub_ref)
    parent = old_test.tool.revision(previous); parent_ref = write('synthetic26.json', parent)
    request = copy.deepcopy(tool.pinned(tool.pinned(previous['hand_failed_execution'])['preparation'])['request'])
    request.update(run_id=tool.OLD, plan_id=tool.OLD, linear_prerequisite_id=None)
    request['files']['final_plan'] = parent_ref
    controller = next(x for x in tool.pinned(index_ref)['files'] if x['relative_path'] == 'experiments/ddconf/final_solver_gate.py')
    prep = write('synthetic004-prep.json', dict(kind='ns_exo_final_solver_preparation', passed=True, cohort=tool.prior.COHORT, controller=controller, request=request))
    intent = dict(scheduler_job_id=tool.JOB, ranks=128, nodes=1, native_wait_seconds=90,
                  native_capture_mode='external_login_observer_v1', isolation_policy='native_exclusive_allocation_v1')
    intent_sha = hashlib.sha256(json.dumps(intent, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode()).hexdigest()
    compute = write('synthetic-compute.json', dict(schema_version=2, kind='ns_exo_external_native_observation_request', capture_mode='external_login_observer_v1',
        scheduler_job_id=tool.JOB, ranks=128, nodes=1, request_nonce='a'*32, created_ns=100, source_intent=intent, source_intent_sha256=intent_sha))
    cleanup = dict(passed=True, remaining_running=[], scope='no child started')
    hardware = write('synthetic-hw.json', dict(schema_version=2, kind='ns_exo_external_cpu_library_probe', passed=False, hardware_observed=False, cpu_class_status='incomplete',
        execution=dict(passed=False, error=tool.WAIT, owned_cleanup=cleanup)))
    execution = write('synthetic-execution.json', dict(schema_version=1, kind='ns_exo_final_solver_execution', passed=False, native_job_id=tool.JOB, error=tool.ERROR,
        preparation=prep, commands=[dict(passed=False, exit_code=2, owned_cleanup=cleanup, log=hardware)], main_launch=None, numerical_and_original_evidence_acceptance=None))
    config = write('synthetic-broker-config.json', dict(schema_version=1, kind='ns_exo_runtime_probe_queue_broker_config', app_commit=tool.prior.COHORT['source_commit'],
        project=request['project'], ranks=128, nodes=1, request_max_age_seconds=60, observer_wait_seconds=90, request=compute['path'], preparation=prep, final_plan=parent_ref))
    ready = write('synthetic-ready.json', dict(kind='ns_exo_runtime_probe_queue_broker_ready', passed=True, config=config, preparation=prep))
    broker = write('synthetic-broker-result.json', dict(schema_version=1, kind='ns_exo_runtime_probe_queue_broker_result', passed=False, job_id=tool.JOB, error=tool.BROKER_ERROR,
        observer_invocations=0, native_queries_by_broker=0, scheduler_submissions=0, config=config, ready=ready))
    terminal = write('synthetic-terminal.json', dict(code='success', data=dict(successData=[dict(jobId=tool.JOB, state='FAILED', exitCode=10001, jobExitCode=1)])))
    final = write('synthetic-final.json', dict(kind='ns_exo_final_solver_final', passed=False, error='ValueError: Original execution/probe/main/controller-stage cleanup not successful'))
    return dict(parent_plan=parent_ref, source_index=index_ref, publication=pub_ref, failed_execution=execution, failed_terminal=terminal,
                failed_final=final, compute_request=compute, broker_result=broker), write


def main():
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('--source-index', type=Path, required=True); p.add_argument('--publication', type=Path, required=True); p.add_argument('--output', type=Path, required=True); args=p.parse_args()
    index, publication = tool.fingerprint(args.source_index), tool.fingerprint(args.publication)
    checks=[]
    def check(name, condition):
        assert condition, name
        checks.append(name)
    with tempfile.TemporaryDirectory(prefix='hand005-metadata-') as tmp:
        refs, write = fixture(Path(tmp), index, publication)
        parent = tool.pinned(refs['parent_plan']); original = {k:Path(v['path']).read_bytes() for k,v in refs.items()}
        result = tool.revision(refs); meta=result['rc_hand005_retry_revision']
        check('synthetic26_to27_append_only', len(result['runs'])==27 and result['runs'][:26]==parent['runs'])
        check('all_parent_fields_unchanged', all(result[k]==v for k,v in parent.items() if k!='runs'))
        check('005_unaccepted_no_repeat_consumed', meta['retry_PDE_passed'] is None and meta['retry_performance_qualified'] is False and meta['baseline_prerequisite_override']['timing_repeat_ids_consumed']==[])
        check('sameP_method_TS_explicit005', meta['baseline_prerequisite_override']['request_field_for_transient']['linear_prerequisite_id']==tool.NEW)
        check('004_failed_and_clock_skew_not_inferred', meta['original_native_state']=='FAILED' and meta['clock_skew_established'] is False)
        check('no_original_metadata_mutation', all(Path(refs[k]['path']).read_bytes()==v for k,v in original.items()))
        count=[0]
        def reject(name,key,edit):
            trial=copy.deepcopy(refs);value=tool.pinned(trial[key]);edit(value);count[0]+=1;trial[key]=write('bad-%d.json'%count[0],value)
            try:tool.revision(trial)
            except (ValueError,KeyError,TypeError):checks.append(name)
            else:raise AssertionError(name+' accepted')
        for name,edit in [('missing_row',lambda x:x['runs'].pop()),('duplicate_row',lambda x:x['runs'].__setitem__(0,x['runs'][1])),
             ('old_cohort',lambda x:x['expected_cohort'].update(binary_sha256='0'*64)),('early_cert',lambda x:x['materialization'].update(actual_final_reader_ranks=[128])),
             ('no_strict_runtime',lambda x:x['runtime_contract'].update(mode='observe')),('wrong_profile',lambda x:x['runs'][-2]['expected'].update(profile='controlled')),
             ('already_revised',lambda x:x.update(rc_hand005_retry_revision={}))]:reject(name,'parent_plan',edit)
        reject('main_started','failed_execution',lambda x:x.update(main_launch={'passed':False}))
        reject('wrong_failure','failed_execution',lambda x:x.update(error='ImportError: unrelated'))
        reject('probe_passed','failed_execution',lambda x:x['commands'][0].update(passed=True))
        reject('probe_cleanup_failed','failed_execution',lambda x:x['commands'][0]['owned_cleanup'].update(passed=False))
        reject('native_promoted','failed_terminal',lambda x:x['data']['successData'][0].update(state='SUCCEEDED',exitCode=0,jobExitCode=0))
        reject('foreign_job','failed_terminal',lambda x:x['data']['successData'][0].update(jobId='1'))
        reject('final_promoted','failed_final',lambda x:x.update(passed=True))
        reject('bad_nonce','compute_request',lambda x:x.update(request_nonce='bad'))
        reject('wrong_computeP','compute_request',lambda x:x.update(ranks=256))
        reject('changed_intent','compute_request',lambda x:x['source_intent'].update(native_wait_seconds=120))
        reject('broker_observer_started','broker_result',lambda x:x.update(observer_invocations=1))
        reject('broker_native_query_started','broker_result',lambda x:x.update(native_queries_by_broker=1))
        reject('broker_promoted','broker_result',lambda x:x.update(passed=True))
        reject('broker_wrong_error','broker_result',lambda x:x.update(error='unrelated'))
        for name,edit in [('wrong_sameP',lambda x:x['request'].update(ranks=256)),('different_manifest',lambda x:x['request']['files']['manifest'].update(sha256='0'*64)),
            ('extra_tolerance',lambda x:x['request'].update(extra_argv=['-ksp_rtol','.1'])),('wrong_preparation_profile',lambda x:x['request'].update(profile_name='controlled'))]:
            value=tool.pinned(tool.pinned(refs['failed_execution'])['preparation']);edit(value);count[0]+=1;pin=write('bad-prep-%d.json'%count[0],value)
            reject(name,'failed_execution',lambda x,pin=pin:x.update(preparation=pin))
        value=tool.pinned(refs['broker_result'])
        config=tool.pinned(value['config']);config['request_max_age_seconds']=90;pin=write('bad-age.json',config)
        reject('wrong_original_broker_age_guard','broker_result',lambda x:x.update(config=pin))
        trial=copy.deepcopy(refs);trial['failed_terminal']['sha256']='0'*64
        try:tool.revision(trial)
        except ValueError:checks.append('wrong_proof_hash')
        else:raise AssertionError('wrong hash accepted')
        target=Path(tmp)/'immutable.json';tool.save(target,result)
        try:tool.save(target,result)
        except FileExistsError:checks.append('immutable_output_no_overwrite')
        else:raise AssertionError('overwrite accepted')
    report=dict(schema_version=1,kind='ns_exo_rc_hand005_retry_controls',passed=True,checks=checks,check_count=len(checks),
        scope='Synthetic26 plan/failure plus exact actual SDK004 metadata;no native or actual plan mutation',new_MPI=0,new_native_queries=0,new_native_submissions=0)
    tool.save(args.output,report);print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':main()
