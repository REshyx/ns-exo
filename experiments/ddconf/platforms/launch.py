#!/usr/bin/env python3
"""Launch only inside a real allocation and retain observed MPI placement."""
import collections
import hashlib
import json
import math
import os
import re
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from rank_wrapper import process_context, atomic_json, read_record
import transport_env
import local_sampler_owner


def capture(argv, env=None, cwd=None):
    start = time.monotonic()
    try:
        process = subprocess.run(argv, capture_output=True, text=True, timeout=30, env=env, cwd=cwd)
        return {'argv': argv, 'exit': process.returncode,
                'stdout': process.stdout[:50000], 'stderr': process.stderr[:10000],
                'wall_seconds': time.monotonic() - start}
    except (OSError, subprocess.TimeoutExpired) as error:
        return {'argv': argv, 'error': str(error)}


def fingerprint(path):
    start = time.monotonic()
    path = Path(path)
    if not path.is_file():
        return {'path': str(path), 'exists': False}
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return {'path': str(path), 'resolved_path': str(path.resolve()), 'exists': True,
            'sha256': digest.hexdigest(), 'bytes': path.stat().st_size,
            'wall_seconds': time.monotonic() - start}


def dependency_fingerprints():
    root = Path(os.environ.get('PETSC_DIR', '/nonexistent'))
    arch = os.environ.get('PETSC_ARCH', '')
    prefix = root / arch if arch else root
    return {'petscconf': fingerprint(prefix / 'include/petscconf.h'),
            'petscvariables': fingerprint(prefix / 'lib/petsc/conf/petscvariables'),
            'libpetsc': fingerprint(prefix / 'lib/libpetsc.so')}


def actual_petsc(ldd):
    matches = []
    for line in ldd.get('stdout', '').splitlines():
        if re.search(r'\blibpetsc[^\s]*\.so', line):
            match = re.search(r'=>\s+(/\S+)\s+\(', line)
            if match:
                matches.append(match.group(1))
    if ldd.get('exit') != 0 or len(matches) != 1:
        return {'source': 'ldd', 'exists': False, 'path': None, 'resolved_path': None,
                'error': 'ldd did not resolve exactly one PETSc shared library'}
    result = fingerprint(matches[0])
    result['source'] = 'ldd'
    if not result['exists']:
        result['error'] = 'PETSc path reported by ldd does not exist'
    return result


def physical_keys(record):
    topology = record.get('topology')
    if (not isinstance(topology, list) or not topology or
            any(not isinstance(item, dict) or any(type(item.get(key)) is not int or item[key] < 0 for key in ('socket', 'core')) for item in topology)):
        return None
    keys = {(item['socket'], item['core']) for item in topology}
    if not keys or any(None in key for key in keys):
        return None
    return keys


def record_problem(path, message, journal, deadline):
    last = next((r for r in reversed(journal) if r['path'] == str(path)), {})
    size = last.get('bytes')
    if size is None:
        try: size = Path(path).stat().st_size
        except OSError: pass
    raise ValueError('%s path=%s bytes=%s deadline_monotonic=%.6f' % (message, path, size, deadline))


