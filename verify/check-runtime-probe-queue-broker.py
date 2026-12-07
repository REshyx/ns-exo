#!/usr/bin/env python3
"""Synthetic file events only. Never call a real observer, CLI or scheduler."""
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest import mock

source = Path(__file__).resolve().parents[1] / 'experiments/ddconf/runtime_probe_queue_broker.py'
spec = importlib.util.spec_from_file_location('synthetic_queue_broker', source)
b = importlib.util.module_from_spec(spec); spec.loader.exec_module(b)


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding='utf-8')


class Clock:
    def __init__(self, callback): self.seconds = 0.; self.callback = callback
    def monotonic(self): return self.seconds
    def time_ns(self): return 1800000000000000000 + int(self.seconds * 1.e9)
    def sleep(self, seconds):
        self.seconds += seconds
        if self.callback:
            callback, self.callback = self.callback, None
            callback(self)


def fixture(root):
    project = root / 'app'; project.mkdir()
    refs = {}
    for name in ('preparation', 'review', 'preview', 'final'):
        path = root / (name + '.json'); write(path, {'kind': 'synthetic-' + name}); refs[name] = b.fp(path)
    submit = project / 'runs/submission-new'
    probe = project / 'runs/probe-new'
    output = project / 'runs/broker-new'
    preview = {'schema_version': 1, 'platform': 'szcs', 'requested_ranks': 256, 'requested_nodes': 2,
               'reserved_cores_per_rank': 1, 'memory_mb_per_rank': 3072, 'exclusive': True,
               'project': str(project), 'command': ['synthetic-bootstrap', '--preparation-sha256', refs['preparation']['sha256']],
               'submission_command': ['dsub', '-n', 'synthetic-cl005', '-N', '256', '-R', 'core=1,mem=3072MB', '-nn', '2'],
               'script': 'synthetic-script', 'created_utc': 'preview', 'status': 'dry_run'}
    write(Path(refs['preview']['path']), preview); refs['preview'] = b.fp(refs['preview']['path'])
    config = {'schema_version': 1, 'kind': 'ns_exo_runtime_probe_queue_broker_config', 'broker': b.fp(source),
              'preparation': refs['preparation'], 'root_review': refs['review'], 'review_bundle': None,
              'native_preview': refs['preview'], 'final_plan': refs['final'], 'project': str(project), 'app_commit': 'a'*40,
              'python': sys.executable, 'sdk': str(root / 'synthetic-sdk'), 'cli': {'path': str(root/'fake-djob'), 'bytes': 1, 'sha256': b.CLI_SHA},
              'ranks': 256, 'nodes': 2, 'submission_dir': str(submit), 'request': str(probe/'native-allocation/request.json'),
              'probe_output': str(probe), 'broker_output': str(output), 'queue_wait_seconds': 8, 'observer_wait_seconds': 90,
              'observer_wrapper_seconds': 150, 'heartbeat_seconds': 1, 'poll_seconds': .2, 'request_max_age_seconds': 60}
    path = root / 'config.json'; write(path, config)
    return config, path, preview


checks = 0
with tempfile.TemporaryDirectory() as name:
    config, path, preview = fixture(Path(name))
    prep = {'controller': {'path': str(Path(name)/'controller.py'), 'sha256': 'b'*64},
            'request': {'files': {'profile': {'path': str(Path(name)/'profile.sh'), 'sha256': 'c'*64}}}}
    controller, profile = prep['controller'], prep['request']['files']['profile']
    positional = ['bash', '-c', 'set -euo pipefail\nexec "$3" "$4" run --preparation "$6" --preparation-sha256 "$7"', 'ddconf-final-solver',
                  profile['path'], profile['sha256'], config['python'], controller['path'], controller['sha256'],
                  config['preparation']['path'], config['preparation']['sha256'], str(Path(config['submission_dir'])/'submission.json')]
    assert b.validate_bootstrap(config, prep, dict(preview, requested_command=positional)) == [controller, profile]
    checks += 1
    for index in (2, 5, 7, 10, 11):
        wrong = positional.copy(); wrong[index] += 'wrong'
        try: b.validate_bootstrap(config, prep, dict(preview, requested_command=wrong))
        except ValueError: checks += 1
        else: raise AssertionError('Positional bootstrap mutation accepted')

