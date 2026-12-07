#!/usr/bin/env python3
"""One shared P4 Dawn MPI sampler regression; never submits or retries."""
import argparse
import json
import os
from pathlib import Path
import re
import signal
import socket
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE.parent / 'numerics'))
import rc_six_ts_bootstrap as io
from runtime_probe_processes import OwnedProcesses


def sources(index_path, expected):
    io.require(io.fp(index_path)['sha256'] == expected, 'Sampler SDK index changed')
    index = io.read(index_path)
    root = index_path.parent
    io.require(index['kind'] == 'ns_exo_dawn_sampler_sdk_index' and 0 < len(index['files']) <= 32,
               'Wrong bounded sampler SDK')
    result = []
    for row in index['files']:
        name = row['relative_path']
        io.require(not Path(name).is_absolute() and '..' not in Path(name).parts and '\\' not in name,
                   'Invalid sampler SDK relative path')
        io.require(not (root / name).is_symlink(), 'Sampler SDK symlink not allowed')
        value = io.fp(root / name)
        io.require(io.same(value, row), 'Sampler SDK source changed: ' + name)
        result.append(value)
    return dict(source_commit=index['source_commit'], files=result, source_index=io.fp(index_path))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source-index', 'build', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--source-index-sha256', required=True)
    parser.add_argument('--build-sha256', required=True)
    args = parser.parse_args()
    root, output = args.source_index.parent, args.output.absolute()
    io.require(output.is_relative_to(root / 'runs') and not output.exists() and
               not any(p.is_symlink() for p in (output, *output.parents)), 'Fresh local SDK output required')
    output.mkdir(parents=True)
    started = time.monotonic()
    value = dict(kind='ns_exo_dawn_sampler_platform_regression', passed=False, PDE_qualified=False,
                 performance_qualified=False, new_MPI_launches=0, default_runtime_audit_seconds=2,
                 host=socket.gethostname(), native_job_id=os.environ.get('SLURM_JOB_ID'))
    previous = signal.getsignal(signal.SIGALRM)
    def alarm(_n, _f):
        signal.setitimer(signal.ITIMER_REAL, 0)
        raise TimeoutError('Sampler regression original600s controller bound')
    signal.signal(signal.SIGALRM, alarm)
    signal.setitimer(signal.ITIMER_REAL, 600)
    try:
        io.require(os.environ.get('SLURM_JOB_ID', '').isdigit() and os.environ.get('SLURM_NTASKS') == '4' and
                   os.environ.get('SLURM_JOB_NUM_NODES') == '1' and os.environ.get('SLURM_CPUS_PER_TASK') == '1',
                   'Actual N1/P4/core1 Slurm allocation required')
        io.require(os.environ.get('DDCONF_RUNTIME_AUDIT_SECONDS', '2') == '2', 'Default2s must remain unchanged')
        os.environ['DDCONF_RUNTIME_AUDIT_SECONDS'] = '2'
        os.environ['DDCONF_EXPECT_NODES'] = '1'
        os.environ['DDCONF_THREADS'] = '1'
        value['source_before'] = sources(args.source_index, args.source_index_sha256)
        io.require(io.fp(args.build)['sha256'] == args.build_sha256, 'MPI probe build changed')
        built = io.read(args.build)
        io.require(built['passed'] is True, 'MPI probe was not compiled')
        probe = io.pin(built['binary'])
        io.pin(built['launcher'])
        io.pin(built['actual_libmpi'])
        io.pin(built['mpi_header'])
        value['build'] = io.fp(args.build)
        value['binary_before'] = probe
        launch_dir = output / 'launch'
        launch_dir.mkdir()
        os.environ['DDCONF_RUN_DIR'] = str(launch_dir)
        argv = [sys.executable, '-B', str(HERE / 'launch.py'), 'dawn', '4', probe['path']]
        value['new_MPI_launches'] = 1
        execution = io.invoke(OwnedProcesses, argv, root, output / 'MPI', 180, started + 600)
        value['execution'] = execution
        io.save(output / 'execution.json', execution)
        launch = io.read(launch_dir / 'launch-evidence.json')
        value['launch'] = io.fp(launch_dir / 'launch-evidence.json')
        resolved = []
        for line in launch['dependency']['ldd']['stdout'].splitlines():
            match = re.match(r'\s*libmpi\.so\S*\s+=>\s+(/\S+)', line)
            if match: resolved.append(match[1])
        io.require(len(resolved) == 1 and io.same(io.fp(resolved[0]), built['actual_libmpi']) and
                   io.same(io.fp(launch['dependency']['mpiexec']['argv'][0]), built['launcher']),
                   'Actual compute MPI library/launcher differs from verified MPICH build')
        io.require(execution['passed'] is True and execution['cleanup']['passed'] is True and launch['passed'] is True and
                   launch['launcher_exit'] == 0 and launch['actual_ranks'] == 4 and
                   launch['binding_check']['runtime_observed_ranks'] == [0, 1, 2, 3] and launch['binding_check']['passed'] is True and
                   launch['transport_environment_check']['passed'] is True and launch['hosts'] == [value['host']] and
                   str(launch['scheduler']['job_id']) == value['native_job_id'], 'Actual launcher/binding/transport regression failed')
        proof = launch['runtime_sampler_ownership']
        io.require(proof['passed'] is True and proof['mode'] == 'dawn-launcher-local-v1' and
                   proof['MPI_finished_ns'] == launch['finished_ns'] and proof['samplers'] and
                   all(r['returncode'] == 0 and r['cleanup']['passed'] for r in proof['samplers']), 'Sampler owner closure failed')
        records = {r['rank']: r for r in launch['rank_records']}
        envelopes = []
        batch = proof['owner_process_context']['cgroup']
        io.require(value['native_job_id'] in batch, 'Sampler owner actual job cgroup unavailable')
        for path in sorted(launch_dir.glob('runtime-affinity-*.json')):
            row = io.read(path)
            io.require(row['publication_completed'] is True and row['producer']['mode'] == proof['mode'] and
                       row['producer']['ppid'] == proof['owner_pid'] and row['producer']['process_context']['cgroup'] == batch,
                       'Sampler final producer is not its observed batch owner')
            for sample in row['ranks']:
                rank = records[sample['rank']]
                io.require(sample['pid'] == rank['pid'] and sample['process_start_ticks'] == rank['process_start_ticks'] and
                           sample['executable'] == rank['executable'] == probe['path'] and
                           sample['process_context']['cgroup'] == rank['process_context']['cgroup'] and
                           sample['process_context']['cgroup'] != batch and value['native_job_id'] in sample['process_context']['cgroup'],
                           'Observed numerical PID/lifetime/step cgroup identity differs')
            envelopes.append(dict(file=io.fp(path), **row))
        stdout = Path(execution['stdout']['path']).read_text()
        prefix = 'DDCONF_MPI_PROBE '
        mpi = [json.loads(line[len(prefix):]) for line in stdout.splitlines() if line.startswith(prefix)]
        io.require(len(mpi) == 4 and sorted(r['rank'] for r in mpi) == [0, 1, 2, 3] and
                   all(r['size'] == 4 and r['allreduce_sum'] == 6 and r['host'] == value['host'] for r in mpi),
                   'Actual MPI collective/identity output missing')
        value.update(actual_MPI=mpi, sampler_envelopes=envelopes, sampler_owner=proof,
                     MPI_wait_finished_ns=launch['finished_ns'], source_after=sources(args.source_index, args.source_index_sha256),
                     binary_after=io.pin(built['binary']))
        io.require(value['source_after'] == value['source_before'] and value['binary_after'] == value['binary_before'],
                   'Source/probe changed during actual regression')
        value['passed'] = True
    except BaseException as error:
        value['error'] = type(error).__name__ + ': ' + str(error)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        value['wall_seconds'] = time.monotonic() - started
        io.save(output / 'result.json', value)
    print(json.dumps(dict(passed=value['passed'], error=value.get('error'))))
    return 0 if value['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
