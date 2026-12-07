"""Recheck a closed small E6 job and compare P and E transfers by physical DOF."""
import argparse
from pathlib import Path, PurePosixPath
import re
import tempfile

from compare_dofs import keyed_dofs
import compare_frozen as frozen
import e6_small_fe as experiment
import transfer_point_compare as points
import transfer_point_projection as projection


def checked_archive(root, expected):
    index = root/'index.json'
    identity = points.fingerprint(index)
    points.require(identity['sha256'] == expected, 'Archive index differs')
    record = points.read(index,4*1024**2)
    files = record['files']
    points.require(0 < len(files) <= 4000, 'Unexpected archive size')
    names = set()
    total = 0
    for row in files:
        name = PurePosixPath(row['member'])
        points.require(not name.is_absolute() and '..' not in name.parts and name not in names, 'Invalid archive member')
        names.add(name)
        actual = points.fingerprint(root.joinpath(*name.parts),32*1024**2)
        points.require((actual['bytes'],actual['sha256']) == (row['bytes'],row['sha256']), 'Archive file changed')
        total += actual['bytes']
    points.require(total == record['total_bytes'], 'Archive byte total differs')
    return dict(job=record['job_id'],files=len(files),bytes=total,index_sha256=expected)


def physical_transfer(directory):
    fine = list(keyed_dofs(directory/'transfer-nonaffine')[0])
    coarse = list(keyed_dofs(directory/'transfer-coarse-sample')[0])
    nr,nc,lengths,columns,values = frozen.read_csr(directory/'transfer-P.bin')
    points.require((nr,nc) == (len(fine),len(coarse)), 'Coordinate count differs from matrix')
    rows = {}
    offset = 0
    for key,length in zip(fine,lengths):
        entries = {coarse[columns[i]]:values[i] for i in range(offset,offset+length)}
        points.require(len(entries) == length, 'Duplicate physical column')
        rows[key] = entries
        offset += length
    return rows,set(coarse)


def compare_transfers(left_dir,right_dir):
    left,lcols = physical_transfer(left_dir)
    right,rcols = physical_transfer(right_dir)
    points.require(left.keys()==right.keys() and lcols==rcols, 'Different P/E physical DOF sets')
    changed_storage = changed_support = 0
    largest = 0.
    for k,a in left.items():
        b = right[k]
        changed_storage += a.keys() != b.keys()
        changed_support += {c for c,x in a.items() if abs(x)>1e-12} != {c for c,x in b.items() if abs(x)>1e-12}
        for c in a.keys() | b.keys():
            largest = max(largest,abs(a.get(c,0.)-b.get(c,0.)))
    return dict(rows=len(left),columns=len(lcols),storage_pattern_changed_rows=changed_storage,
                support_changed_rows_at_1e_12=changed_support,max_entry_difference=largest,
                same_physical_map_at_1e_12=largest<=1e-12,
                raw_CSR_sha256=[points.fingerprint(p/'transfer-P.bin')['sha256'] for p in (left_dir,right_dir)])


