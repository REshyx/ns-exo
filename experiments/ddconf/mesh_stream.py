#!/usr/bin/env python3
"""Independent raw Exodus oracle, bounded sorting and exhaustive cache admission.

No scheduler submission and no source DMPlex reconstruction occur here. Large
records stay in binary files; JSON contains only bounded manifests and results.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import time

import run as entry
import mesh_crypto

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
CONTRACT = 'ddconf-mesh-stream-v1'
POLICY = 'streaming-exhaustive-v1'
WIDTHS = {'E': 104, 'I': 128, 'L': 120}
SOURCES = [HERE / name for name in ['mesh_stream_tool.cxx', 'mesh_stream_format.hxx', 'mesh_stream_sha256.hxx', 'mesh_stream.py', 'mesh_crypto.py', 'run.py']]
GEOMETRY_CHECKS = ['passed', 'face_incidence_1_or_2', 'boundary_covered_once', 'positive_volumes', 'finite_positive_boundary_area']


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, 'Duplicate JSON key: ' + key)
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding='utf-8'), object_pairs_hook=pairs,
                      parse_constant=lambda x: (_ for _ in ()).throw(ValueError('Nonfinite JSON ' + x)))


def save(path, value):
    with Path(path).open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write('\n')


def fp(path):
    path = Path(path).resolve(strict=True)
    return {'path': str(path), 'bytes': path.stat().st_size, 'sha256': entry.digest(path)}


def same(a, b):
    return a.get('sha256') == b.get('sha256') and a.get('bytes') == b.get('bytes')


def stable_library_identity(library):
    """Compare the actual loaded file, preserving timing as provenance only."""
    require(isinstance(library, dict) and library.get('source') == 'ldd' and library.get('exists') is True and
            isinstance(library.get('resolved_path'), str) and library['resolved_path'] and
            type(library.get('bytes')) is int and library['bytes'] > 0 and
            re.fullmatch('[0-9a-f]{64}', str(library.get('sha256', ''))) is not None,
            'Actual library lacks a stable ldd-resolved file identity')
    return {key: library[key] for key in ['resolved_path', 'bytes', 'sha256', 'source']}


def stable_producer_identity(producer):
    require(isinstance(producer, dict) and
            re.fullmatch('[0-9a-f]{40}', str(producer.get('source_commit', ''))) is not None and
            re.fullmatch('[0-9a-f]{64}', str(producer.get('probe_binary_sha256', ''))) is not None,
            'Producer lacks stable source and probe binary identities')
    receipt = producer.get('build_receipt', {})
    require(isinstance(receipt.get('path'), str) and receipt['path'] and
            type(receipt.get('bytes')) is int and receipt['bytes'] > 0 and
            re.fullmatch('[0-9a-f]{64}', str(receipt.get('sha256', ''))) is not None,
            'Producer lacks a stable build receipt identity')
    result = {'source_commit': producer['source_commit'], 'probe_binary_sha256': producer['probe_binary_sha256'],
            'build_receipt': {key: receipt[key] for key in ['path', 'bytes', 'sha256']},
            'actual_libpetsc': stable_library_identity(producer.get('actual_libpetsc', {}))}
    if any(key in producer for key in ['sha256_backend', 'sha256_provider_version', 'actual_libcrypto']):
        backend = producer.get('sha256_backend')
        require(backend in mesh_crypto.BACKENDS and isinstance(producer.get('sha256_provider_version'), str) and
                producer['sha256_provider_version'] and 'actual_libcrypto' in producer, 'Producer has incomplete explicit SHA backend identity')
        result.update(sha256_backend=backend, sha256_provider_version=producer['sha256_provider_version'])
        crypto = producer.get('actual_libcrypto')
        if backend == 'portable':
            require(crypto is None and producer['sha256_provider_version'] == 'portable-header', 'Portable producer cannot claim a loaded EVP provider')
            result['actual_libcrypto'] = None
        else:
            require(isinstance(crypto, dict) and crypto.get('exists') is True and crypto.get('source') in ['ldd', 'dladdr'] and
                    isinstance(crypto.get('resolved_path'), str) and crypto['resolved_path'] and
                    type(crypto.get('bytes')) is int and crypto['bytes'] > 0 and
                    re.fullmatch('[0-9a-f]{64}', str(crypto.get('sha256', ''))) is not None and
                    crypto.get('provider_version') == producer['sha256_provider_version'], 'EVP producer lacks its resolved provider file identity')
            # Build/prelaunch ldd and actual-child dladdr are different observed
            # mechanisms; the runtime proof below separately requires dladdr.
            result['actual_libcrypto'] = {key: crypto[key] for key in ['resolved_path', 'bytes', 'sha256', 'provider_version']}
    return result


def identity(value, rehash=True):
    require(isinstance(value, dict) and isinstance(value.get('path'), str) and value['path'] and
            type(value.get('bytes')) is int and value['bytes'] >= 0 and
            re.fullmatch('[0-9a-f]{64}', str(value.get('sha256', ''))) is not None, 'Invalid file fingerprint')
    path = Path(value['path']).resolve(strict=True)
    require(path.is_file() and path.stat().st_size == value['bytes'], 'File missing/size changed: ' + str(path))
    if rehash:
        require(same(fp(path), value), 'File hash changed: ' + str(path))
    return path


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')


def signature(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def registry(path):
    data = read(path)
    require(data.get('schema_version') == 1 and data.get('contract') == CONTRACT, 'Wrong registry contract')
    labels = data.get('labels')
    require(isinstance(labels, list) and 2 <= len(labels) <= 4096, 'Missing/oversize label registry')
    names = []
    normalized = []
    for row in labels:
        name = row.get('name')
        require(isinstance(name, str) and name and len(name.encode('utf-8')) <= 4096 and
                not any(c in name for c in ['\t', '\n', '\r', '\x00']), 'Unsupported label name')
        require(type(row.get('default_value')) is int and type(row.get('output')) is bool,
                'Label default/output metadata missing')
        require(row['output'] is True, 'The all-label policy requires every registry label output enabled')
        names.append(name)
        normalized.append({key: row[key] for key in ['name', 'default_value', 'output']})
    require(names == sorted(set(names), key=lambda x: x.encode('utf-8')), 'Registry must be unique and UTF8-byte sorted')
    require(all(x in names for x in ['depth', 'celltype', 'Cell Sets', 'Face Sets']), 'Required fully interpolated TET4 labels missing')
    return {'schema_version': 1, 'contract': CONTRACT, 'labels': normalized}


def linked_netcdf(binary):
    process = subprocess.run(['ldd', str(binary)], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = process.stdout
    require(process.returncode == 0 and 'libpetsc' not in output, 'Oracle must link netCDF without PETSc')
    paths = []
    for line in output.splitlines():
        if re.match(r'\s*libnetcdf[^\s]*\s+=>', line):
            match = re.search(r'=>\s+(\S+)', line)
            if match and Path(match.group(1)).is_file():
                paths.append(Path(match.group(1)).resolve())
    require(len(set(paths)) == 1, 'Actual netCDF library is missing or ambiguous')
    return {'ldd': {'argv': ['ldd', str(binary)], 'returncode': process.returncode, 'output': output},
            'actual_libnetcdf': dict(fp(paths[0]), source='ldd'), 'no_petsc_linked': True}


def driver_crypto_report(binary, expected):
    process = subprocess.run([str(binary), '--identity'], text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    require(process.returncode == 0, 'Driver failed its bounded SHA backend identity probe: ' + process.stderr[-1000:])
    report = json.loads(process.stdout)
    require(report.get('kind') == 'ns_exo_mesh_stream_driver_identity', 'Wrong actual driver identity report')
    mesh_crypto.validate_reports(expected, [report])
    if expected['sha256_backend'] == 'openssl-evp':
        require(report['actual_libcrypto']['resolved_path'] == expected['actual_libcrypto']['resolved_path'],
                'Actual loaded crypto path differs from ldd build identity')
    return report


def stable_crypto_identity(value):
    result = {'sha256_backend': value['sha256_backend'], 'provider_version': value['provider_version']}
    if value['sha256_backend'] == 'openssl-evp':
        result['actual_libcrypto'] = {key: value['actual_libcrypto'][key] for key in ['resolved_path', 'bytes', 'sha256', 'provider_version']}
    else:
        result['actual_libcrypto'] = None
    return result


def build(args):
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    state = entry.git_state(ROOT)
    require(state['clean'] or args.allow_dirty, 'Commit source before building; --allow-dirty is only a development build')
    prefix = Path(args.netcdf_prefix or os.environ.get('PETSC_DIR', ''))
    require((prefix / 'include/netcdf.h').is_file(), 'Use --netcdf-prefix or sourced PETSC_DIR with netcdf.h')
    target = output / 'mesh_stream_tool'
    sources = [fp(path) for path in SOURCES]
    compiler = shlex.split(os.environ.get('CXX', 'g++'))
    require(not any(flag in compiler for flag in ['-Ofast', '-ffast-math', '-ffinite-math-only', '-funsafe-math-optimizations', '-fno-signed-zeros']),
            'Fast-math compiler flags are incompatible with canonical finite/signed-zero validation')
    defines, libraries = mesh_crypto.flags(args.sha256_backend)
    dependency_file = output / 'headers.d'
    command = compiler + ['-std=c++17', '-' + args.optimization_level, '-fno-fast-math', '-Wall', '-Wextra',
                          '-MD', '-MF', str(dependency_file)] + defines + [str(HERE / 'mesh_stream_tool.cxx'),
                          '-I' + str(prefix / 'include'), '-L' + str(prefix / 'lib'),
                          '-Wl,-rpath,' + str(prefix / 'lib'), '-lnetcdf'] + libraries + ['-o', str(target)]
    started = time.monotonic()
    code, error = entry.execute(command, ROOT, os.environ.copy(), output / 'build.log', args.timeout)
    dependencies = linked_netcdf(target) if code == 0 and target.is_file() else {}
    crypto, crypto_headers, actual_report, crypto_error = None, [], None, None
    if code == 0 and target.is_file():
        try:
            crypto = mesh_crypto.binary_identity(target, args.sha256_backend)
            actual_report = driver_crypto_report(target, crypto)
            if args.sha256_backend == 'openssl-evp':
                crypto_headers = mesh_crypto.dependency_header_fingerprints(dependency_file.read_text())
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            crypto_error = str(exc)
    compiler_info = subprocess.run(compiler + ['--version'], text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    result = {'schema_version': 1, 'kind': 'ns_exo_mesh_stream_build', 'passed': code == 0 and not error and not crypto_error and actual_report is not None and sources == [fp(p) for p in SOURCES],
              'source': state, 'source_files': sources, 'binary': fp(target) if target.is_file() else None,
              'netcdf_header': fp(prefix / 'include/netcdf.h'), 'dependencies': dependencies,
              'sha256_backend': args.sha256_backend, 'crypto': crypto, 'openssl_headers': crypto_headers,
              'actual_driver_crypto': actual_report, 'crypto_error': crypto_error, 'optimization_level': args.optimization_level,
              'command': command, 'compiler': {'argv': compiler + ['--version'], 'output': compiler_info.stdout},
              'exit_code': code, 'error': error, 'wall_seconds': time.monotonic() - started,
              'scope': 'Standalone netCDF oracle and external sorter; no PETSc, solver, or scheduler invocation'}
    save(output / 'build.json', result)
    return result


def driver_identity(path):
    path = path.resolve(strict=True)
    receipt_path = path.parent / 'build.json'
    receipt = read(receipt_path)
    require(receipt.get('kind') == 'ns_exo_mesh_stream_build' and receipt.get('passed') is True,
            'Stream driver lacks a successful build receipt')
    require(same(fp(path), receipt['binary']), 'Stream driver binary changed')
    require(receipt.get('sha256_backend') in mesh_crypto.BACKENDS and receipt.get('crypto'),
            'This new wrapper needs an explicit SHA backend build receipt; use the original wrapper for frozen A003')
    for item in receipt['source_files']:
        identity(item)
    identity(receipt['netcdf_header'])
    for item in receipt.get('openssl_headers', []):
        identity(item)
    mesh_crypto.verify_build_identity(receipt['crypto'])
    current = linked_netcdf(path)
    require(same(current['actual_libnetcdf'], receipt['dependencies']['actual_libnetcdf']), 'Actual netCDF library changed since build')
    crypto = mesh_crypto.binary_identity(path, receipt['sha256_backend'])
    require(stable_crypto_identity(crypto) == stable_crypto_identity(receipt['crypto']), 'Actual crypto provider differs from the pinned build')
    actual_report = driver_crypto_report(path, crypto)
    return {'build_receipt': fp(receipt_path), 'source_commit': receipt['source']['commit'],
            'binary': fp(path), 'dependencies': current, 'build_source_clean': receipt['source']['clean'],
            'sha256_backend': receipt['sha256_backend'], 'crypto': crypto, 'actual_driver_crypto': actual_report,
            'optimization_level': receipt['optimization_level']}


def invoke(args, output, extra):
    producer = driver_identity(args.driver)
    available = shutil.disk_usage(output).free
    require(0 < args.disk_limit_bytes <= available, 'Explicit scratch cap exceeds currently available filesystem bytes')
    command = [str(args.driver.resolve())] + extra + ['--output', str(output), '--buffer-mib', str(args.buffer_mib),
             '--disk-limit-bytes', str(args.disk_limit_bytes), '--bucket-bits', str(args.bucket_bits),
             '--progress-seconds', str(args.progress_seconds)]
    command += ['--sha256-backend', producer['sha256_backend']]
    save(output / 'command.json', command)
    start = time.monotonic()
    code, error = entry.execute(command, ROOT, os.environ.copy(), output / 'process.log', args.timeout)
    after = driver_identity(args.driver)
    unchanged = (same(producer['build_receipt'], after['build_receipt']) and same(producer['binary'], after['binary']) and
                 same(producer['dependencies']['actual_libnetcdf'], after['dependencies']['actual_libnetcdf']) and
                 stable_crypto_identity(producer['crypto']) == stable_crypto_identity(after['crypto']))
    if code == 0 and not error:
        reports = [read(output / name) for name in ['driver-result.json', 'resource.json']]
        mesh_crypto.validate_reports(producer['crypto'], reports)
        if producer['sha256_backend'] == 'openssl-evp':
            require(all(report['actual_libcrypto']['resolved_path'] == producer['crypto']['actual_libcrypto']['resolved_path'] for report in reports),
                    'Actual operation loaded a different crypto provider path')
    return {'passed': code == 0 and not error and unchanged, 'exit_code': code, 'error': error,
            'wall_seconds': time.monotonic() - start, 'command': fp(output / 'command.json'),
            'process_log': fp(output / 'process.log'), 'producer': producer,
            'process_model': 'one standalone subprocess, no MPI initialization or DMPlex calls',
            'scratch_preflight': {'available_bytes': available, 'explicit_cap_bytes': args.disk_limit_bytes,
                                 'scope': 'New binary/sort scratch under this output directory; retained proof directories require a caller aggregate budget.'}}


def validate_physical(data):
    require(data.get('passed') is True and data.get('contract') == CONTRACT, 'Sorted physical stream failed')
    counts, records, geometry = data.get('counts', {}), data.get('records', {}), data.get('geometry', {})
    for key in ['vertices', 'edges', 'faces', 'tetrahedra', 'boundary_faces']:
        require(type(counts.get(key)) is int and counts[key] > 0, 'Invalid entity count: ' + key)
    require(records.get('E') == sum(counts[x] for x in ['vertices', 'edges', 'faces', 'tetrahedra']) and
            records.get('I') == 4 * counts['tetrahedra'] == 2 * counts['faces'] - counts['boundary_faces'] and
            type(records.get('L')) is int and records['L'] >= 2 * records['E'], 'TET4 record/count equations fail')
    require(all(geometry.get(key) is True for key in GEOMETRY_CHECKS), 'Incomplete structural/geometry checks')
    require(0 <= data.get('bucket_bits', -1) <= 6, 'Invalid bucket count')
    for kind, width in WIDTHS.items():
        files = data.get('streams', {}).get(kind, [])
        require(len(files) == 1 << data['bucket_bits'], 'Incomplete binary bucket list')
        require(sum(item['records'] for item in files) == records[kind], 'Bucket record count mismatch')
        for item in files:
            require(item.get('record_bytes') == width and type(item.get('records')) is int and
                    item['records'] >= 0 and item.get('bytes') == item['records'] * width, 'Binary record width/size mismatch')


def sorted_manifest(output, source_stream, role, format_name, ranks, input_file, execution, reg):
    data = read(output / 'driver-result.json')
    validate_physical(data)
    result = dict(data, kind='ns_exo_mesh_stream_sorted', role=role, format=format_name, ranks=ranks,
                  source_stream=fp(source_stream), input=input_file, execution=execution,
                  labels_registry=reg, labels_registry_sha256=signature(reg),
                  driver_result=fp(output / 'driver-result.json'), resource=fp(output / 'resource.json'),
                  cleanup_plan=fp(output / 'cleanup-plan.json'), cleanup_journal=fp(output / 'cleanup-applied.jsonl'))
    save(output / 'sorted.json', result)
    return result


def oracle(args):
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    source = fp(args.source)
    execution = invoke(args, output, ['--mode', 'oracle', '--input', source['path'], '--chunk-cells', str(args.chunk_cells)])
    after = fp(args.source)
    passed = execution['passed'] and same(source, after)
    summary = read(output / 'raw-source-summary.json') if (output / 'raw-source-summary.json').is_file() else {}
    group = {'schema_version': 1, 'kind': 'ns_exo_mesh_stream_raw_oracle', 'contract': CONTRACT,
             'phase': 'oracle', 'format': 'raw-exodus', 'ranks': 1, 'passed': passed,
             'independent_raw_netcdf': True, 'input': source, 'input_after': after,
             'execution': execution, 'geometry': summary,
             'scope': 'Complete raw TET4 entities, connectivity, labels and boundary oracle, without DMPlex',
             'limitations': ['Nodal BC solution fields are not moved or reinterpreted; the original source remains the BC input.',
                             'Positive raw determinants are checked in original Exodus order; cached DM orientation is separately checked by its producer.']}
    save(output / 'stream.json', group)
    if not passed:
        return group
    data = read(output / 'driver-result.json')
    require(summary.get('positive_cell_geometry') is True and summary.get('owned_tets_checked') == data['counts']['tetrahedra'],
            'Raw positive-orientation check is incomplete')
    return sorted_manifest(output, output / 'stream.json', 'oracle', 'raw-exodus', 1, source,
                           execution, registry(output / 'registry.json'))


def group_stream(path, rehash_inputs=False):
    group = read(path)
    require(group.get('schema_version') == 1 and group.get('kind') == 'ns_exo_mesh_stream' and
            group.get('contract') == CONTRACT and group.get('passed') is True and
            group.get('phase') in ['prewrite', 'reader'] and
            group.get('format') == ('exodus' if group['phase'] == 'prewrite' else 'hdf5'), 'Wrong stream group kind/phase/format')
    ranks = group.get('ranks')
    require(type(ranks) is int and ranks > 0 and (group['phase'] != 'prewrite' or ranks == 1), 'Invalid actual stream ranks')
    require(same(group.get('input', {}), group.get('input_after', {})), 'Input changed during stream production')
    identity(group['input'], rehash_inputs)
    manifests = group.get('rank_manifests', [])
    require(len(manifests) == ranks, 'Missing rank stream manifest')
    rows, reg, files = [], None, []
    checked = 0
    for item in manifests:
        row = read(identity(item))
        require(row.get('schema_version') == 1 and row.get('kind') == 'ns_exo_mesh_stream_rank' and
                row.get('contract') == CONTRACT and row.get('passed') is True and row.get('ranks') == ranks,
                'Invalid rank stream manifest')
        for key in ['owned_filter_applied', 'fully_interpolated', 'simplicial_cones_verified', 'finite_coordinates', 'positive_cell_geometry']:
            require(row.get('checks', {}).get(key) is True, 'Rank lacks ' + key)
        geometry = row.get('geometry', {})
        require(type(geometry.get('owned_tets_checked')) is int and geometry['owned_tets_checked'] >= 0,
                'Rank positive-cell coverage count missing')
        checked += geometry['owned_tets_checked']
        current_registry = registry(identity(row['registry']))
        require(reg is None or reg == current_registry, 'Rank label registries disagree')
        reg = current_registry
        for kind, width in WIDTHS.items():
            descriptor = row.get('streams', {}).get(kind, {})
            identity(descriptor, False)
            require(descriptor.get('record_bytes') == width and type(descriptor.get('records')) is int and
                    descriptor['records'] >= 0 and descriptor['bytes'] == width * descriptor['records'], 'Rank record count/width mismatch')
            files.append((kind, descriptor))
        rows.append(row)
    require(sorted(row.get('rank') for row in rows) == list(range(ranks)), 'Missing/duplicate actual ranks')
    return group, reg, files, checked


def sort(args):
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    group, reg, files, checked = group_stream(args.input)
    with (output / 'input-plan.tsv').open('x', encoding='utf-8', newline='\n') as stream:
        for kind, item in files:
            require(not any(c in item['path'] for c in ['\t', '\r', '\n']), 'Unsupported input path')
            stream.write('{}\t{}\t{}\t{}\n'.format(kind, item['bytes'], item['sha256'], item['path']))
    with (output / 'registry.tsv').open('x', encoding='utf-8', newline='\n') as stream:
        for label in reg['labels']:
            stream.write('{}\t{}\t{}\n'.format(label['default_value'], int(label['output']), label['name']))
    input_before = fp(args.input)
    execution = invoke(args, output, ['--mode', 'sort', '--plan', str(output / 'input-plan.tsv'), '--registry', str(output / 'registry.tsv')])
    save(output / 'execution.json', execution)
    require(same(input_before, fp(args.input)), 'Group manifest changed during sorting')
    if not execution['passed']:
        native = read(output / 'failure.json') if (output / 'failure.json').is_file() else {}
        raise ValueError('External sort failed [' + str(native.get('error_code', 'process_failure_without_data_diagnostic')) + ']: ' + str(native.get('error', execution.get('error'))))
    data = read(output / 'driver-result.json')
    require(checked == data['counts']['tetrahedra'], 'Producer positive geometry did not cover all owned tetrahedra')
    return sorted_manifest(output, args.input, group['phase'], group['format'], group['ranks'],
                           group['input'], execution, reg)


def exact_files(a, b):
    require(a['bytes'] == b['bytes'] and a['records'] == b['records'] and a['record_bytes'] == b['record_bytes'],
            'Binary stream length/count mismatch')
    pa, pb = identity(a, False), identity(b, False)
    ha, hb = hashlib.sha256(), hashlib.sha256()
    total = 0
    with pa.open('rb') as left, pb.open('rb') as right:
        while True:
            x, y = left.read(8 * 1024 * 1024), right.read(8 * 1024 * 1024)
            require(x == y, 'Exhaustive byte comparison differs: ' + str(pa) + ' vs ' + str(pb))
            if not x:
                break
            total += len(x)
            ha.update(x)
            hb.update(y)
    require(total == a['bytes'] and ha.hexdigest() == a['sha256'] and hb.hexdigest() == b['sha256'],
            'Compared binary payload changed or has an incorrect recorded hash')
    return total


def load_sorted(path, role):
    data = read(path)
    validate_physical(data)
    require(data.get('kind') == 'ns_exo_mesh_stream_sorted' and data.get('role') == role, 'Wrong sorted stream role')
    source = read(identity(data['source_stream']))
    if role == 'oracle':
        require(source.get('kind') == 'ns_exo_mesh_stream_raw_oracle' and source.get('phase') == 'oracle' and
                source.get('format') == 'raw-exodus' and source.get('independent_raw_netcdf') is True and source.get('passed') is True and
                source.get('ranks') == 1 and source.get('execution', {}).get('producer', {}).get('dependencies', {}).get('no_petsc_linked') is True,
                'Missing independent raw netCDF oracle identity')
    else:
        group_stream(data['source_stream']['path'])
    require(same(source.get('input', {}), data.get('input', {})), 'Sorted stream has a different source input')
    return data, source


def compare(args):
    refs = [('oracle', args.oracle), ('prewrite', args.prewrite)] + [('reader', p) for p in args.reader]
    loaded = [(role, path, *load_sorted(path, role)) for role, path in refs]
    oracle_data = loaded[0][2]
    expected = parse_ranks(args.expected_reader_ranks)
    actual = sorted(item[2]['ranks'] for item in loaded if item[0] == 'reader')
    require(actual == expected, 'Actual cache reader ranks do not exactly match the explicit required ranks')
    bytes_compared = 0
    for role, path, data, source in loaded[1:]:
        require(data['labels_registry'] == oracle_data['labels_registry'] and data['bucket_bits'] == oracle_data['bucket_bits'],
                'Registry or binary partition policy differs')
        require(data['counts'] == oracle_data['counts'] and data['records'] == oracle_data['records'], 'Physical record counts differ')
        for kind in WIDTHS:
            for left, right in zip(oracle_data['streams'][kind], data['streams'][kind]):
                bytes_compared += exact_files(left, right)
    physical = {key: oracle_data[key] for key in ['records', 'counts', 'geometry', 'labels_registry_sha256']}
    physical['sha256'] = signature({'records': physical['records'], 'labels': oracle_data['labels_registry'],
                                   'streams': {key: [{'bytes': item['bytes'], 'sha256': item['sha256']} for item in oracle_data['streams'][key]] for key in WIDTHS}})
    result = {'schema_version': 2, 'kind': 'ns_exo_mesh_stream_comparison', 'verification_policy': POLICY,
              'scope': 'exhaustive_binary_records_and_geometry', 'passed': True, 'comparison_method': 'exhaustive-bytewise',
              'bytes_compared': bytes_compared, 'expected_reader_ranks': expected, 'reader_ranks': actual,
              'checks': {'raw_oracle_independent': True, 'exhaustive_record_comparison': True, 'geometry_passed': True},
              'oracle': fp(args.oracle), 'prewrite': fp(args.prewrite),
              'readers': [dict(fp(path), ranks=data['ranks']) for role, path, data, source in loaded if role == 'reader'],
              'physical': physical}
    save(args.output, result)
    return result


def launch_proof(group):
    execution = group.get('execution', {})
    require(execution.get('passed') is True, 'Stream producer process failed')
    launch = read(identity(execution['launch_evidence']))
    require(launch.get('passed') is True and launch.get('status') == 'passed' and launch.get('actual_ranks') == group['ranks'],
            'Missing actual completed rank/launcher proof')
    producer = execution.get('producer', {})
    require(re.fullmatch('[0-9a-f]{40}', str(producer.get('source_commit', ''))) is not None and
            re.fullmatch('[0-9a-f]{64}', str(producer.get('probe_binary_sha256', ''))) is not None, 'Missing built DM stream producer identity')
    receipt = read(identity(producer['build_receipt']))
    require(receipt.get('passed') is True and receipt.get('source', {}).get('commit') == producer['source_commit'] and
            receipt.get('binary', {}).get('sha256') == producer['probe_binary_sha256'], 'DM producer build/source/binary identity did not match')
    new_crypto = (any(key in receipt for key in ['sha256_backend', 'crypto']) or
                  any(Path(item.get('path', '')).name == 'mesh_crypto.py' for item in receipt.get('source_files', [])))
    if new_crypto:
        require(receipt.get('sha256_backend') in mesh_crypto.BACKENDS and receipt.get('crypto'), 'New producer cannot downgrade missing crypto evidence to legacy B007')
        require(producer.get('sha256_backend') == receipt['sha256_backend'] and
                producer.get('sha256_provider_version') == receipt['crypto']['provider_version'], 'Producer crypto option differs from its build')
        reports = execution.get('driver_reports', [])
        require(len(reports) == group['ranks'], 'Actual child crypto reports are incomplete')
        mesh_crypto.validate_reports(receipt['crypto'], reports)
        if receipt['sha256_backend'] == 'openssl-evp':
            require(all(report['actual_libcrypto']['resolved_path'] == receipt['crypto']['actual_libcrypto']['resolved_path'] for report in reports), 'Actual child crypto path differs from its build')
        expected_producer = dict(producer, actual_libcrypto=reports[0].get('actual_libcrypto'))
        require(stable_producer_identity(producer) == stable_producer_identity(expected_producer),
                'Producer summary differs from the actual child crypto provider')
    actual = producer.get('actual_libpetsc', {})
    require(stable_library_identity(launch.get('dependency', {}).get('actual_libpetsc', {})) == stable_library_identity(actual),
            'Actual runtime PETSc library proof is incomplete')
    for key in ['command', 'process_log']:
        identity(execution[key])
    return producer


def admit(args):
    comparison = read(args.comparison)
    require(comparison.get('kind') == 'ns_exo_mesh_stream_comparison' and comparison.get('schema_version') == 2 and
            comparison.get('verification_policy') == POLICY and comparison.get('passed') is True and
            comparison.get('comparison_method') == 'exhaustive-bytewise' and comparison.get('bytes_compared', 0) > 0,
            'A generation receipt or fingerprints alone cannot replace exhaustive comparison')
    require(all(comparison.get('checks', {}).get(key) is True for key in ['raw_oracle_independent', 'exhaustive_record_comparison', 'geometry_passed']), 'Incomplete comparison checks')
    generation = read(args.generation)
    require(generation.get('kind') == 'ns_exo_mesh_cache_generation' and generation.get('passed') is True and
            generation.get('dm_name') == 'ns_exo_topology' and generation.get('storage_version') == '3.0.0' and
            generation.get('distribution_name') is None, 'Invalid topology conversion receipt')
    source, cache = generation['source_exodus'], generation['cache']
    identity(source)
    identity(cache)
    require(same(source, generation.get('source_exodus_after', {})), 'Source changed during conversion')
    oracle_sorted, raw = load_sorted(identity(comparison['oracle']), 'oracle')
    prewrite_sorted, prewrite = load_sorted(identity(comparison['prewrite']), 'prewrite')
    require(same(raw['input'], source) and same(raw['input_after'], source) and same(prewrite['input'], source) and
            same(prewrite['input_after'], source), 'Raw/prewrite oracle does not match this source')
    require(same(generation.get('prewrite_stream', {}), prewrite_sorted['source_stream']), 'Prewrite did not come from this same conversion')
    raw_producer = raw['execution']['producer']
    identity(raw_producer['binary'])
    raw_build = read(identity(raw_producer['build_receipt']))
    require(raw_build.get('passed') is True and raw_build.get('kind') == 'ns_exo_mesh_stream_build' and
            raw_producer['dependencies'].get('no_petsc_linked') is True, 'Raw oracle is not independently built without PETSc')
    producers = [launch_proof(prewrite)]
    gen_exec = generation.get('execution', {})
    require(gen_exec.get('passed') is True and stable_producer_identity(gen_exec.get('producer')) == stable_producer_identity(producers[0]), 'Conversion/prewrite producer mismatch')
    readers, proof_files = [], [comparison['oracle'], comparison['prewrite']]
    for item in comparison['readers']:
        sorted_data, reader = load_sorted(identity(item), 'reader')
        require(same(reader['input'], cache) and same(reader['input_after'], cache), 'Reader stream belongs to another cache')
        require(item['ranks'] == reader['ranks'], 'Reader rank identity mismatch')
        producers.append(launch_proof(reader))
        readers.append(dict(sorted_data['source_stream'], ranks=reader['ranks'], format='hdf5'))
        proof_files.append({key: item[key] for key in ['path', 'bytes', 'sha256']})
    actual = sorted(x['ranks'] for x in readers)
    require(actual == comparison['reader_ranks'] == comparison['expected_reader_ranks'] and len(actual) == len(set(actual)), 'P-specific required reader proof is incomplete')
    producer_identity = stable_producer_identity(producers[0])
    require(all(stable_producer_identity(producer) == producer_identity for producer in producers), 'Actual producer source/binary/build/PETSc runtime mismatch')
    require(all(comparison['physical']['geometry'].get(key) is True for key in GEOMETRY_CHECKS), 'Incomplete geometry proof')
    result = {'schema_version': 2, 'kind': 'ns_exo_mesh_cache_admission', 'verification_policy': POLICY,
              'passed': True, 'scope': 'topology_coordinates_labels_equivalence', 'dm_name': 'ns_exo_topology',
              'storage_version': '3.0.0', 'distribution_name': None, 'source_exodus': source, 'cache': cache,
              'checks': {key: True for key in ['source_unchanged', 'cache_unchanged', 'physical_topology_coordinates_labels_equal',
                         'expected_reader_ranks_complete', 'producer_and_runtime_match', 'raw_oracle_independent',
                         'exhaustive_record_comparison', 'geometry_passed']},
              'producer': producers[0], 'producer_identity_stable': producer_identity,
              'verification': {'expected_reader_ranks': comparison['expected_reader_ranks'], 'reader_ranks': actual,
                               'raw_oracle': oracle_sorted['source_stream'], 'prewrite': prewrite_sorted['source_stream'],
                               'reader_streams': readers, 'comparison': fp(args.comparison),
                               'generation_receipt': fp(args.generation), 'physical': comparison['physical'], 'proof_files': proof_files},
              'limitations': ['This is exhaustive physical input equivalence at the listed reader ranks; no PDE, solver memory admission or speedup is inferred.',
                             'Additional reader ranks require a new read proof, comparison and admission; raw and prewrite baselines can be reused.',
                             'Original Exodus remains the BC sampling source and all its read/replication costs remain.']}
    save(args.output, result)
    return result


def parse_ranks(value):
    ranks = [int(x) for x in value.split(',')]
    require(ranks == sorted(set(ranks)) and ranks and min(ranks) >= 1, 'Expected reader ranks must be an explicit unique sorted positive list')
    return ranks


def parse_arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    p = commands.add_parser('build')
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--netcdf-prefix', type=Path)
    p.add_argument('--allow-dirty', action='store_true')
    p.add_argument('--sha256-backend', choices=mesh_crypto.BACKENDS, default='portable')
    p.add_argument('--optimization-level', choices=['O2', 'O3'], default='O2')
    p.add_argument('--timeout', type=int, default=300)
    for name in ['oracle', 'sort']:
        p = commands.add_parser(name)
        p.add_argument('--driver', type=Path, required=True)
        p.add_argument('--source' if name == 'oracle' else '--input', type=Path, required=True)
        p.add_argument('--output', type=Path, required=True)
        p.add_argument('--buffer-mib', type=int, default=128)
        p.add_argument('--disk-limit-bytes', type=int, required=True)
        p.add_argument('--bucket-bits', type=int, default=6)
        p.add_argument('--timeout', type=int, default=1800)
        p.add_argument('--progress-seconds', type=float, default=30)
        if name == 'oracle':
            p.add_argument('--chunk-cells', type=int, default=65536)
    p = commands.add_parser('compare')
    for name in ['oracle', 'prewrite']:
        p.add_argument('--' + name, type=Path, required=True)
    p.add_argument('--reader', type=Path, action='append', required=True)
    p.add_argument('--expected-reader-ranks', required=True)
    p.add_argument('--output', type=Path, required=True)
    p = commands.add_parser('admit')
    p.add_argument('--comparison', type=Path, required=True)
    p.add_argument('--generation', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_arguments(argv)
    try:
        result = globals()[args.action](args)
        print(json.dumps({'action': args.action, 'passed': result.get('passed') is True, 'output': str(args.output)}))
        return 0 if result.get('passed') is True else 1
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        failure = {'schema_version': 1, 'action': args.action, 'passed': False, 'error': str(exc), 'partial_retained': True}
        path = args.output / 'controller-failure.json' if args.output.is_dir() else Path(str(args.output) + '.failure.json')
        if path.parent.is_dir() and not path.exists():
            save(path, failure)
        print(json.dumps(failure), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
