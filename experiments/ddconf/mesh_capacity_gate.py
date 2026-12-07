#!/usr/bin/env python3
"""External same-allocation hardware observation then one public mesh run.

Never submits. A template is deliberately not a passed preparation. No large
input is read until a real same-P admission and all small prerequisites exist.
"""
import argparse
import contextlib
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

_rc_spec = importlib.util.spec_from_file_location('capacity_fixed_rc_policy', Path(__file__).with_name('rc_gate_policy.py'))
rc_policy = importlib.util.module_from_spec(_rc_spec)
_rc_spec.loader.exec_module(rc_policy)

COHORT = {
    'source_commit': '4c6568e0f26e07753e51864671a60892e298b376',
    'numerical_source_sha256': 'f623735c2cf65f4f2ef41fa40f12265afd29e04089b8c041fe6ac945d6f374c6',
    'binary_sha256': '923322974d3cf6a69b560334d68a3c0d6e27a1c1feeb2602b6b8a3af1d6e035b',
    'actual_libpetsc_sha256': '48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502',
    'build_receipt_sha256': 'fb1c18f75aae05084990d77c26e7768953dbd6d115a3f7736513781384f974df'}
PROFILE_SHA = 'a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948'
REVIEW_SHA = 'd172aac1013d8ef78f77c43dee2442478cfc21adc895c35d1679b79e8db1444d'
HARDWARE_INDEX_SHA = 'eabec3821c3153a66a73c977682c477b86b1669b8219011e59beeda5acaffbfd'
HARDWARE_SOURCE = 'cfd8b7b1ad3d393d47fdd8d8370ccca97147c8fb'
HARDWARE_MODE = {'schema_version': 2, 'witness_protocol': 'host-exclusive-election-v1',
                 'isolation_policy': 'kernel_effective_cpuset_v1', 'observation_only': True,
                 'performance_qualified': False}
QUAL_SHA = {
    'consumer': '8689d8b617684ac036e057afa8286bcc4cf8fcd1aa4882502658da4e484377aa',
    'consumer_native': '376b27e24cdb568ffeb0abb3fac3d75c8fee0c02ca37c40fa350b551d507adc0',
    'consumer_profile': '19383caa7ee43d2120ba89c159e3a5fa9886758e25d0ad3794b0e09149c239b5',
    'six_ts': '2ebb90549bee4b21329e7d5a91e6e55b1500d59ad9a3eccc96b9675a2517bdfa'}
PILOT_SHA = {'result': '3135ce7e346b140ace2b5b8a51316abbc149a0dad5ac611e5e5839c09036db67',
             'config': '7a1d088d5c69fbe872980ebca287573f0d11695d35fa3195a4e7fa591d732478',
             'launch': '174f5f05c96b6bb4580b3cda79b11678ce896049f226bbcb50944d8d5bac8136',
             'native': '7bfeea29811866a8e7ccc4d268113771711d967416961bb6f5e90bdcdd0d5261'}
BASE = '/home/share/nsls_chenrl/ns-exo-port-20261119'
APP = BASE + '/campaigns/ddconf-large-stabmetric-v1-20261120/ns-exo'
PROFILE = BASE + '/runtime-profiles/szcs-neon-20261120/profile-001'
HARDWARE = BASE + '/ddconf-runtime-hardware-probe-sdk-20261120/sdk-002'
DEADLINES = {'prepare': 1800, 'hardware_child': 120,
             'main_launcher': 3600, 'public_cli': 4800, 'native': 5400, 'postprocess': 120}


def deadlines(ranks):
    return dict(DEADLINES, hardware_wrapper=240 if ranks == 128 else 270,
                hardware_postprocess=60 if ranks == 128 else 90)


def cohort_for(request=None):
    return rc_policy.cohort(request, COHORT)


def profile_for(request):
    return rc_policy.profile(request)


def loader_review_sha(request):
    if rc_policy.select(request) is None:
        return REVIEW_SHA
    expected = rc_policy.CANDIDATE_LOADER_REVIEW
    require(isinstance(expected, dict) and request['files'].get('profile_review') == expected,
            'candidate loader review must identify the registered application')
    return expected['sha256']


def qualification_proofs(request):
    if rc_policy.select(request) is not None:
        return rc_policy.qualifications(request, pinned, read)
    files = request['files']
    proofs = [pinned(files.get(key), sha) for key, sha in QUAL_SHA.items()]
    return qualifications(*(read(files[key]['path']) for key in ('consumer', 'consumer_native', 'consumer_profile', 'six_ts'))), proofs
CHECKS = ('source_unchanged', 'cache_unchanged', 'physical_topology_coordinates_labels_equal',
          'expected_reader_ranks_complete', 'producer_and_runtime_match', 'raw_oracle_independent',
          'exhaustive_record_comparison', 'geometry_passed')


def require(value, message):
    if not value:
        raise ValueError(message)


def read(path, limit=16 * 1024**2):
    with Path(path).open('rb') as stream:
        data = stream.read(limit + 1)
    require(len(data) <= limit, 'JSON byte cap: ' + str(path))
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, 'duplicate JSON key: ' + key)
            result[key] = value
        return result
    def invalid(value):
        raise ValueError('nonfinite JSON: ' + value)
    def real(value):
        result = float(value); require(math.isfinite(result), 'nonfinite JSON number'); return result
    return json.loads(data.decode('utf-8-sig'), object_pairs_hook=unique, parse_constant=invalid, parse_float=real)


def snapshot_file(source, target, limit):
    before = fp(source, limit)
    with Path(source).open('rb') as stream:
        data = stream.read(limit + 1)
    require(len(data) <= limit, 'snapshot byte cap')
    with Path(target).open('xb') as stream:
        stream.write(data)
    require(same(before, fp(source, limit)) and same(before, fp(target, limit)), 'snapshot/source changed')
    return {'observed_source': before, 'snapshot': fp(target, limit)}


def save(path, data):
    with Path(path).open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(data, stream, indent=2, ensure_ascii=False, sort_keys=True, allow_nan=False)
        stream.write('\n')


def fp(path, limit=256 * 1024**2):
    path = Path(path)
    before = path.stat()
    require(path.is_file() and before.st_size <= limit, 'small-proof cap: ' + str(path))
    sha, count = hashlib.sha256(), 0
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024**2), b''):
            count += len(block); require(count <= limit, 'file grew: ' + str(path)); sha.update(block)
    after = path.stat()
    require((before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns), 'file changed while hashing')
    return {'path': str(path.resolve()), 'bytes': count, 'sha256': sha.hexdigest()}


def same(left, right):
    return isinstance(left, dict) and isinstance(right, dict) and all(
        key in left and key in right and left[key] == right[key] for key in ('bytes', 'sha256'))


def no_links(path):
    path = Path(path).absolute()
    require(not any(p.is_symlink() for p in (path,) + tuple(path.parents)), 'symlink path/ancestor: ' + str(path))
    return path


def pinned(record, expected=None):
    require(isinstance(record, dict) and isinstance(record.get('path'), str) and
            Path(record['path']).is_absolute() and re.fullmatch('[a-f0-9]{64}', str(record.get('sha256', ''))),
            'missing absolute fingerprint descriptor')
    if expected:
        require(record['sha256'] == expected, 'unreviewed prerequisite fingerprint')
    require(type(record.get('bytes')) is int and record['bytes'] > 0, 'fingerprint needs positive byte count')
    actual = fp(record['path'])
    require(same(record, actual), 'proof fingerprint differs: ' + record['path'])
    return actual


def fresh(path, root=None):
    path = no_links(path)
    require(not path.exists(), 'output already exists')
    if root is not None:
        require(path.is_relative_to(Path(root).resolve()), 'output must remain in APP/runs')
    return path


def native_row(data):
    rows = data.get('data', {}).get('successData', [])
    require(isinstance(rows, list) and len(rows) == 1, 'exactly one native job record required')
    return rows[0]


def cohort_identity(identity, request=None):
    expected = cohort_for(request)
    for key in ('source_commit', 'numerical_source_sha256', 'binary_sha256', 'build_receipt_sha256'):
        require(identity.get(key) == expected[key], 'wrong actual cohort: ' + key)
    require(identity.get('libraries', {}).get('actual_libpetsc', {}).get('sha256') == expected['actual_libpetsc_sha256'], 'wrong actual PETSc')


