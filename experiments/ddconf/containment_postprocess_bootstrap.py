#!/usr/bin/env python3
"""Fixed shared-node postprocessing envelope; no native submit or query."""
import argparse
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
SDK=BASE/'ddconf-containment-postprocess-dev-20261120/sdk-001/ns-exo'
APP=BASE/'campaigns/ddconf-large-stabmetric-v1-20261120/ns-exo'
PREP=SDK.parent/'preparation-001'
SOURCE='9b8a4ccc7ab3992180fb1d4c01124370167cab74'
DRIVER_SHA='614d316f4722e72aefb6b7cd9eae1c102cf0f5c79207d03cd2dd6a1d102aa566'
BUILD_SHA='d83bb18ed1b27d5176822c6b51d0a1d874b94c13675b0ea62a5b08a747646243'
PROFILE_SHA='a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948'
RESOURCES=dict(nodes=1,ranks=1,cores_per_rank=1,memory_mb_per_rank=2048,exclusive=False,
               child_seconds=900,outer_alarm_seconds=1500,native_seconds=1800)


def require(value,message):
    if not value:raise ValueError(message)


def validate(config):
    require(config.get('kind')=='ns_exo_containment_postprocess_outer_config' and config.get('schema_version')==1,'Unknown postprocessing config')
    require(config.get('resources')==RESOURCES and config.get('origin_project')==str(APP) and config.get('utility_project')==str(SDK),'Wrong fixed resource/project scope')
    require(config.get('output')==str(PREP/'execution/postprocess') and config.get('driver',{}).get('sha256')==DRIVER_SHA and
            config.get('build',{}).get('sha256')==BUILD_SHA and config.get('profile',{}).get('sha256')==PROFILE_SHA,'Wrong actual executable/profile')
    require(config.get('membership_sha256')=='e3000e207c31c618b57953f4dde2146bf3ddb9efc148fc829f17add4b1e09e58' and
            config.get('pde_qualified') is False and config.get('performance_qualified') is False,'Wrong completed membership/scope')


def imports():
    sys.path.insert(0,str(SDK/'experiments/ddconf'))
    import global_containment_bootstrap as envelope
    import containment_postprocess as post
    return envelope,post


def preflight(config):
    validate(config);envelope,post=imports()
    for key in ('plan','driver','build','profile','roles','containment_execution','small_validation','geometry_admission','header_observation','source_index'):
        envelope.check_pin(config[key])
    plan=post.read(config['plan']['path'])
    require(plan['kind']=='ns_exo_containment_postprocess_plan' and plan['status']=='declared_not_executed' and
            plan['resources']==RESOURCES and plan['all_large_postprocess_results_pending'] is True and
            plan['fine_sha256']==post.common.FINE_SHA and plan['membership_sha256']==config['membership_sha256'],
            'Wrong immutable pending postprocessing plan')
    index=post.read(config['source_index']['path']);require(index['source_commit']==SOURCE and index['kind']=='ns_exo_containment_postprocess_outer_source_index','Wrong postprocessor source index')
    for pin in index['files']:envelope.check_pin(pin)
    require(any(x['path']==str(Path(__file__).absolute()) for x in index['files']),'Outer source not frozen')
    build=post.identity(Path(config['driver']['path']));require(build['source']['commit']==SOURCE,'Wrong frozen postprocessor source')
    require(post.common.git_state(APP)==dict(commit=post.common.APP_COMMIT,tracked_clean=True,status=''),'Original APP changed')
    original,raw=post.original(config['containment_execution']['path'])
    require(raw['fine_node_records']==7183990 and raw['fine_elements_header_only']==37563960 and
            original['inputs_before'][0]['sha256']==post.common.FINE_SHA and original['membership']['proof']['sha256']==config['membership_sha256'],'Original completed large geometry differs')
    require(Path(original['inputs_before'][0]['path']).stat().st_size==original['inputs_before'][0]['bytes'],'Original fine stat differs')
    envelope.check_pin(original['membership']['proof'])
    role=post.read(config['roles']['path']);require(role['passed'] is True and len(role['roles'])==61,'Original 61-label role map missing')
    for pin in role['authority']+[role['role_file']]:envelope.check_pin(pin)
    small=post.read(config['small_validation']['path'])
    require(small['passed'] is True and small['native_source_commit']==SOURCE and small['native_driver']['sha256']==DRIVER_SHA and
            len(small['original_actual_small_checks']['checks'])==13 and len(small['references'])==4 and
            all(x['result']['passed'] is True for x in small['references']),'Independent small postprocessor qualification missing')
    admission=post.read(config['geometry_admission']['path'])
    require(admission['passed'] is True and admission['schema_version']==2 and admission['source_exodus']['sha256']==post.common.FINE_SHA and
            admission['checks']['geometry_passed'] is True,'Original full geometry admission differs')
    header=post.read(config['header_observation']['path'])
    require(header['passed'] is True and header['header']==dict(num_nodes=7183990,num_elem=37563960,num_side_sets=61,num_el_blk=1) and
            header['workspace_preflight_bytes']==366210012 and header['explicit_workspace_cap']==536870912 and header['large_payload_scanned'] is False,'Header/workspace preflight differs')
    return envelope,post


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--config',type=Path,required=True);parser.add_argument('--config-sha256',required=True);parser.add_argument('--preflight',action='store_true');args=parser.parse_args()
    envelope,post=imports();config_pin=envelope.fp(args.config);require(config_pin['sha256']==args.config_sha256,'Outer config changed');config=post.read(args.config)
    if args.preflight:
        preflight(config);print(json.dumps(dict(passed=True,scope='Small metadata and completed output only',large_payload_scanned=False,actual_submissions=0,actual_native_queries=0)));return 0
    require(os.environ.get('CCS_JOB_ID'),'Actual native allocation required');out=PREP/'execution';require(not out.exists(),'Fresh outer execution required');out.mkdir()
    value=dict(schema_version=1,kind='ns_exo_containment_postprocess_outer_execution',passed=False,native_job_id=os.environ['CCS_JOB_ID'],host=socket.gethostname(),pid=os.getpid(),
               actual_affinity=sorted(os.sched_getaffinity(0)),binding_scope='Retained actual native affinity; single-thread workload, no kernel isolation or performance claim',
               config=config_pin,resources=RESOURCES,started_ns=time.time_ns(),pde_qualified=False,performance_qualified=False)
    def deadline(signum,frame):raise TimeoutError('Original postprocessing outer alarm 1500 seconds')
    previous=signal.signal(signal.SIGALRM,deadline);signal.alarm(1500)
    try:
        preflight(config)
        result=post.run(SimpleNamespace(driver=Path(config['driver']['path']),containment_execution=Path(config['containment_execution']['path']),
            roles=Path(config['roles']['path']),output=Path(config['output']),timeout_seconds=900))
        value['original_execution']=envelope.fp(Path(config['output'])/'execution.json');require(result['passed'] is True,'Original postprocessor failed; partial retained')
        value['passed']=True
    except Exception as exc:value['error']=type(exc).__name__+': '+str(exc)
    finally:
        signal.alarm(0);signal.signal(signal.SIGALRM,previous)
        try:preflight(config);envelope.check_pin(config_pin);value['source_small_proof_closure_passed']=True
        except Exception as exc:value.update(passed=False,source_small_proof_closure_passed=False,closure_error=type(exc).__name__+': '+str(exc))
        value['finished_ns']=time.time_ns();post.save(out/'controller-execution.json',value)
    print(json.dumps(dict(passed=value['passed'],error=value.get('error'))));return 0 if value['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
