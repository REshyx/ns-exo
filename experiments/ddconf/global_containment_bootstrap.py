#!/usr/bin/env python3
"""Bounded outer controller for the one fixed APP4c geometry diagnostic.

This module neither submits nor queries native jobs.  Its preparation check
reads small identity records and stat information only; large input hashes are
performed by the frozen diagnostic runner inside the actual allocation.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import signal
import socket
import sys
import time
from types import SimpleNamespace

BASE=Path('/home/share/nsls_chenrl/ns-exo-port-20261119')
APP=BASE/'campaigns/ddconf-large-stabmetric-v1-20261120/ns-exo'
SDK=BASE/'ddconf-global-containment-dev-20261120/sdk-001/ns-exo'
PREP=SDK.parent/'preparation-001'
SOURCE='2f25af228b826767ff72f2d5606ce8741e98e712'
PROFILE_SHA='a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948'
BINARY_SHA='11e2b4e0bde07aa266e6503ad31e9e51c230a682c1561219fa424708d956938a'
BUILD_SHA='a45a6f26de68fd1ad2919dda15952a2e36cdc5ea72d592dbf66f1d651050c734'
RESOURCES=dict(nodes=1,ranks=1,cores_per_rank=1,memory_mb_per_rank=2048,
               exclusive=True,child_seconds=1500,outer_alarm_seconds=2100,
               native_seconds=2400)


def require(value,message):
    if not value:raise ValueError(message)


def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))


def fp(path):
    path=Path(path).absolute();h=hashlib.sha256()
    with path.open('rb') as f:
        while True:
            data=f.read(1024*1024)
            if not data:break
            h.update(data)
    return dict(path=str(path),resolved_path=str(path.resolve()),exists=True,
                bytes=path.stat().st_size,sha256=h.hexdigest())


def check_pin(pin):
    require(isinstance(pin,dict) and set(('path','bytes','sha256'))<=set(pin),'Incomplete small proof identity')
    path=Path(pin['path']);require(path.is_absolute() and path.is_file(),'Missing small proof')
    actual=fp(path)
    require(actual['bytes']==pin['bytes'] and actual['sha256']==pin['sha256'],'Small proof identity changed: '+str(path))
    if 'resolved_path' in pin:require(actual['resolved_path']==pin['resolved_path'],'Small proof resolution changed')
    return actual


def validate_shape(config):
    require(config.get('schema_version')==1 and config.get('kind')=='ns_exo_global_containment_outer_config','Unknown outer config')
    require(config.get('resources')==RESOURCES,'Unreviewed resource budget')
    require(config.get('origin_project')==str(APP) and config.get('utility_project')==str(SDK),'Only the fixed geometry/utility projects are reviewed')
    require(config.get('output')==str(PREP/'execution/diagnostic'),'Unreviewed output directory')
    require(config.get('driver',{}).get('sha256')==BINARY_SHA and config.get('build',{}).get('sha256')==BUILD_SHA,'Unknown actual driver/build')
    require(config.get('profile',{}).get('sha256')==PROFILE_SHA,'Unknown platform profile')
    require(config.get('expected_fine_nodes')==7183990 and config.get('expected_coarse_cells')==156679,'Wrong physical record counts')
    require(config.get('max_predicate_pairs')==2000000000 and config.get('chunk_nodes')==16384 and config.get('leaf_size')==16,'Unreviewed containment work limits')
    require(config.get('coordinate_units')=='cm' and config.get('tolerances')==[1e-10,1e-8,1e-6],'Wrong physical predicate')
    require(config.get('large_hash_scope')=='native_allocation_only' and config.get('pde_qualified') is False and config.get('performance_qualified') is False,'Incorrect execution scope')


def preflight(config):
    validate_shape(config)
    for key in ('plan','source_index','driver','build','profile'):
        check_pin(config[key])
    for pin in config['small_proofs']:check_pin(pin)
    index=read(config['source_index']['path'])
    require(index.get('kind')=='ns_exo_global_containment_outer_source_index' and index.get('source_commit')==SOURCE,'Wrong frozen native utility source')
    require(len(index['files'])>=9 and len({x['path'] for x in index['files']})==len(index['files']),'Missing or duplicate source closure')
    for pin in index['files']:check_pin(pin)
    require(any(x['path']==str(Path(__file__).absolute()) for x in index['files']),'Outer controller is not in frozen source closure')
    common=SDK/'experiments/ddconf/runtime_probe_common.py'
    require(any(x['path']==str(common) for x in index['files']),'Transitive owner import is not frozen')
    plan=read(config['plan']['path'])
    require(plan['kind']=='ns_exo_global_containment_plan' and plan['status']=='declared_not_executed' and
            plan['source']['commit']==SOURCE and plan['source']['tracked_clean'] is True and
            plan['large_hash_deferred_to_native_run'] is True and plan['all_large_results_pending'] is True,'Incorrect actual plan scope')
    here=SDK/'experiments/ddconf';sys.path.insert(0,str(here))
    spec=importlib.util.spec_from_file_location('frozen_global_containment',here/'global_containment.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    build=module.driver_identity(Path(config['driver']['path']))
    require(build['source']['commit']==SOURCE,'Wrong actual native source')
    require(module.git_state(APP)==dict(commit=module.APP_COMMIT,tracked_clean=True,status=''),'Original APP changed')
    require(module.same(module.fingerprint(plan['input_authority']['path']),plan['input_authority']),'Input staging authority changed')
    expected=[module.FINE_SHA,module.COARSE_SHA]
    for pin,sha in zip(plan['inputs'],expected):
        require(pin['sha256']==sha and Path(pin['path']).stat().st_size==pin['bytes'],'Fixed geometry descriptor changed')
    require(len(plan['inputs'])==2,'Exactly two raw geometry inputs required')
    for proof in config['small_proofs']:
        value=read(proof['path']) if proof['path'].endswith('.json') else None
        if value and value.get('kind')=='ns_exo_global_containment_y30_small_closed_validation':
            require(value.get('passed') is True and value['native_binary']['sha256']==BINARY_SHA and
                    value['native_build_file_sha256']==BUILD_SHA,'Actual small geometry qualification mismatch')
    require(any(read(x['path']).get('kind')=='ns_exo_global_containment_y30_small_closed_validation'
                for x in config['small_proofs'] if x['path'].endswith('.json')),'Missing actual small geometry qualification')
    return module,plan


def write(path,value):
    with Path(path).open('x',encoding='utf-8',newline='\n') as f:json.dump(value,f,indent=2,allow_nan=False);f.write('\n')


def run(config,config_pin):
    require(os.environ.get('CCS_JOB_ID'),'Actual native allocation required')
    root=PREP/'execution';require(not root.exists(),'Fresh outer execution required');root.mkdir()
    started=time.time_ns();value=dict(schema_version=1,kind='ns_exo_global_containment_outer_execution',passed=False,
        native_job_id=os.environ['CCS_JOB_ID'],host=socket.gethostname(),pid=os.getpid(),started_ns=started,
        resources=RESOURCES,config=config_pin,pde_qualified=False,performance_qualified=False)
    def deadline(signum,frame):raise TimeoutError('Original containment outer alarm 2100 seconds')
    previous=signal.signal(signal.SIGALRM,deadline);signal.alarm(RESOURCES['outer_alarm_seconds'])
    try:
        module,plan=preflight(config)
        before=sorted(os.sched_getaffinity(0));require(before,'No allowed CPU')
        os.sched_setaffinity(0,{before[0]})
        value['binding']=dict(allowed_before=before,bound_cpu=before[0],actual_after=sorted(os.sched_getaffinity(0)),
                              scope='Single-thread diagnostic binds one CPU from its existing allowed set; no kernel isolation claim')
        require(value['binding']['actual_after']==[before[0]],'Diagnostic single-CPU binding failed')
        args=SimpleNamespace(driver=Path(config['driver']['path']),fine=Path(plan['inputs'][0]['path']),coarse=Path(plan['inputs'][1]['path']),
            fine_sha256=plan['inputs'][0]['sha256'],coarse_sha256=plan['inputs'][1]['sha256'],expected_fine_nodes=7183990,
            expected_coarse_cells=156679,output=Path(config['output']),timeout_seconds=1500,max_predicate_pairs=2000000000,
            chunk_nodes=16384,leaf_size=16,all_pairs=False)
        result=module.run(args)
        value['diagnostic_execution']=fp(args.output/'execution.json')
        require(result.get('passed') is True,'Original diagnostic did not pass; partial/error records retained')
        value['passed']=True
    except Exception as exc:value['error']=type(exc).__name__+': '+str(exc)
    finally:
        # The native 2400-second hard deadline also covers owned cleanup and the
        # original runner's input-after hashes; no success is inferred on alarm.
        signal.alarm(0);signal.signal(signal.SIGALRM,previous)
        try:
            check_pin(config_pin)
            for key in ('plan','source_index','driver','build','profile'):check_pin(config[key])
            for pin in read(config['source_index']['path'])['files']:check_pin(pin)
            value['outer_small_identity_closure_passed']=True
        except Exception as exc:value.update(passed=False,outer_small_identity_closure_passed=False,closure_error=type(exc).__name__+': '+str(exc))
        value['finished_ns']=time.time_ns();write(root/'controller-execution.json',value)
    return value


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('--config-sha256',required=True);parser.add_argument('--preflight',action='store_true');args=parser.parse_args()
    pin=fp(args.config);require(pin['sha256']==args.config_sha256,'Actual outer config changed');config=read(args.config)
    if args.preflight:
        preflight(config);print(json.dumps(dict(kind='ns_exo_global_containment_outer_preflight',passed=True,
            large_payload_read=False,actual_submissions=0,actual_native_queries=0)));return 0
    value=run(config,pin);print(json.dumps(dict(passed=value['passed'],error=value.get('error'))));return 0 if value['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
