#!/usr/bin/env python3
"""Append two fixed baseline repeat replacements; no solver/scheduler action."""
import argparse
import copy
import hashlib
import json
from pathlib import Path, PurePosixPath

from large_protocol_retry_plan import fingerprint, read, require, same
from large_run_audit import Resolver

PARENT_SHA = 'c633c9c0fe18f65c53ba6680e06ad3cb19904a75c677ada786300d52a5cc7c1f'
OLD = {'hand005': ('linear-p256-hand-003','linear-p256-hand-005','2192025','linear-p256-hand-004'),
       'centerline006': ('linear-p256-centerline-003','linear-p256-centerline-006','2192630','linear-p256-centerline-002')}


def policy(mode):
    old,new,job,parent = OLD[mode]
    method = 'hand' if mode=='hand005' else 'centerline'
    seconds = 10 if mode=='hand005' else 2
    return dict(schema_version=1,kind='ns_exo_runtime_observation_policy',
        policy_id='baseline-p256-'+method+'-'+new.rsplit('-',1)[1]+'-window%d-v1'%seconds,
        seconds=seconds,strict_linear_prerequisite=parent,pool_with_default_2s=seconds==2)


def revision(data,refs,mode):
    old,new,job,parent_id = OLD[mode]
    base,execution,terminal,final,prep,parent_final = (data[k]for k in
        ('parent_plan','failed_execution','failed_terminal','failed_final','failed_preparation','accepted_parent_final'))
    require(base.get('schema_version')==1 and base.get('kind')=='ns_exo_large_run_audit_plan' and
            base.get('runtime_contract',{}).get('mode')=='require_performance' and
            base.get('expected_cohort',{}).get('source_commit')=='4c6568e0f26e07753e51864671a60892e298b376',
            'Original baseline strict plan required')
    if mode=='hand005':
        require(refs['parent_plan']['sha256']==PARENT_SHA and len(base['runs'])==31,'Exact original31-row plan required')
    else:
        require(len(base['runs'])==32 and base.get('baseline_hand005_runtime_retry',{}).get('retry_id')=='linear-p256-hand-005',
                'Append centerline only after the preserved hand005 revision')
    require(len({r['id']for r in base['runs']})==len(base['runs']) and not any(r['id']==new for r in base['runs']), 'Retry ID is already used')
    original = [r for r in base['runs']if r['id']==old]
    require(len(original)==1,'Original failed row absent')
    method = 'hand' if mode=='hand005' else 'centerline'
    require(original[0]['expected']==dict(case='fine1-red1-cache',method=method,phase='linear',profile='controlled',role='formal',ranks=256,threads_per_rank=1),
            'Original baseline P256/method labels differ')
    jobs = terminal.get('data',{}).get('successData',[])
    require(len(jobs)==1 and str(jobs[0].get('jobId'))==job and jobs[0].get('state')=='FAILED' and
            jobs[0].get('exitCode')==10001 and jobs[0].get('jobExitCode')==1,'Preserve original native failure')
    require(execution.get('passed')is False and str(execution.get('native_job_id'))==job and final.get('passed')is False and
            final.get('classification')=='missing_or_mismatched_original_evidence' and same(execution['preparation'],refs['failed_preparation']),
            'Original unsuccessful execution/final/preparation linkage differs')
    request = prep['request']
    require(prep.get('passed')is True and request.get('run_id')==request.get('plan_id')==old and request.get('method')==method and
            request.get('ranks')==256 and request.get('nodes')==2 and request.get('phase')=='linear' and
            request.get('cohort',{}).get('source_commit')=='4c6568e0f26e07753e51864671a60892e298b376', 'Failed preparation labels/cohort differ')
    if mode=='hand005':
        require(execution.get('error')=='ValueError: Complete actual runtime-affinity samples are required' and
                len(execution.get('commands',[]))==2 and all(c.get('passed')is True for c in execution['commands']),
                'Only the original post-main sample-coverage failure is in scope')
        launch = data['failed_main_launch']
        require(launch.get('passed')is True and launch.get('launcher_exit')==0 and
                {x['rank']for x in launch['rank_records']}==set(range(256)) and
                len(launch['runtime_rank_records'])==255 and {x['rank']for x in launch['runtime_rank_records']}==set(range(1,256)),
                'Actual rank0-only main evidence gap differs')
    else:
        require(execution.get('error')=='ValueError: Strict same-allocation probe failed; main not launched' and
                len(execution.get('commands',[]))==1 and execution['commands'][0].get('passed')is False and not execution.get('main_launch'),
                'Only the original hardware-stage failure before main is in scope')
    require(parent_final.get('kind')=='ns_exo_final_solver_final' and
            all(parent_final.get(k)is True for k in ('passed','performance_qualified','runtime_contract_passed','numerical_and_original_evidence_acceptance')) and
            parent_final['selected_run']['plan_id']==parent_id,'Original strict same-P/method parent final required')
    result = copy.deepcopy(base)
    row = copy.deepcopy(original[0])
    directory = PurePosixPath(row['directory']).with_name(new)
    row.update(id=new,directory=str(directory),plan_origin='explicit_preserved_baseline_repeat_runtime_retry',runtime_observation_policy=policy(mode))
    row['runtime_evidence'] = dict(execution_path=str(directory.parent/'runtime-evidence'/new/'runtime-execution.json'),status='not_observed_by_repeat_revision')
    result['runs'].append(row)
    result['baseline_'+mode+'_runtime_retry'] = dict(schema_version=1,kind='ns_exo_fixed_baseline_repeat_retry_revision',
        passed=True,metadata_only=True,original_failed_id=old,retry_id=new,original_failed_job=job,
        strict_linear_prerequisite=parent_id,inputs=copy.deepcopy(refs),runtime_observation_policy=policy(mode),
        original_failed_attempt_unchanged=True,retry_accepted=False,performance_qualified=False,new_MPI=0,new_submissions=0,
        timing_scope='One explicit observation policy;10s results must remain separate from original2s timing group',generator=fingerprint(__file__))
    require(result['runs'][:-1]==base['runs'] and all(result[k]==v for k,v in base.items()if k!='runs'),'Original plan content changed')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=OLD)
    parser.add_argument('--refs',type=Path,required=True)
    parser.add_argument('--archive-index',type=Path,action='append',default=[])
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    require(not args.output.exists(),'Fresh plan output required')
    refs = read(args.refs)
    expected = {'parent_plan','failed_execution','failed_terminal','failed_final','failed_preparation','accepted_parent_final'}
    if args.mode=='hand005':expected.add('failed_main_launch')
    require(set(refs)==expected,'Exact fixed small proof set required')
    resolver = Resolver(args.archive_index)
    data = {}
    for key,row in refs.items():
        source = resolver.locate(row['path'])
        require(same(row,fingerprint(source)),'Original proof identity differs: '+key)
        data[key] = read(source)
    result = revision(data,refs,args.mode)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8',newline='\n')as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write('\n')
    print(json.dumps(dict(passed=True,rows=len(result['runs']),retry_id=OLD[args.mode][1],output=fingerprint(args.output),new_MPI=0,new_submissions=0)))


if __name__=='__main__':
    main()
