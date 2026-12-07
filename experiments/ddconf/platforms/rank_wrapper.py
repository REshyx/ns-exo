#!/usr/bin/env python3
"""Record the actual rank placement after MPI-launcher binding, then exec."""
import json
import hashlib
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import uuid
import transport_env

RECORD_MAX_BYTES = 16 * 1024**2
RECORD_TOTAL_BYTES = 256 * 1024**2
RECORD_TOTAL_ATTEMPTS = 8192


class RecordSemanticError(ValueError):
    pass


class RecordVisibilityError(ValueError):
    pass


def atomic_json(path, value, replace=False, max_bytes=RECORD_MAX_BYTES):
    """Publish a complete same-directory record; keep failed private writes."""
    path = Path(path)
    temporary = path.with_name('.%s.partial-%s-%s' % (path.name, os.getpid(), uuid.uuid4().hex))
    with temporary.open('xb') as stream:
        count = 0
        for piece in json.JSONEncoder(sort_keys=True, allow_nan=False).iterencode(value):
            raw = piece.encode(); count += len(raw)
            if max_bytes is not None and count+1 > max_bytes:
                raise ValueError('JSON publication exceeds byte limit: %s bytes=%s' % (path, count+1))
            stream.write(raw)
        stream.write(b'\n'); stream.flush(); os.fsync(stream.fileno())
    if replace:
        os.replace(temporary, path)
    else:
        # Link creation supplies no-replace publication using public POSIX APIs.
        # Only this new private inode is linked; existing evidence is untouched.
        os.link(temporary, path)
        temporary.unlink()


def read_record(path, deadline, journal, max_bytes=RECORD_MAX_BYTES):
    """Wait finitely for visible complete JSON; schema validation never retries."""
    path = Path(path); attempts = 0; last = None; raw = None
    observation = {'path': str(path), 'attempts': 0, 'read_bytes': 0, 'passed': None}
    journal.append(observation)
    def unique(rows):
        result = {}
        for key, value in rows:
            if key in result: raise RecordSemanticError('duplicate JSON key '+key)
            result[key] = value
        return result
    def real(token):
        value = float(token)
        if not math.isfinite(value): raise RecordSemanticError('nonfinite JSON number')
        return value
    while True:
        try:
            if sum(r.get('attempts', 0) for r in journal) >= RECORD_TOTAL_ATTEMPTS:
                raise RecordSemanticError('cumulative record attempt budget exceeded')
            attempts += 1; observation['attempts'] = attempts
            before = path.stat()
            observation['observed_file_bytes'] = before.st_size
            if before.st_size > max_bytes: raise OverflowError('record byte limit exceeded')
            remaining = RECORD_TOTAL_BYTES-sum(r.get('read_bytes', 0) for r in journal)
            if before.st_size > remaining: raise RecordSemanticError('cumulative record byte budget exceeded')
            with path.open('rb') as stream: raw = stream.read(min(max_bytes, remaining)+1)
            observation['read_bytes'] += len(raw)
            observation.update(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
            if len(raw) > max_bytes: raise OverflowError('record byte limit exceeded')
            if sum(r.get('read_bytes', 0) for r in journal) > RECORD_TOTAL_BYTES:
                raise RecordSemanticError('cumulative record byte budget exceeded')
            after = path.stat()
            key = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)
            if key(before) != key(after) or len(raw) != before.st_size:
                raise RecordVisibilityError('record changed during read')
            value = json.loads(raw, object_pairs_hook=unique, parse_float=real,
                parse_constant=lambda token: (_ for _ in ()).throw(RecordSemanticError('nonfinite JSON '+token)))
            if not isinstance(value, dict): raise RecordSemanticError('record must be a JSON object')
            observation.update(last_transient_error=last, passed=True)
            return value
        except (OSError, ValueError, TypeError, OverflowError) as error:
            # Permission/EIO are not a visibility race and cannot become success.
            last = type(error).__name__+': '+str(error)
            transient = isinstance(error, (FileNotFoundError, ProcessLookupError, json.JSONDecodeError, RecordVisibilityError))
            if transient and time.monotonic() < deadline:
                time.sleep(min(.05, max(0., deadline-time.monotonic()))); continue
        record = {'path': str(path), 'bytes': len(raw) if raw is not None else None,
                  'attempts': attempts, 'deadline_monotonic': deadline, 'error': last, 'passed': False}
        if raw is not None: record['sha256'] = hashlib.sha256(raw).hexdigest()
        observation.update(record)
        raise ValueError('evidence record unreadable path=%s bytes=%s attempts=%s deadline_monotonic=%.6f error=%s' %
                         (path, record['bytes'], attempts, deadline, last))


def integer_env(names):
    for name in names:
        if name in os.environ:
            return int(os.environ[name])
    return None


def process_start_ticks(pid=None):
    # PID survives exec, but a later process can reuse it. stat field 22 is
    # compared on both sides of a new same-host executable sample.
    raw = (Path('/proc') / str(pid or os.getpid()) / 'stat').read_text()
    return int(raw[raw.rfind(')') + 2:].split()[19])


def topology(cpus):
    result = []
    for cpu in sorted(cpus):
        base = Path('/sys/devices/system/cpu') / ('cpu%d' % cpu) / 'topology'
        try:
            package = int((base / 'physical_package_id').read_text())
            core = int((base / 'core_id').read_text())
        except (OSError, ValueError):
            package, core = None, None
        result.append({'cpu': cpu, 'socket': package, 'core': core})
    return result