for fault in ('none', 'resources', 'jobname', 'command', 'unknown_submission_key', 'request_job', 'request_age',
              'old_lock', 'old_capture', 'old_response', 'probe_finished', 'config_changed', 'prep_changed',
              'observer_failed', 'response_wrong_job', 'probe_failed_during_observer', 'queue_timeout', 'invalid_json'):
    with tempfile.TemporaryDirectory() as name:
        config, path, preview = fixture(Path(name)); output = Path(config['broker_output']); calls = []
        submission = dict(preview, created_utc='submitted', status='submitted', submission_exit=0, stdout='job <91>', stderr='', job_id='91')
        def event(clock):
            assert (output/'READY.json').is_file() and (output/'heartbeat.json').is_file(), 'submit event preceded READY'
            assert b.read(output/'heartbeat.json')['phase'] == 'waiting'
            value = copy.deepcopy(submission)
            if fault == 'resources': value['requested_ranks'] = 128
            if fault == 'jobname': value['submission_command'][2] = 'foreign'
            if fault == 'command': value['command'][-1] = 'different-preparation'
            if fault == 'unknown_submission_key': value['unknown'] = True
            target = Path(config['submission_dir'])/'submission.json'
            write(target, value)
            request = {'scheduler_job_id': '92' if fault == 'request_job' else '91', 'created_ns': clock.time_ns() - (120*10**9 if fault == 'request_age' else 0)}
            write(Path(config['request']), request)
            parent = Path(config['request']).parent
            if fault == 'old_lock': (parent/'login-observer.lock').mkdir()
            if fault == 'old_capture': write(parent/'capture-execution.json', {'passed': False})
            if fault == 'old_response': write(parent/'observation.json', {'passed': False})
            if fault == 'probe_finished': write(Path(config['probe_output'])/'result.json', {'passed': False})
            if fault == 'config_changed': write(path, dict(config, ranks=128))
            if fault == 'prep_changed': write(Path(config['preparation']['path']), {'changed': True})
            if fault == 'invalid_json': target.write_text('{', encoding='utf-8')
        clock = Clock(None if fault == 'queue_timeout' else event)
        def validate_request(request, request_path, submission_path, job_id, ranks, nodes, project, commit, **kwargs):
            b.require(request['scheduler_job_id'] == job_id, 'synthetic request job mismatch')
            assert (ranks, nodes, commit) == (256, 2, 'a'*40)
        def validator(value):
            b.pin(value['preparation']); b.pin(value['root_review']); b.pin(value['native_preview'])
            return {'observer': SimpleNamespace(validate_request=validate_request), 'observer_path': Path(value['sdk'])/'runtime_probe_observer.py',
                    'identity': lambda pid: {'start_ticks': 7}, 'owner': None}
        def fake_observer(argv, directory, context, beat, seconds):
            calls.append(argv); assert len(calls) == 1 and argv[-2:] == ['--wait-seconds', '90'] and seconds == 150
            if fault == 'observer_failed': return {'passed': False, 'exit_code': 2, 'synthetic': True}
            parent = Path(config['request']).parent; request_fp = b.fp(config['request'])
            write(parent/'native.stdout', {'synthetic': True})
            capture = {'passed': True, 'timeout_seconds': 12, 'command': [config['cli']['path'], '-ll', '-J', '91'],
                       'owned_cleanup': {'passed': True}, 'observer': {'source': {'sha256': b.OBSERVER_SHA}}, 'synthetic': True}
            write(parent/'capture-execution.json', capture)
            write(parent/'observation.json', {'schema_version': 2, 'kind': 'ns_exo_native_allocation_observation', 'passed': True,
                  'job_id': '92' if fault == 'response_wrong_job' else '91', 'ranks': 256, 'nodes': 2, 'request': request_fp,
                  'capture_execution': b.fp(parent/'capture-execution.json'), 'raw_djob': b.fp(parent/'native.stdout'), 'synthetic': True})
            if fault == 'probe_failed_during_observer': write(Path(config['probe_output'])/'result.json', {'passed': False})
            return {'passed': True, 'exit_code': 0, 'synthetic': True}
        result = b.arm(path, b.fp(path)['sha256'], validator=validator, runner=fake_observer, clock=clock)
        assert result['passed'] is (fault == 'none'), (fault, result)
        assert result['observer_invocations'] == (1 if fault in ('none', 'observer_failed', 'response_wrong_job', 'probe_failed_during_observer') else 0)
        assert len(calls) == result['observer_invocations']
        assert result['native_queries_by_broker'] == result['scheduler_submissions'] == 0
        first = b.fp(output/'result.json')
        try: b.arm(path, b.fp(path)['sha256'], validator=validator, runner=fake_observer, clock=clock)
        except ValueError: pass
        else: raise AssertionError('Existing output was reused')
        assert b.fp(output/'result.json') == first and len(calls) == result['observer_invocations']
        checks += 2

for name in ('request.json', 'request.pending.json', 'login-observer.lock', 'capture-execution.json', 'observation.json', 'native.stdout'):
    with tempfile.TemporaryDirectory() as directory:
        config, path, preview = fixture(Path(directory)); parent = Path(config['request']).parent; parent.mkdir(parents=True)
        if name.endswith('.lock'): (parent/name).mkdir()
        else: write(parent/name, {'old': True})
        try: b.no_prior_attempt(config, initial=True)
        except ValueError: checks += 1
        else: raise AssertionError('Old target accepted: ' + name)

