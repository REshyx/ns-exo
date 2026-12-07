#!/usr/bin/env python3
"""One fixed nine-case small geometry batch. Never submits or queries jobs."""
import argparse
import copy
import importlib
import json
import os
from pathlib import Path
import re
import signal
import sys
import time

BASE=Path('/home/share/nsls_chenrl/ns-exo-port-20261119')
UTILITY=BASE/'ddconf-parmmg-interface-audit-20261120/sdk-001/ns-exo'
PLAN=UTILITY/'build/probe-plan-y30-001/plan.json'
DRIVER=UTILITY/'build/parmmg-interface-002/parmmg_interface_probe'
PROFILE=BASE/'runtime-profiles/szcs-neon-20261120/profile-001/szcs-neon.sh'
PINS={'plan':('de784eb465792da4786c62fa2267a65594cf95bb0b0b11f1ad870624051cf6fa',PLAN),
      'driver':('48e0c93d3d54df4a385b841476d671e49666041c3dbae75d9ba1e832ff857861',DRIVER),
      'build':('95c9a7e87041ca8b6205b76d153603e6629f998ae0ae411ec2a4fe35eb63a19b',DRIVER.parent/'build.json'),
      'publication':('852170dfc8f94937133f3fc3b6a0415463e9f4364c6d737e355e2388dd74296e',UTILITY.parent/'publication.json'),
      'utility_source_index':('4af41ed24b899fc7bc9f6912d923aadface7e25fb9a3b85ddd0f45e031deac0c',UTILITY.parent/'source-index.json'),
      'profile':('a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948',PROFILE)}
RESOURCES=dict(nodes=1,ranks=4,cores_per_rank=1,memory_mb_per_rank=2048,exclusive=False,
               child_seconds=120,controller_seconds=1500,postprocess_seconds=120,native_seconds=1800)
EXPECTED=[(1,1,True)]+[(p,n,b) for p in (2,4) for n,b in ((1,True),(1,False),(3,True),(3,False))]


class HardDeadline(BaseException):pass


def require(value,message):
    if not value:raise ValueError(message)


def imports():
    sys.path.insert(0,str(UTILITY/'experiments/ddconf'))
    return tuple(importlib.import_module(name) for name in ('parmmg_interface_probe','parmmg_interface_audit','global_containment'))


def read(path):
    require(Path(path).stat().st_size<=32*1024**2,'Bounded metadata required')
    return json.loads(Path(path).read_bytes())


def save(path,value):
    with Path(path).open('x',encoding='utf-8') as f:json.dump(value,f,indent=2,allow_nan=False);f.write('\n')


def check_pins(config):
    probe,audit,common=imports()
    require(config.get('schema_version')==1 and config.get('kind')=='ns_exo_parmmg_interface_batch_config' and
            config.get('resources')==RESOURCES and config.get('pde_qualified') is False and config.get('performance_qualified') is False,
            'Wrong fixed small diagnostic/configuration')
    for key,(sha,path) in PINS.items():
        pin=audit.fingerprint(path);require(pin==config['fixed_inputs'][key] and pin['sha256']==sha,'Fixed software/plan/profile changed: '+key)
    for pin in config['input_files']+config['source_files']:
        require(audit.fingerprint(pin['path'])==pin,'Diagnostic input/source changed')
    require(config['source_files'][0]==audit.fingerprint(__file__),'Controller source differs')
    build,_=probe.identity(DRIVER)
    plan=read(PLAN)
    require(plan.get('kind')=='ns_exo_parmmg_interface_probe_plan' and plan.get('passed') is True and
            plan.get('ready_for_native_submission') is False and len(plan.get('rows',[]))==9 and
            config.get('rows')==plan['rows'] and config['input_files']==list(plan['inputs'].values()),'Immutable nine-case plan differs')
    for row,(p,n,b) in zip(plan['rows'],EXPECTED):
        command=row['intended_program_argv']
        require(row['ranks']==p and row['id']=='p%d-niter%d-nobal%d'%(p,n,b) and row['status']=='not_executed' and
                row['child_timeout_seconds']==120 and command[0]==str(DRIVER) and command.count('-probe_output')==1 and
                command[command.index('-dm_plex_metric_num_iterations')+1]==str(n) and
                command[command.index('-dm_plex_metric_nobalancing')+1]==('true' if b else 'false'),'Case identity/intent differs')
    return probe,audit,common,build


