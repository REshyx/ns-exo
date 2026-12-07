#!/usr/bin/env python3
"""Fresh, bounded E0-E2 numerical pilots. No historical results are imported."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

from meshes import ROOT, audit_plc_surface, edge_recovery_input, orient, quality, sha256, structured_box, tetgen_input, write_boundary, write_exodus


def save(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False)+'\n')


def fresh(path):
    if path.exists() and any(path.iterdir()):
        raise ValueError('refusing to overwrite a nonempty output directory: '+str(path))
    path.mkdir(parents=True, exist_ok=True)


def run(command, output, name, timeout=180):
    started = time.monotonic()
    launch_dir = output/'launch'/name
    launch_dir.mkdir(parents=True, exist_ok=False)
    environment = os.environ.copy()
    environment['DDCONF_RUN_DIR'] = str(launch_dir)
    with (output/(name+'.log')).open('w') as stream:
        try:
            process = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT, env=environment,
                                       start_new_session=(os.name == 'posix'))
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            # Terminate the local launcher group as well as its immediate child.
            # The scheduler wall limit still contains remote MPI ranks.
            if os.name == 'posix':
                os.killpg(process.pid, signal.SIGTERM)
            else:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                if os.name == 'posix':
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.kill()
                process.wait()
            code = 124
    evidence_path = launch_dir/'launch-evidence.json'
    evidence = json.loads(evidence_path.read_text()) if evidence_path.is_file() else None
    receipt = {'argv': list(map(str, command)), 'exit': code, 'seconds': time.monotonic()-started,
               'launch_directory': str(launch_dir), 'launch_evidence_path': str(evidence_path),
               'launch_evidence': evidence}
    save(output/(name+'.command.json'), receipt)
    return receipt, (output/(name+'.log')).read_text(errors='replace')


def read_records(text, prefix):
    rows = []
    for line in text.splitlines():
        if line.startswith(prefix+' '):
            row = {}
            for key, value in re.findall(r'([A-Za-z_][A-Za-z_0-9]*)=([^\s]+)', line):
                try:
                    row[key] = float(value) if any(c in value for c in '.eE') else int(value)
                except ValueError:
                    row[key] = value
            rows.append(row)
    return rows


def location_checks(text, expected_owned=None):
    """Require original-point coverage in the actual P1 transfer search.

    The legacy DMLocatePoints(NEAREST) report can count a moved point as found
    while excluding coarse halo cells. Retain that report for diagnosis only.
    """
    owned = re.findall(r'locate owned verts (\d+): inCoarseOwned (\d+) inCoarseHalo (\d+) bboxSnap (\d+) NOT_FOUND (\d+)', text)
    wrap = re.findall(r'ifaceMiss=(\d+) centroidMiss=(\d+)', text)
    record = {'legacy_owned_vertices': [], 'wrap_misses': [], 'actual_transfer_search': []}
    for row in owned:
        record['legacy_owned_vertices'].append(dict(zip(['count','coarse_owned','coarse_halo','bbox_snap','not_found'],map(int,row))))
    for row in wrap:
        record['wrap_misses'].append(dict(zip(['interface','centroid'],map(int,row))))
    record['actual_transfer_search'] = [row for row in read_records(text,'BENCH') if row.get('vertex_p1') == 1]
    actual = record['actual_transfer_search']
    record['passed'] = (bool(actual) and bool(wrap) and
                        all(r.get('owner_rows') == 1 and r.get('snapped_vertices') == 0 and
                            r.get('max_snap',math.inf) <= 1.e-10 and r.get('min_weight',-math.inf) >= -1.e-6 and
                            (expected_owned is None or r.get('owned_vertices') == expected_owned) for r in actual) and
                        all(r['interface'] == 0 and r['centroid'] == 0 for r in record['wrap_misses']))
    return record


def executable_and_launcher(args):
    exe = Path(args.executable or os.environ.get('DDCONF_EXECUTABLE', ROOT/'ns_fem')).resolve()
    launcher = Path(os.environ.get('DDCONF_PLATFORM_LAUNCHER', ROOT/'experiments/ddconf/platforms/launch.sh')).resolve()
    if not exe.is_file() or not os.access(exe, os.X_OK):
        raise ValueError('missing executable: '+str(exe))
    if not launcher.is_file():
        raise ValueError('missing integrated platform launcher: '+str(launcher))
    return exe, ['bash', str(launcher), args.platform, str(args.ranks), str(exe)]


def prepare_structured(directory, n, name):
    points, tets = structured_box(n)
    path = directory/(name+'.e')
    write_exodus(path, points, tets)
    return {'path': str(path), 'sha256': sha256(path), 'n': n, **quality(points, tets)}


def e0(args, output):
    directory = output/'inputs'
    directory.mkdir()
    write_boundary(directory)
    exe, prefix = executable_and_launcher(args)
    runs = []
    for n in args.resolutions:
        fixture = prepare_structured(directory, n, 'mms-n'+str(n))
        command = prefix + ['-skip_petscrc', '-mesh', fixture['path'], '-bc_config', str(directory/'boundary.json'),
                            '-physics', 'steady_ns', '-nu', '0.1', '-ddconf_mms',
                            '-ddconf_mms_pressure_drop', str(args.pressure_drop),
                            '-ddconf_mms_export_prefix', str(output/('mms-n'+str(n))),
                            '-vel_petscspace_degree', '2', '-pres_petscspace_degree', '1',
                            '-vel_petscfe_default_quadrature_order', '8', '-stabilization', 'false',
                            '-outlet_bc', 'traction', '-mesh_fine_overlap', '1',
                            '-petscpartitioner_type', 'parmetis', '-snes_rtol', '1e-10',
                            '-snes_atol', '1e-12', '-snes_max_it', '12', '-snes_converged_reason',
                            '-ksp_type', 'preonly', '-pc_type', 'lu', '-pc_factor_mat_solver_type', 'mumps',
                            '-options_view']
        receipt, log = run(command, output, 'mms-n'+str(n), args.timeout)
        exports = [{'path':str(path),'sha256':sha256(path)} for label in ['solution','x','y','z','component']
                   if (path := output/('mms-n'+str(n)+'-'+label+'.bin')).is_file()]
        records = read_records(log, 'DDCONF_E0')
        if records:
            records[0]['outlet_flux_relative_error'] = abs(records[0]['outlet_flux']-1/36)/(1/36)
            records[0]['pressure_scaled_error'] = records[0]['pressure_l2']/(.1/16)
        runs.append({'fixture': fixture, 'launch': receipt, 'checks': records,'solution_exports':exports,
                     'passed': receipt['exit'] == 0 and bool(receipt['launch_evidence']) and receipt['launch_evidence'].get('passed') is True and len(exports) == 5 and len(records) == 1 and records[0].get('passed') == 1 and records[0]['outlet_flux_relative_error'] < .01 and records[0]['pressure_scaled_error'] < 1.0})
    rates = []
    for first, second in zip(runs[:-1], runs[1:]):
        if first['checks'] and second['checks']:
            e1 = first['checks'][0]['velocity_l2']
            e2 = second['checks'][0]['velocity_l2']
            rate = math.log(e1/e2)/math.log(second['fixture']['n']/first['fixture']['n']) if e1 > 0 and e2 > 0 else None
            p1,p2 = first['checks'][0]['pressure_l2'],second['checks'][0]['pressure_l2']
            f1,f2 = first['checks'][0]['outlet_flux_relative_error'],second['checks'][0]['outlet_flux_relative_error']
            pressure_decreases = p2 < p1 or max(p1,p2) < 1.e-10
            flux_error_decreases = f2 < f1 or max(f1,f2) < 1.e-10
            rates.append({'coarse_n': first['fixture']['n'], 'fine_n': second['fixture']['n'],
                          'velocity_l2_order': rate, 'pressure_l2_decreases':pressure_decreases,
                          'outlet_flux_error_decreases':flux_error_decreases,
                          'passed': rate is not None and rate > 1.5 and pressure_decreases and flux_error_decreases})
    return {'schema_version': 1, 'experiment_id': 'E0', 'scope': 'manufactured-solution-pilot',
            'passed': len(runs) >= 2 and all(r['passed'] for r in runs) and bool(rates) and all(r['passed'] for r in rates),
            'reference': {'domain': '[0,1]^3', 'velocity': '(y(1-y)z(1-z),0,0)', 'pressure': 'drop*(1-x)',
                          'pressure_drop': args.pressure_drop,
                          'body_force': '(2 nu[y(1-y)+z(1-z)]-drop,0,0)', 'exact_flux': 1/36,
                          'exact_velocity_l2_norm': 1/30, 'discretization': 'P2-P1, no stabilization'},
            'executable': str(exe), 'executable_sha256': sha256(exe), 'runs': runs, 'refinement': rates,
            'limitations': ['Steady manufactured core-FEM pilot; does not establish transient BDF accuracy or RC/RCR accuracy.']}


def e1(args, output):
    driver = Path(args.tetgen_driver or os.environ.get('DDCONF_TETGEN_DRIVER', '')).resolve()
    if not driver.is_file() or not os.access(driver, os.X_OK):
        raise ValueError('set DDCONF_TETGEN_DRIVER or --tetgen-driver to the pinned TetGen 1.6 adapter')
    dependency_receipt = Path(str(driver)+'.sha256')
    if not dependency_receipt.is_file():
        raise ValueError('missing TetGen driver dependency checksum receipt: '+str(dependency_receipt))
    dependency_files = []
    for line in dependency_receipt.read_text().splitlines():
        expected_hash, name = line.split(maxsplit=1)
        path = Path(name.lstrip('*'))
        actual_hash = sha256(path)
        dependency_files.append({'path':str(path),'sha256':actual_hash,'passed':actual_hash == expected_hash})
    if len(dependency_files) < 4 or not all(item['passed'] for item in dependency_files):
        raise ValueError('TetGen driver dependency checksum mismatch')
    write_boundary(output)
    variants = []
    for name, centerline, constrained in [('coarse-off', False, False), ('coarse-points', True, False), ('coarse-on', True, True)]:
        expected_points, edges = tetgen_input(output/(name+'.input.txt'), args.coarse_resolution, centerline, constrained)
        receipt, _ = run([str(driver), str(output/(name+'.input.txt')), str(output/(name+'.mesh.json'))], output, name, args.timeout)
        if receipt['exit'] != 0:
            variants.append({'variant': name, 'launch': receipt, 'passed': False})
            continue
        mesh = json.loads((output/(name+'.mesh.json')).read_text())
        points = mesh['points']
        tets = orient(points, mesh['tetrahedra'])
        lookup = {tuple(round(x, 13) for x in p): i for i, p in enumerate(points)}
        mapped = [(lookup[tuple(round(x,13) for x in expected_points[a])], lookup[tuple(round(x,13) for x in expected_points[b])]) for a, b in edges]
        metrics = quality(points, tets, mapped if constrained else [])
        surface = audit_plc_surface(output/(name+'.input.txt'),mesh)
        same_points = len(points) == len(expected_points) and set(lookup) == {tuple(round(x,13) for x in p) for p in expected_points}
        passed = same_points and surface['passed'] and abs(metrics['volume']-1) < 1.e-10 and metrics['retained_edges'] == metrics['required_edges']
        path = output/(name+'.e')
        write_exodus(path, points, tets)
        variants.append({'variant': name, 'launch': receipt, 'metrics': metrics, 'surface':surface,
                         'input_sha256':sha256(output/(name+'.input.txt')), 'mesher_output_sha256':sha256(output/(name+'.mesh.json')),
                         'same_prescribed_point_set': same_points,
                         'path': str(path), 'sha256': sha256(path), 'passed': passed})
    variants_by_name = {row['variant']: row for row in variants}
    points_match = (variants_by_name['coarse-points'].get('metrics',{}).get('point_sha256') ==
                    variants_by_name['coarse-on'].get('metrics',{}).get('point_sha256'))
    prepare_structured(output, args.fine_resolution, 'fine')
    recovery = []
    for constrained in [False,True]:
        name = 'edge-recovery-on' if constrained else 'edge-recovery-off'
        prescribed, edge = edge_recovery_input(output/(name+'.input.txt'),constrained)
        receipt,_ = run([str(driver),str(output/(name+'.input.txt')),str(output/(name+'.mesh.json'))],output,name,args.timeout)
        record = {'variant':name,'launch':receipt,'passed':False}
        if receipt['exit'] == 0:
            mesh = json.loads((output/(name+'.mesh.json')).read_text())
            points,tets = mesh['points'],orient(mesh['points'],mesh['tetrahedra'])
            lookup = {tuple(round(x,13) for x in p):i for i,p in enumerate(points)}
            mapped = [(lookup[tuple(round(x,13) for x in prescribed[a])],lookup[tuple(round(x,13) for x in prescribed[b])]) for a,b in edge]
            metrics = quality(points,tets,mapped)
            surface = audit_plc_surface(output/(name+'.input.txt'),mesh)
            same_points = len(points) == len(prescribed) and set(lookup) == {tuple(round(x,13) for x in p) for p in prescribed}
            record.update({'metrics':metrics,'surface':surface,'same_prescribed_point_set':same_points,
                           'input_sha256':sha256(output/(name+'.input.txt')), 'mesher_output_sha256':sha256(output/(name+'.mesh.json')),
                           'expected_retained_edges':int(constrained),
                           'passed':same_points and surface['passed'] and metrics['retained_edges'] == int(constrained)})
        recovery.append(record)
    return {'schema_version': 1, 'experiment_id': 'E1', 'scope': 'prescribed-point-edge-construction-pilot',
            'passed': all(row['passed'] for row in variants) and points_match and all(row['passed'] for row in recovery),
            'backend': 'external pinned TetGen 1.6, pYQzS0O0', 'tetgen_driver': str(driver),
            'tetgen_driver_sha256': sha256(driver),
            'dependency_identity': dependency_receipt.read_text(), 'dependency_checks':dependency_files,
            'same_point_set_points_vs_edges': points_match, 'variants': variants, 'non_delaunay_edge_recovery':recovery,
            'limitations': ['Unit-box PLC construction pilot; no patient-mesh efficacy or automatic geometry claim.']}


def e0_nullspace(args, output):
    """Assemble actual production traction/Dirichlet/RC operators, not MMS."""
    directory = output/'inputs'
    directory.mkdir()
    write_boundary(directory)
    boundary = json.loads((directory/'boundary.json').read_text())
    (directory/'outlets.csv').write_text('outlet_index,side_set,face_set_id,Rp,Rd,C,L\n1,outlet1,101,0,1,1,0\n')
    fixture = prepare_structured(directory,args.coarse_resolution,'production-box')
    exe,prefix = executable_and_launcher(args)
    runs = []
    for model in ['traction','dirichlet','rc']:
        config = json.loads(json.dumps(boundary))
        config['outlet'] = ({'model':'rc','parameters':'outlets.csv'} if model == 'rc'
                            else dict(config['outlet'],model=model))
        path = directory/('boundary-'+model+'.json')
        save(path,config)
        command = prefix + ['-skip_petscrc','-mesh',fixture['path'],'-bc_config',str(path),
                            '-physics','ns','-bench_phase','linear','-dt','.01','-nu','.1',
                            '-ddconf_pressure_nullspace_check','-vel_petscspace_degree','1',
                            '-pres_petscspace_degree','1','-stabilization','true','-outlet_bc',model,
                            '-mesh_fine_overlap','1','-petscpartitioner_type','parmetis',
                            '-ksp_rtol','1e-10','-ksp_atol','1e-12','-ksp_type','gmres',
                            '-ksp_pc_side','right','-ksp_norm_type','unpreconditioned',
                            '-pc_type','asm','-pc_asm_dm_subdomains','true','-sub_pc_type','lu',
                            '-sub_pc_factor_mat_solver_type','mumps','-options_view']
        receipt,log = run(command,output,model,args.timeout)
        checks = read_records(log,'DDCONF_PRESSURE_NULLSPACE')
        solves = read_records(log,'BENCH linear')
        expected_block_null = int(model != 'dirichlet')
        valid = (len(checks) == len(solves) == 1 and solves[0].get('passed') == 1 and
                 checks[0].get('field_hint') == checks[0].get('global_hint') == 0 and
                 checks[0].get('schur_is_null') == 0 and
                 checks[0].get('pressure_block_is_null') == expected_block_null and
                 checks[0].get('constant_relative',0) > 1.e-8)
        runs.append({'model':model,'launch':receipt,'checks':checks,'linear_checks':solves,
                     'expected_pressure_block_is_null':expected_block_null,
                     'passed':receipt['exit'] == 0 and bool(receipt['launch_evidence']) and
                              receipt['launch_evidence'].get('passed') is True and valid})
    return {'schema_version':1,'experiment_id':'E0','scope':'pressure-nullspace-diagnostic-pilot',
            'passed':all(row['passed'] for row in runs),'fixture':fixture,'runs':runs,
            'executable':str(exe),'executable_sha256':sha256(exe),
            'reference':{'absolute_pressure_outlets':['traction','dirichlet','rc'],
                         'coupled_constant_pressure_is_null':False,
                         'exact_schur_constant_pressure_is_null':False,
                         'exact_velocity_block_inverse':'MUMPS'},
            'limitations':['Small production P1-P1 stabilized matrix diagnostic; not an independent RC time-integration accuracy study.']}


def e2(args, output):
    directory = output/'inputs'
    directory.mkdir()
    write_boundary(directory)
    fine = prepare_structured(directory, args.fine_resolution, 'fine')
    coarse = prepare_structured(directory, args.coarse_resolution, 'coarse')
    exe, prefix = executable_and_launcher(args)
    runs = []
    for name, extra in [('constrained', []), ('coarse-unconstrained-diagnostic', ['-mesh_coarse_skip_bc'])]:
        command = prefix + ['-skip_petscrc', '-mesh', fine['path'], '-mesh_coarse', coarse['path'],
                            '-bc_config', str(directory/'boundary.json'), '-outlet_bc', 'traction',
                            '-mesh_coarse_repart', 'wrap', '-mesh_fine_overlap', '1', '-mesh_coarse_overlap', '1',
                            '-dm_plex_hash_location', '-petscpartitioner_type', 'parmetis',
                            '-vel_petscspace_degree', '1', '-pres_petscspace_degree', '1',
                            '-mesh_transfer_owner_rows', args.transfer_owner_rows,
                            '-ddconf_transfer_export_prefix', str(output/(name+'-transfer')),
                            '-mesh_interp_probe', '-ddconf_transfer_check', '-options_view'] + extra
        receipt, log = run(command, output, name, args.timeout)
        records = read_records(log, 'DDCONF_E2')
        locations = location_checks(log,fine['nodes'])
        expected = 2 if not extra else 3
        runs.append({'variant': name, 'launch': receipt, 'checks': records, 'location_checks':locations,
                     'passed': receipt['exit'] == 0 and bool(receipt['launch_evidence']) and receipt['launch_evidence'].get('passed') is True and locations['passed'] and len(records) == expected and all(r.get('passed') == 1 for r in records)})
    return {'schema_version': 1, 'experiment_id': 'E2', 'scope': 'nonnested-affine-transfer-pilot',
            'passed': all(row['passed'] for row in runs), 'fine': fine, 'coarse': coarse,
            'executable': str(exe), 'executable_sha256': sha256(exe), 'runs': runs,
            'limitations': ['Pressure constant/affine reproduction on production constrained spaces; nonzero affine velocity only in explicit coarse-unconstrained diagnostic.',
                            'Zero velocity-support rows are recorded, not automatically equated with geometric misses.']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('experiment', choices=['e0','e1','e2','e0-nullspace'])
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--executable')
    parser.add_argument('--platform', default='local', choices=['local','dawn','szcs'])
    parser.add_argument('--ranks', type=int, default=1)
    parser.add_argument('--timeout', type=int, default=180)
    parser.add_argument('--resolutions', type=int, nargs='+', default=[3,5])
    parser.add_argument('--coarse-resolution', type=int, default=3)
    parser.add_argument('--fine-resolution', type=int, default=7)
    parser.add_argument('--tetgen-driver')
    parser.add_argument('--pressure-drop', type=float, default=0.0)
    parser.add_argument('--transfer-owner-rows',choices=['true','false'],default='true',
                        help='E2 owner-row fix or preserved previous path for a negative control')
    args = parser.parse_args()
    args.output = args.output.resolve()
    if args.ranks < 1 or args.timeout < 1 or min(args.resolutions+[args.coarse_resolution,args.fine_resolution]) < 2 or not math.isfinite(args.pressure_drop):
        parser.error('ranks/timeout positive, mesh resolutions at least two, pressure drop finite')
    fresh(args.output)
    try:
        result = {'e0':e0,'e1':e1,'e2':e2,'e0-nullspace':e0_nullspace}[args.experiment](args,args.output)
    except Exception as error:
        result = {'schema_version':1, 'experiment_id':args.experiment.upper() if args.experiment != 'e0-nullspace' else 'E0',
                  'scope': {'e0':'manufactured-solution-pilot','e1':'prescribed-point-edge-construction-pilot','e2':'nonnested-affine-transfer-pilot','e0-nullspace':'pressure-nullspace-diagnostic-pilot'}[args.experiment],
                  'passed':False, 'error':type(error).__name__+': '+str(error)}
    save(args.output/'result.json', result)
    print(json.dumps({'result':str(args.output/'result.json'),'scope':result['scope'],'passed':result['passed']}))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
