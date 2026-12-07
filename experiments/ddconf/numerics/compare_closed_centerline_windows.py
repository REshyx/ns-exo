#!/usr/bin/env python3
"""Compare three closed RC P128 centerline records; no live files or scheduler."""
import argparse
import collections
import csv
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import shlex
import statistics
import subprocess

COMMIT = '9d1c360ad75324da1ac157012a55f5d5de7ab115'
JOBS = {'2192106','2192667','2192668'}
NUM = '183999c89bb0135435937ab1f4de83db1acdb5a5e6732aa448e5dfe2b683ad70'
EVENT = re.compile(r'^(\S+)\s+(\d+)\s+([\d.]+)\s+([\deE+.-]+)\s+([\d.]+)\s+([\deE+.-]+)\s+([\d.]+)\s+([\deE+.-]+)\s+([\deE+.-]+)\s+([\deE+.-]+)(?:\s|$)')


def require(value,message):
    if not value:
        raise ValueError(message)


def fp(path):
    path = Path(path)
    before = path.stat()
    require(path.is_file() and not path.is_symlink() and before.st_size <= 32*1024**2,'Small regular original required')
    with path.open('rb') as stream:
        data = stream.read(before.st_size+1)
    after = path.stat()
    require(len(data) == before.st_size and (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns) ==
            (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns),'Original changed during read')
    return dict(path=str(path.resolve()),bytes=len(data),sha256=hashlib.sha256(data).hexdigest())


def read(path):
    row = fp(path)
    data = Path(path).read_bytes()
    require(len(data) == row['bytes'] and hashlib.sha256(data).hexdigest() == row['sha256'],'JSON changed')
    def pairs(items):
        result = {}
        for key,value in items:
            require(key not in result,'Duplicate JSON key')
            result[key] = value
        return result
    def number(token):
        value = float(token)
        require(math.isfinite(value),'Nonfinite JSON')
        return value
    def constant(token):
        raise ValueError('Nonfinite JSON')
    return json.loads(data,object_pairs_hook=pairs,parse_float=number,parse_constant=constant)


class Archive:
    def __init__(self,root):
        self.root = Path(root).resolve()
        self.index = fp(self.root/'originals/index.json')
        rows = read(self.index['path'])['files']
        self.mapping = {}
        for row in rows:
            member = PurePosixPath(row['member'])
            require(not member.is_absolute() and '..' not in member.parts,'Invalid archive member')
            target = self.root/'originals'/row['member']
            actual = fp(target)
            require(all(actual[k] == row[k] for k in ('bytes','sha256')),'Archived original identity differs')
            require(row['remote_path'] not in self.mapping,'Duplicate original path')
            self.mapping[row['remote_path']] = dict(row,archive_path=str(target.resolve()))
        self.verified_files = len(rows)
        self.verified_bytes = sum(row['bytes'] for row in rows)

    def record(self,path):
        row = self.mapping[path]
        return dict(path=path,bytes=row['bytes'],sha256=row['sha256'])

    def local(self,path):
        return Path(self.mapping[path]['archive_path'])

    def json(self,path):
        return read(self.local(path))


def bench(text):
    result = collections.defaultdict(list)
    for line_no,line in enumerate(text.splitlines(),1):
        if not line.startswith('BENCH '):
            continue
        words = shlex.split(line)
        values = {}
        for word in words[2:]:
            if '=' in word:
                key,value = word.split('=',1)
                require(key not in values,'Duplicate BENCH field')
                values[key] = value
        result[words[1]].append(dict(values=values,line=line_no,raw=line))
    return dict(result)


def one(records,key):
    require(len(records.get(key,[])) == 1,'Exactly one '+key+' record required')
    return records[key][0]['values']