def qualifications(consumer, native, closure, six):
    require(consumer.get('kind') == 'ns_exo_stabilized_numeric_consumer_gate' and consumer.get('passed') is True and
            consumer.get('scope') == 'new_stabilized_small_production_consumers_of_admitted_cache', 'consumer004 gate required')
    require(consumer.get('expected_cohort') == {k: v for k, v in COHORT.items() if k != 'build_receipt_sha256'}, 'consumer cohort')
    require(consumer.get('source', {}).get('commit') == COHORT['source_commit'] and consumer['source'].get('clean') is True and
            consumer.get('source_unchanged') is True and consumer.get('inputs_unchanged') is True and
            consumer.get('previous_consumer_results_used') is False, 'consumer source/input qualification')
    expected = {'raw_inlet_coverage', 'pressure_nullspace', 'bc_source_equivalence', 'new_frozen_consumers', 'frozen_physical_system_equivalence'}
    require(set(consumer.get('checks', {})) == expected and all(consumer['checks'][k].get('passed') is True for k in expected), 'consumer checks incomplete')
    require(len(consumer.get('launches', [])) == 7 and all(row.get('passed') is True for row in consumer['launches']), 'consumer seven actual launches')
    job = native_row(native)
    require(str(job.get('jobId')) == str(consumer.get('native_job_id')) == '2185813' and
            job.get('state') == 'SUCCEEDED' and job.get('exitCode') == job.get('jobExitCode') == 0, 'consumer original native terminal')
    require(closure.get('kind') == 'ns_exo_runtime_profile_bootstrap_closure' and closure.get('passed') is True and
            closure.get('consumer_exit_code') == closure.get('bootstrap_exit_code') == 0 and
            closure.get('profile_before', {}).get('sha256') == closure.get('profile_after', {}).get('sha256') == PROFILE_SHA,
            'consumer fixed profile closure')
    require(six.get('kind') == 'ns_exo_small_transient_validation' and six.get('passed') is True and
            six.get('source', {}).get('commit') == COHORT['source_commit'] and six['source'].get('clean') is True and
            six.get('inputs_unchanged') is True, 'actual six TS gate required')
    ids = {storage + '-' + method + '-steps3' for storage in ('exodus', 'cache') for method in ('ras', 'hand', 'centerline')}
    require(len(six.get('runs', [])) == 6 and {row.get('run_id') for row in six['runs']} == ids, 'six TS combinations')
    require(len(six.get('commands', [])) == 6 and all(row.get('returncode') == 0 and not row.get('error') and
            row.get('cleanup', {}).get('passed') is True for row in six['commands']), 'six TS executions/cleanup')
    for row in six['runs']:
        cohort_identity(row.get('provenance', {}).get('identity', {}))
        final = row.get('transient', {})
        require(row.get('passed') is True and row.get('snes_checks', {}).get('passed') is True and
                row.get('levels', {}).get('three_step_transient_passed') is True and
                int(final.get('accepted', -1)) == 3 and int(final.get('rejected', -1)) == 0 and
                abs(float(final.get('time', -1)) - .003) <= 1.e-12 and
                final.get('reason') in ('CONVERGED_ITS', 'CONVERGED_TIME'), 'strict TS completion')
        require(row.get('linear_checks') and all(check.get('passed') is True for check in row['linear_checks']), 'TS original KSP checks')
    return {'passed': True, 'consumer_native_job': '2185813', 'small_correctness_only': True, 'large_pde_success': None}


def admission_metadata(data, ranks):
    require(data.get('schema_version') == 2 and data.get('kind') == 'ns_exo_mesh_cache_admission' and
            data.get('passed') is True and data.get('scope') == 'topology_coordinates_labels_equivalence' and
            data.get('verification_policy') == 'streaming-exhaustive-v1', 'actual schema2 admission required')
    require(data.get('dm_name') == 'ns_exo_topology' and data.get('storage_version') == '3.0.0' and
            'distribution_name' in data and data['distribution_name'] is None, 'cache storage contract')
    require(all(data.get('checks', {}).get(key) is True for key in CHECKS), 'exhaustive admission checks')
    verification = data.get('verification', {})
    readers = verification.get('reader_ranks')
    require(isinstance(readers, list) and all(type(p) is int for p in readers) and readers == sorted(set(readers)) and
            readers == verification.get('expected_reader_ranks') and ranks in readers, 'no actual same-P reader admission')
    matches = [row for row in verification.get('reader_streams', []) if row.get('ranks') == ranks]
    require(len(matches) == 1 and matches[0].get('format') == 'hdf5', 'selected P reader proof')
    for key in ('cache', 'source_exodus'):
        require(type(data.get(key, {}).get('bytes')) is int and data[key]['bytes'] > 0 and
                re.fullmatch('[a-f0-9]{64}', str(data[key].get('sha256', ''))), 'cache/source identity absent')
    cells = verification.get('physical', {}).get('counts', {}).get('tetrahedra')
    require(type(cells) is int and cells > 0, 'actual exhaustive cell count absent')
    return {'readers': readers, 'selected_reader': matches[0], 'fine_cells': cells}


