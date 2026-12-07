#!/usr/bin/env python3
"""Synthetic failures/plan, with the exact real SDK004 metadata as cold input."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import tempfile

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('rc_p128_retry',ROOT/'experiments/ddconf/numerics/large_rc_p128_retry_plan.py')
tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)


def fixture(root,index_ref,publication_ref):
    def write(name,value):tool.save(root/name,value);return tool.fingerprint(root/name)
    index=tool.pinned(index_ref);policy=next(x for x in index['files'] if x['relative_path']=='experiments/ddconf/rc_gate_policy.py')
    app=root/'synthetic-app';runroot=app/'runs/ddconf/synthetic-rc-campaign';rows=[]
    for p in (128,256):
        for m in ('ras','hand','centerline'):
            for phase,number in [('linear','001'),('transient','001'),('linear','002'),('linear','003')]:
                name='%s-p%d-%s-%s'%(phase,p,m,number);rows.append(dict(id=name,directory=str(runroot/name),
                    expected=dict(case='fine1-red1-cache',method=m,phase=phase,profile=tool.PROFILE,role='formal',ranks=p,threads_per_rank=1),
                    runtime_evidence=dict(execution_path=str(runroot/'runtime-evidence'/name/'runtime-execution.json'),status='not_observed_by_materializer')))
    cohort=dict(tool.COHORT,manifest_sha256='b'*64,final_admission_sha256='c'*64,mesh_format='petsc_hdf5')
    parent=dict(schema_version=1,kind='ns_exo_large_run_audit_plan',policy_id=tool.POLICY,expected_cohort=cohort,runs=rows,
        scaling_layouts=['128:1x128','256:2x128'],runtime_contract=dict(mode='require_performance',native_capture_mode='external_login_observer_v1',UCX_TLS='tcp,sm,self',
            profile=dict(sha256='a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948'),
            expected_cpu_class=dict(sha256='939f58406a2983d78e78ee9114d5be664bbc8ab54629d23fe617dfd1eb2bcad6')),
        materialization=dict(kind='ns_exo_final_solver_audit_materialization',passed=True,actual_final_reader_ranks=[128,256],
            rc_policy_source=policy,inputs=dict(declaration=dict(scope='synthetic only'),manifest=dict(sha256='b'*64))))
    refs=dict(parent_plan=write('synthetic-parent.json',parent),source_index=index_ref,publication=publication_ref)
    controller=next(x for x in index['files'] if x['relative_path']=='experiments/ddconf/final_solver_gate.py')
    for m in tool.METHODS:
        old='linear-p128-%s-001'%m;request=dict(schema_version=2,policy_id=tool.POLICY,cohort=tool.COHORT,run_id=old,plan_id=old,ranks=128,nodes=1,
            method=m,phase='linear',profile_name=tool.PROFILE,role='formal',composition='multiplicative',coarse_weight=1,extra_argv=[],project=str(app),campaign='synthetic-rc-campaign',
            files=dict(final_plan=refs['parent_plan'],manifest=dict(sha256='b'*64),admission=dict(sha256='c'*64),capacity_final=dict(scope='synthetic only')))
        prep=write(m+'-prep.json',dict(kind='ns_exo_final_solver_preparation',passed=True,cohort=tool.COHORT,controller=controller,request=request))
        execution=dict(schema_version=1,kind='ns_exo_final_solver_execution',passed=False,error=tool.ERROR,native_job_id=tool.JOBS[m],commands=[dict(passed=True)],preparation=prep)
        terminal=dict(code='success',data=dict(successData=[dict(jobId=tool.JOBS[m],state='FAILED',exitCode=10001,jobExitCode=1)]))
        final=dict(kind='ns_exo_final_solver_final',passed=False,error='ValueError: Original execution/probe/main/controller-stage cleanup not successful')
        for key,value in [('execution',execution),('terminal',terminal),('final',final)]:refs[m+'_failed_'+key]=write(m+'-'+key+'.json',value)
    return refs,write


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--source-index',type=Path,required=True);parser.add_argument('--publication',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    index_ref,pub_ref=tool.fingerprint(args.source_index),tool.fingerprint(args.publication)
    assert tool.same(index_ref,tool.INDEX) and tool.same(pub_ref,tool.PUBLICATION)
    checks=[]
    def check(name,passed):assert passed,name;checks.append(dict(name=name,passed=True))
    with tempfile.TemporaryDirectory(prefix='rc-p128-retry-') as tmp:
        refs,write=fixture(Path(tmp),index_ref,pub_ref);parent=tool.pinned(refs['parent_plan']);before={k:Path(v['path']).read_bytes() for k,v in refs.items()}
        result=tool.revision(refs);meta=result['rc_p128_loader_path_retry_revision']
        check('synthetic_24_to26_append_only',len(result['runs'])==26 and result['runs'][:24]==parent['runs'])
        check('all_parent_fields_runtime_materialization_preserved',all(result[k]==v for k,v in parent.items() if k!='runs'))
        check('two004_unaccepted_and_repeat_numbers_unconsumed',all(x['candidate_currently_accepted'] is False and x['timing_repeat_ids_consumed']==[] for x in meta['baseline_prerequisites'].values()))
        check('transient_request_fields_explicit004',all(x['request_field_for_transient']['linear_prerequisite_id']=='linear-p128-%s-004'%m for m,x in meta['baseline_prerequisites'].items()))
        check('old_failed001_forever_retained',all(x['original_native_state']=='FAILED' and x['retry_PDE_passed'] is None for x in meta['original_failures']))
        check('sameP_capacity_only_referenced_no_reexecution',meta['capacity_reexecutions']==meta['new_solver_executions']==0)
        check('original_bytes_not_modified',all(Path(refs[k]['path']).read_bytes()==v for k,v in before.items()))
        counter=[0]
        def reject(name,key,edit):
            counter[0]+=1;trial=copy.deepcopy(refs);value=tool.pinned(refs[key]);edit(value);trial[key]=write('bad-%d.json'%counter[0],value)
            try:tool.revision(trial)
            except (ValueError,KeyError,TypeError):check(name,True)
            else:raise AssertionError(name+' accepted')
        reject('missing_original_row','parent_plan',lambda x:x['runs'].pop())
        reject('same_count_duplicate_row','parent_plan',lambda x:x['runs'].__setitem__(0,copy.deepcopy(x['runs'][1])))
        reject('already_revised','parent_plan',lambda x:x.update(rc_p128_loader_path_retry_revision={}))
        reject('old_f623_cohort','parent_plan',lambda x:x['expected_cohort'].update(numerical_source_sha256='f'*64))
        reject('early128_only_certificate','parent_plan',lambda x:x['materialization'].update(actual_final_reader_ranks=[128]))
        reject('observation_mode_runtime','parent_plan',lambda x:x['runtime_contract'].update(mode='observe'))
        reject('changed_expected_cpu','parent_plan',lambda x:x['runtime_contract']['expected_cpu_class'].update(sha256='0'*64))
        reject('wrong_sameP_layout','parent_plan',lambda x:x.update(scaling_layouts=['128:2x64','256:2x128']))
        for m in tool.METHODS:
            reject(m+'_unrelated_error',m+'_failed_execution',lambda x:x.update(error='ImportError: unrelated'))
            reject(m+'_main_started',m+'_failed_execution',lambda x:x.update(main_launch={'passed':False}))
            reject(m+'_hardware_command_failed',m+'_failed_execution',lambda x:x['commands'][0].update(passed=False))
            reject(m+'_native_promoted',m+'_failed_terminal',lambda x:x['data']['successData'][0].update(state='SUCCEEDED',exitCode=0,jobExitCode=0))
            reject(m+'_foreign_job',m+'_failed_terminal',lambda x:x['data']['successData'][0].update(jobId='9'))
            reject(m+'_final_promoted',m+'_failed_final',lambda x:x.update(passed=True))
            execution=tool.pinned(refs[m+'_failed_execution'])
            for name,edit in [('changed_profile',lambda x:x['request'].update(profile_name='controlled')),
                              ('other_cohort',lambda x:x['cohort'].update(binary_sha256='0'*64)),
                              ('changed_weight',lambda x:x['request'].update(coarse_weight=2)),
                              ('extra_tolerance',lambda x:x['request'].update(extra_argv=['-ksp_rtol','0.1'])),
                              ('different_manifest',lambda x:x['request']['files']['manifest'].update(sha256='d'*64)),
                              ('other_controller',lambda x:x['controller'].update(sha256='0'*64))]:
                prep=copy.deepcopy(tool.pinned(execution['preparation']));edit(prep);counter[0]+=1;new=write('prep-bad-%d.json'%counter[0],prep)
                reject(m+'_'+name,m+'_failed_execution',lambda x,new=new:x.update(preparation=new))
        # Direct semantics on exact real publication format, independently of
        # the top-level whole-file SHA refusals.
        sdk=tool.pinned(index_ref);pub=tool.pinned(pub_ref)
        for name,target,edit in [('bad_sdk_source','index',lambda x:x.update(source_commit='0'*40)),
            ('bad_consumer_leaf','index',lambda x:next(r for r in x['files'] if r['relative_path']=='experiments/ddconf/numerics/large_runtime_audit.py').update(sha256='0'*64)),
            ('failed_installed_after','pub',lambda x:x['source_after'].update(passed=False)),
            ('missing_template_check','pub',lambda x:x['steps'].pop()),('bad_child_cleanup','pub',lambda x:x['steps'][0]['cleanup'].update(passed=False)),
            ('failed_legacy_controls','pub',lambda x:x.update(legacy_controls_executed=False)),('software_claims_PDE','pub',lambda x:x.update(large_pde_success=True))]:
            a,b=copy.deepcopy(sdk),copy.deepcopy(pub);edit(a if target=='index' else b)
            try:tool.software(a,b,index_ref,parent)
            except (ValueError,KeyError,TypeError):check(name,True)
            else:raise AssertionError(name+' accepted')
        bad=copy.deepcopy(refs);bad.pop('centerline_failed_final')
        try:tool.revision(bad)
        except ValueError:check('both_closed_failures_required',True)
        else:raise AssertionError('missing failure accepted')
        output=Path(tmp)/'immutable.json';tool.save(output,result)
        try:tool.save(output,result)
        except FileExistsError:check('immutable_output_refusal',True)
        else:raise AssertionError('overwrite accepted')
    report=dict(schema_version=1,kind='ns_exo_rc_p128_retry_plan_controls',passed=True,checks=checks,
        actual_sdk_index=index_ref,actual_publication=pub_ref,scope='Synthetic plan/failures; exact SDK004 metadata cold format; no actual plan revised',
        new_MPI=0,new_native_queries=0,new_native_submissions=0)
    tool.save(args.output,report);print(json.dumps(dict(passed=True,checks=len(checks),output=str(args.output))))


if __name__=='__main__':main()
