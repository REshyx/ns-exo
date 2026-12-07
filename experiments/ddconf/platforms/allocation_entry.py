#!/usr/bin/env python3
"""Record each scheduler entry before the shared leader guard."""
import json
import os
from pathlib import Path
import shutil
import socket
import sys
import time
from rank_wrapper import process_context


def main():
    output = Path(sys.argv[1]) / 'allocation-entry'
    output.mkdir(exist_ok=True)
    host = socket.gethostname()
    data = {'schema_version': 1, 'host': host, 'pid': os.getpid(), 'time_ns': time.time_ns(),
            'cpus': sorted(os.sched_getaffinity(0)), 'process_context': process_context(),
            'drun': shutil.which('drun'),
            'scheduler_environment': {key: os.environ.get(key) for key in (
                'CCS_JOB_ID', 'CCS_ALLOC_FILE', 'DONAU_AFFINITY_FILE', 'CCS_REPLICA_ID',
                'CCS_TASK_ID', 'CCS_STEP_ID', 'SLURM_JOB_ID', 'SLURM_PROCID')}}
    affinity_path = os.environ.get('DONAU_AFFINITY_FILE')
    if affinity_path and Path(affinity_path).is_file():
        data['donau_affinity_text'] = Path(affinity_path).read_text()[:100000]
    with (output / ('%s-%d.json' % (host, os.getpid()))).open('x') as stream:
        json.dump(data, stream, indent=2)
        stream.write('\n')


if __name__ == '__main__':
    main()
