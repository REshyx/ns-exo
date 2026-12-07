"""Bounded inputs and independent validation for the external runtime probe."""
import collections
import hashlib
import json
import os
from pathlib import Path
import re
import time

CPU_FIELDS = ('implementer', 'part', 'variant', 'architecture', 'revision', 'features')
CPU_NAMES = {'implementer': 'CPU implementer', 'part': 'CPU part',
             'variant': 'CPU variant', 'architecture': 'CPU architecture',
             'revision': 'CPU revision', 'features': 'Features'}
RANK_KEYS = ('OMPI_COMM_WORLD_RANK', 'PMI_RANK', 'PMIX_RANK', 'MV2_COMM_WORLD_RANK')
LOCAL_KEYS = ('OMPI_COMM_WORLD_LOCAL_RANK', 'MPI_LOCALRANKID', 'PMI_LOCAL_RANK', 'PMIX_LOCAL_RANK')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def bounded(path, limit):
    with Path(path).open('rb') as stream:
        data = stream.read(limit + 1)
    require(len(data) <= limit, 'bounded read exceeded: ' + str(path))
    return data


def read_json(path, limit=2 * 1024**2):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, 'duplicate JSON key: ' + key)
            result[key] = value
        return result
    def invalid(value):
        raise ValueError('nonfinite JSON constant: ' + value)
    return json.loads(bounded(path, limit).decode('utf-8'), object_pairs_hook=unique, parse_constant=invalid)


def save_new(path, data):
    with Path(path).open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(data, stream, indent=2, sort_keys=True, allow_nan=False)
        stream.write('\n')


