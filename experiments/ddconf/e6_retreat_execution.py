#!/usr/bin/env python3
"""Fixed Y65-K64 P retreat diagnostic; original TetGen and three actual P1 E checks.

Prepare/run only. No scheduler call, PDE solve, volume control or source edit.
"""
import argparse
import ctypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import time
import traceback

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE/'numerics'))
import e6_terminal_retreat as retreat

BASE = Path('/home/share/nsls_chenrl/ns-exo-port-20261119')
CONSTRUCTOR = BASE/'ddconf-e6-plc-vpe-v4-dev-20261120/ns-exo'
PRODUCTS = CONSTRUCTOR/'runs/ddconf/e6/formal-plan-indexed-001/products'
DRIVER = CONSTRUCTOR/'build/e6-tetgen-001/e6_tetgen_driver'
APP = BASE/'ddconf-rc-registered-integrated-v4-dev-20261120/ns-exo'
PROFILE = BASE/'runtime-profiles/szcs-neon-20261120/profile-001/szcs-neon.sh'
PINS = dict(app_source='9d1c360ad75324da1ac157012a55f5d5de7ab115',
    numerical_sources='183999c89bb0135435937ab1f4de83db1acdb5a5e6732aa448e5dfe2b683ad70',
    binary='21498cfc3c8f7166749f20d435e4c6c8385ec975671acce761140fef8ccdbf83',
    build='231a00aa8e4fdf8a637cc7094743f35466427d8d2b740d0d8717b4aef1500797',
    petsc='48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502',
    profile='a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948',
    driver='c2ada39036ec266c9779421ba58ee61fbda3e9bc02a0c7df1fb6fa5ccfe7a5ea',
    driver_build='b8ebf037dcdff71b98cf249f55127770e3d4dff41bf5c87141315e392d21d7d7',
    fine='4af69be5340d281ac9982af9e9f9e56c8692d0955d76856477cfaafc1aaec7cf',
    graph='89b27bab872cabb4e7cd073d1c40c89c00c0b55b01fba03aef126dcda60bec52',
    quarter_mesh='2229604b61e5cc5f77be9b853b2f4bfe4200eabf5e627882c477bbbc72dc3dab',
    quarter_recipe='1db34ede9b0d429e95a1f8557d4ec44ece171b152b65e3573f38bcfd6ed479e6',
    quarter_points='482f3d669ce67a52fef82171787372e784eeda367be65c26dce17c38b2c1ee09')
BUDGET = dict(native_seconds=900, controller_seconds=780, outer_seconds=840,
    tetgen_child_seconds=60, transfer_child_seconds=120, resource_probe_seconds=30,
    resource_MPI_children=1,FE_MPI_children=3,ranks=1, nodes=1,
    cores_per_rank=1, memory_mb_per_rank=2048, exclusive=False)
LABELS = (('025', .25), ('050', .50), ('100', 1.))
LIBRARY_LIMITS = dict(max_files=96, per_file_bytes=256*1024**2, total_bytes=1024**3,
                      chunk_bytes=1024**2, ldd_seconds=10)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec); spec.loader.exec_module(value)
    return value


def library_fingerprint(path):
    """Libraries have their own bounded streaming contract, not the mesh cap."""
    path = Path(path).resolve(strict=True); before = path.stat()
    require(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= LIBRARY_LIMITS['per_file_bytes'],
            'Runtime library size/type limit: '+str(path)+' bytes='+str(before.st_size))
    digest = hashlib.sha256(); total = 0
    with path.open('rb') as stream:
        while True:
            data = stream.read(LIBRARY_LIMITS['chunk_bytes'])
            if not data: break
            total += len(data); require(total <= LIBRARY_LIMITS['per_file_bytes'], 'Runtime library grew past limit')
            digest.update(data)
    after = path.stat(); key = lambda value: (value.st_dev,value.st_ino,value.st_size,value.st_mtime_ns)
    require(total == before.st_size and key(after) == key(before), 'Runtime library changed during streaming hash')
    return dict(path=str(path), bytes=total, sha256=digest.hexdigest())


