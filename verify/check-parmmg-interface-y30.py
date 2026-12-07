#!/usr/bin/env python3
"""Local NetCDF/NumPy oracle on real small input; no remesher or MPI execution."""
import argparse
from collections import defaultdict
import importlib.util
from itertools import combinations
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('interface_counter', ROOT/'experiments/ddconf/parmmg_interface_audit.py')
audit = importlib.util.module_from_spec(spec); spec.loader.exec_module(audit)


def main():
    import netCDF4
    import numpy as np
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--mesh',type=Path,required=True);p.add_argument('--boundary',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    assert args.mesh.stat().st_size<16*1024**2
    with netCDF4.Dataset(args.mesh) as ds:
        if 'coord' in ds.variables:
            xyz=np.asarray(ds['coord'][:],dtype=float).T
        else:xyz=np.column_stack([ds[name][:] for name in ('coordx','coordy','coordz')])
        blocks=sorted((name for name in ds.variables if name.startswith('connect')),key=lambda x:int(x[7:]))
        conn=np.vstack([ds[name][:] for name in blocks]).astype('int64')-1
        assert conn.shape[1]==4 and len(conn)<=20000 and len(xyz)<=20000 and np.isfinite(xyz).all()
        # Exodus TET4 side table; orientation is irrelevant to incidence keys.
        sides=np.array([(0,1,3),(1,2,3),(0,3,2),(0,2,1)])
        labels={}
        for i,marker in enumerate(ds['ss_prop1'][:],1):
            elements=np.asarray(ds['elem_ss%d'%i][:],dtype='int64')-1
            side_ids=np.asarray(ds['side_ss%d'%i][:],dtype='int64')-1
            assert np.all((elements>=0)&(elements<len(conn))) and np.all((side_ids>=0)&(side_ids<4))
            for element,side in zip(elements,side_ids):
                face=tuple(sorted(map(int,conn[element,sides[side]])))
                assert face not in labels or labels[face]==int(marker)
                labels[face]=int(marker)
    boundary=json.loads(args.boundary.read_bytes());assert boundary['mesh_length_unit']=='cm'
    essential=sorted(x['id'] for name in ('inlets','walls') for x in boundary[name])
    flat_faces=np.sort(conn[:,sides].reshape(-1,3),axis=1)
    unique_faces,inverse,incidences=np.unique(flat_faces,axis=0,return_inverse=True,return_counts=True)
    assert np.all((incidences==1)|(incidences==2))
    assert {tuple(map(int,f)) for f in unique_faces[incidences==1]}==set(labels)
    centres=xyz[conn].mean(axis=1)
    order=np.lexsort((np.arange(len(conn)),centres[:,2],centres[:,1],centres[:,0]))
    rows=[]
    for ranks in (1,2,4):
        owners=np.empty(len(conn),dtype='int64');owners[order]=(np.arange(len(conn))*ranks)//len(conn)
        minimum=np.full(len(unique_faces),ranks,dtype='int64');maximum=np.full(len(unique_faces),-1,dtype='int64')
        np.minimum.at(minimum,inverse,np.repeat(owners,4));np.maximum.at(maximum,inverse,np.repeat(owners,4))
        interface=unique_faces[(incidences==2)&(minimum!=maximum)]
        interface_vertices=set(map(int,np.unique(interface)))
        interface_edges={tuple(sorted(map(int,e))) for f in interface for e in combinations(f,2)}
        face_owner={tuple(map(int,f)):int(o) for f,o,count in zip(unique_faces,minimum,incidences) if count==1}
        records=[]
        for rank in range(ranks):
            cells=conn[owners==rank];used=set(map(int,np.unique(cells)))
            records.append(dict(schema_version=1,kind='ns_exo_parmmg_interface_rank_snapshot',rank=rank,ranks=ranks,phase='before',
                vertices=[dict(id=v,global_id=v,xyz=xyz[v].tolist()) for v in sorted(used)],
                cells=[dict(vertices=list(map(int,c)),owned=True,owner=rank) for c in cells],
                face_labels=[dict(vertices=list(f),value=m) for f,m in labels.items() if face_owner[f]==rank],
                essential_face_ids=essential,measured_p1_dofs=None))
        measured=audit.assemble(records)
        assert measured['counts']['owned_tetrahedra']==len(conn) and measured['counts']['vertices']==len(xyz)
        assert measured['counts']['faces']==len(unique_faces) and measured['counts']['partition_faces']==len(interface)
        assert measured['counts']['partition_vertices']==len(interface_vertices) and measured['counts']['partition_edges']==len(interface_edges)
        assert measured['counts']['boundary_faces']==len(labels)
        rows.append(dict(ranks=ranks,passed=True,counts=measured['counts']))
    a=xyz[conn[:,1]]-xyz[conn[:,0]];b=xyz[conn[:,2]]-xyz[conn[:,0]];c=xyz[conn[:,3]]-xyz[conn[:,0]]
    independent_volume=float(np.sum(np.abs(np.einsum('ij,ij->i',a,np.cross(b,c))))/6)
    assert all(abs(r['counts']['total_volume']-independent_volume)<=1e-12*max(1,independent_volume) for r in rows)
    result=dict(schema_version=1,kind='ns_exo_parmmg_real_small_input_counter_controls',passed=True,
        scope='Independent NumPy original-node-ID incidence versus coordinate-key counter;synthetic deterministic rank ownership on real input',
        inputs=[audit.fingerprint(args.mesh),audit.fingerprint(args.boundary)],rows=rows,independent_volume=independent_volume,
        computed_P1_DOF_is_not_PETSc_measured=True,actual_ParMETIS_partition=False,actual_parmmg_executed=False,actual_mpi_executed=False,pde_qualified=False,performance_qualified=False,
        source_files=[audit.fingerprint(__file__),audit.fingerprint(audit.__file__)],libraries=dict(numpy=np.__version__,netCDF4=netCDF4.__version__))
    with args.output.open('x',encoding='utf-8') as stream:json.dump(result,stream,indent=2,allow_nan=False);stream.write('\n')
    print(json.dumps(dict(passed=True,rows=[dict(ranks=r['ranks'],partition_faces=r['counts']['partition_faces'],partition_edges=r['counts']['partition_edges'],partition_vertices=r['counts']['partition_vertices']) for r in rows],original_tets=len(conn),vertices=len(xyz))))


if __name__=='__main__':main()
