"""Fixed observation policy controls, never an MPI/hardware qualification."""
import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('window_formal',ROOT/'experiments/ddconf/final_solver_gate.py')
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--closed-main-launch',type=Path)
    args = parser.parse_args()
    checks = []
    def check(name,value):
        assert value,name
        checks.append(dict(name=name,passed=True))
    def reject(name,func,token=None):
        try:
            func()
        except (ValueError,KeyError,TypeError) as error:
            assert token is None or token in str(error),(name,error)
            checks.append(dict(name=name,passed=True))
            return
        raise AssertionError(name)
    def req(p=256,method='hand',phase='linear',suffix='005'):
        value = gate.template(p,method,phase,'/isolated/app')
        value.update(run_id='%s-p%d-%s-%s'%(phase,p,method,suffix),plan_id='%s-p%d-%s-%s'%(phase,p,method,suffix))
        value['files']['profile'] = dict(path='/isolated/profile.sh')
        return value
    for p in (128,256):
        for method in ('ras','hand','centerline'):
            for phase in ('linear','transient'):
                value = req(p,method,phase,'003')
                check('legacy-policy-'+str(p)+method+phase,gate.observation_policy(value) is None and
                      gate.public_command(value,{'path':'/isolated/manifest'},'dry-run')[0]==value['python'] and
                      'DDCONF_RUNTIME_AUDIT_SECONDS' not in gate.bootstrap(value,{'path':'/p','sha256':'1'*64},{'path':'/c','sha256':'2'*64})[2])
    value = req()
    candidate = gate.template(256,'hand','linear','/isolated/rc',gate.cap.rc_policy.POLICY_ID)
    candidate.update(run_id=value['run_id'],plan_id=value['plan_id'],cohort=gate.cap.rc_policy.registered()['cohort'])
    check('same-run-id-in-candidate-build-keeps-original-window',gate.observation_policy(candidate) is None and
          gate.public_command(candidate,{'path':'/isolated/manifest'},'dry-run')[0] == candidate['python'])
    crossed_profile = dict(candidate,profile_name='controlled')
    reject('candidate-selector-cannot-enter-baseline-window',lambda:gate.observation_policy(crossed_profile))
    policy = gate.observation_policy(value)
    check('fixed-policy10-and-separate-timing-group',policy['seconds']==10 and policy['pool_with_default_2s']is False and policy['strict_linear_prerequisite']=='linear-p256-hand-004')
    command = gate.public_command(value,{'path':'/isolated/manifest'},'dry-run')
    check('public-prefix-explicit10-and-real-Python',command[:3]==['/usr/bin/env','DDCONF_RUNTIME_AUDIT_SECONDS=10','BENCH_PYTHON='+value['python']])
    script = gate.bootstrap(value,{'path':'/p','sha256':'1'*64},{'path':'/c','sha256':'2'*64})[2]
    check('native-export-after-profile',script.count('export DDCONF_RUNTIME_AUDIT_SECONDS=10\n')==1 and script.index('source "$1"')<script.index('export DDCONF_RUNTIME_AUDIT_SECONDS=10')<script.index('exec "$3"'))
    for key,bad in [('ranks',128),('nodes',1),('method','ras'),('phase','transient'),('profile_name','other'),('plan_id','other'),('cohort',{})]:
        changed = copy.deepcopy(value)
        changed[key] = bad
        reject('crossed-fixed-label-'+key,lambda changed=changed:gate.observation_policy(changed))
    good = dict(runtime_audit_seconds=10.,command=['drun','/usr/bin/env','DDCONF_RUNTIME_AUDIT_SECONDS=10','python','rank_wrapper.py'])
    check('actual10-forward-accepted-by-policy-only',gate.require_observation(value,good)==policy)
    for name,changes in [('missing',{}),('two-seconds',dict(runtime_audit_seconds=2)),('boolean',dict(runtime_audit_seconds=True)),('string',dict(runtime_audit_seconds='10')),('missing-forward',dict(command=['drun'])),('double-forward',dict(command=good['command']+['DDCONF_RUNTIME_AUDIT_SECONDS=2'])),('string-command',dict(command='DDCONF_RUNTIME_AUDIT_SECONDS=10'))]:
        changed = dict(good,**changes) if name!='missing' else {}
        reject('actual-policy-'+name,lambda changed=changed:gate.require_observation(value,changed))
    cl = req(256,'centerline','linear','006')
    cl_policy = gate.observation_policy(cl)
    check('CL006-preserves-explicit2s',cl_policy['seconds']==2 and cl_policy['pool_with_default_2s']is True and
          cl_policy['strict_linear_prerequisite']=='linear-p256-centerline-002' and
          gate.public_command(cl,{'path':'/m'},'dry-run')[:3]==['/usr/bin/env','DDCONF_RUNTIME_AUDIT_SECONDS=2','BENCH_PYTHON='+cl['python']])
    check('CL006-native-explicit2s','export DDCONF_RUNTIME_AUDIT_SECONDS=2\n'in gate.bootstrap(cl,{'path':'/p','sha256':'1'*64},{'path':'/c','sha256':'2'*64})[2])
    check('CL006-actual2s-forward',gate.require_observation(cl,dict(runtime_audit_seconds=2.,command=['drun','DDCONF_RUNTIME_AUDIT_SECONDS=2']))==cl_policy)
    reject('CL006-rejects-crossed10s',lambda:gate.require_observation(cl,good))
    crossed = copy.deepcopy(cl)
    crossed['method'] = 'hand'
    reject('CL006-rejects-wrong-method',lambda:gate.observation_policy(crossed))
    if os.name == 'posix':
        value['python'] = sys.executable
        prefix = gate.public_command(value,{'path':'/isolated/manifest'},'dry-run')[:3]
        inner = prefix+[sys.executable,'-B','-c','import os,json;print(json.dumps([os.environ["DDCONF_RUNTIME_AUDIT_SECONDS"],os.environ["BENCH_PYTHON"]]))']
        with tempfile.TemporaryDirectory() as directory:
            profile = Path(directory)/'profile.sh'
            profile.write_text('export BENCH_PYTHON=/wrong/profile/default\n',encoding='utf-8')
            process = subprocess.run(gate.cap.profiled(inner,gate.fp(profile)),capture_output=True,timeout=5)
            check('real-frozen-profile-env-delivery-no-MPI',process.returncode==0 and json.loads(process.stdout)==['10',sys.executable])
    if args.closed_main_launch:
        launch = gate.read(args.closed_main_launch)
        require_error = lambda:gate.runtime.launch_rows(launch,256,launch['hosts'],'2192025','tcp,sm,self')
        reject('actual2192025-still-rejected-missing-rank0',require_error,'Complete actual runtime-affinity samples are required')
        changed = copy.deepcopy(launch)
        changed['runtime_audit_seconds'] = 10
        changed['command'] = good['command']
        gate.require_observation(value,changed)
        reject('ten-label-cannot-promote255-actual-ranks',lambda:gate.runtime.launch_rows(changed,256,launch['hosts'],'2192025','tcp,sm,self'),'Complete actual runtime-affinity samples are required')
    gate.save(args.output,dict(kind='ns_exo_hand005_observation_policy_controls',passed=True,checks=checks,
        new_MPI=0,new_submissions=0,new_scheduler_queries=0,scope='Metadata/source policy only; fabricated10s labels do not supply actual runtime evidence',
        sources=[gate.fp(__file__),gate.fp(gate.__file__)]))
    print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':
    main()