def prepare(args):
    probe,audit,common=imports();require(not args.output.exists(),'Fresh preparation required')
    state=common.git_state(Path(__file__).resolve().parents[2]);require(state['tracked_clean'],'Freeze controller source first')
    plan=read(PLAN);source_files=[audit.fingerprint(__file__)]+[audit.fingerprint(UTILITY/p) for p in (
        'experiments/ddconf/platforms/launch.sh','experiments/ddconf/platforms/launch.py','experiments/ddconf/platforms/rank_wrapper.py',
        'experiments/ddconf/platforms/transport_env.py','experiments/ddconf/platforms/runtime_affinity.py','dawn-env.sh')]
    config=dict(schema_version=1,kind='ns_exo_parmmg_interface_batch_config',resources=RESOURCES,
        fixed_inputs={k:audit.fingerprint(p) for k,(_,p) in PINS.items()},input_files=list(plan['inputs'].values()),
        source_files=source_files,controller_source=state,rows=plan['rows'],output=str(args.output.resolve()/'execution'),
        utility_project=str(UTILITY),native_source_project=str(BASE/'campaigns/ddconf-large-v6-20261119/ns-exo'),
        UCX_TLS='tcp,sm,self',pde_qualified=False,performance_qualified=False)
    check_pins(config);args.output.mkdir(parents=True);save(args.output/'config.json',config)
    # Expanded launcher/program previews, without creating launch evidence or MPI.
    previews=[]
    for row in config['rows']:
        program=copy.deepcopy(row['intended_program_argv']);target=Path(config['output'])/'cases'/row['id']
        program[program.index('-probe_output')+1]=str(target/'snapshots')
        previews.append(dict(id=row['id'],ranks=row['ranks'],command=['bash',str(UTILITY/'experiments/ddconf/platforms/launch.sh'),'szcs',str(row['ranks'])]+program,
            environment=dict(DDCONF_RUN_DIR=str(target/'launch'),DDCONF_THREADS='1',DDCONF_EXPECT_NODES='1',UCX_TLS='tcp,sm,self'),
            timeout_seconds=120,program_delta_only={'-probe_output':str(target/'snapshots')},actual_MPI_started=False))
    save(args.output/'launch-previews.json',previews)
    result=dict(schema_version=1,kind='ns_exo_parmmg_interface_batch_preparation',passed=True,config=audit.fingerprint(args.output/'config.json'),
        previews=audit.fingerprint(args.output/'launch-previews.json'),source=state,scope='One shared-node nine-case geometry diagnostic;no PDE/performance admission',
        new_MPI=0,new_native_queries=0,new_native_submissions=0)
    save(args.output/'preparation.json',result);return result


def launch_check(value,ranks,job,build):
    require(value.get('passed') is True and value.get('actual_ranks')==ranks and value.get('requested_ranks')==ranks and
            value.get('launcher_exit')==0 and value.get('process_manager')=='drun-pmix' and value.get('scheduler',{}).get('job_id')==job and
            len(value.get('hosts',[]))==1 and value.get('binding_check',{}).get('passed') is True and value.get('transport_environment_check',{}).get('passed') is True,
            'Original actual launch/binding/transport failed')
    records=value['rank_records'];require({r['rank'] for r in records}==set(range(ranks)) and len(records)==ranks and
        len({(r['host'],r['pid']) for r in records})==ranks and all(type(r.get('rank')) is int and type(r.get('pid')) is int and r['pid']>0 and r.get('scheduler_job_id')==job and
            r.get('executable')==str(DRIVER.resolve()) and r.get('transport_environment',{}).get('values',{}).get('UCX_TLS')=='tcp,sm,self' for r in records),
            'Actual rank/process/binary/environment identity differs')
    expected={x['soname']:Path(x['path']).resolve() for x in build['linked_libraries']
              if x['soname'].startswith(('libpetsc.','libparmmg.','libmmg3d.'))}
    observed={}
    loader=value.get('dependency',{}).get('ldd',{})
    require(loader.get('exit')==0,'Original compute-side loader query failed')
    for line in loader.get('stdout','').splitlines():
        match=re.match(r'\s*(\S+)\s+=>\s+(/\S+)\s+\(',line)
        if match and match[1] in expected:observed[match[1]]=Path(match[2]).resolve()
    require(len(expected)==3 and observed==expected,'Actual compute-side PETSc/MMG/ParMMG loader paths differ')