def canonical_json(data):
    return json.dumps(data, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')


def save_atomic_new(path, data):
    """Publish a complete same-directory file atomically without overwriting."""
    import uuid
    path = Path(path)
    temporary = path.with_name('.' + path.name + '.' + uuid.uuid4().hex + '.partial')
    with temporary.open('xb') as stream:
        stream.write(canonical_json(data) + b'\n'); stream.flush(); os.fsync(stream.fileno())
    os.link(str(temporary), str(path))
    temporary.unlink()


def fingerprint(path, max_bytes=64 * 1024**2, deadline=None):
    path = Path(path)
    before = path.stat()
    require(path.is_file() and before.st_size <= max_bytes, 'file absent or too large: ' + str(path))
    sha, size = hashlib.sha256(), 0
    with path.open('rb') as stream:
        while True:
            if deadline is not None:
                require(time.monotonic() < deadline, 'fingerprint deadline: ' + str(path))
            chunk = stream.read(1024**2)
            if not chunk:
                break
            size += len(chunk)
            require(size <= max_bytes, 'fingerprint size cap: ' + str(path))
            sha.update(chunk)
    after = path.stat()
    require((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns) and size == before.st_size,
            'file changed while hashing: ' + str(path))
    return {'path': str(path.absolute()), 'resolved_path': str(path.resolve()),
            'bytes': size, 'sha256': sha.hexdigest()}


def identity_equal(left, right):
    return isinstance(left, dict) and isinstance(right, dict) and all(
        key in left and key in right and left[key] == right[key]
        for key in ('resolved_path', 'bytes', 'sha256'))


def integer_environment(names, environment):
    for name in names:
        if name in environment:
            require(isinstance(environment[name], str) and re.fullmatch(r'[0-9]{1,12}', environment[name]),
                    'invalid or excessive rank variable: ' + name)
    values = {name: int(environment[name]) for name in names if name in environment}
    require(values and len(set(values.values())) == 1, 'missing or conflicting rank variables: ' + repr(values))
    result = next(iter(values.values()))
    require(result >= 0, 'negative rank')
    return result, values


def optional_local_environment(environment):
    # The frozen wrapper uses the first present native variable. Preserve this
    # value and all aliases, including conflicts, without inventing a local id.
    values = {}
    for name in LOCAL_KEYS:
        if name in environment:
            require(re.fullmatch(r'[0-9]{1,12}', environment[name]), 'invalid native local rank variable')
            values[name] = int(environment[name])
    return (next(iter(values.values())) if values else None), values


def cpu_class(fields):
    require(all(name in fields and isinstance(fields[name], str) and fields[name].strip()
                for name in CPU_NAMES.values()), 'missing CPU identity field')
    result = {}
    for key in CPU_FIELDS:
        value = fields[CPU_NAMES[key]].strip().lower()
        if key in ('implementer', 'part', 'variant'):
            number = int(value, 0)
            require(0 <= number <= {'implementer': 255, 'part': 4095, 'variant': 15}[key], 'CPU identity field range')
            result[key] = hex(number)
        elif key == 'revision':
            require(0 <= int(value, 10) <= 255, 'CPU revision range')
            result[key] = str(int(value, 10))
        elif key == 'features':
            tokens = value.split()
            require(tokens and len(tokens) == len(set(tokens)) and
                    all(re.fullmatch(r'[a-z0-9_+.-]+', token) for token in tokens), 'invalid CPU features')
            result[key] = sorted(tokens)
        else:
            result[key] = value
    return result


def parse_cpuinfo(data, affinity):
    require(isinstance(data, bytes) and len(data) <= 8 * 1024**2, 'cpuinfo read is not bounded')
    require(affinity and len(affinity) <= 4096 and len(set(affinity)) == len(affinity), 'invalid bound CPU set')
    wanted, found, seen = set(affinity), {}, set()
    for block in re.split(r'\n\s*\n', data.decode('utf-8')):
        fields = {}
        for line in block.splitlines():
            if ':' not in line:
                continue
            key, value = line.split(':', 1)
            key, value = key.strip(), value.strip()
            require(key not in fields, 'duplicate cpuinfo key')
            fields[key] = value
        if 'processor' not in fields:
            continue
        cpu = int(fields['processor'])
        require(cpu >= 0 and cpu not in seen, 'duplicate processor in cpuinfo')
        seen.add(cpu)
        if cpu in wanted:
            found[cpu] = {'cpu': cpu, 'raw': {key: fields.get(name) for key, name in CPU_NAMES.items()},
                          'class': cpu_class(fields)}
    require(set(found) == wanted, 'bound CPU absent from cpuinfo')
    return [found[cpu] for cpu in sorted(found)]


def mask(text):
    require(isinstance(text, str) and text and len(text) <= 65536, 'missing CPU mask')
    result = set()
    for part in text.split(','):
        values = part.split('-')
        require(len(values) in (1, 2) and all(x.isdigit() for x in values), 'invalid CPU mask')
        low, high = int(values[0]), int(values[-1])
        require(0 <= low <= high <= 262143 and high - low <= 65536, 'CPU mask cap')
        result.update(range(low, high + 1))
    return result


def process_context():
    result = {'status_masks': {}, 'cgroup': bounded('/proc/self/cgroup', 65536).decode(),
              'cpuset_files': {}, 'read_errors': {}}
    for line in bounded('/proc/self/status', 256 * 1024).decode().splitlines():
        if line.startswith(('Cpus_allowed_list:', 'Mems_allowed_list:')):
            key, value = line.split(':', 1)
            result['status_masks'][key] = value.strip()
    mounts = []
    for line in bounded('/proc/self/mountinfo', 2 * 1024**2).decode().splitlines():
        front, back = line.split(' - ', 1)
        fields, fs = front.split(), back.split()
        if fs[0] == 'cgroup2' or (fs[0] == 'cgroup' and 'cpuset' in fs[-1].split(',')):
            mounts.append((fs[0], Path(fields[4]), fields[3]))
    for line in result['cgroup'].splitlines():
        _, controllers, relative = line.split(':', 2)
        if controllers and 'cpuset' not in controllers.split(','):
            continue
        kind = 'cgroup2' if not controllers else 'cgroup'
        for filesystem, mount, mount_root in mounts:
            if filesystem != kind:
                continue
            suffix = relative
            if relative == mount_root:
                suffix = '/'
            elif mount_root != '/' and relative.startswith(mount_root.rstrip('/') + '/'):
                suffix = relative[len(mount_root):]
            directory = mount / suffix.lstrip('/')
            for name in ('cpuset.cpus.effective', 'cpuset.effective_cpus', 'cpuset.cpus',
                         'cpuset.mems.effective', 'cpuset.effective_mems', 'cpuset.mems'):
                path = directory / name
                try:
                    result['cpuset_files'][str(path)] = bounded(path, 65536).decode().strip()
                except OSError as error:
                    result['read_errors'][str(path)] = str(error)
    return result


def parse_ldd(text):
    require(isinstance(text, str) and len(text.encode()) <= 128 * 1024 and 'not found' not in text,
            'missing or excessive ldd output')
    result = {}
    for line in text.splitlines():
        match = re.match(r'\s*(\S+)\s+=>\s+(/\S+)\s', line)
        if match:
            name, path = match.groups()
            require(name not in result, 'duplicate ldd SONAME')
            result[name] = path
    return result



def validate(config, launch, records, witnesses, elections=None, native=None,
             native_raw=None, native_submission=None, allocation_text=None):
    """Schema2: independent rank/CPU data, exclusive host election and policies."""
    from runtime_probe_policy import PROTOCOL, kernel_mask, validate_isolation
    errors, library_errors = [], []
    classes, hosts, indexed, kernel = {}, collections.defaultdict(list), {}, {}
    ranks, nodes = config['ranks'], config['nodes']
    def check(value, message):
        if not value:
            errors.append(message)
    check(config.get('schema_version') == 2 and config.get('witness_protocol') == PROTOCOL, 'config protocol')
    check(launch.get('passed') is True and launch.get('status') == 'passed', 'original launcher failed')
    check(launch.get('launcher_exit') == 0, 'original launcher exit')
    check(launch.get('binding_check', {}).get('passed') is True, 'original binding failed')
    check(launch.get('transport_environment_check', {}).get('passed') is True, 'original transport failed')
    check(launch.get('actual_ranks') == ranks and launch.get('process_manager') == 'drun-pmix', 'original P/manager')
    check(launch.get('scheduler', {}).get('kind') == 'donau' and
          str(launch.get('scheduler', {}).get('job_id', '')) == config['scheduler_job_id'], 'allocation identity')
    check(launch.get('scheduler_containment', {}).get('all_observed_ranks_in_job_cgroup') is True,
          'original cgroup containment unknown')
    original = {}
    for row in launch.get('rank_records', []):
        if not isinstance(row, dict) or type(row.get('rank')) is not int or row['rank'] in original:
            errors.append('duplicate/invalid original rank'); continue
        original[row['rank']] = row
    check(set(original) == set(range(ranks)), 'incomplete original ranks')
    check(len(records) == ranks, 'worker count')
    for row in records:
        if not isinstance(row, dict):
            errors.append('invalid worker record'); continue
        rank, host, local = row.get('rank'), row.get('host'), row.get('local_rank')
        try:
            require(type(rank) is int and 0 <= rank < ranks and rank not in indexed, 'duplicate/invalid worker rank')
            indexed[rank] = row
            require(isinstance(host, str) and re.fullmatch(r'[A-Za-z0-9._-]{1,255}', host), 'invalid hostname')
            require(local is None or (type(local) is int and local >= 0), 'invalid optional local rank')
            hosts[host].append(row)
            require(row.get('passed') is True and row.get('schema_version') == 2 and
                    row.get('kind') == 'ns_exo_runtime_probe_rank' and row.get('witness_protocol') == PROTOCOL, 'worker protocol/completion')
            require(row.get('config_sha256') == row.get('config_after_sha256') == config['config_sha256'], 'worker config changed')
            for key, expected in config['source_fingerprints'].items():
                require(identity_equal(row['source_before'].get(key), expected) and
                        identity_equal(row['source_after'].get(key), expected), 'worker source changed: ' + key)
            inputs = ['profile', 'loader_review'] + [key for key in ('native_submission', 'native_observation', 'native_request') if key in config['inputs']]
            for key in inputs:
                require(identity_equal(row['inputs_before'].get(key), config['inputs'][key]) and
                        identity_equal(row['inputs_after'].get(key), config['inputs'][key]), 'worker input changed: ' + key)
            prior, cpus = original.get(rank, {}), row.get('cpus')
            require(type(row.get('pid')) is int and row['pid'] > 0 and row['pid'] == prior.get('pid'), 'PID differs from original exec process')
            require(prior.get('host') == host and prior.get('local_rank') == local, 'host/native local value differs')
            raw_local = prior.get('mpi_rank_environment', {})
            expected_local = {key: int(raw_local[key]) for key in LOCAL_KEYS if key in raw_local}
            require(row.get('local_rank_environment') == expected_local, 'native local aliases differ')
            require(isinstance(cpus, list) and len(cpus) == 1 and type(cpus[0]) is int and
                    row.get('cpus_after') == cpus and prior.get('cpus') == cpus, 'unstable/mismatched single CPU')
            topology = prior.get('topology', [])
            require(len(topology) == 1 and topology[0].get('cpu') == cpus[0] and
                    all(type(topology[0].get(key)) is int and topology[0][key] >= 0 for key in ('socket', 'core')), 'physical topology missing')
            require(row.get('transport_environment', {}).get('UCX_TLS') == config['ucx_tls'], 'worker TCP drift')
            transport = prior.get('transport_environment', {})
            require(transport.get('schema_version') == 1 and transport.get('stage') == 'after_launcher_before_exec' and
                    transport.get('values', {}).get('UCX_TLS') == config['ucx_tls'], 'original TCP identity')
            require(isinstance(row.get('ld_library_path'), str) and 0 < len(row['ld_library_path']) <= 65536, 'actual rank LD_LIBRARY_PATH missing')
            cpurows = row.get('cpu_records', [])
            require(len(cpurows) == 1 and cpurows[0].get('cpu') == cpus[0], 'CPU witness mismatch')
            canonical = cpu_class({CPU_NAMES[key]: cpurows[0].get('raw', {}).get(key) for key in CPU_FIELDS})
            require(canonical == cpurows[0].get('class'), 'forged CPU normalization')
            digest = hashlib.sha256(json.dumps(canonical, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
            classes[digest] = canonical
            context = row.get('process_context', {})
            require(mask(context.get('status_masks', {}).get('Cpus_allowed_list')) == set(cpus), 'proc status affinity differs')
            mask(context.get('status_masks', {}).get('Mems_allowed_list'))
            require(isinstance(context.get('cgroup'), str) and re.search(r'(?<!\d)' + re.escape(config['scheduler_job_id']) + r'(?!\d)', context['cgroup']), 'worker job cgroup missing')
            kernel[str(rank)] = kernel_mask(context, cpus)
        except (KeyError, TypeError, ValueError) as error:
            errors.append('rank %r: %s' % (rank, error))
    check(set(indexed) == set(range(ranks)), 'incomplete worker ranks')
    check(len(hosts) == nodes and sorted(hosts) == sorted(launch.get('hosts', [])), 'host shape differs')
    for host, rows in hosts.items():
        check(len(rows) == ranks // nodes, 'unbalanced host shape: ' + host)
        cpus = [tuple(row.get('cpus') or []) for row in rows]
        pids = [row.get('pid') for row in rows]
        check(len(set(cpus)) == len(set(pids)) == len(rows), 'duplicate CPU/PID on host: ' + host)
        physical = [(original.get(row['rank'], {}).get('topology') or [{}])[0] for row in rows]
        check(len({(item.get('socket'), item.get('core')) for item in physical}) == len(rows), 'duplicate physical core: ' + host)
    byhost, elected = collections.defaultdict(list), collections.defaultdict(list)
    for witness in witnesses:
        if not isinstance(witness, dict):
            library_errors.append('invalid host witness'); continue
        byhost[witness.get('host')].append(witness)
    for envelope in elections or []:
        if not isinstance(envelope, dict) or not isinstance(envelope.get('record'), dict):
            library_errors.append('invalid election envelope'); continue
        elected[envelope['record'].get('host')].append(envelope)
    if set(byhost) != set(hosts) or len(witnesses) != nodes or set(elected) != set(hosts) or sum(map(len, elected.values())) != nodes:
        library_errors.append('missing/duplicate/foreign host witness or election')
    for host in hosts:
        try:
            require(len(byhost[host]) == len(elected[host]) == 1, 'exactly one witness/election required')
            envelope = elected[host][0]; owner = envelope['record']; election_fp = envelope['fingerprint']
            require(owner.get('schema_version') == 2 and owner.get('kind') == 'ns_exo_runtime_probe_host_election' and
                    owner.get('witness_protocol') == PROTOCOL and owner.get('config_sha256') == config['config_sha256'], 'election protocol/config')
            winner = indexed.get(owner.get('rank'), {})
            require(winner.get('host') == host and winner.get('pid') == owner.get('pid') and winner.get('election_won') is True, 'election owner rank/PID differs')
            require(sum(row.get('election_won') is True for row in hosts[host]) == 1, 'winner count')
            for row in hosts[host]:
                require(type(row.get('election_won')) is bool and row.get('election_path') == election_fp['path'], 'rank election linkage')
            row = byhost[host][0]
            require(row.get('schema_version') == 2 and row.get('kind') == 'ns_exo_runtime_probe_host_witness' and
                    row.get('witness_protocol') == PROTOCOL and row.get('passed') is True, 'host witness protocol/completion')
            require(row.get('rank') == owner['rank'] and row.get('pid') == owner['pid'] and row.get('local_rank') == winner.get('local_rank'), 'witness is not actual elected process')
            require(identity_equal(row.get('election'), election_fp) and row.get('config_sha256') == config['config_sha256'], 'witness election/config identity')
            require(all(rank['ld_library_path'] == row.get('ld_library_path') for rank in hosts[host]), 'per-rank/host LD_LIBRARY_PATH differs')
            require(identity_equal(row['app_before'], config['inputs']['app_executable']) and identity_equal(row['app_after'], config['inputs']['app_executable']), 'app binary drift')
            require(identity_equal(row['profile_before'], config['inputs']['profile']) and identity_equal(row['profile_after'], config['inputs']['profile']), 'profile drift')
            require(row.get('ldd', {}).get('exit_code') == 0, 'host ldd failed')
            loaded, actual = parse_ldd(row['ldd']['stdout']), row['libraries']
            require(set(actual) == set(config['libraries']), 'library set mismatch')
            require({key: path for key, path in loaded.items() if '/kml/gcc/' in path} == {key: value['path'] for key, value in config['libraries'].items()}, 'ldd KML mapping differs')
            for name, expected in config['libraries'].items():
                require(identity_equal(actual[name], expected) and actual[name]['path'] == loaded[name], 'library content/path changed: ' + name)
            require(os.path.normpath(loaded.get(config['petsc_soname'], '')) == os.path.normpath(config['petsc_ldd_path']), 'PETSc ldd path differs')
        except (KeyError, TypeError, ValueError) as error:
            library_errors.append(str(host) + ': ' + str(error))
    observed = not errors
    status = 'incomplete' if not observed or not classes else 'homogeneous' if len(classes) == 1 else 'mixed'
    same = status == 'homogeneous'
    expected = config.get('expected_cpu_class')
    expected_match = same and expected is not None and next(iter(classes.values())) == expected
    isolation = validate_isolation(config, kernel, hosts, native, native_raw, native_submission, allocation_text)
    if len(kernel) != ranks:
        isolation['passed'] = False; isolation['errors'].append('incomplete per-rank kernel observation')
        if isolation['kernel_status'] != 'contradiction': isolation['kernel_status'] = 'unknown_unreadable'
    libraries_match = not library_errors and len(witnesses) == nodes
    contradiction = any(row['status'] == 'contradiction' for row in kernel.values())
    qualified = bool(observed and same and expected_match and libraries_match and isolation['passed'] and not contradiction)
    explicit_native_ready = config['isolation_policy'] != 'native_exclusive_allocation_v1' or isolation['passed']
    passed = bool(observed and libraries_match and not contradiction and explicit_native_ready and
                  (config['observation_only'] or qualified))
    return {'schema_version': 2, 'kind': 'ns_exo_external_cpu_library_probe', 'witness_protocol': PROTOCOL,
            'passed': passed, 'mode': 'observation_only' if config['observation_only'] else 'expected_hardware_class',
            'hardware_observed': observed, 'runtime_libraries_match': libraries_match,
            'cpu_class_status': status, 'homogeneous_hardware': same, 'expected_cpu_class_matches': expected_match,
            'hardware_qualification_passed': qualified, 'main_cpu_coverage_required': True,
            'kernel_cpuset': {'status': isolation['kernel_status'], 'ranks': kernel}, 'isolation_evidence': isolation,
            'cpuset_errors': [str(rank) + ': known mask contradiction' for rank, row in kernel.items() if row['status'] == 'contradiction'],
            'rank_count': len(indexed), 'hosts': sorted(hosts), 'ranks_per_host': {host: len(rows) for host, rows in hosts.items()},
            'observed_cpu_classes': classes, 'errors': errors, 'library_errors': library_errors,
            'scope': 'Actual bound CPU class and current per-host ldd/file identities. No ns_fem execution/PDE, MPI payload or final performance qualification. Same class does not prove equal clock/cache/NUMA.',
            'library_scope': 'Seven current KML contents and PETSc ldd path, not solver dladdr or a replacement for the production PETSc content gate.'}
