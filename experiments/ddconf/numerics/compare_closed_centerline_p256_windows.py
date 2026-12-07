#!/usr/bin/env python3
"""Compare only named closed RC P256 repeats, preserving sampling-policy groups.

Reuse the P128 original/JSON/BENCH/event parsers without changing that tool or
its fixed experiment set. This derives observations, never a new acceptance.
"""
import argparse
import collections
import csv
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import statistics
import subprocess

import compare_closed_centerline_windows as original

require, fp, read, bench, one, events, save = (
    original.require, original.fp, original.read, original.bench,
    original.one, original.events, original.save)
JOBS = {'2192384', '2192797', '2192799'}
BINARY = '21498cfc3c8f7166749f20d435e4c6c8385ec975671acce761140fef8ccdbf83'
BUILD = '231a00aa8e4fdf8a637cc7094743f35466427d8d2b740d0d8717b4aef1500797'
PETSC = '48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502'


def real(value):
    value = float(value)
    require(math.isfinite(value), 'Finite observed number required')
    return value


def archived_ref(archive, ref):
    actual = archive.record(ref['path'])
    require(all(actual[k] == ref[k] for k in ('bytes', 'sha256')), 'Terminal reference differs from archived original')
    return archive.json(ref['path'])


def forwarded(command):
    require(command.count('/usr/bin/env') == 1, 'Explicit forwarded env command required')
    words = []
    for word in command[command.index('/usr/bin/env')+1:]:
        if not re.match(r'^[A-Za-z_][A-Za-z_0-9]*=', word):
            break
        words.append(word)
    require(words, 'Forwarded assignments missing')
    # Do not misclassify drun's earlier -R core=1 as an environment variable.
    return original.assignments(words)


def runtime_observations(launch, windows, ranks=256):
    require(launch.get('passed') is True and launch['requested_ranks'] == ranks
            and launch['actual_ranks'] == ranks and len(launch['hosts']) == 2,
            'Closed P256/two-host launch required')
    require(type(launch['runtime_audit_seconds']) in (int, float), 'Numeric original sampling policy required')
    duration = real(launch['runtime_audit_seconds'])
    require(0 < duration <= 120, 'Positive bounded original sampling policy required')
    rows = launch['rank_records']
    require(all(type(row['rank']) is int for row in rows)
            and sorted(row['rank'] for row in rows) == list(range(ranks)), 'Incomplete main placements')
    topology = {}
    for row in rows:
        require(len(row['cpus']) == len(row['topology']) == 1, 'Non-single-core main placement')
        item = row['topology'][0]
        require(row['cpus'] == [item['cpu']], 'Placement cpu/topology disagree')
        topology[row['rank']] = (row['host'], item['cpu'], item['socket'], item['core'])
    counts = collections.Counter(t[0] for t in topology.values())
    require(set(counts) == set(launch['hosts']) and all(n == 128 for n in counts.values())
            and len({(t[0], t[2], t[3]) for t in topology.values()}) == ranks,
            'Two hosts with128 distinct physical cores each required')
    samples = launch['runtime_rank_records']
    require({row['rank'] for row in samples if row['samples']} == set(range(ranks)), 'Incomplete sampled ranks')
    times = []
    for row in samples:
        require(type(row['rank']) is int and row['rank'] in topology, 'Out-of-range runtime rank')
        for sample in row['samples']:
            require(type(sample['time_ns']) is int and sample['time_ns'] > 0
                    and len(sample['topology']) == len(sample['cpus']) == 1,
                    'Invalid runtime sample')
            item = sample['topology'][0]
            require(sample['cpus'] == [item['cpu']]
                    and (row['host'], item['cpu'], item['socket'], item['core']) == topology[row['rank']],
                    'Runtime physical binding differs from original placement')
            times.append(sample['time_ns'])
    canonical = lambda items: collections.Counter(json.dumps(row, sort_keys=True) for row in items)
    raw_rows = []
    observed = []
    for ref, window in windows:
        require(window['host'] in counts and window['ranks'], 'Unknown/empty raw runtime host file')
        require(all(row['host'] == window['host'] for row in window['ranks']), 'Raw file mixes hosts')
        require(len({row['rank'] for row in window['ranks']}) == len(window['ranks']), 'Duplicate rank within raw file')
        raw_rows.extend(window['ranks'])
        ts = [sample['time_ns'] for row in window['ranks'] for sample in row['samples']]
        require(ts, 'Raw runtime file has no actual sample')
        observed.append(dict(original=ref, host=window['host'],
            metadata={k:v for k,v in window.items() if k != 'ranks'},
            envelopes=len(window['ranks']), sampled_ranks=len({row['rank'] for row in window['ranks'] if row['samples']}),
            samples=len(ts), observed_sample_ns_range=[min(ts), max(ts)],
            observed_span_seconds=(max(ts)-min(ts))/1.e9,
            sample_seconds_after_launcher_start=[(min(ts)-launch['started_ns'])/1.e9, (max(ts)-launch['started_ns'])/1.e9],
            scope='Range of recorded samples in this original file; not continuous monitoring or whole-solve CPU measurement'))
    require(canonical(raw_rows) == canonical(samples), 'Original runtime files differ from merged launcher envelopes')
    return dict(hosts=launch['hosts'], configured_runtime_seconds=duration,
        rank_count=ranks, ranks_per_host=dict(counts), physical_topology=[
            dict(rank=rank, host=t[0], cpu=t[1], socket=t[2], core=t[3]) for rank,t in sorted(topology.items())],
        runtime_envelopes=len(samples), runtime_samples=len(times), runtime_rank_count=ranks,
        recorded_runtime_files=observed, raw_and_merged_envelopes_identical=True,
        recorded_sample_ns_range=[min(times), max(times)],
        sample_seconds_after_launcher_start=[(min(times)-launch['started_ns'])/1.e9, (max(times)-launch['started_ns'])/1.e9],
        scope='Finite startup observations. File splits and overlapping envelopes are retained, never added as independent measurement durations.')


