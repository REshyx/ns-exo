#!/usr/bin/env python3
"""Append two fixed RC-v4 P128 pre-main retries; never execute a solver."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path

spec=importlib.util.spec_from_file_location('rc_retry_small_metadata',Path(__file__).with_name('large_protocol_retry_plan.py'))
base=importlib.util.module_from_spec(spec);spec.loader.exec_module(base)
require,pinned,same,fingerprint,save=base.require,base.pinned,base.same,base.fingerprint,base.save
POLICY='rc_registered_cpu_aij_v1'
PROFILE='controlled_rc_graph'
METHODS=('hand','centerline')
JOBS={'hand':'2191858','centerline':'2191876'}
ERROR='ValueError: Host PETSc loader path differs'
SOURCE='2281a7c9d2a827252b45c1418222f3dc99651efe'
CONSUMER='1704f3adfe1d38d156ba575607c40c6ad9895658fb6abe19ec973028b1d32e53'
INDEX={'bytes':305099,'sha256':'f509ee108a595550535b8be2c6f582b8870cc9995aabdddc3f65bd0ac95c35da'}
PUBLICATION={'bytes':61868,'sha256':'0c454ebde8b35e58f0e5a94b8501e6843f74406cd675ef5237333b13191160c3'}
COHORT={'source_commit':'9d1c360ad75324da1ac157012a55f5d5de7ab115',
 'numerical_source_sha256':'183999c89bb0135435937ab1f4de83db1acdb5a5e6732aa448e5dfe2b683ad70',
 'binary_sha256':'21498cfc3c8f7166749f20d435e4c6c8385ec975671acce761140fef8ccdbf83',
 'build_receipt_sha256':'231a00aa8e4fdf8a637cc7094743f35466427d8d2b740d0d8717b4aef1500797',
 'actual_libpetsc_sha256':'48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502'}


def software(index,publication,index_ref,parent):
    """Exact SDK004 format, also exercised directly by semantic controls."""
    require(index.get('kind')=='ns_exo_rc_main_gates_sdk_source_index' and index.get('schema_version')==1 and
            index.get('source_commit')==SOURCE and index.get('policy_id')==POLICY and index.get('profile_name')==PROFILE,
            'Only the reviewed RC SDK004 source is in scope')
    require(publication.get('kind')=='ns_exo_registered_rc_sdk_publication' and publication.get('schema_version')==1 and
            publication.get('passed') is True and publication.get('source_commit')==SOURCE and
            same(publication.get('source_index',{}),index_ref),'Actual reviewed SDK004 publication differs')
    rows={x['relative_path']:x for x in index.get('files',[])}
    require(len(rows)==len(index['files']) and rows['experiments/ddconf/numerics/large_runtime_audit.py']['sha256']==CONSUMER,
            'Reviewed loader-path consumer differs')
    registration=index.get('qualification_closure',{}).get('registration',{})
    require(registration.get('cohort')==COHORT and
            rows['experiments/ddconf/mesh_capacity_gate.py']['sha256']==registration['capacity_finalizer_sha256'] and
            same(rows['experiments/ddconf/rc_gate_policy.py'],parent['materialization']['rc_policy_source']),
            'Fixed RC qualification, capacity finalizer or materialized policy changed')
    for key in ('source_before','source_after'):
        checked=publication.get(key,{})
        require(checked.get('kind')=='ns_exo_rc_sdk_installed_source_check' and checked.get('passed') is True and
                checked.get('source_commit')==SOURCE and checked.get('installed_path_observed') is True and
                same(checked.get('source_index',{}),index_ref),'Actual installed source check missing')
    required={'installed-source-before','installed-source-after','actual-import-without-B','registered-package',
        'capacity-template-128','capacity-template-256','metadata-check-mesh-capacity-gate.py',
        'metadata-check-final-solver-gate.py','metadata-check-large-final-audit-plan.py',
        'metadata-check-rc-fixed-gates.py','metadata-check-rc-sdk-source.py'}
    required|={'solver-template-%02d'%k for k in range(1,13)}
    steps=publication.get('steps',[])
    require(len(steps)==28 and len({x.get('name') for x in steps})==28 and required<={x.get('name') for x in steps} and
            all(type(x.get('exit_code')) is int and x['exit_code']==0 and x.get('error') is None and
                x.get('cleanup',{}).get('passed') is True and x['cleanup'].get('remaining_running')==[] for x in steps),
            'Complete original SDK004 checks/cleanup required')
    checks=publication.get('registered_checks',{})
    require(checks.get('passed') is True and checks.get('cohort')==COHORT and checks.get('checks') and
            all(x.get('passed') is True for x in checks['checks']) and publication.get('legacy_controls_executed') is True,
            'Actual registered and legacy publication controls missing')
    imported=publication.get('actual_without_B_import',{})
    require(imported.get('passed') is True and imported.get('no_pyc_or_pycache') is True and
            imported.get('source_directories_not_writable') is True and
            all(publication.get(k)==0 for k in ('new_MPI_launches','new_native_submissions','new_scheduler_queries','new_actual_preparations')) and
            publication.get('performance_qualified') is False and publication.get('large_pde_success') is None,
            'Software publication cannot accept a numerical run')
    return rows


def revision(refs):
    keys={'parent_plan','source_index','publication'}|{m+'_failed_'+k for m in METHODS for k in ('execution','terminal','final')}
    require(set(refs)==keys,'Exactly the parent/software and both closed failures are required')
    require(same(refs['source_index'],INDEX) and same(refs['publication'],PUBLICATION),'Exact ROOT-reviewed SDK004 metadata fingerprints required')
    data={k:pinned(v) for k,v in refs.items()};parent=data['parent_plan'];material=parent.get('materialization',{})
    require(parent.get('schema_version')==1 and parent.get('kind')=='ns_exo_large_run_audit_plan' and parent.get('policy_id')==POLICY and
            'rc_p128_loader_path_retry_revision' not in parent,'Use the original RC-v4 materialized plan')
    ids={'%s-p%d-%s-001'%(phase,p,m) for phase in ('linear','transient') for p in (128,256) for m in ('ras','hand','centerline')}
    ids|={'linear-p%d-%s-%s'%(p,m,r) for p in (128,256) for m in ('ras','hand','centerline') for r in ('002','003')}
    rows=parent.get('runs',[])
    require(len(rows)==24 and {x['id'] for x in rows}==ids and len({x['directory'] for x in rows})==24,'Exactly the original24 rows must remain')
    require(material.get('kind')=='ns_exo_final_solver_audit_materialization' and material.get('passed') is True and
            material.get('actual_final_reader_ranks')==[128,256] and
            all(parent.get('expected_cohort',{}).get(k)==v for k,v in COHORT.items()),'Actual same-cohort joint materialization required')
    runtime=parent.get('runtime_contract',{})
    require(runtime.get('mode')=='require_performance' and runtime.get('native_capture_mode')=='external_login_observer_v1' and
            runtime.get('UCX_TLS')=='tcp,sm,self' and
            runtime.get('profile',{}).get('sha256')=='a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948' and
            runtime.get('expected_cpu_class',{}).get('sha256')=='939f58406a2983d78e78ee9114d5be664bbc8ab54629d23fe617dfd1eb2bcad6' and
            parent.get('scaling_layouts')==['128:1x128','256:2x128'],'Original strict CPU/transport/layout policy differs')
    indexed=software(data['source_index'],data['publication'],refs['source_index'],parent)
    result=copy.deepcopy(parent);failures=[];prerequisites={};preparations={};capacities={}
    for method in METHODS:
        old_id,new_id='linear-p128-%s-001'%method,'linear-p128-%s-004'%method
        old=next(x for x in rows if x['id']==old_id);directory=Path(old['directory'])
        expected=dict(case='fine1-red1-cache',method=method,phase='linear',profile=PROFILE,role='formal',ranks=128,threads_per_rank=1)
        require(old.get('expected')==expected and directory.is_absolute() and directory.name==old_id,'Wrong original same-P/method row')
        execution,terminal,final=(data[method+'_failed_'+k] for k in ('execution','terminal','final'))
        actual=terminal.get('data',{}).get('successData',[]);job=JOBS[method]
        require(terminal.get('code')=='success' and len(actual)==1 and str(actual[0].get('jobId'))==job and
                actual[0].get('state')=='FAILED' and type(actual[0].get('exitCode')) is int and actual[0]['exitCode']==10001 and
                type(actual[0].get('jobExitCode')) is int and actual[0]['jobExitCode']==1,'Original own native FAILED/nonzero terminal required')
        commands=execution.get('commands',[])
        require(execution.get('kind')=='ns_exo_final_solver_execution' and execution.get('schema_version')==1 and execution.get('passed') is False and
                execution.get('native_job_id')==job and execution.get('error')==ERROR and len(commands)==1 and commands[0].get('passed') is True and
                not execution.get('main_launch') and not execution.get('numerical_and_original_evidence_acceptance'),
                'Only these actual hardware-command-success pre-main loader-path refusals are in scope')
        prep_ref=execution['preparation'];prep=pinned(prep_ref);request=prep.get('request',{});preparations[method]=prep_ref
        files=request.get('files',{});cohort=parent['expected_cohort']
        require(prep.get('kind')=='ns_exo_final_solver_preparation' and prep.get('passed') is True and prep.get('cohort')==COHORT and
                request.get('schema_version')==2 and request.get('policy_id')==POLICY and request.get('cohort')==COHORT and
                request.get('run_id')==request.get('plan_id')==old_id and request.get('ranks')==128 and request.get('nodes')==1 and
                request.get('method')==method and request.get('phase')=='linear' and request.get('profile_name')==PROFILE and request.get('role')=='formal' and
                request.get('composition')=='multiplicative' and type(request.get('coarse_weight')) is int and request['coarse_weight']==1 and request.get('extra_argv')==[] and
                Path(request['project'])/'runs/ddconf'/request['campaign']/old_id==directory and
                same(files.get('final_plan',{}),refs['parent_plan']) and files.get('manifest',{}).get('sha256')==cohort['manifest_sha256'] and
                files.get('admission',{}).get('sha256')==cohort['final_admission_sha256'] and
                prep.get('controller',{}).get('sha256')==indexed['experiments/ddconf/final_solver_gate.py']['sha256'],
                'Failure/preparation/common inputs or unchanged formal controller differ')
        require(final.get('kind')=='ns_exo_final_solver_final' and final.get('passed') is False and
                final.get('error')=='ValueError: Original execution/probe/main/controller-stage cleanup not successful',
                'Original one-shot finalization must remain failed')
        capacities[method]=copy.deepcopy(files['capacity_final'])
        retry=copy.deepcopy(old);retry.update(id=new_id,directory=str(directory.with_name(new_id)),plan_origin='explicit_rc_p128_pre_main_loader_path_retry')
        retry['runtime_evidence']={'execution_path':str(directory.parent/'runtime-evidence'/new_id/'runtime-execution.json'),'status':'not_observed_by_protocol_revision'}
        result['runs'].append(retry)
        failures.append(dict(method=method,original_attempt_id=old_id,original_job_id=job,original_native_state='FAILED',original_main_attempted=False,
                             original_hardware_command_succeeded=True,original_PDE_passed=None,retry_attempt_id=new_id,retry_PDE_passed=None,retry_performance_qualified=False))
        prerequisites[method]={'candidate_linear_id':new_id,'replaces_success_requirement_for':['transient-p128-%s-001'%method,'linear-p128-%s-002'%method,'linear-p128-%s-003'%method],
            'requires_actual_strict_linear_pass_before_each_start':True,'candidate_currently_accepted':False,'timing_repeat_ids_consumed':[],
            'request_field_for_transient':{'linear_prerequisite_id':new_id},'original_failure_retained':True}
    result['rc_p128_loader_path_retry_revision']={'schema_version':1,'kind':'ns_exo_rc_p128_pre_main_loader_path_retry_revision','passed':True,
        'scope':'Bounded append-only plan metadata; no solver/runtime/capacity/PDE accepted','inputs':copy.deepcopy(refs),'failed_preparations':preparations,
        'reviewed_sdk_source_commit':SOURCE,'reviewed_runtime_consumer_sha256':CONSUMER,'original_failures':failures,'baseline_prerequisites':prerequisites,
        'preserved_original_rows':24,'appended_rows':2,'referenced_existing_same_P_capacity':capacities,'capacity_reexecutions':0,'new_solver_executions':0,
        'new_software_for_unexecuted_original_rows':'Original rows may use this same-cohort SDK with complete original same-P capacity and strict per-job runtime/public/native gates; no row is accepted by this revision',
        'generator':fingerprint(__file__),'limitations':['001 failures remain permanent;004 consumes no002/003 timing-repeat number.',
            'Transient requests must explicitly set linear_prerequisite_id to their own actual strict-passed004; gate_transient re-audits it.',
            'ROOT must independently audit004 before each002/003 timing repeat; the linear controller does not enforce this repeat prerequisite.',
            'Existing same-cohort same-P capacity is only referenced, not requalified here; every new prepare still verifies its original finalizer.',
            'A software publication or revised plan is not a numerical success or permission to skip any original gate.']}
    require(result['runs'][:24]==parent['runs'] and all(result[k]==v for k,v in parent.items() if k!='runs'),'Original plan field changed')
    for ref in [*refs.values(),*preparations.values()]:require(same(ref,fingerprint(ref['path'])),'Input metadata drift during revision')
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__);keys=['parent-plan','source-index','publication']+[m+'-failed-'+k for m in METHODS for k in ('execution','terminal','final')]
    for key in keys:parser.add_argument('--'+key,type=Path,required=True);parser.add_argument('--'+key+'-sha256',required=True)
    parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    try:
        refs={}
        for key in keys:
            name=key.replace('-','_');ref=fingerprint(getattr(args,name));require(ref['sha256']==getattr(args,name+'_sha256'),'Explicit SHA differs: '+key);refs[name]=ref
        result=revision(refs);save(args.output,result)
        print(json.dumps(dict(output=str(args.output.resolve()),metadata_revision_passed=True,planned_rows=len(result['runs']),new_solver_executions=0,actual_retry_passed=None)));return 0
    except (ValueError,KeyError,TypeError,OSError) as error:print(json.dumps(dict(error=type(error).__name__+': '+str(error),new_solver_executions=0)));return 1


if __name__=='__main__':raise SystemExit(main())
