"""Own same-host Dawn samplers outside the MPI job step, retaining exec ranks.

Only the batch launcher creates these children. It never wraps a numerical
rank or moves a process/cgroup. Completion still requires the original final
publication and actual executable samples. All waits are conditional/bounded.
"""
import math
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time

from rank_wrapper import atomic_json, process_context, read_record

MODE = 'dawn-launcher-local-v1'
ENVIRONMENT = 'DDCONF_RUNTIME_SAMPLER_OWNER'


def eligible(platform, scheduler, duration, hostname=None):
    hosts = scheduler.get('allocated_hosts', [])
    return (platform == 'dawn' and duration > 0 and len(hosts) == 1 and
            hosts[0].split('.')[0] == (hostname or socket.gethostname()).split('.')[0])


def owned_class():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from runtime_probe_processes import OwnedProcesses
    return OwnedProcesses


def run(command, output, host, ranks, seconds, evidence, poll_seconds=.02, grace_seconds=2.):
    """Return the actual MPI launcher status and a separate sampler proof.

    finished_ns is captured immediately after MPI wait, before sampler joins.
    A sampler failure cannot convert a nonzero MPI result to success. A zero
    MPI result with incomplete sampling is rejected by launch.py as before.
    """
    if (not math.isfinite(seconds) or seconds <= 0 or not 0 < poll_seconds <= .1 or
            not 0 < grace_seconds <= 5 or os.environ.get(ENVIRONMENT) != MODE):
        raise ValueError('Invalid same-host sampler ownership contract')
    output = Path(output)
    Owned = owned_class()
    result = {'mode': MODE, 'owner_pid': os.getpid(), 'owner_process_context': process_context(),
              'host': host, 'requested_seconds': seconds, 'samplers': [], 'discovery_reads': [],
              'passed': False, 'solver_exec_identity_unchanged': True,
              'scope': 'Conditional sampler closure outside the same-host MPI step; not numerical solve time'}
    evidence['runtime_sampler_ownership'] = result
    samplers, discovered, process, owner, rc, interrupted = {}, set(), None, None, None, []
    old_handlers = {}
    forwarded = []
    start = time.monotonic()
    cleanup = {'passed': True, 'remaining_running': []}

    def forward(number, _frame):
        interrupted.append((number, time.monotonic()))
        # Do not kill the observable parent from inside a Python signal handler
        # before the normal loop snapshots its still-owned descendants.

    def service_signals():
        if len(forwarded) == len(interrupted):
            return
        if owner is not None:
            owner.snapshot()
        # MPI receives the same signal. Do not replace its normal/failure
        # return code with an artificial successful wrapper exit.
        for number, _ in interrupted[len(forwarded):]:
            for child in ([process] if process else []) + [item['process'] for item in samplers.values()]:
                if child.poll() is None:
                    child.send_signal(number)
            forwarded.append(number)

    def discover():
        for path in sorted((output / 'rank-placement').glob('rank-*.json')):
            if path.name in discovered:
                continue
            row = read_record(path, time.monotonic(), result['discovery_reads'])
            rank = row.get('rank')
            monitor = row.get('runtime_monitor', {})
            window = monitor.get('window')
            if (type(rank) is not int or not 0 <= rank < ranks or path.name != 'rank-%06d.json' % rank or
                    row.get('host') != host or monitor.get('owner') != MODE or
                    monitor.get('seconds') != seconds or monitor.get('schema_version') != 1 or
                    not isinstance(window, str) or re.fullmatch(r'[0-9]{1,32}', window) is None or
                    monitor.get('file') != 'runtime-affinity-%s-%s.json' % (host, window) or
                    row.get('scheduler_job_id') != os.environ.get('DDCONF_SCHEDULER_JOB_ID') or
                    type(row.get('process_start_ticks')) is not int or row['process_start_ticks'] <= 0):
                raise ValueError('Same-host sampler discovery identity/window differs: ' + str(path))
            discovered.add(path.name)
            if window in samplers:
                continue
            stdout = output / ('runtime-sampler-%s-%s.stdout' % (host, window))
            stderr = output / ('runtime-sampler-%s-%s.stderr' % (host, window))
            argv = [sys.executable, str(Path(__file__).with_name('runtime_affinity.py')),
                    str(output), host, str(seconds), window]
            with stdout.open('xb') as out, stderr.open('xb') as err:
                # Inherit the batch launcher's group/cgroup. srun's task-step
                # cleanup therefore does not own this sampler. Its rank
                # executable remains exactly the exec PID recorded earlier.
                child = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=out, stderr=err)
            item = {'window': window, 'process': child, 'owner': Owned(child.pid),
                    'deadline': time.monotonic() + min(seconds, 10) + grace_seconds,
                    'record': {'window': window, 'pid': child.pid, 'argv': argv,
                               'stdout': str(stdout), 'stderr': str(stderr), 'started_ns': time.time_ns()}}
            samplers[window] = item
            result['samplers'].append(item['record'])

    try:
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            old_handlers[number] = signal.signal(number, forward)
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL)
        owner = Owned(process.pid)
        snapshot_at = 0.
        while True:
            discover()
            service_signals()
            now = time.monotonic()
            if now >= snapshot_at:
                owner.snapshot()
                snapshot_at = now + .1
            if interrupted and now - interrupted[0][1] >= grace_seconds:
                raise InterruptedError('MPI sampler owner signal cleanup deadline')
            try:
                rc = process.wait(timeout=poll_seconds)
                break
            except subprocess.TimeoutExpired:
                pass
        evidence['launcher_exit'] = rc
        evidence['finished_ns'] = time.time_ns()
        result['MPI_finished_ns'] = evidence['finished_ns']
        closure_started = time.monotonic()
        # One final discovery catches an atomically published late rank record.
        # If its process was never sampled, the original coverage gate fails;
        # no sample is synthesized after process exit.
        discover()
        for item in samplers.values():
            child = item['process']
            remaining = item['deadline'] - time.monotonic()
            if child.poll() is None:
                while child.poll() is None:
                    service_signals()
                    remaining = item['deadline'] - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError('Same-host runtime sampler closure deadline')
                    try:
                        child.wait(timeout=min(poll_seconds, remaining))
                    except subprocess.TimeoutExpired:
                        pass
            item['record']['returncode'] = child.returncode
            item['record']['reaped_ns'] = time.time_ns()
            if child.returncode != 0:
                raise ValueError('Same-host runtime sampler failed: ' + item['record']['stderr'])
        result['closure_seconds_after_MPI'] = time.monotonic() - closure_started
        if not samplers or interrupted:
            raise ValueError('Same-host sampler was absent or interrupted')
        result['passed'] = True
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError) as error:
        result['error'] = type(error).__name__ + ': ' + str(error)
    finally:
        for number in old_handlers:
            signal.signal(number, signal.SIG_IGN)
        # stop() checks PID/start ticks and reaps owned local descendants. A
        # later/unknown PID is never signalled as if it were our executable.
        if owner is not None:
            try:
                cleanup = owner.stop(process)
            except Exception as error:
                cleanup = {'passed': False, 'error': type(error).__name__ + ': ' + str(error)}
        result['MPI_local_cleanup'] = cleanup
        for item in samplers.values():
            try:
                item['record']['cleanup'] = item['owner'].stop(item['process'])
            except Exception as error:
                item['record']['cleanup'] = {'passed': False, 'error': type(error).__name__ + ': ' + str(error)}
            item['record']['returncode'] = item['process'].returncode
            item['record'].setdefault('reaped_ns', time.time_ns())
            if not item['record']['cleanup']['passed']:
                result['passed'] = False
        if process is not None:
            rc = process.returncode
            evidence.setdefault('launcher_exit', rc)
            evidence.setdefault('finished_ns', time.time_ns())
        if not cleanup['passed'] or interrupted:
            result['passed'] = False
        result['signals_received'] = [number for number, _ in interrupted]
        result['signals_forwarded'] = forwarded
        result['wall_seconds'] = time.monotonic() - start
        result['ended_ns'] = time.time_ns()
        for number, handler in old_handlers.items():
            signal.signal(number, handler)
        atomic_json(output / 'runtime-sampler-owner.json', result)
    return rc if rc is not None else 2, result
