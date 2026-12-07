#!/usr/bin/env python3
"""Reconstruct accepted BDF2 work from closed records; never execute a solver."""
import argparse
import collections
import csv
from decimal import Decimal
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import shlex

NUMBER = r'[+\-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+\-]?\d+)?'
TIMED = re.compile(r'\[timing t=\s*('+NUMBER+r')s\s+\+\s*('+NUMBER+r')s\]\s*(.*)$')
STEP = re.compile(r'^TS step=(\d+) t=('+NUMBER+r')$')
DEFAULT_STEP = re.compile(r'^\s*(\d+) TS dt ('+NUMBER+r') time ('+NUMBER+r')$')
SNES_NORM = re.compile(r'^\s*(\d+) SNES Function norm (<?\s*'+NUMBER+r')$')
SNES_REASON = re.compile(r'^\s*Nonlinear solve converged due to (\S+) iterations (\d+)$')
LEGAL_KSP = {'CONVERGED_RTOL','CONVERGED_ATOL','CONVERGED_HAPPY_BREAKDOWN','CONVERGED_RTOL_NORMAL','CONVERGED_ATOL_NORMAL'}
LEGAL_SNES = {'CONVERGED_FNORM_ABS','CONVERGED_FNORM_RELATIVE','CONVERGED_SNORM_RELATIVE'}
IDENTITY_KEYS = ('source_commit','numerical_source_sha256','binary_sha256','build_receipt_sha256')


def require(value,message):
    if not value:
        raise ValueError(message)


def canonical(value):
    return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()


def fp(path):
    path = Path(path)
    before = path.stat()
    require(path.is_file() and not path.is_symlink() and before.st_size <= 32*1024**2,'Bounded archived regular file required')
    with path.open('rb') as stream:
        data = stream.read(before.st_size+1)
    after = path.stat()
    require(len(data) == before.st_size and (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns) ==
            (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns),'Archived file changed')
    return dict(path=str(path.resolve()),bytes=len(data),sha256=hashlib.sha256(data).hexdigest())


def read(path):
    before = fp(path)
    with Path(path).open('rb') as stream:
        data = stream.read(before['bytes']+1)
    require(len(data) == before['bytes'] and hashlib.sha256(data).hexdigest() == before['sha256'],'JSON changed')
    def pairs(rows):
        result = {}
        for key,value in rows:
            require(key not in result,'Duplicate JSON key')
            result[key] = value
        return result
    def real(token):
        value = float(token)
        require(math.isfinite(value),'Nonfinite JSON')
        return value
    def constant(token):
        raise ValueError('Nonfinite JSON')
    return json.loads(data,object_pairs_hook=pairs,parse_float=real,parse_constant=constant)


class Originals:
    """All lookups must resolve through explicit closed indices, never live paths."""
    def __init__(self,indices):
        self.mapping = {}
        self.indices = []
        self.records = 0
        self.bytes = 0
        for descriptor in indices:
            actual = fp(descriptor['path'])
            require(all(actual[k] == descriptor[k] for k in ('bytes','sha256')),'Archive index differs')
            self.indices.append(actual)
            source = read(actual['path'])
            rows = source if isinstance(source,list) else source['files']
            for row in rows:
                remote = row.get('remote_path',row.get('path'))
                local = row.get('archive_path')
                if local is None:
                    member = PurePosixPath(row['member'])
                    require(not member.is_absolute() and '..' not in member.parts,'Invalid archive member')
                    local = str(Path(actual['path']).parent/row['member'])
                got = fp(local)
                require(all(got[k] == row[k] for k in ('bytes','sha256')),'Original SHA differs: '+str(remote))
                if remote in self.mapping:
                    require(all(self.mapping[remote][k] == row[k] for k in ('bytes','sha256')),'Conflicting original identity')
                self.mapping[remote] = dict(path=remote,archive_path=str(Path(local).resolve()),bytes=row['bytes'],sha256=row['sha256'])
                self.records += 1
                self.bytes += row['bytes']

    def record(self,path):
        require(path in self.mapping,'Required original is not in the closed archive: '+path)
        return {key:self.mapping[path][key] for key in ('path','bytes','sha256')}

    def local(self,path):
        row = self.record(path)
        local = Path(self.mapping[path]['archive_path'])
        actual = fp(local)
        require(all(actual[key] == row[key] for key in ('bytes','sha256')),'Original changed after archive validation')
        return local

    def json(self,path):
        return read(self.local(path))

    def pinned_json(self,descriptor):
        require(self.record(descriptor['path']) == {k:descriptor[k] for k in ('path','bytes','sha256')},'Original descriptor differs')
        return self.json(descriptor['path'])


