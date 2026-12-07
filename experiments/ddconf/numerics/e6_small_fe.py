#!/usr/bin/env python3
"""Fixed-input V/P/E comparisons with the original 8256 Dawn executable.

No constructor, installed PETSc or application source is modified.  This is a
small mathematical comparison, not a formal large-run/performance admission.
"""
import argparse
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from typing import NamedTuple

COMMIT = '8256b5b437e8d7264873ec7c9696a386649cb120'
NUM = '1a1e0c186ebbea34cf380c27d9695b7f550df69db236c9dae4e97f0bc117f813'
BINARY = '7240558721884af3a82dce59f0b6aebeb0b5ac146d349d654b272339d419100e'
PETSC = '664904d19e7732bbcf81ec0a10fc1ecc8c9ef7ca6fd4165b70e19be76a0e6f31'
OWNER = '5d12a9ae02b1ab7c3dea5715331e216ee844547f95e39c3b66cde7ab653f7df2'
COMMON = '4a5fd7ef65749b50a92b9ce48ec3c5eeb4f0ed01c7a45809dcf090862c17006d'
GEOMETRY_INDEX = 'b1d61c9d12813ca74e9092aac91229f8e6639e62aae5b5cdc379f224e220dd77'
METHODS = ('V', 'P', 'E')
RANKS = (1, 2, 4)


class FixedGeometry(NamedTuple):
    case: str
    budget: int
    vertices: int
    fine_dofs: int
    coarse_dofs: int
    fine_sha: str
    coarse_sha: dict

    @property
    def name(self):
        return f'{self.case}-k{self.budget}'

    @property
    def input_name(self):
        return f'runs/ddconf/e6-{self.name}-inputs-001'

    @property
    def campaign(self):
        return f'e6-{self.name}-fe-001'

    @property
    def manifest_case(self):
        return f'{self.case}-e6-k{self.budget}'


Y30 = FixedGeometry('y30', 32, 2176, 4432, 1736,
    '53db875f354bdc01ffe1258b5ac4452e421d26d119289ff862aa89df0ac702e5',
    {'V': '967e3da5bd6e68907d4e6ac230de2eab0ba9a3470641df9c082d20dde2463708',
     'P': 'f7e35c7640f9fa00f076e22e4945d1d30d82d443b6edbe167d354831aa48d45c',
     'E': 'f7e35c7640f9fa00f076e22e4945d1d30d82d443b6edbe167d354831aa48d45c'})
Y65 = FixedGeometry('y65', 64, 2705, 5705, 2145,
    '4af69be5340d281ac9982af9e9f9e56c8692d0955d76856477cfaafc1aaec7cf',
    {'V': 'c266315fba9a95d9e44e2aef3e93d07f19819b87c871f249fb84f18db48fd82a',
     'P': '2229604b61e5cc5f77be9b853b2f4bfe4200eabf5e627882c477bbbc72dc3dab',
     'E': '9789c704a6ede5d2441b8f2aee9bfd3393862b1f72e42c7cd9ad4c1236fef75f'})
GEOMETRIES = {g.name:g for g in (Y30, Y65)}


def require(value, message):
    if not value:
        raise ValueError(message)


def fp(path, cap=64*1024**2):
    path = Path(path).absolute()
    before = path.stat()
    require(path.is_file() and not path.is_symlink() and before.st_size <= cap, 'Bounded regular file required')
    with path.open('rb') as stream:
        raw = stream.read(before.st_size+1)
    after = path.stat()
    require(len(raw) == before.st_size and (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns) ==
            (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns), 'File changed while read')
    return dict(path=str(path), bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())


def read(path, cap=4*1024**2):
    record = fp(path, cap)
    with Path(path).open('rb') as stream:
        raw = stream.read(record['bytes']+1)
    require(len(raw) == record['bytes'] and hashlib.sha256(raw).hexdigest() == record['sha256'], 'Metadata changed before parsing')
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, 'Duplicate JSON key')
            result[key] = value
        return result
    def number(value):
        value = float(value)
        require(math.isfinite(value), 'Nonfinite JSON')
        return value
    data = json.loads(raw, object_pairs_hook=pairs, parse_float=number,
                      parse_constant=lambda s: require(False, 'Nonfinite JSON'))
    require(fp(path,cap) == record, 'Metadata changed while parsing')
    return data