def collect_records(output, ranks, duration, evidence, wait_seconds=15.):
    """One global visibility budget, independent of MPI rank count.

    Historical rank records without runtime_monitor remain readable. Their
    existing windows are all checked, and positive-duration physical coverage
    is still required. Explicit duration=0 retains the diagnostic no-sampler
    contract; it supplies no runtime coverage or performance qualification.
    """
    deadline = time.monotonic()+wait_seconds
    journal = evidence.setdefault('record_reads', [])
    records = evidence.setdefault('rank_records', [])
    expected = [output / 'rank-placement' / ('rank-%06d.json' % rank) for rank in range(ranks)]
    for rank, path in enumerate(expected):
        row = read_record(path, deadline, journal)
        if (row.get('schema_version') != 1 or type(row.get('rank')) is not int or row['rank'] != rank or
                not isinstance(row.get('host'), str) or re.fullmatch(r'[A-Za-z0-9_.-]+', row['host']) is None):
            record_problem(path, 'invalid/misnumbered rank placement', journal, deadline)
        records.append(row)
    extra = set((output / 'rank-placement').glob('rank-*.json'))-set(expected)
    if extra: record_problem(sorted(extra)[0], 'unexpected rank placement file', journal, deadline)
    required = set()
    for row in records:
        monitor = row.get('runtime_monitor')
        if monitor is None: continue  # Legacy producer schema, not inferred completion.
        window = monitor.get('window') if isinstance(monitor, dict) else None
        if (not isinstance(window, str) or not window.isdigit() or len(window) > 32 or
                monitor.get('schema_version') != 1 or type(monitor.get('seconds')) not in (int, float) or
                monitor['seconds'] != duration or duration <= 0):
            record_problem(output / 'rank-placement' / ('rank-%06d.json' % row['rank']), 'invalid runtime window declaration', journal, deadline)
        name = 'runtime-affinity-%s-%s.json' % (row['host'], window)
        if monitor.get('file') != name: record_problem(name, 'runtime window path is not its exact local basename', journal, deadline)
        required.add(output / name)
    coverage, paths, first_pass = set(), [], True
    while True:
        if not first_pass and time.monotonic() >= deadline:
            raise ValueError('runtime affinity coverage/completion missing paths=%s observed_ranks=%s requested_ranks=%s bytes=%s deadline_monotonic=%.6f' %
                             ([str(p) for p in paths], sorted(coverage), ranks, sum(r.get('bytes') or 0 for r in journal), deadline))
        first_pass = False
        paths = sorted(set(output.glob('runtime-affinity-*.json')) | required)
        runtime, complete = [], True
        for path in paths:
            value = read_record(path, deadline, journal)
            if (value.get('schema_version') != 1 or value.get('host') not in {row['host'] for row in records} or
                    not isinstance(value.get('ranks'), list)):
                record_problem(path, 'invalid runtime affinity envelope', journal, deadline)
            if 'publication_completed' in value:
                if type(value['publication_completed']) is not bool: record_problem(path, 'invalid runtime completion field', journal, deadline)
                complete = complete and value['publication_completed']
            for row in value['ranks']:
                if (not isinstance(row, dict) or type(row.get('rank')) is not int or not 0 <= row['rank'] < ranks or
                        row.get('host') != value['host'] or not isinstance(row.get('samples'), list) or
                        not row['samples'] or not all(isinstance(sample, dict) for sample in row['samples'])):
                    record_problem(path, 'invalid/missing runtime rank samples', journal, deadline)
                runtime.append(row)
        if sum(r.get('read_bytes', 0) for r in journal) > 256*1024**2 or sum(r.get('attempts', 0) for r in journal) > 8192:
            raise ValueError('bounded record collection cumulative read budget exceeded')
        coverage = {row['rank'] for row in runtime}
        if duration <= 0 or coverage == set(range(ranks)) and complete:
            evidence['runtime_record_collection'] = {'wait_limit_seconds': wait_seconds,
                'declared_window_files': [str(p) for p in sorted(required)], 'read_window_files': [str(p) for p in paths],
                'observed_ranks': sorted(coverage), 'legacy_without_window_declaration': any('runtime_monitor' not in row for row in records),
                'sampling_explicitly_disabled': duration <= 0, 'all_observed_windows_retained': True}
            return records, runtime
        if time.monotonic() >= deadline:
            raise ValueError('runtime affinity coverage/completion missing paths=%s observed_ranks=%s requested_ranks=%s bytes=%s deadline_monotonic=%.6f' %
                             ([str(p) for p in paths], sorted(coverage), ranks, sum(r.get('bytes') or 0 for r in journal), deadline))
        time.sleep(min(.05, max(0., deadline-time.monotonic())))


def allocation(platform, ranks):
    if platform == 'szcs':
        if not os.environ.get('CCS_JOB_ID'):
            raise ValueError('szcs launch requires a Donau compute allocation (CCS_JOB_ID)')
        path = Path(os.environ.get('CCS_ALLOC_FILE', '/nonexistent'))
        if not path.is_file():
            raise ValueError('szcs launch requires readable CCS_ALLOC_FILE')
        text = path.read_text()
        hosts = []
        allocation_slots = {}
        allocation_replicas = {}
        slots = 0
        for line in text.splitlines():
            fields = line.split()
            if not fields or fields[0].startswith('#'):
                continue
            if len(fields) < 2 or not fields[1].isdigit():
                raise ValueError('Unrecognized CCS_ALLOC_FILE row: %r' % line)
            hosts.append(fields[0])
            slots += int(fields[1])
            allocation_slots[fields[0]] = allocation_slots.get(fields[0], 0) + int(fields[1])
            if len(fields) > 2 and fields[2].isdigit():
                allocation_replicas[fields[0]] = allocation_replicas.get(fields[0], 0) + int(fields[2])
        if ranks > slots:
            raise ValueError('Requested ranks exceed allocated CPU slots')
        return {'kind': 'donau', 'job_id': os.environ['CCS_JOB_ID'],
                'allocation_path': str(path), 'allocation_text': text,
                'allocation_sha256': hashlib.sha256(text.encode()).hexdigest(),
                'allocated_hosts': hosts, 'allocated_cpu_slots': slots,
                'slots_per_host': allocation_slots,
                'replicas_per_host': allocation_replicas,
                'launcher_process_context': process_context(),
                'launcher_initial_cpus': sorted(os.sched_getaffinity(0)),
                'donau_affinity_path': os.environ.get('DONAU_AFFINITY_FILE')}
    if platform == 'dawn':
        if not os.environ.get('SLURM_JOB_ID'):
            raise ValueError('dawn launch requires a Slurm compute allocation')
        slots = int(os.environ.get('SLURM_NTASKS', '0'))
        if not slots or ranks > slots:
            raise ValueError('Requested ranks exceed SLURM_NTASKS')
        host_result = capture(['scontrol', 'show', 'hostnames', os.environ.get('SLURM_JOB_NODELIST', '')])
        hosts = host_result.get('stdout', '').split()
        return {'kind': 'slurm', 'job_id': os.environ['SLURM_JOB_ID'],
                'allocated_hosts': hosts, 'allocated_cpu_slots': slots,
                'hostnames_command': host_result}
    return {'kind': 'local', 'allocated_hosts': [socket.gethostname()],
            'allocated_cpu_slots': len(os.sched_getaffinity(0))}


