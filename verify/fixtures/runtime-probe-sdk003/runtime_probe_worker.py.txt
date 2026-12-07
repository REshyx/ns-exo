#!/usr/bin/env python3
"""External non-MPI worker entered through the frozen APP launcher."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import time

from runtime_probe_common import (RANK_KEYS, bounded, fingerprint,
                                  identity_equal, integer_environment, parse_cpuinfo,
                                  optional_local_environment, parse_ldd, process_context, read_json, require, save_new)
from runtime_probe_policy import PROTOCOL


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--config-sha256', required=True)
    args = parser.parse_args()
    started = time.monotonic()
    config_bytes = bounded(args.config, 256 * 1024)
    require(hashlib.sha256(config_bytes).hexdigest() == args.config_sha256, 'worker config fingerprint')
    config = read_json(args.config, 256 * 1024)
    deadline = started + config['worker_timeout_seconds']
    host = socket.gethostname()
    output = Path(config['output']) / 'worker-records'
    try:
        rank, rank_env = integer_environment(RANK_KEYS, os.environ)
        local, local_env = optional_local_environment(os.environ)
        require(re.fullmatch(r'[A-Za-z0-9._-]{1,255}', host), 'unsafe hostname')
    except Exception as error:
        token = hashlib.sha256(host.encode()).hexdigest()[:16]
        save_new(output / ('startup-%s-%d.json' % (token, os.getpid())), {
            'schema_version': 2, 'passed': False, 'host': host, 'pid': os.getpid(),
            'error': type(error).__name__ + ': ' + str(error)})
        return 2
    record = {'schema_version': 2, 'kind': 'ns_exo_runtime_probe_rank', 'witness_protocol': PROTOCOL,
              'passed': False, 'rank': rank, 'local_rank': local,
              'host': host, 'pid': os.getpid(), 'time_ns': time.time_ns(),
              'config_sha256': args.config_sha256, 'rank_environment': rank_env,
              'local_rank_environment': local_env, 'local_rank_status': 'absent' if local is None else 'recorded',
              'errors': []}
    try:
        sources = config['source_fingerprints']
        record['source_before'] = {key: fingerprint(value['path'], deadline=deadline)
                                   for key, value in sources.items()}
        input_keys = ['profile', 'loader_review'] + [key for key in ('native_submission', 'native_observation', 'native_request') if key in config['inputs']]
        record['inputs_before'] = {key: fingerprint(config['inputs'][key]['path'], deadline=deadline) for key in input_keys}
        record['cpus'] = sorted(os.sched_getaffinity(0))
        cpuinfo = bounded('/proc/cpuinfo', 8 * 1024**2)
        record['cpuinfo_bytes'] = len(cpuinfo)
        record['cpuinfo_sha256'] = hashlib.sha256(cpuinfo).hexdigest()
        record['cpu_records'] = parse_cpuinfo(cpuinfo, record['cpus'])
        record['process_context'] = process_context()
        record['transport_environment'] = {key: os.environ.get(key) for key in (
            'UCX_TLS', 'UCX_NET_DEVICES', 'UCX_SHM_DEVICES', 'UCX_SELF_DEVICES', 'OPAL_PREFIX')}
        record['ld_library_path'] = os.environ.get('LD_LIBRARY_PATH')
        election = output / ('election-%s.json' % host)
        record['election_path'] = str(election)
        try:
            save_new(election, {'schema_version': 2, 'kind': 'ns_exo_runtime_probe_host_election',
                               'witness_protocol': PROTOCOL, 'rank': rank, 'host': host,
                               'pid': os.getpid(), 'config_sha256': args.config_sha256, 'created_ns': time.time_ns()})
            record['election_won'] = True
        except FileExistsError:
            record['election_won'] = False
        if record['election_won']:
            election_fp = fingerprint(election)
            witness = {'schema_version': 2, 'kind': 'ns_exo_runtime_probe_host_witness', 'witness_protocol': PROTOCOL,
                       'passed': False, 'rank': rank, 'local_rank': local, 'election': election_fp,
                       'host': host, 'pid': os.getpid(), 'config_sha256': args.config_sha256,
                       'ld_library_path': os.environ.get('LD_LIBRARY_PATH'),
                       'profile_environment_marker': os.environ.get('NS_EXO_KML_PROFILE')}
            try:
                witness['profile_before'] = fingerprint(config['inputs']['profile']['path'], deadline=deadline)
                witness['app_before'] = fingerprint(config['inputs']['app_executable']['path'], deadline=deadline)
                command = [shutil.which('ldd') or '/usr/bin/ldd', config['inputs']['app_executable']['path']]
                with (output / ('host-%s.ldd.stdout' % host)).open('x') as stdout, \
                     (output / ('host-%s.ldd.stderr' % host)).open('x') as stderr:
                    result = subprocess.run(command, stdout=stdout, stderr=stderr,
                                            timeout=max(1, min(10, deadline - time.monotonic())))
                text = bounded(output / ('host-%s.ldd.stdout' % host), 128 * 1024).decode()
                witness['ldd'] = {'command': command, 'exit_code': result.returncode, 'stdout': text,
                                  'stderr': bounded(output / ('host-%s.ldd.stderr' % host), 128 * 1024).decode()}
                require(result.returncode == 0, 'host ldd failed')
                paths = parse_ldd(text)
                witness['libraries'] = {}
                for name, expected in config['libraries'].items():
                    require(paths.get(name) == expected['path'], 'host ldd selected another library: ' + name)
                    actual = fingerprint(paths[name], max_bytes=128 * 1024**2, deadline=deadline)
                    require(identity_equal(actual, expected), 'host library contents differ: ' + name)
                    witness['libraries'][name] = actual
                witness['profile_after'] = fingerprint(config['inputs']['profile']['path'], deadline=deadline)
                witness['app_after'] = fingerprint(config['inputs']['app_executable']['path'], deadline=deadline)
                witness['passed'] = True
            except Exception as error:
                witness['error'] = type(error).__name__ + ': ' + str(error)
                raise
            finally:
                save_new(output / ('host-%s.json' % host), witness)
        record['cpus_after'] = sorted(os.sched_getaffinity(0))
        record['source_after'] = {key: fingerprint(value['path'], deadline=deadline)
                                  for key, value in sources.items()}
        record['inputs_after'] = {key: fingerprint(config['inputs'][key]['path'], deadline=deadline) for key in input_keys}
        record['config_after_sha256'] = hashlib.sha256(bounded(args.config, 256 * 1024)).hexdigest()
        require(record['config_after_sha256'] == args.config_sha256, 'worker config changed')
        record['passed'] = True
    except Exception as error:
        record['errors'].append(type(error).__name__ + ': ' + str(error))
    finally:
        record['elapsed_seconds_before_hold'] = time.monotonic() - started
        save_new(output / ('rank-%06d.json' % rank), record)
    # Keep Python alive long enough for the unchanged launcher's runtime-affinity
    # sampler to see every rank. This bounded hold is probe overhead, not timing.
    until = max(started + 3, time.monotonic())
    while time.monotonic() < until:
        require(time.monotonic() < deadline, 'worker hold deadline')
        time.sleep(min(0.1, until - time.monotonic()))
    return 0 if record['passed'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
