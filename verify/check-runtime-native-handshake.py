#!/usr/bin/env python3
"""Bounded inner/outer handshake using a local mock CLI, never Donau/MPI."""
import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'experiments/ddconf'))
import runtime_probe_policy as policy
import runtime_probe_observer as observer
from runtime_probe_common import fingerprint, read_json, save_atomic_new, save_new


def check(output):
    spec = importlib.util.spec_from_file_location('observer_fixtures', ROOT / 'verify/check-runtime-login-observer.py')
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    args, base = module.fixture(output / 'positive')
    config = copy.deepcopy(base['source_intent'])
    sdk = Path(config['source_fingerprints']['runtime_probe.py']['path']).parent
    for name in observer.SOURCE_NAMES:
        (sdk / name).write_bytes((ROOT / 'experiments/ddconf' / name).read_bytes())
        config['source_fingerprints'][name] = fingerprint(sdk / name)
    config['inputs']['worker_python'] = {'path': '/compute-only/python3.9', 'resolved_path': '/compute-only/python3.9',
                                         'bytes': 123, 'sha256': '1' * 64}
    config['native_wait_seconds'] = 5
    config['output'] = str(args.expected_project / 'runs/inner-handshake')
    Path(config['output']).mkdir()
    args.request = Path(config['output']) / 'native-allocation/request.json'
    args.wait_seconds = 3
    prior_cli = policy.OBSERVER_CLI
    policy.OBSERVER_CLI = {key: fingerprint(args.cli)[key] for key in ('path', 'bytes', 'sha256')}
    old_env = {key: os.environ.get(key) for key in ('CCS_JOB_ID', 'CCS_ALLOC_FILE')}
    os.environ['CCS_JOB_ID'] = '7'
    os.environ['CCS_ALLOC_FILE'] = base['allocation_snapshot']['path']
    box = {}
    def inner():
        try: box['observation'] = policy.capture_external(args.request.parent, config)
        except BaseException as error: box['error'] = error
    thread = threading.Thread(target=inner)
    try:
        thread.start()
        result = observer.observe(args)
        thread.join(timeout=8)
        assert not thread.is_alive() and 'error' not in box, box
        assert result['passed'] and box['observation']['capture_mode'] == observer.MODE
        request = read_json(args.request); response = box['observation']; request_fp = fingerprint(args.request)
        assert request['source_intent'] == config
        assert response['request_nonce'] == request['request_nonce']
        assert response['source_input_scope']['compute_local_not_rehashed']['worker_python'] == config['inputs']['worker_python']
        checks = [{'name': 'real-inner-wait-outer-mock-query-atomic-response', 'passed': True},
                  {'name': 'compute-local-Python-not-required-on-login', 'passed': True}]
        for name, mutate in [
            ('wrong-response-nonce', lambda r: r.__setitem__('request_nonce', '0' * 32)),
            ('wrong-response-event', lambda r: r.__setitem__('request_created_ns', 1)),
            ('wrong-request-FP', lambda r: r['request'].__setitem__('sha256', '0' * 64)),
            ('wrong-observer-source', lambda r: r['observer']['source'].__setitem__('sha256', '0' * 64)),
            ('wrong-observer-CLI', lambda r: r['observer']['cli'].__setitem__('sha256', '0' * 64)),
            ('wrong-source-intent', lambda r: r.__setitem__('source_intent_sha256', '0' * 64)),
            ('no-capture-mode-fallback', lambda r: r.__setitem__('capture_mode', 'in_allocation_cli_v1')),
        ]:
            bad = copy.deepcopy(response); mutate(bad)
            try: policy.external_links(request, request_fp, bad, config)
            except (ValueError, KeyError): checks.append({'name': name, 'passed': True})
            else: raise AssertionError(name)
        before = args.request.read_bytes()
        try: save_atomic_new(args.request, {'overwrite': True})
        except FileExistsError: assert args.request.read_bytes() == before
        else: raise AssertionError('atomic request overwrite')
        checks.append({'name': 'compute-request-cannot-be-overwritten', 'passed': True})
    finally:
        thread.join(timeout=8)
        policy.OBSERVER_CLI = prior_cli
        for key, value in old_env.items():
            if value is None: os.environ.pop(key, None)
            else: os.environ[key] = value
    return {'schema_version': 2, 'kind': 'ns_exo_external_handshake_local_mock', 'passed': True,
            'count': len(checks), 'checks': checks,
            'scope': 'Real local thread/subprocess/filesystem handshake against synthetic own-job JSON only. No Donau query, MPI, worker CPU/library or PDE/performance qualification.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); args.output.mkdir(parents=True, exist_ok=False)
    result = check(args.output.resolve()); save_new(args.output / 'result.json', result)
    print(json.dumps({'passed': result['passed'], 'count': result['count'], 'scope': result['scope']}))


if __name__ == '__main__':
    main()
