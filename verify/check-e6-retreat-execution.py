#!/usr/bin/env python3
"""Fixed-retreat scope and native-launch rejection controls, without external I/O."""
import argparse
import ast
import copy
import json
import hashlib
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'experiments/ddconf'))
import e6_retreat_execution as execution


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();checks=[]
    config=dict(kind='ns_exo_e6_retreat_config',schema_version=1,pins=copy.deepcopy(execution.PINS),
        budgets=copy.deepcopy(execution.BUDGET),factors=[.25,.5,1.],quotas=[22,22,19],
        pde_executed=False,performance_qualified=False)
    execution.validate_config(config);checks.append('fixed synthetic configuration accepted for protocol only')
    def rejects(name,value,fn=execution.validate_config):
        try:fn(value)
        except ValueError:checks.append(name)
        else:raise AssertionError('Accepted '+name)
    for key in execution.PINS:
        bad=copy.deepcopy(config);bad['pins'][key]='0'*len(bad['pins'][key]);rejects('wrong '+key,bad)
    for key,value in [('native_seconds',0),('controller_seconds',100000),('transfer_child_seconds',0),
                      ('ranks',4),('cores_per_rank',2),('memory_mb_per_rank',0),('exclusive',True)]:
        bad=copy.deepcopy(config);bad['budgets'][key]=value;rejects('wrong resource '+key,bad)
    for key,value in [('factors',[.25,.5,.75]),('factors',[.5,.25,1.]),('quotas',[21,22,20]),
                      ('pde_executed',True),('performance_qualified',True),('schema_version',2),('kind','other')]:
        bad=copy.deepcopy(config);bad[key]=value;rejects('wrong protocol '+key+str(value),bad)
    job='123'
    launch=dict(passed=True,actual_ranks=1,requested_ranks=1,launcher_exit=0,hosts=['synthetic-host'],
        process_manager='drun-pmix',binding_check=dict(passed=True),transport_environment_check=dict(passed=True),
        scheduler=dict(job_id=job),rank_records=[dict(rank=0,pid=91,host='synthetic-host',scheduler_job_id=job,
        executable=str(execution.APP/'ns_fem'),transport_environment=dict(values=dict(UCX_TLS='tcp,sm,self')))])
    execution.launch_check(launch,job);checks.append('synthetic typed one-rank launch accepted for protocol only')
    for key,value in [('passed',False),('actual_ranks',2),('launcher_exit',1),('hosts',[]),('process_manager','unknown')]:
        bad=copy.deepcopy(launch);bad[key]=value;rejects('bad launch '+key,bad,lambda value:execution.launch_check(value,job))
    for key,value in [('rank',True),('pid',False),('scheduler_job_id','124'),('executable','/wrong/ns_fem')]:
        bad=copy.deepcopy(launch);bad['rank_records'][0][key]=value
        rejects('bad actual process '+key,bad,lambda value:execution.launch_check(value,job))
    bad=copy.deepcopy(launch);bad['rank_records'][0]['transport_environment']['values']['UCX_TLS']='sm,self'
    rejects('wrong actual transport',bad,lambda value:execution.launch_check(value,job))
    left=execution.transfer_argv(Path('/synthetic/inputs'),Path('/synthetic/025'))
    right=execution.transfer_argv(Path('/synthetic/inputs'),Path('/synthetic/050'))
    assert all(flag not in left for flag in ('-mesh_transfer_owner_rows','-mesh_transfer_point_export_dir','-wk_rc_preallocate_graph'))
    checks.append('only options supported by frozen APP;no RC graph activation')
    changed=[i for i,(a,b) in enumerate(zip(left,right)) if a != b]
    assert [left[i-1] for i in changed] == ['-mesh_coarse','-ddconf_transfer_export_prefix']
    checks.append('only coarse input and diagnostic output differ between variants')
    assert left[2:5] == ['szcs','1',str(execution.APP/'ns_fem')] and '-ddconf_transfer_check' in left
    checks.append('one-rank original E2 path;no PDE solve')
    worker=dict(kind='ns_exo_e6_retreat_bound_cpu_observation',schema_version=1,scheduler_job_id=job,rank=0,
        pid=222,host='synthetic-host',cpus=[5],executable='/usr/bin/python3.9',cgroup='/batch/container_123/step_0')
    resource=copy.deepcopy(launch);resource['rank_records'][0].update(pid=222,cpus=[5],executable='/usr/bin/python3.9',
        process_context=dict(cgroup=worker['cgroup']))
    assert execution.resource_check(worker,resource,job)==[5]
    checks.append('resource binding is an actual matching worker/startup pair;synthetic protocol only')
    for key,value in [('rank',True),('pid',223),('scheduler_job_id','999'),('cpus',[6]),('host','other'),
                      ('cgroup','/other/job'),('executable','/other/python')]:
        bad=copy.deepcopy(worker);bad[key]=value
        rejects('resource mismatch '+key,bad,lambda w:execution.resource_check(w,resource,job))
    bad=copy.deepcopy(resource);bad['rank_records']*=2
    rejects('resource duplicate startup',bad,lambda value:execution.resource_check(worker,value,job))
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp);large=root/'larger-than-mesh-input-cap.so'
        chunk=b'library-fingerprint-control\n'*4096
        size=33*1024**2;digest=hashlib.sha256()
        with large.open('wb') as stream:
            remaining=size
            while remaining:
                part=chunk[:min(len(chunk),remaining)];stream.write(part);digest.update(part);remaining-=len(part)
        actual=execution.library_fingerprint(large)
        assert actual['bytes']==size and actual['sha256']==digest.hexdigest()
        checks.append('Actual 33MiB library hashes by bounded stream without changing 32MiB input cap')
        large.unlink();large.touch()
        rejects('zero-byte runtime library',large,execution.library_fingerprint)
        with large.open('wb') as stream:stream.truncate(execution.LIBRARY_LIMITS['per_file_bytes']+1)
        rejects('library above separate 256MiB hard bound',large,execution.library_fingerprint)
        rejects('directory cannot be a runtime library',root,execution.library_fingerprint)
        for rc,text in [(1,'failed ldd'),(0,'libexample.so => not found')]:
            output=root/('ldd-refusal-'+str(rc)+'.json')
            with patch.object(execution.subprocess,'run',return_value=SimpleNamespace(returncode=rc,stdout=text,stderr='captured')):
                rejects('ldd unresolved return '+str(rc),None,lambda _:execution.runtime_libraries('/synthetic/binary',output))
            captured=json.loads(output.read_bytes())
            assert captured['passed'] is False and captured['stdout']==text and captured['stderr']=='captured'
            checks.append('Raw ldd refusal preserved before library error '+str(rc))
    for p in [ROOT/'experiments/ddconf/e6_retreat_execution.py',ROOT/'experiments/ddconf/numerics/e6_terminal_retreat.py',
              ROOT/'experiments/ddconf/numerics/e6_retreat_binding_worker.py']:
        ast.parse(p.read_text(encoding='utf-8'),feature_version=(3,9))
    checks.append('Python 3.9 source grammar')
    with args.output.open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(dict(kind='ns_exo_e6_retreat_execution_bounded_controls',passed=True,checks=checks,
            synthetic_protocol_only=True,actual_prepare=False,actual_MPI=False),stream,indent=2);stream.write('\n')
    print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':main()