def validate(records, ranks, scheduler, runtime):
    errors = []
    ids = [record['rank'] for record in records]
    if sorted(ids) != list(range(ranks)):
        errors.append('observed ranks do not equal requested rank IDs')
    observed_hosts = sorted({record['host'] for record in records})
    allowed = {host.split('.')[0] for host in scheduler.get('allocated_hosts', [])}
    if any(host.split('.')[0] not in allowed for host in observed_hosts):
        errors.append('observed rank ran outside allocated hosts')
    seen = {}
    initial = {}
    for record in records:
        keys = physical_keys(record)
        if keys is None or len(keys) != 1:
            errors.append('rank %s does not have exactly one observed physical core' % record['rank'])
            continue
        key = (record['host'], next(iter(keys)))
        if key in seen:
            errors.append('ranks %s and %s share a physical core' % (seen[key], record['rank']))
        seen[key] = record['rank']
        initial[record['rank']] = (record['host'], keys)
    for entry in runtime:
        for sample in entry['samples']:
            keys = physical_keys(sample)
            if keys is None or len(keys) != 1:
                errors.append('runtime rank %s lost single-core binding' % entry['rank'])
            elif entry['rank'] in initial and (entry.get('host', initial[entry['rank']][0]), keys) != initial[entry['rank']]:
                errors.append('runtime rank %s moved away from its assigned physical core' % entry['rank'])
    return {'passed': not errors, 'errors': errors, 'observed_hosts': observed_hosts,
            'physical_cores_unique': not any('share a physical core' in item for item in errors),
            'runtime_observed_ranks': sorted({entry['rank'] for entry in runtime if entry['samples']})}