def execute(args):
    config=read(args.config);probe,audit,common,build=check_pins(config)
    output=Path(config['output']);require(not output.exists(),'Refuse existing execution');output.mkdir(parents=True)
    job=str(os.environ.get('CCS_JOB_ID',''));require(job.isdigit(),'Own native allocation required')
    result=dict(schema_version=1,kind='ns_exo_parmmg_interface_batch_execution',passed=False,native_job_id=job,config=audit.fingerprint(args.config),
        started_ns=time.time_ns(),cases=[],resources=RESOURCES,source_input_library_closure_passed=False,pde_qualified=False,performance_qualified=False,
        source_input_before=config['source_files']+config['input_files']+list(config['fixed_inputs'].values()),libraries_before=build['linked_libraries'])
    initial={};start=time.monotonic()
    def alarm(signum,frame):raise HardDeadline('Original fixed batch deadline')
    previous=signal.signal(signal.SIGALRM,alarm);signal.alarm(1500)
    try:
        for row in config['rows']:
            target=output/'cases'/row['id'];target.mkdir(parents=True);(target/'launch').mkdir();(target/'snapshots').mkdir()
            case=dict(id=row['id'],ranks=row['ranks'],passed=False,backend=row['backend'])
            try:
                program=copy.deepcopy(row['intended_program_argv']);program[program.index('-probe_output')+1]=str(target/'snapshots')
                command=['bash',str(UTILITY/'experiments/ddconf/platforms/launch.sh'),'szcs',str(row['ranks'])]+program
                environment=os.environ.copy();environment.update(DDCONF_RUN_DIR=str(target/'launch'),DDCONF_THREADS='1',DDCONF_EXPECT_NODES='1',
                    UCX_TLS='tcp,sm,self',NS_EXO_PLATFORM_ENV=str(PROFILE),BENCH_PYTHON='/usr/bin/python3.9',PYTHONDONTWRITEBYTECODE='1')
                case['command']=common.owned(command,UTILITY,target/'solve.log',120,environment)
                case['log']=audit.fingerprint(target/'solve.log')
                if (target/'launch/launch-evidence.json').is_file():case['launch']=audit.fingerprint(target/'launch/launch-evidence.json')
                if case['command'].get('error') or not case['command'].get('cleanup',{}).get('passed'):
                    raise HardDeadline('Child deadline/process cleanup did not close;stop remaining steps')
                require(case['command']['passed'],'Original child/cleanup failed')
                launch=read(case['launch']['path']);launch_check(launch,row['ranks'],job,build)
                before,before_refs=audit.read_snapshot(target/'snapshots','before')
                adapted,adapted_refs=audit.read_snapshot(target/'snapshots','adapted')
                overlap,overlap_refs=audit.read_snapshot(target/'snapshots','overlap')
                require(before['counts']['owned_tetrahedra']==8477 and before['counts']['vertices']==2176 and
                    before['counts']['probe_p1_dofs_measured']==4432,'Original small y30 fine geometry/actual P1 DOF differs')
                require(adapted['cells']==overlap['cells'] and adapted['labels']==overlap['labels'],'Overlap changed owned physical mesh/markers')
                contrast=(row['ranks'] not in initial or initial[row['ranks']]==before['cells'])
                initial.setdefault(row['ranks'],before['cells'])
                first=audit.compare(before,adapted);second=audit.compare(before,overlap)
                save(target/'interface-adapted.json',first);save(target/'interface-overlap.json',second)
                case.update(passed=True,hosts=launch['hosts'],snapshots=before_refs+adapted_refs+overlap_refs,
                    adapted_comparison=audit.fingerprint(target/'interface-adapted.json'),overlap_comparison=audit.fingerprint(target/'interface-overlap.json'),
                    initial_partition_equal_to_same_P_first_case=contrast,locking_applicable=row['ranks']>1,
                    observations=first['observations'],before=first['before'],after=first['after'],after_overlap=second['after'])
            except Exception as exc:case['error']=type(exc).__name__+': '+str(exc)
            finally:
                save(target/'case-result.json',case);result['cases'].append(case)
        probe.identity(DRIVER);check_pins(config);result['source_input_library_closure_passed']=True
        result['source_input_after']=[audit.fingerprint(p['path']) for p in result['source_input_before']]
        result['libraries_after']=[dict(soname=p['soname'],**audit.fingerprint(p['path'])) for p in build['linked_libraries']]
        require(result['source_input_after']==result['source_input_before'] and result['libraries_after']==result['libraries_before'],'Original source/input/library closure differs')
        result['passed']=len(result['cases'])==9 and all(c['passed'] for c in result['cases'])
    except HardDeadline as exc:result['error']='HardDeadline: '+str(exc)
    except Exception as exc:result['error']=type(exc).__name__+': '+str(exc)
    finally:
        signal.alarm(0);signal.signal(signal.SIGALRM,previous)
        result.update(finished_ns=time.time_ns(),wall_seconds=time.monotonic()-start,
            scope='Valid complete measurements only;interface locking/physical marker observations are separate and may be false',
            required_entity_flags_observed=False,all_named_labels_equivalent_proved=False)
        save(output/'execution.json',result)
    return result


