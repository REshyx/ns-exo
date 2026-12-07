#!/usr/bin/env python3
"""Independent local NumPy/Fraction replay of closed ARM small-native records.

The compute node needs only the C++ netCDF reader and frozen stdlib wrapper.
This separate reference requires already available NumPy/netCDF4; it installs
nothing and never executes an ARM binary on the local host.
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import time

import netCDF4
import numpy as np

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('global_netcdf_independent_reference',HERE/'check-global-containment-netcdf.py')
reference=importlib.util.module_from_spec(spec);spec.loader.exec_module(reference)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--archive',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    assert not args.output.exists();started=time.monotonic();index=json.loads((args.archive/'index.json').read_text());lookup={x['remote_path']:x for x in index['files']}
    assert len(lookup)==len(index['files'])
    for pin in lookup.values():
        data=(args.archive/pin['relative_path']).read_bytes();assert len(data)==pin['bytes'] and hashlib.sha256(data).hexdigest()==pin['sha256']
    def local(path):return args.archive/lookup[path]['relative_path']
    def read(path):return json.loads(local(path).read_text())
    B='/home/share/nsls_chenrl/ns-exo-port-20261119';sdk=B+'/ddconf-global-containment-dev-20261120/sdk-001';S=sdk+'/ns-exo';A=B+'/campaigns/ddconf-large-stabmetric-v1-20261120/ns-exo'
    build=read(S+'/build/containment-001/build.json');assert build['passed'] and build['source']['commit']=='2f25af228b826767ff72f2d5606ce8741e98e712'
    fine=A+'/geometry/y30/fine.e';assert lookup[fine]['sha256']=='53db875f354bdc01ffe1258b5ac4452e421d26d119289ff862aa89df0ac702e5'
    points,_=reference.load(local(fine),False);assert len(points)==2176 and np.isfinite(points).all();runs=[]
    for name in ('coarse-off','coarse-on'):
        coarse=A+'/geometry/y30/'+name+'.e';coarse_points,cells=reference.load(local(coarse));vertices=coarse_points[cells]
        records={};streams={}
        for mode in ('indexed','all-pairs'):
            root=sdk+'/y30-native-001/'+name+'-'+mode;execution=read(root+'/execution.json');raw=read(root+'/products/result.json')
            assert execution['passed'] and execution['source_input_library_closure_passed'] and execution['execution']['passed'] and execution['execution']['cleanup']['passed'] and execution['execution']['cleanup']['remaining_running']==[]
            assert raw['passed'] and raw['fine_node_records']==len(points) and raw['coarse_tetrahedra']==len(cells) and raw['tolerances']==list(reference.exact.TOLERANCES) and raw['reader_handles_closed']
            assert execution['actual_child_libnetcdf']['sha256']==build['dependencies']['actual_libnetcdf']['sha256']
            masks=np.frombuffer(local(root+'/products/membership.bin').read_bytes(),dtype=np.uint8);assert len(masks)==len(points) and np.isin(masks,[0,4,6,7]).all()
            for i,row in enumerate(raw['containment']):assert row['inside']==np.count_nonzero(masks&(1<<i)) and row['inside']+row['outside']==len(points)
            assert [v['sha256'] for v in execution['inputs_before']]==[lookup[fine]['sha256'],lookup[coarse]['sha256']]==[v['sha256'] for v in execution['inputs_after']]
            records[mode]=dict(raw_result=dict(path=root+'/products/result.json',**{k:lookup[root+'/products/result.json'][k] for k in ('bytes','sha256')}),
                membership=dict(path=root+'/products/membership.bin',**{k:lookup[root+'/products/membership.bin'][k] for k in ('bytes','sha256')}),
                containment=raw['containment'],work=raw['work'],timing=raw['timing'],max_rss_bytes=raw['max_rss_bytes'])
            streams[mode]=masks
        assert np.array_equal(streams['indexed'],streams['all-pairs'])
        masks=streams['indexed'];expected,best=reference.full_pair_oracle(points,vertices);disagreements=np.flatnonzero(masks!=expected);assert len(disagreements)<=64
        resolved=[]
        if len(disagreements):
            exact=reference.exact.oracle(vertices.tolist(),points[disagreements].tolist());assert exact==masks[disagreements].tolist()
            resolved=[dict(node_id_one_based=int(i+1),xyz=points[i].tolist(),numpy_mask=int(expected[i]),fraction_mask=int(mask),float_best_min_barycentric=float(best[i])) for i,mask in zip(disagreements,exact)]
        selected=[]
        for mask in (0,4,6,7):selected.extend(np.flatnonzero(masks==mask)[:4].tolist())
        assert reference.exact.oracle(vertices.tolist(),points[selected].tolist())==masks[selected].tolist()
        runs.append(dict(case=name,fine_nodes=len(points),coarse_cells=len(cells),numpy_full_pairs=len(points)*len(cells),
                         exact_sample_node_ids_one_based=[i+1 for i in selected],float_disagreements_resolved_exactly=resolved,records=records))
    value=dict(schema_version=1,kind='ns_exo_global_containment_closed_small_reference',passed=True,
               scope='Closed ARM native indexed and no-bbox records independently checked by local full NumPy pairs and Fraction',
               native_source_commit=build['source']['commit'],native_binary=build['binary'],native_build_file_sha256=lookup[S+'/build/containment-001/build.json']['sha256'],
               numpy=np.__version__,netCDF4=netCDF4.__version__,python_netcdf_library=netCDF4.getlibversion(),runs=runs,
               archive_files=len(lookup),archive_bytes=sum(v['bytes'] for v in lookup.values()),wall_seconds=time.monotonic()-started,
               actual_large_diagnostic=False,native_projection_point_identity_compared=False,pde_qualified=False,performance_qualified=False)
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_bytes((json.dumps(value,indent=2,allow_nan=False)+'\n').encode())
    print(json.dumps(dict(passed=True,wall_seconds=value['wall_seconds'],cases=[dict(case=v['case'],numpy_pairs=v['numpy_full_pairs'],disagreements=len(v['float_disagreements_resolved_exactly'])) for v in runs])))


if __name__=='__main__':main()
