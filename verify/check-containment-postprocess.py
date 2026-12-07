#!/usr/bin/env python3
"""Small synthetic creation/ARM execution and independent local NumPy replay.

NumPy/netCDF4 are needed only for make-fixtures and compare, never by the native
build, run-fixtures, or production stdlib wrapper.  No packages are installed.
"""
import argparse
import copy
import hashlib
import itertools
import json
from pathlib import Path
import shlex
import shutil
import struct
import sys
from fractions import Fraction as F

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'experiments/ddconf'))
import global_containment as common


def require(value,message):
    if not value:raise ValueError(message)


def fp(path):return common.fingerprint(path)


def make(args):
    import netCDF4
    import numpy as np
    require(not args.output.exists(),'Fresh fixture directory required');args.output.mkdir(parents=True)
    points=np.array(list(itertools.product((0.,.5,1.),repeat=3)))
    index={tuple(p):k for k,p in enumerate(points)};cells=[]
    for lower in itertools.product((0.,.5),repeat=3):
        for permutation in itertools.permutations(range(3)):
            q=list(lower);tet=[index[tuple(q)]]
            for axis in permutation:q=q.copy();q[axis]+=.5;tet.append(index[tuple(q)])
            p=points[tet]
            if np.linalg.det(p[1:]-p[0])<0:tet[0],tet[1]=tet[1],tet[0]
            cells.append(tet)
    cells=np.array(cells,dtype=np.int64)
    # Assign labels geometrically from all exposed faces, independently of the
    # C++ SideSet join.  The local-side table here is Exodus' documented TET4.
    local_sides=((0,1,3),(1,2,3),(0,3,2),(0,2,1));owners={}
    for element,tet in enumerate(cells,1):
        for side,pattern in enumerate(local_sides,1):
            face=tuple(int(tet[k]) for k in pattern);owners.setdefault(tuple(sorted(face)),[]).append((element,side,face))
    groups={11:[],21:[],101:[],102:[]};expected=np.zeros(len(points),dtype=np.uint8)
    for owner in owners.values():
        if len(owner)!=1:continue
        element,side,face=owner[0];xyz=points[list(face)]
        role=11 if np.all(xyz[:,0]==0) else 101 if np.all(xyz[:,0]==1) else 21
        groups[role].append((element,side));expected[list(face)]|={11:1,21:2,101:4}[role]
    # Explicit cross-label face overlap to exercise inclusive/triple classes.
    groups[102]=[groups[11][0]]
    first=cells[groups[102][0][0]-1];extra=[int(first[k]) for k in local_sides[groups[102][0][1]-1]];expected[extra]|=4
    roles=[(11,'inlet','inlet1'),(21,'wall','wall'),(101,'outlet','outlet1'),(102,'outlet','outlet2')]
    role_text='NS_EXO_BOUNDARY_ROLES_V1\n'+''.join(f'{i} {role} {json.dumps(name)}\n' for i,role,name in roles)
    (args.output/'roles.txt').write_text(role_text,newline='\n')
    masks=bytes((0,4,6,7)[k%4] for k in range(len(points)));(args.output/'membership.bin').write_bytes(masks)
    (args.output/'expected-role-mask.bin').write_bytes(expected.tobytes())
    def write(path,multiblock=False,split=False):
        with netCDF4.Dataset(path,'w',format='NETCDF3_64BIT_OFFSET') as f:
            for name,n in [('num_dim',3),('num_nodes',len(points)),('num_elem',len(cells)),('num_side_sets',4),('len_name',33),('num_el_blk',2 if multiblock else 1)]:f.createDimension(name,n)
            if split:
                for d,axis in enumerate('xyz'):f.createVariable('coord'+axis,'f8',('num_nodes',))[:]=points[:,d]
            else:f.createVariable('coord','f8',('num_dim','num_nodes'))[:]=points.T
            chunks=np.array_split(cells,2) if multiblock else [cells]
            for k,block in enumerate(chunks,1):
                f.createDimension('num_el_in_blk'+str(k),len(block));f.createDimension('num_nod_per_el'+str(k),4)
                v=f.createVariable('connect'+str(k),'i4',('num_el_in_blk'+str(k),'num_nod_per_el'+str(k)));v.elem_type='TET4';v[:]=block+1
            f.createVariable('ss_prop1','i4',('num_side_sets',))[:]=[x[0] for x in roles]
            names=f.createVariable('ss_names','S1',('num_side_sets','len_name'));raw=np.zeros((4,33),dtype='S1')
            for k,(_,_,name) in enumerate(roles):raw[k,:len(name)]=np.frombuffer(name.encode(),dtype='S1')
            names[:]=raw
            for k,(id,_,_) in enumerate(roles,1):
                f.createDimension('num_side_ss'+str(k),len(groups[id]))
                f.createVariable('elem_ss'+str(k),'i4',('num_side_ss'+str(k),))[:]=[x[0] for x in groups[id]]
                f.createVariable('side_ss'+str(k),'i4',('num_side_ss'+str(k),))[:]=[x[1] for x in groups[id]]
    positives=[]
    for name,multi,split in [('unit',False,False),('multi-block',True,False),('split-coordinates',False,True)]:
        write(args.output/(name+'.e'),multi,split);positives.append(dict(name=name,mesh=name+'.e',roles='roles.txt',membership='membership.bin',nodes=len(points),cells=len(cells)))
    negatives=[]
    for name,variable,value,error in [('bad-side','side_ss1',5,'side_number_out_of_range'),('bad-element','elem_ss1',len(cells)+1,'side_set_cell_id_out_of_range'),
                                      ('bad-connectivity','connect1',len(points)+1,'connectivity_node_id_out_of_range')]:
        path=args.output/(name+'.e');shutil.copyfile(args.output/'unit.e',path)
        with netCDF4.Dataset(path,'r+') as f:
            if variable=='connect1':f[variable][0,0]=value
            else:f[variable][0]=value
        negatives.append(dict(name=name,mesh=path.name,roles='roles.txt',membership='membership.bin',nodes=len(points),cells=len(cells),error=error))
    path=args.output/'negative-volume.e';shutil.copyfile(args.output/'unit.e',path)
    with netCDF4.Dataset(path,'r+') as f:row=f['connect1'][0,:].copy();row[[0,1]]=row[[1,0]];f['connect1'][0,:]=row
    negatives.append(dict(name='negative-volume',mesh=path.name,roles='roles.txt',membership='membership.bin',nodes=len(points),cells=len(cells),error='nonpositive_or_nonfinite_tetrahedron_volume'))
    path=args.output/'duplicate-face.e';shutil.copyfile(args.output/'unit.e',path)
    with netCDF4.Dataset(path,'r+') as f:f['elem_ss1'][1]=f['elem_ss1'][0];f['side_ss1'][1]=f['side_ss1'][0]
    negatives.append(dict(name='duplicate-face',mesh=path.name,roles='roles.txt',membership='membership.bin',nodes=len(points),cells=len(cells),error='duplicate_same_sideset_face_reference'))
    for name,data,error in [('bad-membership',bytes([2])+masks[1:],'invalid_or_nonmonotone_membership_mask'),('short-membership',masks[:-1],'membership_length_mismatch')]:
        (args.output/(name+'.bin')).write_bytes(data);negatives.append(dict(name=name,mesh='unit.e',roles='roles.txt',membership=name+'.bin',nodes=len(points),cells=len(cells),error=error))
    for name,text,error in [('bad-role-name',role_text.replace('"inlet1"','"wrong"'),'side_set_id_name_not_in_explicit_boundary_roles'),
                           ('malformed-role',role_text+'999 inlet\n','malformed_explicit_role_file')]:
        (args.output/(name+'.txt')).write_text(text,newline='\n');negatives.append(dict(name=name,mesh='unit.e',roles=name+'.txt',membership='membership.bin',nodes=len(points),cells=len(cells),error=error))
    negatives.append(dict(positives[0],name='workspace-cap',max_work_bytes=1,error='declared_workspace_budget_exceeded'))
    common.save(args.output/'fixtures.json',dict(schema_version=1,kind='ns_exo_containment_postprocess_synthetic_fixtures',positive=positives,negative=negatives,
        scope='Synthetic N27 T48 only, no physical PDE',numpy=np.__version__,netCDF4=netCDF4.__version__))
    return dict(passed=True,positive=len(positives),negative=len(negatives))