def validate_request(data):
    policy = rc_policy.validate_selector(data) # fixed None registry refuses before any proof/payload read
    require(data.get('schema_version') == (1 if policy is None else 2) and data.get('kind') == 'ns_exo_mesh_capacity_request', 'request schema')
    if policy is not None:
        require(set(data) == {'schema_version', 'kind', 'policy_id', 'project', 'ranks', 'nodes', 'resources',
                'deadlines', 'cohort', 'hardware_observation', 'python', 'hardware_sdk', 'base_manifest',
                'original_case', 'case', 'method', 'phase', 'role', 'experiment', 'profile_name', 'campaign',
                'run_id', 'cache', 'node_list', 'submission_dir', 'files'}, 'unknown/missing RC capacity request fields')
        require(set(data.get('files', {})) == {'admission', 'submit_tool', 'auditor', 'profile', 'profile_review',
                'rc_qualification', 'hardware_pilot_result', 'hardware_pilot_config', 'hardware_pilot_launch',
                'hardware_pilot_native'}, 'unknown/missing RC capacity prerequisite fields')
        loader_review_sha(data)
    ranks = data.get('ranks')
    require(type(ranks) is int and ranks in (128, 256) and type(data.get('nodes')) is int and data['nodes'] == ranks // 128, 'capacity exact layout')
    require(data.get('cohort') == cohort_for(data) and data.get('deadlines') == deadlines(ranks), 'reviewed pins/deadlines differ')
    require(data.get('resources') == {'cores_per_rank': 1, 'memory_mib_per_rank': 3072, 'ranks_per_node': 128, 'exclusive': True, 'ucx_tls': 'tcp,sm,self'}, 'capacity resource contract')
    require(all(type(data['resources'].get(key)) is int for key in ('cores_per_rank', 'memory_mib_per_rank', 'ranks_per_node')) and
            type(data['resources'].get('exclusive')) is bool, 'typed native resource contract')
    require(data.get('method') == 'ras' and data.get('phase') == 'mesh' and data.get('role') == 'formal' and
            data.get('experiment') == 'E5' and data.get('profile_name') == profile_for(data), 'only formal E5/RAS/mesh allowed')
    require(re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{1,96}', str(data.get('campaign', ''))) and
            data.get('run_id') == 'ras-mesh', 'fresh explicit capacity campaign')
    require('UNREVIEWED' not in data['campaign'] and 'UNREVIEWED' not in str(data.get('submission_dir')), 'template placeholders are not executable')
    require(data.get('hardware_observation') == HARDWARE_MODE, 'capacity uses explicit SDK002 kernel observation-only')
    require(isinstance(data.get('project'), str) and Path(data['project']).is_absolute(), 'absolute project required')
    require(data.get('base_manifest') == 'experiments/ddconf/manifest-large-v4.json', 'reviewed base manifest required')
    require(isinstance(data.get('cache'), str) and Path(data['cache']).is_absolute(), 'actual cache path required')
    require(isinstance(data.get('submission_dir'), str) and Path(data['submission_dir']).is_absolute(), 'absolute fresh submission directory required')
    require(data.get('node_list') in (None, '!cn12062'), 'unreviewed node expression')
    require(isinstance(data.get('python'), str) and Path(data['python']).is_absolute(), 'absolute Python path required')
    require(data.get('case') == 'fine1-red1-cache' and data.get('original_case') == 'fine1-red1', 'explicit cache case required')


def profiled(command, profile):
    script = ('set -euo pipefail\nprintf "%s  %s\\n" "$2" "$1" | sha256sum --check --status -\n'
              'export NS_EXO_PLATFORM_ENV="$1"\nsource "$1"\nshift 2\n'
              'unset PETSC_OPTIONS PETSC_OPTIONS_YAML\n'
              'export BENCH_PYTHON="$1" UCX_TLS=tcp,sm,self OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1\n'
              'export BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1\nexec "$@"')
    return ['bash', '-c', script, 'ddconf-capacity-profile', profile['path'], profile['sha256'], *map(str, command)]


def hardware_sources(sdk):
    index = pinned({'path': str(Path(sdk) / 'source-index.json'), 'sha256': HARDWARE_INDEX_SHA, 'bytes': 1375}, HARDWARE_INDEX_SHA)
    data = read(index['path']); require(data.get('source_commit') == HARDWARE_SOURCE, 'hardware SDK source')
    records = [index]
    for row in data['files']:
        path = Path(sdk) / row['relative_path']; records.append(pinned(dict(row, path=str(path))))
    return records


def load_hardware(sdk, request=None):
    records = hardware_sources(sdk)
    if request is not None and rc_policy.select(request) is not None:
        # Source proof is still the exact SDK002 implementation. Its worker
        # imports belong to a separate interpreter, never this RC outer owner.
        owner, extra = rc_policy.outer_owner(request, None, pinned)
        return owner, records + extra
    directory = Path(sdk) / 'experiments/ddconf'
    for name in ('runtime_probe_common', 'runtime_probe_policy', 'runtime_probe_processes'):
        path = directory / (name + '.py')
        require(name not in sys.modules or Path(sys.modules[name].__file__).resolve() == path.resolve(), 'helper module name collision')
        spec = importlib.util.spec_from_file_location(name, path); module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module; spec.loader.exec_module(module)
    owner, extra = rc_policy.outer_owner(request, sys.modules['runtime_probe_processes'].OwnedProcesses, pinned)
    return owner, records + extra


def observation(config, result, launch, ranks, nodes):
    """Capacity observes classes and masks; it never converts unknown to isolated."""
    require(config.get('schema_version') == result.get('schema_version') == 2 and
            config.get('witness_protocol') == result.get('witness_protocol') == HARDWARE_MODE['witness_protocol'] and
            config.get('isolation_policy') == HARDWARE_MODE['isolation_policy'] and
            config.get('observation_only') is True and config.get('expected_cpu_class') is None and
            config.get('ranks') == ranks and config.get('nodes') == nodes, 'explicit capacity hardware observation contract')
    require(result.get('kind') == 'ns_exo_external_cpu_library_probe' and result.get('passed') is True and
            result.get('hardware_observed') is True and result.get('runtime_libraries_match') is True and
            result.get('source_inputs_unchanged') is True and not result.get('worker_startup_errors') and
            not result.get('cpuset_errors') and not result.get('errors') and not result.get('library_errors'),
            'complete CPU/seven-library observation required')
    require(result.get('execution', {}).get('passed') is True and
            result['execution'].get('owned_cleanup', {}).get('passed') is True and
            result.get('hardware_qualification_passed') is False, 'probe execution/observation scope')
    kernel = result.get('kernel_cpuset', {})
    require(kernel.get('status') in ('unknown_unreadable', 'observed_consistent') and
            set(kernel.get('ranks', {})) == {str(rank) for rank in range(ranks)} and
            all(row.get('status') in ('unknown_unreadable', 'observed_consistent') and not row.get('contradictions')
                for row in kernel['ranks'].values()), 'known mask contradiction or missing per-rank masks')
    require(result.get('cpu_class_status') in ('homogeneous', 'mixed') and result.get('observed_cpu_classes'), 'CPU class observation incomplete')
    require(launch.get('passed') is True and launch.get('actual_ranks') == ranks and
            launch.get('process_manager') == 'drun-pmix' and len(launch.get('hosts', [])) == nodes,
            'probe original launcher incomplete')
    return {'hardware_observed': True, 'runtime_libraries_match': True,
            'cpu_class_status': result['cpu_class_status'], 'kernel_cpuset_status': kernel['status'],
            'isolation_passed': result.get('isolation_evidence', {}).get('passed'),
            'hardware_qualification_passed': False, 'performance_qualified': False,
            'scope': 'Capacity-only complete observation; mixed class or unreadable effective masks do not establish performance qualification.'}


def replay_probe(directory, ranks, nodes):
    """Reopen original SDK002 artifacts with the frozen validator, without MPI."""
    config_fp = fp(directory / 'config.json')
    config, result = read(config_fp['path']), read(directory / 'result.json')
    launch = read(directory / 'launch/launch-evidence.json')
    artifacts = result.get('artifacts', {})
    require(isinstance(artifacts, dict) and len(artifacts) <= 6 * ranks + 100 and
            sum(value.get('bytes', 256 * 1024**2 + 1) for value in artifacts.values()) <= 256 * 1024**2,
            'probe artifact count/bytes cap')
    proofs = []
    for name, descriptor in artifacts.items():
        require(isinstance(name, str) and not Path(name).is_absolute() and '..' not in Path(name).parts and
                Path(descriptor.get('path', '')).absolute() == (directory / name).absolute(), 'foreign probe artifact path')
        actual = fp(no_links(directory / name)); require(same(actual, descriptor), 'probe raw artifact drift')
        proofs.append(actual)
    require({'config.json', 'launch/launch-evidence.json', 'execution.json'}.issubset(artifacts), 'probe artifact closure incomplete')
    config['config_sha256'] = config_fp['sha256']
    records = [read(path) for path in sorted((directory / 'worker-records').glob('rank-*.json'))]
    witnesses = [read(path) for path in sorted((directory / 'worker-records').glob('host-*.json'))]
    elections = [{'record': read(path), 'fingerprint': sys.modules['runtime_probe_common'].fingerprint(path)}
                 for path in sorted((directory / 'worker-records').glob('election-*.json'))]
    require(len(records) == ranks and len(witnesses) == len(elections) == nodes, 'probe rank/election/witness shape')
    reproduced = sys.modules['runtime_probe_common'].validate(config, launch, records, witnesses, elections)
    for key in ('passed', 'hardware_observed', 'runtime_libraries_match', 'cpu_class_status', 'homogeneous_hardware',
                'hardware_qualification_passed', 'kernel_cpuset', 'isolation_evidence', 'ranks_per_host', 'observed_cpu_classes'):
        require(reproduced.get(key) == result.get(key), 'probe replay differs: ' + key)
    observation(config, result, launch, ranks, nodes)
    return result, config, launch, proofs + [fp(directory / 'result.json')]


def replay_command(request, directory):
    return [request['python'], str(Path(__file__).resolve()), '_replay-probe',
            '--hardware-sdk', request['hardware_sdk'], '--directory', str(directory),
            '--ranks', str(request['ranks']), '--nodes', str(request['nodes'])]


def replay_for_request(directory, request, owner, log):
    """RC parent and frozen SDK002 validator have disjoint import lifetimes."""
    if rc_policy.select(request) is None:
        return replay_probe(directory, request['ranks'], request['nodes']), None
    step = invoke(owner, replay_command(request, directory), request['project'],
                  log, request['deadlines']['postprocess'])
    require(step['passed'], 'isolated original SDK002 replay failed')
    value = read(log)
    require(value.get('schema_version') == 1 and value.get('kind') == 'ns_exo_isolated_sdk002_probe_replay' and
            value.get('passed') is True and value.get('ranks') == request['ranks'] and value.get('nodes') == request['nodes'] and
            value.get('hardware_sdk') == request['hardware_sdk'] and value.get('directory') == str(directory) and
            value.get('validator_import_scope') == 'original_sdk002_only' and
            value.get('new_MPI_launches') == value.get('new_scheduler_queries') == 0,
            'isolated SDK002 replay identity differs')
    require(value.get('sdk_source_fingerprints') == hardware_sources(request['hardware_sdk']),
            'isolated SDK002 source closure differs')
    return (value['probe'], value['config'], value['launch'], value['proofs']), step


def replay_worker(args):
    """Metadata-only child: import and execute only the pinned SDK002 validator."""
    require(args.ranks in (4, 128, 256) and args.nodes == (1 if args.ranks == 4 else args.ranks // 128),
            'bounded SDK002 replay shape')
    _, records = load_hardware(args.hardware_sdk)
    probe, config, launch, proofs = replay_probe(args.directory, args.ranks, args.nodes)
    for record in records: pinned(record)
    for record in proofs: require(same(fp(no_links(record['path'])), record), 'replayed raw proof changed')
    return {'schema_version': 1, 'kind': 'ns_exo_isolated_sdk002_probe_replay', 'passed': True,
            'ranks': args.ranks, 'nodes': args.nodes, 'hardware_sdk': str(args.hardware_sdk),
            'directory': str(args.directory), 'validator_import_scope': 'original_sdk002_only',
            'sdk_source_fingerprints': records, 'probe': probe, 'config': config, 'launch': launch, 'proofs': proofs,
            'new_MPI_launches': 0, 'new_scheduler_queries': 0}


def pilot(files):
    proofs = [pinned(files.get('hardware_pilot_' + key), sha) for key, sha in PILOT_SHA.items()]
    values = {key: read(files['hardware_pilot_' + key]['path']) for key in PILOT_SHA}
    observation(values['config'], values['result'], values['launch'], 4, 1)
    row = native_row(values['native'])
    require(str(row.get('jobId')) == '2186251' and row.get('state') == 'SUCCEEDED' and
            row.get('exitCode') == row.get('jobExitCode') == 0, 'actual SDK002 pilot native terminal')
    return proofs


def invoke(owner_class, command, cwd, log, seconds, separate_stderr=False):
    result = {'command': list(map(str, command)), 'timeout_seconds': seconds, 'passed': False}
    started, process, owner = time.monotonic(), None, None
    old = {}
    def stop(number, _frame):
        raise InterruptedError('capacity signal ' + str(number))
    try:
        for number in (signal.SIGTERM, signal.SIGINT): old[number] = signal.signal(number, stop)
        with Path(log).open('x') as stream, (Path(str(log) + '.stderr').open('x') if separate_stderr
                                           else contextlib.nullcontext(subprocess.STDOUT)) as error_stream:
            process = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL, stdout=stream,
                                       stderr=error_stream, start_new_session=True)
            owner = owner_class(process.pid)
            while process.poll() is None:
                owner.snapshot(); require(time.monotonic() - started < seconds, 'owned stage deadline exceeded'); time.sleep(.1)
            result['exit_code'] = process.returncode
    except BaseException as error:
        result['error'] = type(error).__name__ + ': ' + str(error)
    finally:
        for number in old: signal.signal(number, signal.SIG_IGN)
        try: result['owned_cleanup'] = owner.stop(process) if owner else {'passed': process is None, 'remaining_running': []}
        except BaseException as error: result['owned_cleanup'] = {'passed': False, 'error': str(error)}
        for number, handler in old.items(): signal.signal(number, handler)
    result['wall_seconds'] = time.monotonic() - started
    result['passed'] = result.get('exit_code') == 0 and not result.get('error') and result['owned_cleanup']['passed']
    result['log'] = fp(log)
    if separate_stderr: result['stderr'] = fp(str(log) + '.stderr')
    return result


def verify_build(root, request=None):
    cohort = cohort_for(request)
    build_fp = fp(root / 'build/ddconf-build.json'); require(build_fp['sha256'] == cohort['build_receipt_sha256'], 'reviewed build receipt required')
    build = read(build_fp['path']); require(build.get('passed') is True and build.get('source', {}).get('commit') == cohort['source_commit'], 'build identity')
    require(build.get('source_files', {}).get('sha256') == build.get('source_files_after', {}).get('sha256') == cohort['numerical_source_sha256'], 'numerical source inventory')
    inventory = build['source_files']['files']
    canonical = json.dumps(inventory, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
    require(hashlib.sha256(canonical).hexdigest() == cohort['numerical_source_sha256'], 'inventory digest')
    records = [build_fp]
    for row in inventory: records.append(pinned(dict(row, path=str(root / row['path']))))
    binary = fp(root / 'ns_fem'); require(binary['sha256'] == build['executable']['sha256'] == cohort['binary_sha256'], 'reviewed solver binary required')
    library = build['dependencies']['actual_libpetsc']; actual = pinned(library, cohort['actual_libpetsc_sha256'])
    require(library.get('source') == 'ldd' and library.get('exists') is True, 'build actual PETSc source')
    dependencies = [pinned(build['dependencies'][name]) for name in ('petscconf', 'petscvariables', 'libpetsc')]
    require(same(dependencies[-1], actual), 'PETSc prefix and actual library differ')
    state = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root, capture_output=True, text=True, timeout=10)
    dirty = subprocess.run(['git', 'status', '--porcelain', '--untracked-files=normal'], cwd=root, capture_output=True, text=True, timeout=10)
    require(state.returncode == dirty.returncode == 0 and state.stdout.strip() == cohort['source_commit'] and not dirty.stdout.strip(), 'reviewed APP must remain tracked clean')
    return build, records + [binary, actual] + dependencies


def command_for(root, manifest, request, action):
    return [request['python'], str(root / 'experiments/ddconf/run.py'), '--root', str(root),
            '--manifest', str(manifest), action, '--experiment', 'E5', '--case', request['case'],
            '--method', 'ras', '--phase', 'mesh', '--composition', 'multiplicative', '--coarse-weight', '1',
            '--profile', profile_for(request), '--platform', 'szcs', '--ranks', str(request['ranks']), '--threads', '1',
            '--campaign', request['campaign'], '--run-id', 'ras-mesh', '--role', 'formal', '--timeout', '3600']


def check_preview(meta, request, admission_fp, admission, manifest):
    cohort = cohort_for(request)
    require(meta.get('kind') == 'solver' and meta.get('phase') == 'mesh' and meta.get('method') == 'ras' and
            meta.get('role') == 'formal' and meta.get('experiment_id') == 'E5' and meta.get('profile') == profile_for(request), 'public scope mismatch')
    require(meta.get('request') == {'platform': 'szcs', 'ranks': request['ranks'], 'threads_per_rank': 1}, 'public layout intent mismatch')
    require(meta.get('source', {}).get('commit') == cohort['source_commit'] and meta['source'].get('clean') is True and
            meta.get('executable', {}).get('sha256') == cohort['binary_sha256'] and
            meta.get('build', {}).get('sha256') == cohort['build_receipt_sha256'] and meta['build'].get('validated') is True,
            'public preview source/build/binary mismatch')
    require(meta['build']['receipt']['source_files']['sha256'] == cohort['numerical_source_sha256'], 'public numerical source mismatch')
    require(meta.get('manifest', {}).get('sha256') == manifest['sha256'], 'public manifest mismatch')
    selected = meta.get('mesh_inputs', {}).get('cache_admission', {})
    require(selected.get('sha256') == admission_fp['sha256'] and selected.get('selected_reader_proof', {}).get('ranks') == request['ranks'], 'public selected P admission mismatch')
    mesh = meta.get('mesh_inputs', {})
    records = {row['path']: row for row in meta.get('inputs', [])}
    require(same(records.get(mesh.get('mesh')), admission['cache']) and
            same(records.get(mesh.get('bc_source_mesh')), admission['source_exodus']), 'actual source/cache fingerprints differ')


def selected_reader(reader, launch, admission, ranks, nodes):
    require(reader.get('passed') is True and reader.get('phase') == 'reader' and reader.get('format') == 'hdf5' and
            reader.get('ranks') == ranks and same(reader.get('input'), admission['cache']) and
            same(reader.get('input_after'), admission['cache']) and launch.get('passed') is True and
            launch.get('actual_ranks') == ranks and launch.get('process_manager') == 'drun-pmix',
            'actual same-P reader execution missing')
    hosts, ids = {}, []
    for rank in launch.get('rank_records', []):
        ids.append(rank.get('rank'))
        require(isinstance(rank.get('host'), str) and len(rank.get('cpus', [])) == 1 and
                type(rank['cpus'][0]) is int and
                rank.get('transport_environment', {}).get('values', {}).get('UCX_TLS') == 'tcp,sm,self',
                'selected reader binding/transport incomplete')
        hosts.setdefault(rank['host'], []).append(rank['cpus'][0])
    require(sorted(ids) == list(range(ranks)) and len(hosts) == nodes and set(hosts) == set(launch.get('hosts', [])) and
            all(len(cpus) == len(set(cpus)) == 128 for cpus in hosts.values()), 'selected reader exact layout differs')


def protected_manifest(base, actual, request, source, cache, admission):
    expected_case = dict(base['cases'][request['original_case']])
    root = Path(request['project'])
    expected_case.update(mesh=cache.relative_to(root).as_posix(), mesh_format='petsc_hdf5',
                         mesh_name='ns_exo_topology', bc_source_mesh=source.relative_to(root).as_posix(),
                         mesh_cache_admission=Path(admission['path']).relative_to(root).as_posix())
    expected = dict(base)
    expected['cases'] = dict(base['cases'], **{request['case']: expected_case})
    expected['title'] = base.get('title', 'ns-exo experiment') + ' / admitted cache'
    require(actual == expected, 'materializer changed physics, original cases, methods or profiles')


def hardware_command(request, output):
    command = [request['python'], str(Path(request['hardware_sdk']) / 'experiments/ddconf/runtime_probe.py'),
               'run', '--project', request['project'], '--output', str(output), '--ranks', str(request['ranks']),
               '--nodes', str(request['nodes']), '--python', request['python'], '--timeout', '120', '--ucx-tls', 'tcp,sm,self',
               '--profile', request['files']['profile']['path'], '--profile-sha256', PROFILE_SHA,
               '--loader-review', request['files']['profile_review']['path'], '--loader-review-sha256', loader_review_sha(request),
               '--postprocess-seconds', str(request['deadlines']['hardware_postprocess']),
               '--isolation-policy', 'kernel_effective_cpuset_v1', '--observation-only']
    return command


def native_bootstrap(request, preparation, controller):
    script = ('set -euo pipefail\nprintf "%s  %s\\n" "$2" "$1" | sha256sum --check --status -\n'
              'export NS_EXO_PLATFORM_ENV="$1"\nsource "$1"\n'
              'unset PETSC_OPTIONS PETSC_OPTIONS_YAML\n'
              'export BENCH_PYTHON="$3" UCX_TLS=tcp,sm,self OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1\n'
              'export BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1\n'
              'printf "%s  %s\\n" "$5" "$4" | sha256sum --check --status -\n'
              'for attempt in {1..30}; do test -s "$8" && break; sleep 1; done\n'
              'test -s "$8"\n'
              'exec "$3" "$4" run --preparation "$6" --preparation-sha256 "$7"')
    return ['bash', '-c', script, 'ddconf-capacity-native', request['files']['profile']['path'], PROFILE_SHA,
            request['python'], controller['path'], controller['sha256'], preparation['path'], preparation['sha256'],
            str(Path(request['submission_dir']) / 'submission.json')]


def prepare(args):
    request = read(args.request); root = Path(request.get('project', '')).resolve()
    rc_policy.select(request) # Unregistered RC requests cannot even create preparation directories.
    out = fresh(args.output, root / 'runs'); out.mkdir(parents=True)
    failure = {'schema_version': 1, 'kind': 'ns_exo_mesh_capacity_preparation_failure', 'passed': False,
               'ready_to_review': False, 'scheduler_submitted': False, 'large_pde_success': None, 'commands': []}
    started = time.monotonic()
    def remaining():
        seconds = int(DEADLINES['prepare'] - (time.monotonic() - started)) - 20
        require(seconds > 0, 'total preparation deadline exhausted')
        return seconds
    try:
        validate_request(request)
        # Reject missing/other-P admission before any S/H scan or manifest creation.
        admission_fp = pinned(request.get('files', {}).get('admission'))
        admission = read(admission_fp['path']); admitted = admission_metadata(admission, request['ranks'])
        files = request['files']; small = [fp(args.request), admission_fp]
        for key, sha in [('profile', PROFILE_SHA), ('profile_review', loader_review_sha(request))]:
            small.append(pinned(files.get(key), sha))
        selected = admitted['selected_reader']; small.append(pinned(selected))
        reader = read(selected['path']); launch_fp = pinned(reader.get('execution', {}).get('launch_evidence')); small.append(launch_fp)
        reader_launch = read(launch_fp['path'])
        selected_reader(reader, reader_launch, admission, request['ranks'], request['nodes'])
        qualification, qualifier_proofs = qualification_proofs(request); small += qualifier_proofs
        small += pilot(files)
        build, build_records = verify_build(root, request); small += build_records
        owner, sdk_records = load_hardware(request['hardware_sdk'], request); small += sdk_records
        if request.get('policy_id') is not None:
            # Run the same SDK002 build/ELF/loader checks as the compute launch
            # before materializing a multi-gigabyte case or reserving nodes.
            command = hardware_command(request, out / 'execution/hardware-probe')
            command[2] = 'plan'
            preview = out / 'hardware-preview.json'
            check = invoke(owner, profiled(command, files['profile']), root, preview, min(60, remaining()), separate_stderr=True)
            failure['commands'].append(check)
            require(check['passed'], 'SDK002 hardware preview rejected the candidate build or loader review')
            config = read(preview)['config']
            cohort = cohort_for(request)
            inputs = config['inputs']
            require(config['project'] == str(root) and config['app_commit'] == cohort['source_commit'] and
                    (config['ranks'], config['nodes']) == (request['ranks'], request['nodes']) and
                    inputs['app_executable']['sha256'] == cohort['binary_sha256'] and
                    inputs['build_receipt']['sha256'] == cohort['build_receipt_sha256'] and
                    inputs['loader_review']['sha256'] == loader_review_sha(request) and
                    inputs['profile']['sha256'] == PROFILE_SHA and len(config['libraries']) == 7,
                    'SDK002 metadata plan describes another capacity run')
            small.append(fp(preview))
        for key in ('submit_tool', 'auditor'): small.append(pinned(files.get(key)))
        small.append(fp(request['python']))
        submit = Path(files['submit_tool']['path'])
        for name in ('allocation_entry.py', 'rank_wrapper.py', 'transport_env.py'):
            small.append(fp(submit.with_name(name)))
        small += [fp(Path(files['auditor']['path']).with_name(name)) for name in ('large_run_audit.py', 'large_runtime_audit.py')]
        small += [fp(__file__), fp(rc_policy.__file__)]
        for name in ('experiments/ddconf/cache_case.py', 'experiments/ddconf/run.py', 'dawn-env.sh'):
            small.append(fp(root / name))
        base_manifest = root / request['base_manifest']; base = read(base_manifest); small.append(fp(base_manifest))
        rc_policy.validate_profile(base, request)
        source = (root / base['cases'][request['original_case']]['mesh']).resolve()
        cache = Path(request['cache']).resolve()
        require(source.is_relative_to(root) and cache.is_relative_to(root) and
                source.is_file() and cache.is_file() and source.stat().st_size == admission['source_exodus']['bytes'] and
                cache.stat().st_size == admission['cache']['bytes'], 'actual cache/source missing or byte size differs')
        public_dir = fresh(root / 'runs/ddconf' / request['campaign'] / 'ras-mesh')
        submission_dir = fresh(request['submission_dir'], root / 'runs')
        manifest_path = out / 'manifest.json'
        command = [request['python'], str(root / 'experiments/ddconf/cache_case.py'), '--root', str(root),
                   '--base-manifest', str(base_manifest), '--case', request['original_case'], '--new-case', request['case'],
                   '--admission', admission_fp['path'], '--cache', str(cache), '--output', str(manifest_path)]
        step = invoke(owner, profiled(command, files['profile']), root, out / 'case-materializer.log', remaining())
        failure['commands'].append(step)
        require(step['passed'], 'actual admitted-cache case materializer failed')
        manifest = read(manifest_path); provenance = read(str(manifest_path) + '.provenance.json')
        protected_manifest(base, manifest, request, source, cache, admission_fp)
        require(provenance.get('passed') is True and provenance.get('unchanged_profiles_and_methods') is True,
                'case materialization missing protected physics provenance')
        # Capture stdout separately: public dry-run prints metadata, not success evidence.
        preview_path = out / 'public-preview.json'
        dry = invoke(owner, profiled(command_for(root, manifest_path, request, 'dry-run'), files['profile']),
                     root, preview_path, remaining(), separate_stderr=True)
        failure['commands'].append(dry)
        require(dry['passed'], 'actual public formal dry-run rejected')
        meta = read(preview_path); manifest_fp = fp(manifest_path)
        check_preview(meta, request, admission_fp, admission, manifest_fp)
        small += [manifest_fp, fp(str(manifest_path) + '.provenance.json'), fp(preview_path)]
        small += [dict(row, path=str(root / row['path'])) for row in meta['inputs']
                  if row['path'] not in {meta['mesh_inputs']['mesh'], meta['mesh_inputs']['bc_source_mesh']}]
        # Small proof closure only; the public entry owns the actual big-file hashes.
        small += [dict(row, path=str(root / row['path'])) for row in meta.get('cache_proof_inputs', [])]
        records = {row['path']: row for row in small}
        for row in records.values(): pinned(row)
        data_bytes = admission['cache']['bytes'] + admission['source_exodus']['bytes']
        audit_plan = {'schema_version': 1, 'kind': 'ns_exo_large_run_audit_plan',
                      'expected_cohort': dict(cohort_for(request), mesh_format='petsc_hdf5', final_admission_sha256=admission_fp['sha256']),
                      'scaling_layouts': ['%d:%dx128' % (request['ranks'], request['nodes'])], 'require_transfer_diagnostics': False,
                      'runs': [{'id': 'capacity-mesh', 'directory': str(public_dir), 'expected': {'case': request['case'],
                                'method': 'ras', 'phase': 'mesh', 'profile': profile_for(request), 'role': 'formal',
                                'ranks': request['ranks'], 'threads_per_rank': 1}}]}
        audit_path = out / 'mesh-audit-plan.json'; save(audit_path, audit_plan); records[str(audit_path)] = fp(audit_path)
        plan = {'schema_version': 1, 'kind': 'ns_exo_mesh_capacity_preparation', 'passed': True,
                'scope': 'One construction-only public run; not PDE or performance qualification.',
                'request': request, 'request_fingerprint': fp(args.request), 'controller': fp(__file__),
                'cohort': cohort_for(request), 'qualification': qualification, 'admission': admission_fp,
                'reader_ranks': admitted['readers'], 'selected_reader_proof': selected, 'expected_fine_cells': admitted['fine_cells'],
                'actual_source_cache_identities': {'source_exodus': admission['source_exodus'], 'cache': admission['cache']},
                'manifest': manifest_fp, 'public_directory': str(public_dir), 'audit_plan': fp(audit_path),
                'input_fingerprints': list(records.values()), 'preparation_commands': list(failure['commands']),
                'public_command': command_for(root, manifest_path, request, 'run'),
                'hardware_command': hardware_command(request, out / 'execution/hardware-probe'),
                'hash_budget': {'source_plus_cache_bytes': data_bytes, 'preparation_known_S_H_passes': 5,
                                'preparation_known_S_H_read_bytes': 5 * data_bytes, 'public_run_S_H_passes': 3,
                                'public_run_S_H_read_bytes': 3 * data_bytes, 'controller_extra_big_hashes_in_allocation': 0,
                                'other_small_proof_boundary_library_reads': 'additional, separately scoped'},
                'native_terminal_required': True, 'scheduler_submitted': False,
                'linear_success': None, 'transient_success': None, 'large_pde_success': None}
        prep_path = out / 'preparation.json'; save(prep_path, plan); prep_fp = fp(prep_path)
        native_command = native_bootstrap(request, prep_fp, plan['controller'])
        submit_args = [request['python'], str(submit), '--platform', 'szcs', '--ranks', str(request['ranks']),
                       '--nodes', str(request['nodes']), '--ranks-per-node', '128', '--cores-per-rank', '1',
                       '--memory-mb-per-rank', '3072', '--timeout-seconds', '5400', '--exclusive', '--queue', 'q_hpcapp',
                       '--name', request['campaign'], '--project', str(root), '--submission-dir', str(submission_dir),
                       '--platform-env', files['profile']['path']]
        if request.get('node_list'): submit_args += ['--node-list', request['node_list']]
        preview_native = out / 'native-preview.json'
        native_step = invoke(owner, submit_args + ['--dry-run', '--', *native_command], root, preview_native,
                             min(30, remaining()), separate_stderr=True)
        failure['commands'].append(native_step)
        require(native_step['passed'], 'native dry-run adapter rejected')
        native = read(preview_native)
        require(native.get('status') == 'dry_run' and native.get('requested_ranks') == request['ranks'] and
                native.get('requested_nodes') == request['nodes'] and native.get('memory_mb_per_rank') == 3072 and
                native.get('reserved_cores_per_rank') == 1 and native.get('exclusive') is True and
                native.get('requested_command') == native_command and native.get('resource_kind') == 'core' and
                native.get('max_requested_memory_mb_per_node') == 393216 and native.get('timeout_seconds') == 5400,
                'native preview contract')
        seal = {'schema_version': 1, 'kind': 'ns_exo_mesh_capacity_review_bundle', 'passed': True,
                'preparation': prep_fp, 'native_preview': fp(preview_native), 'native_preview_execution': native_step,
                'submit_only_after_root_review_command': submit_args + ['--', *native_command],
                'scheduler_submitted': False, 'large_pde_success': None}
        save(out / 'review-bundle.json', seal)
        return seal
    except BaseException as error:
        failure['error'] = type(error).__name__ + ': ' + str(error)
        failure['elapsed_seconds'] = time.monotonic() - started
        save(out / 'preparation-failed.json', failure)
        return failure


def hardware_main_link(probe, config, probe_launch, main_launch, ranks, nodes):
    observed_scope = observation(config, probe, probe_launch, ranks, nodes)
    require(probe_launch.get('passed') is True and main_launch.get('passed') is True and
            probe_launch.get('process_manager') == main_launch.get('process_manager') == 'drun-pmix', 'both launches must pass')
    job = str(config.get('scheduler_job_id', ''))
    require(job and str(probe_launch.get('scheduler', {}).get('job_id')) ==
            str(main_launch.get('scheduler', {}).get('job_id')) == job, 'probe/main are not in one allocation')
    observed, physical = {}, {}
    for row in probe_launch.get('rank_records', []):
        require(isinstance(row.get('host'), str) and len(row.get('cpus', [])) == 1 and len(row.get('topology', [])) == 1,
                'probe bound CPU record')
        observed.setdefault(row['host'], set()).add(row['cpus'][0])
        top = row['topology'][0]
        physical[(row['host'], row['cpus'][0])] = (top.get('socket'), top.get('core'))
    main = {}
    ids = []
    for row in main_launch.get('rank_records', []):
        ids.append(row.get('rank'))
        require(len(row.get('cpus', [])) == 1 and row['cpus'][0] in observed.get(row.get('host'), set()),
                'main CPU not covered by same-host observation')
        require(row.get('transport_environment', {}).get('values', {}).get('UCX_TLS') == 'tcp,sm,self', 'main transport drift')
        topology = row.get('topology', [])
        require(len(topology) == 1 and (topology[0].get('socket'), topology[0].get('core')) ==
                physical[(row['host'], row['cpus'][0])], 'main/probe physical CPU differs')
        main.setdefault(row['host'], []).append(row['cpus'][0])
    require(sorted(ids) == list(range(ranks)) and set(main) == set(observed) and len(main) == nodes and
            all(len(values) == len(set(values)) == 128 for values in main.values()), 'main exact 128-per-host layout')
    runtime_ids = set()
    for record in main_launch.get('runtime_rank_records', []):
        rank, host = record.get('rank'), record.get('host')
        require(type(rank) is int and rank in ids and host in observed and record.get('samples'), 'main runtime rank samples missing')
        runtime_ids.add(rank)
        for sample in record['samples']:
            cpus, topology = sample.get('cpus', []), sample.get('topology', [])
            require(len(cpus) == len(topology) == 1 and cpus[0] in observed[host] and
                    (topology[0].get('socket'), topology[0].get('core')) == physical[(host, cpus[0])],
                    'main runtime CPU sample not observed on same host')
    require(runtime_ids == set(range(ranks)), 'not every main rank has a runtime CPU sample')
    return {'passed': True, 'same_allocation_job_id': job, 'hosts': sorted(main), 'main_cpus_observed': True,
            'all_main_runtime_ranks_observed': True, 'capacity_observation': observed_scope,
            'homogeneous_hardware_observed': probe.get('homogeneous_hardware'),
            'hardware_qualification_passed': probe.get('hardware_qualification_passed'),
            'performance_qualified': False, 'scope': 'capacity observation only; final solve hardware contract is a separate gate'}


def capacity_metrics(meta, public_result, audit, expected_cells, request=None):
    require(public_result.get('passed') is True and meta.get('phase') == 'mesh' and meta.get('method') == 'ras' and
            meta.get('role') == 'formal' and meta.get('experiment_id') == 'E5', 'one accepted formal E5 RAS mesh required')
    require(audit.get('passed') is True and len(audit.get('runs', [])) == 1, 'independent mesh audit required')
    row = audit['runs'][0]
    require(row.get('passed') is True and row.get('phase') == 'mesh' and row.get('method') == 'ras' and
            row.get('levels') == {'construction_completed': True, 'linear_applicable': False,
                                  'linear_passed': None, 'three_step_transient_passed': None}, 'construction scope differs')
    cohort_identity(row.get('provenance', {}).get('identity', {}), request)
    records = public_result.get('records', {})
    require(not any(records.get(key) for key in ('linear', 'transient', 'frozen', 'system')), 'solve records in mesh scope')
    mesh, ready = records.get('mesh', []), records.get('ready', [])
    require(len(mesh) == len(ready) == 1 and int(mesh[0].get('fine_cells', -1)) == expected_cells and
            int(mesh[0].get('fine_dofs', 0)) > 0 and math.isfinite(float(ready[0].get('setup_s', 'nan'))), 'actual cells/free DOFs/ready absent')
    memory = records.get('memory', [])
    complete = [row for row in memory if row.get('stage') == 'complete']
    require(len(complete) == 1 and str(complete[0].get('available')) == '1', 'complete MPI rank HWM unavailable')
    hwm = {key: int(complete[0][key]) for key in ('min_rank_hwm_bytes', 'max_rank_hwm_bytes', 'sum_rank_hwm_bytes')}
    require(0 < hwm['min_rank_hwm_bytes'] <= hwm['max_rank_hwm_bytes'] <= hwm['sum_rank_hwm_bytes'], 'invalid complete HWM')
    return {'fine_cells': int(mesh[0]['fine_cells']), 'free_dofs': int(mesh[0]['fine_dofs']),
            'mesh_record': mesh[0], 'ready_record': ready[0], 'construction_stages': records.get('construction_stage', []),
            'memory_stages': memory, 'complete_hwm': hwm,
            'memory_scope': 'MPI rank process HWM min/max/sum; not final individual rank RSS, per-node MemAvailable or page cache',
            'linear_applicable': False, 'linear_success': None, 'transient_success': None, 'large_pde_success': None}


def leader_memory():
    values = {}
    try:
        for line in Path('/proc/meminfo').read_text().splitlines():
            key, value = line.split(':', 1)
            if key in ('MemTotal', 'MemAvailable', 'MemFree', 'Cached', 'Buffers'):
                values[key + '_kib'] = int(value.split()[0])
        return {'scope': 'controller leader host only; other nodes unknown', 'values': values}
    except (OSError, ValueError) as error:
        return {'scope': 'controller leader only', 'status': 'unknown', 'error': str(error)}


def allocation_shape(text, ranks, nodes):
    hosts = {}
    for line in text.splitlines():
        parts = line.split()
        if not parts or parts[0].startswith('#'): continue
        require(len(parts) >= 3 and parts[1].isdigit() and parts[2].isdigit() and
                int(parts[1]) == int(parts[2]) > 0, 'typed core1 allocation columns differ')
        host = parts[0].split('.')[0]
        hosts[host] = hosts.get(host, 0) + int(parts[2])
    require(len(hosts) == nodes and sum(hosts.values()) == ranks and all(count == 128 for count in hosts.values()),
            'allocation snapshot exact 128-per-host shape differs')
    return hosts


def validate_plan(plan, prep_fp):
    request = plan.get('request'); validate_request(request)
    require(plan.get('kind') == 'ns_exo_mesh_capacity_preparation' and plan.get('schema_version') == 1 and
            plan.get('passed') is True and plan.get('cohort') == cohort_for(request), 'no passed pinned preparation')
    root, output = Path(request['project']), Path(prep_fp['path']).parent
    require(output.is_relative_to(root / 'runs') and plan.get('public_directory') ==
            str(root / 'runs/ddconf' / request['campaign'] / 'ras-mesh'), 'foreign public run/output directory')
    require(plan.get('public_command') == command_for(root, Path(plan['manifest']['path']), request, 'run') and
            plan.get('hardware_command') == hardware_command(request, output / 'execution/hardware-probe'),
            'stored command differs from reviewed exact reconstruction')
    require(plan.get('linear_success') is None and plan.get('transient_success') is None and
            plan.get('large_pde_success') is None, 'mesh preparation claims a solve')
    require(fp(__file__) == plan.get('controller'), 'external controller source changed')
    for record in plan['input_fingerprints']: pinned(record)
    pinned(plan['request_fingerprint']); pinned(plan['manifest']); pinned(plan['audit_plan'])
    return request


def own_submission(document, request, preparation, controller, job_id):
    require(document.get('status') == 'submitted' and str(document.get('job_id')) == job_id and
            document.get('requested_ranks') == request['ranks'] and document.get('requested_nodes') == request['nodes'] and
            document.get('reserved_cores_per_rank') == 1 and document.get('resource_kind') == 'core' and
            document.get('ranks_per_node') == 128 and document.get('memory_mb_per_rank') == 3072 and
            document.get('exclusive') is True and document.get('timeout_seconds') == DEADLINES['native'] and
            document.get('requested_command') == native_bootstrap(request, preparation, controller),
            'native request receipt differs from reviewed exact command/resource contract')
    command = document.get('submission_command', [])
    require('-R' in command and command[command.index('-R') + 1] == 'core=1,mem=3072MB' and
            ['--exclusive', 'job'] == command[command.index('--exclusive'):command.index('--exclusive') + 2],
            'native literal resource request differs')


def terminal_core_request(job, group, submission):
    """Core1 evidence has two native serializations; known contradictions fail.

    P/N/memory/host/terminal and original main/probe single-core coverage remain
    separate mandatory finalize checks. A missing redundant affResource is not
    inserted into the original record and never grants performance permission.
    """
    require(submission.get('resource_kind') == 'core' and
            type(submission.get('reserved_cores_per_rank')) is int and
            submission['reserved_cores_per_rank'] == 1 and
            type(submission.get('memory_mb_per_rank')) is int and submission['memory_mb_per_rank'] > 0,
            'submitted typed core1 contract required')
    command = submission.get('submission_command', [])
    require(isinstance(command, list) and command.count('-R') == 1 and
            command.index('-R') + 1 < len(command) and
            command[command.index('-R') + 1] == 'core=1,mem=%dMB' % submission['memory_mb_per_rank'],
            'submitted literal core1/memory request differs')
    require(job.get('hasResourceAffinityReq') is True and
            group.get('affinityRequest') == ['core[count=1]'] and
            type(group.get('resAlloc', {}).get('cpu')) is int and group['resAlloc']['cpu'] == 1,
            'terminal literal/actual affinity evidence contradicts core1')
    requested = group.get('resReq')
    require(isinstance(requested, dict), 'terminal resReq must be a mapping')
    require(requested.get('mem') == group.get('resAlloc', {}).get('mem') == submission['memory_mb_per_rank'],
            'terminal actual/requested/submitted memory differs')
    if 'affResource' in requested:
        value = requested['affResource']
        require(isinstance(value, dict) and set(value) == {'core'} and type(value['core']) is int and value['core'] == 1,
                'known terminal resReq.affResource contradicts typed core1')
        return 'terminal_resReq_affResource_core_v1'
    return 'submitted_literal_plus_terminal_affinity_actual_core1_v1'


def run(args):
    started = time.monotonic()
    out = fresh(args.preparation.absolute().parent / 'execution'); out.mkdir()
    receipt = {'schema_version': 1, 'kind': 'ns_exo_mesh_capacity_execution', 'passed': False,
               'scope': 'construction execution only; final native terminal is collected separately',
               'preparation': {'path': str(args.preparation.absolute()), 'sha256': args.preparation_sha256},
               'native_job_id': os.environ.get('CCS_JOB_ID'), 'native_terminal_required': True,
               'native_terminal': {'status': 'pending_external_collection'},
               'leader_memory_before': leader_memory(), 'other_node_memory_before': 'unknown: SDK002 observes CPU/libraries, not per-node MemAvailable',
               'commands': [], 'capacity_gate_passed': None, 'performance_qualified': False,
               'linear_success': None, 'transient_success': None, 'large_pde_success': None}
    request = None
    save(out / 'started.json', receipt)
    previous_signals = {}
    def interrupted(number, _frame):
        raise InterruptedError('capacity controller signal ' + str(number))
    for number in (signal.SIGINT, signal.SIGTERM):
        previous_signals[number] = signal.signal(number, interrupted)
    try:
        prep_fp = pinned({'path': str(args.preparation.absolute()), 'sha256': args.preparation_sha256,
                          'bytes': args.preparation.stat().st_size})
        plan = read(prep_fp['path']); request = validate_plan(plan, prep_fp)
        root = Path(request['project'])
        require(os.environ.get('CCS_JOB_ID') and Path(os.environ.get('CCS_ALLOC_FILE', '/nonexistent')).is_file(), 'real Donau allocation required')
        receipt['preparation'] = prep_fp
        receipt['native_terminal']['submission_directory'] = request['submission_dir']
        receipt['allocation'] = snapshot_file(os.environ['CCS_ALLOC_FILE'], out / 'allocation.txt', 256 * 1024)
        receipt['allocation_host_shape'] = allocation_shape((out / 'allocation.txt').read_text(), request['ranks'], request['nodes'])
        fresh(plan['public_directory'])
        owner, _ = load_hardware(request['hardware_sdk'], request)
        submission_fp = fp(Path(request['submission_dir']) / 'submission.json')
        own_submission(read(submission_fp['path']), request, prep_fp, plan['controller'], os.environ['CCS_JOB_ID'])
        receipt['submission'] = submission_fp
        receipt['submission_snapshot'] = snapshot_file(submission_fp['path'], out / 'submission.json', 1024**2)['snapshot']
        step = invoke(owner, profiled(plan['hardware_command'], request['files']['profile']), root,
                      out / 'hardware.log', request['deadlines']['hardware_wrapper']); receipt['commands'].append(step)
        require(step['passed'], 'same-allocation hardware observation failed')
        hroot = out / 'hardware-probe'
        (probe, config, plaunch, raw_proofs), replay = replay_for_request(hroot, request, owner, out / 'hardware-validation.json')
        if replay is not None: receipt['hardware_validation'] = replay
        receipt['hardware_raw_artifacts'] = raw_proofs
        receipt['probe_proof'] = {name: fp(hroot / relative) for name, relative in (
            ('result', 'result.json'), ('config', 'config.json'), ('launch', 'launch/launch-evidence.json'))}
        require(DEADLINES['native'] - 120 - (time.monotonic() - started) >= DEADLINES['public_cli'] + DEADLINES['postprocess'],
                'insufficient unchanged public CLI budget; main was not launched')
        step = invoke(owner, profiled(plan['public_command'], request['files']['profile']), root,
                      out / 'public-mesh.log', DEADLINES['public_cli']); receipt['commands'].append(step)
        require(step['passed'], 'public mesh CLI failed or timed out; preserve its raw output')
        directory = Path(plan['public_directory'])
        meta, public_result, main_launch = (read(directory / name) for name in ('run.json', 'result.json', 'launch-evidence.json'))
        receipt['hardware_main_link'] = hardware_main_link(probe, config, plaunch, main_launch, request['ranks'], request['nodes'])
        audit_path = out / 'mesh-independent-audit.json'
        command = [request['python'], request['files']['auditor']['path'], '--plan', plan['audit_plan']['path'], '--output', str(audit_path)]
        audited = invoke(owner, command, root, out / 'mesh-audit.log', DEADLINES['postprocess']); receipt['commands'].append(audited)
        require(audited['passed'], 'independent mesh audit failed')
        receipt['actual_capacity'] = capacity_metrics(meta, public_result, read(audit_path), plan['expected_fine_cells'], request)
        receipt['public_run'] = {'directory': str(directory), 'proofs': {name: fp(directory / name) for name in
                                 ('run.json', 'result.json', 'solve.log', 'launch-evidence.json', 'options.txt')}}
        receipt['independent_audit'] = fp(audit_path)
        for record in plan['input_fingerprints']: pinned(record)
        pinned(submission_fp)
        require(same(fp(os.environ['CCS_ALLOC_FILE']), receipt['allocation']['snapshot']), 'allocation file changed during capacity execution')
        require(same(fp(args.preparation), prep_fp), 'preparation changed')
        receipt['source_inputs_unchanged'] = True
        receipt['passed'] = True
    except BaseException as error:
        receipt['error'] = type(error).__name__ + ': ' + str(error)
    receipt['leader_memory_after'] = leader_memory()
    receipt['elapsed_seconds'] = time.monotonic() - started
    if request is not None:
        try: receipt['profile_after'] = fp(request['files']['profile']['path'])
        except (OSError, ValueError) as error:
            receipt['passed'] = False; receipt['profile_after_error'] = str(error)
    save(out / 'capacity-execution.json', receipt)
    for number, handler in previous_signals.items(): signal.signal(number, handler)
    return receipt


def finalize(args):
    out = fresh(args.output); out.parent.mkdir(parents=True, exist_ok=True)
    result = {'schema_version': 1, 'kind': 'ns_exo_mesh_capacity_final', 'passed': False, 'capacity_gate_passed': False,
              'scope': 'construction capacity only', 'performance_qualified': False,
              'linear_success': None, 'transient_success': None, 'large_pde_success': None}
    try:
        prep_fp = fp(args.preparation); prep = read(args.preparation); request = validate_plan(prep, prep_fp)
        execution_path = args.preparation.parent / 'execution/capacity-execution.json'
        execution = read(execution_path)
        native_fp = pinned({'path': str(args.native_terminal.resolve()), 'sha256': args.native_terminal_sha256,
                            'bytes': args.native_terminal.stat().st_size})
        native = native_row(read(native_fp['path']))
        result.update(preparation=prep_fp, execution=fp(execution_path), native_terminal=native_fp, native_status=native.get('state'))
        require(execution.get('kind') == 'ns_exo_mesh_capacity_execution' and same(execution.get('preparation'), prep_fp),
                'original execution/preparation differs')
        if execution.get('passed') is not True:
            result['execution_error'] = execution.get('error')
            result['command_logs'] = [pinned(row['log']) for row in execution.get('commands', [])]
        require(execution.get('passed') is True and str(native.get('jobId')) == str(execution['native_job_id']) and
                native.get('state') == 'SUCCEEDED' and native.get('exitCode') == native.get('jobExitCode') == 0 and
                native.get('exclusive') is True, 'original execution/native terminal not successful')
        require(execution.get('source_inputs_unchanged') is True, 'original source closure differs')
        submission_fp = pinned(execution['submission'])
        require(same(pinned(execution['submission_snapshot']), submission_fp), 'submitted receipt snapshot differs')
        allocation_fp = pinned(execution['allocation']['snapshot'])
        require(same(allocation_fp, execution['allocation']['observed_source']), 'allocation snapshot differs from observed original')
        own_submission(read(submission_fp['path']), request, prep_fp, prep['controller'], str(execution['native_job_id']))
        require(all(row.get('passed') is True and row.get('owned_cleanup', {}).get('passed') is True
                    for row in execution.get('commands', [])) and len(execution.get('commands', [])) == 3,
                'hardware/main/auditor execution/owned-cleanup incomplete')
        for row in execution['commands']:
            pinned(row['log'])
        for group in (execution['public_run']['proofs'], execution['probe_proof']):
            for proof in group.values(): pinned(proof)
        pinned(execution['independent_audit'])
        owner, _ = load_hardware(request['hardware_sdk'], request)
        hroot = execution_path.parent / 'hardware-probe'
        if rc_policy.select(request) is not None:
            replay = execution.get('hardware_validation', {})
            require(replay.get('passed') is True and replay.get('owned_cleanup', {}).get('passed') is True and
                    replay.get('command') == replay_command(request, hroot), 'original isolated SDK002 replay missing or differs')
            pinned(replay['log'])
        (probe, config, plaunch, raw_proofs), replay = replay_for_request(
            hroot, request, owner, out.with_name(out.stem + '-hardware-validation.json'))
        if replay is not None: result['hardware_validation'] = replay
        require(raw_proofs == execution['hardware_raw_artifacts'], 'hardware artifact closure changed')
        directory = Path(prep['public_directory'])
        meta, public_result, main_launch = (read(directory / name) for name in ('run.json', 'result.json', 'launch-evidence.json'))
        link = hardware_main_link(probe, config, plaunch, main_launch, request['ranks'], request['nodes'])
        metrics = capacity_metrics(meta, public_result, read(execution['independent_audit']['path']), prep['expected_fine_cells'], request)
        require(link == execution['hardware_main_link'] and metrics == execution['actual_capacity'], 'execution derived results differ from actual raw proofs')
        groups = native.get('resGroups', [])
        require(len(groups) == 1 and groups[0].get('replica') == request['ranks'] and
                int(groups[0].get('nnodes', 0)) == request['nodes'] and groups[0].get('ntasksPerNode') == 128 and
                groups[0].get('resReq', {}).get('mem') == groups[0].get('resAlloc', {}).get('mem') == 3072 and
                groups[0].get('affinityRequest') == ['core[count=1]'],
                'actual native resource shape differs')
        core_source = terminal_core_request(native, groups[0], read(submission_fp['path']))
        hosts = {row['execNode'].split('.')[0] for row in groups[0].get('nodeResUsages', [])}
        shape = allocation_shape(Path(allocation_fp['path']).read_text(), request['ranks'], request['nodes'])
        require(hosts == {host.split('.')[0] for host in execution['hardware_main_link']['hosts']} == set(shape) and
                shape == execution.get('allocation_host_shape'), 'native/allocation/main host sets differ')
        result.update(passed=True, capacity_gate_passed=True, actual_capacity=metrics,
                      hardware_main_link=link, native_resources=groups,
                      terminal_core_request_evidence_source=core_source,
                      kernel_cpuset=probe['kernel_cpuset'], source_inputs_unchanged=True,
                      scope_limitations=['No PC, matrix, linear or TS phase was executed.',
                                         'Kernel mask status is unchanged from the probe, including unknown_unreadable.',
                                         'Native SUCCEEDED/exclusive resource facts do not constitute this controller\'s performance qualification.'])
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        result['error'] = type(error).__name__ + ': ' + str(error)
    save(out, result)
    return result


def template(ranks, project, policy_id=None):
    project = str(Path(project).absolute())
    def descriptor(path, sha=None, size=None):
        return {'path': path, 'sha256': sha, 'bytes': size}
    native = project + '/runs/ddconf-stabilized-consumer/native-consumer-004/'
    data = {'schema_version': 1, 'kind': 'ns_exo_mesh_capacity_request', 'project': project, 'ranks': ranks, 'nodes': ranks // 128,
            'resources': {'cores_per_rank': 1, 'memory_mib_per_rank': 3072, 'ranks_per_node': 128,
                          'exclusive': True, 'ucx_tls': 'tcp,sm,self'}, 'deadlines': deadlines(ranks), 'cohort': COHORT,
            'hardware_observation': HARDWARE_MODE,
            'python': '/usr/bin/python3.9', 'hardware_sdk': HARDWARE,
            'base_manifest': 'experiments/ddconf/manifest-large-v4.json', 'original_case': 'fine1-red1', 'case': 'fine1-red1-cache',
            'method': 'ras', 'phase': 'mesh', 'role': 'formal', 'experiment': 'E5', 'profile_name': 'controlled',
            'campaign': 'capacity-f623-p%d-UNREVIEWED' % ranks, 'run_id': 'ras-mesh',
            'cache': None, 'node_list': '!cn12062', 'submission_dir': project + '/runs/ddconf/submissions/capacity-p%d-UNREVIEWED' % ranks,
            'files': {'admission': None, 'submit_tool': None, 'auditor': None,
                      'profile': descriptor(PROFILE + '/szcs-neon.sh', PROFILE_SHA, 3602),
                      'profile_review': descriptor(PROFILE + '/loader-review.json', REVIEW_SHA, 8414),
                      'consumer': descriptor(project + '/runs/ddconf-stabilized-consumer/prepare-004/execution/consumer-gate.json', QUAL_SHA['consumer'], 69683),
                      'consumer_native': descriptor(native + 'terminal-djob-detailed-001.json', QUAL_SHA['consumer_native'], 4232),
                      'consumer_profile': descriptor(native + 'bootstrap-profile-closure.json', QUAL_SHA['consumer_profile'], 1716),
                      'six_ts': descriptor(project + '/runs/ddconf-small-ts/stabmetric-validation-001/transient-gate.json', QUAL_SHA['six_ts'], 167421)}}
    pilot_root = project + '/runs/ddconf-runtime-hardware-probe/p4-observe-004/'
    for key, name, size in [('result', 'result.json', 35429), ('config', 'config.json', 10569),
                            ('launch', 'launch/launch-evidence.json', 44401)]:
        data['files']['hardware_pilot_' + key] = descriptor(pilot_root + name, PILOT_SHA[key], size)
    data['files']['hardware_pilot_native'] = descriptor(
        project + '/runs/ddconf/controls/runtime-hardware-p4-004/root-observation-001/native.stdout', PILOT_SHA['native'], 4198)
    if policy_id is not None:
        require(policy_id == rc_policy.POLICY_ID, 'unknown capacity template policy')
        data = rc_policy.template_selector(data)
    return {'schema_version': 1, 'kind': 'ns_exo_mesh_capacity_static_template', 'ready_to_review': False,
            'executable': False, 'scheduler_submitted': False, 'actual_admission_available': False,
            'missing': ['actual same-P admission/cache', 'reviewed submit-tool/auditor fingerprints', 'fresh reviewed campaign/submission IDs'],
            'request_template': data, 'linear_success': None, 'transient_success': None, 'large_pde_success': None}


def main():
    parser = argparse.ArgumentParser(description=__doc__); sub = parser.add_subparsers(dest='action', required=True)
    p = sub.add_parser('template'); p.add_argument('--ranks', type=int, choices=(128, 256), required=True); p.add_argument('--project', default=APP)
    p.add_argument('--policy-id', choices=(rc_policy.POLICY_ID,))
    p = sub.add_parser('prepare'); p.add_argument('--request', type=Path, required=True); p.add_argument('--output', type=Path, required=True)
    p = sub.add_parser('run'); p.add_argument('--preparation', type=Path, required=True); p.add_argument('--preparation-sha256', required=True)
    p = sub.add_parser('finalize'); p.add_argument('--preparation', type=Path, required=True); p.add_argument('--native-terminal', type=Path, required=True)
    p.add_argument('--native-terminal-sha256', required=True); p.add_argument('--output', type=Path, required=True)
    p = sub.add_parser('_replay-probe', help=argparse.SUPPRESS)
    p.add_argument('--hardware-sdk', type=Path, required=True); p.add_argument('--directory', type=Path, required=True)
    p.add_argument('--ranks', type=int, required=True); p.add_argument('--nodes', type=int, required=True)
    args = parser.parse_args()
    if args.action == 'template':
        value = template(args.ranks, args.project, args.policy_id); print(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False)); return 0
    value = {'prepare': prepare, 'run': run, 'finalize': finalize, '_replay-probe': replay_worker}[args.action](args)
    print(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False)); return 0 if value['passed'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
