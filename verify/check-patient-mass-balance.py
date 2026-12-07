"""Analytic signed P1/rim examples and closed-archive protocol refusals (no MPI)."""
import argparse
import copy
from fractions import Fraction
import gzip
import importlib.util
import io
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("patient_mass_balance", HERE.parent/"experiments/ddconf/numerics/patient_mass_balance.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, allow_nan=False)
        stream.write("\n")
    return tool.fingerprint(path)


def surface_fixture():
    # Outward normal is -z. The four rim terms cancel, but may be selected separately.
    coords = [[0,0,0,0], [1,1,0,0], [2,1,1,0], [3,0,1,0], [4,.5,.5,0], [5,.5,.5,1]]
    velocities = [[n,0,0,v] for n,v in enumerate((6,-6,3,-3,6))]
    return dict(coordinates=coords, nodal_velocities=velocities,
                inlets=[dict(face_set=64, rim=[0,1,2,3], face_and_opposite_vertex=[[n,(n+1)%4,4,5] for n in range(4)])])


def manufactured_archive(root, bad=None):
    """Small metadata fixture with four triangles; it makes no actual-compute claim."""
    root.mkdir()
    physical = root/"physical"
    boundary_name = "cases/boundary/cl-paper/boundary.json"
    table_name = "cases/boundary/outlets.csv"
    boundary = dict(version=1, mesh_length_unit="cm", fields=dict(normal=["ux","uy","uz"]), inlet_scale=1,
        inlets=[dict(id=64+i,number=i+1,side_set="inlet"+str(i+1),scale_file="inlet_"+str(i+1)+".dat") for i in range(4)],
        walls=[dict(id=63,side_set="wall")],outlet=dict(model="rc",parameters="outlets.csv"))
    mapped = {boundary_name: save(physical/"boundary.json", boundary)}
    for i in range(1,5):
        p=physical/("inlet_"+str(i)+".dat")
        p.write_text("0 2\n1 2\n" if bad=="wave-scale" and i==1 else "0 1\n1 1\n", encoding="utf-8")
        mapped["cases/boundary/cl-paper/"+p.name] = tool.fingerprint(p)
    p=physical/"outlets.csv"
    header="outlet_index,side_set,face_set_id,Rp,Rd,C,L"
    if bad=="CSV-column":header=header.replace("face_set_id","tag")
    p.write_text(header+"\n"+"\n".join(str(i)+",side"+str(i+4)+","+str(i+67)+",0,1,.001,0" for i in range(1,57))+"\n", encoding="utf-8")
    mapped[table_name]=tool.fingerprint(p)
    case={k:dict(v,path=k)for k,v in mapped.items()}
    source_mesh="geometry/patient/cm/fine.e";cache="runs/topology.h5"
    case[source_mesh]=dict(path=source_mesh,bytes=123,sha256="1"*64)
    case[cache]=dict(path=cache,bytes=456,sha256="2"*64)
    surface=dict(coordinates=[],nodal_velocities=[],inlets=[])
    for i in range(4):
        n=4*i;x=3*i
        surface["coordinates"].extend([[n,x,0,0],[n+1,x+1,0,0],[n+2,x,1,0],[n+3,x,0,1]])
        surface["nodal_velocities"].extend([[n+j,0,0,0]for j in range(3)])
        surface["inlets"].append(dict(face_set=64+i,rim=[n,n+1,n+2],face_and_opposite_vertex=[[n,n+1,n+2,n+3]]))
    raw=root/"raw";raw.mkdir();members={}
    def inlet(name,value,binary=False):
        p=raw/name;p.parent.mkdir(parents=True,exist_ok=True)
        if binary:p.write_bytes(value)
        else:save(p,value)
        ref=dict(tool.fingerprint(p),path="/original/inlet/"+name);members[name]=ref;return ref
    source_names=["experiments/ddconf/input_audit.py","experiments/ddconf/prescribed_inlet_flux.py","tools/exodus_netcdf.py",
                  "verify/check-ddconf-red-refine.py","verify/check-prescribed-inlet-flux.py"]
    sources={name:inlet("ns-exo/"+name,b"# synthetic source witness\n",True)for name in source_names}
    plan=dict(files=sources,source_head="a"*40,case=case,ranks=1,cores=1,measurement="prescribed surface flux and rim sensitivity")
    inlet("plan.json",plan)
    packed=gzip.compress(json.dumps(surface).encode(),mtime=0)
    surface_ref=inlet("compute/surface.json.gz",packed,True)
    rows=[dict(face_set=i+64,inlet=i+1,faces=1,vertices=3,rim_vertices=3,area=.5,unit_scale_outward_flux=0,
        unit_scale_outward_flux_with_zero_rim=0,rim_nonzero_velocity_nodes=0,
        samples=[dict(time=t,scale=1,outward_flux=0,outward_flux_with_zero_rim=0)for t in tool.TIMES])for i in range(4)]
    if bad=="inlet-number":rows[0]['inlet'],rows[1]['inlet']=rows[1]['inlet'],rows[0]['inlet']
    flux=dict(kind="ns_exo_prescribed_P1_inlet_flux",mesh_nodes=16,tetrahedra=4,mesh=case[source_mesh],boundary_and_waves=[case[boundary_name]]+
        [case["cases/boundary/cl-paper/inlet_"+str(i)+".dat"]for i in range(1,5)],surface_extract=surface_ref,inlets=rows)
    inlet("compute/flux.json",flux)
    inlet("compute/identity.json",dict(job="10",host="host",cpus=[0]))
    inlet("compute/result.json",dict(job="10",actual_host="host",passed=True,rows=12))
    inlet("native/submission.json",dict(job_id="10"))
    inlet("launch/launch-evidence.json",dict(passed=True,actual_ranks=1,hosts=["host"],scheduler=dict(job_id="10")))
    for name in ("large","small"):inlet("compute/"+name+".json",dict(exit=0))
    def native(job):return dict(data=dict(successData=[dict(jobId=job,state="SUCCEEDED",currentOperation="EMPTY",exitCode=0,jobExitCode=0,taskExecNodes="host")]))
    inlet("observations/native-0001.stdout",native("10"))
    receipt=save(root/"inlet-receipt.json",dict(job="10",terminal=True,checked=True,state="SUCCEEDED",exit=0,job_exit=0,node="host",index=members))
    objects=root/"objects";index=[]
    def original(name,value,text=False):
        p=objects/name;p.parent.mkdir(parents=True,exist_ok=True)
        if text:p.write_text(value,encoding="utf-8")
        else:save(p,value)
        ref=dict(tool.fingerprint(p),path="/original/solver/"+name)
        index.append(dict(ref,remote_path=ref['path'],archive_path=str(p)));return ref
    cohort=dict(source_commit="b"*40,numerical_source_sha256="3"*64,binary_sha256="4"*64,
                build_receipt_sha256="5"*64,actual_libpetsc_sha256="6"*64)
    plan_ref=original("plan.json",dict(expected_cohort=cohort))
    prep=original("preparation.json",dict(passed=True,request=dict(run_id="synthetic-ts",files=dict(final_plan=plan_ref))))
    argv=["-ts_type","bdf","-ts_bdf_order","2","-ts_adapt_type","none","-ts_max_steps","3","-dt",".001",
          "-bc_config","/app/"+boundary_name]
    if bad=="frequency":argv += ["-inlet_frequency","2"]
    run=original("run.json",dict(status="passed",process_exit=0,phase="transient",case="fine1-red1-cache",method="hand",
        run_id="synthetic-ts",shared_configuration_sha256="7"*64,inputs=list(case.values()),argv=argv,
        mesh_inputs=dict(mesh=cache,bc_source_mesh=source_mesh)))
    lines=["0 TS dt 0.001 time 0."];steps=[]
    for s,t in enumerate(tool.TIMES,1):
        first=len(lines)+1;outlets=[]
        for i in range(1,57):
            q="1."if bad=="outlet-value" and s==1 and i==1 else "0."
            line=f"WK step outlet{i} FaceSet={i+67} Q={q} dQdt=0. P=0. Pd=0."
            if bad=="outlet-column" and s==1 and i==1:line=line.replace("Q=","Flow=")
            lines.append(line);outlets.append(dict(outlet=i,face_set=i+67,Q=0.,dQdt=0.,P=0.,Q_rounding=0.,P_rounding=0.))
        last=len(lines);lines.append(f"{s} TS dt 0.001 time {'.004'if bad=='time'and s==3 else str(t)}")
        steps.append(dict(step=s,time=t,first_outlet_line=first,last_outlet_line=last,monitor_line=len(lines),total_outlet_Q=0,outlets=outlets))
    log=original("solve.log","\n".join(lines)+"\n",True)
    selected=dict(run_id="synthetic-ts",path="/original/solver",passed=True,numerical_and_original_evidence_acceptance=True,
                  snapshot_before=[run,log],expected_execution=dict(ranks=128),
                  transient=dict(accepted="3",rejected="0",time=".003"))
    native_ref=original("native.json",native("20"if bad!="native-job"else"21"))
    final=original("final.json",dict(kind="ns_exo_final_solver_final",passed=bad!="final-rejected",performance_qualified=True,
        runtime_contract_passed=True,numerical_and_original_evidence_acceptance=True,preparation=prep,native_terminal=native_ref,selected_run=selected))
    closed=save(root/"solver-receipt.json",dict(preparation=prep,native=native_ref,final=final))
    if bad=="missing-archive":index=[r for r in index if r['remote_path']!=log['path']]
    archive=save(root/"index.json",index)
    evidence=save(root/"outlets.json",dict(kind="ns_exo_patient_closed_outlet_histories",schema_version=1,runs=[dict(job="20",method="hand",ranks=128,
        cohort=dict(cohort,numerical_source_sha256="8"*64)if bad=="cohort"else cohort,common_options="7"*64,physical_inputs=case,
        original_final=final,public_run=run,log=log,accepted_steps=steps)]))
    return dict(schema_version=1,kind="ns_exo_patient_mass_balance_inputs",inlet=dict(receipt=receipt,raw_root=str(raw),terminal_native_member="observations/native-0001.stdout"),
        outlet_evidence=evidence,solver_runs=[dict(job="20",receipt=closed,indices=[archive])],
        physical_files=[dict(original_path=k,file=v)for k,v in mapped.items()])


def main():
    parser=argparse.ArgumentParser();parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--small-flux",type=Path);parser.add_argument("--small-surface",type=Path)
    args=parser.parse_args();checks=[]
    def check(name,condition):
        if not condition:raise AssertionError(name)
        checks.append(name)
    def reject(name,function,*values):
        try:function(*values)
        except (ValueError,KeyError,TypeError,ArithmeticError,EOFError):checks.append(name);return
        raise AssertionError("Accepted "+name)
    inlet_inputs = {name: dict(path=name, bytes=100, sha256=uid*64)
                    for name, uid in [('case.e', '1'), ('first/topology.h5', '2')]}
    solver_inputs = {'case.e': inlet_inputs['case.e'],
                     'second/cache.h5': dict(inlet_inputs['first/topology.h5'], path='second/cache.h5')}
    match = tool.match_patient_inputs(inlet_inputs, solver_inputs, 'second/cache.h5', {'case.e'})
    check('moved-identical-cache', match['solver_job']['path'] == 'second/cache.h5')
    for field, value in [('sha256', '3'*64), ('bytes', 99), ('path', 'third/cache.h5')]:
        changed = copy.deepcopy(solver_inputs)
        changed['second/cache.h5'][field] = value
        reject('moved-cache-changed-'+field, tool.match_patient_inputs, inlet_inputs, changed, 'second/cache.h5', {'case.e'})
    reject('extra-cache-role', tool.match_patient_inputs, dict(inlet_inputs, **{'extra.h5': inlet_inputs['first/topology.h5']}),
           solver_inputs, 'second/cache.h5', {'case.e'})
    s=surface_fixture();points=[];g=tool.surface_integrals(s,points.append)[64]
    check("exact-affine-unit-square-P1",g['full']==g['zero_rim']==-2 and g['area']==1)
    check("mixed-sign-rim-not-two-global-endpoints",g['node_bounds']==g['component_bounds']==(Fraction(-7,2),Fraction(-1,2)))
    check("point-signed-sum-and-count",len(points)==5 and sum(Fraction.from_float(p['signed_flux'])for p in points)==-2)
    reversed_=copy.deepcopy(s)
    for f in reversed_['inlets'][0]['face_and_opposite_vertex']:f[0],f[1]=f[1],f[0]
    check("orientation-independent-incident-outward",tool.surface_integrals(reversed_)[64]['full']==-2)
    tilted=dict(coordinates=[[0,0,0,0],[1,1,0,-1],[2,0,1,-1],[3,0,0,1]],
        nodal_velocities=[[0,6,-6,0],[1,0,0,0],[2,0,0,0]],inlets=[dict(face_set=1,rim=[0,1,2],face_and_opposite_vertex=[[0,1,2,3]])])
    t=tool.surface_integrals(tilted)[1]
    check("component-choice-wider-than-node-cancellation",t['node_bounds']==(0,0)and t['component_bounds']==(-1,1))
    for name,mutate in [("duplicate-node",lambda x:x['coordinates'].append(x['coordinates'][0])),
        ("duplicate-face",lambda x:x['inlets'][0]['face_and_opposite_vertex'].append(x['inlets'][0]['face_and_opposite_vertex'][0])),
        ("wrong-rim",lambda x:x['inlets'][0]['rim'].pop()),("missing-opposite",lambda x:x['coordinates'].pop()),
        ("nonfinite-velocity",lambda x:x['nodal_velocities'][0].__setitem__(1,float('inf'))),
        ("wrong-column",lambda x:x.__setitem__('velocity',x.pop('nodal_velocities')))]:
        bad=copy.deepcopy(s);mutate(bad);reject(name,tool.surface_integrals,bad)
    for x in ('{"a":1,"a":2}','{"a":1e999}','{"a":NaN}'):reject('strict-json:'+x,tool.strict_json,x)
    for x in ('../outside','/absolute','a\\b'):reject('unsafe-member:'+x,tool.safe_member,x)
    for x in ('1234567','inf','1e999'):reject('invalid-six-digit:'+x,tool.print_half,x)
    check('six-digit-power-of-ten-envelope',tool.print_half('1')==Fraction(1,200000))
    check('zero-print-exact',tool.print_half('0.')==0)
    check('scientific-print-envelope',tool.print_half('-1.23456e-3')==Fraction(1,200000000))
    f=Fraction(1,3);bounds=tool.interval(f,f)
    check('outward-rational-rounding',Fraction.from_float(bounds[0])<=f<=Fraction.from_float(bounds[1]))
    check('negative-scale-reverses-endpoints',sorted(Fraction(-2)*x for x in(-3,1))==[-2,6])
    try:tool.replay_surface(tool.Reader(),dict(kind='ns_exo_prescribed_P1_inlet_flux',mesh_nodes=1,tetrahedra=1),gzip.compress(b'{}')[:-5])
    except EOFError:check('truncated-gzip-exact-error',True)
    else:raise AssertionError('Truncated gzip accepted')
    reject('finite-deadline-lower-bound',tool.Reader,29)
    reject('finite-deadline-upper-bound',tool.Reader,601)
    expired=tool.Reader();expired.deadline=0
    reject('expired-readback',expired.tick)
    reject('relative-impostor-input-option',tool.require,tool.input_spelling('other/'+"cases/boundary/cl-paper/boundary.json","cases/boundary/cl-paper/boundary.json"),'bad')
    with tempfile.TemporaryDirectory()as tmp:
        root=Path(tmp);cfg=manufactured_archive(root/'positive');point=[]
        result=tool.analyse(cfg,tool.Reader(),point.append)
        check('full-micro-closed-archive-protocol',result['passed']and len(result['runs'])==1 and len(point)==12)
        check('zero-derived-balance-without-PDE-claim',all(r['zero_in_rim_component_balance_interval']for r in result['runs'][0]['steps'])and 'not a' in result['scope'])
        for bad in('CSV-column','wave-scale','frequency','time','outlet-value','outlet-column','cohort','native-job','final-rejected','missing-archive','inlet-number'):
            reject('full-protocol:'+bad,tool.analyse,manufactured_archive(root/bad,bad),tool.Reader(),lambda row:None)
        config=save(root/'config.json',cfg)
        argv=[sys.executable,'-B',str(Path(tool.__file__).resolve()),'--config',config['path'],'--output',str(root/'result.json'),
              '--points-output',str(root/'points.jsonl.gz')]
        child=subprocess.run(argv,capture_output=True,timeout=30)
        check('actual-stdlib-CLI-zero-MPI',child.returncode==0 and json.loads((root/'result.json').read_bytes())['passed'])
        again=subprocess.run(argv,capture_output=True,timeout=30)
        check('fresh-output-required',again.returncode!=0)
        (root/'alias').mkdir();aliased=[sys.executable,'-B',str(Path(tool.__file__).resolve()),'--config',config['path'],
            '--output',str(root/'same-output'),'--points-output',str(root/'alias/../same-output')]
        alias_run=subprocess.run(aliased,capture_output=True,timeout=30)
        check('resolved-output-alias-refused-before-write',alias_run.returncode!=0 and not(root/'same-output').exists())
        wrong=copy.deepcopy(cfg);wrong['outlet_evidence']['sha256']='0'*64
        reject('fingerprint-drift',tool.analyse,wrong,tool.Reader(),lambda row:None)
        bad_config=save(root/'bad-config.json',wrong)
        failed_argv=[sys.executable,'-B',str(Path(tool.__file__).resolve()),'--config',bad_config['path'],
            '--output',str(root/'failure.json'),'--points-output',str(root/'failure-points.gz')]
        failed=subprocess.run(failed_argv,capture_output=True,timeout=30)
        record=json.loads((root/'failure.json').read_bytes())
        check('failed-derived-receipt-retained',failed.returncode==1 and record['passed']is False and record['new_MPI']==0
            and (root/'failure-points.gz').is_file() and 'fingerprint' in record['error'])
        tracked=root/'drift';tracked.write_bytes(b'old');rd=tool.Reader();rd.read(tracked);tracked.write_bytes(b'new')
        reject('previously-observed-input-drift',rd.read,tracked)
        p=root/'oversize';p.touch()
        with p.open('wb')as stream:stream.truncate(tool.LIMIT+1)
        reject('bounded-read-before-allocation',tool.Reader().read,p)
        if args.small_flux or args.small_surface:
            check('both-small-inputs-required',bool(args.small_flux and args.small_surface))
            rd=tool.Reader();flux=tool.strict_json(rd.read(args.small_flux));packed=rd.read(args.small_surface)
            check('small-surface-fingerprint',tool.same(tool.fingerprint(args.small_surface),flux['surface_extract']))
            points=[];actual=tool.replay_surface(rd,flux,packed,points.append);rd.verify_after()
            check('actual-Y30-original-independent-replay',len(actual)==1 and actual[11]['faces']==102 and len(points)==63)
            check('actual-Y30-rim-zero-by-ID',all(all(v==0 for v in row['unit_velocity'])for row in points if row['rim'])
                and actual[11]['node_bounds']==(actual[11]['full'],actual[11]['full']))
    report=dict(kind='ns_exo_patient_mass_balance_controls',passed=True,checks=checks,count=len(checks),new_MPI=0,new_native_submissions=0,
                scope='Analytic signed/rim cases, synthetic closed-metadata refusals, stdlib CLI, and optional archived Y30 surface only')
    save(args.output,report)
    print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':main()
