"""Offline physical-E comparison and independently accumulated column support.

Only captured real-double PETSc CSR/Vec files are read.  This does not launch
PETSc, establish domain membership, or turn a failed job into a passed job.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path

from compare_dofs import keyed_dofs
from compare_frozen import read_csr


RTOL, ATOL = 1.e-11, 1.e-12


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fingerprint(path):
    raw = path.read_bytes()
    return dict(path=str(path.resolve()), bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())


def transfer(directory):
    fine, fine_files = keyed_dofs(directory/'transfer-nonaffine')
    coarse, coarse_files = keyed_dofs(directory/'transfer-coarse-sample')
    nr, nc, lengths, columns, values = read_csr(directory/'transfer-P.bin')
    require((nr, nc) == (len(fine), len(coarse)), 'Physical DOF/CSR dimensions differ')
    rkeys, ckeys = list(fine), list(coarse)
    rows, offset = {}, 0
    # Preserve explicit stored zeros and use physical keys on both axes.
    for key, size in zip(rkeys, lengths):
        entries = {}
        for index in range(offset, offset+size):
            column = ckeys[columns[index]]
            require(column not in entries, 'Duplicate physical column in stored row')
            entries[column] = values[index]
        rows[key] = entries
        offset += size
    files = [fingerprint(directory/'transfer-P.bin')]
    files.extend(fingerprint(Path(row['path'])) for row in fine_files+coarse_files)
    return dict(rows=rows, columns=set(ckeys), files=files, stored_entries=len(values),
                stored_exact_zeros=sum(value == 0 for value in values))


def compare(left, right):
    """Numeric equality allows absent explicit zeros; storage equality is separate."""
    require(left['rows'].keys() == right['rows'].keys() and left['columns'] == right['columns'],
            'The two physical DOF sets differ')
    storage_rows = failures = union_entries = 0
    maximum = 0.
    for key, a in left['rows'].items():
        b = right['rows'][key]
        storage_rows += a.keys() != b.keys()
        for column in a.keys() | b.keys():
            x, y = a.get(column, 0.), b.get(column, 0.)
            require(math.isfinite(x) and math.isfinite(y), 'Nonfinite interpolation coefficient')
            error = abs(x-y)
            maximum = max(maximum, error)
            failures += error > ATOL+RTOL*max(abs(x), abs(y))
            union_entries += 1
    return dict(kind='ns_exo_e6_retreat_physical_E_comparison', passed=failures == 0,
        actual_fine_dofs=len(left['rows']), actual_coarse_dofs=len(left['columns']),
        compared_union_entries=union_entries, failing_entries=failures,
        storage_pattern_changed_rows=storage_rows, same_physical_stored_graph=storage_rows == 0,
        max_entry_difference=maximum, rtol=RTOL, atol=ATOL, coordinate_decimals=12,
        reference_stored_entries=left['stored_entries'], actual_stored_entries=right['stored_entries'],
        reference_files=left.get('files', []), actual_files=right.get('files', []),
        scope='Every captured E entry compared by physical row/column;not a PDE or performance test')


def point_support(data, points, surface_count):
    """Independent column scan; no call to the running controller's support code."""
    require(type(surface_count) is int and 0 <= surface_count < len(points) and
            len(points)-surface_count == 64, 'Expected fixed 64 interior points')
    require(all(len(p) == 3 and all(math.isfinite(x) for x in p) for p in points), 'Invalid XYZ table')
    positions = {tuple(round(x, 12) for x in p): i for i, p in enumerate(points)}
    require(len(positions) == len(points), 'Prescribed points collide at physical-key precision')
    # Independently collect rows and norms per physical column, including empty columns.
    nonzeros = {key: [] for key in data['columns']}
    for entries in data['rows'].values():
        require(entries.keys() <= nonzeros.keys(), 'Stored coefficient has unknown physical column')
        for key, value in entries.items():
            require(math.isfinite(value), 'Nonfinite coefficient')
            if value != 0:
                nonzeros[key].append(value)
    result = [dict(ordered_point_index=i, xyz_cm=list(p), source='PLC' if i < surface_count else 'interior',
                   components={}) for i, p in enumerate(points)]
    for key, values in nonzeros.items():
        component, *xyz = key
        require(type(component) is int and component in (0, 1, 2, 3) and tuple(xyz) in positions,
                'Physical coarse component/coordinate outside prescribed points')
        row = result[positions[tuple(xyz)]]
        require(str(component) not in row['components'], 'Duplicate point/component')
        row['components'][str(component)] = dict(nonzero_rows=len(values),
            coefficient_l1=math.fsum(abs(v) for v in values),
            coefficient_l2=math.sqrt(math.fsum(v*v for v in values)))
    for row in result[surface_count:]:
        require(set(row['components']) == {'0','1','2','3'}, 'Missing actual interior component')
    return dict(kind='ns_exo_e6_retreat_independent_column_support', rows=result,
        actual_fine_dofs=len(data['rows']), actual_coarse_dofs=len(data['columns']),
        empty_columns=sum(not values for values in nonzeros.values()),
        fully_empty_interior_points=[i for i, row in enumerate(result[surface_count:])
            if all(not v['nonzero_rows'] for v in row['components'].values())],
        coordinate_decimals=12, scope='Captured constrained E coefficients;not geometric containment')