def replay(root, expected, geometry, accounting=None):
    archive = checked_archive(root,expected)
    run = points.read(root/'execution-001/result.json',4*1024**2)
    allocation = points.read(root/'execution-001/allocation.json')
    points.require(str(allocation['job_id']) == archive['job'], 'Wrong native allocation')
    snapshots = sorted((root/'monitor-001').glob('native-*.stdout'))
    terminal = snapshots[-1].read_text('utf-8')
    native = re.search(r'(?<!\S)JobState=(COMPLETED|FAILED)(?!\S)',terminal)
    points.require(native is not None and run['passed']==(native[1]=='COMPLETED'), 'Controller/native outcome mismatch')
    job_id = re.search(r'(?<!\S)JobId=(\d+)(?!\S)',terminal)
    exit_code = re.search(r'(?<!\S)ExitCode=(\d+:\d+)(?!\S)',terminal)
    reason = re.search(r'(?<!\S)Reason=(\S+)',terminal)
    points.require(job_id is not None and job_id[1]==archive['job'] and exit_code is not None and reason is not None,
                   'Missing native terminal evidence')
    points.require(not run['passed'] or exit_code[1]=='0:0','Successful run requires a zero native exit')
    settled = None
    if accounting is not None:
        accounting_id = points.fingerprint(accounting,32*1024)
        rows = [line.split('|') for line in accounting.read_text().splitlines() if line.strip()]
        points.require(len(rows)==1 and len(rows[0])==7 and rows[0][:2]==[archive['job'],native[1]],
                       'Different scheduler accounting record')
        _,_,code,derived,start,end,hosts = rows[0]
        points.require(re.fullmatch(r'\d+:\d+',code) and (code=='0:0')==run['passed'], 'Accounting exit differs from experiment')
        settled = dict(exit_code=code,derived_exit_code=derived,start=start,end=end,hosts=hosts,
                       bytes=accounting_id['bytes'],sha256=accounting_id['sha256'])
    if not run['passed'] and exit_code[1]=='0:0':
        points.require(settled is not None, 'Failed snapshot with a zero exit requires a settled accounting record')
    points.require(run['source_unchanged'] and run['inputs_unchanged'] and
                   not run['performance_qualified'], 'Small comparison incomplete')
    base = root/'ns-exo'
    geom = base/geometry.input_name
    closed = experiment.validate_geometry(geom,points.read(geom/'closure.json'),geometry)
    mesh = run['mesh']
    points.require([x['method'] for x in mesh]==list(experiment.METHODS) and all(x['passed'] for x in mesh), 'Missing measured meshes')
    pub = base/'runs/ddconf'/geometry.campaign
    execution = root/'execution-001'
    output = dict(kind='ns_exo_small_E6_closed_replay',geometry=geometry.name,archive=archive,
                  native_state=native[1],original_experiment_passed=run['passed'],
                  observed_native_exit=exit_code[1],observed_native_reason=reason[1],settled_accounting=settled,
                  native_terminal_sha256=points.fingerprint(snapshots[-1])['sha256'],
                  original_controller_result_sha256=points.fingerprint(execution/'result.json')['sha256'],
                  fine_cells=int(mesh[0]['actual']['fine_cells']),fine_dofs=geometry.fine_dofs,
                  mesh={x['method']:x['actual'] for x in mesh},
                  coarse_files={m:closed[m]['output']['sha256'] for m in experiment.METHODS},
                  transfer=[],linear=[],frozen_comparisons=[],PE_transfer=[],cross_rank_RAS=[],
                  performance_qualified=False)
    for x in mesh:
        points.require((int(x['actual']['fine_dofs']),int(x['actual']['coarse_dofs']))==
                       (geometry.fine_dofs,geometry.coarse_dofs),'Unexpected PETSc space dimensions')
    with tempfile.TemporaryDirectory() as temp:
        for n in experiment.RANKS:
            dirs = {}
            for m in experiment.METHODS:
                directory = execution/f'transfer-{m}-p{n}'
                dirs[m] = directory
                data = points.read(directory/'collected/result.json')
                points.require(data['passed'] and data['ranks']==n and data['independent_CSR']['passed'] and
                               data['bench']['analytic_reproduction_passed'], 'Point group incomplete')
                path = directory/'collected/canonical.bin'
                cid = points.fingerprint(path)
                points.require(all(cid[k]==data['canonical'][k] for k in ('bytes','sha256')), 'Point stream changed')
                data['canonical'] = cid
                remapped = Path(temp)/f'{m}-{n}.json'
                points.save(remapped,data)
                pr = projection.verify(remapped,directory/'transfer',16*1024**2)
                constrained = zero_weight = unexplained = pressure = 0
                for raw in points.blocks(path):
                    x=points.RECORD.unpack(raw)
                    constrained+=points.bits(x[8])
                    zero_weight+=points.bits(x[9])
                    unexplained+=points.bits(x[10])
                    pressure+=bool(x[7]&8)
                points.require(constrained+zero_weight+unexplained == data['counts']['zero_rows'], 'Incomplete zero row attribution')
                output['transfer'].append(dict(method=m,ranks=n,counts=data['counts'],
                    constrained=constrained,zero_weight=zero_weight,unexplained=unexplained,pressure_zero=pressure,
                    independent_pressure_displacement_error=pr['max_distance_error'],
                    pressure_reproduction=data['bench']['original_reproduction_checks'],canonical_sha256=cid['sha256']))
            output['PE_transfer'].append(dict(ranks=n,**compare_transfers(dirs['P'],dirs['E'])))
            baseline = frozen.load_system(pub/f'linear-ras-p{n}')
            for m in ('ras',*experiment.METHODS):
                label = 'ras' if m=='ras' else 'e6-'+m
                directory = pub/f'linear-{label}-p{n}'
                record = points.read(directory/'result.json')
                points.require(len(record['records']['linear'])==1,'Missing frozen equation')
                ls = record['records']['linear'][0]
                if record['passed']:
                    system=baseline if m=='ras' else frozen.load_system(directory)
                else:
                    metadata=points.read(directory/'run.json')
                    points.require(metadata['status']=='failed' and metadata['phase']=='linear' and metadata['process_exit']!=0 and
                                   record['numerical_acceptance']['passed'] is False and ls['passed']=='0' and
                                   float(ls['true_residual'])>float(ls['target']), 'Unclassified failed solve')
                    system=frozen.read_system_exports(directory,metadata,record['evidence_acceptance']['frozen_export'])
                actual=frozen.residual(system,system['solution'])
                points.require((actual['true_residual']<=actual['target'])==record['passed'] and
                               (float(ls['true_residual'])<=float(ls['target']))==record['passed'], 'Replayed residual decision differs')
                output['linear'].append(dict(method=m,ranks=n,original_accepted=record['passed'],iterations=int(ls['iterations']),
                    krylov_reason=ls['reason'],estimated_residual=float(ls['estimated_residual']),true_residual=actual['true_residual'],
                    target=actual['target'],solver_reported_true_residual=float(ls['true_residual']),
                    KSPSolve_including_setup_s=float(ls['wall_s'])))
                if m!='ras':
                    experiment.same_fine_operator(baseline,system)
                    checked=frozen.compare(baseline,system,1e-11,1e-12)
                    points.require(checked['matrix_failing_entries']==0 and checked['rhs_passed'] and
                                   checked['passed']==record['passed'] and all(
                                       (v['true_residual']<=v['target'])==(record['passed'] or k in ('reference_own','actual_with_reference_step'))
                                       for k,v in checked['residuals'].items()), 'Replayed cross-system decision differs')
                    output['frozen_comparisons'].append(dict(method=m,ranks=n,**checked))
            if n>1:
                checked=frozen.compare(reference,baseline,1e-11,1e-12)
                points.require(checked['passed'] and all(v['true_residual']<=v['target'] for v in checked['residuals'].values()), 'Cross-rank RAS comparison failed')
                output['cross_rank_RAS'].append(dict(ranks=n,**checked))
            else:
                reference=baseline
    output.update(replay_completed=True,scope='Fixed PLC, one small job; coordinates keyed by component and 12 decimal places')
    return output


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive',type=Path,required=True)
    parser.add_argument('--index-sha256',required=True)
    parser.add_argument('--geometry',choices=tuple(experiment.GEOMETRIES),required=True)
    parser.add_argument('--accounting',type=Path,help='Original pipe-delimited sacct terminal row')
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    points.save(args.output,replay(args.archive,args.index_sha256,experiment.GEOMETRIES[args.geometry],args.accounting))