def fields(line):
    result = {}
    for token in shlex.split(line)[2:]:
        if '=' in token:
            key,value = token.split('=',1)
            require(key not in result,'Duplicate BENCH field')
            result[key] = value
    return result


def option_table(text):
    result = {}
    for line in text.splitlines():
        if line.startswith('-'):
            parts = shlex.split(line.split(' # (source:',1)[0])
            require(parts[0] not in result,'Duplicate effective option')
            result[parts[0]] = ' '.join(parts[1:]) if len(parts) > 1 else True
    expected = {'-ts_type':'bdf','-ts_bdf_order':'2','-ts_adapt_type':'none','-ts_max_steps':'3','-ts_max_step_rejections':'0',
        '-dt':'0.001','-snes_type':'newtonls','-snes_stol':'0','-ksp_type':'gmres','-ksp_pc_side':'right'}
    require(all(result.get(key) == value for key,value in expected.items()),'Original controlled BDF2 three-step options differ')
    for key,value in {'-ksp_rtol':1e-4,'-ksp_atol':1e-6,'-snes_rtol':1e-4,'-snes_atol':1e-6}.items():
        require(float(result[key]) == value,'Original solver tolerance differs')
    return result


def parse_log(text,options):
    steps = []
    snes = []
    current = None
    current_step = None
    callbacks = []
    opened = {}
    linear = []
    coarse = []
    default_steps = []
    transient = None
    ready = None
    for line_number,line in enumerate(text.splitlines(),1):
        match = DEFAULT_STEP.match(line)
        if match:
            default_steps.append(dict(step=int(match[1]),dt=float(match[2]),time=float(match[3]),line=line_number,raw=line))
        timed = TIMED.search(line)
        if timed:
            wall,message = timed[1],timed[3]
            mark = STEP.match(message)
            if mark:
                require(current is None and not opened,'TS boundary inside unfinished SNES/callback')
                step = int(mark[1])
                require(step == len(steps) and step <= 3,'TS monitor skipped, repeated or reordered')
                if step:
                    require(current_step is not None,'Missing initial TS monitor')
                    require(Decimal(wall) > Decimal(current_step['start_monitor_decimal']),'TS monitor wall time did not advance')
                    current_step.update(physical_end=float(mark[2]),end_marker_line=line_number,end_monitor_wall_seconds=float(wall),
                        between_monitor_callbacks_seconds=float(Decimal(wall)-Decimal(str(current_step['start_monitor_decimal']))))
                steps.append(dict(step=step,time=float(mark[2]),wall_seconds=float(wall),wall_decimal=wall,line=line_number,raw=line))
                current_step = None if step == 3 else dict(accepted_step=step+1,physical_start=float(mark[2]),start_marker_line=line_number,
                    start_monitor_wall_seconds=float(wall),start_monitor_decimal=wall,snes_calls=[],ksp_solves=[],callbacks=[],coarse_setup_windows=[])
                if current_step is not None:
                    steps[-1]['following_interval'] = current_step
            for kind in ('IFunction','IJacobian'):
                if message == kind+' begin':
                    require(current_step is not None and kind not in opened,'Unpaired callback begin')
                    require(Decimal(wall) >= Decimal(current_step['start_monitor_decimal']),'Callback clock precedes its TS interval')
                    opened[kind] = dict(kind=kind,begin_line=line_number,begin_monitor_wall_seconds=float(wall),begin_monitor_decimal=wall,
                        accepted_step=current_step['accepted_step'],snes_call=current['call'] if current else None)
                end = re.fullmatch(kind+r' ('+NUMBER+r')s',message)
                if end:
                    require(kind in opened and current_step is not None,'Unpaired callback end')
                    record = opened.pop(kind)
                    require(Decimal(wall) >= Decimal(record['begin_monitor_decimal']) and float(end[1]) >= 0,'Callback clock reversed')
                    record.update(end_line=line_number,end_monitor_wall_seconds=float(wall),reported_callback_elapsed_seconds=float(end[1]),
                        between_timing_messages_seconds=float(Decimal(wall)-Decimal(record.pop('begin_monitor_decimal'))),precision_seconds=0.001)
                    callbacks.append(record)
                    current_step['callbacks'].append(record)
        norm = SNES_NORM.match(line)
        if norm:
            iteration = int(norm[1])
            require(current_step is not None,'SNES outside accepted-step interval')
            if iteration == 0:
                require(current is None,'SNES restarted before its reason')
                current = dict(call=len(snes)+1,accepted_step=current_step['accepted_step'],begin_line=line_number,
                    norms=[],ksp_solve_ids=[],whole_SNESSolve_seconds=None)
            require(current is not None and iteration == len(current['norms']),'SNES norm sequence incomplete')
            token = norm[2].strip()
            bound = token.startswith('<')
            value = float(token.lstrip('<').strip())
            require(value >= 0 and math.isfinite(value),'Invalid printed SNES norm')
            current['norms'].append(dict(iteration=iteration,printed_function_norm=None if bound else value,
                printed_function_norm_upper_bound=value if bound else None,line=line_number,precision='printed short monitor, not an independent exact norm'))
        if line.startswith('BENCH linear '):
            values = fields(line)
            require(current is not None and current_step is not None,'KSP outside SNES')
            record = dict(values)
            for key in ('solve','iterations','passed'):
                record[key] = int(record[key])
            for key in ('rhs_norm','estimated_residual','true_residual','true_relative','target','wall_s'):
                record[key] = float(record[key])
                require(math.isfinite(record[key]),'Nonfinite KSP evidence')
            require(record['solve'] == len(linear)+1 and record['reason'] in LEGAL_KSP,'KSP solve sequence/reason invalid')
            target = max(float(options['-ksp_atol']),float(options['-ksp_rtol'])*record['rhs_norm'])
            require(record['rhs_norm'] >= 0 and record['true_residual'] >= 0 and math.isclose(record['target'],target,rel_tol=1e-12,abs_tol=1e-18),
                    'KSP original independent target differs')
            require(record['passed'] == 1 and record['true_residual'] <= target,'KSP original true-residual target failed')
            record.update(independent_target=target,true_target_passed=True,line=line_number,accepted_step=current_step['accepted_step'],
                snes_call=current['call'],newton_iteration=current['norms'][-1]['iteration'],hook_wall_seconds=record.pop('wall_s'),
                full_KSPSolve_seconds=None,time_scope='Original pre/post-solve hook window; not full KSPSolve/setup duration')
            linear.append(record)
            current_step['ksp_solves'].append(record)
            current['ksp_solve_ids'].append(record['solve'])
        if line.startswith('BENCH coarse_factor '):
            require(current_step is not None,'Coarse window outside TS interval')
            record = dict(line=line_number,wall_seconds=float(fields(line)['wall_s']),accepted_step=current_step['accepted_step'],
                snes_call=current['call'] if current else None,scope='Printed setup subwindow, not an independently counted factorization')
            coarse.append(record)
            current_step['coarse_setup_windows'].append(record)
        reason = SNES_REASON.match(line)
        if reason:
            require(current is not None and reason[1] in LEGAL_SNES,'Missing or failed SNES reason')
            count = int(reason[2])
            require(count == len(current['ksp_solve_ids']) and len(current['norms']) == count+1,'SNES/KSP/Newton work mismatch')
            current.update(reason=reason[1],newton_iterations=count,end_line=line_number,
                source_role='BDF2 startup subsolve '+str(current['call']) if current_step['accepted_step'] == 1 else 'post-startup BDF2 step')
            snes.append(current)
            current_step['snes_calls'].append(current)
            current = None
        if line.startswith('BENCH ready '):
            require(ready is None,'Duplicate ready marker')
            ready = dict(line=line_number,setup_seconds=float(fields(line)['setup_s']),scope='Original construction readiness outside TSSolve')
        if line.startswith('BENCH transient '):
            require(transient is None,'Duplicate transient summary')
            transient = fields(line)
            transient['line'] = line_number
    require(current is None and not opened and len(steps) == 4 and len(default_steps) == 4,'Incomplete TS/SNES/callback sequence')
    require([s['step'] for s in default_steps] == list(range(4)) and all(s['dt'] == 0.001 for s in default_steps), 'Default TS steps/dt differ')
    for custom,standard in zip(steps,default_steps):
        require(math.isclose(custom['time'],standard['time'],abs_tol=1e-15) and math.isclose(custom['time'],custom['step']*0.001,abs_tol=1e-15),'TS physical endpoints differ')
    require(transient is not None and int(transient['accepted']) == 3 and int(transient['rejected']) == 0 and
            transient['reason'] in ('CONVERGED_ITS','CONVERGED_TIME') and math.isclose(float(transient['time']),0.003,abs_tol=1e-15),'Original exact3/rejected0/time0.003 required')
    intervals = [s['following_interval'] for s in steps[:-1]]
    require([len(s['snes_calls']) for s in intervals] == [2,1,1] and len(snes) == 4,'Reviewed BDF2 startup four-SNES protocol differs')
    require(sum(s['newton_iterations'] for s in snes) == int(transient['newton_iterations']) and
            sum(k['iterations'] for k in linear) == int(transient['linear_iterations']),'Global TS iteration totals disagree')
    for interval in intervals:
        interval.update(accepted=True,rejected=0,rejection_scope='Derived per-step zero from original nonnegative global rejected=0',
            newton_iterations=sum(s['newton_iterations'] for s in interval['snes_calls']),total_ksp_iterations=sum(k['iterations'] for k in interval['ksp_solves']),
            ksp_hook_wall_sum_seconds=float(sum(Decimal(str(k['hook_wall_seconds'])) for k in interval['ksp_solves'])),
            coarse_setup_window_sum_seconds=float(sum(Decimal(str(w['wall_seconds'])) for w in interval['coarse_setup_windows'])),
            callback_summary={kind:dict(count=sum(c['kind'] == kind for c in interval['callbacks']),
                sum_of_reported_rounded_callback_seconds=float(sum(Decimal(str(c['reported_callback_elapsed_seconds'])) for c in interval['callbacks'] if c['kind'] == kind))) for kind in ('IFunction','IJacobian')},
            timing_scope='Rounded TS monitor interval containing nested callbacks, setup, KSP and reporting; components are not an exclusive partition')
    return dict(ready=ready,transient=transient,accepted_steps=intervals,snes_calls=snes,ksp_solves=linear,callbacks=callbacks,
        original_TS_monitors=default_steps,custom_TS_monitors=[{k:v for k,v in s.items() if k != 'following_interval'} for s in steps],
        first_IJacobian=next((c for c in callbacks if c['kind'] == 'IJacobian'),None),
        monitor_span_seconds=float(Decimal(steps[-1]['wall_decimal'])-Decimal(steps[0]['wall_decimal'])),
        TSSolve_seconds=float(transient['wall_s']),TSSolve_minus_monitor_span_seconds=float(transient['wall_s'])-float(Decimal(steps[-1]['wall_decimal'])-Decimal(steps[0]['wall_decimal'])))