def events(text):
    result = {}
    for line_no,line in enumerate(text.splitlines(),1):
        match = EVENT.match(line)
        if match:
            key,count,count_ratio,seconds,time_ratio,flops,flops_ratio,messages,length,reductions = match.groups()
            require(key not in result,'Multiple stages/duplicate event unsupported')
            require(all(math.isfinite(float(value)) for value in match.groups()[1:]),'Nonfinite PETSc event')
            result[key] = dict(max_count=int(count),count_max_min_ratio=float(count_ratio),max_seconds=float(seconds),
                time_max_min_ratio=float(time_ratio),max_flops=float(flops),flops_max_min_ratio=float(flops_ratio),
                messages=float(messages),average_message_bytes=float(length),reductions=float(reductions),line=line_no,raw=line)
    require('KSPSolve' in result and 'PCSetUp' in result,'Missing PETSc event table')
    return result


def assignments(command):
    result = {}
    for token in command:
        if re.match(r'^[A-Za-z_][A-Za-z_0-9]*=',token):
            key,value = token.split('=',1)
            require(key not in result,'Duplicate forwarded environment assignment')
            result[key] = value
    return result


def describe(archive):
    terminal_record = read(archive.root/'terminal-result.json')
    job = str(terminal_record['job_id'])
    require(job in JOBS,'Only the three named closed experiments are in scope')
    final = archive.json(terminal_record['final']['path'])
    require(all(final.get(key) is True for key in ('passed','performance_qualified','runtime_contract_passed','numerical_and_original_evidence_acceptance')),
            'Original strict accepted final required')
    native = archive.json(terminal_record['native']['path'])['data']['successData']
    require(len(native) == 1 and str(native[0]['jobId']) == job and native[0]['state'] == 'SUCCEEDED' and
            native[0]['exitCode'] == native[0]['jobExitCode'] == 0,'Original native dual-zero terminal required')
    directory = final['selected_run']['recorded_run_directory']
    control = str(PurePosixPath(final['preparation']['path']).parent)
    public = {name:archive.json(directory+'/'+name+'.json') for name in ('run','result','launch-evidence')}
    run,result,launch = (public[name] for name in ('run','result','launch-evidence'))
    require(run['source']['commit'] == COMMIT and run['build']['receipt']['source_files']['sha256'] == NUM and
            launch.get('passed') is True and result.get('passed') is True,'Frozen source and successful recorded public execution required')
    require(launch['runtime_audit_seconds'] == 2 and launch['requested_ranks'] == 128 and len(launch['hosts']) == 1,'Same P128/two-second protocol required')
    records = bench(archive.local(directory+'/solve.log').read_text(encoding='utf-8'))
    event_rows = events(archive.local(directory+'/petsc.log').read_text(encoding='utf-8'))
    rows = launch['rank_records']
    require(sorted(row['rank'] for row in rows) == list(range(128)),'Incomplete main placements')
    topology = {}
    for row in rows:
        require(len(row['cpus']) == len(row['topology']) == 1,'Main rank not bound to one CPU')
        item = row['topology'][0]
        topology[row['rank']] = (row['host'],item['cpu'],item['socket'],item['core'])
    require(len({(item[0],item[2],item[3]) for item in topology.values()}) == 128,'Nonunique physical placement')
    samples = launch['runtime_rank_records']
    require({row['rank'] for row in samples if row['samples']} == set(range(128)),'Incomplete actual runtime ranks')
    for row in samples:
        for sample in row['samples']:
            require(len(sample['topology']) == 1,'Non-single-core runtime sample')
            item = sample['topology'][0]
            require((row['host'],item['cpu'],item['socket'],item['core']) == topology[row['rank']],'Runtime physical core changed')
    sample_times = [sample['time_ns'] for row in samples for sample in row['samples']]
    windows = []
    for path in archive.mapping:
        if path.startswith(directory+'/runtime-affinity-') and path.endswith('.json'):
            window = archive.json(path)
            windows.append(dict(original=archive.record(path),metadata={key:value for key,value in window.items() if key != 'ranks'},
                                envelopes=len(window['ranks']),samples=sum(len(row['samples']) for row in window['ranks'])))
    hardware = archive.json(control+'/execution/hardware-probe/result.json')
    require(hardware['passed'] and hardware['runtime_libraries_match'] and hardware['expected_cpu_class_matches'],'Original hardware observation incomplete')
    host = archive.json(control+'/execution/hardware-probe/worker-records/host-'+launch['hosts'][0]+'.json')
    require(len(host['libraries']) == 7 and host['profile_before']['sha256'] == host['profile_after']['sha256'],'Host library/profile witness incomplete')
    env = assignments(launch['command'])
    common_env = {key:value for key,value in env.items() if key not in ('DDCONF_RUN_DIR','DDCONF_SCHEDULER_JOB_ID')}
    linear = one(records,'linear')
    frozen = one(records,'frozen')
    memory = {row['values']['stage']:row['values'] for row in records['memory']}
    timing = dict(complete_frozen_KSPSolve_seconds=float(frozen['wall_s']),pre_post_hook_seconds=float(linear['wall_s']),
        outside_hook_but_inside_complete_seconds=float(frozen['wall_s'])-float(linear['wall_s']),
        assembly_seconds=float(one(records,'system')['assembly_s']),ready_seconds=float(one(records,'ready')['setup_s']),
        public_process_seconds=result['execution']['wall_seconds'],coarse_factor_subwindow_seconds=float(one(records,'coarse_factor')['wall_s']),
        first_full_PC_setup_seconds=None)
    rounded_callback_lines = [dict(line=i,raw=line) for i,line in enumerate(archive.local(directory+'/solve.log').read_text().splitlines(),1)
                              if re.search(r'\] I(?:Function|Jacobian) ',line)]
    return dict(job=job,run_id=run['run_id'],directory=directory,original_final=archive.record(terminal_record['final']['path']),
        original_native=archive.record(terminal_record['native']['path']),archive_index=archive.index,
        verified_archive_files=archive.verified_files,verified_archive_bytes=archive.verified_bytes,
        proofs={name:archive.record(directory+'/'+name) for name in ('run.json','result.json','solve.log','petsc.log','launch-evidence.json','options.txt')},
        source=run['source'],numerical_source=run['build']['receipt']['source_files'],binary=run['executable'],build=run['build']['sha256'],
        source_contract_identity=final['selected_run']['provenance']['identity'],inputs=run['inputs'],solver_argv=run['argv'],
        normalized_solver_argv=[word.replace(run['output'],'{RUN_OUTPUT}') for word in run['argv']],shared_configuration=run['shared_configuration_sha256'],
        timing=timing,linear=linear,mesh=one(records,'mesh'),system=one(records,'system'),asm=one(records,'asm'),
        construction_stages=records['construction_stage'],rounded_callback_lines=rounded_callback_lines,
        memory=memory,rc_graph=records['rc_graph_preallocation'],petsc_events=event_rows,
        host_environment=dict(hosts=launch['hosts'],runtime_seconds=launch['runtime_audit_seconds'],physical_topology=[dict(rank=rank,host=t[0],cpu=t[1],socket=t[2],core=t[3]) for rank,t in sorted(topology.items())],
            runtime_envelopes=len(samples),runtime_samples=sum(len(row['samples']) for row in samples),runtime_rank_count=128,
            recorded_runtime_windows=windows,recorded_sample_ns_range=[min(sample_times),max(sample_times)],
            recorded_sample_seconds_after_launcher_start=[(min(sample_times)-launch['started_ns'])/1.e9,(max(sample_times)-launch['started_ns'])/1.e9],
            observed_cpu_classes=hardware['observed_cpu_classes'],kernel_cpuset_status=hardware['isolation_evidence']['kernel_status'],
            isolation_policy=hardware['isolation_evidence']['policy'],profile_before=host['profile_before'],profile_after=host['profile_after'],
            host_ld_library_path=host['ld_library_path'],actual_host_seven_libraries=host['libraries'],
            forwarded_environment=env,common_forwarded_environment=common_env,actual_transport=launch['transport_environment_requested']['values'],
            petsc=launch['dependency']['actual_libpetsc'],mpiexec_stdout=launch['dependency']['mpiexec']['stdout']),
        original_strict_acceptance_recorded=True,new_formal_acceptance_granted=False)


