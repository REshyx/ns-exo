"""Typed CPU-mask and explicit native-allocation policies for probe schema 2."""
import copy
import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import uuid

from runtime_probe_common import (bounded, canonical_json, fingerprint, identity_equal, mask,
                                  read_json, require, save_atomic_new, save_new)

PROTOCOL = 'host-exclusive-election-v1'
POLICIES = ('kernel_effective_cpuset_v1', 'native_exclusive_allocation_v1')
CAPTURE_MODES = ('in_allocation_cli_v1', 'external_login_observer_v1')
OBSERVER_CLI = {'path': '/opt/batch/cli/bin/djob', 'bytes': 5805072,
                'sha256': '0a8a14fdfb418b5917610a57fb1870aa77ff0053c38f00f8f2850dd8daf07af5'}


def kernel_mask(context, cpus):
    effective, configured, contradictions = [], [], []
    for path, value in context.get('cpuset_files', {}).items():
        if not value or not path.endswith(('cpuset.cpus.effective', 'cpuset.effective_cpus', '/cpuset.cpus')):
            continue
        try:
            require(set(cpus).issubset(mask(value)), 'bound CPU excluded by kernel mask')
            (configured if path.endswith('/cpuset.cpus') else effective).append({'path': path, 'value': value})
        except ValueError as error:
            contradictions.append({'path': path, 'value': value, 'error': str(error)})
    status = 'contradiction' if contradictions else 'observed_consistent' if effective else 'unknown_unreadable'
    return {'status': status, 'effective_masks': effective, 'configured_masks': configured,
            'contradictions': contradictions, 'read_errors': context.get('read_errors', {}),
            'scope': 'Configured-only/empty/unreadable files do not establish an effective kernel CPU mask.'}


def raw_native_row(document):
    rows = document.get('data', {}).get('successData', [])
    require(isinstance(rows, list) and len(rows) == 1, 'exactly one native actual record required')
    return rows[0]