def save(path, value):
    with Path(path).open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(value,stream,indent=2,allow_nan=False)
        stream.write('\n')


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name,path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def app_modules(app):
    sys.path.insert(0,str(app/'experiments/ddconf/numerics'))
    sys.path.insert(0,str(app/'experiments/ddconf'))
    return load_module('e6_public_entry',app/'experiments/ddconf/run.py')


def validate_geometry(inputs, closure, geometry=Y30):
    require(closure.get('kind') == f'ns_exo_e6_{geometry.case}_k{geometry.budget}_closed_inputs' and
            closure.get('geometry_archive_index_sha256') == GEOMETRY_INDEX,
            'Closed 2192519 original index required')
    names = set()
    for row in closure['files']:
        name = row['relative_path']
        require(name not in names and not Path(name).is_absolute() and '..' not in Path(name).parts, 'Unsafe/duplicate input path')
        names.add(name)
        actual = fp(inputs/name,8*1024**2)
        require((actual['bytes'],actual['sha256']) == (row['bytes'],row['sha256']), 'Staged original identity differs')
    require(0 < len(names) <= 64 and sum(r['bytes']for r in closure['files']) <= 16*1024**2, 'Small input closure cap')
    needed = {'fine.e','graph.txt','BC/boundary.json','BC/inlet.dat','BC/outlets.csv',
              'proofs/result.json','proofs/native.stdout','proofs/source.json','proofs/PLC.json'}
    needed.update(m+'/'+name for m in METHODS for name in ('coarse.e','construction.json'))
    require(needed <= names, 'Required input/proof omitted from closure')
    top = read(inputs/'proofs/result.json')
    require(top.get('kind') == 'ns_exo_e6_construction_result' and top.get('generation_passed') is True and
            top.get('executed_rows') == top.get('expected_rows') == 12 and top.get('unexecuted_rows') == 0 and
            all(top.get(k) is True for k in ('code_unchanged','driver_unchanged','netcdf_unchanged','source_unchanged')),
            'Whole new geometry batch must have closed successfully')
    native = read(inputs/'proofs/native.stdout')['data']['successData']
    require(len(native) == 1 and str(native[0]['jobId']) == '2192519' and native[0]['state'] == 'SUCCEEDED' and
            native[0]['exitCode'] == native[0]['jobExitCode'] == 0, 'Original geometry native terminal differs')
    source = read(inputs/'proofs/source.json')
    require(source['case'] == geometry.case and
            fp(inputs/'fine.e')['sha256'] == source['source']['sha256'] == geometry.fine_sha, 'Fine input differs')
    for value in source['BC_closure']:
        name = Path(value['path']).name
        local = inputs/('graph.txt' if name == 'graph.txt' else 'BC/'+name)
        actual = fp(local)
        require((actual['bytes'],actual['sha256']) == (value['bytes'],value['sha256']), 'Original BC/graph closure differs')
    records = {}
    for method in METHODS:
        value = read(inputs/method/'construction.json')
        require((value.get('case'),value.get('budget'),value.get('method'),value.get('generation_passed')) ==
                (geometry.case,geometry.budget,method,True), 'Wrong construction row')
        require(value['input']['PLC_signature'] == source['PLC_signature'] and
                value['free_dof']['input_derived_prediction'] == geometry.coarse_dofs and value['free_dof']['actual_petsc'] is None,
                'Fixed PLC/predicted DOF changed or masquerades as PETSc evidence')
        require(fp(inputs/method/'coarse.e')['sha256'] == value['output']['sha256'] == geometry.coarse_sha[method], 'Coarse mesh differs')
        require(value['audit']['exterior_markers_exact'] is True and value['audit']['face_incidence_one_or_two'] is True and
                value['exodus']['coordinate_and_field_bits_equal'] is True and
                value['exodus']['all_elem_side_markers_reconstructed'] is True and
                value['inlet_shape_flux']['passed'] is True, 'Geometry/BC source proof missing')
        records[method] = value
    require(records['P']['input']['point_file'] == records['E']['input']['point_file'], 'P/E ordered point identity differs')
    return records