def save(path,value):
    with Path(path).open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(value,stream,indent=2,ensure_ascii=False,allow_nan=False)
        stream.write('\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--closed',type=Path,action='append',required=True)
    parser.add_argument('--source-repository',type=Path,required=True)
    parser.add_argument('--petsc-itfunc',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    require(len(args.closed) == 3 and not args.output.exists(),'Three explicit closed archives and fresh output required')
    archives = [Archive(root) for root in args.closed]
    runs = sorted((describe(a) for a in archives),key=lambda row:row['job'])
    require({row['job'] for row in runs} == JOBS,'Exact three experiments required')
    args.output.mkdir(parents=True)
    sources = []
    for filename in ('src/fem/ns_exo_overlap_test.cxx','src/fem/centerline_pc.cxx'):
        data = subprocess.check_output(['git','-C',str(args.source_repository),'show',COMMIT+':'+filename])
        expected = next(row for row in runs[0]['numerical_source']['files'] if row['path'] == filename)
        require(len(data) == expected['bytes'] and hashlib.sha256(data).hexdigest() == expected['sha256'],'Git source differs from actual build closure')
        output = args.output/Path(filename).name
        with output.open('xb') as stream:
            stream.write(data)
        sources.append(dict(origin='git '+COMMIT+':'+filename,snapshot=fp(output)))
    itfunc = args.output/'petsc-itfunc.c'
    fp(args.petsc_itfunc)
    data = args.petsc_itfunc.read_bytes()
    require(b'PetscCall(KSPSetUp(ksp));' in data and b'PetscCall(KSPPreSolve(ksp, ksp->vec_rhs, ksp->vec_sol));' in data,'Unexpected archived PETSc source')
    with itfunc.open('xb') as stream:
        stream.write(data)
    sources.append(dict(origin='Previously archived configured PETSc source; source inference, no new process instrumentation',original=fp(args.petsc_itfunc),snapshot=fp(itfunc)))
    a = runs[0]
    comparisons,counts,differences = {},{},{}
    for b in runs[1:]:
        matched = {key:a[key] == b[key] for key in ('inputs','normalized_solver_argv','shared_configuration','numerical_source','mesh','asm')}
        matched.update(same_binary=a['binary']['sha256'] == b['binary']['sha256'],same_build=a['build'] == b['build'])
        for key in ('observed_cpu_classes','host_ld_library_path','actual_host_seven_libraries','common_forwarded_environment','actual_transport'):
            matched['same_'+key] = a['host_environment'][key] == b['host_environment'][key]
        require(all(matched.values()),'A declared matched workload/runtime property differs; inspect original records')
        comparisons[b['job']] = matched
        counts[b['job']] = dict(event_names_same=set(a['petsc_events']) == set(b['petsc_events']),
            same_max_count={key:a['petsc_events'][key]['max_count'] == b['petsc_events'].get(key,{}).get('max_count') for key in a['petsc_events']})
        differences[b['job']] = {key:dict(first_job=a['job'],compared_job=b['job'],first=a['timing'][key],compared=b['timing'][key],
            compared_minus_first=b['timing'][key]-a['timing'][key],ratio_compared_over_first=b['timing'][key]/a['timing'][key])
            for key in a['timing'] if type(a['timing'][key]) in (int,float) and a['timing'][key] > 0}
    summary = {key:dict(values_in_job_order=[r['timing'][key] for r in runs],count=3,
            minimum=min(r['timing'][key] for r in runs),median=statistics.median(r['timing'][key] for r in runs),
            maximum=max(r['timing'][key] for r in runs),scope='Descriptive three-sample summary only; no causal or distributional estimate')
        for key in a['timing'] if type(a['timing'][key]) in (int,float)}
    report = dict(schema_version=1,kind='ns_exo_closed_centerline_timing_comparison',passed=True,
        scope='Integrity-checked local original record comparison; no new solver/runtime qualification or causal performance attribution',
        runs=runs,matched_observed_properties=comparisons,
        all_PETSc_event_max_counts_same=all(c['event_names_same'] and all(c['same_max_count'].values()) for c in counts.values()),event_count_comparison=counts,
        differences_from_first=differences,three_sample_summary=summary,source_snapshots=sources,script=fp(__file__),
        findings=[
            'All three original accepted solves use48iterations and the same recorded inputs, normalized solver arguments, fine layout, ASM signature, CPU class and seven library witnesses.',
            'All three independent records are retained, including the slowest sample. Extra iterations do not explain these differences; host and unmeasured operating conditions are not causally controlled.',
            'KSPSetUp and KSPSetUpOnBlocks precede the application pre-solve timer and PETSc internal KSP_Solve event; the post-solve hook stops its timer before independent true-residual checks and reporting.',
            'Complete minus hook includes pre-hook setup/preamble and post-timer validation/reporting/epilogue. It is not an independently measured first PC setup duration.',
            'BENCH coarse_factor is the coarse branch subwindow after inner PCSetUp; it excludes preceding inner ASM setup and is not a total PC setup timer.',
            'PETSc MainStage event times are per-rank maxima of cumulative nested events with rounded printing. PCSetUp, PCApply, MatSolve, factorizations and reductions must not be summed as disjoint components.',
            'Recorded class/library equality does not measure CPU frequency, NUMA bandwidth, cache state, node load or exclusive network costs. The difference is not causally assigned to any of these.',
            'HWM values are since-process-start high-water marks at named complete stages, not live RSS or peak memory bandwidth.',
            'Runtime-affinity observations are finite startup samples. Different envelope/sample counts are preserved; they neither prove whole-solve continuous observation nor identify the cause of elapsed-time variation.'
        ],new_MPI=0,new_submissions=0,new_scheduler_queries=0)
    resolution = [dict(remote_path=row['remote_path'],archive_path=row['archive_path'],bytes=row['bytes'],sha256=row['sha256']) for archive in archives for row in archive.mapping.values()]
    save(args.output/'original-resolution-index.json',resolution)
    with (args.output/'timing.csv').open('x',encoding='utf-8',newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['window',*[r['job']+'_seconds' for r in runs],'2192667_minus_2192106','2192668_minus_2192106','median','scope'])
        for key,value in summary.items():
            writer.writerow([key,*value['values_in_job_order'],differences['2192667'][key]['compared_minus_first'],differences['2192668'][key]['compared_minus_first'],value['median'],'overlapping windows; not additive components'])
    with (args.output/'events.csv').open('x',encoding='utf-8',newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['event',*[r['job']+'_max_count' for r in runs],*[r['job']+'_max_seconds' for r in runs],*[r['job']+'_time_ratio' for r in runs],'scope'])
        for key in sorted(set.intersection(*(set(r['petsc_events']) for r in runs))):
            fields = [r['petsc_events'][key] for r in runs]
            writer.writerow([key,*[f['max_count'] for f in fields],*[f['max_seconds'] for f in fields],*[f['time_max_min_ratio'] for f in fields],'rounded per-rank maxima; cumulative nested MainStage event'])
    save(args.output/'comparison.json',report)
    print(json.dumps(dict(passed=True,report=fp(args.output/'comparison.json'),verified_files=sum(a.verified_files for a in archives),verified_bytes=sum(a.verified_bytes for a in archives),new_MPI=0,new_queries=0)))


if __name__ == '__main__':
    main()
