#!/usr/bin/env python3
"""Replay actual RUNNING/FAILED metadata; never query or repair the failed job."""
import argparse
import copy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'experiments/ddconf'))
from runtime_probe_common import fingerprint, read_json, save_new
from runtime_probe_policy import native_fields


def check():
    directory = ROOT / 'verify/fixtures/native-running-2186342'
    identity = read_json(directory / 'identity.json')
    for row in identity['files']:
        actual = fingerprint(directory / row['name'])
        assert all(actual[key] == row[key] for key in ('bytes', 'sha256'))
    raw, terminal = read_json(directory / 'native.stdout'), read_json(directory / 'terminal.stdout')
    submission = read_json(directory / 'submission.json')
    allocation = (directory / 'allocation.txt').read_text()
    config = {'scheduler_job_id': '2186342', 'ranks': 4, 'nodes': 1}
    running_job, failed_job = raw['data']['successData'][0], terminal['data']['successData'][0]
    assert running_job['state'] == 'RUNNING' and failed_job['state'] == 'FAILED'
    assert failed_job['exitCode'] == 10001 and failed_job['jobExitCode'] == 2
    assert 'affResource' not in running_job['resGroups'][0]['resReq']
    assert failed_job['resGroups'][0]['resReq']['affResource'] == {'core': 1}
    fields = native_fields(raw, submission, allocation, config)
    assert fields['core_request_evidence_source'] == 'running_native_affinity_request_and_actual_allocation'
    assert fields['core_per_rank'] == 1 and fields['hosts'] == ['cn12064']
    checks = [{'name': 'closed-actual-RUNNING-representation-has-independent-core1-facts', 'passed': True},
              {'name': 'same-job-terminal-adds-redundant-field-original-failure-preserved', 'passed': True}]
    def expect_rejection(name, r, s=submission, a=allocation):
        try:
            native_fields(r, s, a, config)
        except (ValueError, KeyError, TypeError):
            checks.append({'name': name, 'passed': True})
        else:
            raise AssertionError(name)
    expect_rejection('actual-FAILED-terminal-is-never-a-RUNNING-observation', terminal)
    mutations = [
        ('present-core2-contradiction', lambda j: j['resGroups'][0]['resReq'].__setitem__('affResource', {'core': 2})),
        ('present-empty-core-evidence-not-missing-key-alternative', lambda j: j['resGroups'][0]['resReq'].__setitem__('affResource', {})),
        ('present-bool-is-not-integer-core1', lambda j: j['resGroups'][0]['resReq'].__setitem__('affResource', {'core': True})),
        ('actual-affinity-flag-false', lambda j: j.__setitem__('hasResourceAffinityReq', False)),
        ('actual-affinity-flag-missing', lambda j: j.pop('hasResourceAffinityReq')),
        ('actual-affinity-flag-malformed', lambda j: j.__setitem__('hasResourceAffinityReq', 'true')),
        ('actual-affinity-request-different', lambda j: j['resGroups'][0].__setitem__('affinityRequest', ['core[count=2]'])),
        ('actual-replica-CPU-two', lambda j: j['resGroups'][0]['resAlloc'].__setitem__('cpu', 2)),
        ('actual-P-different', lambda j: j['resGroups'][0].__setitem__('replica', 8)),
        ('actual-N-different', lambda j: j['resGroups'][0].__setitem__('nnodes', '2')),
        ('actual-ppn-different', lambda j: j['resGroups'][0].__setitem__('ntasksPerNode', 8)),
        ('actual-allocated-memory-different', lambda j: j['resGroups'][0]['resAlloc'].__setitem__('mem', 512)),
        ('actual-own-job-different', lambda j: j.__setitem__('jobId', '2186343')),
        ('actual-exclusive-false', lambda j: j.__setitem__('exclusive', False)),
    ]
    for name, mutate in mutations:
        value = copy.deepcopy(raw); mutate(value['data']['successData'][0])
        expect_rejection(name, value)
    for name, change in [('submitted-core2', {'reserved_cores_per_rank': 2}),
                         ('submitted-resource-kind-slot', {'resource_kind': 'slot'}),
                         ('submitted-own-job-different', {'job_id': '2186343'})]:
        expect_rejection(name, raw, {**submission, **change})
    expect_rejection('actual-native-vs-allocation-host-different', raw, a='cn99999 4 4\n')
    # This is a synthetic rendering of the redundant field, not another actual
    # RUNNING query. Both representations preserve the very same core1 facts.
    rendered = copy.deepcopy(raw)
    rendered['data']['successData'][0]['resGroups'][0]['resReq']['affResource'] = {'core': 1}
    present = native_fields(rendered, submission, allocation, config)
    assert 'core_request_evidence_source' not in present
    assert present == {key: value for key, value in fields.items() if key != 'core_request_evidence_source'}
    checks.append({'name': 'synthetic-redundant-field-present-retains-original-facts', 'passed': True})
    return {'schema_version': 1, 'kind': 'ns_exo_actual_native_running_schema_replay',
            'passed': True, 'count': len(checks), 'checks': checks,
            'original_job_id': '2186342', 'original_attempt_passed': False,
            'scope': 'Read-only interpretation of captured actual job metadata plus explicit counterexamples. Does not rerun/repair/adopt SDK003/005, publish a native observation, run worker/MPI/PDE or establish performance.',
            'new_queries': 0, 'PDE_executed': False, 'source': fingerprint(ROOT / 'experiments/ddconf/runtime_probe_policy.py')}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(); args.output.parent.mkdir(parents=True, exist_ok=True)
    result = check(); save_new(args.output, result)
    print(json.dumps({'passed': True, 'count': result['count'], 'original_attempt_passed': False,
                      'new_queries': 0, 'PDE_executed': False}))


if __name__ == '__main__':
    main()
