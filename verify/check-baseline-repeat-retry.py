"""Synthetic metadata controls; never creates an actual final audit plan."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'experiments/ddconf/numerics'))
import large_baseline_repeat_retry as tool


def fixture(mode,parent=None):
    old,new,job,prior=tool.OLD[mode]
    method='hand'if mode=='hand005'else'centerline'
    names=['%s-p%d-%s-001'%(phase,p,m)for phase in ('linear','transient')for p in (128,256)for m in ('ras','hand','centerline')]
    names+=['linear-p%d-%s-%s'%(p,m,n)for p in (128,256)for m in ('ras','hand','centerline')for n in ('002','003')]
    names+=['linear-p128-hand-004','linear-p256-ras-004','linear-p256-hand-004','linear-p256-centerline-004','linear-p256-centerline-005','linear-p128-hand-005','linear-p128-centerline-004']
    labels=dict(case='fine1-red1-cache',method=method,phase='linear',profile='controlled',role='formal',ranks=256,threads_per_rank=1)
    def entry(n):
        phase,p,m,_=n.split('-')
        return dict(id=n,directory='/synthetic/campaign/'+n,expected=dict(case='fine1-red1-cache',method=m,phase=phase,profile='controlled',role='formal',ranks=int(p[1:]),threads_per_rank=1))
    base=parent or dict(schema_version=1,kind='ns_exo_large_run_audit_plan',runtime_contract={'mode':'require_performance'},expected_cohort={'source_commit':'4c6568e0f26e07753e51864671a60892e298b376'},runs=[entry(n)for n in names])
    reference=dict(path='/synthetic/preparation',bytes=1,sha256='1'*64)
    request=dict(run_id=old,plan_id=old,method=method,ranks=256,nodes=2,phase='linear',cohort={'source_commit':'4c6568e0f26e07753e51864671a60892e298b376'})
    error='ValueError: Complete actual runtime-affinity samples are required'if mode=='hand005'else'ValueError: Strict same-allocation probe failed; main not launched'
    data=dict(parent_plan=base,failed_execution=dict(passed=False,native_job_id=job,preparation=reference,error=error,commands=[{'passed':True},{'passed':True}]if mode=='hand005'else[{'passed':False}]),
        failed_terminal={'data':{'successData':[dict(jobId=job,state='FAILED',exitCode=10001,jobExitCode=1)]}},failed_final=dict(passed=False,classification='missing_or_mismatched_original_evidence'),failed_preparation=dict(passed=True,request=request),
        accepted_parent_final=dict(kind='ns_exo_final_solver_final',passed=True,performance_qualified=True,runtime_contract_passed=True,numerical_and_original_evidence_acceptance=True,selected_run={'plan_id':prior}))
    if mode=='hand005':data['failed_main_launch']=dict(passed=True,launcher_exit=0,rank_records=[{'rank':i}for i in range(256)],runtime_rank_records=[{'rank':i}for i in range(1,256)])
    refs={key:dict(reference,path='/synthetic/'+key)for key in data}
    refs['failed_preparation']=reference
    refs['parent_plan']['sha256']=tool.PARENT_SHA
    return data,refs


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);a=p.parse_args();assert not a.output.exists();checks=[]
    def check(name,value):
        assert value,name
        checks.append(dict(name=name,passed=True))
    def reject(name,data,refs,mode):
        try:tool.revision(data,refs,mode)
        except(ValueError,KeyError,TypeError):checks.append(dict(name=name,passed=True));return
        raise AssertionError(name)
    d,r=fixture('hand005');hand=tool.revision(d,r,'hand005')
    check('hand31-to32-preserves-all-original-content',len(hand['runs'])==32 and hand['runs'][:31]==d['parent_plan']['runs']and hand['runs'][-1]['id']=='linear-p256-hand-005')
    check('new10-policy-no-future-acceptance',hand['runs'][-1]['runtime_observation_policy']['seconds']==10 and not hand['baseline_hand005_runtime_retry']['retry_accepted'])
    for key in ('passed','performance_qualified','runtime_contract_passed','numerical_and_original_evidence_acceptance'):
        bad=copy.deepcopy(d);bad['accepted_parent_final'][key]=False;reject('reject-parent-'+key,bad,r,'hand005')
    bad=copy.deepcopy(d);bad['failed_main_launch']['runtime_rank_records'].append({'rank':0});reject('not-original-rank0-gap',bad,r,'hand005')
    bad=copy.deepcopy(d);bad['failed_execution']['commands'][1]['passed']=False;reject('not-passed-original-main',bad,r,'hand005')
    bad=copy.deepcopy(d);bad['parent_plan']['runs'].append({'id':'linear-p256-hand-005'});reject('already-used-retry-ID',bad,r,'hand005')
    bad=copy.deepcopy(d);bad['failed_terminal']['data']['successData'][0]['state']='SUCCEEDED';reject('cannot-relabel-success-as-failure',bad,r,'hand005')
    badrefs=copy.deepcopy(r);badrefs['parent_plan']['sha256']='0'*64;reject('wrong-original-plan',d,badrefs,'hand005')
    c,refs=fixture('centerline006',copy.deepcopy(hand));cl=tool.revision(c,refs,'centerline006')
    check('CL32-to33-preserves005-and-old004',len(cl['runs'])==33 and cl['runs'][:32]==hand['runs']and cl['runs'][-1]['id']=='linear-p256-centerline-006')
    check('CLexplicit2-and-real-parent-label',cl['runs'][-1]['runtime_observation_policy']['seconds']==2 and cl['runs'][-1]['runtime_observation_policy']['strict_linear_prerequisite']=='linear-p256-centerline-002')
    bad=copy.deepcopy(c);bad['failed_execution']['main_launch']={'observed':'synthetic'};reject('CL-not-pre-main',bad,refs,'centerline006')
    check('no-native-or-MPI-acceptance',cl['baseline_centerline006_runtime_retry']['new_MPI']==0 and cl['baseline_centerline006_runtime_retry']['performance_qualified']is False)
    with a.output.open('x',encoding='utf-8',newline='\n')as f:
        json.dump(dict(kind='ns_exo_baseline_repeat_metadata_controls',passed=True,checks=checks,new_MPI=0,new_submissions=0,new_scheduler_queries=0,
             scope='Synthetic parent finals/failures and metadata only; no actual plan or execution accepted',generator=tool.fingerprint(tool.__file__)),f,indent=2);f.write('\n')
    print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':main()