def check_recorded(observed, recorded):
    for key in ('actual_fine_dofs','actual_coarse_dofs','empty_columns','fully_empty_interior_points'):
        require(observed[key] == recorded[key], 'Recorded support differs: '+key)
    require(len(observed['rows']) == len(recorded['rows']), 'Recorded point count differs')
    for actual, old in zip(observed['rows'], recorded['rows']):
        for key in ('ordered_point_index','xyz_cm','source'):
            require(actual[key] == old[key], 'Recorded point identity differs: '+key)
        require(actual['components'].keys() == old['components'].keys(), 'Recorded component set differs')
        for key, value in actual['components'].items():
            require(value['nonzero_rows'] == old['components'][key]['nonzero_rows'], 'Recorded column count differs')
            for name in ('coefficient_l1','coefficient_l2'):
                x, y = value[name], old['components'][key][name]
                require(math.isfinite(y) and abs(x-y) <= 1.e-14*max(1., abs(x), abs(y)),
                        'Recorded column norm differs')
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--reference', type=Path, required=True)
    parser.add_argument('--actual', type=Path, required=True)
    parser.add_argument('--points', type=Path)
    parser.add_argument('--surface-count', type=int)
    parser.add_argument('--recorded-support', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    require((args.points is None) == (args.surface_count is None), 'Points and surface-count must be supplied together')
    require(args.recorded_support is None or args.points is not None, 'Recorded support requires a point table')
    result = dict(kind='ns_exo_e6_retreat_transfer_offline_replay', passed=False,
        numerical_PDE_qualified=False, performance_qualified=False,
        native_and_source_input_library_closure_not_checked_by_this_tool=True)
    try:
        old, new = transfer(args.reference), transfer(args.actual)
        result['physical_E'] = compare(old, new)
        if args.points is not None:
            points = [tuple(map(float, line.split())) for line in args.points.read_text('utf-8').splitlines()]
            observed = point_support(new, points, args.surface_count)
            result['independent_column_support'] = observed
            if args.recorded_support is not None:
                result['recorded_support_replayed'] = check_recorded(observed,
                    json.loads(args.recorded_support.read_bytes()))
        result['passed'] = result['physical_E']['passed']
    except (ValueError, OSError, KeyError, TypeError) as exc:
        result['error'] = type(exc).__name__+': '+str(exc)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(result, stream, indent=2, allow_nan=False); stream.write('\n')
    print(json.dumps(dict(passed=result['passed'], output=str(args.output.resolve()))))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