def runtime_libraries(binary, output):
    """Keep ldd output even if a later descriptor/size/hash check refuses it."""
    receipt = dict(kind='ns_exo_e6_retreat_runtime_libraries', passed=False,
        argv=['ldd',str(binary)], limits=LIBRARY_LIMITS, actual_libraries=[],started_ns=time.time_ns())
    try:
        child = subprocess.run(receipt['argv'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                               text=True,timeout=LIBRARY_LIMITS['ldd_seconds'])
        receipt.update(returncode=child.returncode,stdout=child.stdout,stderr=child.stderr)
        require(child.returncode == 0 and 'not found' not in child.stdout, 'Runtime library unresolved')
        paths = sorted({Path(match.group(1)).resolve(strict=True) for line in child.stdout.splitlines()
            for match in [re.search(r'(?:=>\s*)?(/\S+)\s+\(0x',line)] if match})
        require(0 < len(paths) <= LIBRARY_LIMITS['max_files'], 'Runtime library count limit')
        require(sum(p.stat().st_size for p in paths) <= LIBRARY_LIMITS['total_bytes'], 'Runtime library total byte limit')
        for path in paths: receipt['actual_libraries'].append(library_fingerprint(path))
        receipt['passed'] = True
        return receipt['actual_libraries']
    except BaseException as exc:
        receipt['error'] = type(exc).__name__+': '+str(exc)
        raise
    finally:
        receipt['finished_ns'] = time.time_ns()
        with Path(output).open('x',encoding='utf-8',newline='\n') as stream:
            json.dump(receipt,stream,indent=2,allow_nan=False);stream.write('\n')


def runtime_netcdf(constructor, output):
    lib = constructor.exo.load_netcdf(); supplied = Path(lib._name)
    if supplied.is_absolute(): actual = supplied.resolve(strict=True)
    else:
        paths = {Path(line.split()[-1]).resolve(strict=True) for line in Path('/proc/self/maps').read_text().splitlines()
                 if '/libnetcdf.so' in line and line.split()[-1].startswith('/')}
        require(len(paths) == 1, 'Unique actually loaded libnetcdf required');actual = paths.pop()
    lib.nc_inq_libvers.restype = ctypes.c_char_p
    return dict(load_argument=lib._name,actual_file=library_fingerprint(actual),
        version=lib.nc_inq_libvers().decode(),actual_dependencies=runtime_libraries(actual,output))


def capture_libraries(constructor, output, label):
    return dict(app=runtime_libraries(APP/'ns_fem',output/('libraries-app-'+label+'.json')),
        tetgen=runtime_libraries(DRIVER,output/('libraries-tetgen-'+label+'.json')),
        netcdf=runtime_netcdf(constructor,output/('libraries-netcdf-'+label+'.json')))


def context():
    sys.path.insert(0, str(CONSTRUCTOR/'experiments/ddconf'))
    constructor = module('retreat_original_constructor', CONSTRUCTOR/'experiments/ddconf/construct.py')
    sys.path.insert(0, str(APP/'experiments/ddconf'))
    entry = module('retreat_actual_public_entry', APP/'experiments/ddconf/run.py')
    return constructor, entry


def validate_config(config):
    require(config.get('kind') == 'ns_exo_e6_retreat_config' and config.get('schema_version') == 1,
            'Unknown retreat configuration')
    require(config.get('pins') == PINS and config.get('budgets') == BUDGET and
            config.get('factors') == [v for _, v in LABELS] and config.get('quotas') == [22,22,19],
            'Fixed experiment source/budget/retreat/quota differs')
    require(config.get('pde_executed') is False and config.get('performance_qualified') is False,
            'This diagnostic cannot admit PDE or timing results')


def guarded(constructor, entry):
    fp = constructor.fingerprint
    state = entry.git_state(APP)
    require(state['commit'] == PINS['app_source'] and state['clean'], 'Frozen clean APP required')
    require(entry.numerical_sources(APP)['sha256'] == PINS['numerical_sources'], 'Numerical source differs')
    for path, name in [(APP/'ns_fem','binary'), (APP/'build/ddconf-build.json','build'),
            (PROFILE,'profile'), (DRIVER,'driver'), (DRIVER.parent/'build.json','driver_build'),
            (CONSTRUCTOR/'geometry/y65/fine.e','fine'), (CONSTRUCTOR/'geometry/y65/graph.txt','graph'),
            (PRODUCTS/'y65/K64/P/coarse.e','quarter_mesh'),
            (PRODUCTS/'y65/K64/P-recipe.json','quarter_recipe'),
            (PRODUCTS/'y65/K64/P-points.txt','quarter_points')]:
        require(fp(path)['sha256'] == PINS[name], 'Original pinned '+name+' changed')
    require(entry.build_receipt(APP,APP/'ns_fem',True)['validated'], 'Actual APP build validation failed')
    require(entry.dependency_evidence(APP/'ns_fem',APP)['actual_libpetsc']['sha256'] == PINS['petsc'], 'Actual PETSc differs')
    original = constructor.verify_driver(DRIVER)
    require(original['receipt']['code']['commit'] == 'cb270a733a9d7df373b93afb520d6f2e037b5985', 'Original TetGen build source differs')
    for row in original['receipt']['code']['files']:
        require(fp(row['path']) == row, 'Original constructor source differs')
    require(constructor.code_identity()['git_clean'], 'Original constructor must remain clean')
    return original


def files_to_stage():
    values = [(CONSTRUCTOR/'geometry/y65/fine.e','geometry/y65/fine.e'),
        (CONSTRUCTOR/'geometry/y65/graph.txt','geometry/y65/graph.txt')]
    values.extend((CONSTRUCTOR/'cases/boundary/y65'/name,'cases/boundary/y65/'+name)
                  for name in ('boundary.json','inlet.dat','outlets.csv'))
    values.extend((PRODUCTS/'y65/K64'/name,'quarter/'+name) for name in ('P-points.txt','P-recipe.json'))
    values.extend((PRODUCTS/'y65/K64/P'/name,'quarter/'+name) for name in
                  ('coarse.e','construction.json','quality-rows.json','tetgen.json'))
    values.extend((PRODUCTS/'y65'/name,'proofs/'+name) for name in ('source.json','PLC.json'))
    values.append((PRODUCTS/'result.json','proofs/original-construction-result.json'))
    return values


def transfer_argv(inputs, directory):
    return ['bash',str(APP/'experiments/ddconf/platforms/launch.sh'),'szcs','1',str(APP/'ns_fem'),
        '-skip_petscrc','-mesh',str(inputs/'geometry/y65/fine.e'),'-mesh_coarse',str(directory/'coarse.e'),
        '-bc_config',str(inputs/'cases/boundary/y65/boundary.json'),'-outlet_bc','rc',
        '-mesh_coarse_repart','wrap','-mesh_fine_overlap','1','-mesh_coarse_overlap','1',
        '-dm_plex_hash_location','-petscpartitioner_type','parmetis','-vel_petscspace_degree','1',
        '-pres_petscspace_degree','1','-ddconf_transfer_export_prefix',str(directory/'transfer'),
        '-mesh_interp_probe','-ddconf_transfer_check','-options_view']


def resource_check(worker, launch, job):
    require(worker.get('kind')=='ns_exo_e6_retreat_bound_cpu_observation' and worker.get('schema_version')==1 and
            worker.get('scheduler_job_id')==job and type(worker.get('rank')) is int and worker['rank']==0 and
            type(worker.get('pid')) is int and worker['pid']>0 and isinstance(worker.get('cpus'),list) and
            len(worker['cpus'])==1 and type(worker['cpus'][0]) is int and worker['cpus'][0]>=0 and
            isinstance(worker.get('executable'),str) and worker['executable'].startswith('/') and
            isinstance(worker.get('cgroup'),str) and job in worker['cgroup'],
            'Actual bound worker identity invalid')
    rows=launch.get('rank_records',[])
    require(launch.get('passed') is True and launch.get('actual_ranks')==launch.get('requested_ranks')==1 and
            launch.get('launcher_exit')==0 and launch.get('process_manager')=='drun-pmix' and
            launch.get('scheduler',{}).get('job_id')==job and launch.get('binding_check',{}).get('passed') is True and
            launch.get('transport_environment_check',{}).get('passed') is True and len(rows)==1 and
            launch.get('hosts')==[worker['host']], 'Bound resource launcher differs')
    row=rows[0]
    require(type(row.get('rank')) is int and row['rank']==0 and row.get('pid')==worker['pid'] and
            row.get('host')==worker['host'] and row.get('scheduler_job_id')==job and row.get('cpus')==worker['cpus'] and
            row.get('executable')==worker.get('executable') and
            row.get('process_context',{}).get('cgroup')==worker['cgroup'] and
            row.get('transport_environment',{}).get('values',{}).get('UCX_TLS')=='tcp,sm,self',
            'Actual resource worker does not match pre-exec witness')
    return worker['cpus']


def prepare(output):
    c, entry = context(); driver = guarded(c, entry)
    output = c.fresh(output); inputs = c.fresh(output/'inputs'); rows = []
    for original, relative in files_to_stage():
        before = c.fingerprint(original); target = inputs/relative; target.parent.mkdir(parents=True,exist_ok=True)
        with target.open('xb') as stream: stream.write(original.read_bytes())
        after = c.fingerprint(target)
        require((before['bytes'],before['sha256']) == (after['bytes'],after['sha256']) and c.fingerprint(original) == before,
                'Original byte-copy failed')
        rows.append(dict(original=before,copy=after))
    recipe = c.load(inputs/'quarter/P-recipe.json')
    all_points = [tuple(map(float,line.split())) for line in (inputs/'quarter/P-points.txt').read_text().splitlines()]
    plc = c.load(inputs/'proofs/PLC.json'); require(len(all_points) == len(plc['points'])+64, 'Original point budget differs')
    graph = (inputs/'geometry/y65/graph.txt').read_text()
    for _, factor in LABELS: retreat.redistribute(graph,recipe,all_points[-64:],factor)
    original = c.load(inputs/'quarter/construction.json')
    require(original['generation_passed'] and original['method'] == 'P' and original['case'] == 'y65' and original['budget'] == 64,
            'Original P construction did not pass')
    top = c.load(inputs/'proofs/original-construction-result.json')
    require(top['generation_passed'] and top['executed_rows'] == top['expected_rows'] == 12 and top['unexecuted_rows'] == 0,
            'Original twelve-row construction must be complete')
    readers = [APP/'experiments/ddconf/numerics'/name for name in ('compare_dofs.py','compare_frozen.py')]
    worker=HERE/'numerics/e6_retreat_binding_worker.py'
    code = [c.fingerprint(__file__),c.fingerprint(retreat.__file__),c.fingerprint(worker),*c.code_identity()['files'],
            *(c.fingerprint(p) for p in readers)]
    config = dict(schema_version=1,kind='ns_exo_e6_retreat_config',pins=PINS,budgets=BUDGET,
        factors=[v for _,v in LABELS],quotas=[22,22,19],output=str(output/'execution'),inputs=str(inputs),
        source_files=code,input_files=rows,driver=driver,profile=c.fingerprint(PROFILE),
        actual_APP=dict(state=entry.git_state(APP),numerical_sources=entry.numerical_sources(APP),
                        binary=c.fingerprint(APP/'ns_fem'),build=c.fingerprint(APP/'build/ddconf-build.json')),
        pde_executed=False,performance_qualified=False,
        scope='quarter original geometry reused;two P-only retreat variants;three actual P1 interpolation support measurements')
    validate_config(config); c.save(output/'config.json',config)
    preview = [sys.executable,'-B',str(Path(__file__).resolve()),'run','--config',str(output/'config.json')]
    steps=[]
    for label,factor in LABELS:
        directory=output/'execution'/label
        steps.append(dict(label=label,factor=factor,
            geometry='original byte copy' if factor == .25 else 'new fixed-quota P generation',
            intended_tetgen_argv=None if factor == .25 else [str(DRIVER),str(directory/'input.txt'),str(directory/'tetgen.json')],
            intended_MPI_argv=transfer_argv(inputs,directory),MPI_timeout_seconds=120,
            future_outputs_not_observed=[str(directory/'coarse.e'),str(directory/'transfer-P.bin'),str(directory/'support.json')]))
    c.save(output/'execution-preview.json',dict(kind='ns_exo_e6_retreat_execution_preview',
        actual_MPI_executed=False,actual_TetGen_executed=False,steps=steps,
        intended_resource_MPI_argv=['bash',str(APP/'experiments/ddconf/platforms/launch.sh'),'szcs','1','/usr/bin/python3.9','-B',
            str(worker),'--output',str(output/'execution/resource-probe/worker.json')],
        resource_timeout_seconds=30,resource_scope='one actual bound CPU witness,followed by public parent affinity binding;not performance qualification',
        unrecognized_newer_APP_flags_not_used=['-mesh_transfer_point_export_dir','-mesh_transfer_owner_rows']))
    readiness = c.fresh(output/'library-metadata-readiness')
    actual_libraries = capture_libraries(c,readiness,'login')
    c.save(output/'preparation.json',dict(kind='ns_exo_e6_retreat_preparation',passed=True,
        config=c.fingerprint(output/'config.json'),command=preview,execution_preview=c.fingerprint(output/'execution-preview.json'),actual_MPI_executed=False,
        actual_TetGen_executed=False,allocation=BUDGET,library_capture_readiness=dict(scope='Login metadata capture only;compute closure still required',
            limits=LIBRARY_LIMITS,libraries=actual_libraries,receipts=[c.fingerprint(p) for p in sorted(readiness.iterdir())]),
        notes=['No volume V or edge E control is rerun.',
            'APP9d1 has the original E2 CSR/physical Vec exports;newer point-stream flags are not passed.']))
    return dict(passed=True,config=str(output/'config.json'),command=preview)


def support(prefix, all_points, surface_count):
    # Use the public independent PETSc binary readers; no solver gets called.
    sys.path.insert(0,str(APP/'experiments/ddconf/numerics'))
    from compare_dofs import keyed_dofs
    from compare_frozen import read_csr
    fine = list(keyed_dofs(Path(str(prefix)+'-nonaffine'))[0])
    coarse = list(keyed_dofs(Path(str(prefix)+'-coarse-sample'))[0])
    nr,nc,lengths,columns,values = read_csr(Path(str(prefix)+'-P.bin'))
    require(nr == len(fine) == 5705 and nc == len(coarse) == 2145, 'Actual P1 transfer dimensions differ')
    return retreat.column_support(coarse,lengths,columns,values,all_points,surface_count)


def launch_check(launch, job):
    require(launch.get('passed') is True and launch.get('actual_ranks') == 1 and
            launch.get('requested_ranks') == 1 and launch.get('launcher_exit') == 0 and
            len(launch.get('hosts',[])) == 1 and launch.get('process_manager') == 'drun-pmix' and
            launch.get('binding_check',{}).get('passed') is True and
            launch.get('transport_environment_check',{}).get('passed') is True,
            'Original one-rank launch/binding did not pass')
    rows = launch.get('rank_records',[])
    require(len(rows) == 1 and type(rows[0].get('rank')) is int and rows[0]['rank'] == 0 and
            type(rows[0].get('pid')) is int and rows[0]['pid'] > 0 and
            rows[0].get('scheduler_job_id') == job and rows[0].get('executable') == str(APP/'ns_fem') and
            str(launch.get('scheduler',{}).get('job_id')) == job,
            'Original launch/job/rank evidence differs')
    require(rows[0].get('transport_environment',{}).get('values',{}).get('UCX_TLS') == 'tcp,sm,self', 'Actual transport differs')


def run(config_path):
    c, entry = context(); config = c.load(config_path); validate_config(config); guarded(c, entry)
    fp = c.fingerprint
    worker=HERE/'numerics/e6_retreat_binding_worker.py'
    expected_code = [fp(__file__),fp(retreat.__file__),fp(worker),*c.code_identity()['files'],
            *(fp(APP/'experiments/ddconf/numerics'/name) for name in ('compare_dofs.py','compare_frozen.py'))]
    require(config['source_files'] == expected_code and config['profile'] == fp(PROFILE), 'Prepared source/profile inventory differs')
    inputs = Path(config['inputs']); output_path = Path(config['output'])
    require(inputs.is_absolute() and output_path.is_absolute() and inputs.parent == output_path.parent and
            inputs.name == 'inputs' and output_path.name == 'execution' and
            len(config['input_files']) == len(files_to_stage()), 'Output/input closure layout differs')
    for value,(original,relative) in zip(config['input_files'],files_to_stage()):
        require(value['original']['path'] == str(original) and value['copy']['path'] == str(inputs/relative) and
                (value['original']['bytes'],value['original']['sha256']) == (value['copy']['bytes'],value['copy']['sha256']),
                'Prepared exact input-copy inventory differs')
        require(fp(value['original']['path']) == value['original'] and fp(value['copy']['path']) == value['copy'], 'Original/staged input changed')
    output = c.fresh(output_path); deadline = time.monotonic()+780
    require(str(os.environ.get('CCS_JOB_ID','')).isdigit() and os.sched_getaffinity(0), 'Own shared allocation required')
    require(all(os.environ.get(k) == '1' for k in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS')), 'Single-thread environment required')
    result = dict(kind='ns_exo_e6_terminal_retreat_measurements',schema_version=1,passed=False,
        native_job_id=os.environ['CCS_JOB_ID'],config=fp(config_path),rows=[],started_ns=time.time_ns(),
        orchestrator_affinity_before=sorted(os.sched_getaffinity(0)),budgets=BUDGET,inputs_unchanged=False,source_unchanged=False,
        pde_executed=False,performance_qualified=False,baseline_full_transfer_equivalence_proved=False,
        independent_native_and_baseline_E_post_audit_required=True,libraries_before=None,library_capture_limits=LIBRARY_LIMITS,
        libraries_unchanged=False)
    def expired(_signum,_frame): raise TimeoutError('Fixed retreat controller deadline')
    previous = signal.signal(signal.SIGALRM,expired); signal.alarm(780)
    try:
        libraries_before = capture_libraries(c,output,'before');result['libraries_before']=libraries_before
        resource=c.fresh(output/'resource-probe');c.fresh(resource/'launch')
        argv=['bash',str(APP/'experiments/ddconf/platforms/launch.sh'),'szcs','1','/usr/bin/python3.9','-B',
              str(worker),'--output',str(resource/'worker.json')]
        old=os.environ.copy();os.environ.update(DDCONF_RUN_DIR=str(resource/'launch'),DDCONF_THREADS='1',
            DDCONF_EXPECT_NODES='1',UCX_TLS='tcp,sm,self',NS_EXO_PLATFORM_ENV=str(PROFILE),BENCH_PYTHON='/usr/bin/python3.9')
        try:observed=c.run_child(argv,resource/'child',30,deadline)
        finally:os.environ.clear();os.environ.update(old)
        require(observed['passed'],'Actual resource probe/cleanup failed')
        cpus=resource_check(c.load(resource/'worker.json'),c.load(resource/'launch/launch-evidence.json'),result['native_job_id'])
        require(set(cpus)<=set(os.sched_getaffinity(0)),'Observed reserved CPU is outside parent allowed mask')
        os.sched_setaffinity(0,cpus);require(sorted(os.sched_getaffinity(0))==cpus,'Parent CPU binding failed')
        result['resource_binding']=dict(scope='parent bound to actual own-job one-rank witnessed CPU;not kernel isolation/performance',
            worker=fp(resource/'worker.json'),launch=fp(resource/'launch/launch-evidence.json'),execution=fp(resource/'child/execution.json'),
            orchestrator_affinity_after=cpus)
        source = c.read_source(inputs,'y65'); surface_count = len(source['surface_points'])
        require(source['PLC_signature'] == c.load(inputs/'proofs/source.json')['PLC_signature'], 'Original PLC changed')
        recipe = c.load(inputs/'quarter/P-recipe.json')
        quarter_all = [tuple(map(float,line.split())) for line in (inputs/'quarter/P-points.txt').read_text().splitlines()]
        graph = (inputs/'geometry/y65/graph.txt').read_text()
        for label,factor in LABELS:
            require(time.monotonic() < deadline, 'Deadline before next independent row')
            row = dict(label=label,factor=factor,generation_passed=False,fe_support_observed=False,passed=False)
            directory = c.fresh(output/label)
            try:
                interior,sampling = retreat.redistribute(graph,recipe,quarter_all[-64:],factor)
                sampling['point_witnesses'] = [source['domain'].check_point(p) for p in interior]
                # P prescribes points only. These segment witnesses do not add edges.
                sampling['segment_witnesses'] = [source['domain'].check_segment(interior[a],interior[b])
                    for branch in sampling['branches'] for a,b in zip(
                        [0]+list(range(branch['terminal_point_index']-branch['allocated_points']+1,branch['terminal_point_index'])),
                        range(branch['terminal_point_index']-branch['allocated_points']+1,branch['terminal_point_index']+1))]
                c.save(directory/'recipe.json',sampling); points = source['surface_points']+interior
                require(points[:surface_count] == quarter_all[:surface_count], 'Surface/order differs')
                point_file = directory/'points.txt'; c.write_text(point_file,c.text_points(points))
                mesh = directory/'coarse.e'
                if factor == .25:
                    require(point_file.read_bytes() == (inputs/'quarter/P-points.txt').read_bytes(), 'Quarter point bytes changed')
                    with mesh.open('xb') as stream: stream.write((inputs/'quarter/coarse.e').read_bytes())
                    quality = c.load(inputs/'quarter/construction.json')['audit']['quality']
                    row.update(generation_passed=True,generation_scope='reused original 2192519 P bytes;no TetGen rerun',quality=quality)
                else:
                    backend_input, raw = directory/'input.txt',directory/'tetgen.json'
                    c.backend_input(backend_input,point_file,points,source['facets'],[])
                    execution = c.run_child([str(DRIVER),str(backend_input),str(raw)],directory/'backend',60,deadline,[(raw,32*1024**2)])
                    row['backend_execution'] = fp(directory/'backend/execution.json')
                    require(execution['passed'], 'Original TetGen child/cleanup failed')
                    data = c.load(raw); tets,_,audit = c.backend_output(data,points,source['facets'],[],source)
                    quality_rows = audit['quality'].pop('rows'); c.save(directory/'quality-rows.json',quality_rows)
                    fields = c.nodal_fields(source,interior,sampling['point_witnesses'])
                    c.write_exodus(mesh,points,tets,source['facets'],source['side_sets'],fields)
                    readback = c.reread_exodus(mesh,points,tets,source['facets'],source['side_sets'],fields)
                    inlet = {s['id'] for s in source['side_sets'] if s['role'] == 'inlet'}
                    before = c.inlet_shape_flux(source['points'],source['original_facets'],source['fields'],source['field_names'],inlet)
                    after = c.inlet_shape_flux(points,source['facets'],fields,source['field_names'],inlet)
                    require(before == after, 'Fixed inlet surface/profile changed')
                    row.update(generation_passed=True,generation_scope='new P-only fixed-quota retreat',audit=audit,
                        quality=audit['quality'],readback=readback,inlet_shape_flux=dict(passed=True,fine=before,coarse=after))
                row['mesh'] = fp(mesh); c.fresh(directory/'launch'); prefix = directory/'transfer'
                command = transfer_argv(inputs,directory)
                env = os.environ.copy(); env.update(DDCONF_RUN_DIR=str(directory/'launch'),DDCONF_THREADS='1',
                    DDCONF_EXPECT_NODES='1',UCX_TLS='tcp,sm,self',NS_EXO_PLATFORM_ENV=str(PROFILE),BENCH_PYTHON='/usr/bin/python3.9')
                old = os.environ.copy(); os.environ.update(env)
                try: execution = c.run_child(command,directory/'fe',120,deadline)
                finally: os.environ.clear(); os.environ.update(old)
                row['fe_execution'] = fp(directory/'fe/execution.json'); require(execution['passed'], 'Original E2 child/cleanup failed')
                launch = c.load(directory/'launch/launch-evidence.json'); launch_check(launch,result['native_job_id'])
                require(launch['rank_records'][0]['cpus']==cpus,'FE child CPU differs from the own-allocation resource witness')
                observed = support(prefix,points,surface_count); c.save(directory/'support.json',observed)
                row.update(fe_support_observed=True,support=fp(directory/'support.json'),actual_coarse_dofs=observed['actual_coarse_dofs'],
                    actual_fine_dofs=observed['actual_fine_dofs'],empty_columns=observed['empty_columns'],
                    fully_empty_interior_points=observed['fully_empty_interior_points'],launch=fp(directory/'launch/launch-evidence.json'))
                if factor == .25:
                    require(observed['empty_columns'] == 4 and observed['fully_empty_interior_points'] == [22],
                            'Original quarter point-support calibration differs;retain actual failure')
                row['passed'] = True
            except Exception as exc:
                row.update(error=type(exc).__name__+': '+str(exc),traceback=traceback.format_exc())
            c.save(directory/'row.json',row); result['rows'].append(row)
        guarded(c,entry)
        require(all(fp(value['path']) == value for value in config['source_files']+[config['profile']]), 'Final source/profile changed')
        require(all(fp(value[k]['path']) == value[k] for value in config['input_files'] for k in ('original','copy')), 'Final input changed')
        libraries_after = capture_libraries(c,output,'after')
        require(libraries_before == libraries_after, 'Actual library content/loader closure differs')
        result.update(inputs_unchanged=True,source_unchanged=True,libraries_unchanged=True,libraries_after=libraries_after,
            passed=len(result['rows']) == 3 and all(r['passed'] for r in result['rows']))
    except BaseException as exc:
        result.update(error=type(exc).__name__+': '+str(exc),traceback=traceback.format_exc())
    finally:
        signal.alarm(0); signal.signal(signal.SIGALRM,previous);result['finished_ns']=time.time_ns()
        result['scope']='geometry plus actual constrained P1 interpolation column support;no PDE solve;not a performance/scaling qualification'
        c.save(output/'result.json',result)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='action',required=True)
    p=sub.add_parser('prepare');p.add_argument('--output',type=Path,required=True)
    p=sub.add_parser('run');p.add_argument('--config',type=Path,required=True)
    args=parser.parse_args()
    value=prepare(args.output) if args.action == 'prepare' else run(args.config)
    print(json.dumps(dict(passed=value['passed'],action=args.action)))
    return 0 if value['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