def timing(records, result):
    frozen, linear = one(records, 'frozen'), one(records, 'linear')
    total, hook = real(frozen['wall_s']), real(linear['wall_s'])
    require(total >= hook > 0 and linear['passed'] == '1'
            and real(linear['true_residual']) <= real(linear['target']), 'Original true residual/timing invalid')
    return dict(complete_frozen_KSPSolve_seconds=total, pre_post_hook_seconds=hook,
        outside_hook_but_inside_complete_seconds=total-hook,
        assembly_seconds=real(one(records, 'system')['assembly_s']), ready_seconds=real(one(records, 'ready')['setup_s']),
        public_process_seconds=real(result['execution']['wall_seconds']),
        coarse_factor_subwindow_seconds=real(one(records, 'coarse_factor')['wall_s']),
        first_full_PC_setup_seconds=None)


def describe(archive):
    terminal = read(archive.root/'terminal-result.json')
    job = str(terminal['job_id'])
    require(job in JOBS and terminal.get('passed') is True, 'Named closed accepted P256 experiment required')
    final = archived_ref(archive, terminal['final'])
    require(all(final.get(k) is True for k in ('passed', 'performance_qualified', 'runtime_contract_passed',
            'numerical_and_original_evidence_acceptance')), 'Original strict acceptance missing')
    native = archived_ref(archive, terminal['native'])['data']['successData']
    require(len(native) == 1 and str(native[0]['jobId']) == job and native[0]['state'] == 'SUCCEEDED'
            and native[0]['exitCode'] == native[0]['jobExitCode'] == 0, 'Original native dual-zero terminal missing')
    directory = final['selected_run']['recorded_run_directory']
    control = str(PurePosixPath(final['preparation']['path']).parent)
    run, result, launch = (archive.json(directory+'/'+name+'.json') for name in ('run', 'result', 'launch-evidence'))
    require(run['source']['commit'] == original.COMMIT and run['build']['receipt']['source_files']['sha256'] == original.NUM
            and run['executable']['sha256'] == BINARY and run['build']['sha256'] == BUILD
            and launch['dependency']['actual_libpetsc']['sha256'] == PETSC
            and result.get('passed') is True, 'Exact RC v4 source/build/binary/PETSc execution required')
    records = bench(archive.local(directory+'/solve.log').read_text(encoding='utf-8'))
    event_rows = events(archive.local(directory+'/petsc.log').read_text(encoding='utf-8'))
    raw_windows = [(archive.record(p), archive.json(p)) for p in sorted(archive.mapping)
        if p.startswith(directory+'/runtime-affinity-') and p.endswith('.json')]
    runtime = runtime_observations(launch, raw_windows)
    hardware = archive.json(control+'/execution/hardware-probe/result.json')
    require(all(hardware.get(k) is True for k in ('passed', 'runtime_libraries_match', 'expected_cpu_class_matches')),
            'Original hardware witness incomplete')
    hosts = {}
    for hostname in launch['hosts']:
        path = control+'/execution/hardware-probe/worker-records/host-'+hostname+'.json'
        host = archive.json(path)
        require(host['host'] == hostname and host.get('passed') is True and len(host['libraries']) == 7
                and all(host['profile_before'][k] == host['profile_after'][k] for k in ('bytes','sha256')),
                'Each actual host must have one complete original library/profile witness')
        hosts[hostname] = dict(original=archive.record(path), libraries=host['libraries'],
            profile_before=host['profile_before'], profile_after=host['profile_after'],
            ld_library_path=host['ld_library_path'])
    witness = next(iter(hosts.values()))
    require(all(h['libraries'] == witness['libraries'] and h['ld_library_path'] == witness['ld_library_path']
            and h['profile_before'] == witness['profile_before'] for h in hosts.values()), 'Within-run actual host runtime differs')
    env = forwarded(launch['command'])
    identity = dict(inputs=run['inputs'], normalized_solver_argv=[word.replace(run['output'], '{RUN_OUTPUT}') for word in run['argv']],
        shared_configuration=run['shared_configuration_sha256'], numerical_source=run['build']['receipt']['source_files'],
        binary_sha256=BINARY, build_sha256=BUILD, petsc_sha256=PETSC,
        mesh=one(records, 'mesh'), asm=one(records, 'asm'), observed_cpu_classes=hardware['observed_cpu_classes'],
        host_ld_library_path=witness['ld_library_path'], actual_host_seven_libraries=witness['libraries'],
        profile=witness['profile_before'], common_forwarded_environment={k:v for k,v in env.items()
            if k not in ('DDCONF_RUN_DIR', 'DDCONF_SCHEDULER_JOB_ID')},
        actual_transport=launch['transport_environment_requested']['values'],
        mpiexec_stdout=launch['dependency']['mpiexec']['stdout'])
    runtime.update(host_witnesses=hosts, observed_cpu_classes=hardware['observed_cpu_classes'],
        kernel_cpuset_status=hardware['isolation_evidence']['kernel_status'], isolation_policy=hardware['isolation_evidence']['policy'],
        forwarded_environment=env, actual_transport=identity['actual_transport'], actual_libpetsc=launch['dependency']['actual_libpetsc'])
    return dict(job=job, run_id=run['run_id'], directory=directory, original_final=archive.record(terminal['final']['path']),
        original_native=archive.record(terminal['native']['path']), archive_index=archive.index,
        verified_archive_files=archive.verified_files, verified_archive_bytes=archive.verified_bytes,
        proofs={name:archive.record(directory+'/'+name) for name in ('run.json','result.json','solve.log','petsc.log','launch-evidence.json','options.txt')},
        source=run['source'], identity=identity, timing=timing(records, result), linear=one(records, 'linear'),
        system=one(records, 'system'), construction_stages=records['construction_stage'],
        all_observed_BENCH_records=records,
        memory={row['values']['stage']:row['values'] for row in records['memory']},
        rc_graph=records['rc_graph_preallocation'], petsc_events=event_rows, host_environment=runtime,
        rounded_callback_lines=[dict(line=i,raw=line) for i,line in enumerate(
            archive.local(directory+'/solve.log').read_text(encoding='utf-8').splitlines(),1) if re.search(r'\] I(?:Function|Jacobian) ',line)],
        krylov_monitor_lines=[dict(line=i,raw=line) for i,line in enumerate(
            archive.local(directory+'/solve.log').read_text(encoding='utf-8').splitlines(),1)
            if re.search(r'^\s*\d+\s+KSP Residual norm\b',line)],
        original_strict_acceptance_recorded=True, new_formal_acceptance_granted=False)