def load_run(originals,spec):
    final = originals.pinned_json(spec['final'])
    require(all(final.get(k) is True for k in ('passed','performance_qualified','runtime_contract_passed','numerical_and_original_evidence_acceptance')),'Original strict accepted final required')
    native = originals.pinned_json(final['native_terminal'])['data']['successData']
    require(len(native) == 1 and str(native[0]['jobId']) == spec['job_id'] and native[0]['state'] == 'SUCCEEDED' and native[0]['exitCode'] == native[0]['jobExitCode'] == 0,'Original native terminal differs')
    selected = final['selected_run']
    directory = selected['recorded_run_directory']
    run = originals.json(directory+'/run.json')
    require(run['phase'] == 'transient' and run['method'] in ('hand','centerline') and run['request']['ranks'] in (128,256),'Expected closed method/P transient required')
    options = option_table(originals.local(directory+'/options.txt').read_text())
    parsed = parse_log(originals.local(directory+'/solve.log').read_text(),options)
    result = originals.json(directory+'/result.json')
    execution = originals.pinned_json(final['execution'])
    outer_windows = []
    for number,command in enumerate(execution.get('commands',[]),1):
        argv = command.get('argv',command.get('command',[]))
        public_cli = isinstance(argv,list) and any(isinstance(value,str) and value.endswith('/experiments/ddconf/run.py') for value in argv)
        outer_windows.append(dict(command_number=number,wall_seconds=command['wall_seconds'],passed=command['passed'],
            role='public_CLI' if public_cli else 'other_original_controller_command',scope='Original bounded subprocess window; not an exclusive solver-phase component'))
    require(result['passed'] is True and selected['transient']['accepted'] == '3','Original public/selected phase not accepted')
    require(all(str(parsed['transient'][key]) == str(selected['transient'][key]) for key in ('reason','accepted','rejected','linear_iterations','newton_iterations','wall_s')),'Original auditor summary differs')
    identity = selected['provenance']['identity']
    cohort = {key:identity[key] for key in IDENTITY_KEYS}
    cohort['actual_libpetsc_sha256'] = identity['libraries']['actual_libpetsc']['sha256']
    launch = originals.json(directory+'/launch-evidence.json')
    require(launch['passed'] is True and launch['actual_ranks'] == run['request']['ranks'],'Original main launch differs')
    control = str(PurePosixPath(final['preparation']['path']).parent)
    hardware = originals.json(control+'/execution/hardware-probe/result.json')
    require(hardware['passed'] and hardware['hardware_qualification_passed'] and hardware['runtime_libraries_match'],'Original strict hardware proof incomplete')
    witnesses = [originals.json(control+'/execution/hardware-probe/worker-records/host-'+host+'.json') for host in launch['hosts']]
    libraries = [{name:{key:record[key] for key in ('bytes','sha256','resolved_path')} for name,record in witness['libraries'].items()} for witness in witnesses]
    require(all(len(row) == 7 and row == libraries[0] for row in libraries),'Mixed or missing per-host seven-library witnesses')
    profiles = [{key:witness['profile_before'][key] for key in ('bytes','sha256')} for witness in witnesses]
    require(all(row == profiles[0] for row in profiles) and all(w['profile_before']['sha256'] == w['profile_after']['sha256'] for w in witnesses),'Profile witnesses differ')
    group = dict(cohort=cohort,method=run['method'],profile=run['profile'],composition=run['composition'],coarse_weight=run['coarse_weight'],
        shared_configuration=run['shared_configuration_sha256'],method_inputs=selected['configuration']['method_input_fingerprints'],
        fine_size={key:selected['mesh'][key] for key in ('fine_cells','fine_dofs')},
        actual_transport=launch['transport_environment_requested']['values'],runtime_audit_seconds=launch['runtime_audit_seconds'],
        observed_CPU_classes=hardware['observed_cpu_classes'],actual_seven_libraries=libraries[0],profile_fingerprint=profiles[0],
        MPI_launcher_version_stdout=launch['dependency']['mpiexec']['stdout'],isolation_policy=hardware['isolation_evidence']['policy'])
    return dict(job_id=spec['job_id'],run_id=run['run_id'],method=run['method'],ranks=run['request']['ranks'],hosts=launch['hosts'],
        original_final=spec['final'],original_native=final['native_terminal'],original_log=originals.record(directory+'/solve.log'),
        original_controller_execution=final['execution'],outer_command_windows=outer_windows,
        source_options=originals.record(directory+'/options.txt'),original_run=originals.record(directory+'/run.json'),original_result=originals.record(directory+'/result.json'),
        provenance=cohort,comparison_contract=group,comparison_group=hashlib.sha256(canonical(group)).hexdigest(),effective_options=options,
        original_mesh=selected['mesh'],original_coarse_workload=selected['coarse_workload'],
        original_strict_acceptance_recorded=True,public_process_seconds=result['execution']['wall_seconds'],**parsed)