def process_context(pid=None):
    proc = Path('/proc') / str(pid or os.getpid())
    result = {'status_masks': {}, 'cgroup': None, 'cpuset_files': {},
              'cgroup_mounts': [], 'cpuset_read_errors': {}}
    try:
        for line in (proc / 'status').read_text().splitlines():
            if line.startswith(('Cpus_allowed_list:', 'Mems_allowed_list:')):
                key, value = line.split(':', 1)
                result['status_masks'][key] = value.strip()
        result['cgroup'] = (proc / 'cgroup').read_text()
    except OSError as error:
        result['error'] = str(error)
        return result
    mounts = []
    try:
        for line in Path('/proc/self/mountinfo').read_text().splitlines():
            front, back = line.split(' - ', 1)
            fields, fs = front.split(), back.split()
            if fs[0] == 'cgroup2' or (fs[0] == 'cgroup' and 'cpuset' in fs[-1].split(',')):
                mounts.append((fs[0], Path(fields[4]), fields[3]))
                result['cgroup_mounts'].append({'type': fs[0], 'root': fields[3], 'mount': fields[4]})
    except (OSError, ValueError, IndexError):
        return result
    for line in result['cgroup'].splitlines():
        _, controllers, relative = line.split(':', 2)
        kind = 'cgroup2' if not controllers else 'cgroup'
        if controllers and 'cpuset' not in controllers.split(','):
            continue
        for filesystem, mount, mount_root in mounts:
            if filesystem != kind:
                continue
            relative_path = relative
            if mount_root != '/' and relative.startswith(mount_root.rstrip('/') + '/'):
                relative_path = relative[len(mount_root):]
            elif relative == mount_root:
                relative_path = '/'
            directory = mount / relative_path.lstrip('/')
            for filename in ('cpuset.cpus.effective', 'cpuset.effective_cpus', 'cpuset.cpus',
                             'cpuset.mems.effective', 'cpuset.effective_mems', 'cpuset.mems'):
                path = directory / filename
                try:
                    result['cpuset_files'][str(path)] = path.read_text().strip()
                except OSError as error:
                    result['cpuset_read_errors'][str(path)] = str(error)
    return result


def main():
    output = Path(os.environ['DDCONF_RUN_DIR'])
    records = output / 'rank-placement'
    records.mkdir(exist_ok=True)
    rank = integer_env(('OMPI_COMM_WORLD_RANK', 'PMI_RANK', 'PMIX_RANK', 'MV2_COMM_WORLD_RANK'))
    if rank is None:
        raise RuntimeError('MPI launcher did not expose a rank; refusing inferred rank 0')
    local_rank = integer_env(('OMPI_COMM_WORLD_LOCAL_RANK', 'MPI_LOCALRANKID', 'PMI_LOCAL_RANK', 'PMIX_LOCAL_RANK'))
    affinity = sorted(os.sched_getaffinity(0))
    record = {
        'schema_version': 1, 'rank': rank, 'local_rank': local_rank,
        'host': socket.gethostname(), 'pid': os.getpid(), 'time_ns': time.time_ns(),
        'affinity_stage': 'after_launcher_binding_before_exec',
        'cpus': affinity, 'topology': topology(affinity),
        'executable': str(Path(sys.argv[1]).resolve()),
        'process_context': process_context(),
        'scheduler_job_id': os.environ.get('DDCONF_SCHEDULER_JOB_ID'),
        'transport_environment': transport_env.snapshot(),
        'mpi_rank_environment': {key: os.environ.get(key) for key in (
            'OMPI_COMM_WORLD_RANK', 'OMPI_COMM_WORLD_LOCAL_RANK', 'PMIX_RANK', 'PMIX_LOCAL_RANK',
            'PMI_RANK', 'PMI_LOCAL_RANK', 'MPI_LOCALRANKID') if key in os.environ},
    }
    duration = float(os.environ.get('DDCONF_RUNTIME_AUDIT_SECONDS', '2'))
    if not math.isfinite(duration) or duration < 0:
        raise ValueError('runtime affinity duration must be finite and nonnegative')
    window = os.environ.get('DDCONF_RUNTIME_WINDOW')
    if window is None:
        # Standalone invocation (no launcher): fall back to this process's own
        # wall-clock bucket, which only lines up when every rank starts together.
        window = str(time.time_ns() // max(1, int(max(duration, 0.2) * 1e9)))
    elif not window.isdigit():
        raise ValueError('DDCONF_RUNTIME_WINDOW must be a digit string')
    if duration > 0:
        record['runtime_monitor'] = {'schema_version': 1, 'window': window, 'seconds': duration,
                                    'file': 'runtime-affinity-%s-%s.json' % (record['host'], window)}
        owner_mode = os.environ.get('DDCONF_RUNTIME_SAMPLER_OWNER')
        if owner_mode is not None:
            if owner_mode != 'dawn-launcher-local-v1':
                raise ValueError('Unknown runtime sampler owner')
            record['runtime_monitor']['owner'] = owner_mode
            record['process_start_ticks'] = process_start_ticks()
    atomic_json(records / ('rank-%06d.json' % rank), record)
    if duration > 0 and os.environ.get('DDCONF_RUNTIME_SAMPLER_OWNER') == 'dawn-launcher-local-v1':
        # The batch launcher owns this host's sampler. Keep the original rank
        # exec path, PID, inherited PMI descriptors, affinity and exit semantics.
        os.execv(sys.argv[1], sys.argv[1:])
    try:
        with (records / ('monitor-%s-%s.lock' % (record['host'], window))).open('x'):
            pass
        monitor_leader = True
    except FileExistsError:
        monitor_leader = False
    if monitor_leader:
        if duration > 0:
            subprocess.Popen([sys.executable, str(Path(__file__).with_name('runtime_affinity.py')),
                              str(output), record['host'], str(duration), window],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    os.execv(sys.argv[1], sys.argv[1:])


if __name__ == '__main__':
    main()
