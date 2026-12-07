#!/usr/bin/env python3
"""One actual 2-rank/2-node launcher publication probe; no solver or retry."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent))
from runtime_probe_processes import OwnedProcesses
from rank_wrapper import atomic_json


def fp(path):
    path = Path(path); data = path.read_bytes()
    return {'path': str(path), 'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}


def source():
    commit = subprocess.run(['git', '-C', str(ROOT), 'rev-parse', 'HEAD'], capture_output=True, text=True, timeout=15)
    status = subprocess.run(['git', '-C', str(ROOT), 'status', '--porcelain'], capture_output=True, text=True, timeout=30)
    if commit.returncode or status.returncode or status.stdout.strip(): raise ValueError('Probe checkout must be clean')
    paths = [HERE/n for n in ('launch.py','launch.sh','rank_wrapper.py','runtime_affinity.py','transport_env.py','publication_probe.py','publication_probe_worker.py')]
    paths += [HERE.parent/'runtime_probe_processes.py', HERE.parent/'runtime_probe_common.py', ROOT/'dawn-env.sh']
    return {'commit': commit.stdout.strip(), 'files': [fp(p) for p in paths]}


def worker_command():
    # drun serializes its payload through bash; keep Python source out of argv.
    return [sys.executable, str(HERE/'publication_probe_worker.py')]


def main():
    if not __debug__: raise ValueError('Probe assertions must not be disabled')
    p = argparse.ArgumentParser(description=__doc__); p.add_argument('--output', type=Path, required=True)
    p.add_argument('--source-commit', required=True); p.add_argument('--submission', type=Path, required=True); args = p.parse_args()
    output = args.output.resolve(); output.relative_to(ROOT/'runs'); output.mkdir(parents=True, exist_ok=False)
    result = {'kind':'ns_exo_launch_publication_compute_probe','passed':False,'PDE_qualification':False,
              'performance_qualification':False,'MPI_design':{'ranks':2,'nodes':2,'ranks_per_node':1}, 'commands':[]}
    owner = child = None; begin = time.monotonic()
    try:
        before = source(); assert before['commit'] == args.source_commit
        sub = json.loads(args.submission.read_text())
        assert os.environ.get('CCS_JOB_ID') == str(sub['job_id']) and sub['requested_ranks'] == sub['requested_nodes'] == 2
        assert sub['ranks_per_node'] == sub['reserved_cores_per_rank'] == 1 and sub['resource_kind'] == 'core'
        assert sub['exclusive'] is False and sub['memory_mb_per_rank'] == 512 and sub['timeout_seconds'] == 900
        result.update(source_before=before, submission=fp(args.submission), job_id=os.environ['CCS_JOB_ID'])
        allocation = Path(os.environ['CCS_ALLOC_FILE']).read_bytes(); assert len(allocation) < 256*1024
        (output/'allocation.txt').write_bytes(allocation)
        launch_dir = output/'launch'; launch_dir.mkdir(); os.environ['DDCONF_RUN_DIR'] = str(launch_dir)
        os.environ['DDCONF_EXPECT_NODES'] = '2'; os.environ['DDCONF_RUNTIME_AUDIT_SECONDS'] = '2'
        assert os.environ.get('UCX_TLS') == 'tcp,sm,self'
        command = ['bash', str(HERE/'launch.sh'), 'szcs', '2'] + worker_command()
        result['commands'].append(command)
        with (output/'stdout').open('xb') as stdout, (output/'stderr').open('xb') as stderr:
            child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, start_new_session=True)
            owner = OwnedProcesses(child.pid); deadline = time.monotonic()+180
            while child.poll() is None:
                owner.snapshot()
                if time.monotonic() >= deadline: raise TimeoutError('finite 180s launcher probe child deadline')
                if any((output/n).stat().st_size > 16*1024**2 for n in ('stdout','stderr')): raise ValueError('probe log exceeded byte bound')
                time.sleep(.1)
        result['launcher_process_exit'] = child.returncode
        assert child.returncode == 0, 'launcher process returned '+str(child.returncode)
        launch = json.loads((launch_dir/'launch-evidence.json').read_text())
        assert launch['passed'] and launch['status'] == 'passed' and launch['launcher_exit'] == 0
        assert launch['actual_ranks'] == 2 and len(launch['hosts']) == 2
        assert launch['binding_check']['passed'] and launch['binding_check']['runtime_observed_ranks'] == [0,1]
        assert launch['transport_environment_check']['passed']
        result.update(launch=fp(launch_dir/'launch-evidence.json'), actual_hosts=launch['hosts'], binding=launch['binding_check'], transport=launch['transport_environment_check'])
        after = source(); assert after == before; result['source_after'] = after; result['passed'] = True
    except BaseException as error:
        result['error'] = type(error).__name__+': '+str(error)
    finally:
        if owner is not None:
            try:
                result['cleanup'] = owner.stop(child)
                if not result['cleanup']['passed']: result['passed'] = False
            except BaseException as error: result.update(passed=False, cleanup_error=type(error).__name__+': '+str(error))
        result['controller_wall_s'] = time.monotonic()-begin
        atomic_json(output/'probe-result.json', result, max_bytes=None)
    print(json.dumps(result)); return 0 if result['passed'] else 1


if __name__ == '__main__': raise SystemExit(main())
