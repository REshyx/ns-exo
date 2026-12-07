#!/usr/bin/env python3
"""Independently inspect a PETSc binary dump from -ddconf_transfer_dump.

Reads real-double, 32-bit-index PETSc binary output without PETSc or NumPy.
Usage: analyze-ddconf-transfer.py /absolute/path/to/transfer
The prefix has suffixes -P.bin, -fine-field1.bin, -coarse-field1.bin and
-mode{0,1}-{coarse,expected,actual}.bin. No rows are rescaled or repaired.
"""

import argparse
import collections
import json
from pathlib import Path
import struct


def read(path):
    data = path.read_bytes()
    if len(data) < 8:
        raise ValueError('truncated PETSc binary: ' + str(path))
    cid, size = struct.unpack_from('>2i', data)
    if size < 0:
        raise ValueError('invalid size or unsupported 64-bit indices: ' + str(path))
    if cid in (1211214, 1211218):
        item, width = ('d', 8) if cid == 1211214 else ('i', 4)
        if len(data) != 8 + width * size:
            raise ValueError('unsupported scalar/index format or truncated file: ' + str(path))
        return struct.unpack_from('>' + str(size) + item, data, 8)
    if cid == 1211216:
        nr, nc, nz = struct.unpack_from('>3i', data, 4)
        if min(nr, nc, nz) < 0 or len(data) != 16 + 4*nr + 12*nz:
            raise ValueError('unsupported matrix format: ' + str(path))
        counts = struct.unpack_from('>' + str(nr) + 'i', data, 16)
        if min(counts, default=0) < 0 or sum(counts) != nz:
            raise ValueError('invalid row lengths: ' + str(path))
        cols = struct.unpack_from('>' + str(nz) + 'i', data, 16 + 4*nr)
        vals = struct.unpack_from('>' + str(nz) + 'd', data, 16 + 4*nr + 4*nz)
        if any(c < 0 or c >= nc for c in cols):
            raise ValueError('invalid column index: ' + str(path))
        rows, start = [], 0
        for count in counts:
            rows.append(list(zip(cols[start:start+count], vals[start:start+count])))
            start += count
        return {'shape': [nr, nc], 'nnz': nz, 'rows': rows}
    raise ValueError('unsupported PETSc object class: ' + str(cid))


def analyze(prefix, tolerance):
    def load(suffix):
        return read(Path(str(prefix) + '-' + suffix + '.bin'))
    mat = load('P')
    fine = set(load('fine-field1'))
    coarse = set(load('coarse-field1'))
    nr, nc = mat['shape']
    if any(i < 0 or i >= nr for i in fine) or any(i < 0 or i >= nc for i in coarse):
        raise ValueError('field indices outside matrix')
    histogram = collections.Counter()
    field_mix = []
    for i in sorted(fine):
        row = mat['rows'][i]
        histogram[round(sum(v for _, v in row), 10)] += 1
        if any(c not in coarse and abs(v) > tolerance for c, v in row):
            field_mix.append(i)
    modes = []
    for mode, label in ((0, 'constant_pressure'), (1, 'affine_pressure')):
        source, expected, actual = [load('mode%d-%s' % (mode, kind)) for kind in ('coarse','expected','actual')]
        if (len(source), len(expected), len(actual)) != (nc, nr, nr):
            raise ValueError('vector/matrix sizes differ')
        computed = [sum(v*source[c] for c, v in row) for row in mat['rows']]
        mismatches = [i for i in sorted(fine) if abs(computed[i]-expected[i]) > tolerance]
        worst = sorted(fine, key=lambda i: abs(computed[i]-expected[i]), reverse=True)[:5]
        max_error = max((abs(computed[i]-expected[i]) for i in fine), default=0)
        dump_error = max((abs(computed[i]-actual[i]) for i in range(nr)), default=0)
        modes.append({'mode': label, 'passed': max_error <= tolerance and dump_error <= tolerance,
                      'failed_pressure_rows': len(mismatches), 'max_error': max_error,
                      'matmult_vs_recorded_max_error': dump_error,
                      'worst': [{'row':i,'expected':expected[i],'computed':computed[i],
                                 'nonzero_columns': [[c,v] for c,v in mat['rows'][i] if abs(v)>tolerance]} for i in worst]})
    return {'schema_version':1,'scope':'independent-binary-transfer-audit','prefix':str(prefix),
            'format':'PETSc big-endian real-double / int32', 'shape':mat['shape'],'stored_nnz':mat['nnz'],
            'pressure_rows':len(fine),'pressure_columns':len(coarse),
            'pressure_row_sum_histogram':[{'sum':k,'rows':v} for k,v in sorted(histogram.items())],
            'cross_field_pressure_rows':field_mix,'modes':modes,
            'passed':not field_mix and bool(fine) and all(m['passed'] for m in modes)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prefix', type=Path)
    parser.add_argument('--tolerance', type=float, default=1e-10)
    args = parser.parse_args()
    if args.tolerance <= 0:
        parser.error('tolerance must be positive')
    result = analyze(args.prefix.resolve(), args.tolerance)
    print(json.dumps(result, indent=2, allow_nan=False))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
