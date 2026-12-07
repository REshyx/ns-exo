#!/usr/bin/env python3
"""Plan/run an external CPU and per-host library observation; never submit."""
import argparse
import copy
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from runtime_probe_common import (CPU_FIELDS, CPU_NAMES, bounded, cpu_class, fingerprint, identity_equal, parse_ldd,
                                  read_json, require, save_new, validate)
from runtime_probe_processes import OwnedProcesses
from runtime_probe_policy import CAPTURE_MODES, POLICIES, PROTOCOL, capture_external, capture_native

HERE = Path(__file__).resolve().parent
SOURCES = ('runtime_probe.py', 'runtime_probe_common.py', 'runtime_probe_worker.py',
           'runtime_probe_processes.py', 'runtime_probe_policy.py', 'runtime_probe_observer.py')
APP_SOURCES = ('experiments/ddconf/platforms/launch.sh', 'experiments/ddconf/platforms/launch.py',
               'experiments/ddconf/platforms/rank_wrapper.py',
               'experiments/ddconf/platforms/runtime_affinity.py',
               'experiments/ddconf/platforms/transport_env.py', 'dawn-env.sh')


def review_identity(reference, actual):
    # The previously pinned profile review has path/bytes/SHA descriptors, not
    # resolved_path. Require that its literal absolute path is the current real
    # path; do not silently accept an alias or weaken worker fingerprint checks.
    return (reference.get('bytes') == actual['bytes'] and reference.get('sha256') == actual['sha256'] and
            os.path.normpath(reference.get('path', '')) == os.path.normpath(actual['resolved_path']))


