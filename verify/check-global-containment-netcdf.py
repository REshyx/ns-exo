#!/usr/bin/env python3
"""Fresh small NetCDF/y30 all-pairs differential; never a large-data runner."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import time

import netCDF4
import numpy as np

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('independent_fraction_containment',HERE/'check-containment-geometry.py')
exact=importlib.util.module_from_spec(spec);spec.loader.exec_module(exact)


def fp(path):
    data=path.read_bytes();return dict(path=str(path.resolve()),bytes=len(data),sha256=hashlib.sha256(data).hexdigest())


def load(path,cells=True):
    with netCDF4.Dataset(path) as dataset:
        dataset.set_auto_maskandscale(False)
        points=np.column_stack([dataset.variables['coord'+k][:] for k in 'xyz']) if 'coordx' in dataset.variables else np.asarray(dataset.variables['coord'][:]).T
        tetrahedra=[]
        if cells:
            for b in range(1,len(dataset.dimensions['num_el_blk'])+1):
                value=dataset.variables['connect%d'%b];assert np.shape(value)[1]==4
                tetrahedra.append(np.asarray(value[:],dtype=np.int64)-1)
    return np.asarray(points,dtype=np.float64),np.concatenate(tetrahedra) if cells else None


def full_pair_oracle(points,vertices):
    inverse=np.linalg.inv(np.transpose(vertices[:,1:]-vertices[:,:1],(0,2,1)))
    best=np.full(len(points),-np.inf)
    for start in range(0,len(points),128):
        relative=points[start:start+128,None,:]-vertices[None,:,0,:]
        weights=np.einsum('tij,ptj->pti',inverse,relative)
        minimum=np.minimum(1.-weights.sum(axis=2),weights.min(axis=2))
        best[start:start+len(relative)]=minimum.max(axis=1)
    result=np.zeros(len(points),dtype=np.uint8)
    for i,t in enumerate(exact.TOLERANCES):result|=(best>=-t).astype(np.uint8)<<i
    return result,best


def execute(driver,fine,coarse,nodes,cells,output,all_pairs=False):
    argv=[str(driver),'--fine',str(fine),'--coarse',str(coarse),'--output',str(output),
          '--coordinate-units','cm','--expected-fine-nodes',str(nodes),'--expected-coarse-cells',str(cells),
          '--max-predicate-pairs','50000000','--chunk-nodes','128','--leaf-size','16']
    if all_pairs:argv.append('--all-pairs')
    started=time.monotonic();p=subprocess.run(argv,capture_output=True,timeout=180)
    output.parent.joinpath(output.name+'-stdout.txt').write_bytes(p.stdout);output.parent.joinpath(output.name+'-stderr.txt').write_bytes(p.stderr)
    assert p.returncode==0,p.stderr.decode(errors='replace')
    value=json.loads((output/'result.json').read_text());assert value['passed'] and value['reader_handles_closed'] and value['coordinate_units_declared']=='cm'
    masks=np.frombuffer((output/'membership.bin').read_bytes(),dtype=np.uint8)
    assert len(masks)==nodes and np.isin(masks,[0,4,6,7]).all()
    for i,row in enumerate(value['containment']):assert row['inside']==np.count_nonzero(masks&(1<<i)) and row['inside']+row['outside']==nodes
    return dict(argv=argv,raw=fp(output/'result.json'),membership=fp(output/'membership.bin'),result=value,wall_seconds=time.monotonic()-started),masks


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--driver',type=Path,required=True);p.add_argument('--input-root',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    assert not args.output.exists();args.output.mkdir(parents=True);driver=args.driver.resolve(strict=True)
    fine=(args.input_root/'fine.e').resolve(strict=True);points,_=load(fine,False)
    assert len(points)<=100000 and np.isfinite(points).all()
    runs=[]
    for name in ('coarse-off','coarse-on'):
        coarse=(args.input_root/(name+'.e')).resolve(strict=True);coarse_points,cells=load(coarse)
        assert len(cells)<=20000 and len(points)*len(cells)<=50000000 and cells.min()>=0 and cells.max()<len(coarse_points)
        before=[fp(fine),fp(coarse)];vertices=coarse_points[cells]
        indexed,imask=execute(driver,fine,coarse,len(points),len(cells),args.output/(name+'-indexed'))
        exhaustive,emask=execute(driver,fine,coarse,len(points),len(cells),args.output/(name+'-all-pairs'),True)
        assert np.array_equal(imask,emask),'Candidate-index and no-bbox all-cell-list classifications differ'
        independent,best=full_pair_oracle(points,vertices);different=np.flatnonzero(imask!=independent)
        assert len(different)<=64,'Too many inverse-oracle disagreements: investigate, never relax the predicate'
        resolved=[]
        if len(different):
            reference=exact.oracle(vertices.tolist(),points[different].tolist())
            assert reference==imask[different].tolist(),'Independent exact Fraction oracle disagrees'
            resolved=[dict(node_id_one_based=int(i+1),xyz=points[i].tolist(),numpy_mask=int(independent[i]),exact_mask=int(mask),best_float_min_barycentric=float(best[i])) for i,mask in zip(different,reference)]
        selected=[]
        for mask in (0,4,6,7):selected.extend(np.flatnonzero(imask==mask)[:4].tolist())
        if selected:assert exact.oracle(vertices.tolist(),points[selected].tolist())==imask[selected].tolist()
        assert before==[fp(fine),fp(coarse)],'Small raw input changed'
        runs.append(dict(case=name,fine=before[0],coarse=before[1],fine_node_records=len(points),coarse_cells=len(cells),
                         literal_numpy_all_pairs_tested=len(points)*len(cells),numpy_disagreements_exactly_resolved=resolved,
                         fraction_sample_node_ids_one_based=[i+1 for i in selected],indexed=indexed,all_pairs=exhaustive))
    result=dict(schema_version=1,kind='ns_exo_global_containment_small_netcdf_differential',passed=True,
                scope='Fresh small y30 indexed/no-bbox/native/independent NumPy all-pairs plus exact Fraction samples',
                driver=fp(driver),numpy=np.__version__,netCDF4=netCDF4.__version__,runs=runs,actual_large_diagnostic=False,pde_qualified=False)
    (args.output/'validation.json').write_bytes((json.dumps(result,indent=2,allow_nan=False)+'\n').encode())
    print(json.dumps(dict(passed=True,cases=[dict(case=v['case'],nodes=v['fine_node_records'],cells=v['coarse_cells'],
                     indexed_seconds=v['indexed']['result']['timing']['fine_read_classify_and_write_seconds'],
                     predicate_pairs=v['indexed']['result']['work']['predicate_pairs'],exact_pairs=v['indexed']['result']['work']['exact_pairs']) for v in runs])))


if __name__=='__main__':main()
