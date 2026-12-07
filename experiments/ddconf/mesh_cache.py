#!/usr/bin/env python3
"""Build/convert/probe/admit a PETSc topology cache, without submitting jobs."""
import argparse
import collections
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import shlex
import subprocess
import sys
import time

import run as entry
import mesh_crypto

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(__file__).with_suffix('.cxx')
NAME = 'ns_exo_topology'
VERSION = '3.0.0'


def read(path):
    return json.loads(Path(path).read_text())


def save(path, value):
    with Path(path).open('x', encoding='utf-8') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')


def fingerprint(path):
    path = Path(path).resolve(strict=True)
    return {'path': str(path), 'sha256': entry.digest(path), 'bytes': path.stat().st_size}


def same(a, b):
    return a.get('sha256') == b.get('sha256') and a.get('bytes') == b.get('bytes')


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def signature(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def build(args):
    directory = args.output.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    state = entry.git_state(ROOT)
    if not state['clean'] and not args.allow_dirty:
        raise ValueError('Commit source first or explicitly select --allow-dirty for a development build')
    prefix = Path(os.environ['PETSC_DIR']) / os.environ.get('PETSC_ARCH', '')
    variables = prefix / 'lib/petsc/conf/variables'
    if not variables.is_file():
        raise ValueError('Selected PETSc configuration variables are missing')
    target = directory / 'mesh_cache'
    source_paths = [SOURCE, Path(__file__), SOURCE.parent/'mesh_stream_format.hxx', SOURCE.parent/'mesh_stream_sha256.hxx',
                    SOURCE.parent/'mesh_cache_exodus_indexed.hxx', SOURCE.parent/'mesh_crypto.py', ROOT / 'experiments/ddconf/run.py']
    sources = [fingerprint(p) for p in source_paths]
    makefile = directory / 'build.mk'
    defines, crypto_libraries = mesh_crypto.flags(args.sha256_backend)
    dependency_file = directory / 'headers.d'
    makefile.write_text('include ' + str(variables) + '\nall:\n\t$(CXXLINKER) -std=c++17 -O2 ' + shlex.join(defines) +
                        ' -MD -MF ' + shlex.quote(str(dependency_file)) + ' $(PETSC_CC_INCLUDES) ' + shlex.quote(str(SOURCE)) +
                        ' -o ' + shlex.quote(str(target)) + ' $(PETSC_LIB) ' + shlex.join(crypto_libraries) + '\n')
    command = ['make', '-f', str(makefile), 'all']
    started = time.monotonic()
    code, error = entry.execute(command, ROOT, os.environ.copy(), directory / 'build.log', args.timeout)
    dependencies = entry.dependency_evidence(target, ROOT) if target.is_file() else {}
    critical = ['petscconf', 'petscvariables', 'libpetsc', 'actual_libpetsc']
    passed = code == 0 and not error and all(entry.valid_fingerprint(dependencies.get(k)) for k in critical)
    passed = passed and dependencies.get('actual_libpetsc', {}).get('sha256') == dependencies.get('libpetsc', {}).get('sha256')
    passed = passed and sources == [fingerprint(p) for p in source_paths]
    crypto, crypto_headers, crypto_error = None, [], None
    if target.is_file():
        try:
            crypto = mesh_crypto.binary_identity(target, args.sha256_backend)
            if args.sha256_backend == 'openssl-evp':
                crypto_headers = mesh_crypto.dependency_header_fingerprints(dependency_file.read_text())
        except (OSError, ValueError) as exc:
            crypto_error = str(exc)
    passed = passed and crypto is not None and crypto_error is None
    receipt = {'schema_version': 1, 'kind': 'ns_exo_mesh_cache_build', 'passed': passed, 'source': state, 'source_files': sources,
               'binary': fingerprint(target) if target.is_file() else None, 'dependencies': dependencies,
               'reader_backends': ['native', 'indexed', 'petsc_hdf5'], 'default_exodus_reader': 'native',
               'stream_optimizations': ['builtin_key_reuse'],
               'sha256_backend': args.sha256_backend, 'crypto': crypto, 'openssl_headers': crypto_headers, 'crypto_error': crypto_error,
               'command': command, 'exit_code': code, 'error': error, 'wall_seconds': time.monotonic()-started,
               'scope': 'Separate cache utility; ns_fem and its build receipt are not modified.'}
    save(directory / 'build.json', receipt)
    return receipt


def driver_identity(driver):
    driver = driver.resolve(strict=True)
    receipt_path = driver.parent / 'build.json'
    receipt = read(receipt_path)
    if receipt.get('kind') != 'ns_exo_mesh_cache_build' or receipt.get('passed') is not True or not same(fingerprint(driver), receipt['binary']):
        raise ValueError('Invalid cache-driver build receipt')
    if receipt.get('sha256_backend') not in mesh_crypto.BACKENDS or not receipt.get('crypto'):
        raise ValueError('This driver lacks the new explicit SHA backend build identity; use its original immutable wrapper or rebuild')
    mesh_crypto.verify_build_identity(receipt['crypto'])
    for item in receipt.get('openssl_headers', []):
        if not same(fingerprint(item['path']), item):
            raise ValueError('Built OpenSSL header changed: ' + item['path'])
    for item in receipt['source_files']:
        if not same(fingerprint(item['path']), item):
            raise ValueError('Cache utility source changed after build: ' + item['path'])
    for key in ['petscconf', 'petscvariables', 'libpetsc', 'actual_libpetsc']:
        item = receipt['dependencies'][key]
        if not same(fingerprint(item['path']), item):
            raise ValueError('Built PETSc dependency changed: ' + key)
    return receipt, fingerprint(receipt_path)


def invoke(args, directory, mode, input_file, format_name, temporary=None):
    build_receipt, build_file = driver_identity(args.driver)
    run_dir = directory / 'launch'
    run_dir.mkdir()
    command = ['bash', str(ROOT / 'experiments/ddconf/platforms/launch.sh'), args.platform, str(args.ranks), str(args.driver.resolve()),
               '-skip_petscrc', '-cache_mode', mode, '-cache_input', str(input_file), '-cache_format', format_name,
               '-cache_sha256_backend', build_receipt['sha256_backend']]
    reader_backend = getattr(args, 'exodus_reader', 'native') if format_name == 'exodus' else 'petsc_hdf5'
    if reader_backend == 'indexed' and 'indexed' not in build_receipt.get('reader_backends', []):
        raise ValueError('Build receipt does not declare the requested indexed backend')
    if format_name == 'exodus':
        command += ['-cache_exodus_reader', reader_backend, '-cache_indexed_max_work_bytes', str(args.indexed_max_work_bytes),
                    '-cache_indexed_chunk_entries', str(args.indexed_chunk_entries)]
    if temporary is not None:
        command += ['-cache_output', str(temporary)]
    if mode == 'probe':
        command += ['-cache_probe_max_cells', str(args.max_cells)]
    if args.stream:
        if args.stream_builtin_key_reuse and 'builtin_key_reuse' not in build_receipt.get('stream_optimizations', []):
            raise ValueError('Build receipt does not declare the requested stream optimization')
        scratch = args.scratch.resolve()
        scratch.mkdir(parents=True, exist_ok=False)
        for rank in range(args.ranks):
            (scratch / ('rank-%06d' % rank)).mkdir()
        command += ['-cache_stream', 'true', '-cache_stream_dir', str(scratch), '-cache_stream_max_bytes', str(args.stream_max_bytes),
                    '-cache_stream_builtin_key_reuse', 'true' if args.stream_builtin_key_reuse else 'false',
                    '-cache_stream_total_max_bytes', str(args.stream_total_max_bytes),
                    '-cache_stream_buffer_bytes', str(args.stream_buffer_bytes), '-cache_stream_label_index_bytes', str(args.stream_label_index_bytes),
                    '-cache_stream_progress_seconds', str(args.stream_progress_seconds)]
    env = os.environ.copy()
    env['DDCONF_RUN_DIR'] = str(run_dir)
    save(directory / 'command.json', command)
    started = time.monotonic()
    code, error = entry.execute(command, ROOT, env, directory / 'process.log', args.timeout)
    evidence = read(run_dir / 'launch-evidence.json') if (run_dir / 'launch-evidence.json').is_file() else {}
    actual = evidence.get('dependency', {}).get('actual_libpetsc', {})
    expected = build_receipt['dependencies']['actual_libpetsc']
    dependency_match = all(evidence.get('dependency', {}).get(key, {}).get('sha256') == build_receipt['dependencies'][key]['sha256'] for key in ['petscconf', 'petscvariables', 'libpetsc', 'actual_libpetsc'])
    driver_reports = [read(p) for p in sorted(run_dir.glob('mesh-cache-driver-rank-*.json'))]
    crypto_error = None
    try:
        mesh_crypto.validate_reports(build_receipt['crypto'], driver_reports)
    except (OSError, ValueError) as exc:
        crypto_error = str(exc)
    passed = (code == 0 and not error and evidence.get('passed') is True and evidence.get('actual_ranks') == args.ranks and
              actual.get('exists') is True and actual.get('source') == 'ldd' and actual.get('sha256') == expected.get('sha256') and dependency_match and
              len(driver_reports) == args.ranks and sorted(x['rank'] for x in driver_reports) == list(range(args.ranks)) and
              all(x.get('passed') is True and x['dm_name'] == NAME and x['storage_version'] == VERSION and x['distribution_name'] is None and x['fully_interpolated'] and x.get('reader_backend')==reader_backend and x.get('stream_builtin_key_reuse') is args.stream_builtin_key_reuse for x in driver_reports))
    passed = passed and crypto_error is None
    return {'passed': passed, 'exit_code': code, 'error': error, 'crypto_error': crypto_error, 'wall_seconds': time.monotonic()-started,
            'command': fingerprint(directory / 'command.json'), 'process_log': fingerprint(directory / 'process.log'),
            'launch_evidence': fingerprint(run_dir / 'launch-evidence.json') if evidence else None,
            'reader_backend': reader_backend,
            'stream_builtin_key_reuse': args.stream_builtin_key_reuse,
            'producer': {'source_commit': build_receipt['source']['commit'], 'probe_binary_sha256': build_receipt['binary']['sha256'],
                         'sha256_backend': build_receipt['sha256_backend'],
                         'sha256_provider_version': build_receipt['crypto']['provider_version'],
                         'actual_libcrypto': driver_reports[0].get('actual_libcrypto') if driver_reports else None,
                         'actual_libpetsc': actual, 'build_receipt': build_file}, 'driver_reports': driver_reports}


def collect_stream(args, directory, input_before, input_after, execution, format_name, filename):
    """Hash small metadata only. A's independent external merge reads/hashes every payload byte."""
    errors, manifests, raw_fingerprints, registry = [], [], [], None
    for rank in range(args.ranks):
        rank_dir = args.scratch.resolve() / ('rank-%06d' % rank)
        path = rank_dir / 'manifest.json'
        try:
            manifest = read(path)
            if (manifest.get('schema_version') != 1 or manifest.get('kind') != 'ns_exo_mesh_stream_rank' or
                    manifest.get('contract') != 'ddconf-mesh-stream-v1' or manifest.get('passed') is not True or
                    manifest.get('rank') != rank or manifest.get('ranks') != args.ranks or manifest.get('format') != format_name or
                    manifest.get('dm_name') != NAME or manifest.get('storage_version') != VERSION or manifest.get('distribution_name') is not None):
                raise ValueError('Rank stream manifest identity mismatch')
            if manifest.get('stream_builtin_key_reuse') is not args.stream_builtin_key_reuse:
                raise ValueError('Rank stream optimization identity mismatch')
            if args.stream_builtin_key_reuse:
                proof=manifest.get('builtin_key_reuse',{})
                owned=manifest.get('streams',{}).get('E',{}).get('records')
                if (proof.get('enabled') is not True or proof.get('verified_owned_points')!=owned or
                        proof.get('depth_actual_owned_memberships')!=owned or proof.get('celltype_actual_owned_memberships')!=owned or
                        proof.get('reused_physical_keys')!=2*owned):
                    raise ValueError('Actual builtin coverage/membership proof is incomplete')
            required = ['owned_filter_applied','fully_interpolated','simplicial_cones_verified','finite_coordinates','positive_cell_geometry']
            if not all(manifest.get('checks', {}).get(key) is True for key in required):
                raise ValueError('A required rank stream check failed')
            raw_registry = manifest['registry']
            if Path(raw_registry['path']).resolve() != rank_dir/'registry.json' or not same(fingerprint(raw_registry['path']), raw_registry):
                raise ValueError('Registry fingerprint/path mismatch')
            current_registry = read(raw_registry['path'])
            if registry is not None and current_registry != registry:
                raise ValueError('Full registry differs between ranks')
            registry = current_registry
            labels = current_registry['labels']
            if ([row['name'] for row in labels] != sorted({row['name'] for row in labels}, key=lambda s:s.encode('utf-8')) or
                    any(row['output'] is not True for row in labels)):
                raise ValueError('Registry order, uniqueness or output policy mismatch')
            total = 0
            for key, width in [('E',104),('I',128),('L',120)]:
                item = manifest['streams'][key]
                stream_path = Path(item['path']).resolve()
                if (stream_path != rank_dir/(key+'.bin') or item.get('record_bytes') != width or item.get('records',-1) < 0 or
                        item['bytes'] != item['records']*width or stream_path.stat().st_size != item['bytes'] or
                        len(item.get('sha256','')) != 64 or any(c not in '0123456789abcdef' for c in item['sha256'])):
                    raise ValueError('Stream size, width, hash format or path mismatch')
                total += item['bytes']
            if total > args.stream_max_bytes or manifest['geometry']['owned_tets_checked']*4 != manifest['streams']['I']['records']:
                raise ValueError('Output cap or owned-cell incidence count mismatch')
            manifests.append(manifest)
            raw_fingerprints.append(fingerprint(path))
        except (OSError,ValueError,KeyError,TypeError) as exc:
            errors.append({'rank':rank,'error':str(exc),'directory':str(rank_dir)})
    total_payload = sum(sum(s['bytes']for s in m['streams'].values())for m in manifests)
    if total_payload>args.stream_total_max_bytes or any(m['limits'].get('preflight_global_bytes')!=total_payload or m['limits'].get('binary_global_cap_bytes')!=args.stream_total_max_bytes for m in manifests):
        errors.append({'error':'Global output budget or exact preflight byte total mismatch'})
    group = {'schema_version':1,'kind':'ns_exo_mesh_stream','contract':'ddconf-mesh-stream-v1',
             'passed':execution['passed'] and not errors and len(manifests)==args.ranks and same(input_before,input_after),
             'phase':'prewrite' if filename=='prewrite-stream.json' else 'reader',
             'format':format_name,'ranks':args.ranks,'dm_name':NAME,'storage_version':VERSION,'distribution_name':None,
             'reader_backend':execution['reader_backend'],
             'stream_builtin_key_reuse':execution['stream_builtin_key_reuse'],
             'input':input_before,'input_after':input_after,'execution':execution,'producer':execution['producer'],'rank_manifests':raw_fingerprints,
             'registry':registry,'errors':errors,
             'limits':{'binary_max_bytes_per_rank':args.stream_max_bytes,'aggregate_binary_max_bytes':args.stream_total_max_bytes,
                       'sum_individual_rank_caps':args.stream_max_bytes*args.ranks,
                       'buffer_bytes_per_file':args.stream_buffer_bytes,'explicit_buffers_and_owner_copy_bound_bytes':4*args.stream_buffer_bytes,
                       'label_index_cap_bytes':args.stream_label_index_bytes,'scope':'Bounds additional stream buffers/ownership copy and individual PETSc label index materializations, not the pre-existing DMPlex memory.'},
             'progress_seconds':args.stream_progress_seconds,
             'summary':{'payload_bytes':total_payload,
                        'owned_tets_checked':sum(m['geometry']['owned_tets_checked']for m in manifests),
                        'max_rank_hwm_bytes':max((m['rank_hwm_bytes']for m in manifests),default=None)},
             'mesh_loading':{'repartition_after_load':False,'added_overlap':0,'distribution':'direct HDF5 layer load' if format_name=='hdf5'else'one-rank Exodus full interpolation',
                             'reader_backend':execution['reader_backend'],
                             'scope':'This is the observed cache-reader configuration; it is not asserted equal to the solver partition/overlap.'},
             'payload_hash_policy':'SHA256 computed on bytes written by pinned C++ producer. Wrapper hashes metadata and checks payload sizes; independent sorter must read, rehash and exhaustively compare complete records.',
             'limitations':['Production stream only, not an admission or a large-cache acceleration result.','No full geometry map/JSON or gathered rank payload is constructed by this wrapper.']}
    save(directory/filename,group)
    return group, fingerprint(directory/filename)


def generate(args):
    if args.ranks != 1:
        raise ValueError('Generation currently requires exactly one MPI rank')
    directory = args.output.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    started = time.monotonic()
    source = fingerprint(args.source)
    temporary = directory / 'topology.unpublished.h5'
    execution = invoke(args, directory, 'write', Path(source['path']), 'exodus', temporary)
    source_after = fingerprint(args.source)
    prewrite = None
    if args.stream:
        stream, prewrite = collect_stream(args,directory,source,source_after,execution,'exodus','prewrite-stream.json')
        execution['passed'] = execution['passed'] and stream['passed']
    cache = None
    passed = execution['passed'] and same(source, source_after) and temporary.is_file()
    if passed:
        target = directory / 'topology.h5'
        # Same-directory hard link is atomic and fails if the destination exists.
        os.link(temporary, target)
        temporary.unlink()
        cache = fingerprint(target)
    receipt = {'schema_version': 1, 'kind': 'ns_exo_mesh_cache_generation', 'passed': passed,
               'scope': 'Conversion only; requires independent source and 1/2/4-rank read probes before admission.',
               'dm_name': NAME, 'storage_version': VERSION, 'distribution_name': None,
               'reader_backend': execution['reader_backend'],
               'stream_builtin_key_reuse': execution['stream_builtin_key_reuse'],
               'source_exodus': source, 'source_exodus_after': source_after, 'cache': cache,
               'checks': {'source_unchanged': same(source, source_after)}, 'execution': execution,
               'wall_seconds_including_source_rehash_and_cache_hash': time.monotonic()-started,
               'limitations': ['BC nodal fields are not moved into the cache; original Exodus remains required.', 'No application acceleration or PDE correctness is inferred.']}
    if args.stream:
        receipt['prewrite_stream'] = prewrite
        receipt['single_exodus_load_for_prewrite_and_hdf5_write'] = True
    save(directory / 'generation.json', receipt)
    return receipt


def physical_probe(files, ranks):
    reports = [read(p) for p in files]
    if sorted(x['rank'] for x in reports) != list(range(ranks)) or any(x['ranks'] != ranks for x in reports):
        raise ValueError('Missing or duplicate rank probe records')
    points = [x for report in reports for x in report['points']]
    encoded = [canonical(x) for x in points]
    if len(encoded) != len(set(encoded)):
        raise ValueError('Physically coincident distinct owned entities are ambiguous; not admitted by this probe')
    entities = sorted(encoded)
    vertices = sorted(tuple(p[1][0]) for p in points if p[0] == 0)
    tets = sorted(tuple(tuple(v) for v in p[1]) for p in points if p[0] == 3)
    labels, defaults = collections.defaultdict(set), {}
    for report in reports:
        for label in report['labels']:
            name = label['name']
            if name in defaults and defaults[name] != label['default_value']:
                raise ValueError('Inconsistent label default: ' + name)
            defaults[name] = label['default_value']
            labels[name].update(canonical(x) for x in label['entries'])
    normalized_labels = {name: {'default_value': defaults[name], 'entries': sorted(labels[name])} for name in sorted(defaults)}
    faces = collections.defaultdict(list)
    for tet in tets:
        for omit in range(4):
            face = tuple(v for i, v in enumerate(tet) if i != omit)
            faces[face].append(tet[omit])
    if not faces or any(len(v) not in [1, 2] for v in faces.values()):
        raise ValueError('Nonmanifold or empty tetrahedral complex')
    boundary = {face: owners[0] for face, owners in faces.items() if len(owners) == 1}
    face_sets = {}
    for encoded_entry in normalized_labels.get('Face Sets', {}).get('entries', []):
        value, entity = json.loads(encoded_entry)
        depth, coordinates = entity
        key = tuple(tuple(v) for v in coordinates)
        if depth == 2:
            if key in face_sets and face_sets[key] != value:
                raise ValueError('Conflicting Face Sets on one face')
            face_sets[key] = value
    geometry, by_set = [], collections.defaultdict(lambda: {'faces': 0, 'area': 0., 'area_normal': [0., 0., 0.]})
    for face, opposite in sorted(boundary.items()):
        a, b, c = face
        ab, ac = [[q[i]-a[i] for i in range(3)] for q in [b, c]]
        normal = [ab[1]*ac[2]-ab[2]*ac[1], ab[2]*ac[0]-ab[0]*ac[2], ab[0]*ac[1]-ab[1]*ac[0]]
        length = math.sqrt(sum(x*x for x in normal))
        if length <= 0:
            raise ValueError('Degenerate boundary face')
        sign = -1 if sum(normal[i]*(opposite[i]-a[i]) for i in range(3)) > 0 else 1
        normal = [sign*x/length for x in normal]
        value = face_sets.get(face)
        geometry.append([face, value, length/2, normal])
        item = by_set[str(value)]
        item['faces'] += 1
        item['area'] += length/2
        for i in range(3):
            item['area_normal'][i] += normal[i]*length/2
    fingerprints = {'vertices': signature(vertices), 'tetrahedra': signature(tets), 'all_entities': signature(entities),
                    'all_named_labels': signature(normalized_labels), 'boundary_faces_labels_area_normals': signature(geometry)}
    return {'sha256': signature(fingerprints), 'fingerprints': fingerprints,
            'counts': {'vertices': len(vertices), 'tetrahedra': len(tets), 'entities_by_depth': dict(collections.Counter(p[0] for p in points)), 'boundary_faces': len(boundary)},
            'labels': {name: {'default_value': defaults[name], 'labeled_owned_points': len(labels[name])} for name in sorted(defaults)},
            'face_sets': dict(by_set), 'face_sets_cover_boundary_once': set(face_sets) == set(boundary),
            'normalization': 'Owned entities identified by depth and sorted physical float64 vertex coordinates, no rounding or local IDs; coincident distinct entities rejected.'}


def probe(args):
    directory = args.output.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    source = fingerprint(args.input)
    execution = invoke(args, directory, 'probe', Path(source['path']), args.format)
    if args.stream:
        group, _ = collect_stream(args,directory,source,fingerprint(args.input),execution,args.format,'stream.json')
        return group
    physical, error = None, None
    files = sorted((directory / 'launch').glob('mesh-probe-rank-*.json'))
    if execution['passed']:
        try:
            physical = physical_probe(files, args.ranks)
        except (ValueError, KeyError) as exc:
            error = str(exc)
    after = fingerprint(args.input)
    receipt = {'schema_version': 1, 'kind': 'ns_exo_mesh_cache_probe',
               'passed': execution['passed'] and physical is not None and physical['face_sets_cover_boundary_once'] and same(source, after),
               'format': args.format, 'ranks': args.ranks, 'input': source, 'input_after': after,
               'dm_name': NAME, 'storage_version': VERSION, 'distribution_name': None,
               'execution': execution, 'physical': physical, 'error': error, 'rank_receipts': [fingerprint(p) for p in files]}
    save(directory / 'probe.json', receipt)
    return receipt


def admit(args):
    generation = read(args.generation)
    reference = read(args.source_probe)
    readers = [read(p) for p in args.read_probes]
    if generation.get('kind') != 'ns_exo_mesh_cache_generation' or reference.get('kind') != 'ns_exo_mesh_cache_probe' or any(x.get('kind') != 'ns_exo_mesh_cache_probe' for x in readers) or any(x.get('schema_version') != 1 for x in [generation, reference]+readers):
        raise ValueError('Generation and independent source/read probe kinds are required')
    source, cache = generation['source_exodus'], generation['cache']
    all_probes = [reference] + readers
    expected_ranks = sorted(x['ranks'] for x in readers) == [1, 2, 4]
    producer = reference['execution']['producer']
    checks = {'source_unchanged': same(source, fingerprint(source['path'])) and same(source, reference['input']) and same(source, reference['input_after']),
              'cache_unchanged': cache is not None and same(cache, fingerprint(cache['path'])) and all(same(cache, x['input']) and same(cache, x['input_after']) for x in readers),
              'physical_topology_coordinates_labels_equal': reference.get('physical') is not None and all(x.get('physical') == reference['physical'] for x in readers),
              'expected_reader_ranks_complete': expected_ranks and reference['ranks'] == 1 and reference['format'] == 'exodus' and all(x['format'] == 'hdf5' for x in readers)}
    contract = all(x.get('passed') is True and x['dm_name'] == NAME and x['storage_version'] == VERSION and x['distribution_name'] is None for x in [generation]+all_probes)
    same_producer = all(all(x['execution']['producer'][key] == producer[key] for key in ['source_commit', 'probe_binary_sha256', 'build_receipt']) and x['execution']['producer']['actual_libpetsc']['sha256'] == producer['actual_libpetsc']['sha256'] for x in [generation]+all_probes)
    for item in [generation]+all_probes:
        execution = item['execution']
        for key in ['launch_evidence', 'process_log', 'command']:
            if not same(fingerprint(execution[key]['path']), execution[key]):
                raise ValueError('Execution proof changed: ' + key)
        launch = read(execution['launch_evidence']['path'])
        if execution['passed'] is not True or launch.get('passed') is not True or launch.get('actual_ranks') != item.get('ranks', 1):
            raise ValueError('Execution proof did not pass the requested MPI rank count')
        for raw in item.get('rank_receipts', []):
            if not same(fingerprint(raw['path']), raw):
                raise ValueError('Rank physical probe changed after collection')
    checks['producer_and_runtime_match'] = same_producer
    receipt = {'schema_version': 1, 'kind': 'ns_exo_mesh_cache_admission', 'passed': contract and all(checks.values()),
               'scope': 'topology_coordinates_labels_equivalence', 'dm_name': NAME, 'storage_version': VERSION, 'distribution_name': None,
               'source_exodus': source, 'cache': cache, 'checks': checks, 'producer': producer,
               'verification': {'reader_ranks': sorted(x['ranks'] for x in readers), 'generation_receipt': fingerprint(args.generation),
                                'probe_receipts': [{**fingerprint(p), 'ranks': x['ranks'], 'format': x['format'], 'passed': x['passed']} for p, x in zip([args.source_probe]+args.read_probes, all_probes)],
                                'physical': reference.get('physical')},
               'limitations': ['Small TET4 physical-equivalence gate, not a measured large-cache speedup or ns_fem PDE gate.',
                               'Original Exodus remains the BC source and its replicated nodal payload/read cost is retained.']}
    save(args.output, receipt)
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    b = commands.add_parser('build')
    b.add_argument('--output', type=Path, required=True)
    b.add_argument('--allow-dirty', action='store_true')
    b.add_argument('--timeout', type=int, default=180)
    b.add_argument('--sha256-backend', choices=mesh_crypto.BACKENDS, default='portable', help='Explicit compile-time SHA implementation; portable remains default')
    for name in ['generate', 'probe']:
        p = commands.add_parser(name)
        p.add_argument('--driver', type=Path, required=True)
        p.add_argument('--output', type=Path, required=True)
        p.add_argument('--platform', choices=['local', 'szcs', 'dawn'], default='szcs')
        p.add_argument('--ranks', type=int, default=1)
        p.add_argument('--timeout', type=int, default=180)
        p.add_argument('--stream', action='store_true', help='Optional complete binary streaming path; old JSON mode is unchanged')
        p.add_argument('--scratch', type=Path, help='Fresh absolute scratch directory, never overwritten')
        p.add_argument('--stream-max-bytes', type=int, help='Required positive binary output cap per MPI rank')
        p.add_argument('--stream-total-max-bytes', type=int, help='Global binary output cap; default is ranks times the per-rank cap')
        p.add_argument('--stream-buffer-bytes', type=int, default=8*1024*1024)
        p.add_argument('--stream-label-index-bytes', type=int, default=512*1024*1024)
        p.add_argument('--stream-progress-seconds', type=float, default=30)
        p.add_argument('--stream-builtin-key-reuse', action='store_true', help='Optional proved actual builtin-L emission using existing E keys; default is baseline')
        p.add_argument('--exodus-reader', choices=['native','indexed'], default='native', help='Explicit Exodus backend; no fallback. HDF5 readers always use PETSc.')
        p.add_argument('--indexed-max-work-bytes', type=int, default=1024*1024*1024, help='Indexed reader working-array bound, excludes PETSc DM storage')
        p.add_argument('--indexed-chunk-entries', type=int, default=65536)
        if name == 'generate':
            p.add_argument('--source', type=Path, required=True)
        else:
            p.add_argument('--input', type=Path, required=True)
            p.add_argument('--format', choices=['exodus', 'hdf5'], required=True)
            p.add_argument('--max-cells', type=int, default=20000)
    a = commands.add_parser('admit')
    a.add_argument('--generation', type=Path, required=True)
    a.add_argument('--source-probe', type=Path, required=True)
    a.add_argument('--read-probes', type=Path, nargs='+', required=True)
    a.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if getattr(args, 'timeout', 1) <= 0 or getattr(args, 'ranks', 1) <= 0:
            raise ValueError('Timeout and rank count must be positive')
        if getattr(args,'action',None) in ['generate','probe']:
            if args.stream_builtin_key_reuse and not args.stream:
                raise ValueError('--stream-builtin-key-reuse requires --stream')
            if not 0 < args.indexed_max_work_bytes <= 2**63-1 or not 4096 <= args.indexed_chunk_entries <= 1048576:
                raise ValueError('Indexed working-array bound must be positive int64; chunk must be 4096..1048576')
            if args.action=='probe' and args.format=='hdf5' and args.exodus_reader!='native':
                raise ValueError('HDF5 reader backend is fixed petsc_hdf5; Exodus backend does not apply')
        if getattr(args,'stream',False):
            if args.action=='probe' and args.format!='hdf5':
                raise ValueError('Stream source evidence comes from generate prewrite; stream probe accepts HDF5 readers only')
            if args.scratch is None or not args.scratch.is_absolute() or args.stream_max_bytes is None or not 0 < args.stream_max_bytes <= 2**63-1:
                raise ValueError('--stream requires --scratch ABSOLUTE_NEW_DIR and --stream-max-bytes POSITIVE_PER_RANK_CAP')
            if args.stream_total_max_bytes is None:
                args.stream_total_max_bytes=args.stream_max_bytes*args.ranks
            if not 0 < args.stream_total_max_bytes <= 2**63-1 or args.stream_max_bytes*args.ranks>2**63-1:
                raise ValueError('Global and summed per-rank stream byte caps must fit a positive int64')
            if not 4096 <= args.stream_buffer_bytes <= 64*1024*1024:
                raise ValueError('Stream buffer must be 4KiB..64MiB per file')
            if not 0 < args.stream_label_index_bytes <= 2**63-1:
                raise ValueError('Label-index byte cap must be positive')
            if not math.isfinite(args.stream_progress_seconds) or not 1 <= args.stream_progress_seconds <= 300:
                raise ValueError('Progress interval must be 1..300 seconds')
        result = {'build': build, 'generate': generate, 'probe': probe, 'admit': admit}[args.action](args)
        print(json.dumps({'action': args.action, 'passed': result['passed'], 'output': str(args.output)}))
        return 0 if result['passed'] else 1
    except (OSError, ValueError, KeyError, entry.Invalid) as exc:
        print('mesh-cache: ' + str(exc), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
