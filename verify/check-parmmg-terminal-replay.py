#!/usr/bin/env python3
"""Archive refusal controls; optional actual 274-file closed-job replay."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'experiments/ddconf'))
import parmmg_terminal_replay as terminal
import parmmg_interface_audit as strict


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--actual-index',type=Path);parser.add_argument('--actual-objects',type=Path)
    args=parser.parse_args();checks=[]
    with tempfile.TemporaryDirectory() as name:
        root=Path(name);(root/'objects').mkdir();data=b'{"example":1}\n';(root/'objects/000').write_bytes(data)
        record=dict(path='/home/share/nsls_chenrl/ns-exo-port-20261119/synthetic.json',archive_path='objects/000',bytes=len(data),sha256=hashlib.sha256(data).hexdigest())
        index=dict(kind='ns_exo_parmmg_actual_compute_original_index',job_id='2192737',files=[record],total_bytes=len(data))
        def saved(value):
            p=root/'index.json';p.write_text(json.dumps(value),encoding='utf-8');return p
        terminal.Archive(saved(index),root);checks.append('synthetic archive content only accepted;not an actual-run replay')
        def rejects(name,value,call=None):
            try:(call or (lambda p:terminal.Archive(p,root)))(saved(value))
            except strict.Invalid:checks.append(name)
            else:raise AssertionError('Accepted '+name)
        bad=copy.deepcopy(index);bad['files'][0]['sha256']='0'*64;rejects('bad file hash',bad)
        bad=copy.deepcopy(index);bad['files'][0]['bytes']+=1;rejects('bad file bytes',bad)
        bad=copy.deepcopy(index);bad['files'][0]['archive_path']='../outside';rejects('escaping object path',bad)
        bad=copy.deepcopy(index);bad['files'].append(record.copy());rejects('duplicate remote identity',bad)
        bad=copy.deepcopy(index);bad['total_bytes']+=1;rejects('wrong total bytes',bad)
        bad=copy.deepcopy(index);bad['job_id']='other';rejects('wrong native job',bad)
        rejects('synthetic cannot impersonate original actual index',index,lambda p:terminal.replay(p,root))
    actual=None
    if args.actual_index is not None:
        strict.require(args.actual_objects is not None,'Actual objects directory required')
        actual=terminal.replay(args.actual_index,args.actual_objects)
        assert actual['original_native_state']=='FAILED' and actual['original_batch_passed'] is False
        assert actual['strict_valid_case_count']==6 and actual['actual_MPI_children']==9 and actual['actual_rank_instances']==25
        checks.append('actual nine cases retained exactly six valid and three rejected')
        missing={r['id']:r['phase_counts']['adapted']['missing_boundary_faces'] for r in actual['rows'] if not r['original_case_passed']}
        assert missing=={'p2-niter1-nobal0':38,'p4-niter1-nobal0':9,'p4-niter3-nobal0':58}
        checks.append('actual global missing face counts 38/9/58')
        for row in actual['rows']:
            p=row.get('paired_label_diagnosis')
            if p:
                assert p['exact_coordinate_reference_matches']==p['missing_faces']
                assert p['missing_where_old_owner_had_no_exported_marker']==p['missing_faces']
                assert row['overlap_persistence']['recovered_by_overlap']==0
        checks.append('actual missing faces exact paired marker identity and no overlap recovery')
        good={r['id']:r for r in actual['rows']}
        for key,faces in [('p2-niter1-nobal1',74),('p4-niter1-nobal1',192)]:
            last=good[key]['interface_survival']['rows'][-1]
            assert last['faces_still_partition_faces']==last['faces_same_rank_sets']==faces
        checks.append('actual default original interface faces survive at declared tolerance')
    result=dict(kind='ns_exo_parmmg_terminal_replay_controls',passed=True,checks=checks,
        actual_closed_replay=None if actual is None else dict(index=actual['archive']['index'],
            original_native_state='FAILED',original_batch_passed=False,actual_MPI_children=9,strict_valid_cases=6),
        new_MPI=0,new_native_queries=0,pde_qualified=False,performance_qualified=False)
    with args.output.open('x',encoding='utf-8',newline='\n') as stream:json.dump(result,stream,indent=2);stream.write('\n')
    print(json.dumps(dict(passed=True,checks=len(checks),actual_replay=actual is not None)))


if __name__=='__main__':main()
