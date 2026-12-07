#!/usr/bin/env python3
"""Bounded shape/refusal controls, without MPI, scheduler or a remote import."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import tempfile

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('parmmg_batch',ROOT/'experiments/ddconf/parmmg_interface_execution.py')
tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    checks=[]
    with tempfile.TemporaryDirectory(prefix='parmmg-launch-contract-') as tmp:
        paths=['/synthetic-libraries/'+name for name in ('libpetsc.so','libparmmg.so','libmmg3d.so')]
        build=dict(linked_libraries=[dict(soname=name,path=path) for name,path in zip(('libpetsc.so.3','libparmmg.so.1','libmmg3d.so.5'),paths)])
        for ranks in (1,2,4):
            launch=dict(passed=True,actual_ranks=ranks,requested_ranks=ranks,launcher_exit=0,process_manager='drun-pmix',scheduler=dict(job_id='123'),
                hosts=['synthetic-host'],binding_check=dict(passed=True),transport_environment_check=dict(passed=True),
                dependency=dict(ldd=dict(exit=0,stdout='\n'.join('%s => %s (0x123)'%(x['soname'],x['path']) for x in build['linked_libraries']))),
                rank_records=[dict(rank=r,host='synthetic-host',pid=100+r,scheduler_job_id='123',executable=str(tool.DRIVER.resolve()),
                    transport_environment=dict(values=dict(UCX_TLS='tcp,sm,self'))) for r in range(ranks)])
            tool.launch_check(launch,ranks,'123',build);checks.append('synthetic_launch_schema_p%d'%ranks)
            changes=[('missing_rank',lambda x:x['rank_records'].pop()),('duplicate_process',lambda x:x['rank_records'][-1].update(pid=100)),
                ('wrong_job',lambda x:x['scheduler'].update(job_id='124')),('wrong_transport',lambda x:x['rank_records'][0]['transport_environment']['values'].update(UCX_TLS='sm,self')),
                ('wrong_binary',lambda x:x['rank_records'][0].update(executable='/wrong')),('unpassed_binding',lambda x:x['binding_check'].update(passed=False)),
                ('wrong_loader_key',lambda x:x['dependency']['ldd'].update(exit=None,returncode=0)),('missing_library',lambda x:x['dependency']['ldd'].update(stdout=''))]
            for name,edit in changes:
                if name=='duplicate_process' and ranks==1:continue
                trial=copy.deepcopy(launch);edit(trial)
                try:tool.launch_check(trial,ranks,'123',build)
                except (ValueError,KeyError,TypeError):checks.append(name+'_p%d'%ranks)
                else:raise AssertionError(name)
        target=Path(tmp)/'immutable.json';tool.save(target,dict(passed=False))
        try:tool.save(target,dict(passed=True))
        except FileExistsError:checks.append('no_overwrite')
        else:raise AssertionError('overwrite')
    assert len(tool.EXPECTED)==9 and len(set(tool.EXPECTED))==9 and tool.RESOURCES==dict(nodes=1,ranks=4,cores_per_rank=1,memory_mb_per_rank=2048,exclusive=False,
        child_seconds=120,controller_seconds=1500,postprocess_seconds=120,native_seconds=1800)
    checks.append('fixed_shared_small_resources_and9cases')
    assert not issubclass(tool.HardDeadline,Exception);checks.append('outer_alarm_cannot_be_swallowed_by_child_Exception_handler')
    result=dict(schema_version=1,kind='ns_exo_parmmg_interface_execution_controls',passed=True,checks=checks,check_count=len(checks),scope='Synthetic launcher schema/negative controls only',
        new_MPI=0,new_native_queries=0,new_native_submissions=0,pde_qualified=False,performance_qualified=False)
    tool.save(args.output,result);print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':main()
