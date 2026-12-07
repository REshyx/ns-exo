#!/usr/bin/env python3
"""Outer import isolation controls; optional real frozen-SDK metadata replay only."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value)
    return value


fixture = load('outer_owner_synthetic_fixture', ROOT / 'verify/check-rc-fixed-gates.py')
solver, cap, policy = fixture.solver, fixture.cap, fixture.policy


def real_case(args):
    request = dict(schema_version=2, policy_id=policy.POLICY_ID,
                   cohort=policy.registered()['cohort'], profile_name=policy.PROFILE_NAME)
    old = cap.fp(args.sdk002 / 'experiments/ddconf/runtime_probe_common.py')
    newer = cap.fp(args.sdk004 / 'experiments/ddconf/runtime_probe_common.py')
    selected = policy.registered()
    expected = cap.pinned(selected['owned_processes_common'])
    result = {'case': args.case, 'passed': False, 'sdk002_common': old, 'sdk004_common': newer,
              'registered_common': expected, 'new_MPI_launches': 0, 'new_scheduler_queries': 0}
    if args.case.startswith('foreign-'):
        sdk = args.sdk002 if args.case.endswith('002') else args.sdk004
        path = sdk / 'experiments/ddconf/runtime_probe_common.py'
        foreign = load('runtime_probe_common', path)
        assert 'runtime_probe_common' not in sys.modules
        sys.modules['runtime_probe_common'] = foreign
        try: cap.load_hardware(args.sdk002, request)
        except ValueError as error:
            assert 'not the registered APP source' in str(error)
            assert sys.modules['runtime_probe_common'] is foreign
            result.update(passed=True, exact_rejection=str(error), existing_module_not_replaced=True)
        return result
    if args.case == 'legacy-sdk002':
        owner, refs = cap.load_hardware(args.sdk002)
        actual = cap.fp(sys.modules['runtime_probe_common'].__file__)
        assert actual == old
        result.update(passed=True, original_legacy_import=actual, source_proofs=refs)
        return result
    owner, refs = (solver.load_owner(args.sdk004, request) if args.case == 'formal-owner'
                   else cap.load_hardware(args.sdk002, request))
    common = sys.modules['runtime_probe_common']
    assert cap.fp(common.__file__) == expected and 'runtime_probe_policy' not in sys.modules
    assert 'runtime_probe_processes' not in sys.modules
    assert cap.fp(owner.__init__.__code__.co_filename) == selected['owned_processes_source']
    result.update(passed=True, outer_common=cap.fp(common.__file__), source_proofs=refs)
    if args.case in ('replay128', 'replay256', 'child-failure'):
        p = 256 if args.case == 'replay256' else 128
        directory = args.probe256 if p == 256 else args.probe128
        if args.case == 'child-failure': directory = args.output.parent / 'uncreated-probe'
        request.update(ranks=p, nodes=p // 128, python=sys.executable, project=str(ROOT),
                       hardware_sdk=str(args.sdk002), deadlines={'postprocess': 120})
        log = args.output.with_name(args.output.stem + '-replay.json')
        if args.case == 'child-failure':
            try: cap.replay_for_request(directory, request, owner, log)
            except ValueError as error:
                assert 'isolated original SDK002 replay failed' in str(error)
                assert not directory.exists() and sys.modules['runtime_probe_common'] is common
                result.update(expected_child_failure_rejected=True, exact_rejection=str(error), original_log=cap.fp(log))
            else: raise AssertionError('Failed child was accepted')
        else:
            (probe, config, launch, proofs), step = cap.replay_for_request(directory, request, owner, log)
            assert probe == cap.read(directory / 'result.json')
            original = cap.read(directory / 'config.json'); original['config_sha256'] = cap.fp(directory / 'config.json')['sha256']
            assert config == original and launch == cap.read(directory / 'launch/launch-evidence.json')
            assert all(cap.same(cap.fp(row['path']), row) for row in proofs)
            assert sys.modules['runtime_probe_common'] is common and 'runtime_probe_policy' not in sys.modules
            result.update(original_probe_matches=True, original_raw_proofs_match=True, raw_proof_count=len(proofs),
                          isolated_replay=step, parent_import_unchanged=True)
    assert cap.fp(common.__file__) == expected and cap.fp(old['path']) == old and cap.fp(newer['path']) == newer
    return result


def synthetic(args):
    checks = []
    def check(name, value):
        assert value, name; checks.append({'name': name, 'passed': True})
    def reject(name, call, token):
        try: call()
        except ValueError as error: check(name, token in str(error)); return
        raise AssertionError('Unexpected acceptance: ' + name)
    source_registry = copy.deepcopy(policy.REGISTRATION)
    with tempfile.TemporaryDirectory(prefix='rc-outer-import-') as temporary:
        tmp = Path(temporary).resolve(); reg = fixture.registration(tmp / 'synthetic-registry')
        req = {'schema_version': 2, 'policy_id': policy.POLICY_ID}
        with fixture.synthetic_registry(reg), mock.patch.dict(sys.modules):
            sys.modules.pop('runtime_probe_common', None)
            owner, refs = policy.outer_owner(req, None, cap.pinned)
            common = sys.modules['runtime_probe_common']
            check('first_outer_import_is_registered_path', Path(common.__file__).resolve() == Path(reg['owned_processes_common']['path']))
            check('helper_and_actual_common_all_fingerprinted', len(refs) == 3 and refs[1] == refs[2])
            again, _ = policy.outer_owner(req, None, cap.pinned)
            check('repeated_outer_load_does_not_replace_common', sys.modules['runtime_probe_common'] is common)
            with mock.patch.object(cap, 'hardware_sources', return_value=[]):
                loaded, _ = cap.load_hardware(tmp / 'unimported-legacy-sdk', req)
                check('RC_capacity_does_not_import_old_worker_modules', loaded is not None and 'runtime_probe_policy' not in sys.modules)
            foreign_path = tmp / 'byte-identical-foreign-common.py'
            foreign_path.write_bytes(Path(common.__file__).read_bytes())
            foreign = load('foreign_owner_common', foreign_path)
            with mock.patch.dict(sys.modules, {'runtime_probe_common': foreign}):
                reject('even_byte_identical_foreign_path_is_not_registered_APP', lambda: policy.outer_owner(req, None, cap.pinned), 'not the registered APP source')
                check('foreign_import_not_replaced', sys.modules['runtime_probe_common'] is foreign)
            replay_request = dict(req, python=sys.executable, project=str(tmp), hardware_sdk=str(tmp / 'sdk'),
                                  ranks=128, nodes=1, deadlines={'postprocess': 120})
            with mock.patch.object(cap, 'invoke', return_value={'passed': False}), mock.patch.object(cap, 'read', side_effect=AssertionError('must not parse failed child')):
                reject('failed_child_rejected_before_reading_its_claims', lambda: cap.replay_for_request(tmp / 'probe', replay_request, owner, tmp / 'unused.json'), 'isolated original SDK002 replay failed')
            payload = {'schema_version': 1, 'kind': 'ns_exo_isolated_sdk002_probe_replay', 'passed': True,
                       'ranks': 128, 'nodes': 1, 'hardware_sdk': replay_request['hardware_sdk'], 'directory': str(tmp / 'probe'),
                       'validator_import_scope': 'original_sdk002_only', 'new_MPI_launches': 0, 'new_scheduler_queries': 0,
                       'sdk_source_fingerprints': [], 'probe': {}, 'config': {}, 'launch': {}, 'proofs': []}
            for key, value in [('ranks', 256), ('hardware_sdk', '/foreign'), ('validator_import_scope', 'outer'), ('passed', False), ('sdk_source_fingerprints', [{}])]:
                bad = dict(payload, **{key: value})
                with mock.patch.object(cap, 'invoke', return_value={'passed': True}), mock.patch.object(cap, 'read', return_value=bad), mock.patch.object(cap, 'hardware_sources', return_value=[]):
                    reject('replay_payload_rejects_' + key, lambda: cap.replay_for_request(tmp / 'probe', replay_request, owner, tmp / 'unused.json'), 'isolated SDK002')
            original_pin, original_read = solver.pinned, solver.read
            index_path = str(tmp / 'sdk004/source-index.json')
            def pin(row, expected=None): return row if row.get('path') == index_path else original_pin(row, expected)
            def read(path): return {'source_commit': solver.HARDWARE_SOURCE, 'files': []} if str(path) == index_path else original_read(path)
            with mock.patch.object(solver, 'pinned', side_effect=pin), mock.patch.object(solver, 'read', side_effect=read), mock.patch.object(solver, 'module', side_effect=AssertionError('must not import SDK004 owner')):
                loaded, _ = solver.load_owner(tmp / 'sdk004', req)
                check('RC_formal_does_not_import_frozen_owner', loaded is not None and sys.modules['runtime_probe_common'] is common)
        check('production_registration_unchanged', policy.REGISTRATION == source_registry)
        check('formal_helper_pin_matches_current_capacity', cap.fp(cap.__file__)['sha256'] == solver.CAPACITY_HELPER_SHA)
    return {'schema_version': 1, 'kind': 'ns_exo_rc_outer_owner_synthetic_controls', 'passed': True,
            'checks': checks, 'checks_count': len(checks), 'scope': 'Synthetic import-routing/refusal controls only',
            'actual_capacity_success': None, 'new_MPI_launches': 0, 'new_scheduler_queries': 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--case', choices=('capacity-owner', 'formal-owner', 'legacy-sdk002', 'foreign-sdk002', 'foreign-sdk004', 'replay128', 'replay256', 'child-failure'), help=argparse.SUPPRESS)
    parser.add_argument('--sdk002', type=Path); parser.add_argument('--sdk004', type=Path)
    parser.add_argument('--probe128', type=Path); parser.add_argument('--probe256', type=Path)
    args = parser.parse_args(); assert not args.output.exists()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    value = real_case(args) if args.case else synthetic(args)
    cap.save(args.output, value); print(json.dumps({'passed': value['passed'], 'checks': value.get('checks_count'), 'case': args.case}))
    return 0 if value['passed'] else 1


if __name__ == '__main__': raise SystemExit(main())
