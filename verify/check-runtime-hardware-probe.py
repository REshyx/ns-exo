#!/usr/bin/env python3
"""Independent bounded parser/collector negatives and owned cleanup; no MPI."""
import argparse
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'experiments/ddconf'))
from runtime_probe_common import (CPU_NAMES, cpu_class, integer_environment,
                                  optional_local_environment, parse_cpuinfo, validate)
from runtime_probe_processes import OwnedProcesses


RAW = {'CPU implementer': '0x48', 'CPU part': '0xd01', 'CPU variant': '0x0',
       'CPU architecture': '8', 'CPU revision': '0', 'Features': 'fp asimd aes sha2'}


def fp(path, digest='a'):
    return {'path': path, 'resolved_path': path, 'bytes': 7, 'sha256': digest * 64}



def fixture(ranks=4, nodes=2, observation=False):
    sources = {'worker': fp('/sdk/worker.py')}
    inputs = {'profile': fp('/profile.sh'), 'loader_review': fp('/loader.json'), 'app_executable': fp('/app/ns_fem')}
    libs = {'libk%d.so' % k: fp('/kml/gcc/lib/neon/libk%d.so' % k) for k in range(7)}
    config = {'schema_version': 2, 'witness_protocol': 'host-exclusive-election-v1',
              'isolation_policy': 'kernel_effective_cpuset_v1', 'ranks': ranks, 'nodes': nodes,
              'scheduler_job_id': '42', 'config_sha256': 'c' * 64, 'ucx_tls': 'tcp,sm,self',
              'source_fingerprints': sources, 'inputs': inputs, 'libraries': libs,
              'petsc_soname': 'libpetsc.so.3', 'petsc_ldd_path': '/petsc/libpetsc.so.3',
              'observation_only': observation, 'expected_cpu_class': cpu_class(RAW)}
    launch = {'passed': True, 'status': 'passed', 'actual_ranks': ranks, 'launcher_exit': 0,
              'scheduler': {'kind': 'donau', 'job_id': '42'},
              'scheduler_containment': {'all_observed_ranks_in_job_cgroup': True},
              'process_manager': 'drun-pmix', 'binding_check': {'passed': True},
              'transport_environment_check': {'passed': True}, 'rank_records': [],
              'hosts': ['host%d' % k for k in range(nodes)]}
    rows, witnesses, elections = [], [], []
    pernode = ranks // nodes
    for rank in range(ranks):
        host, local, pid = 'host%d' % (rank // pernode), None, 1000 + rank
        cpu = (rank % pernode) * 2
        winner = (rank + 1) % pernode == 0  # Deliberately last global rank, not local 0.
        election = fp('/probe/election-%s.json' % host)
        launch['rank_records'].append({'rank': rank, 'host': host, 'local_rank': local, 'pid': pid, 'cpus': [cpu],
                                      'mpi_rank_environment': {'PMIX_RANK': str(rank)},
                                      'topology': [{'cpu': cpu, 'socket': 0, 'core': rank % pernode}],
                                      'transport_environment': {'schema_version': 1, 'stage': 'after_launcher_before_exec',
                                                               'values': {'UCX_TLS': 'tcp,sm,self'}}})
        rows.append({'schema_version': 2, 'kind': 'ns_exo_runtime_probe_rank', 'witness_protocol': config['witness_protocol'],
                     'passed': True, 'rank': rank, 'host': host, 'local_rank': local, 'pid': pid,
                     'local_rank_environment': {}, 'election_path': election['path'], 'election_won': winner,
                     'ld_library_path': '/kml/gcc/lib/neon:/petsc',
                     'config_sha256': config['config_sha256'], 'config_after_sha256': config['config_sha256'],
                     'source_before': copy.deepcopy(sources), 'source_after': copy.deepcopy(sources),
                     'inputs_before': copy.deepcopy(inputs), 'inputs_after': copy.deepcopy(inputs), 'cpus': [cpu], 'cpus_after': [cpu],
                     'cpu_records': [{'cpu': cpu, 'raw': {key: RAW[name] for key, name in CPU_NAMES.items()}, 'class': cpu_class(RAW)}],
                     'transport_environment': {'UCX_TLS': 'tcp,sm,self'},
                     'process_context': {'status_masks': {'Cpus_allowed_list': str(cpu), 'Mems_allowed_list': '0-1'},
                                         'cgroup': '0::/job42', 'cpuset_files': {'/cgroup/cpuset.cpus.effective': '0-31'}}})
        if winner:
            elections.append({'fingerprint': election, 'record': {'schema_version': 2, 'kind': 'ns_exo_runtime_probe_host_election',
                              'witness_protocol': config['witness_protocol'], 'rank': rank, 'host': host, 'pid': pid,
                              'config_sha256': config['config_sha256']}})
            ldd = '\n'.join('%s => %s (0x1)' % (name, value['path']) for name, value in libs.items())
            ldd += '\nlibpetsc.so.3 => /petsc/libpetsc.so.3 (0x1)\n'
            witnesses.append({'schema_version': 2, 'kind': 'ns_exo_runtime_probe_host_witness',
                              'witness_protocol': config['witness_protocol'], 'passed': True, 'rank': rank,
                              'local_rank': local, 'host': host, 'pid': pid, 'election': copy.deepcopy(election),
                              'ld_library_path': '/kml/gcc/lib/neon:/petsc', 'config_sha256': config['config_sha256'],
                              'app_before': copy.deepcopy(inputs['app_executable']), 'app_after': copy.deepcopy(inputs['app_executable']),
                              'profile_before': copy.deepcopy(inputs['profile']), 'profile_after': copy.deepcopy(inputs['profile']),
                              'libraries': copy.deepcopy(libs), 'ldd': {'exit_code': 0, 'stdout': ldd}})
    return config, launch, rows, witnesses, elections


def native_fixture():
    args = list(fixture()); config = args[0]
    config['isolation_policy'] = 'native_exclusive_allocation_v1'
    config['native_capture_mode'] = 'in_allocation_cli_v1'
    submission = {'job_id': '42', 'status': 'submitted', 'exclusive': True, 'resource_kind': 'core',
                  'reserved_cores_per_rank': 1, 'requested_ranks': 4, 'requested_nodes': 2, 'memory_mb_per_rank': 1024}
    raw = {'data': {'successData': [{'jobId': '42', 'state': 'RUNNING', 'exclusive': True, 'resGroups': [
           {'replica': 4, 'nnodes': '2', 'ntasksPerNode': 2, 'affinityRequest': ['core[count=1]'],
            'resReq': {'mem': 1024, 'affResource': {'core': 1}}, 'resAlloc': {'cpu': 1, 'mem': 1024},
            'nodeResUsages': [{'execNode': 'host0'}, {'execNode': 'host1'}]}]}]}}
    config['inputs']['native_submission'] = fp('/submission.json')
    config['inputs']['native_observation'] = fp('/probe/native/observation.json')
    for row in args[2]:
        row['process_context']['cpuset_files'] = {}
        row['process_context']['read_errors'] = {'/cgroup/cpuset.cpus.effective': 'Permission denied'}
        for key in ('native_submission', 'native_observation'):
            row['inputs_before'][key] = copy.deepcopy(config['inputs'][key]); row['inputs_after'][key] = copy.deepcopy(config['inputs'][key])
    observation = {'schema_version': 2, 'kind': 'ns_exo_native_allocation_observation', 'passed': True,
                   'capture_mode': 'in_allocation_cli_v1',
                   'job_id': '42', 'state': 'RUNNING', 'exclusive': True, 'resource_kind': 'core', 'core_per_rank': 1,
                   'ranks': 4, 'nodes': 2, 'ranks_per_host': {'host0': 2, 'host1': 2}, 'hosts': ['host0', 'host1'],
                   'memory_mb_per_rank': 1024, 'submission': fp('/submission.json'),
                   'raw_djob': fp('/probe/native/native.stdout'), 'submission_snapshot': fp('/probe/native/submission.json'),
                   'allocation_file_observed': fp('/allocation'), 'allocation_snapshot': fp('/probe/native/allocation.txt'),
                   'capture_execution': fp('/probe/native/capture-execution.json')}
    return (*args, observation, raw, submission, 'host0 2 2\nhost1 2 2\n')

def check(output):
    results = []
    def reject(name, mutate, qualification=False):
        args = copy.deepcopy(fixture())
        mutate(*args[:4])
        row = validate(*args)
        assert not row['hardware_qualification_passed'], (name, row)
        if not qualification:
            assert not row['passed'], (name, row)
        results.append({'name': name, 'passed': True})
    for p, n in ((1, 1), (4, 1), (4, 2), (8, 2)):
        row = validate(*fixture(p, n))
        assert row['passed'] and row['hardware_observed'] and row['runtime_libraries_match'] and row['homogeneous_hardware']
        results.append({'name': 'complete-%d-ranks-%d-hosts' % (p, n), 'passed': True})
    reject('missing-rank', lambda c, l, r, w: r.pop())
    reject('duplicate-rank', lambda c, l, r, w: r.__setitem__(1, copy.deepcopy(r[0])))
    reject('invalid-native-local-rank', lambda c, l, r, w: r[0].__setitem__('local_rank', -1))
    reject('duplicate-local-rank', lambda c, l, r, w: r[1].__setitem__('local_rank', 0))
    reject('forged-normalized-class', lambda c, l, r, w: r[0]['cpu_records'][0]['class'].__setitem__('part', '0xd22'))
    reject('missing-part', lambda c, l, r, w: r[0]['cpu_records'][0]['raw'].pop('part'))
    def mixed(c, l, r, w):
        r[0]['cpu_records'][0]['raw']['part'] = '0xd22'
        r[0]['cpu_records'][0]['class']['part'] = '0xd22'
    reject('coherent-mixed-cpu-class', mixed)
    args = copy.deepcopy(fixture(observation=True)); args[0]['expected_cpu_class'] = None; mixed(*args[:4])
    observed = validate(*args)
    assert observed['passed'] and observed['hardware_observed'] and not observed['homogeneous_hardware']
    assert not observed['hardware_qualification_passed']
    results.append({'name': 'mixed-observation-does-not-qualify-homogeneous', 'passed': True})
    reject('wrong-expected-class', lambda c, l, r, w: c['expected_cpu_class'].__setitem__('part', '0xd22'))
    reject('affinity-changed', lambda c, l, r, w: r[0].__setitem__('cpus_after', [19]))
    reject('duplicate-bound-cpu', lambda c, l, r, w: r[1].__setitem__('cpus', r[0]['cpus']))
    reject('duplicate-physical-core', lambda c, l, r, w: l['rank_records'][1].__setitem__('topology', [{'cpu': 2, 'socket': 0, 'core': 0}]))
    reject('missing-physical-topology', lambda c, l, r, w: l['rank_records'][0].pop('topology'))
    reject('outside-cpuset', lambda c, l, r, w: r[0]['process_context'].__setitem__('cpuset_files', {'/x/cpuset.cpus.effective': '5-8'}))
    reject('unknown-cpuset', lambda c, l, r, w: r[0]['process_context'].__setitem__('cpuset_files', {}))
    reject('worker-transport-drift', lambda c, l, r, w: r[0]['transport_environment'].__setitem__('UCX_TLS', 'sm,self'))
    reject('launcher-transport-drift', lambda c, l, r, w: l['rank_records'][0]['transport_environment']['values'].__setitem__('UCX_TLS', None))
    reject('profile-drift', lambda c, l, r, w: r[0]['inputs_after']['profile'].__setitem__('sha256', 'b' * 64))
    reject('worker-source-drift', lambda c, l, r, w: r[0]['source_after']['worker'].__setitem__('bytes', 9))
    reject('config-drift', lambda c, l, r, w: r[0].__setitem__('config_after_sha256', 'bad'))
    reject('wrong-allocation', lambda c, l, r, w: l['scheduler'].__setitem__('job_id', '43'))
    reject('worker-outside-job-cgroup', lambda c, l, r, w: r[0]['process_context'].__setitem__('cgroup', '0::/job420'))
    reject('original-job-containment-unproven', lambda c, l, r, w: l['scheduler_containment'].__setitem__('all_observed_ranks_in_job_cgroup', False))
    reject('missing-host-witness', lambda c, l, r, w: w.pop())
    reject('duplicate-host-witness', lambda c, l, r, w: w.append(copy.deepcopy(w[0])))
    reject('foreign-host-witness', lambda c, l, r, w: w[0].__setitem__('host', 'foreign'))
    reject('nonleader-host-witness', lambda c, l, r, w: w[0].__setitem__('local_rank', 1))
    reject('KML-content-drift', lambda c, l, r, w: w[0]['libraries']['libk0.so'].__setitem__('sha256', 'b' * 64))
    reject('KML-path-drift', lambda c, l, r, w: w[0]['libraries']['libk0.so'].__setitem__('path', '/sve/libk0.so'))
    reject('missing-library', lambda c, l, r, w: w[0]['libraries'].pop('libk0.so'))
    reject('app-binary-drift', lambda c, l, r, w: w[0]['app_after'].__setitem__('sha256', 'b' * 64))
    reject('PETSc-ldd-path-drift', lambda c, l, r, w: w[0]['ldd'].__setitem__('stdout', w[0]['ldd']['stdout'].replace('/petsc/libpetsc', '/other/libpetsc')))
    reject('launcher-failed', lambda c, l, r, w: l.__setitem__('passed', False))
    reject('nonzero-launcher-exit', lambda c, l, r, w: l.__setitem__('launcher_exit', 2))
    reject('original-binding-failed', lambda c, l, r, w: l['binding_check'].__setitem__('passed', False))
    reject('launcher-rank-missing', lambda c, l, r, w: l['rank_records'].pop())
    reject('host-count-mismatch', lambda c, l, r, w: l['hosts'].append('foreign'))
    reject('PID-differs-from-exec', lambda c, l, r, w: r[0].__setitem__('pid', 98765))
    reject('rank-LD-differs-from-host', lambda c, l, r, w: r[0].__setitem__('ld_library_path', '/other'))
    reject('two-election-winners', lambda c, l, r, w: r[0].__setitem__('election_won', True))
    reject('SDK001-record-rejected', lambda c, l, r, w: r[0].__setitem__('schema_version', 1))
    for name, mutate in [
        ('missing-election', lambda a: a[4].pop()),
        ('duplicate-election', lambda a: a[4].append(copy.deepcopy(a[4][0]))),
        ('wrong-owner-PID', lambda a: a[4][0]['record'].__setitem__('pid', 999)),
        ('wrong-owner-config', lambda a: a[4][0]['record'].__setitem__('config_sha256', 'bad')),
        ('witness-election-FP-drift', lambda a: a[3][0]['election'].__setitem__('sha256', 'b' * 64)),
    ]:
        a = copy.deepcopy(fixture()); mutate(a); result = validate(*a)
        assert not result['passed'] and not result['runtime_libraries_match'], name
        results.append({'name': name, 'passed': True})
    # Unknown kernel visibility is not a mixed CPU class and does not qualify
    # under the default strict policy. Observation-only remains diagnostic.
    a = copy.deepcopy(fixture())
    for row in a[2]: row['process_context']['cpuset_files'] = {}
    result = validate(*a)
    assert not result['passed'] and result['cpu_class_status'] == 'homogeneous'
    assert result['homogeneous_hardware'] and result['kernel_cpuset']['status'] == 'unknown_unreadable'
    a[0]['observation_only'] = True; a[0]['expected_cpu_class'] = None
    result = validate(*a)
    assert result['passed'] and not result['hardware_qualification_passed']
    results.append({'name': 'unknown-kernel-not-mixed-not-default-qualified', 'passed': True})
    a = native_fixture(); result = validate(*a)
    assert result['passed'] and result['hardware_qualification_passed'] and result['homogeneous_hardware']
    assert result['kernel_cpuset']['status'] == 'unknown_unreadable' and result['isolation_evidence']['passed']
    assert result['main_cpu_coverage_required']
    results.append({'name': 'explicit-native-policy-retains-kernel-unknown', 'passed': True})
    for name, mutate in [
        ('native-not-exclusive', lambda a: a[6]['data']['successData'][0].__setitem__('exclusive', False)),
        ('native-wrong-job', lambda a: a[6]['data']['successData'][0].__setitem__('jobId', '43')),
        ('native-wrong-P', lambda a: a[6]['data']['successData'][0]['resGroups'][0].__setitem__('replica', 3)),
        ('native-core-not-one', lambda a: a[7].__setitem__('reserved_cores_per_rank', 2)),
        ('native-stale-terminal', lambda a: a[6]['data']['successData'][0].__setitem__('state', 'SUCCEEDED')),
        ('native-missing-proof', lambda a: a[5].pop('raw_djob')),
        ('native-typed-raw-disagree', lambda a: a[5].__setitem__('hosts', ['foreign'])),
        ('native-cannot-override-mask', lambda a: a[2][0]['process_context'].__setitem__('cpuset_files', {'/x/cpuset.cpus': '17'})),
    ]:
        a = list(copy.deepcopy(native_fixture())); mutate(a); result = validate(*a)
        assert not result['passed'] and not result['hardware_qualification_passed'], name
        results.append({'name': name, 'passed': True})
    text = '\n\n'.join('processor : %d\n' % cpu + '\n'.join('%s : %s' % item for item in RAW.items()) for cpu in (0, 2, 9)).encode()
    assert [r['cpu'] for r in parse_cpuinfo(text, [9, 2])] == [2, 9]
    for name, data, affinity in [('cpu-not-present', text, [8]), ('duplicate-processor', text + b'\n\n' + text, [2]),
                                 ('missing-cpu-field', text.replace(b'CPU part : 0xd01', b''), [2]),
                                 ('oversized-cpuinfo', b'x' * (8 * 1024**2 + 1), [0])]:
        try:
            parse_cpuinfo(data, affinity)
        except ValueError:
            results.append({'name': name, 'passed': True})
        else:
            raise AssertionError(name)
    assert optional_local_environment({}) == (None, {})
    for environment in ({}, {'PMIX_RANK': '0', 'PMI_RANK': '1'}):
        try:
            integer_environment(('PMIX_RANK', 'PMI_RANK'), environment)
        except ValueError:
            results.append({'name': 'missing-or-conflicting-GLOBAL-rank-env', 'passed': True})
        else:
            raise AssertionError(environment)
    # Actual concurrent O_EXCL election, without MPI and without hashing KML.
    election = output / 'atomic-election.json'
    code = ('import json,os,sys;sys.path.insert(0,%r);from runtime_probe_common import save_new\n'
            'try:\n save_new(%r,{"rank":int(sys.argv[1]),"pid":os.getpid()});print("won")\n'
            'except FileExistsError:\n print("lost")\n') % (str(Path(__file__).resolve().parents[1] / 'experiments/ddconf'), str(election))
    contenders = [subprocess.Popen([sys.executable, '-c', code, str(rank)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                  for rank in range(4)]
    outcomes = [process.communicate(timeout=10) for process in contenders]
    assert all(process.returncode == 0 for process in contenders)
    assert sum(stdout.strip() == b'won' for stdout, _ in outcomes) == 1
    owner = json.loads(election.read_text())
    assert contenders[owner['rank']].pid == owner['pid']
    results.append({'name': 'four-real-process-exclusive-election-one-owner', 'passed': True})
    cleanup = {'executed': False, 'reason': 'requires Linux /proc'}
    if Path('/proc/self/stat').is_file():
        directory = output / 'cleanup'; directory.mkdir()
        child = 'import pathlib,time;time.sleep(3);pathlib.Path(%r).write_text("orphan")' % str(directory / 'orphan')
        parent = 'import subprocess,sys,time;subprocess.Popen([sys.executable,"-c",%r],start_new_session=True);time.sleep(20)' % child
        process = subprocess.Popen([sys.executable, '-c', parent], start_new_session=True)
        owned = OwnedProcesses(process.pid)
        for _ in range(8):
            owned.snapshot(); time.sleep(0.05)
        assert len(owned.known) >= 2
        cleanup = owned.stop(process)
        assert cleanup['passed'] and not cleanup['remaining_running']
        assert not (directory / 'orphan').exists()
        cleanup['executed'] = True
        results.append({'name': 'nested-new-session-owned-descendants-cleaned', 'passed': True})
    return {'schema_version': 1, 'kind': 'ns_exo_runtime_probe_independent_fixtures', 'passed': True,
            'scope': 'Synthetic CPU parsing/collector rejection and local owned-process cleanup only; no MPI or compute observation.',
            'checks': results, 'count': len(results), 'owned_cleanup': cleanup}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    result = check(args.output)
    with (args.output / 'result.json').open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(result, stream, indent=2); stream.write('\n')
    print(json.dumps({'passed': True, 'count': result['count'], 'owned_cleanup_executed': result['owned_cleanup']['executed']}))


if __name__ == '__main__':
    main()
