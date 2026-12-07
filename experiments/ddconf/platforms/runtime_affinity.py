#!/usr/bin/env python3
"""One bounded sampler per host checks rank affinity after executable entry."""
import json
import errno
import os
from pathlib import Path
import sys
import time
from rank_wrapper import topology, process_context, process_start_ticks, atomic_json, read_record


def main():
    output, host, seconds = Path(sys.argv[1]), sys.argv[2], float(sys.argv[3])
    window = '-' + sys.argv[4] if len(sys.argv) > 4 else ''
    seen = {}
    deadline = time.monotonic() + min(seconds, 10)
    final = output / ('runtime-affinity-%s%s.json' % (host, window))
    published = False
    producer = None
    completion_reason = 'sampling_window_elapsed'
    if os.environ.get('DDCONF_RUNTIME_SAMPLER_OWNER') == 'dawn-launcher-local-v1':
        producer = {'mode': 'dawn-launcher-local-v1', 'pid': os.getpid(), 'ppid': os.getppid(),
                    'process_start_ticks': process_start_ticks(), 'started_ns': time.time_ns(),
                    'process_context': process_context()}

    def publish(complete):
        value = {'schema_version': 1, 'host': host, 'publication_completed': complete,
                 'ranks': list(seen.values())}
        if producer is not None:
            value['producer'] = producer
            if complete:
                value['finished_ns'] = time.time_ns()
                value['completion_reason'] = completion_reason
        atomic_json(final, value, replace=published)

    def absent(rank, reason):
        if producer is not None and rank in seen and 'identity_end_observation' not in seen[rank]:
            # This is a bounded observation after the last real sample, not an
            # invented exact wait/exit time or a per-rank native exit code.
            seen[rank]['identity_end_observation'] = {'first_not_same_identity_ns': time.time_ns(), 'reason': reason}
    while time.monotonic() < deadline:
        alive = False
        for path in (output / 'rank-placement').glob('rank-*.json'):
            rank = None
            try:
                record = read_record(path, min(deadline, time.monotonic()+.1), [])
                if record['host'] != host:
                    continue
                rank = str(record['rank'])
                pid = record['pid']
                ticks = record.get('process_start_ticks')
                if ticks is not None and process_start_ticks(pid) != ticks:
                    absent(rank, 'different_process_start_ticks')
                    continue
                executable = os.readlink('/proc/%d/exe' % pid)
                if executable != record['executable']:
                    absent(rank, 'different_executable')
                    continue
                cpus = sorted(os.sched_getaffinity(pid))
                context = process_context(pid)
                if ticks is not None and (process_start_ticks(pid) != ticks or
                        context.get('cgroup') != record.get('process_context', {}).get('cgroup')):
                    absent(rank, 'process_identity_or_cgroup_changed_during_sample')
                    continue
                alive = True
            except (OSError, ValueError, KeyError) as error:
                if isinstance(error, OSError) and error.errno in (errno.ENOENT, errno.ESRCH):
                    absent(rank, 'process_not_present_at_observation')
                continue
            snapshot = {'time_ns': time.time_ns(), 'cpus': cpus, 'topology': topology(cpus)}
            entry = seen.setdefault(rank, {'rank': record['rank'], 'host': host, 'samples': [],
                                          'process_context': context})
            if ticks is not None:
                entry.update(pid=pid, executable=record['executable'], process_start_ticks=ticks)
            entry['samples'].append(snapshot)
        publish(False)
        published = True
        if seen and not alive:
            completion_reason = 'observed_executable_lifetimes_ended'
            break
        time.sleep(0.2)
    publish(True)


if __name__ == '__main__':
    main()