def main():
    if len(sys.argv) < 4:
        raise SystemExit('usage: launch.py PLATFORM RANKS EXECUTABLE [ARGS...]')
    platform, ranks, executable = sys.argv[1], int(sys.argv[2]), str(Path(sys.argv[3]).resolve())
    if ranks < 1 or platform not in ('local', 'dawn', 'szcs'):
        raise SystemExit('invalid platform or rank count')
    if int(os.environ.get('DDCONF_THREADS', '1')) != 1:
        raise SystemExit('this verified launcher requires one compute thread per rank')
    output = Path(os.environ['DDCONF_RUN_DIR']).resolve()
    if not output.is_dir():
        raise SystemExit('DDCONF_RUN_DIR must be an existing fresh run directory')
    evidence_path = output / 'launch-evidence.json'
    if evidence_path.exists() or (output / 'rank-placement').exists():
        raise SystemExit('launcher evidence already exists; refusing overwrite')
    evidence = {'schema_version': 1, 'platform': platform, 'requested_ranks': ranks,
                'status': 'preflight', 'actual_ranks': 0, 'hosts': [], 'rank_records': []}
    rc = 2
    sampler_env_owned = False
    try:
        if not os.access(executable, os.X_OK):
            raise ValueError('executable is absent or not executable')
        scheduler = allocation(platform, ranks)
        evidence['scheduler'] = scheduler
        evidence['transport_scope'] = transport_env.validate_scope(platform, scheduler['allocated_hosts'])
        os.environ['DDCONF_SCHEDULER_JOB_ID'] = str(scheduler.get('job_id', 'local'))
        launcher = shutil.which(os.environ.get('DDCONF_MPIEXEC', 'mpiexec'))
        if not launcher:
            raise ValueError('MPI launcher not found')
        version = capture([launcher, '--version'])
        openmpi = 'Open MPI' in version.get('stdout', '') or 'OpenRTE' in version.get('stdout', '')
        if platform == 'szcs' and not openmpi:
            raise ValueError('szcs requires the verified HMPI/Open MPI stack')
        evidence['dependency'] = {'PETSC_DIR': os.environ.get('PETSC_DIR'),
                                  'PETSC_ARCH': os.environ.get('PETSC_ARCH'),
                                  'platform_env': os.environ.get('NS_EXO_PLATFORM_ENV'),
                                  'mpiexec': version, 'ldd': capture(['ldd', executable])}
        evidence['dependency'].update(dependency_fingerprints())
        evidence['dependency']['actual_libpetsc'] = actual_petsc(evidence['dependency']['ldd'])
        duration = float(os.environ.get('DDCONF_RUNTIME_AUDIT_SECONDS', '2'))
        if not math.isfinite(duration) or duration < 0:
            raise ValueError('runtime affinity duration must be finite and nonnegative')
        # Every rank must declare the same runtime window. Ranks that start a few
        # hundred microseconds apart would otherwise declare windows that no
        # sampler owns (one sampler per host is elected per window), and a healthy
        # run fails the coverage check with missing paths.
        window = str(time.time_ns() // max(1, int(max(duration, 0.2) * 1e9)))
        os.environ['DDCONF_RUNTIME_WINDOW'] = window
        evidence['runtime_window'] = window
        evidence['runtime_audit_seconds'] = duration
        forward = ('PATH', 'LD_LIBRARY_PATH', 'OPAL_PREFIX', 'DDCONF_RUN_DIR', 'DDCONF_THREADS',
                   'DDCONF_SCHEDULER_JOB_ID', 'DDCONF_RUNTIME_AUDIT_SECONDS', 'DDCONF_RUNTIME_WINDOW', 'OMP_NUM_THREADS',
                   'OMP_DYNAMIC', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS', 'BLAS_NUM_THREADS')
        forward = tuple(dict.fromkeys(forward + tuple(transport_env.forwarded_keys())))
        forward = tuple(dict.fromkeys(forward + tuple(k for k in os.environ if k.startswith(('UCX_', 'OMPI_MCA_')))))
        evidence['transport_environment_requested'] = transport_env.snapshot(stage='controller_forward_request')
        manager = os.environ.get('DDCONF_SZCS_PLM', 'pmix') if platform == 'szcs' else None
        if manager is not None and manager not in ('pmix', 'donau', 'rsh'):
            raise ValueError('DDCONF_SZCS_PLM must be pmix, donau or rsh')
        command = [launcher, '-n', str(ranks)]
        if manager == 'pmix':
            drun = shutil.which('drun')
            if not drun:
                raise ValueError('Donau drun is missing inside the allocation')
            nodes = int(os.environ.get('DDCONF_EXPECT_NODES', str(len(scheduler['allocated_hosts']))))
            ppn = max(scheduler['replicas_per_host'].values(), default=max(scheduler['slots_per_host'].values()))
            distribution = os.environ.get('DDCONF_DRUN_DISTRIBUTION', 'block:cyclic')
            command = [drun, '-N', str(ranks), '-nn', str(nodes), '-rpn', str(ppn), '-mpi', 'pmix',
                       '-R', 'core=1', '-cpu-bind', 'core', '-distribution', distribution, '-v', '/usr/bin/env']
            command += ['%s=%s' % (key, os.environ[key]) for key in forward if key in os.environ]
            evidence['process_manager'] = 'drun-pmix'
            evidence['process_manager_reason'] = 'Donau job-step PMIx launch with typed-core allocation and binding'
        elif openmpi:
            command += ['--nooversubscribe', '--bind-to', 'core', '--map-by', 'slot']
            if platform == 'szcs':
                hostfile = output / 'mpi-hostfile.txt'
                with hostfile.open('x') as stream:
                    for host, slots in scheduler['slots_per_host'].items():
                        stream.write('%s slots=%d max_slots=%d\n' % (host, slots, slots))
                command += ['--hostfile', str(hostfile), '--mca', 'ras', 'donau', '--mca', 'plm', manager]
                evidence['process_manager'] = manager
                evidence['process_manager_reason'] = 'explicit diagnostic or fallback request'
            for variable in forward:
                if variable in os.environ:
                    command += ['-x', variable]
        else:
            command += ['-bind-to', 'core']
            if platform == 'dawn':
                command += ['-launcher', 'slurm']
        command += [sys.executable, str(Path(__file__).with_name('rank_wrapper.py')),
                    executable] + sys.argv[4:]
        evidence['command'] = command
        local_sampler = local_sampler_owner.eligible(platform, scheduler, duration)
        if local_sampler_owner.ENVIRONMENT in os.environ:
            raise ValueError('runtime sampler ownership is launcher-selected, not a caller override')
        if local_sampler:
            os.environ[local_sampler_owner.ENVIRONMENT] = local_sampler_owner.MODE
            sampler_env_owned = True
            # MPICH/Hydra inherits the environment; Open MPI requires explicit
            # forwarding. rank_wrapper still execs the exact numerical PID.
            if openmpi:
                insertion = command.index(sys.executable)
                command[insertion:insertion] = ['-x', local_sampler_owner.ENVIRONMENT]
            evidence['command'] = command
        evidence['started_ns'] = time.time_ns()
        evidence['status'] = 'running'
        print('DDCONF_MPI_LAUNCH ' + json.dumps(command), flush=True)
        if local_sampler:
            rc, sampler = local_sampler_owner.run(command, output, socket.gethostname(), ranks, duration, evidence)
            if not sampler['passed']:
                raise ValueError('same-host runtime sampler closure failed: ' + sampler.get('error', 'owned cleanup failed'))
        else:
            rc = subprocess.call(command, stdin=subprocess.DEVNULL)
        evidence['launcher_exit'] = rc
        evidence.setdefault('finished_ns', time.time_ns())
        record_wait = float(os.environ.get('DDCONF_RECORD_VISIBILITY_SECONDS', '15'))
        if not math.isfinite(record_wait) or not 0 <= record_wait <= 120:
            raise ValueError('record visibility retry wait must be finite and in [0,120] seconds')
        evidence['record_visibility_wait_seconds'] = record_wait
        records, runtime = collect_records(output, ranks, evidence['runtime_audit_seconds'], evidence, record_wait)
        evidence['rank_records'] = records
        evidence['transport_environment_check'] = transport_env.validate(records, evidence['transport_environment_requested'])
        evidence['actual_ranks'] = len(records)
        evidence['hosts'] = sorted({record['host'] for record in records})
        evidence['ranks_per_host'] = dict(collections.Counter(record['host'] for record in records))
        evidence['runtime_rank_records'] = runtime
        job_id = str(scheduler.get('job_id', ''))
        membership = {str(record['rank']): bool(job_id and job_id in
                      (record.get('process_context', {}).get('cgroup') or '')) for record in records}
        evidence['scheduler_containment'] = {
            'rank_job_cgroup_membership': membership,
            'all_observed_ranks_in_job_cgroup': bool(records) and all(membership.values()),
            'interpretation': 'Job ID membership is an observed path check, not proof of exclusive cores. Inspect effective cpuset masks and submission exclusivity.'}
        evidence['binding_check'] = validate(records, ranks, scheduler, runtime)
        requested_nodes = int(os.environ.get('DDCONF_EXPECT_NODES', '0'))
        if requested_nodes and len(evidence['hosts']) != requested_nodes:
            evidence['binding_check']['passed'] = False
            evidence['binding_check']['errors'].append('observed host count differs from DDCONF_EXPECT_NODES')
        evidence['status'] = 'passed' if rc == 0 and evidence['binding_check']['passed'] and evidence['transport_environment_check']['passed'] else 'failed'
        evidence['passed'] = evidence['status'] == 'passed'
        evidence['checks'] = {'launcher_exit_zero': rc == 0,
                              'rank_count_matches': len(records) == ranks,
                              'binding_passed': evidence['binding_check']['passed'],
                              'transport_environment_delivered': evidence['transport_environment_check']['passed']}
        if evidence['status'] == 'failed' and rc == 0:
            rc = 3
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, subprocess.SubprocessError) as error:
        evidence['status'] = 'failed'
        evidence['passed'] = False
        evidence['error'] = str(error)
        if rc == 0: rc = 3
        print('DDCONF_LAUNCH_ERROR ' + str(error), file=sys.stderr)
    finally:
        if sampler_env_owned:
            os.environ.pop(local_sampler_owner.ENVIRONMENT, None)
        # Aggregate metadata can legitimately exceed one rank/window's cap at
        # P1024/P2048. Stream it to a private inode, retaining atomic publication.
        atomic_json(evidence_path, evidence, max_bytes=None)
    return rc


if __name__ == '__main__':
    raise SystemExit(main())
