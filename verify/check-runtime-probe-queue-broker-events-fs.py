#!/usr/bin/env python3
"""Small real shared-FS event challenge, ordinary Python processes; no observer."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'experiments/ddconf'))
from runtime_probe_common import save_atomic_new
from runtime_probe_processes import OwnedProcesses
spec = importlib.util.spec_from_file_location('shared_fs_event_broker', ROOT/'experiments/ddconf/runtime_probe_queue_broker.py')
b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--worker-nonce'); args = parser.parse_args()
    output = args.output.resolve(); path = output/'producer/request.json'
    if args.worker_nonce:
        time.sleep(.25); path.parent.mkdir()
        value = {'kind':'ns_exo_synthetic_shared_fs_request','nonce':args.worker_nonce,
                 'created_ns':time.time_ns(),'clock_host':socket.gethostname(),'pid':os.getpid()}
        save_atomic_new(path,value); return 0
    output.mkdir(parents=True,exist_ok=False); nonce = secrets.token_hex(16); snapshots = []
    for _ in range(3): snapshots.append({'observed_ns':time.time_ns(),'is_file':path.is_file()})
    assert not any(x['is_file'] for x in snapshots)
    command = [sys.executable,'-B',str(Path(__file__).resolve()),'--output',str(output),'--worker-nonce',nonce]
    child = owner = None; result = {'kind':'ns_exo_queue_broker_shared_fs_synthetic_event','passed':False,
          'consumer_clock_host':socket.gethostname(),'negative_stat_prewarm':snapshots,'native_queries':0,'observer_calls':0,'MPI':0,
          'PDE_qualification':False,'performance_qualification':False,'reproduced_original_failure':False,
          'scope':'One ordinary Python producer and direct-open consumer on this observed host/shared filesystem, not cn12115-to-login05 historical reproduction'}
    try:
        with (output/'producer.stdout').open('xb') as stdout,(output/'producer.stderr').open('xb') as stderr:
            child = subprocess.Popen(command,stdout=stdout,stderr=stderr,start_new_session=True);owner=OwnedProcesses(child.pid)
            deadline=time.monotonic()+30;metrics={};event=None
            while time.monotonic()<deadline:
                owner.snapshot();event=b.read_event(path,metrics)
                if event is not None:break
                time.sleep(.05)
            assert event is not None,'bounded30s event discovery expired'
            value=event['value'];assert value['kind']=='ns_exo_synthetic_shared_fs_request' and value['nonce']==nonce
            child.wait(timeout=max(.1,deadline-time.monotonic()));assert child.returncode==0
        result.update(passed=True,producer_event=value,consumer_event={k:v for k,v in event.items() if k!='value'},open_stats=metrics,
                      observed_cross_clock_age_seconds=(event['first_open_ns']-value['created_ns'])/1.e9,
                      same_observed_host=value['clock_host']==socket.gethostname(),
                      broker=b.fp(ROOT/'experiments/ddconf/runtime_probe_queue_broker.py'),test=b.fp(__file__))
    except BaseException as error:result['error']=type(error).__name__+': '+str(error)
    finally:
        if owner is not None:
            try:
                result['cleanup']=owner.stop(child)
                result['passed']=result['passed'] and result['cleanup']['passed']
            except BaseException as error:result.update(passed=False,cleanup_error=type(error).__name__+': '+str(error))
        b.publish(output/'result.json',result)
    print(json.dumps(result));return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
