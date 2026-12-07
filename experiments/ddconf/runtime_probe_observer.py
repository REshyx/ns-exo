#!/usr/bin/env python3
"""Observe one explicitly named own Donau job from its login-side CLI.

This tool never submits, cancels, attaches to a compute node, or runs MPI. The
compute-side probe publishes a bounded request and waits for observation.json.
The complete response is published last with an atomic, non-overwriting link.
"""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import time

from runtime_probe_common import (bounded, fingerprint, identity_equal,
                                  read_json, require, save_new)
from runtime_probe_policy import PROTOCOL, native_fields
from runtime_probe_processes import OwnedProcesses

MODE = 'external_login_observer_v1'
SOURCE_NAMES = ('runtime_probe.py', 'runtime_probe_common.py',
                'runtime_probe_worker.py', 'runtime_probe_processes.py',
                'runtime_probe_policy.py', 'runtime_probe_observer.py')
APP_SOURCE_NAMES = ('dawn-env.sh', 'experiments/ddconf/platforms/launch.sh',
                    'experiments/ddconf/platforms/launch.py',
                    'experiments/ddconf/platforms/rank_wrapper.py',
                    'experiments/ddconf/platforms/runtime_affinity.py',
                    'experiments/ddconf/platforms/transport_env.py')


def canonical_sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def publish_new(path, value):
    """Keep the complete pending file too; neither name may overwrite a file."""
    path = Path(path)
    pending = path.with_name(path.stem + '.pending' + path.suffix)
    with pending.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    os.link(str(pending), str(path))


def pin(reference, maximum=64 * 1024**2):
    require(isinstance(reference, dict) and isinstance(reference.get('path'), str),
            'missing file identity')
    actual = fingerprint(reference['path'], max_bytes=maximum)
    require(identity_equal(reference, actual), 'file identity changed: ' + reference['path'])
    return actual


def validate_request(request, request_path, submission_path, job_id, ranks, nodes,
                     project, app_commit, observer_source=None):
    """Recheck intent and small actual files before any scheduler query."""
    require(request.get('schema_version') == 2 and
            request.get('kind') == 'ns_exo_external_native_observation_request' and
            request.get('capture_mode') == MODE and
            request.get('witness_protocol') == PROTOCOL, 'unknown request protocol')
    require(isinstance(request.get('request_nonce'), str) and
            re.fullmatch(r'[0-9a-f]{32}', request['request_nonce']) is not None and
            type(request.get('created_ns')) is int and request['created_ns'] > 0,
            'request nonce or creation event is missing')
    require(request.get('scheduler_job_id') == job_id and
            request.get('ranks') == ranks and request.get('nodes') == nodes,
            'request belongs to another job or layout')
    require(request.get('requested_native_submission') == str(submission_path),
            'request names another original submission')
    require(Path(request['submission']['path']) == submission_path,
            'request submission fingerprint names another file')
    submission_fp = pin(request['submission'], 2 * 1024**2)
    require(submission_fp == fingerprint(submission_path), 'original submission differs')
    submission = read_json(submission_path)
    require(submission.get('status') == 'submitted' and
            str(submission.get('job_id')) == job_id and
            submission.get('requested_ranks') == ranks and
            submission.get('requested_nodes') == nodes and
            submission.get('reserved_cores_per_rank') == 1 and
            submission.get('resource_kind') == 'core' and
            submission.get('exclusive') is True, 'not the explicitly submitted core1 exclusive own job')
    intent = request.get('source_intent')
    require(isinstance(intent, dict) and request.get('source_intent_sha256') == canonical_sha(intent),
            'source intent digest differs')
    require(intent.get('schema_version') == 2 and intent.get('witness_protocol') == PROTOCOL and
            intent.get('scheduler_job_id') == job_id and intent.get('ranks') == ranks and
            intent.get('nodes') == nodes and intent.get('project') == str(project) and
            intent.get('app_commit') == app_commit and
            intent.get('isolation_policy') == 'native_exclusive_allocation_v1' and
            intent.get('native_capture_mode') == MODE and
            intent.get('requested_native_submission') == str(submission_path),
            'intent does not bind the requested allocation and application')
    require(request_path.parent == Path(intent.get('output', '')) / 'native-allocation',
            'request is outside the declared probe output')
    require(request_path.is_relative_to(project / 'runs'), 'probe output is outside the reviewed application runs')
    sources = intent.get('source_fingerprints', {})
    expected_keys = set(SOURCE_NAMES) | {'app/' + name for name in APP_SOURCE_NAMES}
    require(set(sources) == expected_keys, 'source intent has an incomplete or foreign source set')
    observer_source = Path(observer_source or __file__).resolve()
    sdk_directory = Path(sources['runtime_probe.py']['path']).resolve().parent
    for name, reference in sources.items():
        expected_path = project / name[4:] if name.startswith('app/') else sdk_directory / name
        require(Path(reference['path']).resolve() == expected_path.resolve(), 'source path differs: ' + name)
        pin(reference)
    actual_observer = fingerprint(observer_source)
    require(all(sources['runtime_probe_observer.py'].get(key) == actual_observer[key]
                for key in ('bytes', 'sha256')),
            'request did not pin this actual observer source')
    inputs = intent.get('inputs')
    require(isinstance(inputs, dict) and all(name in inputs for name in
            ('app_executable', 'build_receipt', 'profile', 'loader_review', 'worker_python')),
            'source intent input closure incomplete')
    for name, reference in inputs.items():
        if name == 'worker_python':
            # /usr/bin is node-local. A login file at the same path cannot
            # validate or invalidate the compute controller's interpreter.
            require(isinstance(reference, dict) and
                    all(isinstance(reference.get(key), str) and Path(reference[key]).is_absolute()
                        for key in ('path', 'resolved_path')) and
                    type(reference.get('bytes')) is int and 0 < reference['bytes'] <= 64 * 1024**2 and
                    isinstance(reference.get('sha256'), str) and
                    re.fullmatch(r'[0-9a-f]{64}', reference['sha256']) is not None,
                    'compute-local Python identity descriptor is incomplete')
        else:
            pin(reference)
    for key, filename, limit in [('submission_snapshot', 'submission.json', 2 * 1024**2),
                                 ('allocation_snapshot', 'allocation.txt', 256 * 1024)]:
        reference = request[key]
        require(Path(reference['path']) == request_path.parent / filename, 'foreign snapshot path')
        pin(reference, limit)
    require(read_json(request['submission_snapshot']['path']) == submission,
            'submitted snapshot differs from the original')
    require(isinstance(request.get('allocation_file_observed'), dict),
            'original compute allocation-file identity missing')
    return intent, submission


