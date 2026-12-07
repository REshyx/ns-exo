#!/usr/bin/env python3
"""Cold replay actual closed SDK002 P4/P128 probe records, never launch MPI.

The overall capacity/native failure2186437 is retained. These checks exercise
only the frozen validator's exact fingerprint envelope using its original files.
"""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value)
    return value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--controller', type=Path, default=ROOT / 'experiments/ddconf/mesh_capacity_gate.py')
    parser.add_argument('--hardware-sdk', type=Path, required=True)
    parser.add_argument('--old-controller', type=Path, required=True)
    parser.add_argument('--p4-probe', type=Path, required=True)
    parser.add_argument('--p128-probe', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--timeout-seconds', type=int, default=60)
    args = parser.parse_args()
    gate = module('capacity_closed_replay_candidate', args.controller.resolve())
    gate.require(10 <= args.timeout_seconds <= 120, 'bounded 10..120 second replay required')
    gate.fresh(args.output); args.output.parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    result = {'schema_version': 1, 'kind': 'ns_exo_capacity_closed_probe_cold_replay', 'passed': False,
              'scope': 'Actual closed metadata only; no amendment to old failed capacity job, no main/PDE/performance admission.',
              'controller': gate.fp(args.controller), 'old_controller': gate.fp(args.old_controller),
              'timeout_seconds': args.timeout_seconds, 'cases': [], 'new_MPI': 0,
              'new_submissions': 0, 'new_native_queries': 0, 'new_large_input_reads': 0,
              'original_capacity_job2186437_passed': False, 'performance_qualified': False,
              'linear_success': None, 'transient_success': None, 'large_pde_success': None}
    checks = []
    def check(name, condition):
        gate.require(time.monotonic() - started < args.timeout_seconds, 'closed replay deadline')
        gate.require(condition, name); checks.append({'name': name, 'passed': True})
    try:
        _, dependency_records = gate.load_hardware(args.hardware_sdk)
        result['hardware_dependency_sources'] = dependency_records
        check('old immutable source is exact failed SDK001', result['old_controller']['sha256'] ==
              'bac28b64a889adb67ee5be7cc0248ec65f6852c98004c6e8b07219ab559d8985')
        old = module('capacity_closed_replay_original_failed', args.old_controller.resolve())
        common = sys.modules['runtime_probe_common']
        for size, job, directory in [(4, '2186251', args.p4_probe.resolve()), (128, '2186437', args.p128_probe.resolve())]:
            source_result = gate.read(directory / 'result.json')
            source_config = gate.read(directory / 'config.json')
            before = {'result': gate.fp(directory / 'result.json'), 'config': gate.fp(directory / 'config.json'),
                      'launch': gate.fp(directory / 'launch/launch-evidence.json')}
            check('actual P%d own closed source/identity' % size, source_config['scheduler_job_id'] == job and
                  source_config['ranks'] == size and source_config['nodes'] == 1 and source_result['passed'] is True)
            probe, config, launch, artifacts = gate.replay_probe(directory, size, 1)
            check('fixed actual API fully replays original P%d with unknown kernel retained' % size,
                  probe['passed'] is True and probe['hardware_observed'] is True and probe['runtime_libraries_match'] is True and
                  probe['kernel_cpuset']['status'] == 'unknown_unreadable' and probe['hardware_qualification_passed'] is False)
            failure = None
            try:
                old.replay_probe(directory, size, 1)
            except ValueError as error:
                failure = str(error)
            check('original SDK001 exactly reproduces P%d envelope failure' % size, failure == 'probe replay differs: passed')
            worker = directory / 'worker-records'
            records = [gate.read(path) for path in sorted(worker.glob('rank-*.json'))]
            witnesses = [gate.read(path) for path in sorted(worker.glob('host-*.json'))]
            elections = [{'record': gate.read(path), 'fingerprint': common.fingerprint(path)}
                         for path in sorted(worker.glob('election-*.json'))]
            source_elections = copy.deepcopy(elections)
            negative = []
            for label, alter in [
                ('missing-resolved_path', lambda fp: fp.pop('resolved_path')),
                ('null-resolved_path', lambda fp: fp.update(resolved_path=None)),
                ('different-resolved_path', lambda fp: fp.update(resolved_path='/different/closed/election.json')),
                ('different-bytes', lambda fp: fp.update(bytes=fp['bytes'] + 1)),
                ('different-sha256', lambda fp: fp.update(sha256='0' * 64)),
            ]:
                bad = copy.deepcopy(elections); alter(bad[0]['fingerprint'])
                rejected = common.validate(config, launch, records, witnesses, bad)
                check('P%d strict frozen validator rejects %s' % (size, label), rejected['passed'] is False and
                      rejected['runtime_libraries_match'] is False and any('witness election/config identity' in
                      message for message in rejected['library_errors']))
                negative.append({'name': label, 'passed': True, 'library_errors': rejected['library_errors']})
            check('P%d negative cases do not mutate original envelope or result' % size,
                  elections == source_elections and source_result == gate.read(directory / 'result.json'))
            after = {'result': gate.fp(directory / 'result.json'), 'config': gate.fp(directory / 'config.json'),
                     'launch': gate.fp(directory / 'launch/launch-evidence.json')}
            check('P%d original files remain byte-identical' % size, before == after)
            result['cases'].append({'ranks': size, 'original_probe_job_id': job, 'original_capacity_job_passed':
                                   False if size == 128 else None, 'directory': str(directory), 'original_proofs': before,
                                   'actual_probe_passed': True, 'fixed_replay_passed': True,
                                   'old_replay_error': failure, 'artifact_files_reverified': len(artifacts),
                                   'election_fingerprints': [row['fingerprint'] for row in elections],
                                   'negatives': negative, 'source_unchanged': True,
                                   'kernel_cpuset_status': probe['kernel_cpuset']['status'],
                                   'hardware_qualification_passed': False, 'performance_qualified': False})
        check('candidate controller remains unchanged', gate.fp(args.controller) == result['controller'])
        result.update(passed=True, checks=checks, checks_count=len(checks))
    except BaseException as error:
        result.update(error=type(error).__name__ + ': ' + str(error), checks=checks, checks_count=len(checks))
    result['wall_seconds'] = time.monotonic() - started
    gate.save(args.output, result)
    print(json.dumps({'passed': result['passed'], 'checks_count': len(checks), 'output': gate.fp(args.output),
                      'new_MPI': 0, 'new_submissions': 0, 'original_capacity_job2186437_passed': False}))
    return 0 if result['passed'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
