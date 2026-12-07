#!/usr/bin/env python3
"""Reproduce procfs ESRCH races and check both exact local ownership classes.

Extract the unchanged class/function AST so the streaming helper's unrelated
NetCDF dependency is not needed. Fixtures never signal a synthetic PID. Linux
also exercises real cleanup of our own nested, separate-session children.
"""
import argparse
import ast
import errno
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'experiments/ddconf'))
from runtime_probe_common import require


def implementation(raw,name):
    tree=ast.parse(raw.decode('utf-8'),filename=name)
    selected=[node for node in tree.body if isinstance(node,(ast.FunctionDef,ast.ClassDef)) and node.name in {'proc_identity','OwnedProcesses'}]
    assert {node.name for node in selected}=={'proc_identity','OwnedProcesses'}
    namespace=dict(os=os,Path=Path,signal=signal,subprocess=subprocess,time=time,require=require,stream=SimpleNamespace(require=require))
    exec(compile(ast.Module(body=selected,type_ignores=[]),name,'exec'),namespace)
    return namespace


def trial(namespace,where,error):
    pid=424242
    identity=dict(pid=pid,ppid=1,session=pid,start_ticks=9001,state='S')
    namespace['proc_identity']=lambda value: dict(identity) if value==pid else None
    owner=namespace['OwnedProcesses'](pid)
    task=Path('/proc')/str(pid)/'task'/str(pid)
    def tasks(path):
        assert path==task.parent
        if where=='directory': raise error
        return iter([task])
    def children(path,*args,**kwargs):
        assert path==task/'children'
        raise error
    raised=None
    with patch.object(Path,'iterdir',tasks),patch.object(Path,'read_text',children):
        try: owner.snapshot()
        except OSError as exc: raised=exc
    return raised,owner.errors


def actual_cleanup(namespace):
    with tempfile.TemporaryDirectory(prefix='owned-exit-race-') as name:
        root=Path(name);pidfile=root/'nested.pid'
        worker=root/'child.py'
        worker.write_text('import pathlib,subprocess,sys,time\nchild=subprocess.Popen([sys.executable,"-c","import time; time.sleep(30)"],start_new_session=True)\npathlib.Path(sys.argv[1]).write_text(str(child.pid))\ntime.sleep(30)\n')
        process=subprocess.Popen([sys.executable,str(worker),str(pidfile)],start_new_session=True)
        owned=namespace['OwnedProcesses'](process.pid)
        try:
            deadline=time.monotonic()+3
            while not pidfile.exists() and process.poll() is None and time.monotonic()<deadline:
                owned.snapshot();time.sleep(.02)
            assert pidfile.exists(),'Our bounded synthetic descendant was not created'
            owned.snapshot()
            assert len(owned.known)>=2
        finally:
            result=owned.stop(process)
        assert result['passed'] is True and result['remaining_running']==[]
        descendant=namespace['proc_identity'](int(pidfile.read_text()))
        assert descendant is None or descendant['state']=='Z'
        return dict(known_processes=len(result['known']),passed=True,remote_exit_verified=result['remote_process_exit_independently_verified'])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    assert not args.output.exists()
    checks=[];sources=[];cleanup=[]
    def check(name,value):
        checks.append(dict(name=name,passed=bool(value)))
    for relative in ('experiments/ddconf/runtime_probe_processes.py','experiments/ddconf/mesh_stream_campaign.py'):
        source=ROOT/relative;raw=source.read_bytes()
        old=subprocess.check_output(['git','show','ac773dcbd44c4599cb1da8aac73015584725901d:'+relative],cwd=ROOT)
        for where in ('directory','children'):
            raised,errors=trial(implementation(old,relative+'@ac773dc'),where,ProcessLookupError(errno.ESRCH,'No such process'))
            check(relative+':reproduced_old_ESRCH:'+where,isinstance(raised,ProcessLookupError))
            for exception,expected in ((FileNotFoundError,None),(ProcessLookupError,None),(PermissionError,'recorded'),(OSError,'raised')):
                number={FileNotFoundError:errno.ENOENT,ProcessLookupError:errno.ESRCH,PermissionError:errno.EACCES,OSError:errno.EIO}[exception]
                raised,errors=trial(implementation(raw,relative),where,exception(number,'bounded fixture'))
                check(relative+':'+where+':'+exception.__name__,
                    raised is None and not errors if expected is None else
                    raised is None and bool(errors) if expected=='recorded' else isinstance(raised,OSError) and raised.errno==errno.EIO)
        namespace=implementation(raw,relative)
        initial=dict(pid=424242,ppid=1,session=424242,start_ticks=9001,state='S')
        namespace['proc_identity']=lambda pid: dict(initial)
        owner=namespace['OwnedProcesses'](424242)
        namespace['proc_identity']=lambda pid: dict(initial,start_ticks=9002)
        with patch.object(Path,'iterdir',side_effect=AssertionError('A reused PID must not be traversed')):
            owner.snapshot();check(relative+':reused_PID_excluded',owner.running()==[] and owner.known[424242]['start_ticks']==9001)
        namespace=implementation(raw,relative)
        if sys.platform.startswith('linux'):
            result=actual_cleanup(namespace);cleanup.append(dict(source=relative,**result))
            check(relative+':real_own_nested_cleanup',result['passed'] and result['remote_exit_verified'] is False)
        sources.append(dict(path=relative,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest(),baseline_sha256=hashlib.sha256(old).hexdigest()))
    report=dict(schema_version=1,kind='ns_exo_owned_process_exit_race_controls',passed=all(row['passed'] for row in checks),
        scope='Deterministic procfs exception/PID-reuse fixtures plus Linux cleanup of our own bounded synthetic processes; no MPI/native/observer.',
        sources=sources,checks=checks,actual_owned_cleanup=cleanup,new_MPI=0,new_native_queries=0,new_submissions=0)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8',newline='\n') as stream:json.dump(report,stream,indent=2);stream.write('\n')
    print(json.dumps(dict(passed=report['passed'],checks=len(checks),real_owned_cleanup=len(cleanup))))
    return 0 if report['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