# Preserve all original cases, then exercise the extended queue policy without
# sleeping for hours or changing the frozen observer/request-age contract.
assert b.DEFAULT_QUEUE_WAIT_SECONDS == 3600 and b.MAX_QUEUE_WAIT_SECONDS == 86400
for seconds in (1, 8, 3600, 43200, 86400):
    with tempfile.TemporaryDirectory() as name:
        config, _, _ = fixture(Path(name)); config['queue_wait_seconds'] = seconds
        b.policy(config); checks += 1
for seconds in (0, -1, 86401, True, 43200., '43200', None):
    with tempfile.TemporaryDirectory() as name:
        config, _, _ = fixture(Path(name)); config['queue_wait_seconds'] = seconds
        try: b.policy(config)
        except ValueError: checks += 1
        else: raise AssertionError('Unbounded/noninteger queue policy accepted')

for queue, event_at, age, future, change_contract, accepted in (
    (3600, 3590., 0, 0, False, True),
    (43200, 43190., 0, 0, False, True),
    (86400, 86390., 0, 0, False, True),
    (43200, 43200.1, 0, 0, False, False),
    (86400, 86399., 61, 0, False, False),
    (86400, 86399., 0, 6, False, False),
    (3600, 3599., 0, 0, True, False),
):
    with tempfile.TemporaryDirectory() as name:
        config, path, preview = fixture(Path(name)); config['queue_wait_seconds'] = queue; write(path, config)
        output = Path(config['broker_output']); calls = []
        def event(clock):
            assert (output/'READY.json').is_file() and (output/'heartbeat.json').is_file()
            clock.seconds = event_at  # One bounded synthetic jump, no thousands of heartbeats.
            write(Path(config['submission_dir'])/'submission.json', dict(preview, created_utc='submitted', status='submitted', submission_exit=0, stdout='job <91>', stderr='', job_id='91'))
            write(Path(config['request']), {'scheduler_job_id':'91', 'created_ns':clock.time_ns()+int((future-age)*1.e9)})
            if change_contract: write(path, dict(config, queue_wait_seconds=86400))
        clock = Clock(event)
        def validator(value):
            for key in ('broker','preparation','root_review','native_preview'): b.pin(value[key])
            assert value['observer_wait_seconds'] == 90 and value['observer_wrapper_seconds'] == 150
            assert value['heartbeat_seconds'] == 1 and value['poll_seconds'] == .2 and value['request_max_age_seconds'] == 60
            def request(*args, **kw): assert args[0]['scheduler_job_id'] == args[3] == '91'
            return {'observer':SimpleNamespace(validate_request=request), 'observer_path':Path(value['sdk'])/'runtime_probe_observer.py',
                    'identity':lambda pid:{'start_ticks':7}, 'owner':None}
        def runner(argv, directory, context, beat, seconds):
            calls.append(argv); assert len(calls) == 1 and argv[-2:] == ['--wait-seconds','90'] and seconds == 150
            return {'passed':True,'synthetic':True}
        result = b.arm(path, b.fp(path)['sha256'], validator=validator, runner=runner, clock=clock,
                       response=lambda *args:{'synthetic':True})
        assert result['passed'] is accepted, (queue,event_at,age,future,change_contract,result)
        assert result['observer_invocations'] == len(calls) == (1 if accepted else 0)
        assert result['native_queries_by_broker'] == result['scheduler_submissions'] == 0
        assert b.read(output/'READY.json')['queue_wait_seconds'] == queue
        if not accepted:
            assert any(t in result['error'] for t in ('queue file-event wait expired','request too old','config changed')), result
        checks += 1

