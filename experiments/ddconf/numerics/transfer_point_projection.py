#!/usr/bin/env python3
"""Small closed-output oracle: reconstruct projection from E pressure rows.

Existing coarse coordinate exports suffice. No MPI/new matrix/global-nearest
claim. This deliberately bounded CSR oracle is not the 37M streaming path.
"""
import argparse
import importlib.util
import math
from pathlib import Path
import struct
import time
import transfer_point_compare as points


def verify(group_path,prefix,max_bytes):
    started=time.monotonic();group=points.read(group_path)
    points.require(group.get('kind')=='ns_exo_transfer_point_group'and group.get('passed')is True,'Closed group required')
    canonical=group['canonical'];points.require(points.fingerprint(canonical['path'],max_bytes)==canonical,'Canonical stream drift')
    parser=Path(points.__file__).parents[3]/'verify/analyze-ddconf-transfer.py';spec=importlib.util.spec_from_file_location('projection_small_CSR',parser);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    names=[('matrix','-P.bin')]+[(level+'-'+name,'-'+level+'-'+name+'.bin')for level in('nonaffine','coarse-sample')for name in('x','y','z','component')]
    paths={name:Path(str(prefix)+suffix)for name,suffix in names};points.require(sum(p.stat().st_size for p in paths.values())<=max_bytes,'Small original CSR/coordinate bound')
    before={name:points.fingerprint(p,max_bytes)for name,p in paths.items()};matrix=module.read(paths['matrix']);fine=[module.read(paths['nonaffine-'+name])for name in('x','y','z','component')];coarse=[module.read(paths['coarse-sample-'+name])for name in('x','y','z','component')]
    points.require(all(len(a)==matrix['shape'][0]for a in fine)and all(len(a)==matrix['shape'][1]for a in coarse),'Coordinate matrix dimensions differ')
    records={}
    for raw in points.blocks(canonical['path']):
        xyz=struct.unpack_from('<3d',raw);key=tuple(round(v,12)for v in xyz);points.require(key not in records,'Rounded small-oracle key collision');records[key]=(xyz,struct.unpack_from('<d',raw,24)[0],raw[45])
    seen=set();max_distance_error=0.;max_sum_error=0.;projected=0;repaired=0
    for r,(x,y,z,component)in enumerate(zip(*fine)):
        if component!=3:continue
        key=tuple(round(v,12)for v in(x,y,z));points.require(key in records and key not in seen,'Missing/duplicate independent pressure point');seen.add(key);original,reported,flags=records[key]
        projected_xyz=[0.,0.,0.];weight_sum=0.
        for col,value in matrix['rows'][r]:
            points.require(math.isfinite(value),'Nonfinite E pressure weight')
            if value==0:continue
            points.require(coarse[3][col]==3,'Pressure E row contains nonzero velocity-column weight')
            weight_sum+=value
            for d in range(3):points.require(math.isfinite(coarse[d][col]),'Nonfinite coarse coordinate');projected_xyz[d]+=value*coarse[d][col]
        distance=math.sqrt(sum((a-b)**2 for a,b in zip(projected_xyz,original)));error=abs(distance-reported);max_distance_error=max(max_distance_error,error);max_sum_error=max(max_sum_error,abs(weight_sum-1))
        scale=max([1.,reported,*map(abs,original),*map(abs,projected_xyz)])
        points.require(abs(weight_sum-1)<=1e-10 and error<=1e-10*scale,'Actual E pressure row does not reconstruct captured projection distance')
        points.require(bool(flags&8)==(reported>1e-12),'Projected flag/displacement mismatch')
        if flags&4:points.require(reported==0 and distance<=1e-10*scale,'Repaired point not corroborated by E pressure-coordinate action');repaired+=1
        projected+=bool(flags&8)
    points.require(len(seen)==len(records),'Not all original owner points have an independent pressure row')
    points.require(projected==group['counts']['projected_vertices']and repaired==group['counts']['repaired'],'Derived point totals differ')
    points.require(before=={name:points.fingerprint(p,max_bytes)for name,p in paths.items()},'Closed CSR/coordinate exports changed')
    return dict(schema_version=1,kind='ns_exo_small_transfer_projection_from_CSR',passed=True,point_count=len(seen),projected=projected,repaired=repaired,max_distance_error=max_distance_error,max_pressure_row_sum_error=max_sum_error,group=points.fingerprint(group_path),original_exports=before,wall_seconds=time.monotonic()-started,
                limitations=['Uses existing pressure coordinate fields and actual stored E only; no new matrix or MPI.','Small-oracle join round12 with full original coordinate payload retained.','Does not identify a responder/candidate query independently or prove global nearest/outside.','No analytic affine/PDE/performance qualification is inferred.'])


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--group',type=Path,required=True);p.add_argument('--csr-prefix',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--max-bytes',type=int,default=16*1024**2);a=p.parse_args();points.require(0<a.max_bytes<=64*1024**2,'Small finite oracle cap')
    try:result=verify(a.group,a.csr_prefix,a.max_bytes)
    except (OSError,ValueError,KeyError,TypeError,struct.error)as error:result=dict(kind='ns_exo_small_transfer_projection_from_CSR',passed=False,error=type(error).__name__+': '+str(error),scope='Closed originals retained')
    points.save(a.output,result);print({'passed':result['passed']});return 0 if result['passed']else 1


if __name__=='__main__':raise SystemExit(main())
