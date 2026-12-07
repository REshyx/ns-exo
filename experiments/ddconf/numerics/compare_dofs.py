#!/usr/bin/env python3
"""Compare the same discrete field across MPI layouts by coordinates/component.

Inputs are the five PREFIX-{solution,x,y,z,component}.bin exports. These are
PETSc big-endian, real-double, 32-bit-index vector files from the pinned build.
This checks partition invariance; it makes no analytic-exactness claim.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct


LABELS = ('solution','x','y','z','component')


def read_vector(path):
    data = path.read_bytes()
    if len(data) < 8:
        raise ValueError('truncated PETSc vector: '+str(path))
    kind, size = struct.unpack_from('>ii',data)
    if kind != 1211214 or size < 0 or len(data) != 8+8*size:
        raise ValueError('expected real-double/32-bit PETSc vector: '+str(path))
    values = struct.unpack_from('>'+str(size)+'d',data,8)
    if not all(math.isfinite(value) for value in values):
        raise ValueError('nonfinite vector: '+str(path))
    return values


def keyed_dofs(prefix):
    paths = {label:Path(str(prefix)+'-'+label+'.bin') for label in LABELS}
    vectors = {label:read_vector(path) for label,path in paths.items()}
    if len({len(values) for values in vectors.values()}) != 1:
        raise ValueError('solution and DOF coordinate lengths differ: '+str(prefix))
    if not vectors['solution']:
        raise ValueError('empty discrete field: '+str(prefix))
    keyed = {}
    for row in zip(*(vectors[label] for label in LABELS)):
        value,x,y,z,component = row
        tag = round(component)
        if abs(component-tag) > 1.e-10 or tag not in (0,1,2,3):
            raise ValueError('invalid component tag: '+str(component))
        key = (tag,round(x,12),round(y,12),round(z,12))
        if key in keyed:
            raise ValueError('duplicate physical DOF key: '+str(key))
        keyed[key] = value
    identity = [{'path':str(path.resolve()),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
                for path in paths.values()]
    return keyed,identity


def compare(reference,actual,rtol,atol):
    missing,extra = reference.keys()-actual.keys(),actual.keys()-reference.keys()
    metrics = []
    passed = not missing and not extra
    for tag in range(4):
        keys = [key for key in reference.keys() & actual.keys() if key[0] == tag]
        error = max((abs(reference[key]-actual[key]) for key in keys),default=0.0)
        norm = max((abs(reference[key]) for key in keys),default=0.0)
        matches = all(abs(reference[key]-actual[key]) <= atol+rtol*max(abs(reference[key]),abs(actual[key])) for key in keys)
        metrics.append({'field_component':tag,'dofs':len(keys),'max_error':error,
                        'reference_max':norm,'passed':matches})
        passed = passed and matches
    return {'missing_dofs':len(missing),'extra_dofs':len(extra),'components':metrics,'passed':passed}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prefixes',type=Path,nargs='+',required=True)
    parser.add_argument('--experiment-id',choices=['E0','E2'],default='E0')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--rtol',type=float,default=1.e-10)
    parser.add_argument('--atol',type=float,default=1.e-12)
    args = parser.parse_args()
    if len(args.prefixes) < 2 or not math.isfinite(args.rtol+args.atol) or min(args.rtol,args.atol) < 0:
        parser.error('at least two layouts and nonnegative finite tolerances required')
    if args.output.exists():
        parser.error('refusing to overwrite comparison evidence: '+str(args.output))
    result = {'schema_version':1,'experiment_id':args.experiment_id,
              'scope':'partition-invariant-dof-comparison-pilot','passed':False,
              'coordinate_decimals':12,'rtol':args.rtol,'atol':args.atol,
              'limitations':['The fields must come from the same discrete problem or the same coarse nodal mode; this does not establish analytic exactness.']}
    try:
        datasets = [keyed_dofs(prefix) for prefix in args.prefixes]
        result['inputs'] = [{'prefix':str(prefix.resolve()),'dofs':len(dataset[0]),'files':dataset[1]}
                            for prefix,dataset in zip(args.prefixes,datasets)]
        result['comparisons'] = [{'reference':str(args.prefixes[0].resolve()),'actual':str(prefix.resolve()),
                                  **compare(datasets[0][0],dataset[0],args.rtol,args.atol)}
                                 for prefix,dataset in zip(args.prefixes[1:],datasets[1:])]
        result['passed'] = all(row['passed'] for row in result['comparisons'])
    except (OSError,ValueError,struct.error) as error:
        result['error'] = type(error).__name__+': '+str(error)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2,allow_nan=False)+'\n')
    print(json.dumps({'result':str(args.output.resolve()),'passed':result['passed']}))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