def invoke(command, stem, timeout, app, owner_class, deadline, env=None):
    require(time.monotonic() < deadline, 'Controller cooperative deadline')
    start = time.monotonic()
    process = owner = None
    code = error = None
    with Path(str(stem)+'.stdout').open('xb') as stdout, Path(str(stem)+'.stderr').open('xb') as stderr:
        try:
            process = subprocess.Popen(command,cwd=app,env=env,stdout=stdout,stderr=stderr,stdin=subprocess.DEVNULL,start_new_session=True)
            owner = owner_class(process.pid)
            while process.poll() is None:
                owner.snapshot()
                if time.monotonic()-start > min(timeout,max(0.,deadline-start)):
                    raise TimeoutError('Finite child/controller deadline')
                time.sleep(.2)
            code = process.returncode
        except BaseException as exc:
            error = type(exc).__name__+': '+str(exc)
        finally:
            cleanup = owner.stop(process) if owner else dict(passed=process is None,remaining_running=[])
    row = dict(command=command,exit_code=code,error=error,wall_seconds=time.monotonic()-start,cleanup=cleanup,
               stdout=fp(str(stem)+'.stdout'),stderr=fp(str(stem)+'.stderr'),
               explicit_environment={k:env[k]for k in ('DDCONF_RUN_DIR','PYTHONPATH')if env is not None and k in env})
    save(str(stem)+'.json',row)
    return row


def public_args(app, manifest, action, phase, method, ranks, geometry=Y30):
    argv = [sys.executable,'-B',str(app/'experiments/ddconf/run.py'),'--root',str(app),'--manifest',str(manifest),action,
            '--experiment','E6','--case',geometry.manifest_case,'--method',method,'--phase',phase,'--composition','multiplicative',
            '--coarse-weight','1','--profile','controlled','--platform','dawn','--ranks',str(ranks),'--threads','1',
            '--campaign',geometry.campaign,'--run-id',phase+'-'+method+'-p'+str(ranks),'--role','validation','--timeout',str(120 if phase=='linear' else 60)]
    return argv+(['--frozen-export'] if phase=='linear' else [])


def same_fine_operator(left, right):
    ignored = {'-mesh_coarse','-mesh_coarse_repart','-bench_coarse_weight','-options_view_file','-log_view','-bench_frozen_export_prefix'}
    require({k:v for k,v in left['options'].items()if k not in ignored} ==
            {k:v for k,v in right['options'].items()if k not in ignored}, 'Noncoarse solver option changed')
    require(left['metadata']['shared_configuration_sha256'] == right['metadata']['shared_configuration_sha256'] and
            left['metadata']['executable']['sha256'] == right['metadata']['executable']['sha256'] == BINARY,
            'Different fine physics or executable')


