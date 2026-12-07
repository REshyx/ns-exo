#!/usr/bin/env python3
"""Bounded request/atomic-publication tests. All scheduler data are synthetic."""
import argparse
import copy
import json
import os
from pathlib import Path
import pwd
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'experiments/ddconf'))
import runtime_probe_observer as observer
from runtime_probe_common import fingerprint, read_json, save_new


def fixture(directory, user=None):
    project, sdk = directory / 'app', directory / 'sdk'
    project.mkdir(parents=True); sdk.mkdir()
    for name in observer.APP_SOURCE_NAMES:
        p = project / name; p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('synthetic application source ' + name)
    for name in observer.SOURCE_NAMES:
        p = sdk / name
        p.write_bytes((ROOT / 'experiments/ddconf' / name).read_bytes()
                      if name == 'runtime_probe_observer.py' else b'synthetic SDK source')
    inputs = {}
    for name in ('app_executable', 'build_receipt', 'profile', 'loader_review', 'worker_python'):
        p = project / (name + '.fixture'); p.write_text('synthetic input ' + name)
        inputs[name] = fingerprint(p)
    output = project / 'runs/probe'; native = output / 'native-allocation'
    native.mkdir(parents=True)
    original = project / 'runs/submission.json'
    submission = {'status': 'submitted', 'job_id': '7', 'requested_ranks': 4,
                  'requested_nodes': 1, 'reserved_cores_per_rank': 1,
                  'memory_mb_per_rank': 1024, 'resource_kind': 'core', 'exclusive': True}
    save_new(original, submission); save_new(native / 'submission.json', submission)
    (native / 'allocation.txt').write_text('synthetic-node 4 4\n')
    config = {'schema_version': 2, 'witness_protocol': observer.PROTOCOL,
              'scheduler_job_id': '7', 'ranks': 4, 'nodes': 1,
              'project': str(project), 'output': str(output), 'app_commit': '4' * 40,
              'requested_native_submission': str(original), 'inputs': inputs,
              'isolation_policy': 'native_exclusive_allocation_v1',
              'native_capture_mode': observer.MODE,
              'source_fingerprints': {name: fingerprint(sdk / name) for name in observer.SOURCE_NAMES}}
    config['source_fingerprints'].update({'app/' + name: fingerprint(project / name)
                                         for name in observer.APP_SOURCE_NAMES})
    raw = {'data': {'successData': [{'jobId': '7', 'state': 'RUNNING', 'exclusive': True,
            'user': user or pwd.getpwuid(os.getuid()).pw_name,
            'resGroups': [{'replica': 4, 'nnodes': '1', 'ntasksPerNode': 4,
                'affinityRequest': ['core[count=1]'],
                'resReq': {'mem': 1024, 'affResource': {'core': 1}},
                'resAlloc': {'cpu': 1, 'mem': 1024},
                'nodeResUsages': [{'execNode': 'synthetic-node'}]}]}]}}
    cli = directory / 'synthetic-djob'
    cli.write_text('#!' + sys.executable + '\nimport json,sys\n'
                   'assert sys.argv[1:]==["-ll","-J","7"]\n'
                   'print(json.dumps(' + repr(raw) + '))\n')
    cli.chmod(0o755); cli_fp = fingerprint(cli)
    request = {'schema_version': 2, 'kind': 'ns_exo_external_native_observation_request',
               'capture_mode': observer.MODE, 'witness_protocol': observer.PROTOCOL,
               'request_nonce': 'a' * 32, 'created_ns': 123,
               'scheduler_job_id': '7', 'ranks': 4, 'nodes': 1,
               'requested_native_submission': str(original),
               'submission': fingerprint(original),
               'submission_snapshot': fingerprint(native / 'submission.json'),
               'allocation_snapshot': fingerprint(native / 'allocation.txt'),
               'allocation_file_observed': fingerprint(native / 'allocation.txt'),
               'source_intent': config, 'source_intent_sha256': observer.canonical_sha(config),
               'expected_observer_cli': {key: cli_fp[key] for key in ('path', 'bytes', 'sha256')}}
    path = native / 'request.json'; save_new(path, request)
    args = SimpleNamespace(request=path, expected_submission=original, expected_job_id='7',
                           ranks=4, nodes=1, expected_project=project,
                           expected_app_commit='4' * 40, cli=cli,
                           cli_sha256=cli_fp['sha256'], wait_seconds=1)
    return args, request