def make_plan(args):
    app, output = args.project.resolve(), args.output.absolute()
    require(not output.exists(), 'output already exists')
    require(not any(parent.is_symlink() for parent in (output,) + tuple(output.parents)),
            'output ancestor is a symlink')
    require(1 <= args.ranks <= 1024 and 1 <= args.nodes <= args.ranks and
            args.ranks % args.nodes == 0, 'invalid ranks/nodes')
    require(20 <= args.timeout <= 300, 'timeout must be 20..300 seconds')
    require(args.ranks <= 4 or args.postprocess_seconds is not None,
            'P>4 requires an explicitly reviewed --postprocess-seconds budget')
    postprocess = args.postprocess_seconds if args.postprocess_seconds is not None else 15
    require(15 <= postprocess <= 120, 'postprocess budget must be 15..120 seconds')
    require(args.ucx_tls == 'tcp,sm,self', 'this reviewed probe requires explicit tcp,sm,self')
    inputs = {name: fingerprint(path) for name, path in {
        'profile': args.profile.resolve(), 'loader_review': args.loader_review.resolve(),
        'build_receipt': app / 'build/ddconf-build.json', 'app_executable': app / 'ns_fem',
        'worker_python': args.python.resolve()}.items()}
    require(inputs['profile']['sha256'] == args.profile_sha256, 'profile SHA differs')
    require(inputs['loader_review']['sha256'] == args.loader_review_sha256, 'loader review SHA differs')
    review = read_json(args.loader_review)
    require(review.get('kind') == 'ns_exo_szcs_fixed_neon_profile_review' and review.get('passed') is True,
            'unexpected profile review')
    require(review_identity(review['profile'], inputs['profile']), 'profile differs from review')
    require(review_identity(review['reviewed_app']['build_receipt'], inputs['build_receipt']),
            'build receipt differs from profile review')
    build = read_json(app / 'build/ddconf-build.json')
    require(build.get('passed') is True, 'build failed')
    require(build['executable']['sha256'] == inputs['app_executable']['sha256'] and
            build['executable']['bytes'] == inputs['app_executable']['bytes'], 'app binary differs from build')
    require(review['reviewed_app']['binary']['sha256'] == inputs['app_executable']['sha256'], 'app differs from profile review')
    libraries = review['seven_libraries']
    require(len(libraries) == 7, 'exactly seven reviewed KML libraries required')
    ldd = parse_ldd(build['dependencies']['ldd'].get('stdout', build['dependencies']['ldd'].get('output')))
    require({name: path for name, path in ldd.items() if '/kml/gcc/' in path} ==
            {name: value['path'] for name, value in libraries.items()}, 'build KML differs from profile')
    petsc = [name for name in ldd if name.startswith('libpetsc')]
    require(len(petsc) == 1, 'ambiguous PETSc in build ldd')
    expected = None
    if args.expected_cpu_class:
        inputs['expected_cpu_class'] = fingerprint(args.expected_cpu_class.resolve())
        expected_doc = read_json(args.expected_cpu_class)
        require(expected_doc.get('schema_version') == 1 and
                expected_doc.get('kind') == 'ns_exo_expected_cpu_class', 'expected CPU class schema')
        expected = expected_doc.get('class')
        require(isinstance(expected, dict) and set(expected) == set(CPU_FIELDS), 'expected CPU class fields')
        require(isinstance(expected['features'], list) and expected['features'] == sorted(set(expected['features'])),
                'expected features must be canonical sorted values')
        fields = {CPU_NAMES[key]: (' '.join(expected[key]) if key == 'features' else expected[key])
                  for key in CPU_FIELDS}
        require(cpu_class(fields) == expected, 'expected CPU class is not canonical')
    sources = {name: fingerprint(HERE / name) for name in SOURCES}
    sources.update({'app/' + name: fingerprint(app / name) for name in APP_SOURCES})
    head = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=app, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, timeout=10)
    dirty = subprocess.run(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=app,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=10)
    require(head.returncode == dirty.returncode == 0 and not dirty.stdout.strip(), 'APP tracked source not clean')
    require(head.stdout.strip() == build['source']['commit'], 'APP commit differs from build')
    require(args.isolation_policy in POLICIES, 'unknown isolation policy')
    require((args.native_submission is not None) == (args.isolation_policy == 'native_exclusive_allocation_v1'),
            'native-exclusive policy requires its explicit own-job submission path; default policy does not use it')
    native_mode = None
    native_wait = None
    if args.native_submission:
        native_mode = args.native_capture_mode or 'in_allocation_cli_v1'
        if native_mode == 'external_login_observer_v1':
            native_wait = args.native_wait_seconds if args.native_wait_seconds is not None else 90
            require(5 <= native_wait <= 180, 'external observer wait must be 5..180 seconds')
        else:
            require(args.native_wait_seconds is None, 'wait applies only to external observer mode')
    else:
        require(args.native_capture_mode is None and args.native_wait_seconds is None, 'kernel policy does not capture native facts')
    config = {'schema_version': 2, 'kind': 'ns_exo_external_cpu_library_probe_config',
              'witness_protocol': PROTOCOL, 'isolation_policy': args.isolation_policy,
              'native_capture_mode': native_mode, 'native_wait_seconds': native_wait,
              'requested_native_submission': str(args.native_submission.resolve()) if args.native_submission else None,
              'project': str(app), 'output': str(output), 'ranks': args.ranks, 'nodes': args.nodes,
              'ucx_tls': args.ucx_tls, 'timeout_seconds': args.timeout,
              'postprocess_limit_seconds': postprocess,
              'worker_timeout_seconds': max(10, args.timeout - 10),
              'observation_only': args.observation_only, 'expected_cpu_class': expected,
              'source_fingerprints': sources, 'inputs': inputs, 'libraries': libraries,
              'petsc_soname': petsc[0], 'petsc_ldd_path': ldd[petsc[0]],
              'app_commit': head.stdout.strip(),
              'scope': 'External runtime observation. No ns_fem invocation or PDE gate. The frozen launcher sees Python as its executable, so its missing libpetsc fingerprint is expected; the per-host witness separately resolves ns_fem.'}
    command = [str(app / 'experiments/ddconf/platforms/launch.sh'), 'szcs', str(args.ranks),
               str(args.python.resolve()), str(HERE / 'runtime_probe_worker.py'),
               '--config', str(output / 'config.json'), '--config-sha256', '{CONFIG_SHA256}']
    environment = {'DDCONF_RUN_DIR': str(output / 'launch'), 'DDCONF_EXPECT_NODES': str(args.nodes),
                   'NS_EXO_PLATFORM_ENV': str(args.profile.resolve()), 'UCX_TLS': args.ucx_tls,
                   'DDCONF_THREADS': '1', 'DDCONF_RUNTIME_AUDIT_SECONDS': '2',
                   'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1'}
    return {'schema_version': 2, 'kind': 'ns_exo_external_runtime_probe_plan', 'witness_protocol': PROTOCOL, 'passed': True,
            'config': config, 'command': command, 'environment_overrides': environment,
            'per_host_kml_hash_bytes': sum(row['bytes'] for row in libraries.values()),
            'native_actual_evidence': native_mode or 'not requested',
            'minimum_outer_budget_seconds': args.timeout + 15 + postprocess +
                (native_wait if native_mode == 'external_login_observer_v1' else 27 if native_mode else 0),
            'requires_native_allocation': True, 'scheduler_submission': False,
            'output_directory_must_remain_absent_until_run': True}


