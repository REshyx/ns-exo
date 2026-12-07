#!/usr/bin/env python3
"""Small independent geometry/record faults for the C++ external stream sorter.

--sorter-only does not claim netCDF validation. Without it, an actual libnetcdf
fixture is written and the independent raw oracle must also pass and reject
negative orientation. No MPI, PETSc, scheduler, or large input is used.
"""
import argparse
import collections
import ctypes
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'experiments/ddconf'))
import input_audit as audit

CONTRACT = 'ddconf-mesh-stream-v1'
FACES = ((0, 1, 3), (1, 2, 3), (0, 3, 2), (0, 2, 1))
NAMES = ['Cell Sets', 'Face Sets', 'celltype', 'depth']
BACKEND_ARGS = []


def key(depth, vertices):
    vertices = sorted(tuple(0. if x == 0 else x for x in point) for point in vertices)
    assert len(vertices) == depth + 1 and len(set(vertices)) == len(vertices)
    coordinates = [x for p in vertices for x in p] + [0.] * (12 - 3 * len(vertices))
    return struct.pack('<B7x12d', depth, *coordinates)


def determinant(v):
    a, b, c = [[p[d] - v[0][d] for d in range(3)] for p in v[1:]]
    return sum(a[d] * (b[(d + 1) % 3] * c[(d + 2) % 3] - b[(d + 2) % 3] * c[(d + 1) % 3]) for d in range(3))


def box(n):
    points = list(itertools.product(range(n + 1), repeat=3))
    tets = []
    for origin in itertools.product(range(n), repeat=3):
        for axes in itertools.permutations(range(3)):
            point = list(origin)
            vertices = [tuple(point)]
            for axis in axes:
                point[axis] += 1
                vertices.append(tuple(point))
            if determinant(vertices) < 0:
                vertices[0], vertices[1] = vertices[1], vertices[0]
            assert determinant(vertices) > 0
            tets.append(vertices)
    return points, tets


def records(points, tets):
    entities, incidences = set(), []
    for p in points:
        entities.add(key(0, [p]))
    face_degree = collections.Counter()
    cells = []
    for tet in tets:
        cells.append(key(3, tet))
        for count in (2, 3, 4):
            for vertices in itertools.combinations(tet, count):
                entities.add(key(count - 1, vertices))
        for indices in FACES:
            face = key(2, [tet[d] for d in indices])
            opposite = next(tet[d] for d in range(4) if d not in indices)
            incidences.append(face + struct.pack('<3d', *opposite))
            face_degree[face] += 1
    labels = []
    for entity in entities:
        depth = entity[0]
        labels.append(entity + struct.pack('<IIq', NAMES.index('depth'), 0, depth))
        labels.append(entity + struct.pack('<IIq', NAMES.index('celltype'), 0, (0, 1, 3, 6)[depth]))
    for cell in cells:
        labels.append(cell + struct.pack('<IIq', NAMES.index('Cell Sets'), 0, 7))
    for face, degree in face_degree.items():
        assert degree in (1, 2)
        if degree == 1:
            labels.append(face + struct.pack('<IIq', NAMES.index('Face Sets'), 0, 21))
    return {'E': sorted(entities), 'I': incidences, 'L': labels}