def check(output):
    args, base = fixture(output / 'positive')
    def validate(request):
        return observer.validate_request(request, args.request, args.expected_submission,
                                         '7', 4, 1, args.expected_project, '4' * 40)
    validate(base)
    checks = [{'name': 'complete-source-bound-request', 'passed': True}]
    mutations = [
        ('foreign-job', lambda r: r.__setitem__('scheduler_job_id', '8')),
        ('foreign-P', lambda r: r.__setitem__('ranks', 8)),
        ('invalid-request-nonce', lambda r: r.__setitem__('request_nonce', 'a' * 31)),
        ('missing-request-event', lambda r: r.pop('created_ns')),
        ('foreign-original-submission', lambda r: r.__setitem__('requested_native_submission', '/other.json')),
        ('incomplete-SDK', lambda r: r['source_intent']['source_fingerprints'].pop('runtime_probe_policy.py')),
        ('different-application', lambda r: r['source_intent'].__setitem__('app_commit', '5' * 40)),
        ('changed-source', lambda r: r['source_intent']['source_fingerprints']['runtime_probe.py'].__setitem__('sha256', '0' * 64)),
        ('changed-input', lambda r: r['source_intent']['inputs']['profile'].__setitem__('sha256', '0' * 64)),
        ('malformed-compute-Python-descriptor', lambda r: r['source_intent']['inputs']['worker_python'].__setitem__('sha256', 'not-a-hash')),
        ('foreign-allocation-snapshot', lambda r: r['allocation_snapshot'].__setitem__('path', '/other.txt')),
    ]
    for name, mutate in mutations:
        value = copy.deepcopy(base); mutate(value)
        value['source_intent_sha256'] = observer.canonical_sha(value['source_intent'])
        try:
            validate(value)
        except (ValueError, KeyError, FileNotFoundError):
            checks.append({'name': name, 'passed': True})
        else:
            raise AssertionError(name)
    remote_python = copy.deepcopy(base)
    remote_python['source_intent']['inputs']['worker_python'] = {
        'path': '/compute-only/python3.9', 'resolved_path': '/compute-only/python3.9',
        'bytes': 123, 'sha256': '1' * 64}
    remote_python['source_intent_sha256'] = observer.canonical_sha(remote_python['source_intent'])
    validate(remote_python)
    checks.append({'name': 'compute-Python-does-not-assume-shared-login-system-file', 'passed': True})
    result = observer.observe(args)
    assert result['passed'] and result['PDE_executions'] == result['scheduler_submissions'] == 0
    observation = read_json(args.request.parent / 'observation.json')
    execution = read_json(args.request.parent / 'capture-execution.json')
    assert observation['request']['sha256'] == fingerprint(args.request)['sha256']
    assert observation['source_intent_sha256'] == base['source_intent_sha256']
    assert observation['request_nonce'] == execution['request_nonce'] == base['request_nonce']
    assert observation['request_created_ns'] == execution['request_created_ns'] == base['created_ns']
    assert observation['capture_mode'] == observer.MODE and execution['owned_cleanup']['passed']
    assert observation['observer']['user'] == pwd.getpwuid(os.getuid()).pw_name
    assert observation['observer']['uid'] == os.getuid()
    assert observation['source_input_scope']['compute_local_not_rehashed']['worker_python'] == base['source_intent']['inputs']['worker_python']
    checks.append({'name': 'real-local-mock-CLI-query-cleanup-and-last-atomic-publication', 'passed': True})
    before = fingerprint(args.request.parent / 'observation.json')
    try:
        observer.observe(args)
    except FileExistsError:
        assert fingerprint(args.request.parent / 'observation.json') == before
        checks.append({'name': 'duplicate-observer-cannot-overwrite-response-or-query-again', 'passed': True})
    else:
        raise AssertionError('duplicate observer')
    args2, _ = fixture(output / 'foreign-native-owner', user='synthetic-other-user')
    try:
        observer.observe(args2)
    except ValueError as error:
        assert 'another user' in str(error)
        assert not (args2.request.parent / 'observation.json').exists()
        assert (args2.request.parent / 'native.stdout').is_file()
        assert read_json(args2.request.parent / 'capture-execution.json')['passed'] is True
        checks.append({'name': 'mock-query-exit-zero-does-not-accept-foreign-owner', 'passed': True})
    else:
        raise AssertionError('foreign native owner')
    atomic = output / 'atomic.json'
    observer.publish_new(atomic, {'complete': True})
    before = atomic.read_bytes()
    try:
        observer.publish_new(atomic, {'complete': False})
    except FileExistsError:
        assert atomic.read_bytes() == before
        checks.append({'name': 'atomic-publish-never-replaces-closed-file', 'passed': True})
    else:
        raise AssertionError('atomic overwrite')
    return {'schema_version': 1, 'kind': 'ns_exo_login_observer_bounded_fixtures',
            'passed': True, 'checks': checks, 'count': len(checks),
            'scope': 'Synthetic job/CLI output and actual local subprocess/filesystem checks only. No Donau query, submission, MPI, CPU/library observation, PDE or performance qualification.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); args.output.mkdir(parents=True, exist_ok=False)
    result = check(args.output.resolve())
    save_new(args.output / 'result.json', result)
    print(json.dumps({'passed': True, 'count': result['count'], 'scope': result['scope']}))


if __name__ == '__main__':
    main()
