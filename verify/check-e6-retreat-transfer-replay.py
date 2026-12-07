#!/usr/bin/env python3
"""Bounded physical-key E controls; optional exact archived quarter baseline."""
import argparse
import copy
import hashlib
import json
from pathlib import Path, PurePosixPath
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'experiments/ddconf/numerics'))
import e6_retreat_transfer_replay as replay


def vec(path, values):
    path.write_bytes(struct.pack('>ii', 1211214, len(values))+struct.pack('>'+str(len(values))+'d', *values))


def exports(directory, rows, columns, entries):
    directory.mkdir()
    for suffix, keys in (('nonaffine', rows), ('coarse-sample', columns)):
        for name, values in zip(('solution','x','y','z','component'),
                               ([0.]*len(keys), *(tuple(k[i] for k in keys) for i in (1,2,3,0)))):
            vec(directory/('transfer-'+suffix+'-'+name+'.bin'), values)
    lengths, indices, values = [], [], []
    for key in rows:
        row = entries[key]
        lengths.append(len(row))
        indices.extend(columns.index(c) for c in row)
        values.extend(row.values())
    raw = struct.pack('>4i', 1211216, len(rows), len(columns), len(values))
    raw += struct.pack('>'+str(len(rows))+'i', *lengths)
    raw += struct.pack('>'+str(len(indices))+'i', *indices)
    raw += struct.pack('>'+str(len(values))+'d', *values)
    (directory/'transfer-P.bin').write_bytes(raw)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-archive', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    checks = []
    def rejects(name, fn):
        try:
            fn()
        except ValueError:
            checks.append(name)
        else:
            raise AssertionError('Accepted '+name)
    points = [(float(i), .5, .25) for i in range(65)]
    columns = [(c, *p) for p in points for c in range(4)]
    rows = [(0, 12., 1., .25), (3, 13., 1., .5)]
    entries = {rows[0]: {columns[4]: .5, columns[5]: 0., columns[-4]: .2},
               rows[1]: {columns[4]: -.25, columns[6]: 1.}}
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp)
        exports(path/'left', rows, columns, entries)
        exports(path/'permuted', rows[::-1], columns[::-1], entries)
        a, b = replay.transfer(path/'left'), replay.transfer(path/'permuted')
        observed = replay.compare(a, b)
        assert observed['passed'] and observed['same_physical_stored_graph']
        checks.append('Actual CSR/Vec row and column permutations preserve physical E')
        assert len(a['files']) == 11 and a['stored_exact_zeros'] == 1
        checks.append('CSR and all ten coordinate/component/solution Vec fingerprints retained')
        support = replay.point_support(a, points, 1)
        assert support['rows'][1]['components']['0']['nonzero_rows'] == 2
        assert support['rows'][1]['components']['0']['coefficient_l1'] == .75
        assert support['rows'][1]['components']['0']['coefficient_l2'] == (.3125**.5)
        assert support['rows'][1]['components']['1']['nonzero_rows'] == 0
        assert support['empty_columns'] == 257 and len(support['fully_empty_interior_points']) == 62
        checks.append('Independent column support counts exact nonzeros including cancellation and explicit zero')
        changed = copy.deepcopy(b)
        changed['rows'][rows[0]][columns[4]] += 1.e-7
        checked = replay.compare(a, changed)
        assert not checked['passed'] and checked['failing_entries'] == 1
        checks.append('One changed nonzero with identical support is detected')
        changed = copy.deepcopy(b)
        del changed['rows'][rows[0]][columns[5]]
        checked = replay.compare(a, changed)
        assert checked['passed'] and not checked['same_physical_stored_graph']
        checks.append('Missing explicit zero is numeric equality but recorded graph inequality')
        for name, mutate in (
            ('missing physical fine row', lambda x: x['rows'].pop(rows[0])),
            ('missing physical coarse column', lambda x: x['columns'].remove(columns[-1]))):
            changed = copy.deepcopy(b); mutate(changed)
            rejects(name, lambda: replay.compare(a, changed))
        changed = copy.deepcopy(b); changed['rows'][rows[0]][columns[4]] = float('nan')
        rejects('nonfinite coefficient in in-memory physical E', lambda: replay.compare(a, changed))
        for name, target in (('NaN CSR', path/'nan'), ('duplicate CSR column', path/'duplicate')):
            exports(target, rows, columns, entries)
            raw = bytearray((target/'transfer-P.bin').read_bytes())
            if name == 'NaN CSR':
                struct.pack_into('>d', raw, 16+4*len(rows)+4*5, float('nan'))
            else:
                struct.pack_into('>i', raw, 16+4*len(rows)+4, 4)
            (target/'transfer-P.bin').write_bytes(raw)
            rejects(name, lambda target=target: replay.transfer(target))
        exports(path/'coords', rows, columns, entries)
        vec(path/'coords/transfer-coarse-sample-x.bin', [0.]*len(columns))
        rejects('rounded physical DOF collision', lambda: replay.transfer(path/'coords'))
        changed = copy.deepcopy(b); changed['columns'].remove(columns[4])
        rejects('unknown physical stored column', lambda: replay.point_support(changed, points, 1))
        changed = copy.deepcopy(b); changed['columns'].remove(columns[7])
        rejects('missing actual free component of an interior point', lambda: replay.point_support(changed, points, 1))
        rejects('wrong interior budget', lambda: replay.point_support(a, points, 2))
        altered = points.copy(); altered[-1] = points[-2]
        rejects('prescribed point physical-key collision', lambda: replay.point_support(a, altered, 1))
        assert replay.check_recorded(support, copy.deepcopy(support))
        checks.append('Recorded support exact replay')
        for field, value in (('empty_columns', 0), ('actual_coarse_dofs', 0), ('fully_empty_interior_points', [])):
            altered = copy.deepcopy(support); altered[field] = value
            rejects('wrong recorded '+field, lambda: replay.check_recorded(support, altered))
        altered = copy.deepcopy(support); altered['rows'][1]['components']['0']['nonzero_rows'] = 0
        rejects('wrong recorded per-point component count', lambda: replay.check_recorded(support, altered))
        altered = copy.deepcopy(support); altered['rows'][1]['components']['0']['coefficient_l1'] = 0.
        rejects('wrong recorded per-point norm', lambda: replay.check_recorded(support, altered))
    result = dict(kind='ns_exo_e6_retreat_transfer_replay_controls', passed=True, checks=checks,
        actual_new_retreat_result=False, PDE_or_performance_qualified=False)
    if args.baseline_archive:
        root = args.baseline_archive
        index = root/'index.json'
        assert replay.fingerprint(index)['sha256'] == '4956be6cc046e9f06e78dd9217eee36f01fb1aefe4177e1e9b966c097804df57'
        manifest = json.loads(index.read_bytes()); seen, total = set(), 0
        assert manifest['job_id'] == '23295499' and len(manifest['files']) == 1274
        for row in manifest['files']:
            member = PurePosixPath(row['member'])
            assert not member.is_absolute() and '..' not in member.parts and member not in seen
            seen.add(member)
            actual = replay.fingerprint(root.joinpath(*member.parts))
            assert (actual['bytes'],actual['sha256']) == (row['bytes'],row['sha256'])
            total += actual['bytes']
        assert total == manifest['total_bytes'] == 70155257
        directory = root/'execution-001/transfer-P-p1'
        actual = replay.transfer(directory)
        table = root/'ns-exo/runs/ddconf/e6-y65-k64-inputs-001/P-points.txt'
        points = [tuple(map(float, line.split())) for line in table.read_text('utf-8').splitlines()]
        observed = replay.point_support(actual, points, 1751)
        assert (len(actual['rows']), len(actual['columns'])) == (5705,2145)
        assert observed['empty_columns'] == 4 and observed['fully_empty_interior_points'] == [22]
        endpoint = observed['rows'][1751+22]
        assert endpoint['xyz_cm'] == [-2.395,0.,0.]
        result['actual_baseline'] = dict(native_job_id='23295499', original_native_state='FAILED',
            original_failure_scope='V P1 true residual;not the separately captured P transfer',
            original_promoted=False, archive_files=len(seen), archive_bytes=total,
            full_P_E_self_comparison=replay.compare(actual,actual), support_at_original_empty_point=endpoint,
            empty_columns=4, fully_empty_interior_points=[22])
    with args.output.open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(result,stream,indent=2,allow_nan=False);stream.write('\n')
    print(json.dumps(dict(passed=True,checks=len(checks),actual_baseline_replayed=bool(args.baseline_archive))))


if __name__ == '__main__':
    main()