def execute(args):
    spec=common.read(args.fixtures/'fixtures.json');require(not args.output.exists(),'Fresh actual fixture outputs required');args.output.mkdir(parents=True)
    checks=[]
    for row in spec['positive']+spec['negative']:
        require(row['nodes']<=10000 and row['cells']<=50000,'Bounded actual small fixtures only');mesh=(args.fixtures/row['mesh']).resolve();require(mesh.stat().st_size<=4*1024*1024,'Bounded small fixture bytes only')
        target=args.output/row['name'];target.mkdir();command=[str(args.driver.resolve()),'--fine',str(mesh),'--membership',str((args.fixtures/row['membership']).resolve()),
            '--roles',str((args.fixtures/row['roles']).resolve()),'--output',str(target/'products'),'--coordinate-units','cm','--expected-nodes',str(row['nodes']),
            '--expected-cells',str(row['cells']),'--max-work-bytes',str(row.get('max_work_bytes',536870912)),'--chunk-cells','65536']
        observed=common.owned(command,ROOT,target/'process.log',30)
        require(observed['cleanup']['passed'] and not observed['cleanup']['remaining_running'] and observed['error'] is None,'Fixture startup/runtime cleanup failure')
        if 'error' in row:
            require(observed['exit_code']==1 and not (target/'products/result.json').exists(),'Expected data refusal not preserved')
            failure=common.read(target/'products/failure.json');require(failure['kind']=='ns_exo_containment_postprocess_failure' and failure['error']==row['error'],'Unexpected negative reason')
        else:
            require(observed['passed'],'Actual positive fixture failed');value=common.read(target/'products/result.json')
            require(value['passed'] and value['fine_nodes']==row['nodes'] and value['fine_tetrahedra']==row['cells'],'Actual fixture coverage differs')
        common.save(target/'execution.json',observed);checks.append(dict(name=row['name'],passed=True,expected_error=row.get('error'),original_exit_code=observed['exit_code'],execution=fp(target/'execution.json')))
    value=dict(schema_version=1,kind='ns_exo_containment_postprocess_actual_small_controls',passed=True,driver=fp(args.driver),checks=checks,
               actual_native_queries=0,actual_submissions=0,pde_qualified=False)
    common.save(args.output/'validation.json',value);return dict(passed=True,checks=len(checks))