def post_audit(args):
    config=read(args.config);probe,audit,common,build=check_pins(config);execution=read(args.execution)
    native=read(args.native);submission=read(args.submission)
    jobs=native.get('data',{}).get('successData',[]);job=execution.get('native_job_id')
    require(native.get('code')=='success' and len(jobs)==1 and str(jobs[0].get('jobId'))==job and
            jobs[0].get('state')=='SUCCEEDED' and type(jobs[0].get('exitCode')) is int and jobs[0]['exitCode']==0 and
            type(jobs[0].get('jobExitCode')) is int and jobs[0]['jobExitCode']==0,'Original own native terminal is not successful')
    require(str(submission.get('job_id'))==job and submission.get('requested_ranks')==4 and
            submission.get('requested_nodes')==1 and submission.get('reserved_cores_per_rank')==1 and
            submission.get('memory_mb_per_rank')==2048 and submission.get('exclusive') is False,
            'Original shared allocation submission differs')
    require(execution.get('kind')=='ns_exo_parmmg_interface_batch_execution' and execution.get('passed') is True and
            execution.get('config')==audit.fingerprint(args.config) and execution.get('resources')==RESOURCES and
            execution.get('source_input_library_closure_passed') is True and execution.get('source_input_before')==execution.get('source_input_after') and
            execution.get('libraries_before')==execution.get('libraries_after')==build['linked_libraries'] and len(execution.get('cases',[]))==9,
            'Original nine-case batch or provenance did not close')
    all_hosts=set();rows=[];initial={}
    for observed,expected in zip(execution['cases'],config['rows']):
        target=Path(config['output'])/'cases'/expected['id'];stored=read(target/'case-result.json')
        require(stored==observed and stored.get('passed') is True and stored['id']==expected['id'] and stored['ranks']==expected['ranks'],
                'Original independent case missing/failed/changed')
        argv=copy.deepcopy(expected['intended_program_argv']);argv[argv.index('-probe_output')+1]=str(target/'snapshots')
        require(stored['command']['argv']==['bash',str(UTILITY/'experiments/ddconf/platforms/launch.sh'),'szcs',str(expected['ranks'])]+argv and
                stored['command']['passed'] is True and stored['command']['cleanup']['passed'] is True and stored['command']['cleanup']['remaining_running']==[],
                'Original actual child command/cleanup differs')
        require(audit.fingerprint(stored['launch']['path'])==stored['launch'] and audit.fingerprint(stored['log']['path'])==stored['log'],'Original child raw changed')
        launch=read(stored['launch']['path']);launch_check(launch,expected['ranks'],job,build);all_hosts.update(launch['hosts'])
        before,first=audit.read_snapshot(target/'snapshots','before');adapted,second=audit.read_snapshot(target/'snapshots','adapted');overlap,third=audit.read_snapshot(target/'snapshots','overlap')
        require(first+second+third==stored['snapshots'] and adapted['cells']==overlap['cells'] and adapted['labels']==overlap['labels'],'Original full rank snapshots/overlap differ')
        comparison=audit.compare(before,adapted);overlap_comparison=audit.compare(before,overlap)
        require(comparison==read(stored['adapted_comparison']['path']) and overlap_comparison==read(stored['overlap_comparison']['path']) and
                audit.fingerprint(stored['adapted_comparison']['path'])==stored['adapted_comparison'] and
                audit.fingerprint(stored['overlap_comparison']['path'])==stored['overlap_comparison'],'Independently recomputed comparison differs')
        same_partition=(expected['ranks'] not in initial or initial[expected['ranks']]==before['cells']);initial.setdefault(expected['ranks'],before['cells'])
        require(same_partition==stored['initial_partition_equal_to_same_P_first_case'],'Initial owner-map comparison differs')
        rows.append(dict(id=expected['id'],ranks=expected['ranks'],backend=expected['backend'],before=comparison['before'],after=comparison['after'],
            overlap_ghost_records=overlap['counts']['ghost_records'],observations=comparison['observations'],
            initial_partition_equal_to_same_P_first_case=same_partition,locking_applicable=expected['ranks']>1))
    require(len(all_hosts)==1,'Single allocation child hosts differ')
    host=next(iter(all_hosts));require(jobs[0].get('taskExecNodes')==host and jobs[0].get('taskExecNodesCount')==1,'Native actual host differs from launches')
    result=dict(schema_version=1,kind='ns_exo_parmmg_interface_independent_terminal_audit',passed=True,native_job_id=job,actual_hosts=sorted(all_hosts),
        native=audit.fingerprint(args.native),submission=audit.fingerprint(args.submission),config=audit.fingerprint(args.config),execution=audit.fingerprint(args.execution),
        source=audit.fingerprint(__file__),rows=rows,new_MPI=0,new_native_queries=0,pde_qualified=False,performance_qualified=False,
        scope='Full original small geometry measurements and native closure;no required-tag/all-label/PDE/performance equivalence',
        limitations=['P1 is serial MMG with no partition interface,not a ParMMG scalability point.',
            'Counts and exact physical entity survival are observations,not a general interface-lock guarantee.',
            'Source library identity uses original per-launch ldd/environment plus before-after file pins,not a new dladdr instrument.',
            'Only physical Face Sets are exported;internal required flags/all named labels remain outside scope.'])
    save(args.output,result);return result


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
    q=sub.add_parser('prepare');q.add_argument('--output',type=Path,required=True)
    q=sub.add_parser('run');q.add_argument('--config',type=Path,required=True)
    q=sub.add_parser('preflight');q.add_argument('--config',type=Path,required=True)
    q=sub.add_parser('audit')
    for key in ('config','execution','native','submission','output'):q.add_argument('--'+key,type=Path,required=True)
    args=p.parse_args()
    try:
        if args.action=='prepare':result=prepare(args)
        elif args.action=='run':result=execute(args)
        elif args.action=='audit':result=post_audit(args)
        else:check_pins(read(args.config));result=dict(passed=True,scope='Fixed metadata/driver/import check;no MPI')
    except Exception as exc:
        print(json.dumps(dict(passed=False,error=type(exc).__name__+': '+str(exc),pde_qualified=False,performance_qualified=False)));return 1
    print(json.dumps(dict(passed=result['passed'],kind=result.get('kind'),cases=len(result.get('cases',[])),pde_qualified=False,performance_qualified=False)))
    return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