def native_fields(raw, submission, allocation_text, config):
    job = raw_native_row(raw)
    job_id = config['scheduler_job_id']
    require(str(job.get('jobId')) == str(submission.get('job_id')) == job_id, 'native own-job identity differs')
    require(job.get('state') == 'RUNNING' and job.get('exclusive') is True, 'actual native job not RUNNING/exclusive')
    require(submission.get('status') == 'submitted' and submission.get('exclusive') is True and
            submission.get('resource_kind') == 'core' and submission.get('reserved_cores_per_rank') == 1 and
            submission.get('requested_ranks') == config['ranks'] and submission.get('requested_nodes') == config['nodes'],
            'submitted native resource contract differs')
    groups = job.get('resGroups', [])
    require(len(groups) == 1, 'one native resource group required')
    group = groups[0]
    require(group.get('replica') == config['ranks'] and str(group.get('nnodes')) == str(config['nodes']) and
            group.get('ntasksPerNode') == config['ranks'] // config['nodes'] and
            group.get('affinityRequest') == ['core[count=1]'],
            'actual native P/N/core/shape differs')
    request = group.get('resReq', {})
    if 'hasResourceAffinityReq' in job:
        require(job['hasResourceAffinityReq'] is True, 'native resource affinity is contradictory')
    if 'affResource' in request:
        affinity = request['affResource']
        require(isinstance(affinity, dict) and type(affinity.get('core')) is int and affinity['core'] == 1,
                'present native affResource contradicts the submitted core1 request')
        core_evidence = None
    else:
        # Actual 2186342 emits this redundant field only after termination.
        # Its RUNNING record already contains literal core[count=1], the actual
        # one-CPU replica allocation and an explicit true affinity-request flag.
        # Keep the omitted representation distinct; never invent affResource.
        require(job.get('hasResourceAffinityReq') is True and group.get('resAlloc', {}).get('cpu') == 1,
                'RUNNING record lacks complete alternative core1 evidence')
        core_evidence = 'running_native_affinity_request_and_actual_allocation'
    require(group.get('resReq', {}).get('mem') == submission.get('memory_mb_per_rank') and
            group.get('resAlloc', {}).get('cpu') == 1 and
            group.get('resAlloc', {}).get('mem') == submission.get('memory_mb_per_rank'), 'actual replica allocation differs')
    replicas = {}
    for line in allocation_text.splitlines():
        fields = line.split()
        if not fields or fields[0].startswith('#'):
            continue
        require(len(fields) >= 3 and fields[1].isdigit() and fields[2].isdigit(), 'typed allocation slots/replicas absent')
        host, slots, count = fields[0].split('.')[0], int(fields[1]), int(fields[2])
        require(slots == count and count > 0, 'core1 allocation slot/replica contradiction')
        replicas[host] = replicas.get(host, 0) + count
    hosts = sorted({row['execNode'].split('.')[0] for row in group.get('nodeResUsages', [])})
    require(hosts == sorted(replicas) and len(hosts) == config['nodes'] and sum(replicas.values()) == config['ranks'] and
            all(count == config['ranks'] // config['nodes'] for count in replicas.values()), 'native actual/allocation host shape differs')
    result = {'job_id': job_id, 'state': job['state'], 'exclusive': True, 'resource_kind': 'core',
            'core_per_rank': 1, 'ranks': config['ranks'], 'nodes': config['nodes'],
            'ranks_per_host': replicas, 'hosts': hosts, 'memory_mb_per_rank': submission['memory_mb_per_rank']}
    if core_evidence is not None:
        result['core_request_evidence_source'] = core_evidence
    return result


def capture_native(output, config):
    """One bounded read-only query of this allocation's own job, never submit."""
    from runtime_probe_processes import OwnedProcesses
    output.mkdir(exist_ok=False)
    submission_path = Path(config['requested_native_submission'])
    submission_before = fingerprint(submission_path)
    submission = read_json(submission_path)
    allocation_path = Path(os.environ['CCS_ALLOC_FILE'])
    allocation_before = fingerprint(allocation_path)
    allocation = bounded(allocation_path, 256 * 1024)
    (output / 'allocation.txt').write_bytes(allocation)
    (output / 'submission.json').write_bytes(bounded(submission_path, 2 * 1024**2))
    executable = shutil.which('djob')
    require(executable, 'native-exclusive policy requires available djob')
    command = [executable, '-ll', '-J', config['scheduler_job_id']]
    process, owner = None, None
    execution = {'schema_version': 2, 'kind': 'ns_exo_native_allocation_query',
                 'command': command, 'timeout_seconds': 12, 'started_ns': time.time_ns(), 'passed': False,
                 'scope': 'one read-only query of this allocation own job; no scheduler submission'}
    try:
        with (output / 'native.stdout').open('x') as stdout, (output / 'native.stderr').open('x') as stderr:
            process = subprocess.Popen(command, stdout=stdout, stderr=stderr, stdin=subprocess.DEVNULL,
                                       start_new_session=True)
            owner = OwnedProcesses(process.pid)
            deadline = time.monotonic() + 12
            while process.poll() is None:
                owner.snapshot(); require(time.monotonic() < deadline, 'own native query deadline'); time.sleep(.1)
            execution['exit_code'] = process.returncode
    except BaseException as error:
        execution['error'] = type(error).__name__ + ': ' + str(error)
    finally:
        execution['owned_cleanup'] = owner.stop(process) if owner else {'passed': process is None}
        execution['finished_ns'] = time.time_ns()
        execution['passed'] = execution.get('exit_code') == 0 and not execution.get('error') and execution['owned_cleanup']['passed']
        save_new(output / 'capture-execution.json', execution)
    require(execution.get('exit_code') == 0 and not execution.get('error') and execution['owned_cleanup']['passed'], 'own native query failed')
    raw = read_json(output / 'native.stdout', 4 * 1024**2)
    fields = native_fields(raw, submission, allocation.decode(), config)
    require(identity_equal(submission_before, fingerprint(submission_path)) and
            identity_equal(allocation_before, fingerprint(allocation_path)), 'native source files changed')
    observation = {'schema_version': 2, 'kind': 'ns_exo_native_allocation_observation', 'passed': True,
                   'capture_mode': 'in_allocation_cli_v1',
                   **fields, 'collected_ns': time.time_ns(), 'capture_execution': fingerprint(output / 'capture-execution.json'),
                   'raw_djob': fingerprint(output / 'native.stdout'), 'submission': submission_before,
                   'submission_snapshot': fingerprint(output / 'submission.json'),
                   'allocation_file_observed': allocation_before, 'allocation_snapshot': fingerprint(output / 'allocation.txt'),
                   'scope': 'Actual own-job scheduler exclusivity and typed resource assignment. Kernel effective cpuset remains separately observed or unknown; main CPU coverage is not established here.'}
    save_new(output / 'observation.json', observation)
    return observation


def external_links(request, request_fp, observation, config):
    """Bind an externally queried response to this immutable compute request."""
    require(request.get('schema_version') == 2 and request.get('kind') == 'ns_exo_external_native_observation_request' and
            request.get('capture_mode') == 'external_login_observer_v1' and
            isinstance(request.get('request_nonce'), str) and re.fullmatch('[0-9a-f]{32}', request['request_nonce']) and
            type(request.get('created_ns')) is int and request['created_ns'] > 0, 'invalid compute request identity')
    require(request.get('scheduler_job_id') == config['scheduler_job_id'] and request.get('ranks') == config['ranks'] and
            request.get('nodes') == config['nodes'] and request.get('requested_native_submission') == config['requested_native_submission'],
            'external request job/submission/layout differs')
    require(observation.get('capture_mode') == 'external_login_observer_v1', 'external capture mode missing')
    require(identity_equal(observation.get('request'), request_fp), 'external response request fingerprint differs')
    require(observation.get('request_nonce') == request['request_nonce'] and
            observation.get('request_created_ns') == request['created_ns'], 'external response nonce/time differs')
    intent_hash = hashlib.sha256(canonical_json(request['source_intent'])).hexdigest()
    require(intent_hash == request['source_intent_sha256'] == observation.get('source_intent_sha256'), 'external source intent differs')
    require(request['source_intent'] == config, 'compute pre-native source intent changed')
    observer = observation.get('observer', {})
    require(isinstance(observer.get('host'), str) and observer['host'] and type(observer.get('pid')) is int and observer['pid'] > 0,
            'external observer process identity missing')
    actual_source = observer.get('source', {})
    expected_source = config['source_fingerprints']['runtime_probe_observer.py']
    require(all(actual_source.get(key) == expected_source[key] for key in ('bytes', 'sha256')), 'external observer source differs')
    require(all(observer.get('cli', {}).get(key) == request['expected_observer_cli'][key]
                for key in ('path', 'bytes', 'sha256')), 'external observer CLI differs')


def capture_external(output, config):
    """Publish an own-job request; wait boundedly for the login observer."""
    output.mkdir(exist_ok=False)
    submission_path = Path(config['requested_native_submission'])
    submission_before = fingerprint(submission_path)
    allocation_path = Path(os.environ['CCS_ALLOC_FILE'])
    allocation_before = fingerprint(allocation_path)
    (output / 'submission.json').write_bytes(bounded(submission_path, 2 * 1024**2))
    (output / 'allocation.txt').write_bytes(bounded(allocation_path, 256 * 1024))
    intent = copy.deepcopy(config)
    request = {'schema_version': 2, 'kind': 'ns_exo_external_native_observation_request',
               'capture_mode': 'external_login_observer_v1', 'request_nonce': uuid.uuid4().hex,
               'created_ns': time.time_ns(), 'scheduler_job_id': config['scheduler_job_id'],
               'ranks': config['ranks'], 'nodes': config['nodes'], 'witness_protocol': PROTOCOL,
               'requested_native_submission': str(submission_path), 'submission': submission_before,
               'submission_snapshot': fingerprint(output / 'submission.json'),
               'allocation_file_observed': allocation_before, 'allocation_snapshot': fingerprint(output / 'allocation.txt'),
               'source_intent': intent, 'source_intent_sha256': hashlib.sha256(canonical_json(intent)).hexdigest(),
               'expected_observer_cli': dict(OBSERVER_CLI)}
    request_path = output / 'request.json'; save_atomic_new(request_path, request)
    request_fp = fingerprint(request_path)
    deadline = time.monotonic() + config['native_wait_seconds']
    observation_path = output / 'observation.json'
    while not observation_path.exists():
        require(time.monotonic() < deadline, 'external login observer wait deadline; no in-allocation CLI fallback')
        time.sleep(.1)
    observation = read_json(observation_path)
    external_links(request, request_fp, observation, config)
    require(observation.get('schema_version') == 2 and observation.get('kind') == 'ns_exo_native_allocation_observation' and
            observation.get('passed') is True, 'external actual observation failed')
    expected_files = {'raw_djob': 'native.stdout', 'submission_snapshot': 'submission.json',
                      'allocation_snapshot': 'allocation.txt', 'capture_execution': 'capture-execution.json'}
    for key, name in expected_files.items():
        require(identity_equal(observation.get(key), fingerprint(output / name)), 'external native artifact differs: ' + key)
    execution = read_json(output / 'capture-execution.json')
    require(execution.get('passed') is True and execution.get('exit_code') == 0 and
            execution.get('owned_cleanup', {}).get('passed') is True and
            execution.get('request_nonce') == request['request_nonce'] and execution.get('request_created_ns') == request['created_ns'],
            'external query execution failed or belongs to another request')
    raw = read_json(output / 'native.stdout', 4 * 1024**2)
    require(observation.get('observer', {}).get('user') == raw_native_row(raw).get('user') and
            type(observation.get('observer', {}).get('uid')) is int and observation['observer']['uid'] >= 0,
            'external observer/native account differs')
    actual = native_fields(raw,
                           read_json(output / 'submission.json'),
                           bounded(output / 'allocation.txt', 256 * 1024).decode(), config)
    require(all(observation.get(key) == value for key, value in actual.items()), 'external actual native fields differ')
    require(identity_equal(fingerprint(request_path), request_fp) and
            identity_equal(fingerprint(submission_path), submission_before) and
            identity_equal(fingerprint(allocation_path), allocation_before), 'external request/native input changed while waiting')
    return observation


def validate_isolation(config, kernel, hosts, native=None, native_raw=None, native_submission=None, allocation_text=None):
    policy = config['isolation_policy']
    require(policy in POLICIES, 'unknown isolation policy')
    contradictions = [rank for rank, row in kernel.items() if row['status'] == 'contradiction']
    unknown = [rank for rank, row in kernel.items() if row['status'] == 'unknown_unreadable']
    result = {'policy': policy, 'passed': False, 'kernel_status': 'contradiction' if contradictions else
              'unknown_unreadable' if unknown else 'observed_consistent',
              'unknown_kernel_ranks': unknown, 'contradictory_kernel_ranks': contradictions,
              'main_cpu_coverage_required': True, 'errors': []}
    if contradictions:
        result['errors'].append('Known kernel CPU-mask contradiction; no policy may override it')
        return result
    if policy == 'kernel_effective_cpuset_v1':
        result['passed'] = not unknown
        result['scope'] = 'Requires readable consistent effective kernel masks; unknown never qualifies under this policy.'
        return result
    result['scope'] = ('Explicit native own-allocation exclusivity policy. Unknown kernel masks stay unknown; '
                       'all rank/PID/proc/binding/cgroup/physical-core/shape checks and subsequent main CPU coverage remain required.')
    try:
        require(native and native.get('schema_version') == 2 and native.get('kind') == 'ns_exo_native_allocation_observation' and
                native.get('passed') is True, 'typed actual native observation missing')
        mode = config.get('native_capture_mode')
        require(mode in CAPTURE_MODES and native.get('capture_mode') == mode, 'native capture mode differs')
        result['capture_mode'] = mode
        if mode == 'external_login_observer_v1':
            require(identity_equal(config['inputs'].get('native_request'), native.get('request')), 'external request linkage')
            require(isinstance(native.get('request_nonce'), str) and len(native['request_nonce']) == 32 and
                    type(native.get('request_created_ns')) is int and native['request_created_ns'] > 0,
                    'external nonce/creation event missing')
            source = config['source_fingerprints']['runtime_probe_observer.py']
            require(all(native.get('observer', {}).get('source', {}).get(key) == source[key] for key in ('bytes', 'sha256')),
                    'external observer source differs')
            result['request'] = config['inputs']['native_request']
            result['source_intent_sha256'] = native.get('source_intent_sha256')
        for key in ('raw_djob', 'submission', 'submission_snapshot', 'allocation_snapshot', 'capture_execution'):
            require(isinstance(native.get(key), dict) and native[key].get('path') and
                    type(native[key].get('bytes')) is int and native[key]['bytes'] > 0 and
                    isinstance(native[key].get('sha256'), str) and len(native[key]['sha256']) == 64,
                    'native proof descriptor missing: ' + key)
        actual = native_fields(native_raw, native_submission, allocation_text, config)
        require(all(native.get(key) == value for key, value in actual.items()), 'native typed fields do not match raw receipts')
        require(sorted(host.split('.')[0] for host in hosts) == actual['hosts'], 'native/probe hosts differ')
        require(identity_equal(config['inputs']['native_submission'], native['submission']), 'native submission linkage')
        result['passed'] = True
        result['native_observation'] = config['inputs']['native_observation']
    except (ValueError, TypeError, KeyError) as error:
        result['errors'].append(str(error))
    return result
