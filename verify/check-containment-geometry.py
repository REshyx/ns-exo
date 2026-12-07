#!/usr/bin/env python3
"""Small independent Fraction all-tetrahedra oracle; no MPI or large inputs."""
import argparse
from fractions import Fraction as F
import hashlib
import itertools
import json
import math
from pathlib import Path
import random
import subprocess
import time

TOLERANCES=(1e-10,1e-8,1e-6)


def difference(a,b):return tuple(x-y for x,y in zip(a,b))
def determinant(a,b,c):
    return a[0]*(b[1]*c[2]-b[2]*c[1])-a[1]*(b[0]*c[2]-b[2]*c[0])+a[2]*(b[0]*c[1]-b[1]*c[0])


def oracle(cells,points):
    exact=[tuple(tuple(F(x) for x in p) for p in v) for v in cells]
    prepared=[]
    for v in exact:
        a,b,c=(difference(v[i],v[0]) for i in (1,2,3));d=determinant(a,b,c)
        if not d:raise ValueError('degenerate independent oracle cell')
        prepared.append((v[0],a,b,c,d))
    masks=[]
    for point in points:
        p=tuple(F(x) for x in point);mask=0
        for origin,a,b,c,d in prepared:
            q=difference(p,origin)
            n=[None,determinant(q,b,c),determinant(a,q,c),determinant(a,b,q)]
            n[0]=d-sum(n[1:])
            for i,t in enumerate(TOLERANCES):
                if all(v/d >= -F(t) for v in n):mask|=1<<i
            if mask==7:break
        masks.append(mask)
    return masks


def fixtures():
    unit=((0.,0.,0.),(1.,0.,0.),(0.,1.,0.),(0.,0.,1.))
    points=list(unit)+[(.25,.25,.25),(.5,.5,0.),(0.,.5,.5),(1.,1.,1.),(-1.,0.,0.)]
    for t in TOLERANCES:
        for x in (-t,math.nextafter(-t,-math.inf),math.nextafter(-t,math.inf)):
            points.extend([(x,0.,0.),(0.,x,0.),(0.,0.,x)])
        points.extend([(1.+1.5*t,-.5*t,-.5*t),(-.5*t,1.+1.5*t,-.5*t),(-.5*t,-.5*t,1.+1.5*t)])
    result=[dict(name='inclusive_faces_edges_vertices_and_expanded_corners',cells=[unit],points=points),
            dict(name='orientation_inverted_same_tetrahedron',cells=[(unit[1],unit[0],unit[2],unit[3])],points=points)]
    other=tuple((x+3.,y,z) for x,y,z in unit)
    result.append(dict(name='global_gaps_and_duplicate_cells',cells=[unit,other,unit],points=points+[(2.,0.,0.),(3.,.1,.1),(3.2,.2,.2)]))
    rng=random.Random(20261120)
    cells=[]
    for i in range(20):
        origin=(rng.uniform(-4,4),rng.uniform(-4,4),rng.uniform(-4,4))
        sx,sy,sz=(2.**rng.randint(-8,3) for _ in range(3))
        cell=(origin,(origin[0]+sx,origin[1],origin[2]),(origin[0]+sx/4,origin[1]+sy,origin[2]),(origin[0]-sx/8,origin[1]+sy/4,origin[2]+sz))
        cells.append(cell)
    random_points=[(rng.uniform(-6,6),rng.uniform(-6,6),rng.uniform(-6,6)) for _ in range(180)]
    random_points += [tuple(sum(v[k] for v in cell)/4 for k in range(3)) for cell in cells]
    result.append(dict(name='deterministic_sparse_global_mesh',cells=cells,points=random_points))
    for case in range(200):
        while True:
            v=tuple(tuple(rng.uniform(-5.,5.) for _ in range(3)) for _ in range(4))
            if abs(determinant(difference(v[1],v[0]),difference(v[2],v[0]),difference(v[3],v[0])))>.05:break
        boundary=list(v)+[tuple(sum(p[k] for p in v)/4 for k in range(3))]
        for t in TOLERANCES:
            boundary.append(tuple((1.+t)*v[0][k]-t*v[1][k] for k in range(3)))
            boundary.append(tuple((1.+1.5*t)*v[0][k]-.5*t*(v[1][k]+v[2][k]+v[3][k]) for k in range(3)))
        result.append(dict(name='full_mantissa_exact_boundary_%02d'%case,cells=[v],points=boundary))
    for scale in (2.**-350,2.**350):
        result.append(dict(name='finite_scaled_'+scale.hex(),cells=[tuple(tuple(x*scale for x in p) for p in unit)],points=[tuple(x*scale for x in p) for p in points]))
    thin=((0.,0.,0.),(1.,0.,1.),(0.,1.,1.),(.5,.5,1.+2.**-44))
    thin_points=[tuple(sum(cell[k]*weight for cell,weight in zip(thin,weights)) for k in range(3))
                 for weights in ((.25,.25,.25,.25),(.5,.5,0.,0.),(0.,.5,.5,0.),(0.,0.,0.,1.))]
    thin_points += [(rng.random(),rng.random(),rng.random()) for _ in range(30)]
    result.append(dict(name='near_dependent_requires_exact_tier',cells=[thin],points=thin_points))
    subnormal=2.**-1020
    result.append(dict(name='underflowed_volume_exact_dyadic',cells=[tuple(tuple(x*subnormal for x in p) for p in unit)],points=[tuple(x*subnormal for x in p) for p in points[:12]]))
    return result


