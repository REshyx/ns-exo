"""Read-only, fixed-originals replay of retreat diagnostic 2193525.

The original native/controller remain FAILED.  Scientific observations and
the independently tolerance-checked old/new quarter E are separate fields.
No scheduler call, dynamic-library load, solver, or mesh reader is invoked.
"""
import argparse
import json
import math
from pathlib import Path, PurePosixPath
import re
import shutil
import tempfile

import e6_retreat_transfer_replay as transfer
import e6_terminal_retreat as recipe

BASE = '/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-e6-terminal-retreat-20261120/sdk-003'
PREP = BASE+'/preparation-001'
INDEX = 'dca382f6512ac44c59d6c3fc0af0426cd62ebac4f51eb5f2bdbeea00d66ef7f4'
OLD_INDEX = '4956be6cc046e9f06e78dd9217eee36f01fb1aefe4177e1e9b966c097804df57'
EXPORT_NAMES = ['transfer-P.bin']+[f'transfer-{prefix}-{suffix}.bin'
    for prefix in ('coarse-sample','nonaffine') for suffix in ('solution','x','y','z','component')]


def require(ok, message):
    if not ok:
        raise ValueError(message)


class Archive:
    def __init__(self, root):
        self.root = root
        require(transfer.fingerprint(root/'index.json')['sha256'] == INDEX, 'Fixed retreat originals index differs')
        self.index = json.loads((root/'index.json').read_bytes())
        require(self.index['job_id'] == '2193525' and len(self.index['files']) == 324, 'Fixed original job/files differ')
        self.rows, seen, total = {}, set(), 0
        for row in self.index['files']:
            name = PurePosixPath(row['archive_path'])
            require(re.fullmatch(r'objects/[0-9]{5}',str(name)) and name not in seen and
                    row['path'].startswith('/') and row['path'] not in self.rows, 'Invalid/duplicate archived original')
            seen.add(name)
            path = root/'raw'/str(name)
            actual = transfer.fingerprint(path)
            require((actual['bytes'],actual['sha256']) == (row['bytes'],row['sha256']), 'Original archive bytes differ')
            self.rows[row['path']] = row; total += actual['bytes']
        require(total == self.index['total_bytes'] == 24241993, 'Archive byte total differs')

    def path(self, name):
        return self.root/'raw'/self.rows[str(name)]['archive_path']

    def read(self, name):
        return json.loads(self.path(name).read_bytes())

    def fp(self, name):
        row = self.rows[str(name)]
        return {key:row[key] for key in ('path','bytes','sha256')}

    def pin(self, row):
        require(self.fp(row['path']) == {k:row[k] for k in ('path','bytes','sha256')}, 'Original proof FP differs')

    def physical(self, label, target):
        target.mkdir()
        for name in EXPORT_NAMES:
            shutil.copyfile(self.path(PREP+'/execution/'+label+'/'+name),target/name)
        return transfer.transfer(target)


def original_failed_state(native, result, closure):
    require(native['jobId'] == '2193525' and native['state'] == 'FAILED' and
            native['exitCode'] == 10001 and native['jobExitCode'] == 1, 'Original failed terminal differs')
    require(result['native_job_id'] == '2193525' and result['passed'] is False and closure['passed'] is False and
            closure['original_run_exit_code'] == 1 and closure['closure_passed'] is True,
            'Original FAILED/controller/profile outcome must not be promoted')
    require(all(result[k] is True for k in ('inputs_unchanged','source_unchanged','libraries_unchanged')) and
            result['libraries_before'] == result['libraries_after'] and result['pde_executed'] is False and
            result['performance_qualified'] is False, 'Original measured input/library/source closure differs')
    rows = result['rows']
    require([r['label'] for r in rows] == ['025','050','100'] and all(
            r['generation_passed'] and r['fe_support_observed'] for r in rows), 'Three actual geometry/FE rows required')
    require(rows[0]['passed'] is False and rows[0]['error'] ==
            'ValueError: Original quarter point-support calibration differs;retain actual failure' and
            rows[0]['empty_columns'] == 3 and rows[0]['fully_empty_interior_points'] == [] and
            all(r['passed'] is True and r['empty_columns'] == 0 for r in rows[1:]), 'Original row decisions differ')


def child(a, path, argv):
    row = a.read(path)
    require(row['passed'] is True and row['returncode'] == 0 and row['error'] is None and row['argv'] == argv and
            row['cleanup']['passed'] is True and row['cleanup']['remaining_running'] == [], 'Actual child/cleanup/argv differs')
    a.pin(row['stdout']); a.pin(row['stderr'])
    return dict(execution=a.fp(path),wall_s=row['wall_s'],cleanup_passed=True)