def prepare(stage, geometry=Y30):
    app = stage/'ns-exo'
    entry = app_modules(app)
    require(entry.git_state(app)['commit'] == COMMIT and entry.git_state(app)['clean'], 'Pinned clean diagnostic APP required')
    require(entry.numerical_sources(app)['sha256'] == NUM and fp(app/'ns_fem')['sha256'] == BINARY, 'Source/binary identity differs')
    build = entry.build_receipt(app,app/'ns_fem',True)
    require(build['receipt']['dependencies']['actual_libpetsc']['sha256'] == PETSC, 'Dawn PETSc identity differs')
    inputs = app/geometry.input_name
    closure = read(inputs/'closure.json')
    records = validate_geometry(inputs,closure,geometry)
    from transfer_point_fixture import coordinates
    original = coordinates(inputs/'fine.e')
    require(len(original) == geometry.vertices, 'Original fine coordinate count differs')
    save(inputs/'original-coordinates.json',dict(schema_version=1,kind='ns_exo_transfer_original_coordinates',
         mesh=fp(inputs/'fine.e'),coordinates=original))
    manifest = read(app/'experiments/ddconf/manifest.json')
    manifest['methods'] = ['ras']+['e6-'+m for m in METHODS]
    manifest['cases'] = {geometry.manifest_case:dict(unit='cm',mesh=geometry.input_name+'/fine.e',boundary=geometry.input_name+'/BC/boundary.json',
        coarse_meshes={'e6-'+m:geometry.input_name+'/'+m+'/coarse.e' for m in METHODS},
        provenance={'kind':f'actual_2192519_fixed_PLC_{geometry.case}_k{geometry.budget}','closure':fp(inputs/'closure.json'),
                    'generation_only':True,'FE_admission':None,'solve_passed':None})}
    path = stage/'manifest.json'
    save(path,manifest)
    # Public manifest must be below this new isolated checkout.
    destination = inputs/'manifest.json'
    with destination.open('xb') as stream:
        stream.write(path.read_bytes())
    preview = stage/'previews'
    preview.mkdir()
    for phase, methods, ranks_list in [('mesh',['e6-'+m for m in METHODS],[1]),('linear',['ras']+['e6-'+m for m in METHODS],RANKS)]:
        for ranks in ranks_list:
            for method in methods:
                args = entry.parse_arguments(public_args(app,destination,'dry-run',phase,method,ranks,geometry)[3:])
                output = entry.output_path(app,args.campaign,args.run_id)
                options,files,identity = entry.solver_argv(app,manifest,args,output)
                save(preview/(args.run_id+'.json'),dict(command=public_args(app,destination,'run',phase,method,ranks,geometry),
                    options=options,inputs=entry.input_records(files,app),shared_configuration_sha256=identity))
    save(stage/'preparation.json',dict(kind='ns_exo_e6_small_FE_preparation',passed=True,ready_to_submit=True,
        original_app_commit=COMMIT,numerical_sources_sha256=NUM,binary=fp(app/'ns_fem'),build=build,
        input_closure=fp(inputs/'closure.json'),manifest=fp(destination),constructor_records={m:fp(inputs/m/'construction.json')for m in METHODS},
        geometry=geometry.name,predicted_coarse_dof=geometry.coarse_dofs,actual_petsc_coarse_dof=None,planned_MPI_launches=24,
        phases={'mesh':3,'transfer':9,'frozen_linear':12},controller_seconds=2400,native_seconds=2700,
        MPI_deadlines={'mesh':60,'transfer':60,'linear_launcher':120,'public_cli':150},
        scope='Small fixed-geometry mathematical comparison'))