def compare(runs):
    require(2 <= len(runs) <= 3 and len({r['job'] for r in runs}) == len(runs)
            and {r['job'] for r in runs} <= JOBS, 'Two or three unique named P256 closed records required')
    runs = sorted(runs, key=lambda r:r['job'])
    matches = {b['job']:{k:runs[0]['identity'][k] == b['identity'][k] for k in runs[0]['identity']} for b in runs[1:]}
    grouped = collections.defaultdict(list)
    for row in runs:
        key = json.dumps(dict(identity=row['identity'], configured_runtime_seconds=row['host_environment']['configured_runtime_seconds']), sort_keys=True)
        grouped[key].append(row)
    groups = []
    for key, members in sorted(grouped.items(), key=lambda item:item[1][0]['job']):
        first = members[0]
        summary = {name:dict(values_in_job_order=[r['timing'][name] for r in members], count=len(members),
            minimum=min(r['timing'][name] for r in members), median=statistics.median(r['timing'][name] for r in members),
            maximum=max(r['timing'][name] for r in members)) for name in first['timing'] if type(first['timing'][name]) in (int,float)}
        differences = {b['job']:{k:dict(first=first['timing'][k], compared=b['timing'][k],
            compared_minus_first=b['timing'][k]-first['timing'][k], ratio_compared_over_first=b['timing'][k]/first['timing'][k])
            for k in summary if first['timing'][k] > 0} for b in members[1:]}
        names = set.intersection(*(set(r['petsc_events']) for r in members))
        counts = {name:[r['petsc_events'][name]['max_count'] for r in members] for name in sorted(names)}
        groups.append(dict(jobs=[r['job'] for r in members], configured_runtime_seconds=first['host_environment']['configured_runtime_seconds'],
            identity_sha256=hashlib.sha256(key.encode()).hexdigest(), timing_summary=summary,
            differences_from_first=differences, event_max_counts=counts,
            all_event_names_and_max_counts_same=all(set(r['petsc_events']) == set(first['petsc_events']) for r in members)
                and all(len(set(v)) == 1 for v in counts.values()),
            scope='Only this exact recorded workload/runtime identity and requested sampling duration; descriptive closed repeats, no causal inference'))
    return dict(runs=runs, matched_observed_properties=matches, groups_by_recorded_policy_and_workload=groups,
        grouping_note='Different requested durations or observed workload/runtime identities are never pooled. Raw files/sample spans remain separate observations inside each run.')


