"""Analytic P1/lumped-mode and strict binary/layout checks, without PETSc/MPI."""
import argparse
import copy
import importlib.util
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('coarse_correction_readback',HERE.parent/'experiments/ddconf/numerics/coarse_correction_readback.py')
tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)
COORDS=[(0.,0.,0.),(1.,0.,0.),(0.,1.,0.),(0.,0.,1.),(.25,.25,.25)]
TETS=[(0,1,2,4),(0,1,4,3),(0,4,2,3),(4,1,2,3)]
ORDER=[(2,3),(0,3),(4,1),(4,0),(1,3),(4,3),(3,3),(4,2)]
LAYOUT='0123456789abcdef'


def save(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('x',encoding='utf-8',newline='\n')as stream:json.dump(value,stream,allow_nan=False);stream.write('\n')
    return tool.fp(path)


def vec(values):
    return struct.pack('>2i',1211214,len(values))+struct.pack('>'+str(len(values))+'d',*values)


def matrix(rows):
    return struct.pack('>4i',1211216,len(rows),len(rows),sum(map(len,rows)))+\
        struct.pack('>'+str(len(rows))+'i',*map(len,rows))+\
        struct.pack('>'+str(sum(map(len,rows)))+'i',*(j for row in rows for j,_ in row))+\
        struct.pack('>'+str(sum(map(len,rows)))+'d',*(a for row in rows for _,a in row))


def nc_string(value):
    raw=value.encode();return struct.pack('>I',len(raw))+raw+b'\0'*((-len(raw))%4)


def cdf(version=2,compact=False,coordinate_kind=6):
    dims=dict(num_dim=3,num_nodes=5,num_elem=4,num_el_blk=1,num_nod_per_el1=4,num_side_sets=2,len_name=8,num_side_ss1=1,num_side_ss2=3)
    variables=[]
    def variable(name,dimensions,kind,values,attrs=()):
        if kind==2:raw=values
        else:
            form={4:'i',5:'f',6:'d'}[kind]
            raw=struct.pack('>'+str(len(values))+form,*(int(v)if kind==4 else v for v in values))
        variables.append((name,dimensions,kind,raw,attrs))
    if compact:variable('coord',['num_dim','num_nodes'],coordinate_kind,[p[j]for j in range(3)for p in COORDS])
    else:
        for j,axis in enumerate('xyz'):variable('coord'+axis,['num_nodes'],coordinate_kind,[p[j]for p in COORDS])
    variable('connect1',['num_elem','num_nod_per_el1'],4,[n+1 for tet in TETS for n in tet],[('elem_type',b'TETRA4')])
    variable('ss_prop1',['num_side_sets'],4,[11,21]);variable('ss_names',['num_side_sets','len_name'],2,b'inlet\0\0\0wall\0\0\0\0')
    faces=[]
    for index,tet in enumerate(TETS,1):
        matches=[f+1 for f,local in enumerate(tool.FACES)if 4 not in[tet[j]for j in local]]
        assert len(matches)==1;faces.append((index,matches[0]))
    for i,rows in enumerate((faces[:1],faces[1:]),1):
        variable('elem_ss'+str(i),['num_side_ss'+str(i)],4,[r[0]for r in rows])
        variable('side_ss'+str(i),['num_side_ss'+str(i)],4,[r[1]for r in rows])
    def attrs(items):
        if not items:return b'\0'*8
        raw=struct.pack('>2I',12,len(items))
        for name,value in items:raw+=nc_string(name)+struct.pack('>2I',2,len(value))+value+b'\0'*((-len(value))%4)
        return raw
    def header(offsets):
        raw=b'CDF'+bytes([version])+b'\0'*4+struct.pack('>2I',10,len(dims))
        raw+=b''.join(nc_string(n)+struct.pack('>I',s)for n,s in dims.items())+b'\0'*8+struct.pack('>2I',11,len(variables))
        for (name,dimensions,kind,data,attributes),begin in zip(variables,offsets):
            raw+=nc_string(name)+struct.pack('>I',len(dimensions))+struct.pack('>'+str(len(dimensions))+'I',*(list(dims).index(d)for d in dimensions))
            raw+=attrs(attributes)+struct.pack('>2I',kind,len(data)+(-len(data))%4)+struct.pack('>I'if version==1 else'>Q',begin)
        return raw
    pos=len(header([0]*len(variables)));offsets=[];payload=b''
    for _,_,_,raw,_ in variables:
        offsets.append(pos);padded=raw+b'\0'*((-len(raw))%4);payload+=padded;pos+=len(padded)
    return header(offsets)+payload


def boundary():
    return dict(version=1,mesh_length_unit='cm',inlets=[dict(id=11,side_set='inlet',number=1)],
                walls=[dict(id=21,side_set='wall')],outlet=dict(model='rc'))


def fixture(root,factor=.5,bad=None,two=False,zero_velocity=False,zero_all=False):
    root.mkdir()
    def binary(name,data):
        p=root/name;p.write_bytes(data);return tool.fp(p)
    def text(name,data):return binary(name,data.encode())
    mesh=binary('fine.e',cdf())
    bc=save(root/'boundary.json',boundary())
    graph=text('graph.txt','4 2 2\n-1 0 0 1\n2 0 0 1\n10 0 0 1\n11 0 0 1\n0 1\n2 3\n0 inlet 1\n3 outlet 0\n')
    values={(n,3):float(n+1)for n in range(5)}
    values.update({(4,0):0. if zero_velocity else 3.,(4,1):0. if zero_velocity else 4.,(4,2):0.})
    if zero_all:values={k:0. for k in values}
    reference=[values[k]for k in ORDER];ras=[0.]*8;stored=reference[:]
    if bad=='stored-r':stored[0]+=.1
    if bad=='inaccurate-reference':reference[0]+=.1
    J=[[(i,1.)]for i in range(8)]
    rhs=[values[k]for k in ORDER]
    snap=LAYOUT.encode()+b'\0'+struct.pack('>3di2d',.001,.0005,2000.,2,2.,3.)+matrix(J)+vec(rhs)
    snapshot=binary('snapshot.bin',snap)
    shared=binary('shared.bin',vec(reference)+vec(ras)+vec(stored))
    mesh_line='BENCH mesh fine_cells=4 fine_dofs=8 coarse_cells=0 coarse_dofs=0 fine_layout='+LAYOUT+'\n'
    capture=text('capture.log',mesh_line+'BENCH snapshot_write step=0 t=0.0005 shift=2000\n')
    corrections=[]
    for method in(('centerline','hand')if two else('centerline',)):
        files={}
        order=ORDER[:]
        if bad=='cross-reader-order'and method=='hand':order[0],order[1]=order[1],order[0]
        vectors={name:[float(COORDS[n][j])for n,_ in order]for j,name in enumerate(('x','y','z'))}
        vectors['component']=[float(c)for _,c in order]
        vectors['solution']=[factor*x for x in reference]
        if bad=='map-coordinate':vectors['x'][0]+=.01
        if bad=='partial-components':vectors['component'][2]=3.
        if bad=='map-size':vectors['z'].append(0.)
        for name,data in vectors.items():files[name]=binary(method+'-'+name+'.bin',vec(data))
        axial,transverse=(0.,0.)if zero_velocity or zero_all else(1.5,2.)
        multiplier=abs(1-factor);pmean=0. if zero_all else 3.125;bnorm=math.sqrt(math.fsum(x*x for x in rhs))
        log=mesh_line+'BENCH snapshot_read step=0 t=0.0005 shift=2000\n'
        log+='BENCH coarse_error step=0 reference_rel=0 axial_before=%.12g axial_after=%.12g transverse_before=%.12g transverse_after=%.12g pressure_before=%.12g pressure_after=%.12g residual_before=%.12g residual_after=%.12g\n'%(axial,axial*multiplier,transverse,transverse*multiplier,pmean,pmean*multiplier,bnorm,bnorm*multiplier)
        if bad=='printed-metric':log=log.replace('axial_before=1.5','axial_before=1.7')
        if bad=='source-layout':log=log.replace(LAYOUT,'f'*16)
        files['solver_log']=text(method+'.log',log);corrections.append(dict(method=method,files=files))
    expected=dict(step=0,layout=LAYOUT,dt=.001,time=.0005,shift=2000.)
    if bad=='declared-shift':expected['shift']=2001.
    if bad=='declared-layout':expected['layout']='e'*16
    return dict(kind='ns_exo_coarse_correction_readback_inputs',schema_version=1,input_scope='development_single_snapshot',
        coordinate_unit='mm'if bad=='unit'else'cm',expected=expected,
        files=dict(mesh=mesh,boundary=bc,graph=graph,snapshot=snapshot,shared=shared,capture_log=capture),corrections=corrections)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);parser.add_argument('--development-config',type=Path)
    args=parser.parse_args();checks=[]
    def check(name,condition):
        if not condition:raise AssertionError(name)
        checks.append(name)
    def reject(name,fn,*values):
        try:fn(*values)
        except(ValueError,TypeError,KeyError,ArithmeticError,struct.error):checks.append(name);return
        raise AssertionError('Accepted '+name)
    weights,total,reversed_=tool.lumped_weights(COORDS,TETS)
    check('analytic-tet-star-volume',math.isclose(total,1/6,rel_tol=1e-14)and all(math.isclose(w,1/32,rel_tol=1e-14)for w in weights[:4])and math.isclose(weights[4],1/24,rel_tol=1e-14))
    for version,compact in((1,False),(2,False),(2,True)):
        geometry=tool.ClassicExodus(cdf(version,compact)).mesh(boundary())
        check('classic-CDF'+str(version)+'-compact'+str(compact),geometry==(COORDS,TETS,{0,1,2,3}))
    reject('integer-coordinate-type',tool.ClassicExodus(cdf(coordinate_kind=4)).mesh,boundary())
    reject('unsupported-netCDF5',tool.ClassicExodus,b'CDF\x05'+cdf()[4:])
    reject('truncated-CDF',tool.ClassicExodus,cdf()[:30])
    parser_=tool.Binary(vec([1.,2.]));check('PETSc-seq-Vec-real32',parser_.vec()==(1.,2.));parser_.done()
    for name,data in(('truncated',vec([1.])[:-1]),('nan',vec([float('nan')])),('little-endian',struct.pack('<ii',1211214,1)+struct.pack('<d',1.))):
        reject('Vec-'+name,tool.Binary(data).vec)
    trailing=tool.Binary(vec([1.])+b'x');trailing.vec();reject('Vec-trailing',trailing.done)
    reject('AIJ-duplicate-column',tool.Binary(matrix([[(0,1.),(0,2.)]])).matrix)
    reject('AIJ-invalid-column',tool.Binary(matrix([[(1,1.)]])).matrix)
    reject('AIJ-nonfinite-value',tool.Binary(matrix([[(0,float('inf'))]])).matrix)
    reject('snapshot-layout-width',tool.snapshot,b'x'*17+b'\0'*80)
    reject('zero-tet-volume',tool.lumped_weights,[(0.,0.,0.)]*4,[(0,1,2,3)])
    reject('unreferenced-node',tool.lumped_weights,COORDS+[(2.,2.,2.)],TETS)
    maps={name:[COORDS[n][j]for n,_ in ORDER]for j,name in enumerate(('x','y','z'))};maps['component']=[float(c)for _,c in ORDER]
    order,rows,_=tool.physical_map(COORDS,{0,1,2,3},maps)
    check('known-free-and-constrained-components',order==ORDER and len(rows)==8)
    duplicate=copy.deepcopy(maps)
    for name in duplicate:duplicate[name][1]=duplicate[name][0]
    reject('duplicate-physical-DOF',tool.physical_map,COORDS,{0,1,2,3},duplicate)
    close=COORDS+[(tool.COORD_TOL/2,0.,0.)]
    reject('ambiguous-no-round-merging',tool.physical_map,close,{0,1,2,3},maps)
    segments=tool.graph(b'4 2 2\n-1 0 0 1\n2 0 0 1\n10 0 0 1\n11 0 0 1\n0 1\n2 3\n0 inlet 1\n3 outlet 0\n')
    assignment,ties=tool.nearest_segments(COORDS,segments)
    values={(n,3):n+1 for n in range(5)};values.update({(4,0):3,(4,1):4,(4,2):0})
    measure=tool.modes([values[k]for k in ORDER],COORDS,weights,total,assignment,segments,rows)
    check('analytic-axial-transverse-RMS',math.isclose(measure['axial'],1.5,rel_tol=1e-14)and math.isclose(measure['transverse'],2.,rel_tol=1e-14))
    check('analytic-segment-pressure-mean',math.isclose(measure['pressure_segment_mean'],3.125,rel_tol=1e-14))
    check('analytic-pressure-fluctuation',math.isclose(measure['pressure_within_segment']**2,2.109375,rel_tol=1e-14)and math.isclose(measure['pressure_total']**2,11.875,rel_tol=1e-14))
    check('empty-segment-preserved',measure['segments'][1]['volume']==0 and measure['segments'][1]['pressure_mean']is None)
    tied_assignment,tied=tool.nearest_segments([(0.,0.,0.)],[segments[0],segments[0]])
    check('nearest-segment-lower-index-tie',tied_assignment==[0]and tied[0]['segments']==[0,1])
    check('zero-denominator-both-zero',tool.ratio(0.,0.)['value']is None and tool.ratio(0.,0.)['zero_case']=='both_zero')
    check('zero-denominator-positive-after',tool.ratio(1.,0.)['value']is None and tool.ratio(1.,0.)['zero_case']=='nonzero_after')
    check('finite-overflow-ratio-null',tool.ratio(1.,1e-320)['value']is None and tool.ratio(1.,1e-320)['status']=='overflow')
    reject('norm-overflow',tool.norm,[1e308]*4)
    for bad in('{"a":1,"a":2}','{"a":1e999}','{"a":NaN}'):reject('strict-JSON:'+bad,tool.strict_json,bad)
    with tempfile.TemporaryDirectory()as tmp:
        root=Path(tmp);cfg=fixture(root/'positive',two=True);csv_rows=[]
        actual=tool.analyse(cfg,tool.Inputs(),csv_rows.append)
        check('full-two-reader-micro-protocol',actual['passed']and len(actual['methods'])==2 and len(csv_rows)==16)
        check('half-correction-ratios',all(math.isclose(x['value'],.5,rel_tol=1e-14)for x in actual['methods'][0]['after_over_before'].values()))
        overshoot=tool.analyse(fixture(root/'overshoot',factor=3),tool.Inputs(),lambda row:None)
        check('worsening-correction-is-data-not-failure',overshoot['passed']and overshoot['methods'][0]['after_over_before']['axial']['value']==2.)
        zero=tool.analyse(fixture(root/'zero-velocity',zero_velocity=True),tool.Inputs(),lambda row:None)
        check('full-velocity-zero-modes-null-ratios',zero['methods'][0]['after_over_before']['axial']['value']is None)
        empty=tool.analyse(fixture(root/'zero-RHS',zero_all=True),tool.Inputs(),lambda row:None)
        check('full-zero-RHS-explicit-relative-null',empty['shared_reference']['zero_rhs']and empty['shared_reference']['relative_true_residual']is None)
        check('full-zero-error-no-artificial-ratio',all(x['value']is None for x in empty['methods'][0]['after_over_before'].values()))
        for bad in('stored-r','inaccurate-reference','map-coordinate','partial-components','map-size','printed-metric','source-layout','declared-shift','declared-layout','unit','cross-reader-order'):
            reject('full-protocol:'+bad,tool.analyse,fixture(root/bad,bad=bad,two=bad=='cross-reader-order'),tool.Inputs(),lambda row:None)
        wrong=copy.deepcopy(cfg);wrong['files']['snapshot']['sha256']='0'*64
        reject('pinned-input-SHA',tool.analyse,wrong,tool.Inputs(),lambda row:None)
        conf=save(root/'config.json',cfg)
        command=[sys.executable,'-B',str(Path(tool.__file__).resolve()),'--config',conf['path'],'--output',str(root/'result.json'),'--map-output',str(root/'map.csv')]
        child=subprocess.run(command,capture_output=True,timeout=30)
        check('real-stdlib-CLI-no-MPI',child.returncode==0 and json.loads((root/'result.json').read_bytes())['passed'])
        repeat=subprocess.run(command,capture_output=True,timeout=30);check('fresh-output-required',repeat.returncode!=0)
        alias=command[:];(root/'alias').mkdir();alias[alias.index('--output')+1]=str(root/'same');alias[alias.index('--map-output')+1]=str(root/'alias/../same')
        aliased=subprocess.run(alias,capture_output=True,timeout=30)
        check('resolved-output-alias-refused',aliased.returncode!=0 and not(root/'same').exists())
        badconf=save(root/'bad-config.json',wrong);failure=command[:];failure[failure.index('--config')+1]=badconf['path']
        failure[failure.index('--output')+1]=str(root/'failure.json');failure[failure.index('--map-output')+1]=str(root/'failure.csv')
        child=subprocess.run(failure,capture_output=True,timeout=30);fail=json.loads((root/'failure.json').read_bytes())
        check('failure-receipt-and-partial-map-retained',child.returncode==1 and fail['passed']is False and(root/'failure.csv').is_file())
        path=root/'oversize';path.touch()
        with path.open('wb')as stream:stream.truncate(tool.MAX_FILE+1)
        reject('bounded-input-before-read',tool.Inputs().read,path)
        if args.development_config:
            inputs=tool.Inputs();config=tool.strict_json(inputs.read(args.development_config));rows=[]
            result=tool.analyse(config,inputs,rows.append);inputs.after()
            check('original-Y30-developer-snapshot-only',result['input_scope']=='development_single_snapshot'and result['passed']and len(rows)==4432)
            check('developer-result-does-not-invent-hand',len(result['methods'])==1 and result['methods'][0]['method']=='centerline')
    save(args.output,dict(kind='ns_exo_coarse_correction_readback_controls',passed=True,checks=checks,count=len(checks),
        scope='Analytic P1/lumped norms, synthetic binary/layout refusals, and optional actual single-snapshot development readback only',
        new_MPI=0,new_scheduler_queries=0))
    print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':main()
