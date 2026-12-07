#!/usr/bin/env python3
"""Observe one actual launcher-bound CPU;no CPU class/isolation qualification."""
import argparse
import json
import os
from pathlib import Path
import socket
import sys
import time


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();job=os.environ.get('CCS_JOB_ID','');rank=os.environ.get('PMIX_RANK')
    cpus=sorted(os.sched_getaffinity(0))
    if not job.isdigit() or rank != '0' or len(cpus)!=1:
        raise ValueError('Own actual one-rank/one-CPU launcher observation required')
    record=dict(kind='ns_exo_e6_retreat_bound_cpu_observation',schema_version=1,
        scheduler_job_id=job,rank=0,pid=os.getpid(),host=socket.gethostname(),cpus=cpus,
        executable=str(Path(sys.executable).resolve()),time_ns=time.time_ns(),
        cgroup=Path('/proc/self/cgroup').read_text(),
        scope='Actual process CPU binding only;not expected CPU class,kernel isolation,or timing qualification')
    with args.output.open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(record,stream,indent=2);stream.write('\n')


if __name__=='__main__':main()