def source_snapshots(args, runs):
    sources = []
    for name in ('src/fem/ns_exo_overlap_test.cxx', 'src/fem/centerline_pc.cxx'):
        data = subprocess.check_output(['git', '-C', str(args.source_repository), 'show', original.COMMIT+':'+name])
        expected = next(r for r in runs[0]['identity']['numerical_source']['files'] if r['path'] == name)
        require(len(data) == expected['bytes'] and hashlib.sha256(data).hexdigest() == expected['sha256'], 'Git source differs from original build')
        p = args.output/Path(name).name
        with p.open('xb') as f:f.write(data)
        sources.append(dict(origin='git '+original.COMMIT+':'+name, snapshot=fp(p)))
    fp(args.petsc_itfunc)
    data = args.petsc_itfunc.read_bytes()
    require(b'PetscCall(KSPSetUp(ksp));' in data and b'PetscCall(KSPPreSolve(ksp, ksp->vec_rhs, ksp->vec_sol));' in data,
            'Expected archived PETSc source required')
    p = args.output/'petsc-itfunc.c'
    with p.open('xb') as f:f.write(data)
    sources.append(dict(origin='Previously archived PETSc source; source inference only', original=fp(args.petsc_itfunc), snapshot=fp(p)))
    return sources


def tables(output, report):
    runs = report['runs']
    with (output/'timing.csv').open('x', encoding='utf-8', newline='') as f:
        w = csv.writer(f);w.writerow(['window', *[r['job']+'_seconds' for r in runs], 'scope'])
        for key in runs[0]['timing']:
            w.writerow([key, *[r['timing'][key] for r in runs], 'overlapping windows; not additive or cross-policy pooled'])
    with (output/'events.csv').open('x', encoding='utf-8', newline='') as f:
        w=csv.writer(f);w.writerow(['event', *[r['job']+'_max_count' for r in runs], *[r['job']+'_max_seconds' for r in runs],
            *[r['job']+'_time_max_min_ratio' for r in runs], 'scope'])
        for key in sorted(set.intersection(*(set(r['petsc_events']) for r in runs))):
            rows = [r['petsc_events'][key] for r in runs]
            w.writerow([key, *[r['max_count'] for r in rows], *[r['max_seconds'] for r in rows],
                *[r['time_max_min_ratio'] for r in rows], 'rounded cumulative nested per-rank maxima; not additive'])


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--closed', type=Path, action='append', required=True)
    p.add_argument('--source-repository', type=Path, required=True)
    p.add_argument('--petsc-itfunc', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    args=p.parse_args();require(not args.output.exists(), 'Fresh derived output required');args.output.mkdir(parents=True)
    try:
        require(2 <= len(args.closed) <= 3, 'Two or three explicit archives required')
        archives=[original.Archive(root) for root in args.closed]
        report=compare([describe(a) for a in archives])
        report.update(schema_version=1, kind='ns_exo_closed_P256_centerline_timing_comparison', passed=True,
            scope='Local integrity-checked derivation only; original success is cited, no new performance/runtime qualification or causal attribution',
            source_snapshots=source_snapshots(args, report['runs']), script=fp(__file__), reused_parser=fp(original.__file__),
            findings=[
                'Complete KSPSolve and pre/post-hook timers overlap; their difference is not an isolated first PC setup measurement.',
                'KSPSetUp/SetUpOnBlocks precede the pre-solve hook. Post-hook timer ends before independent residual checks/reporting.',
                'coarse_factor is a coarse branch subwindow, excluding the earlier inner ASM setup.',
                'PETSc MainStage events are rounded per-rank maxima of cumulative nested windows; do not sum them or assign their differences to network/one factor.',
                'Configured startup sampling duration is a grouping variable. Every raw file and sample range is retained; these finite observations do not continuously monitor the long solve.',
                'Class/library equality does not observe frequency, NUMA bandwidth, cache state, load or exclusive communication cost.',
                'Stage HWM is since-start process high water; sum-HWM is not simultaneous node RSS.'
            ], new_MPI=0, new_submissions=0, new_scheduler_queries=0)
        save(args.output/'original-resolution-index.json', [dict(remote_path=p, archive_path=r['archive_path'], bytes=r['bytes'], sha256=r['sha256'])
            for a in archives for p,r in a.mapping.items()])
        tables(args.output, report);save(args.output/'comparison.json', report)
        print(json.dumps(dict(passed=True, report=fp(args.output/'comparison.json'), verified_files=sum(a.verified_files for a in archives),
            verified_bytes=sum(a.verified_bytes for a in archives), new_MPI=0, new_queries=0)))
    except Exception as error:
        save(args.output/'failure.json', dict(passed=False, error_type=type(error).__name__, error=str(error),
            new_MPI=0, new_submissions=0, new_scheduler_queries=0))
        raise


if __name__ == '__main__':
    main()