def main_run(stage, geometry=Y30):
    app = stage/'ns-exo'
    out = stage/'execution-001'
    out.mkdir()
    start = time.monotonic()
    deadline = start+2400
    result = dict(kind='ns_exo_e6_small_FE_result',geometry=geometry.name,passed=False,scope='Small fixed-geometry FE comparison only',
                  performance_qualified=False,steps=[],errors=[],mesh=[],transfer=[],linear=[],physical_comparisons=[])
    try:
        require(os.environ.get('SLURM_JOB_ID','').isdigit() and os.environ.get('SLURM_NTASKS') == '4', 'Own four-core allocation required')
        save(out/'allocation.json',dict(job_id=os.environ['SLURM_JOB_ID'],hostname=socket.gethostname(),affinity=sorted(os.sched_getaffinity(0)),
                                     environment={k:v for k,v in os.environ.items()if k.startswith('SLURM_')}))
        for name,expected in [('runtime_probe_processes.py',OWNER),('runtime_probe_common.py',COMMON)]:
            require(fp(stage/'owner'/name)['sha256'] == expected, 'Owned helper fingerprint differs')
        sys.path.insert(0,str(stage/'owner'))
        from runtime_probe_processes import OwnedProcesses
        entry = app_modules(app)
        import transfer_point_compare as points
        inputs = app/geometry.input_name
        manifest = inputs/'manifest.json'
        closure = read(inputs/'closure.json')
        validate_geometry(inputs,closure,geometry)
        prepared = read(stage/'preparation.json')
        require(prepared.get('geometry', Y30.name) == geometry.name and
                prepared['input_closure'] == fp(inputs/'closure.json') and
                prepared['predicted_coarse_dof'] == geometry.coarse_dofs, 'Prepared geometry differs')
        source_before = entry.git_state(app)
        num_before = entry.numerical_sources(app)
        protected = {str(p):fp(p)for p in [Path(__file__),stage/'preparation.json',stage/'projection.py',
                     stage/'owner/runtime_probe_processes.py',stage/'owner/runtime_probe_common.py',
                     manifest,inputs/'closure.json',inputs/'original-coordinates.json',app/'ns_fem',app/'build/ddconf-build.json']}
        build = entry.build_receipt(app,app/'ns_fem',True)
        require(source_before['commit'] == COMMIT and source_before['clean'] and num_before['sha256'] == NUM and protected[str(app/'ns_fem')]['sha256'] == BINARY,
                'APP source/binary mismatch')
        require(entry.dependency_evidence(app/'ns_fem',app)['actual_libpetsc']['sha256'] == PETSC, 'Compute prelaunch PETSc differs')
        def call(command,name,seconds,env=None):
            row = invoke(command,out/name,seconds,app,OwnedProcesses,deadline,env)
            result['steps'].append(row)
            return row
        def process_ok(row):
            return row['exit_code'] == 0 and row['error'] is None and row['cleanup']['passed']
        call(['bash','-c','lscpu; cat /proc/self/status; cat /proc/self/cgroup'],'cpu',10)
        for method in METHODS:
            name = 'mesh-e6-'+method+'-p1'
            row = call(public_args(app,manifest,'run','mesh','e6-'+method,1,geometry),name,90)
            public = app/'runs/ddconf'/geometry.campaign/name
            value = read(public/'result.json') if (public/'result.json').is_file() else {}
            mesh = value.get('records',{}).get('mesh',[{}])[-1]
            good = process_ok(row) and value.get('passed') is True and mesh.get('fine_dofs') == str(geometry.fine_dofs) and mesh.get('coarse_dofs') == str(geometry.coarse_dofs)
            result['mesh'].append(dict(method=method,passed=good,actual=mesh,public_result=fp(public/'result.json')if value else None))
        groups = {}
        for ranks in RANKS:
            for method in METHODS:
                name = 'transfer-'+method+'-p'+str(ranks)
                directory = out/name
                directory.mkdir()
                (directory/'launch').mkdir()
                prefix = directory/'transfer'
                env = os.environ.copy()
                env['DDCONF_RUN_DIR'] = str(directory/'launch')
                command = ['bash',str(app/'experiments/ddconf/platforms/launch.sh'),'dawn',str(ranks),str(app/'ns_fem'),
                    '-skip_petscrc','-mesh',str(inputs/'fine.e'),'-mesh_coarse',str(inputs/method/'coarse.e'),
                    '-bc_config',str(inputs/'BC/boundary.json'),'-outlet_bc','rc','-mesh_coarse_repart','wrap',
                    '-mesh_fine_overlap','1','-mesh_coarse_overlap','1','-dm_plex_hash_location','-petscpartitioner_type','parmetis',
                    '-vel_petscspace_degree','1','-pres_petscspace_degree','1','-mesh_transfer_owner_rows','true',
                    '-ddconf_transfer_export_prefix',str(prefix),'-mesh_interp_probe','-ddconf_transfer_check','-options_view',
                    '-mesh_transfer_point_export_dir',str(directory/'point-raw')]
                row = call(command,name,60,env)
                launch = read(directory/'launch/launch-evidence.json') if (directory/'launch/launch-evidence.json').is_file() else {}
                collected = directory/'collected'
                collection = call([sys.executable,'-B',str(app/'experiments/ddconf/numerics/transfer_point_compare.py'),'collect',
                    '--directory',str(directory/'point-raw'),'--ranks',str(ranks),'--log',row['stdout']['path'],
                    '--csr-prefix',str(prefix),'--original-coordinates',str(inputs/'original-coordinates.json'),'--output',str(collected)],name+'-collect',30)
                value = read(collected/'result.json') if (collected/'result.json').is_file() else {}
                good = process_ok(row) and launch.get('passed') is True and process_ok(collection) and value.get('passed') is True and value['bench']['analytic_reproduction_passed'] is True
                result['transfer'].append(dict(method=method,ranks=ranks,passed=good,original_exit=row['exit_code'],group=fp(collected/'result.json')if value else None))
                if value.get('passed') is True:
                    groups[(method,ranks)] = collected/'result.json'
                    projection_env = os.environ.copy()
                    projection_env['PYTHONPATH'] = str(app/'experiments/ddconf/numerics')
                    call([sys.executable,'-B',str(stage/'projection.py'),'--group',str(collected/'result.json'),'--csr-prefix',str(prefix),
                          '--output',str(directory/'projection.json')],name+'-projection',20,projection_env)
        for method in METHODS:
            for ranks in (2,4):
                if (method,1) in groups and (method,ranks) in groups:
                    call([sys.executable,'-B',str(app/'experiments/ddconf/numerics/transfer_point_compare.py'),'compare',
                        '--reference',str(groups[(method,1)]),'--actual',str(groups[(method,ranks)]),'--output',str(out/('point-'+method+'-p'+str(ranks)+'.json'))],
                        'point-'+method+'-p'+str(ranks)+'-compare',15)
        public_runs = {}
        for ranks in RANKS:
            for method in ['ras']+['e6-'+m for m in METHODS]:
                name = 'linear-'+method+'-p'+str(ranks)
                row = call(public_args(app,manifest,'run','linear',method,ranks,geometry),name,150)
                public = app/'runs/ddconf'/geometry.campaign/name
                value = read(public/'result.json') if (public/'result.json').is_file() else {}
                good = process_ok(row) and value.get('passed') is True
                result['linear'].append(dict(method=method,ranks=ranks,passed=good,public_result=fp(public/'result.json')if value else None,
                    actual=value.get('records',{}).get('linear',[])))
                if good:
                    public_runs[(method,ranks)] = public
        # Existing numeric comparison core, with a separately fixed coarse-only
        # option difference contract.  Its cache-equivalence CLI is not widened.
        import compare_frozen as frozen
        for ranks in RANKS:
            for method in METHODS:
                reference = public_runs.get(('ras',ranks))
                actual = public_runs.get(('e6-'+method,ranks))
                if reference is None or actual is None:
                    result['physical_comparisons'].append(dict(ranks=ranks,method=method,passed=False,error='A public frozen solve was not accepted'))
                    continue
                left,right = frozen.load_system(reference),frozen.load_system(actual)
                same_fine_operator(left,right)
                comparison = dict(ranks=ranks,method=method,**frozen.compare(left,right,1.e-11,1.e-12),
                                  reference=fp(reference/'run.json'),actual=fp(actual/'run.json'))
                result['physical_comparisons'].append(comparison)
                save(out/('physical-'+method+'-p'+str(ranks)+'.json'),comparison)
        validate_geometry(inputs,closure,geometry)
        require(source_before == entry.git_state(app) and num_before == entry.numerical_sources(app) and
                protected == {str(p):fp(p)for p in map(Path,protected)}, 'Source/input protected file drift')
        require(entry.build_receipt(app,app/'ns_fem',True)['validated'], 'Final original build validation failed')
        all_steps = all(process_ok(x) for x in result['steps'])
        result.update(passed=all_steps and len(result['mesh'])==3 and len(result['transfer'])==9 and len(result['linear'])==12 and
                      len(result['physical_comparisons'])==9 and all(x['passed']for kind in ('mesh','transfer','linear','physical_comparisons')for x in result[kind]),
                      source_unchanged=True,inputs_unchanged=True,protected=protected,build=build,
                      P_E_same_mesh_bytes=geometry.coarse_sha['P']==geometry.coarse_sha['E'],
                      P_E_scope='Compare coordinate-labelled connectivity, transfer and the frozen system within each rank count')
    except BaseException as error:
        result['errors'].append(type(error).__name__+': '+str(error))
    result['wall_seconds'] = time.monotonic()-start
    save(out/'result.json',result)
    print(json.dumps(dict(passed=result['passed'],errors=result['errors'])))
    return 0 if result['passed'] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['prepare','run'])
    parser.add_argument('--stage',type=Path,required=True)
    parser.add_argument('--geometry',choices=tuple(GEOMETRIES),default=Y30.name)
    args = parser.parse_args()
    stage = args.stage.resolve()
    if args.action == 'prepare':
        prepare(stage,GEOMETRIES[args.geometry])
        return 0
    return main_run(stage,GEOMETRIES[args.geometry])


if __name__ == '__main__':
    raise SystemExit(main())