def read_records(directory, pattern, cap):
    paths = sorted(directory.glob(pattern))
    require(len(paths) <= cap, 'too many probe artifacts')
    return [read_json(path) for path in paths]


def execute(plan):
    config = copy.deepcopy(plan['config'])
    output = Path(config['output'])
    require(os.environ.get('CCS_JOB_ID') and Path(os.environ.get('CCS_ALLOC_FILE', '/nonexistent')).is_file(),
            'run requires a Donau allocation; plan never submits')
    config['scheduler_job_id'] = os.environ['CCS_JOB_ID']
    output.mkdir(parents=True, exist_ok=False)
    (output / 'launch').mkdir()
    (output / 'worker-records').mkdir()
    save_new(output / 'plan.json', plan)
    env = dict(os.environ, **plan['environment_overrides'])
    result, process, owned, config_fp, native = None, None, None, None, None
    execution = {'schema_version': 2, 'passed': False,
                 'started_ns': time.time_ns(), 'timeout_seconds': config['timeout_seconds'],
                 'postprocess_limit_seconds': config['postprocess_limit_seconds'], 'cleanup_limit_seconds': 15}
    old_signals = {}
    def interrupted(signum, _frame):
        raise InterruptedError('probe controller signal ' + str(signum))
    try:
        for number in (signal.SIGTERM, signal.SIGINT):
            old_signals[number] = signal.signal(number, interrupted)
        if config['isolation_policy'] == 'native_exclusive_allocation_v1':
            native = (capture_external if config['native_capture_mode'] == 'external_login_observer_v1'
                      else capture_native)(output / 'native-allocation', config)
            config['inputs']['native_submission'] = fingerprint(config['requested_native_submission'])
            config['inputs']['native_observation'] = fingerprint(output / 'native-allocation/observation.json')
            if config['native_capture_mode'] == 'external_login_observer_v1':
                config['inputs']['native_request'] = fingerprint(output / 'native-allocation/request.json')
        save_new(output / 'config.json', config)
        config_fp = fingerprint(output / 'config.json')
        config['config_sha256'] = config_fp['sha256']
        command = [config_fp['sha256'] if item == '{CONFIG_SHA256}' else item for item in plan['command']]
        execution['command'] = command
        with (output / 'process.log').open('x') as log:
            process = subprocess.Popen(command, cwd=config['project'], env=env,
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                       start_new_session=True)
            owned = OwnedProcesses(process.pid)
            deadline = time.monotonic() + config['timeout_seconds']
            while process.poll() is None:
                owned.snapshot()
                require(time.monotonic() < deadline, 'probe launch deadline exceeded')
                time.sleep(0.1)
            execution['exit_code'] = process.returncode
            execution['passed'] = process.returncode == 0
    except BaseException as error:
        execution['error'] = type(error).__name__ + ': ' + str(error)
    finally:
        # Keep signal interruptions from bypassing owned cleanup.
        for number in old_signals:
            signal.signal(number, signal.SIG_IGN)
        try:
            execution['owned_cleanup'] = owned.stop(process) if owned is not None else {
                'passed': process is None, 'remaining_running': [], 'scope': 'no child started'}
        except BaseException as error:
            execution['owned_cleanup'] = {'passed': False, 'error': str(error)}
        for number, handler in old_signals.items():
            signal.signal(number, handler)
        execution['finished_ns'] = time.time_ns()
        save_new(output / 'execution.json', execution)
    try:
        post_started = time.monotonic()
        post_deadline = post_started + config['postprocess_limit_seconds']
        launch = read_json(output / 'launch/launch-evidence.json', 16 * 1024**2)
        rows = read_records(output / 'worker-records', 'rank-*.json', config['ranks'] + 1)
        hosts = read_records(output / 'worker-records', 'host-*.json', config['nodes'] + 1)
        elections = [{'record': read_json(path), 'fingerprint': fingerprint(path)}
                     for path in sorted((output / 'worker-records').glob('election-*.json'))]
        require(len(elections) <= config['nodes'] + 1, 'too many host election files')
        native_raw = read_json(output / 'native-allocation/native.stdout', 4 * 1024**2) if native else None
        native_submission = read_json(output / 'native-allocation/submission.json') if native else None
        allocation_text = bounded(output / 'native-allocation/allocation.txt', 256 * 1024).decode() if native else None
        if native:
            for key, name in [('raw_djob', 'native.stdout'), ('submission_snapshot', 'submission.json'),
                              ('allocation_snapshot', 'allocation.txt'), ('capture_execution', 'capture-execution.json')]:
                require(identity_equal(native[key], fingerprint(output / 'native-allocation' / name)), 'native artifact identity differs')
            capture = read_json(output / 'native-allocation/capture-execution.json')
            require(capture.get('passed') is True and capture.get('exit_code') == 0 and
                    capture.get('owned_cleanup', {}).get('passed') is True, 'native capture did not complete')
        result = validate(config, launch, rows, hosts, elections, native, native_raw, native_submission, allocation_text)
        result['worker_startup_errors'] = read_records(output / 'worker-records', 'startup-*.json', config['ranks'])
        if result['worker_startup_errors']:
            result['passed'] = result['hardware_observed'] = result['homogeneous_hardware'] = False
        after_sources = {key: fingerprint(value['path'], deadline=post_deadline) for key, value in config['source_fingerprints'].items()}
        after_inputs = {key: fingerprint(value['path'], deadline=post_deadline) for key, value in config['inputs'].items()}
        unchanged = all(identity_equal(after_sources[key], value) for key, value in config['source_fingerprints'].items())
        unchanged = unchanged and all(identity_equal(after_inputs[key], value) for key, value in config['inputs'].items())
        unchanged = unchanged and identity_equal(fingerprint(output / 'config.json'), config_fp)
        result['source_after'] = after_sources
        result['inputs_after'] = after_inputs
        result['source_inputs_unchanged'] = unchanged
        if not unchanged:
            result['hardware_observed'] = result['homogeneous_hardware'] = False
            result['errors'].append('source or input identity changed')
        result['passed'] = bool(result['passed'] and unchanged and execution['passed'] and
                                execution['owned_cleanup']['passed'])
        result['hardware_qualification_passed'] = bool(result['hardware_qualification_passed'] and result['passed'])
        result['execution'] = execution
        artifacts = [path for path in sorted(output.rglob('*')) if path.is_file()]
        require(len(artifacts) <= 6 * config['ranks'] + 100 and
                sum(path.stat().st_size for path in artifacts) <= 256 * 1024**2,
                'probe artifact count/byte cap exceeded')
        require(not any(path.is_symlink() for path in artifacts), 'symlink in probe artifacts')
        result['artifacts'] = {str(path.relative_to(output)): fingerprint(path, deadline=post_deadline) for path in artifacts}
        result['postprocess_seconds'] = time.monotonic() - post_started
    except Exception as error:
        result = {'schema_version': 2, 'kind': 'ns_exo_external_cpu_library_probe', 'witness_protocol': PROTOCOL, 'passed': False,
                  'hardware_observed': False, 'runtime_libraries_match': False,
                  'cpu_class_status': 'incomplete', 'homogeneous_hardware': False, 'hardware_qualification_passed': False,
                  'kernel_cpuset': {'status': 'unknown_unreadable', 'ranks': {}}, 'main_cpu_coverage_required': True,
                  'error': type(error).__name__ + ': ' + str(error), 'execution': execution}
    save_new(output / 'result.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('plan', 'run'))
    parser.add_argument('--project', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--ranks', type=int, required=True)
    parser.add_argument('--nodes', type=int, required=True)
    parser.add_argument('--python', type=Path, default=Path('/usr/bin/python3.9'))
    parser.add_argument('--profile', type=Path, required=True)
    parser.add_argument('--profile-sha256', required=True)
    parser.add_argument('--loader-review', type=Path, required=True)
    parser.add_argument('--loader-review-sha256', required=True)
    parser.add_argument('--ucx-tls', default='tcp,sm,self')
    parser.add_argument('--timeout', type=int, default=90)
    parser.add_argument('--postprocess-seconds', type=int,
                        help='15..120 seconds; default15 only for P<=4, explicit reviewed value required for larger P')
    parser.add_argument('--isolation-policy', choices=POLICIES, default='kernel_effective_cpuset_v1')
    parser.add_argument('--native-submission', type=Path,
                        help='own submitted receipt, mandatory only for explicit native-exclusive policy; actual djob is captured at run')
    parser.add_argument('--native-capture-mode', choices=CAPTURE_MODES,
                        help='explicit external login observer for compute images without a CLI; no automatic fallback')
    parser.add_argument('--native-wait-seconds', type=int, help='bounded external observer response wait, default90')
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--observation-only', action='store_true')
    group.add_argument('--expected-cpu-class', type=Path)
    args = parser.parse_args()
    plan = make_plan(args)
    result = plan if args.action == 'plan' else execute(plan)
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return 0 if result['passed'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