def launch(a, path, cpus, executable):
    data = a.read(path)
    require(data['passed'] and data['launcher_exit'] == 0 and data['actual_ranks'] == data['requested_ranks'] == 1 and
            data['scheduler']['job_id'] == '2193525' and data['hosts'] == ['cn12038'] and
            data['binding_check']['passed'] and data['transport_environment_check']['passed'] and
            len(data['rank_records']) == 1, 'Actual one-rank launcher identity differs')
    row = data['rank_records'][0]
    require(row['rank'] == 0 and type(row['pid']) is int and row['pid'] > 0 and row['host'] == 'cn12038' and
            row['cpus'] == cpus and row['scheduler_job_id'] == '2193525' and row['executable'] == executable and
            row['transport_environment']['values']['UCX_TLS'] == 'tcp,sm,self', 'Actual process binding/transport differs')
    return data


def replay(root, old_root):
    a = Archive(root)
    cfg = a.read(PREP+'/config.json'); result = a.read(PREP+'/execution/result.json')
    native_path = PREP+'/independent-monitor-2193525/native-000006.stdout'
    native = a.read(native_path)['data']['successData']
    require(len(native) == 1, 'Native record count differs'); native = native[0]
    closure = a.read(PREP+'/bootstrap-closure.json')
    original_failed_state(native,result,closure)
    require(cfg['pins']['app_source'] == '9d1c360ad75324da1ac157012a55f5d5de7ab115' and
            cfg['pins']['binary'] == '21498cfc3c8f7166749f20d435e4c6c8385ec975671acce761140fef8ccdbf83' and
            cfg['pins']['numerical_sources'] == '183999c89bb0135435937ab1f4de83db1acdb5a5e6732aa448e5dfe2b683ad70',
            'Fixed actual APP tuple differs')
    for row in cfg['source_files']+[cfg['profile']]: a.pin(row)
    for key in ('binary','build'): a.pin(cfg['actual_APP'][key]);a.pin(cfg['driver'][key])
    app_root = str(PurePosixPath(cfg['actual_APP']['binary']['path']).parent)
    for row in cfg['actual_APP']['numerical_sources']['files']:
        a.pin(dict(row,path=app_root+'/'+row['path']))
    for row in cfg['driver']['receipt']['dependencies'].values(): a.pin(row)
    for row in cfg['input_files']:
        a.pin(row['original']);a.pin(row['copy'])
        require((row['original']['bytes'],row['original']['sha256']) ==
                (row['copy']['bytes'],row['copy']['sha256']), 'Original/staged input bytes differ')
    for row in closure['source_profile_config_before']: a.pin(row)
    require(closure['source_profile_config_before'] == closure['source_profile_config_after'], 'Bootstrap closure differs')
    a.pin(result['config'])
    require(transfer.fingerprint(old_root/'index.json')['sha256'] == OLD_INDEX, 'Original Dawn archive differs')
    old_index = json.loads((old_root/'index.json').read_bytes()); old_bytes = 0; old_seen = set()
    for row in old_index['files']:
        name = PurePosixPath(row['member'])
        require(not name.is_absolute() and '..' not in name.parts and name not in old_seen,'Invalid old archive member')
        old_seen.add(name);fp = transfer.fingerprint(old_root.joinpath(*name.parts))
        require((fp['bytes'],fp['sha256']) == (row['bytes'],row['sha256']),'Old archive bytes differ');old_bytes+=fp['bytes']
    require(len(old_seen) == 1274 and old_bytes == 70155257,'Old original file/byte total differs')
    worker = a.read(PREP+'/execution/resource-probe/worker.json'); cpus = worker['cpus']
    require(worker['rank'] == 0 and worker['scheduler_job_id'] == '2193525' and cpus == [10] and
            worker['host'] == 'cn12038' and '/batch/container_2193525_' in worker['cgroup'], 'Own resource witness differs')
    resource = launch(a,PREP+'/execution/resource-probe/launch/launch-evidence.json',cpus,'/usr/bin/python3.9')
    require(resource['rank_records'][0]['pid'] == worker['pid'], 'Worker/pre-exec PID differs')
    preview = a.read(PREP+'/execution-preview.json')
    resource_child = child(a,PREP+'/execution/resource-probe/child/execution.json',preview['intended_resource_MPI_argv'])
    fine_points = a.path(PREP+'/inputs/quarter/P-points.txt').read_text().splitlines()
    quarter = [tuple(map(float,line.split())) for line in fine_points]
    require(len(quarter) == 1815 and cfg['quotas'] == [22,22,19] and cfg['factors'] == [.25,.5,1.], 'Fixed point/retreat budget differs')
    old_recipe = a.read(PREP+'/inputs/quarter/P-recipe.json')
    graph = a.path(PREP+'/inputs/geometry/y65/graph.txt').read_text()
    rows = []
    with tempfile.TemporaryDirectory() as temp:
        datasets = {}
        for original, step, factor in zip(result['rows'],preview['steps'],(.25,.5,1.)):
            label = original['label']; directory = PREP+'/execution/'+label
            fe = child(a,directory+'/fe/execution.json',step['intended_MPI_argv'])
            seen = launch(a,directory+'/launch/launch-evidence.json',cpus,cfg['actual_APP']['binary']['path'])
            data = a.physical(label,Path(temp)/label);datasets[label]=data
            actual_points = [tuple(map(float,line.split())) for line in a.path(directory+'/points.txt').read_text().splitlines()]
            interior,_ = recipe.redistribute(graph,old_recipe,quarter[-64:],factor)
            require(actual_points == quarter[:1751]+interior, 'Actual point table differs from fixed recipe/PLC')
            support = transfer.point_support(data,actual_points,1751)
            transfer.check_recorded(support,a.read(directory+'/support.json'))
            quality = original['quality']
            require(quality['tetrahedra'] > 0 and math.isfinite(quality['volume']) and
                    abs(quality['volume']-2.6638230783601213) <= 1.e-10*2.6638230783601213, 'Recorded volume differs')
            if label != '025':
                child(a,directory+'/backend/execution.json',step['intended_tetgen_argv'])
                require(original['audit']['exterior_markers_exact'] and original['readback']['passed'] and
                        original['inlet_shape_flux']['passed'], 'Actual geometry readback/labels/inlet proof failed')
            a.pin(original['mesh']);a.pin(original['support']);a.pin(original['launch']);a.pin(original['fe_execution'])
            near_zero = {key for key in data['columns'] if not any(abs(v.get(key,0.)) > 1.e-12 for v in data['rows'].values())}
            endpoint = support['rows'][1773]
            rows.append(dict(label=label,factor=factor,original_row_passed=original['passed'],
                original_error=original.get('error'),actual_fine_dofs=5705,actual_coarse_dofs=2145,
                exact_empty_columns=support['empty_columns'],
                diagnostic_columns_without_coefficient_above_1e_12=len(near_zero),diagnostic_threshold_changes_no_gate=True,
                endpoint=endpoint,quality=quality,mesh=a.fp(directory+'/coarse.e'),FE=fe,
                native_rank_pid=seen['rank_records'][0]['pid']))
        old = transfer.transfer(old_root/'execution-001/transfer-P-p1')
        calibration = transfer.compare(old,datasets['025'])
        old_rows = {row['member']:row for row in old_index['files']}
        calibration['reference_files'] = [dict(path=old_rows['execution-001/transfer-P-p1/'+name]['remote_path'],
            bytes=old_rows['execution-001/transfer-P-p1/'+name]['bytes'],
            sha256=old_rows['execution-001/transfer-P-p1/'+name]['sha256']) for name in EXPORT_NAMES]
        calibration['actual_files'] = [a.fp(PREP+'/execution/025/'+name) for name in EXPORT_NAMES]
    require(calibration['passed'] and calibration['same_physical_stored_graph'], 'Original quarter physical E did not calibrate')
    source_root = Path(__file__).resolve().parents[3]
    tool_sources = []
    for name in ('e6_retreat_closed_replay.py','e6_retreat_transfer_replay.py','e6_terminal_retreat.py',
                 'compare_dofs.py','compare_frozen.py'):
        path = Path(__file__).resolve().parent/name;fp = transfer.fingerprint(path)
        tool_sources.append(dict(relative_path=path.relative_to(source_root).as_posix(),bytes=fp['bytes'],sha256=fp['sha256']))
    return dict(kind='ns_exo_e6_retreat_closed_independent_replay',schema_version=1,review_completed=True,
        original_native_state='FAILED',original_native_exit_code=10001,original_job_exit_code=1,
        original_controller_passed=False,original_batch_promoted=False,
        archive=dict(index_sha256=INDEX,files=324,bytes=24241993),
        original_Dawn_archive=dict(index_sha256=OLD_INDEX,files=1274,bytes=old_bytes,native_failed_preserved=True),
        native_terminal=a.fp(native_path),actual_source_APP=cfg['actual_APP'],actual_resource_probe=resource_child,
        actual_MPI_children=4,actual_new_TetGen_children=2,source_input_library_recorded_closure_passed=True,
        rows=rows,quarter_physical_E_comparison=calibration,tool_sources=tool_sources,
        limitation='Exact-nonzero calibration still failed;raw pressure tails and tolerance-checked E equivalence are separately observed. No PDE/conditioning/performance conclusion.',
        PDE_qualified=False,performance_qualified=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive',type=Path,required=True)
    parser.add_argument('--old-archive',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    value=replay(args.archive,args.old_archive)
    with args.output.open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(value,stream,indent=2,allow_nan=False);stream.write('\n')
    print(json.dumps(dict(review_completed=True,original_batch_promoted=False,quarter_physical_E=value['quarter_physical_E_comparison']['passed'])))


if __name__ == '__main__':main()
