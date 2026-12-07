#!/usr/bin/env python3
"""Read-only replay of closed small ParMMG snapshots,including retained failures."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath

import parmmg_boundary_diagnostic as diagnostic
import parmmg_interface_audit as strict


def fingerprint(path):
    path=Path(path);data=path.read_bytes()
    return dict(path=str(path.absolute()),bytes=len(data),sha256=hashlib.sha256(data).hexdigest())


class Archive:
    def __init__(self,index,objects):
        self.index=Path(index);self.root=Path(objects);self.data=json.loads(self.index.read_bytes());self.files={}
        strict.require(self.data.get('kind') == 'ns_exo_parmmg_actual_compute_original_index' and
            self.data.get('job_id') == '2192737' and 0 < len(self.data['files']) <= 1000,'Closed original small index required')
        total=0
        for record in self.data['files']:
            relative=PurePosixPath(record['archive_path']);remote=record['path']
            strict.require(not relative.is_absolute() and '..' not in relative.parts and
                remote.startswith('/home/share/nsls_chenrl/ns-exo-port-20261119/') and remote not in self.files,'Unsafe/duplicate archive path')
            path=self.root.joinpath(*relative.parts);strict.require(path.is_file() and not path.is_symlink(),'Missing regular archived file')
            observed=fingerprint(path)
            strict.require((observed['bytes'],observed['sha256']) == (record['bytes'],record['sha256']),'Original archived content differs')
            strict.require(observed['bytes'] <= 32*1024**2,'Small raw bound');total+=observed['bytes']
            self.files[remote]=(path,record)
        strict.require(total == self.data['total_bytes'] and total < 256*1024**2,'Archive total differs')

    def suffix(self,suffix):
        hits=[key for key in self.files if key.endswith(suffix)]
        strict.require(len(hits)==1,'Expected unique archived suffix '+suffix)
        return hits[0]

    def json(self,path):
        return json.loads(self.files[path][0].read_bytes())

    def checked(self,record):
        strict.require(record['path'] in self.files,'Proof omitted from original archive')
        stored=self.files[record['path']][1]
        strict.require((stored['bytes'],stored['sha256']) == (record['bytes'],record['sha256']),'Original proof identity differs')
        return self.json(record['path'])

    def checked_bytes(self,record):
        strict.require(record['path'] in self.files,'Source/input proof omitted from archive')
        value=self.files[record['path']][1]
        strict.require((value['bytes'],value['sha256']) == (record['bytes'],record['sha256']),'Source/input fingerprint differs')

    def phases(self,case,phase):
        start=case+'/snapshots/'+phase+'-rank-'
        names=sorted(k for k in self.files if k.startswith(start) and k.endswith('.json'))
        return [self.json(name) for name in names],[self.files[name][1] for name in names]


def replay(index,objects):
    original_index=fingerprint(index)
    strict.require((original_index['bytes'],original_index['sha256']) ==
        (92789,'759ce6c9e35bc43dd416c9f41c63ddb000a2b0bcf7df082b7012b6857471a9a1'),
        'This closed-job replay requires the original 2192737 index fingerprint')
    archive=Archive(index,objects)
    terminal_path=archive.suffix('/native-000024.stdout');native=archive.json(terminal_path)['data']['successData']
    strict.require(len(native)==1 and str(native[0]['jobId'])=='2192737' and native[0]['state']=='FAILED' and
        native[0]['exitCode']==10001 and native[0]['jobExitCode']==1,'Original failed terminal must remain failed')
    original_audit_path=archive.suffix('/original-audit-001.stdout')
    original_audit=archive.json(original_audit_path)
    strict.require(original_audit.get('passed') is False and
        original_audit.get('error')=='ValueError: Original own native terminal is not successful',
        'Original failed audit must remain an explicit refusal')
    submission=archive.json(archive.suffix('/native-001/submission.json'))
    strict.require(str(submission['job_id'])=='2192737' and submission['requested_ranks']==4 and
        submission['requested_nodes']==1 and submission['reserved_cores_per_rank']==1 and
        submission['memory_mb_per_rank']==2048 and submission['exclusive'] is False,'Original shared resource request differs')
    execution_path=archive.suffix('/execution/execution.json');execution=archive.json(execution_path)
    strict.require(execution['passed'] is False and len(execution['cases'])==9 and
        execution['source_input_library_closure_passed'] is True and
        execution['source_input_before']==execution['source_input_after'] and
        execution['libraries_before']==execution['libraries_after'],'Original batch/provenance closure differs')
    config=archive.checked(execution['config']);plan=archive.checked(config['fixed_inputs']['plan'])
    strict.require(config['controller_source']['commit']=='611265c2d558ebf6ce3f4355c0366836687a25ee' and
        config['controller_source']['tracked_clean'] is True,'Original frozen controller source differs')
    for value in config['source_files']+config['input_files']+list(config['fixed_inputs'].values()):
        archive.checked_bytes(value)
    cache={};rows=[];all_hosts=set();strict_phases=0;actual_ranks_total=0
    for original,expected in zip(execution['cases'],plan['rows']):
        case=config['output']+'/cases/'+expected['id'];ranks=expected['ranks']
        strict.require(original['id']==expected['id'] and original['ranks']==ranks and
            original['command']['passed'] is True and original['command']['exit_code']==0 and
            original['command']['error'] is None and original['command']['cleanup']['passed'] is True and
            original['command']['cleanup']['remaining_running']==[],'Original child/cleanup did not close')
        argv=expected['intended_program_argv'].copy();argv[argv.index('-probe_output')+1]=case+'/snapshots'
        strict.require(original['command']['argv']==['bash',config['utility_project']+'/experiments/ddconf/platforms/launch.sh','szcs',str(ranks)]+argv,
                       'Actual original command differs from the declared row')
        launch=archive.checked(original['launch']);records=launch['rank_records']
        strict.require(launch['passed'] is True and launch['actual_ranks']==launch['requested_ranks']==ranks and
            launch['launcher_exit']==0 and launch['process_manager']=='drun-pmix' and launch['scheduler']['job_id']=='2192737' and
            launch['binding_check']['passed'] is True and launch['transport_environment_check']['passed'] is True and
            len(records)==ranks and {r['rank'] for r in records}==set(range(ranks)),'Original actual launch differs')
        strict.require(len({(r['host'],r['pid']) for r in records})==ranks and
            len({(r['host'],tuple(r['cpus'])) for r in records})==ranks and all(type(r['rank']) is int and type(r['pid']) is int and
            r['pid']>0 and len(r['cpus'])==1 and r['scheduler_job_id']=='2192737' and
            r['executable']==config['fixed_inputs']['driver']['path'] and
            r['transport_environment']['values']['UCX_TLS']=='tcp,sm,self' for r in records),'Actual rank/process/core/transport differs')
        strict.require(all(len(r['topology'])==1 for r in records) and
            len({(r['host'],r['topology'][0]['socket'],r['topology'][0]['core']) for r in records})==ranks,
            'Actual physical core witnesses overlap')
        strict.require(launch['dependency']['actual_libpetsc']['sha256']=='48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502',
                       'Actual loaded PETSc differs')
        all_hosts.update(launch['hosts']);actual_ranks_total+=ranks
        phases={};strict_errors={};phase_refs={}
        for phase in ('before','adapted','overlap'):
            raw,refs=archive.phases(case,phase);phase_refs[phase]=refs;phases[phase]=diagnostic.inspect(raw)
            try:
                accepted=strict.assemble(raw);strict_phases+=1
                for left,right in [('owned_tetrahedra','owned_tetrahedra'),('vertices','vertices'),('physical_boundary_faces','boundary_faces'),
                                   ('partition_faces','partition_faces'),('partition_edges','partition_edges'),('partition_vertices','partition_vertices')]:
                    strict.require(phases[phase]['counts'][left]==accepted['counts'][right],'Independent integer-ID and coordinate counts differ')
            except strict.Invalid as exc:
                strict_errors[phase]=str(exc)
                strict.require(str(exc)=='Incomplete physical Face Sets coverage' and not phases[phase]['complete_global_face_sets'],
                               'A new unclassified strict error was found')
        should_pass=not strict_errors
        strict.require(should_pass is original['passed'],'Original strict acceptance changed')
        persist=diagnostic.persistence(phases['adapted'],phases['overlap'])
        strict.require(persist['same_owned_geometry_and_owners'] and persist['same_global_labels'],'Overlap altered owned geometry/labels')
        survival=diagnostic.interface_survival(phases['before'],phases['adapted'])
        row=dict(id=expected['id'],ranks=ranks,backend=expected['backend'],original_case_passed=original['passed'],
            original_error=original.get('error'),actual_child_exit=0,owned_local_cleanup_passed=True,
            snapshots=phase_refs,phase_counts={p:v['counts'] for p,v in phases.items()},
            per_rank_face_labels={p:v['per_rank'] for p,v in phases.items()},strict_phase_errors=strict_errors,
            coverage_classification={p:v['coverage_classification'] for p,v in phases.items()},
            overlap_persistence=persist,interface_survival=survival)
        cache[expected['id']]=phases;rows.append(row)
    strict.require(len(all_hosts)==1 and native[0]['taskExecNodes']==next(iter(all_hosts)) and
        native[0]['taskExecNodesCount']==1,'Actual terminal hosts differ from child launches')
    for row in rows:
        if row['original_case_passed']:continue
        reference=row['id'][:-1]+'1'
        strict.require(reference in cache,'Complete paired nobal1 reference missing')
        row['paired_label_diagnosis']=diagnostic.paired_label_diagnosis(cache[row['id']]['before'],cache[row['id']]['adapted'],cache[reference]['adapted'])
        row['paired_complete_reference']=reference
    return dict(kind='ns_exo_parmmg_interface_closed_diagnostic_replay',schema_version=1,review_completed=True,
        original_native_state='FAILED',original_batch_passed=False,original_independent_audit_passed=False,
        actual_MPI_children=9,actual_rank_instances=actual_ranks_total,actual_child_exits_all_zero=True,
        original_source_input_library_closure=True,strict_valid_case_count=sum(r['original_case_passed'] for r in rows),
        strict_valid_phase_count=strict_phases,actual_hosts=sorted(all_hosts),rows=rows,
        archive=dict(index=fingerprint(index),files=len(archive.files),bytes=archive.data['total_bytes']),
        original_native=archive.files[terminal_path][1],original_execution=archive.files[execution_path][1],
        original_independent_audit_stdout=archive.files[original_audit_path][1],
        source_files=[fingerprint(__file__),fingerprint(diagnostic.__file__),fingerprint(strict.__file__),
            fingerprint(Path(__file__).with_name('parmmg_interface_tolerance.py'))],
        pde_qualified=False,performance_qualified=False,new_MPI=0,new_native_queries=0,
        scope='Original failure retained;independent global owner/ghost boundary diagnosis and small interface survival counts',
        limitations=['A complete numeric counting observation is not a PDE or general interface-lock guarantee.',
            'No internal required flags or all-named-label proof was collected.',
            'Only runtime PETSc had a separate per-launch file hash;other linked-library hashes use original build/before-after records.',
            'Source files/archive hashes bind this replay;no immutable original PETSc compiled-source inventory is claimed.'])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ('index','objects','output'):parser.add_argument('--'+name,type=Path,required=True)
    args=parser.parse_args();result=replay(args.index,args.objects)
    with args.output.open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(result,stream,indent=2,allow_nan=False);stream.write('\n')
    print(json.dumps(dict(review_completed=True,original_batch_passed=False,cases=len(result['rows']),strict_valid=result['strict_valid_case_count'])))


if __name__=='__main__':main()
