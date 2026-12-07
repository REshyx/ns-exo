#!/usr/bin/env python3
"""Bounded actual-quarter and CSR support controls; no TetGen or MPI."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'experiments/ddconf/numerics'))
import e6_terminal_retreat as retreat


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    path = ROOT/'verify/fixtures/e6-retreat-y65-quarter.json'
    data = json.loads(path.read_bytes())
    graph, recipe, points = data['graph'], data['quarter_recipe'], data['quarter_points']
    checks = []
    def check(name, condition):
        assert condition, name
        checks.append(name)
    def refuses(name, call):
        try:
            call()
        except ValueError:
            checks.append(name)
        else:
            raise AssertionError('Accepted '+name)
    quarter, record = retreat.redistribute(graph, recipe, points, .25)
    check('actual quarter points exact', quarter == [tuple(p) for p in points])
    check('actual quarter quotas', record['fixed_quotas'] == [22, 22, 19])
    check('actual quarter known unused endpoint', quarter[22] == (-2.395, 0., 0.))
    for factor, expected in ((.5, -2.29), (1., -2.08)):
        moved, record = retreat.redistribute(graph, recipe, points, factor)
        check('fixed quotas '+str(factor), record['fixed_quotas'] == [22, 22, 19])
        check('fixed count and junction '+str(factor), len(moved) == 64 and moved[0] == quarter[0])
        check('only 63 branch points changed '+str(factor), record['changed_points'] == 63)
        check('inlet endpoint retreat '+str(factor), abs(moved[22][0]-expected) < 1.e-14 and moved[22][1:] == (0., 0.))
        check('three endpoint indices '+str(factor), [b['terminal_point_index'] for b in record['branches']] == [22,44,63])
    for factor in (False, True, .75, 2., float('nan'), float('inf')):
        refuses('undeclared factor '+str(factor), lambda f=factor: retreat.redistribute(graph, recipe, points, f))
    bad = copy.deepcopy(recipe); bad['branches'][0]['allocated_points'] -= 1
    refuses('changed quota', lambda: retreat.redistribute(graph, bad, points, .5))
    bad_radius = copy.deepcopy(recipe); bad_radius['branches'][0]['retreat_cm'] += 1.e-9
    refuses('changed quarter radius', lambda: retreat.redistribute(graph, bad_radius, points, .5))
    bad_lengths = copy.deepcopy(recipe); bad_lengths['branches'][0]['lengths'][1] += 1.e-9
    refuses('changed quarter arc', lambda: retreat.redistribute(graph, bad_lengths, points, .5))
    bad_points = copy.deepcopy(points); bad_points[-1][0] += 1.e-9
    refuses('changed quarter point', lambda: retreat.redistribute(graph, recipe, bad_points, .5))
    # An independently specified identity CSR with four omitted columns at the
    # actual old endpoint.  No production interpolation is fabricated here.
    keys = [(component, *point) for point in quarter for component in range(4)]
    columns = [c for c in range(256) if c not in range(88,92)]
    lengths, values = [1]*len(columns), [1.]*len(columns)
    result = retreat.column_support(keys, lengths, columns, values, quarter, 0)
    check('all four absent endpoint components', result['empty_columns'] == 4 and result['fully_empty_interior_points'] == [22])
    check('point component attribution', all(result['rows'][22]['components'][str(c)]['nonzero_rows'] == 0 for c in range(4)))
    check('other point observed', all(result['rows'][0]['components'][str(c)]['nonzero_rows'] == 1 for c in range(4)))
    zero = retreat.column_support(keys, lengths+[1], columns+[88], values+[0.], quarter, 0)
    check('explicit zero is not support', zero['empty_columns'] == 4)
    pressure = retreat.column_support(keys, lengths+[1], columns+[91], values+[.2], quarter, 0)
    check('pressure and velocity support separate', pressure['empty_columns'] == 3 and pressure['fully_empty_interior_points'] == [])
    refuses('duplicate stored column', lambda: retreat.column_support(keys,[2],[0,0],[1.,2.],quarter,0))
    refuses('missing interior component', lambda: retreat.column_support(keys[:-1],[],[],[],quarter,0))
    refuses('nonfinite transfer value', lambda: retreat.column_support(keys,[1],[0],[float('nan')],quarter,0))
    refuses('out of range CSR column', lambda: retreat.column_support(keys,[1],[256],[1.],quarter,0))
    refuses('wrong point budget', lambda: retreat.column_support(keys,[],[],[],quarter,1))
    bad_keys = keys.copy(); bad_keys[0] = (0, 999., 0., 0.)
    refuses('unprescribed physical DOF', lambda: retreat.column_support(bad_keys,[],[],[],quarter,0))
    bad_keys = keys.copy(); bad_keys[-1] = keys[0]
    refuses('duplicate physical DOF', lambda: retreat.column_support(bad_keys,[],[],[],quarter,0))
    output = dict(kind='ns_exo_e6_terminal_retreat_bounded_controls',passed=True,checks=checks,
        actual_quarter_fixture=dict(path=str(path),bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest()),
        actual_TetGen_executed=False,actual_MPI_executed=False,pde_qualified=False,performance_qualified=False)
    with args.output.open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(output,stream,indent=2,allow_nan=False);stream.write('\n')
    print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__ == '__main__':
    main()
