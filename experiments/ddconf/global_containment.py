#!/usr/bin/env python3
"""Independent global raw-Exodus vertex containment; never submit native jobs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import time

from runtime_probe_processes import OwnedProcesses

ROOT=Path(__file__).resolve().parents[2]
HERE=Path(__file__).resolve().parent
TOLERANCES=[1e-10,1e-8,1e-6]
FINE_SHA='585d00735179fd10571905bbf3bc0200b178e17a33c5521bfb4f1c92fb1094fe'
COARSE_SHA='e7bc50d6fc0a9740ab7a42ebfe4a4da70e5cd3fa19bd1f06c60b4e9e9b41333c'
APP_COMMIT='4c6568e0f26e07753e51864671a60892e298b376'
PROFILE_SHA='a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948'


def require(value,message):
    if not value:raise ValueError(message)


def fingerprint(path):
    path=Path(path).absolute();require(path.is_file(),'Missing regular input: '+str(path));h=hashlib.sha256()
    with path.open('rb') as f:
        while True:
            data=f.read(8*1024*1024)
            if not data:break
            h.update(data)
    return dict(path=str(path),resolved_path=str(path.resolve()),exists=True,bytes=path.stat().st_size,sha256=h.hexdigest())


def same(a,b):return a['bytes']==b['bytes'] and a['sha256']==b['sha256']
def read(path):return json.loads(Path(path).read_text(encoding='utf-8'))


def save(path,value):
    with Path(path).open('x',encoding='utf-8',newline='\n') as f:json.dump(value,f,indent=2,allow_nan=False);f.write('\n')


def source_pins():
    return [fingerprint(p) for p in [Path(__file__),HERE/'containment_geometry.hxx',HERE/'global_containment_tool.cxx',
            HERE/'runtime_probe_processes.py',ROOT/'verify/containment-geometry-stdio.cxx',ROOT/'verify/check-containment-geometry.py',
            ROOT/'verify/check-global-containment-netcdf.py']]


def git_state(root):
    env=os.environ.copy();env['GIT_OPTIONAL_LOCKS']='0'
    commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=root,env=env,text=True).strip()
    status=subprocess.check_output(['git','status','--porcelain','--untracked-files=no'],cwd=root,env=env,text=True)
    return dict(commit=commit,tracked_clean=not status,status=status)


def committed_sources():
    state=git_state(ROOT);require(state['tracked_clean'],'Commit utility source before use')
    for pin in source_pins():
        path=Path(pin['path']).relative_to(ROOT).as_posix()
        blob=subprocess.check_output(['git','show',state['commit']+':'+path],cwd=ROOT)
        require(len(blob)==pin['bytes'] and hashlib.sha256(blob).hexdigest()==pin['sha256'],'Actual source is not the declared Git blob: '+path)
    return state


def owned(argv,cwd,output,timeout,environment=None):
    require(0<timeout<=9000,'Finite diagnostic timeout required');start=time.monotonic();started_ns=time.time_ns();tracker=None;process=None;error=None;cleanup=None
    with Path(output).open('xb') as f:
        try:
            process=subprocess.Popen(argv,cwd=cwd,env=environment,stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
            tracker=OwnedProcesses(process.pid)
            while process.poll() is None:
                tracker.snapshot()
                if time.monotonic()-start>timeout:raise TimeoutError('Original bounded diagnostic process deadline')
                time.sleep(.05)
        except Exception as exc:error=type(exc).__name__+': '+str(exc)
        finally:
            if tracker is not None:cleanup=tracker.stop(process)
    return dict(argv=list(map(str,argv)),exit_code=process.returncode if process else None,error=error,
                timeout_seconds=timeout,started_ns=started_ns,finished_ns=time.time_ns(),wall_seconds=time.monotonic()-start,
                cleanup=cleanup,passed=bool(process and process.returncode==0 and error is None and cleanup and cleanup['passed']))


def linked_netcdf(binary):
    result=subprocess.run(['ldd',str(binary)],capture_output=True,text=True,timeout=15)
    require(result.returncode==0 and 'libpetsc' not in result.stdout.lower(),'Independent netCDF-only executable required')
    paths=[]
    for line in result.stdout.splitlines():
        pieces=line.split()
        if pieces and pieces[0].startswith('libnetcdf') and '=>' in pieces:
            paths.append(Path(pieces[pieces.index('=>')+1]))
    require(len(paths)==1 and paths[0].is_file(),'Actual netCDF loader identity missing')
    return dict(actual_libnetcdf=fingerprint(paths[0]),ldd_stdout=result.stdout,no_petsc_linked=True,
                MPI_scope='Program makes no MPI calls or launcher requests; netCDF may have transitive parallel-I/O dependencies')


def build(args):
    before=source_pins();state=committed_sources()
    target=args.output.absolute();require(not target.exists(),'Fresh build directory required');target.mkdir(parents=True)
    prefix=args.netcdf_prefix.resolve(strict=True);require((prefix/'include/netcdf.h').is_file(),'netcdf.h missing from explicit prefix')
    compiler=shlex.split(os.environ.get('CXX','g++'));unsafe={'-Ofast','-ffast-math','-ffinite-math-only','-funsafe-math-optimizations','-fno-signed-zeros','-fassociative-math','-freciprocal-math'}
    require(compiler and not unsafe.intersection(compiler),'Unknown or unsafe floating-point compiler')
    flags=['-std=c++17','-O2','-fno-fast-math','-ffp-contract=off','-Wall','-Wextra','-I'+str(HERE)]
    native=target/'global_containment';stdio=target/'containment_geometry_stdio'
    native_command=compiler+flags+['-I'+str(prefix/'include'),'-MD','-MF',str(target/'global.d'),str(HERE/'global_containment_tool.cxx'),
                                  '-L'+str(prefix/'lib'),'-Wl,-rpath,'+str(prefix/'lib'),'-lnetcdf','-ldl','-o',str(native)]
    stdio_command=compiler+flags+['-MD','-MF',str(target/'stdio.d'),str(ROOT/'verify/containment-geometry-stdio.cxx'),'-o',str(stdio)]
    execution=[owned(native_command,ROOT,target/'global-build.log',180),owned(stdio_command,ROOT,target/'stdio-build.log',180)]
    value=dict(schema_version=1,kind='ns_exo_global_containment_build',passed=False,source=state,source_files=before,
               commands=execution,netcdf_header=fingerprint(prefix/'include/netcdf.h'),pde_qualified=False,driver_executed=False)
    try:
        require(all(v['passed'] for v in execution),'Actual compilation/cleanup failed')
        dependencies=set()
        for name in ('global.d','stdio.d'):
            text=(target/name).read_text().replace('\\\n',' ');require(': ' in text,'Actual compiler dependency target missing')
            dependencies.update(shlex.split(text.split(': ',1)[1]))
        value.update(binary=fingerprint(native),predicate_driver=fingerprint(stdio),compiler_headers=[fingerprint(p) for p in sorted(dependencies)],dependencies=linked_netcdf(native))
        compiler_path=shutil.which(compiler[0]);require(compiler_path,'Actual compiler executable missing')
        version=subprocess.run(compiler+['--version'],capture_output=True,text=True,timeout=15)
        require(version.returncode==0,'Compiler version observation failed')
        value.update(actual_compiler=fingerprint(compiler_path),compiler_version_stdout=version.stdout)
        require(source_pins()==before and git_state(ROOT)==state,'Source changed during compilation')
        value['passed']=True
    except Exception as exc:value['error']=type(exc).__name__+': '+str(exc)
    save(target/'build.json',value);require(value['passed'],'Build failed; original diagnostics retained');return value


def driver_identity(path):
    path=path.resolve(strict=True);receipt=read(path.parent/'build.json')
    require(receipt.get('kind')=='ns_exo_global_containment_build' and receipt.get('passed') is True and
            same(fingerprint(path),receipt['binary']) and source_pins()==receipt['source_files'] and committed_sources()==receipt['source'],
            'Unreviewed driver/source identity')
    for pin in receipt['compiler_headers']:
        require(same(fingerprint(pin['path']),pin),'Compiler dependency changed')
    require(same(linked_netcdf(path)['actual_libnetcdf'],receipt['dependencies']['actual_libnetcdf']),'Actual netCDF changed')
    return receipt


def check_mask(path,raw):
    counts=[0]*8;size=0
    with path.open('rb') as f:
        while True:
            data=f.read(1024*1024)
            if not data:break
            size+=len(data)
            for mask in (0,4,6,7):counts[mask]+=data.count(bytes([mask]))
    require(sum(counts)==size==raw['fine_node_records'],'Incomplete/invalid original-node membership stream')
    for i,row in enumerate(raw['containment']):
        inside=sum(counts[m] for m in range(8) if m&(1<<i))
        require(row['barycentric_tolerance']==TOLERANCES[i] and row['inside']==inside and row['outside']==size-inside,'Independent membership counts disagree')
    require(raw['containment'][0]['inside']<=raw['containment'][1]['inside']<=raw['containment'][2]['inside'],'Nonmonotone tolerance counts')
    return dict(counts_by_mask=counts,bytes=size,proof=fingerprint(path))


def run(args):
    require(0<args.timeout_seconds<=7200,'Finite child timeout1..7200 required')
    if args.expected_fine_nodes>100000 or args.fine.stat().st_size>64*1024*1024:
        require(os.environ.get('CCS_JOB_ID'),'Large diagnostic is forbidden on login without a native allocation')
    receipt=driver_identity(args.driver);root=args.output.absolute();require(not root.exists(),'Fresh diagnostic output required');root.mkdir(parents=True)
    before=[fingerprint(args.fine),fingerprint(args.coarse)]
    source_before=source_pins();child=root/'products';argv=[str(args.driver.resolve()),'--fine',str(args.fine.resolve()),'--coarse',str(args.coarse.resolve()),'--output',str(child),
        '--coordinate-units','cm','--expected-fine-nodes',str(args.expected_fine_nodes),'--expected-coarse-cells',str(args.expected_coarse_cells),
        '--max-predicate-pairs',str(args.max_predicate_pairs),'--chunk-nodes',str(args.chunk_nodes),'--leaf-size',str(args.leaf_size)]
    if args.all_pairs:argv.append('--all-pairs')
    value=dict(schema_version=1,kind='ns_exo_global_containment_execution',passed=False,scope='Global raw physical vertex containment only; not PETSc projected-node identity or PDE',
               source=receipt['source'],build=fingerprint(args.driver.parent/'build.json'),driver=fingerprint(args.driver),inputs_before=before,
               source_files_before=source_before,argv=argv,native_job_id=os.environ.get('CCS_JOB_ID'),pde_qualified=False,performance_qualified=False)
    try:
        require(before[0]['sha256']==args.fine_sha256 and before[1]['sha256']==args.coarse_sha256,'Input fingerprint differs from predeclared bytes')
        value['execution']=owned(argv,ROOT,root/'process.log',args.timeout_seconds)
        require(value['execution']['passed'],'Native diagnostic/owned cleanup failed')
        raw=read(child/'result.json');require(raw.get('passed') is True and raw.get('kind')=='ns_exo_global_tet_containment_raw' and
            raw['fine_node_records']==args.expected_fine_nodes and raw['coarse_tetrahedra']==args.expected_coarse_cells and raw['tolerances']==TOLERANCES and
            raw['reader_handles_closed'] is True and raw['native_projection_point_identity_compared'] is False,'Raw diagnostic scope/counts mismatch')
        library=fingerprint(raw['actual_netcdf']['dladdr_path']);require(same(library,receipt['dependencies']['actual_libnetcdf']),'Child runtime netCDF library differs from actual build')
        value.update(raw_result=fingerprint(child/'result.json'),membership=check_mask(child/'membership.bin',raw),actual_child_libnetcdf=library)
        value['passed']=True
    except Exception as exc:value['error']=type(exc).__name__+': '+str(exc)
    finally:
        try:
            after=[fingerprint(args.fine),fingerprint(args.coarse)];value['inputs_after']=after
            require(all(same(a,b) for a,b in zip(before,after)) and source_pins()==source_before,'Input/source changed during diagnostic')
            driver_identity(args.driver);value['source_input_library_closure_passed']=True
        except Exception as exc:value.update(passed=False,source_input_library_closure_passed=False,closure_error=type(exc).__name__+': '+str(exc))
        save(root/'execution.json',value)
    return value


def plan(args):
    identity=driver_identity(args.driver);app=args.project.resolve(strict=True);state=git_state(app)
    require(state['commit']==APP_COMMIT and state['tracked_clean'],'Use exact original clean APP4c geometry source')
    staging=app/'runs/ddconf/controls/source-staging-001/input-copies.json';stage=read(staging);require(stage['passed'] is True and stage['source_commit']==APP_COMMIT,'Actual original input staging authority missing')
    fine=app/'geometry/patient/cm/clipAndRemeshFine1_red1_cm.e';coarse=app/'geometry/patient/cm/clipAndRemeshCoarse1_cm.e';pins=[]
    for path,expected in ((fine,FINE_SHA),(coarse,COARSE_SHA)):
        matches=[v['destination'] for v in stage['inputs'] if v['destination']['path']==str(path)]
        require(len(matches)==1 and matches[0]['sha256']==expected and path.stat().st_size==matches[0]['bytes'],'Missing/wrong fixed original large geometry descriptor')
        pins.append(matches[0])
    require(0<args.timeout_seconds<=7200 and not args.output.exists(),'Fresh bounded plan output required')
    value=dict(schema_version=1,kind='ns_exo_global_containment_plan',status='declared_not_executed',scope='Original APP4c raw geometry diagnostic only',
               source=identity['source'],driver=fingerprint(args.driver),build=fingerprint(args.driver.parent/'build.json'),origin_project=str(app),
               original_app_source_commit=APP_COMMIT,input_authority=fingerprint(staging),inputs=pins,large_hash_deferred_to_native_run=True,
               expected_fine_node_records=7183990,expected_coarse_tetrahedra=156679,coordinate_units='cm',tolerances=TOLERANCES,
               timeout_seconds=args.timeout_seconds,max_predicate_pairs=2000000000,chunk_nodes=16384,leaf_size=16,
               all_large_results_pending=True,actual_native_queries=0,actual_submissions=0,pde_qualified=False,performance_qualified=False)
    save(args.output,value);return value


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
    q=sub.add_parser('build');q.add_argument('--netcdf-prefix',type=Path,required=True);q.add_argument('--output',type=Path,required=True)
    q=sub.add_parser('run');q.add_argument('--driver',type=Path,required=True);q.add_argument('--fine',type=Path,required=True);q.add_argument('--coarse',type=Path,required=True)
    q.add_argument('--fine-sha256',required=True);q.add_argument('--coarse-sha256',required=True);q.add_argument('--expected-fine-nodes',type=int,required=True);q.add_argument('--expected-coarse-cells',type=int,required=True)
    q.add_argument('--output',type=Path,required=True);q.add_argument('--timeout-seconds',type=int,required=True);q.add_argument('--max-predicate-pairs',type=int,default=2000000000)
    q.add_argument('--chunk-nodes',type=int,default=16384);q.add_argument('--leaf-size',type=int,default=16);q.add_argument('--all-pairs',action='store_true')
    q=sub.add_parser('plan');q.add_argument('--driver',type=Path,required=True);q.add_argument('--project',type=Path,required=True);q.add_argument('--output',type=Path,required=True);q.add_argument('--timeout-seconds',type=int,required=True)
    args=p.parse_args();result={'build':build,'run':run,'plan':plan}[args.action](args)
    print(json.dumps(dict(action=args.action,passed=result.get('passed'),status=result.get('status'))))
    return 1 if result.get('passed') is False else 0


if __name__=='__main__':raise SystemExit(main())