def compare(args):
    import netCDF4
    import numpy as np
    raw=common.read(args.products/'result.json');roles={int(line[0]):(line[1],line[2]) for line in [shlex.split(x) for x in args.roles.read_text().splitlines()[1:]]}
    with netCDF4.Dataset(args.input) as f:
        f.set_auto_maskandscale(False);points=f['coord'][:].T.copy() if 'coord' in f.variables else np.column_stack([f['coord'+d][:] for d in 'xyz'])
        cells=np.concatenate([f['connect'+str(k+1)][:] for k in range(len(f.dimensions['num_el_blk']))]).astype(np.int64)-1
        labels=np.zeros(len(points),dtype=np.uint8);face_nodes=((0,1,3),(1,2,3),(0,3,2),(0,2,1))
        for k,setid in enumerate(f['ss_prop1'][:],1):
            role,_=roles[int(setid)];bit={'inlet':1,'wall':2,'outlet':4}[role]
            for element,side in zip(f['elem_ss'+str(k)][:],f['side_ss'+str(k)][:]):labels[cells[int(element)-1,list(face_nodes[int(side)-1])]]|=bit
    tetra=points[cells];volumes=np.linalg.det(tetra[:,1:,:]-tetra[:,0,None,:])/6
    require(np.all(volumes>0),'Independent original volumes not positive');weights=np.zeros(len(points));np.add.at(weights,cells.ravel(),np.repeat(volumes/4,4))
    actual_labels=np.fromfile(args.products/'boundary-role-mask.bin',dtype=np.uint8);actual_weights=np.fromfile(args.products/'p1-lumped-volume-f64le.bin',dtype='<f8')
    require(np.array_equal(labels,actual_labels),'Independent all-node role mask differs');np.testing.assert_allclose(actual_weights,weights,rtol=2e-12,atol=1e-16)
    if args.expected_labels:require(np.array_equal(labels,np.fromfile(args.expected_labels,dtype=np.uint8)),'Synthetic geometric label oracle differs')
    membership=np.fromfile(args.membership,dtype=np.uint8);require(len(membership)==len(points),'Original membership coverage differs')
    def audit_stats(stats,selected):
        require(stats['nodes']==int(selected.sum()),'Independent label count differs')
        require(abs(stats['lumped_volume_cm3']-float(weights[selected].sum()))<=2e-12*max(float(volumes.sum()),1.),'Independent lumped role volume differs')
        for t,row in enumerate(stats['outside']):
            outside=selected&((membership&(1<<t))==0);require(row['nodes']==int(outside.sum()),'Independent outside node count differs')
            require(abs(row['lumped_volume_cm3']-float(weights[outside].sum()))<=2e-12*max(float(volumes.sum()),1.),'Independent outside weight differs')
    for mask,row in enumerate(raw['exclusive_categories']):audit_stats(row['statistics'],labels==mask)
    selectors={'all':np.ones(len(points),dtype=bool),'labelled_boundary':labels!=0,'internal_unlabelled':labels==0}
    for name,mask in [('inlet',1),('wall',2),('outlet',4),('inlet_and_wall',3),('inlet_and_outlet',5),('wall_and_outlet',6),('inlet_and_wall_and_outlet',7)]:selectors[name]=(labels&mask)==mask
    for name,selected in selectors.items():audit_stats(raw['inclusive_groups'][name],selected)
    require(abs(raw['volume']['total_tetrahedral_cm3']-float(volumes.sum()))<=2e-12*max(float(volumes.sum()),1.),'Independent total volume differs')
    exact=None
    if len(cells)<=100:
        exact_weights=[F(0) for _ in points]
        for cell in cells:
            v=[[F(float(x)) for x in points[i]] for i in cell];a,b,c=[[q[d]-v[0][d] for d in range(3)] for q in v[1:]]
            det=a[0]*(b[1]*c[2]-b[2]*c[1])-a[1]*(b[0]*c[2]-b[2]*c[0])+a[2]*(b[0]*c[1]-b[1]*c[0]);require(det>0,'Exact original cell volume not positive')
            for i in cell:exact_weights[i]+=det/24
        np.testing.assert_allclose(actual_weights,[float(x) for x in exact_weights],rtol=2e-13,atol=1e-16);exact=dict(all_cells=len(cells),all_nodes=len(points),total_volume=str(sum(exact_weights)))
    value=dict(schema_version=1,kind='ns_exo_containment_postprocess_independent_reference',passed=True,input=fp(args.input),membership=fp(args.membership),
        roles=fp(args.roles),raw_result=fp(args.products/'result.json'),nodes=len(points),tetrahedra=len(cells),
        numpy=np.__version__,netCDF4=netCDF4.__version__,all_node_weights_compared=True,all_role_and_intersection_counts_compared=True,
        fraction_reference=exact,total_volume_cm3=float(volumes.sum()),max_node_weight_absolute_difference=float(np.max(np.abs(actual_weights-weights))),
        source=fp(__file__),pde_qualified=False,performance_qualified=False)
    common.save(args.output,value);return dict(passed=True,nodes=len(points),tetrahedra=len(cells),max_node_weight_absolute_difference=value['max_node_weight_absolute_difference'])


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
    q=sub.add_parser('make-fixtures');q.add_argument('--output',type=Path,required=True)
    q=sub.add_parser('run-fixtures');q.add_argument('--driver',type=Path,required=True);q.add_argument('--fixtures',type=Path,required=True);q.add_argument('--output',type=Path,required=True)
    q=sub.add_parser('compare');q.add_argument('--input',type=Path,required=True);q.add_argument('--membership',type=Path,required=True);q.add_argument('--roles',type=Path,required=True)
    q.add_argument('--products',type=Path,required=True);q.add_argument('--expected-labels',type=Path);q.add_argument('--output',type=Path,required=True)
    args=p.parse_args();value={'make-fixtures':make,'run-fixtures':execute,'compare':compare}[args.action](args);print(json.dumps(value))


if __name__=='__main__':main()