for fault in ('stale_stat_predicates', 'submission_changes_after_cache', 'request_changes_during_validation',
              'slow_validation_near_age_limit', 'slow_invocation_heartbeat', 'wrong_submission_at_first_open'):
    with tempfile.TemporaryDirectory() as name:
        config, path, preview = fixture(Path(name)); output = Path(config['broker_output']); calls = []; validations = []
        submission_path, request_path = Path(config['submission_dir'])/'submission.json', Path(config['request'])
        submission = dict(preview, created_utc='submitted', status='submitted', submission_exit=0, stdout='job <91>', stderr='', job_id='91')
        def request(clock):
            write(request_path, {'scheduler_job_id':'91','created_ns':clock.time_ns()-(59*10**9 if fault == 'slow_validation_near_age_limit' else 0)})
        def event(clock):
            assert (output/'READY.json').is_file()
            value = copy.deepcopy(submission)
            if fault == 'wrong_submission_at_first_open': value['requested_nodes'] = 1
            write(submission_path, value)
            if fault == 'submission_changes_after_cache':
                def later(clock):
                    changed = dict(submission, job_id='92'); write(submission_path, changed); request(clock)
                clock.callback = later
            else: request(clock)
        clock = Clock(event)
        def validator(value):
            validations.append(value)
            for key in ('broker','preparation','root_review','native_preview'): b.pin(value[key])
            if len(validations) == 2 and fault == 'slow_validation_near_age_limit': clock.seconds += 2
            if len(validations) == 2 and fault == 'request_changes_during_validation':
                changed = b.read(request_path); changed['changed'] = True; write(request_path, changed)
            return {'observer':SimpleNamespace(validate_request=lambda *a,**kw:None), 'observer_path':Path(value['sdk'])/'runtime_probe_observer.py',
                    'identity':lambda pid:{'start_ticks':7}, 'owner':None}
        def runner(argv, directory, context, beat, seconds):
            calls.append(argv); assert argv[-2:] == ['--wait-seconds','90'] and seconds == 150
            return {'passed':True,'synthetic':True}
        original_is_file = Path.is_file; original_beat = b.heartbeat
        def predicate(p):
            if fault == 'stale_stat_predicates' and p in (submission_path, request_path): return False
            return original_is_file(p)
        def beat(p, value, sequence):
            original_beat(p, value, sequence)
            if fault == 'slow_invocation_heartbeat' and value['phase'] == 'observing': clock.seconds += 61
        with mock.patch.object(Path, 'is_file', predicate), mock.patch.object(b, 'heartbeat', beat):
            result = b.arm(path, b.fp(path)['sha256'], validator=validator, runner=runner, clock=clock,
                           response=lambda *args:{'synthetic':True})
        accepted = fault == 'stale_stat_predicates'
        assert result['passed'] is accepted and result['observer_invocations'] == len(calls) == (1 if accepted else 0), (fault,result)
        assert result['event_discovery']['clock_host'] == __import__('socket').gethostname()
        if fault == 'stale_stat_predicates':
            assert result['event_discovery']['request_age_seconds_at_dispatch'] <= 60
            assert result['event_discovery']['open_stats'][str(request_path)]['last_outcome'] == 'present'
        if fault == 'slow_invocation_heartbeat':
            assert (output/'observer-invocation.json').exists()  # Intent is not a query.
            assert not (request_path.parent/'capture-execution.json').exists()
        checks += 1

with tempfile.TemporaryDirectory() as directory:
    root = Path(directory); metrics = {}; absent = root/'absent.json'
    assert b.read_event(absent, metrics) is None and metrics[str(absent)]['last_outcome'] == 'missing'; checks += 1
    path = root/'oversize.json'; path.write_bytes(b'x'*65)
    try: b.read_event(path, metrics, limit=64)
    except ValueError: checks += 1
    else: raise AssertionError('Oversize direct-open event accepted')
    if sys.platform.startswith('linux'):
        fifo = root/'event.fifo'; os.mkfifo(fifo)
        try: b.read_event(fifo, metrics)
        except ValueError: checks += 1
        else: raise AssertionError('Nonregular event accepted')

if sys.platform.startswith('linux'):
    # A synthetic Python child with a nested new-session descendant, never
    # the observer/native CLI. Exercise the real reviewed cleanup helper.
    helper = source.parent / 'runtime_probe_processes.py'
    assert hashlib.sha256(helper.read_bytes()).hexdigest() == '5d12a9ae02b1ab7c3dea5715331e216ee844547f95e39c3b66cde7ab653f7df2'
    sys.path.insert(0, str(source.parent))
    import runtime_probe_processes as processes
    with tempfile.TemporaryDirectory() as name:
        root = Path(name); output = root/'out'; output.mkdir(); pidfile = root/'nested.pid'
        worker = root/'synthetic-child.py'
        worker.write_text('import subprocess,sys,time,pathlib\nchild=subprocess.Popen([sys.executable,"-c","import time;time.sleep(60)"],start_new_session=True)\npathlib.Path(sys.argv[1]).write_text(str(child.pid))\ntime.sleep(60)\n')
        result = b.run_observer([sys.executable, str(worker), str(pidfile)], output,
                                {'owner': processes.OwnedProcesses}, lambda phase: None, .4)
        assert result['passed'] is False and result['owned_cleanup']['passed'] is True
        assert not result['owned_cleanup']['remaining_running'] and len(result['owned_cleanup']['known']) >= 2
        descendant = processes.proc_identity(int(pidfile.read_text()))
        assert descendant is None or descendant['state'] == 'Z'
        checks += 1

print('PASS %d synthetic assertions; zero real observer/native-query/submit calls' % checks)