def observe(args):
    require(re.fullmatch(r'[0-9]{1,16}', args.expected_job_id or '') is not None,
            'explicit numeric own-job ID required')
    require(1 <= args.ranks <= 1024 and 1 <= args.nodes <= args.ranks and
            args.ranks % args.nodes == 0, 'invalid explicit layout')
    require(1 <= args.wait_seconds <= 900, 'wait must be 1..900 seconds')
    require(re.fullmatch(r'[0-9a-f]{40}', args.expected_app_commit or '') is not None,
            'exact reviewed application commit required')
    require(re.fullmatch(r'[0-9a-f]{64}', args.cli_sha256 or '') is not None,
            'reviewed CLI SHA required')
    request_path = args.request.absolute()
    project = args.expected_project.resolve()
    submission_path = args.expected_submission.resolve()
    deadline = time.monotonic() + args.wait_seconds
    while not request_path.is_file():
        require(time.monotonic() < deadline, 'external request wait deadline')
        time.sleep(min(.2, max(0, deadline - time.monotonic())))
    require(not request_path.is_symlink(), 'request is a symlink')
    request_fp = fingerprint(request_path, max_bytes=2 * 1024**2)
    request = read_json(request_path)
    intent, submission = validate_request(request, request_path, submission_path,
                                          args.expected_job_id, args.ranks, args.nodes,
                                          project, args.expected_app_commit)
    cli = fingerprint(args.cli.resolve(), max_bytes=16 * 1024**2)
    require(cli['sha256'] == args.cli_sha256 and os.access(cli['path'], os.X_OK),
            'login CLI identity differs or is not executable')
    expected_cli = request.get('expected_observer_cli', {})
    require(all(expected_cli.get(key) == cli[key] for key in ('bytes', 'sha256')) and
            os.path.normpath(expected_cli.get('path', '')) == os.path.normpath(cli['resolved_path']),
            'request declares another login CLI')
    output = request_path.parent
    lock = output / 'login-observer.lock'
    lock.mkdir(exist_ok=False)
    save_new(lock / 'owner.json', {'host': socket.gethostname(), 'pid': os.getpid(),
                                  'job_id': args.expected_job_id,
                                  'request': request_fp, 'started_ns': time.time_ns()})
    command = [cli['path'], '-ll', '-J', args.expected_job_id]
    import pwd
    observer_user = pwd.getpwuid(os.getuid()).pw_name
    execution = {'schema_version': 2, 'kind': 'ns_exo_native_allocation_query',
                 'capture_mode': MODE, 'command': command, 'timeout_seconds': 12,
                 'request': request_fp, 'source_intent_sha256': request['source_intent_sha256'],
                 'request_nonce': request['request_nonce'], 'request_created_ns': request['created_ns'],
                 'started_ns': time.time_ns(), 'passed': False,
                 'observer': {'host': socket.gethostname(), 'pid': os.getpid(),
                              'user': observer_user, 'uid': os.getuid(),
                              'source': fingerprint(Path(__file__)), 'cli': cli}}
    process, owned, old_signals = None, None, {}
    def interrupted(signum, _frame):
        raise InterruptedError('login observer signal ' + str(signum))
    try:
        for number in (signal.SIGTERM, signal.SIGINT):
            old_signals[number] = signal.signal(number, interrupted)
        with (output / 'native.stdout').open('x') as stdout, (output / 'native.stderr').open('x') as stderr:
            process = subprocess.Popen(command, stdout=stdout, stderr=stderr,
                                       stdin=subprocess.DEVNULL, start_new_session=True)
            owned = OwnedProcesses(process.pid)
            query_deadline = time.monotonic() + 12
            while process.poll() is None:
                owned.snapshot()
                require(time.monotonic() < query_deadline, 'own native query deadline')
                time.sleep(.1)
            execution['exit_code'] = process.returncode
    except BaseException as error:
        execution['error'] = type(error).__name__ + ': ' + str(error)
    finally:
        for number in old_signals:
            signal.signal(number, signal.SIG_IGN)
        try:
            execution['owned_cleanup'] = owned.stop(process) if owned else {
                'passed': process is None, 'remaining_running': [], 'scope': 'no child started'}
        except BaseException as error:
            execution['owned_cleanup'] = {'passed': False, 'error': type(error).__name__ + ': ' + str(error)}
        for number, handler in old_signals.items():
            signal.signal(number, handler)
        execution['finished_ns'] = time.time_ns()
        execution['passed'] = bool(execution.get('exit_code') == 0 and not execution.get('error') and
                                   execution['owned_cleanup']['passed'])
        save_new(output / 'capture-execution.json', execution)
    require(execution['passed'], 'login-side own native query failed')
    raw = read_json(output / 'native.stdout', 4 * 1024**2)
    fields = native_fields(raw, submission,
                           bounded(output / 'allocation.txt', 256 * 1024).decode(), intent)
    # Native job ownership is checked independently of the caller-supplied ID.
    rows = raw['data']['successData']
    require(rows[0].get('user') == observer_user, 'native job belongs to another user')
    require(identity_equal(request_fp, fingerprint(request_path)), 'request changed during query')
    validate_request(request, request_path, submission_path, args.expected_job_id,
                     args.ranks, args.nodes, project, args.expected_app_commit)
    require(identity_equal(cli, fingerprint(args.cli.resolve())), 'CLI changed during query')
    observation = {'schema_version': 2, 'kind': 'ns_exo_native_allocation_observation',
                   'passed': True, **fields, 'capture_mode': MODE,
                   'collected_ns': time.time_ns(), 'request': request_fp,
                   'request_nonce': request['request_nonce'], 'request_created_ns': request['created_ns'],
                   'source_intent_sha256': request['source_intent_sha256'],
                   'observer': execution['observer'],
                   'source_input_scope': {
                       'shared_inputs_verified': sorted(key for key in intent['inputs'] if key != 'worker_python'),
                       'compute_local_not_rehashed': {'worker_python': intent['inputs']['worker_python']},
                       'interpretation': 'Compute interpreter identity is retained as a descriptor; the login host does not observe that node-local file.'},
                   'capture_execution': fingerprint(output / 'capture-execution.json'),
                   'raw_djob': fingerprint(output / 'native.stdout'),
                   'submission': request['submission'],
                   'submission_snapshot': request['submission_snapshot'],
                   'allocation_file_observed': request['allocation_file_observed'],
                   'allocation_snapshot': request['allocation_snapshot'],
                   'scope': 'Explicit login-side observation of this RUNNING own allocation. No compute CLI, kernel mask, worker, PDE or main CPU coverage is inferred.'}
    publish_new(output / 'observation.json', observation)
    return {'passed': True, 'job_id': args.expected_job_id, 'capture_mode': MODE,
            'observation': fingerprint(output / 'observation.json'),
            'PDE_executions': 0, 'scheduler_submissions': 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--request', type=Path, required=True)
    parser.add_argument('--expected-submission', type=Path, required=True)
    parser.add_argument('--expected-job-id', required=True)
    parser.add_argument('--ranks', type=int, required=True)
    parser.add_argument('--nodes', type=int, required=True)
    parser.add_argument('--expected-project', type=Path, required=True)
    parser.add_argument('--expected-app-commit', required=True)
    parser.add_argument('--cli', type=Path, required=True)
    parser.add_argument('--cli-sha256', required=True)
    parser.add_argument('--wait-seconds', type=int, default=300)
    args = parser.parse_args()
    try:
        result = observe(args)
    except Exception as error:
        result = {'passed': False, 'capture_mode': MODE,
                  'error': type(error).__name__ + ': ' + str(error),
                  'utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  'job_id': args.expected_job_id, 'PDE_executions': 0,
                  'scheduler_submissions': 0}
        output = args.request.absolute().parent
        # Keep any first failure independently. Never replace a response or an
        # existing observer attempt, and never turn a query failure into PASS.
        if output.is_dir() and (output / 'login-observer.lock').is_dir():
            path = output / 'login-observer.lock/failure.json'
            if not path.exists():
                save_new(path, result)
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return 0 if result['passed'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