def reference_projection(run):
    return dict(method=run['method'],job_id=run['job_id'],run=run['run_id'],original_final=run['original_final'],original_log=run['original_log'],
        TSSolve_seconds=run['TSSolve_seconds'],steps=[dict(accepted_step=s['accepted_step'],physical_start=s['physical_start'],start_marker_line=s['start_marker_line'],
            ksp_iterations=[k['iterations'] for k in s['ksp_solves']],newton_iterations=s['newton_iterations'],snes_reasons=[n['reason'] for n in s['snes_calls']],
            coarse_setup_windows_seconds=[w['wall_seconds'] for w in s['coarse_setup_windows']],physical_end=s['physical_end'],end_marker_line=s['end_marker_line'],
            between_monitor_callbacks_seconds=s['between_monitor_callbacks_seconds'],total_ksp_iterations=s['total_ksp_iterations']) for s in run['accepted_steps']])


def save(path,value):
    with Path(path).open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(value,stream,indent=2,ensure_ascii=False,allow_nan=False)
        stream.write('\n')


def compare_runs(runs):
    pairs = []
    for a in runs:
        for b in runs:
            if a['ranks'] != 128 or b['ranks'] != 256 or a['method'] != b['method']:
                continue
            eligible = a['comparison_group'] == b['comparison_group']
            pair = dict(p128_job=a['job_id'],p256_job=b['job_id'],method=a['method'],same_build_profile_inputs_runtime_contract=eligible,
                TSSolve_time_ratio_p128_over_p256=a['TSSolve_seconds']/b['TSSolve_seconds'] if eligible else None,steps=[])
            if 'original_coarse_workload' in a and 'original_coarse_workload' in b:
                pair.update(coarse_workload_p128=a['original_coarse_workload'],coarse_workload_p256=b['original_coarse_workload'],
                    coarse_counts_match=all(a['original_coarse_workload'].get(k) == b['original_coarse_workload'].get(k) for k in ('counts_kind','cells','dofs')))
            if eligible:
                for x,y in zip(a['accepted_steps'],b['accepted_steps']):
                    pair['steps'].append(dict(step=x['accepted_step'],observed_monitor_interval_ratio_p128_over_p256=x['between_monitor_callbacks_seconds']/y['between_monitor_callbacks_seconds'],
                        newton_p128=x['newton_iterations'],newton_p256=y['newton_iterations'],ksp_iterations_p128=[k['iterations'] for k in x['ksp_solves']],
                        ksp_iterations_p256=[k['iterations'] for k in y['ksp_solves']],iteration_work_matches=[k['iterations'] for k in x['ksp_solves']] == [k['iterations'] for k in y['ksp_solves']]))
            pair['scope'] = 'Only same method/build/profile/physical inputs/runtime configuration may form ratios; different nonlinear/Krylov work is reported, not normalized away.'
            pairs.append(pair)
    return pairs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    require(not args.output.exists(),'Fresh analysis output required')
    config = read(args.config)
    require(config.get('schema_version') == 1 and config.get('kind') == 'ns_exo_closed_bdf2_analysis_config','Versioned closed analysis config required')
    originals = Originals(config['archive_indices'])
    runs = [load_run(originals,spec) for spec in config['runs']]
    require(len({r['job_id'] for r in runs}) == len(runs),'Duplicate original job')
    reference = config.get('reference_report')
    matches = []
    if reference:
        require(all(fp(reference['path'])[k] == reference[k] for k in ('bytes','sha256')),'Reference report identity differs')
        for old in read(reference['path'])['runs']:
            selected = [run for run in runs if run['job_id'] == old['job_id']]
            require(len(selected) == 1 and reference_projection(selected[0]) == old,'Existing per-step report differs: '+old['job_id'])
            matches.append(dict(job=old['job_id'],all_existing_fields_exactly_equal=True))
    pairs = compare_runs(runs)
    args.output.mkdir(parents=True)
    report = dict(schema_version=1,kind='ns_exo_closed_BDF2_work_by_step',passed=True,scope='Closed-record reconstruction and comparison only; grants no new runtime/PDE/performance qualification',
        runs=runs,same_method_cross_P_pairs=pairs,existing_report=reference,existing_report_checks=matches,
        archive_indices=originals.indices,verified_index_records=originals.records,verified_index_record_bytes=originals.bytes,
        unique_original_paths=len(originals.mapping),script=fp(__file__),configuration=fp(args.config),
        limitations=['Ready/setup is outside TSSolve. The first IJacobian is nested inside its first accepted-step interval.',
            'The first accepted BDF2 interval contains two actual SNES solves. Four SNES calls are not four accepted physical steps.',
            'Per-step rejection zero is derived from the accepted run global rejected=0; no extra per-step rejection counter is invented.',
            'BENCH linear is a pre/post-hook window, not a full KSPSolve/setup timer. Whole SNES solve durations are not independently measured.',
            'Callback times and TS monitor timestamps are rounded to0.001s. Their nested sums are diagnostics, not exclusive time components.',
            'Coarse setup-window counts are not independently observed factorization counts. PETSc MainStage totals are not allocated to individual steps.',
            'Same-build ratios still expose different Newton/KSP work. Cross-build or cross-method performance is never pooled.'],
        new_MPI=0,new_native_submissions=0,new_scheduler_queries=0)
    for filename,key in [('steps.csv','accepted_steps'),('snes.csv','snes_calls'),('ksp.csv','ksp_solves')]:
        rows = []
        for run in runs:
            for row in run[key]:
                if key == 'accepted_steps':
                    row = dict(accepted_step=row['accepted_step'],physical_start=row['physical_start'],physical_end=row['physical_end'],rejected=row['rejected'],
                        SNES_calls=len(row['snes_calls']),Newton=row['newton_iterations'],KSP_iterations='/'.join(str(k['iterations']) for k in row['ksp_solves']),
                        KSP_iteration_sum=row['total_ksp_iterations'],TS_monitor_interval_s=row['between_monitor_callbacks_seconds'],KSP_hook_sum_s=row['ksp_hook_wall_sum_seconds'],
                        IJacobian_count=row['callback_summary']['IJacobian']['count'],IJacobian_sum_rounded_s=row['callback_summary']['IJacobian']['sum_of_reported_rounded_callback_seconds'],
                        coarse_setup_windows=len(row['coarse_setup_windows']))
                elif key == 'snes_calls':
                    row = {k:row[k] for k in ('call','accepted_step','reason','newton_iterations','begin_line','end_line','whole_SNESSolve_seconds')}
                else:
                    row = {k:row[k] for k in ('solve','accepted_step','snes_call','newton_iteration','iterations','reason','rhs_norm','true_residual','independent_target','true_target_passed','hook_wall_seconds','full_KSPSolve_seconds','line')}
                rows.append(dict(job=run['job_id'],method=run['method'],P=run['ranks'],**row))
        with (args.output/filename).open('x',encoding='utf-8',newline='') as stream:
            writer = csv.DictWriter(stream,fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    save(args.output/'original-resolution-index.json',list(originals.mapping.values()))
    save(args.output/'report.json',report)
    print(json.dumps(dict(passed=True,report=fp(args.output/'report.json'),runs=len(runs),reference_matches=matches,new_MPI=0,new_queries=0)))


if __name__ == '__main__':
    main()