def sort_case(driver, root, name, data, expected=True, quota=256 * 1024**2, wrong_hash=False, bits=1):
    case = root / name
    case.mkdir()
    output = case / 'sorted'
    output.mkdir()
    plan = []
    for kind, rows in data.items():
        path = case / (kind + '.bin')
        payload = b''.join(reversed(rows))
        path.write_bytes(payload)
        digest = '0' * 64 if wrong_hash and kind == 'E' else hashlib.sha256(payload).hexdigest()
        plan.append('{}\t{}\t{}\t{}\n'.format(kind, len(payload), digest, path))
    (case / 'plan.tsv').write_text(''.join(plan))
    (case / 'registry.tsv').write_text(''.join('-1\t1\t' + n + '\n' for n in NAMES))
    process = subprocess.run([str(driver)] + BACKEND_ARGS + ['--mode', 'sort', '--plan', str(case / 'plan.tsv'),
                              '--registry', str(case / 'registry.tsv'), '--output', str(output),
                              '--buffer-mib', '1', '--disk-limit-bytes', str(quota), '--bucket-bits', str(bits)],
                             text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert (process.returncode == 0) == expected, (name, process.returncode, process.stderr)
    if expected:
        result = json.loads((output / 'driver-result.json').read_text())
        assert result['passed'] and result['geometry']['passed']
        assert json.loads((output / 'cleanup-complete.json').read_text())['passed']
        for kind, files in result['streams'].items():
            actual = []
            for item in files:
                payload = Path(item['path']).read_bytes()
                assert hashlib.sha256(payload).hexdigest() == item['sha256']
                width = item['record_bytes']
                actual.extend(payload[n:n+width] for n in range(0, len(payload), width))
            assert sorted(actual) == sorted(data[kind]), (name, kind)
        return result
    assert (output / 'failure.json').is_file()
    assert not (output / 'cleanup-plan.json').exists(), 'Failure must retain all private scratch'
    return None


def write_netcdf(path, points, tets, reverse=False, empty_names=False):
    lib = audit.load_netcdf()
    handle = ctypes.c_int()
    audit.nc_check(lib, lib.nc_create(os.fsencode(path), 0, ctypes.byref(handle)), 'Create oracle fixture')
    dimensions, variables = {}, {}
    index = {p: i + 1 for i, p in enumerate(points)}
    face_rows = collections.defaultdict(list)
    for number, tet in enumerate(tets, 1):
        for side, face in enumerate(FACES, 1):
            face_rows[key(2, [tet[d] for d in face])].append((number, side))
    boundary = list(reversed([rows[0] for rows in face_rows.values() if len(rows) == 1]))
    try:
        for name, count in {'num_dim': 3, 'num_nodes': len(points), 'num_elem': len(tets), 'num_el_blk': 1,
                            'num_el_in_blk1': len(tets), 'num_nod_per_el1': 4, 'num_side_sets': 1,
                            'num_side_ss1': len(boundary), 'len_name': 33}.items():
            value = ctypes.c_int()
            audit.nc_check(lib, lib.nc_def_dim(handle, name.encode(), ctypes.c_size_t(count), ctypes.byref(value)), name)
            dimensions[name] = value.value
        def variable(name, kind, dims):
            value = ctypes.c_int()
            ids = (ctypes.c_int * len(dims))(*[dimensions[d] for d in dims])
            audit.nc_check(lib, lib.nc_def_var(handle, name.encode(), kind, len(dims), ids, ctypes.byref(value)), name)
            variables[name] = value.value
        for axis in 'xyz':
            variable('coord' + axis, 6, ['num_nodes'])
        variable('connect1', 4, ['num_el_in_blk1', 'num_nod_per_el1'])
        audit.nc_check(lib, lib.nc_put_att_text(handle, variables['connect1'], b'elem_type', 4, b'TET4'), 'TET4')
        variable('eb_prop1', 4, ['num_el_blk'])
        variable('ss_prop1', 4, ['num_side_sets'])
        variable('elem_ss1', 4, ['num_side_ss1'])
        variable('side_ss1', 4, ['num_side_ss1'])
        if empty_names:
            variable('ss_names', 2, ['num_side_sets', 'len_name'])
        # Both missing and explicitly empty names use the same reader fallback.
        audit.nc_check(lib, lib.nc_enddef(handle), 'End definitions')
        for axis, d in zip('xyz', range(3)):
            values = (ctypes.c_double * len(points))(*[p[d] for p in points])
            audit.nc_check(lib, lib.nc_put_var_double(handle, variables['coord' + axis], values), axis)
        if empty_names:
            text = (ctypes.c_char * 33)()
            audit.nc_check(lib, lib.nc_put_var_text(handle, variables['ss_names'], text), 'Empty side name')
        connect = [[index[p] for p in tet] for tet in tets]
        if reverse:
            connect[0][0], connect[0][1] = connect[0][1], connect[0][0]
        for name, values in {'connect1': [v for tet in connect for v in tet], 'eb_prop1': [7], 'ss_prop1': [21],
                             'elem_ss1': [row[0] for row in boundary], 'side_ss1': [row[1] for row in boundary]}.items():
            array = (ctypes.c_int * len(values))(*values)
            audit.nc_check(lib, lib.nc_put_var_int(handle, variables[name], array), name)
    finally:
        audit.nc_check(lib, lib.nc_close(handle), 'Close fixture')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--driver', type=Path, required=True)
    parser.add_argument('--sorter-only', action='store_true')
    parser.add_argument('--sha256-backend', choices=['portable', 'openssl-evp'], default='portable')
    args = parser.parse_args()
    if args.sha256_backend == 'openssl-evp':
        BACKEND_ARGS.extend(['--sha256-backend', args.sha256_backend])
    with tempfile.TemporaryDirectory(prefix='ddconf-stream-small-') as temporary:
        root = Path(temporary)
        points, tets = box(1)
        data = records(points, tets)
        result = sort_case(args.driver, root, 'good', data)
        assert result['counts']['vertices'] == 8 and result['counts']['tetrahedra'] == 6
        assert abs(result['geometry']['absolute_volume'] - 1.) < 1e-14
        normal = result['geometry']['face_sets']['21']['area_normal']
        assert all(abs(x) < 1e-14 for x in normal)
        faults = {}
        faults['ghost-duplicate'] = dict(data, E=data['E'] + [data['E'][0]])
        faults['missing-label'] = dict(data, L=data['L'][1:])
        corrupt = list(data['I'])
        corrupt[0] = corrupt[0][:104] + corrupt[0][8:32]  # opposite equals a face vertex
        faults['bad-facet'] = dict(data, I=corrupt)
        corrupt = list(data['E'])
        changed = bytearray(corrupt[0]); changed[8:16] = struct.pack('<d', 0.25); corrupt[0] = bytes(changed)
        faults['changed-coordinate'] = dict(data, E=corrupt)
        for name, rows in faults.items():
            sort_case(args.driver, root, name, rows, expected=False)
        sort_case(args.driver, root, 'wrong-hash', data, expected=False, wrong_hash=True)
        sort_case(args.driver, root, 'quota', data, expected=False, quota=1048576)
        big = records(*box(6))
        sort_case(args.driver, root, 'external-spill', big, bits=0)
        if not args.sorter_only:
            for name, empty in [('absent-names', False), ('empty-names', True)]:
                source = root / (name + '.e')
                write_netcdf(source, points, tets, empty_names=empty)
                output = root / ('raw-' + name); output.mkdir()
                process = subprocess.run([str(args.driver)] + BACKEND_ARGS + ['--mode', 'oracle', '--input', str(source), '--output', str(output),
                                      '--buffer-mib', '1', '--disk-limit-bytes', str(128 * 1024**2), '--bucket-bits', '1'],
                                     text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                assert process.returncode == 0, process.stderr
                raw = json.loads((output / 'driver-result.json').read_text())
                assert raw['counts'] == result['counts'] and raw['records'] == result['records']
                summary = json.loads((output / 'raw-source-summary.json').read_text())
                assert summary['per_face_random_connectivity_reads'] == 0 and summary['connectivity_chunk_reads'] == 1
                for kind in ('E', 'I', 'L'):
                    assert [Path(x['path']).read_bytes() for x in raw['streams'][kind]] == [Path(x['path']).read_bytes() for x in result['streams'][kind]]
            negative = root / 'negative.e'
            write_netcdf(negative, points, tets, reverse=True)
            output = root / 'negative-raw'; output.mkdir()
            process = subprocess.run([str(args.driver)] + BACKEND_ARGS + ['--mode', 'oracle', '--input', str(negative), '--output', str(output),
                                      '--buffer-mib', '1', '--disk-limit-bytes', str(128 * 1024**2), '--bucket-bits', '1'],
                                     text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            assert process.returncode != 0 and 'positive' in process.stderr
            assert (output / 'failure.json').is_file() and not (output / 'cleanup-plan.json').exists()
    print(json.dumps({'passed': True, 'scope': 'sorter-only-small-regression' if args.sorter_only else 'real-netcdf-small-regression',
                      'checks': ['volume', 'area-normal', 'all-records-exact', 'duplicate', 'label', 'facet', 'coordinates', 'hash', 'quota', 'external-spill'] + ([] if args.sorter_only else ['raw-exodus-oracle', 'negative-orientation', 'absent-and-empty-names', 'unsorted-sideset-sequential-join'])}))


if __name__ == '__main__':
    main()
