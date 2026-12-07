#!/usr/bin/env python3
"""Arm before submit; file events trigger one frozen SDK004 observer, never a job.

Queue waiting uses shared files only. The single observer owns its one native
query. No submit, cancel, retry, compute wait extension or response replacement.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import signal
import socket
import stat
import subprocess
import sys
import time

INDEX_SHA = 'c0553982ca9e01c162344112ffd639a9e2ad9e8009c679aec1aa9b978db76a22'
SDK_COMMIT = '5d706cbc15df05fe580b1b0a441e4a0bbcf7440d'
OBSERVER_SHA = '0967326146f6fef4c16069128a0c9f1b58c32233cf12d2f0d047205778cd113c'
CLI_SHA = '0a8a14fdfb418b5917610a57fb1870aa77ff0053c38f00f8f2850dd8daf07af5'
MODE = 'external_login_observer_v1'
DEFAULT_QUEUE_WAIT_SECONDS = 3600
MAX_QUEUE_WAIT_SECONDS = 86400
DYNAMIC_SUBMISSION = {'created_utc', 'status', 'submission_exit', 'stdout', 'stderr', 'job_id'}
CONFIG_KEYS = {'schema_version', 'kind', 'broker', 'preparation', 'root_review', 'review_bundle', 'native_preview',
               'final_plan', 'project', 'app_commit', 'python', 'sdk', 'cli', 'ranks', 'nodes', 'submission_dir',
               'request', 'probe_output', 'broker_output', 'queue_wait_seconds', 'observer_wait_seconds',
               'observer_wrapper_seconds', 'heartbeat_seconds', 'poll_seconds', 'request_max_age_seconds'}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def absolute(value):
    require(isinstance(value, str) and Path(value).is_absolute(), 'absolute path required')
    path = Path(value)
    require(path == path.resolve(), 'symlink/redirected path or ancestor: ' + value)
    return path


def fp(path, limit=16 * 1024**2):
    path = absolute(str(path))
    before = path.stat()
    require(path.is_file() and 0 <= before.st_size <= limit, 'bounded regular file required: ' + str(path))
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024**2), b''):
            digest.update(block)
    after = path.stat()
    require((before.st_size, before.st_mtime_ns, before.st_ino) == (after.st_size, after.st_mtime_ns, after.st_ino), 'file changed during hash: ' + str(path))
    return {'path': str(path), 'bytes': after.st_size, 'sha256': digest.hexdigest()}


def pin(reference, limit=16 * 1024**2):
    require(isinstance(reference, dict) and set(reference) >= {'path', 'bytes', 'sha256'}, 'complete file fingerprint required')
    actual = fp(reference['path'], limit)
    require(all(reference[key] == actual[key] for key in actual), 'file identity differs: ' + str(reference.get('path')))
    return actual


def pairs(rows):
    out = {}
    for key, value in rows:
        require(key not in out, 'duplicate JSON key')
        out[key] = value
    return out


def read(path, limit=2 * 1024**2):
    path = absolute(str(path)); before = path.stat()
    require(before.st_size <= limit, 'JSON size exceeds bound')
    raw = path.read_bytes(); after = path.stat()
    require((before.st_size, before.st_mtime_ns) == (after.st_size, after.st_mtime_ns), 'JSON changed while reading')
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda value: (_ for _ in ()).throw(ValueError('nonfinite JSON')))


def event_open(path):
    """A future event is probed by open, without a preceding exists/is_file."""
    flags = os.O_RDONLY | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    try: return os.open(str(path), flags)
    except FileNotFoundError: return None


def event_present(path):
    descriptor = event_open(path)
    if descriptor is None: return False
    os.close(descriptor); return True


def read_event(path, metrics, clock=time, limit=2 * 1024**2):
    """Bounded regular-file read from one fd; canonical paths rechecked at use."""
    began, opened_ns = clock.monotonic(), clock.time_ns(); descriptor = None; outcome = 'error'
    entry = metrics.setdefault(str(path), {'attempts': 0, 'max_wall_seconds': 0.})
    entry['attempts'] += 1
    try:
        descriptor = event_open(path)
        if descriptor is None: outcome = 'missing'; return None
        with os.fdopen(descriptor, 'rb') as stream:
            descriptor = None; before = os.fstat(stream.fileno())
            require(stat.S_ISREG(before.st_mode) and 0 <= before.st_size <= limit, 'event is not a bounded regular file: '+str(path))
            raw = stream.read(limit+1); after = os.fstat(stream.fileno())
        fields = lambda s: (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns)
        require(len(raw) == before.st_size <= limit and fields(before) == fields(after), 'event changed during fd read: '+str(path))
        value = json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda token: (_ for _ in ()).throw(ValueError('nonfinite event JSON')))
        require(isinstance(value, dict), 'event JSON is not an object: '+str(path))
        outcome = 'present'
        reference = {'path': str(path), 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}
        return {'value': value, 'reference': reference, 'first_open_ns': opened_ns, 'read_completed_ns': clock.time_ns(),
                'clock_host': socket.gethostname(), 'file_stat': {k: getattr(after, k) for k in ('st_dev','st_ino','st_size','st_mtime_ns','st_ctime_ns')}}
    finally:
        if descriptor is not None: os.close(descriptor)
        elapsed = clock.monotonic()-began
        entry.update(last_open_ns=opened_ns, last_completed_ns=clock.time_ns(), last_outcome=outcome,
                     clock_host=socket.gethostname(), max_wall_seconds=max(entry['max_wall_seconds'], elapsed))


def publish(path, value):
    """Exclusive complete publication; keep pending evidence as well."""
    path = Path(path); pending = path.with_name(path.name + '.pending')
    with pending.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, indent=2, sort_keys=True, allow_nan=False); stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
    os.link(str(pending), str(path))


def heartbeat(path, value, sequence):
    require(not path.is_symlink(), 'heartbeat became a symlink')
    pending = path.with_name('heartbeat-%08d.pending' % sequence)
    with pending.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, sort_keys=True, allow_nan=False); stream.write('\n'); stream.flush(); os.fsync(stream.fileno())
    os.replace(str(pending), str(path))


def option(argv, flag):
    require(isinstance(argv, list) and all(isinstance(value, str) for value in argv) and argv.count(flag) == 1, 'one explicit ' + flag + ' required')
    pos = argv.index(flag); require(pos + 1 < len(argv), 'missing option value')
    return argv[pos + 1]


def contains_fp(value, reference):
    if isinstance(value, dict):
        if all(value.get(key) == reference[key] for key in ('path', 'bytes', 'sha256')):
            return True
        return any(contains_fp(item, reference) for item in value.values())
    return isinstance(value, list) and any(contains_fp(item, reference) for item in value)


def validate_bootstrap(config, prep, preview):
    """Recognize the reviewed positional root wrapper; never interpret shell."""
    command = preview['requested_command']
    controller = prep['controller']; profile = prep['request']['files']['profile']
    direct = [config['python'], controller['path'], 'run', '--preparation', config['preparation']['path'],
              '--preparation-sha256', config['preparation']['sha256']]
    if command == direct:
        return [controller]
    require(isinstance(command, list) and len(command) == 12 and command[:2] == ['bash', '-c'] and
            command[3] == 'ddconf-final-solver', 'unknown native bootstrap form')
    lines = [line.strip() for line in command[2].splitlines() if line.strip()]
    require(lines[-1] == 'exec "$3" "$4" run --preparation "$6" --preparation-sha256 "$7"',
            'bootstrap does not execute the original positional preparation contract')
    require(command[4:] == [profile['path'], profile['sha256'], config['python'], controller['path'], controller['sha256'],
                            config['preparation']['path'], config['preparation']['sha256'],
                            str(Path(config['submission_dir']) / 'submission.json')],
            'native positional profile/python/controller/preparation/submission identity differs')
    return [controller, profile]


def sdk_context(sdk):
    directory = absolute(sdk)
    index_path = directory / 'source-index.json'; index = fp(index_path)
    require(index['sha256'] == INDEX_SHA and index['bytes'] == 3463, 'exact SDK004 index required')
    data = read(index_path); require(data['source_commit'] == SDK_COMMIT, 'SDK004 source differs')
    records = [index]
    for row in data['files']:
        relative = Path(row['relative_path']); require(not relative.is_absolute() and '..' not in relative.parts, 'foreign SDK source path')
        records.append(pin(dict(row, path=str(directory / relative))))
    observer_path = directory / 'experiments/ddconf/runtime_probe_observer.py'
    require(fp(observer_path)['sha256'] == OBSERVER_SHA, 'exact frozen observer required')
    source_dir = observer_path.parent
    sys.path.insert(0, str(source_dir))
    spec = importlib.util.spec_from_file_location('queue_broker_frozen_observer', observer_path)
    observer = importlib.util.module_from_spec(spec); spec.loader.exec_module(observer)
    for name in ('runtime_probe_common', 'runtime_probe_policy', 'runtime_probe_processes'):
        require(Path(sys.modules[name].__file__).resolve() == source_dir / (name + '.py'), 'foreign imported observer helper')
    owner_module = sys.modules['runtime_probe_processes']
    return {'observer': observer, 'owner': owner_module.OwnedProcesses, 'identity': owner_module.proc_identity,
            'records': records, 'observer_path': observer_path}


def policy(config):
    require(isinstance(config, dict) and set(config) == CONFIG_KEYS and config['schema_version'] == 1 and
            config['kind'] == 'ns_exo_runtime_probe_queue_broker_config', 'unknown broker config schema')
    require(type(config['ranks']) is int and type(config['nodes']) is int and 1 <= config['nodes'] <= config['ranks'] <= 1024 and config['ranks'] % config['nodes'] == 0, 'invalid P/N')
    require(type(config['queue_wait_seconds']) is int and 1 <= config['queue_wait_seconds'] <= MAX_QUEUE_WAIT_SECONDS and
            config['observer_wait_seconds'] == 90 and config['observer_wrapper_seconds'] == 150 and
            config['heartbeat_seconds'] == 1 and config['poll_seconds'] == .2 and config['request_max_age_seconds'] == 60, 'unknown/extended wait policy')
    root = absolute(config['project']); output = absolute(config['broker_output'])
    submission = absolute(config['submission_dir']); request = absolute(config['request']); probe = absolute(config['probe_output'])
    for path in (output, submission, request, probe):
        require(path.is_relative_to(root / 'runs'), 'owned path outside reviewed project runs')
    require(request == probe / 'native-allocation/request.json', 'foreign request path')
    require(not output.is_relative_to(submission) and not output.is_relative_to(probe) and
            not submission.is_relative_to(output) and not probe.is_relative_to(output), 'broker output overlaps a future producer')
    require(re.fullmatch('[0-9a-f]{40}', config['app_commit']) is not None and config['cli']['sha256'] == CLI_SHA, 'unreviewed app or CLI')


def validate_config(config):
    policy(config)
    require(pin(config['broker']) == fp(__file__), 'actual broker differs from configured source')
    for name in ('preparation', 'root_review', 'native_preview', 'final_plan'):
        pin(config[name], 2 * 1024**2)
    if config['review_bundle'] is not None:
        pin(config['review_bundle'], 2 * 1024**2)
    pin(config['cli']); require(os.access(config['cli']['path'], os.X_OK), 'CLI is not executable')
    context = sdk_context(config['sdk'])
    prep = read(config['preparation']['path']); review = read(config['root_review']['path']); preview = read(config['native_preview']['path'])
    require(prep.get('kind') == 'ns_exo_final_solver_preparation' and prep.get('passed') is True and
            review.get('passed') is True and contains_fp(review, config['preparation']), 'passed reviewed preparation required')
    bundle = read(config['review_bundle']['path']) if config['review_bundle'] else review
    if config['review_bundle'] is not None:
        require(contains_fp(review, config['review_bundle']) and bundle.get('passed') is True and
                contains_fp(bundle, config['preparation']), 'review bundle is not the reviewed passed preparation bundle')
    require(contains_fp(bundle, config['native_preview']), 'native preview is not bound by review')
    request = prep['request']; command = prep['hardware_command']
    require(contains_fp(request['files']['final_plan'], config['final_plan']), 'final plan differs from the reviewed preparation')
    require(request['project'] == config['project'] and request['ranks'] == config['ranks'] and request['nodes'] == config['nodes'] and
            request['submission_dir'] == config['submission_dir'] and request['hardware_sdk'] == config['sdk'] and request['python'] == config['python'], 'preparation layout/path differs')
    require(option(command, '--native-wait-seconds') == '90' and option(command, '--native-capture-mode') == MODE and
            option(command, '--output') == config['probe_output'] and option(command, '--native-submission') == str(Path(config['submission_dir']) / 'submission.json'), 'compute wait/probe/submission contract differs')
    require(preview['platform'] == 'szcs' and preview['status'] == 'dry_run' and preview['requested_ranks'] == config['ranks'] and
            preview['requested_nodes'] == config['nodes'] and preview['exclusive'] is True and preview['reserved_cores_per_rank'] == 1 and
            preview['resource_kind'] == 'core', 'wrong native preview/resource contract')
    for reference in validate_bootstrap(config, prep, preview): pin(reference)
    require(read(config['final_plan']['path'])['expected_cohort']['source_commit'] == config['app_commit'], 'expected application cohort differs')
    return context


def make_config(args):
    preparation = fp(args.preparation); prep = read(args.preparation)
    review_ref = fp(args.root_review); review = read(args.root_review)
    preview = fp(args.native_preview)
    bundle = None
    if not contains_fp(review, preview):
        bundle = pin(review['review_bundle']); require(contains_fp(read(bundle['path']), preview), 'review bundle names another native preview')
    request = prep['request']; probe = option(prep['hardware_command'], '--output')
    final_plan = pin(request['files']['final_plan'])
    cli_path = Path('/opt/batch/cli/bin/djob')
    config = {'schema_version': 1, 'kind': 'ns_exo_runtime_probe_queue_broker_config', 'broker': fp(__file__),
              'preparation': preparation, 'root_review': review_ref, 'review_bundle': bundle, 'native_preview': preview,
              'final_plan': final_plan, 'project': request['project'], 'app_commit': read(final_plan['path'])['expected_cohort']['source_commit'],
              'python': request['python'], 'sdk': request['hardware_sdk'], 'cli': fp(cli_path), 'ranks': request['ranks'], 'nodes': request['nodes'],
              'submission_dir': request['submission_dir'], 'request': str(Path(probe) / 'native-allocation/request.json'), 'probe_output': probe,
              'broker_output': str(args.broker_output.absolute()), 'queue_wait_seconds': args.queue_wait_seconds,
              'observer_wait_seconds': 90, 'observer_wrapper_seconds': 150, 'heartbeat_seconds': 1, 'poll_seconds': .2, 'request_max_age_seconds': 60}
    validate_config(config); no_prior_attempt(config, initial=True)
    require(not args.output.exists(), 'config already exists'); args.output.parent.mkdir(parents=True, exist_ok=True)
    publish(args.output, config)
    return {'passed': True, 'scope': 'configuration only; no observer/query/submit', 'config': fp(args.output), 'broker_output': config['broker_output']}


def no_prior_attempt(config, initial=False, polling=False):
    # Full canonical path checks remain at READY and before invoking anything.
    # Waiting avoids repeatedly resolving future leaves before trying to open.
    parent = Path(config['request']).parent if polling else absolute(config['request']).parent
    names = ['login-observer.lock', 'observation.json', 'observation.pending.json', 'capture-execution.json', 'native.stdout', 'native.stderr']
    forbidden = [parent / name for name in names]
    if initial:
        forbidden += [Path(config['submission_dir']), Path(config['request']), parent / 'request.pending.json', Path(config['probe_output']) / 'result.json']
    for path in forbidden:
        if polling:
            require(not event_present(path), 'pre-existing producer/query/observer artifact: ' + str(path))
        else:
            absolute(str(path)); require(not path.exists() and not path.is_symlink(), 'pre-existing producer/query/observer artifact: ' + str(path))


def validate_submission(preview, submission):
    require(isinstance(submission, dict) and set(submission) == (set(preview) | {'submission_exit', 'stdout', 'stderr', 'job_id'}), 'unknown/missing submission fields')
    require({k: v for k, v in preview.items() if k not in DYNAMIC_SUBMISSION} ==
            {k: v for k, v in submission.items() if k not in DYNAMIC_SUBMISSION}, 'actual submitted resources/command/script differ from reviewed preview')
    require(submission['status'] == 'submitted' and submission['submission_exit'] == 0 and
            re.fullmatch('[0-9]{1,16}', str(submission['job_id'])) is not None, 'not a successful explicitly submitted own-job receipt')
    return str(submission['job_id'])


def observer_command(config, job_id, observer_path):
    return [config['python'], str(observer_path), '--request', config['request'], '--expected-submission', str(Path(config['submission_dir']) / 'submission.json'),
            '--expected-job-id', job_id, '--ranks', str(config['ranks']), '--nodes', str(config['nodes']), '--expected-project', config['project'],
            '--expected-app-commit', config['app_commit'], '--cli', config['cli']['path'], '--cli-sha256', CLI_SHA, '--wait-seconds', '90']


def run_observer(argv, output, context, beat, seconds):
    process = None; owner = None; error = None; code = None; cleanup = None; began = time.monotonic()
    try:
        with (output / 'observer.stdout').open('xb') as stdout, (output / 'observer.stderr').open('xb') as stderr:
            process = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, start_new_session=True)
            owner = context['owner'](process.pid)
            while process.poll() is None:
                owner.snapshot(); beat('observing')
                require(time.monotonic() - began < seconds, 'observer wrapper deadline')
                time.sleep(.2)
            code = process.returncode
    except BaseException as exc:
        error = type(exc).__name__ + ': ' + str(exc)
    finally:
        saved_signals = {number: signal.signal(number, signal.SIG_IGN) for number in (signal.SIGTERM, signal.SIGINT)}
        if owner is not None:
            try: cleanup = owner.stop(process)
            except BaseException as exc: cleanup = {'passed': False, 'error': str(exc)}
        for number, handler in saved_signals.items(): signal.signal(number, handler)
    result = {'argv': argv, 'exit_code': code, 'error': error, 'timeout_seconds': seconds,
              'wall_seconds': time.monotonic() - began, 'owned_cleanup': cleanup,
              'passed': code == 0 and error is None and cleanup is not None and cleanup.get('passed') is True}
    publish(output / 'observer-execution.json', result)
    return result


def check_response(config, job_id, request_fp):
    parent = Path(config['request']).parent
    observation = read(parent / 'observation.json'); capture = read(parent / 'capture-execution.json')
    require(observation.get('schema_version') == 2 and observation.get('kind') == 'ns_exo_native_allocation_observation' and observation.get('passed') is True and
            observation.get('job_id') == job_id and observation.get('ranks') == config['ranks'] and observation.get('nodes') == config['nodes'] and
            observation.get('request', {}).get('sha256') == request_fp['sha256'], 'wrong/failed frozen observation')
    require(capture.get('passed') is True and capture.get('timeout_seconds') == 12 and capture.get('command') == [config['cli']['path'], '-ll', '-J', job_id] and
            capture.get('owned_cleanup', {}).get('passed') is True and capture.get('observer', {}).get('source', {}).get('sha256') == OBSERVER_SHA,
            'not exactly the frozen successful single query')
    pin(observation['capture_execution']); pin(observation['raw_djob'])
    return {'observation': fp(parent / 'observation.json'), 'capture_execution': fp(parent / 'capture-execution.json')}


def arm(config_path, expected_sha, validator=validate_config, runner=run_observer, clock=time, response=check_response):
    config_fp = fp(config_path); require(config_fp['sha256'] == expected_sha, 'explicit config SHA differs')
    config = read(config_path); policy(config)
    output = absolute(config['broker_output']); require(not output.exists(), 'exclusive broker output already exists')
    output.mkdir(parents=True, exist_ok=False)
    result = {'schema_version': 1, 'kind': 'ns_exo_runtime_probe_queue_broker_result', 'passed': False,
              'config': config_fp, 'observer_invocations': 0, 'scheduler_submissions': 0, 'native_queries_by_broker': 0}
    discovery = {'policy': 'direct_open_events_v1', 'clock_host': socket.gethostname(), 'open_stats': {},
                 'heartbeat_max_wall_seconds': 0., 'forbidden_poll_max_wall_seconds': 0., 'poll_iterations': 0}
    result['event_discovery'] = discovery
    began = clock.monotonic(); start_ns = clock.time_ns(); sequence = 0; previous_beat = -1.e20; ready_ref = None
    previous_signals = {}
    def beat(phase, force=False):
        nonlocal sequence, previous_beat
        if not force and clock.monotonic() - previous_beat < config['heartbeat_seconds']:
            return
        sequence += 1; previous_beat = clock.monotonic()
        beat_start = clock.monotonic()
        heartbeat(output / 'heartbeat.json', {'schema_version': 1, 'kind': 'ns_exo_runtime_probe_queue_broker_heartbeat',
                  'config_sha256': expected_sha, 'ready': ready_ref, 'sequence': sequence, 'time_ns': clock.time_ns(),
                  'phase': phase, 'owner': owner_identity}, sequence)
        discovery['heartbeat_max_wall_seconds'] = max(discovery['heartbeat_max_wall_seconds'], clock.monotonic()-beat_start)
    try:
        def interrupted(number, frame):
            raise InterruptedError('broker interrupted by signal ' + str(number))
        previous_signals = {number: signal.signal(number, interrupted) for number in (signal.SIGTERM, signal.SIGINT)}
        context = validator(config); no_prior_attempt(config, initial=True)
        owner = context['identity'](os.getpid()); require(owner is not None, 'broker process start identity unavailable')
        owner_identity = {'host': socket.gethostname(), 'pid': os.getpid(), 'start_ticks': owner['start_ticks']}
        ready = {'schema_version': 1, 'kind': 'ns_exo_runtime_probe_queue_broker_ready', 'passed': True, 'phase': 'armed_waiting_files',
                 'config': config_fp, 'broker': config['broker'], 'preparation': config['preparation'], 'root_review': config['root_review'],
                 'native_preview': config['native_preview'], 'sdk_index_sha256': INDEX_SHA, 'observer_sha256': OBSERVER_SHA, 'cli_sha256': CLI_SHA,
                 'owner': owner_identity, 'armed_ns': start_ns, 'queue_wait_seconds': config['queue_wait_seconds'],
                 'heartbeat': str(output / 'heartbeat.json'), 'heartbeat_max_age_seconds_for_submit': 5,
                 'submission_must_follow_READY': True, 'scope': 'Armed file watcher only; not a submission, allocation or observation.'}
        publish(output / 'READY.json', ready); ready_ref = fp(output / 'READY.json'); result['ready'] = ready_ref; beat('waiting', True)
        submission_path = Path(config['submission_dir']) / 'submission.json'; request_path = Path(config['request'])
        preview = read(config['native_preview']['path']); malformed_since = None; submission_event = None
        while True:
            discovery['poll_iterations'] += 1
            require(clock.monotonic() - began < config['queue_wait_seconds'], 'bounded queue file-event wait expired')
            try:
                if submission_event is None:
                    submission_event = read_event(submission_path, discovery['open_stats'], clock)
                    if submission_event is not None:
                        validate_submission(preview, submission_event['value'])
                        discovery['submission_event'] = {k:v for k,v in submission_event.items() if k != 'value'}
                if submission_event is not None:
                    request_event = read_event(request_path, discovery['open_stats'], clock)
                    if request_event is not None:
                        request = request_event['value']
                        discovery['request_event'] = {k:v for k,v in request_event.items() if k != 'value'}
                        discovery['request_age_seconds_at_first_open'] = (request_event['first_open_ns']-request.get('created_ns', 0))/1.e9
                        break
            except (json.JSONDecodeError, FileNotFoundError):
                malformed_since = malformed_since if malformed_since is not None else clock.monotonic()
                require(clock.monotonic() - malformed_since < 5, 'published file remains incomplete/invalid JSON')
            prior_start = clock.monotonic(); no_prior_attempt(config, polling=True)
            discovery['forbidden_poll_max_wall_seconds'] = max(discovery['forbidden_poll_max_wall_seconds'], clock.monotonic()-prior_start)
            beat('waiting')
            clock.sleep(config['poll_seconds'])
        # An opened event is not an authorization shortcut: restore the full
        # canonical/source/SDK/old-artifact checks before the single invocation.
        canonical_began = clock.monotonic(); no_prior_attempt(config)
        absolute(str(submission_path)); absolute(str(request_path))
        submission_check = read_event(submission_path, discovery['open_stats'], clock)
        require(submission_check is not None and submission_check['reference'] == submission_event['reference'], 'submission changed while queued')
        submission = submission_check['value']
        job_id = validate_submission(preview, submission); result['job_id'] = job_id
        discovery['post_event_canonical_checks_wall_seconds'] = clock.monotonic()-canonical_began
        require(not event_present(Path(config['probe_output']) / 'result.json'), 'probe already completed; no late response permitted')
        age = (clock.time_ns() - request.get('created_ns', 0)) / 1.e9
        discovery['request_age_seconds_at_discovery_check'] = age
        require(-5 <= age <= config['request_max_age_seconds'], 'request too old or clock ordering unknown; no late observer')
        validation_began = clock.monotonic()
        require(fp(config_path) == config_fp, 'config changed while queued'); context = validator(config)
        context['observer'].validate_request(request, request_path, submission_path, job_id, config['ranks'], config['nodes'],
                                             Path(config['project']), config['app_commit'], observer_source=context['observer_path'])
        discovery['metadata_validation_wall_seconds'] = clock.monotonic()-validation_began
        request_check = read_event(request_path, discovery['open_stats'], clock)
        require(request_check is not None and request_check['reference'] == request_event['reference'], 'request changed during metadata validation')
        request_ref = request_check['reference']; submission_ref = submission_check['reference']
        no_prior_attempt(config)
        age = (clock.time_ns() - request.get('created_ns', 0)) / 1.e9
        discovery['request_age_seconds_before_invocation'] = age
        require(-5 <= age <= config['request_max_age_seconds'], 'request too old after validation; no late observer')
        command = observer_command(config, job_id, context['observer_path'])
        publish(output / 'observer-invocation.json', {'argv': command, 'job_id': job_id, 'request': request_ref,
                'submission': submission_ref, 'config': config_fp, 'attempt': 1, 'event_ns': clock.time_ns(),
                'dispatch_scope': 'validated intent; actual dispatch follows final post-IO request-age check'})
        beat('observing', True)
        age = (clock.time_ns()-request.get('created_ns', 0))/1.e9
        discovery['request_age_seconds_at_dispatch'] = age
        require(-5 <= age <= config['request_max_age_seconds'], 'request too old after invocation-intent IO; no late observer')
        result['observer_invocations'] = 1
        child = runner(command, output, context, beat, config['observer_wrapper_seconds']); result['child'] = child
        require(child.get('passed') is True, 'single frozen observer failed; no retry')
        request_after = read_event(request_path, discovery['open_stats'], clock)
        submission_after = read_event(submission_path, discovery['open_stats'], clock)
        require(fp(config_path) == config_fp and request_after is not None and request_after['reference'] == request_ref and
                submission_after is not None and submission_after['reference'] == submission_ref, 'producer inputs changed during observation')
        probe_result = Path(config['probe_output']) / 'result.json'
        require(not probe_result.exists() or read(probe_result).get('passed') is True, 'compute probe already failed; late observation cannot repair it')
        validator(config); result['response'] = response(config, job_id, request_ref)
        result['passed'] = True
    except BaseException as exc:
        result['error'] = type(exc).__name__ + ': ' + str(exc)
    result['wall_seconds'] = clock.monotonic() - began
    if ready_ref is not None:
        beat('complete' if result['passed'] else 'failed', True)
    publish(output / 'result.json', result)
    for number, handler in previous_signals.items(): signal.signal(number, handler)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    prepare = sub.add_parser('prepare')
    for name in ('preparation', 'root-review', 'native-preview', 'broker-output', 'output'):
        prepare.add_argument('--' + name, type=Path, required=True)
    prepare.add_argument('--queue-wait-seconds', type=int, default=DEFAULT_QUEUE_WAIT_SECONDS,
                         help='login file-event queue wait only: 1..86400 seconds; default 3600; observer/compute waits unchanged')
    run = sub.add_parser('arm'); run.add_argument('--config', type=Path, required=True); run.add_argument('--config-sha256', required=True)
    args = parser.parse_args()
    try:
        result = make_config(args) if args.action == 'prepare' else arm(args.config, args.config_sha256)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError) as error:
        result = {'passed': False, 'error': type(error).__name__ + ': ' + str(error), 'scope': 'No submit/cancel/retry by this tool.'}
    print(json.dumps(result, indent=2, allow_nan=False)); return 0 if result['passed'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
