#!/usr/bin/env python3
"""Distinguish global label loss from owner/ghost copies without admitting it."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'experiments/ddconf'))
import parmmg_boundary_diagnostic as diagnostic
import parmmg_interface_audit as strict
spec=importlib.util.spec_from_file_location('analytic_grid',ROOT/'verify/check-parmmg-interface-audit.py')
fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();checks=[]
    def check(name,condition):
        assert condition,name
        checks.append(name)
    for ranks in (1,2,4):
        records=fixture.grid(4,ranks);a=diagnostic.inspect(records);b=strict.assemble(records)
        for key,other in [('owned_tetrahedra','owned_tetrahedra'),('physical_boundary_faces','boundary_faces'),
                          ('partition_faces','partition_faces'),('partition_vertices','partition_vertices')]:
            check('independent integer-ID '+key+' p'+str(ranks),a['counts'][key]==b['counts'][other])
        check('complete physical labels p'+str(ranks),a['complete_global_face_sets'])
    records=fixture.grid(4,2,'overlap',True)
    complete=diagnostic.inspect(records)
    # Pick a real face exported both on its owner and on a ghost rank.
    candidates={}
    for r in records:
        local={v['id']:tuple(v['xyz']) for v in r['vertices']}
        for f in r['face_labels']:
            key=tuple(sorted(local[v] for v in f['vertices']));candidates.setdefault(key,[]).append(r['rank'])
    face=next(f for f,rs in candidates.items() if len(rs)==2)
    owner=complete['faces'][face][0]
    def remove(rows,rank=None):
        for r in rows:
            if rank is not None and r['rank']!=rank:continue
            local={v['id']:tuple(v['xyz']) for v in r['vertices']}
            r['face_labels']=[f for f in r['face_labels'] if tuple(sorted(local[v] for v in f['vertices']))!=face]
    ghost_only=copy.deepcopy(records);remove(ghost_only,owner);g=diagnostic.inspect(ghost_only)
    check('owner-only omission still globally covered',g['complete_global_face_sets'] and g['counts']['ghost_only_label_records']==1)
    check('strict old admission still accepts global union',strict.assemble(ghost_only)['counts']['boundary_faces']==complete['counts']['physical_boundary_faces'])
    missing=copy.deepcopy(records);remove(missing);m=diagnostic.inspect(missing)
    check('all copies missing remains invalid',not m['complete_global_face_sets'] and m['counts']['missing_boundary_faces']==1)
    check('classification does not call this only an owner filter',m['coverage_classification']=='missing_from_all_exported_rank_face_labels')
    try:strict.assemble(missing)
    except strict.Invalid:checks.append('original strict incomplete-label rejection unchanged')
    else:raise AssertionError('Strict audit wrongly accepted missing label')
    flow=diagnostic.persistence(m,m)
    check('unrecovered overlap stays missing',flow['missing_still_missing']==1 and flow['recovered_by_overlap']==0)
    flow=diagnostic.persistence(m,complete)
    check('overlap recovery explicitly observed',flow['recovered_by_overlap']==1 and flow['same_owned_geometry_and_owners'])
    paired=diagnostic.paired_label_diagnosis(complete,m,complete)
    check('exact face reference marker only',paired['exact_coordinate_reference_matches']==1 and paired['unknown_reference_marker']==0)
    check('old marker hypothesis not forced true',paired['missing_where_old_owner_had_no_exported_marker']==0)
    bad=copy.deepcopy(records);bad.pop()
    try:diagnostic.inspect(bad)
    except strict.Invalid:checks.append('missing rank rejected')
    else:raise AssertionError('Missing rank accepted')
    bad=copy.deepcopy(records);bad[0]['cells'].append(copy.deepcopy(bad[0]['cells'][0]))
    try:diagnostic.inspect(bad)
    except strict.Invalid:checks.append('duplicate local tet rejected')
    else:raise AssertionError('Duplicate tet accepted')
    with args.output.open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(dict(kind='ns_exo_parmmg_boundary_diagnostic_controls',passed=True,checks=checks,
            new_MPI=False,synthetic_only=True,pde_qualified=False),stream,indent=2);stream.write('\n')
    print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':main()