def payload(cases):
    lines=[str(len(cases))]
    for item in cases:
        lines.append('%d %d'%(len(item['cells']),len(item['points'])))
        for cell in item['cells']:
            for point in cell:lines.append(' '.join(format(x,'.17g') for x in point))
        for point in item['points']:lines.append(' '.join(format(x,'.17g') for x in point))
    return ('\n'.join(lines)+'\n').encode()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--driver',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    assert not args.output.exists();cases=fixtures();request=payload(cases);started=time.monotonic()
    process=subprocess.run([str(args.driver)],input=request,capture_output=True,timeout=90)
    checks=[]
    if process.returncode!=0:raise RuntimeError(process.stderr.decode(errors='replace'))
    result=json.loads(process.stdout);assert result['kind']=='ns_exo_containment_geometry_fixture' and len(result['cases'])==len(cases)
    for item,actual in zip(cases,result['cases']):
        expected=oracle(item['cells'],item['points'])
        assert actual['indexed']==actual['all_pairs']==expected,item['name']
        assert all(value in (0,4,6,7) for value in expected)
        checks.append(dict(name=item['name'],passed=True,cells=len(item['cells']),points=len(item['points']),
                           indexed_predicate_pairs=actual['indexed_predicate_pairs'],indexed_exact_pairs=actual['indexed_exact_pairs'],
                           all_predicate_pairs=actual['all_predicate_pairs'],all_exact_pairs=actual['all_exact_pairs'],native_seconds=actual['native_seconds']))
    unit=cases[0]['cells'][0]
    bad=[dict(name='degenerate',cells=[(unit[0],unit[1],unit[2],unit[0])],points=[(.1,.1,.1)])]
    for item in bad:
        failed=subprocess.run([str(args.driver)],input=payload([item]),capture_output=True,timeout=30)
        assert failed.returncode==1 and b'degenerate_coarse_tetrahedron' in failed.stderr
        checks.append(dict(name=item['name']+'_precise_rejection',passed=True))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    value=dict(schema_version=1,kind='ns_exo_containment_geometry_small_controls',passed=True,
               scope='Independent exact Fraction all-cell synthetic differential, no native scheduler/MPI/large data',
               checks=checks,total_points=sum(len(v['points']) for v in cases),request_sha256=hashlib.sha256(request).hexdigest(),
               driver_sha256=hashlib.sha256(args.driver.read_bytes()).hexdigest(),wall_seconds=time.monotonic()-started,
               raw_native_result=result,actual_large_diagnostic=False,pde_qualified=False)
    args.output.write_bytes((json.dumps(value,indent=2,allow_nan=False)+'\n').encode())
    print(json.dumps(dict(passed=True,checks=len(checks),points=value['total_points'],wall_seconds=value['wall_seconds'])))


if __name__=='__main__':main()
