#!/usr/bin/env python3
import argparse
import importlib.util
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'experiments/ddconf'))
import parmmg_interface_tolerance as tool
spec=importlib.util.spec_from_file_location('grid_fixture',ROOT/'verify/check-parmmg-interface-audit.py')
grid=importlib.util.module_from_spec(spec);spec.loader.exec_module(grid)


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);args=p.parse_args();checks=[]
    original={(0.,0.,0.)};current={(2.**-45,0.,0.)}
    for tolerance,expected in [(0.,0),(1e-14,0),(1e-12,1)]:
        mapping,row=tool.match_points(original,current,tolerance);assert len(mapping)==expected;checks.append('exact_threshold_%g'%tolerance)
    mapping,row=tool.match_points(original,{(0.,0.,0.),(2.**-45,0.,0.)},1e-12)
    assert not mapping and row['multiple_candidate_points']==1;checks.append('multiple_candidates_not_silently_nearest')
    mapping,row=tool.match_points({(0.,0.,0.),(2.**-45,0.,0.)},{(0.,0.,0.)},1e-12)
    assert not mapping and row['many_to_one_points']==2;checks.append('many_to_one_not_bijection')
    for ranks in (1,2,4):
        before=grid.grid(4,ranks);after=grid.grid(4,ranks,'adapted')
        for record in after:
            for vertex in record['vertices']:vertex['xyz']=[x+2.**-45 for x in vertex['xyz']]
        left=tool.audit.assemble(before);right=tool.audit.assemble(after)
        result=tool.compare(left,right,[0.,1e-12,1e-10],{1,3})
        for row in result['rows'][1:]:
            assert row['uniquely_bijectively_matched_points']==len(left['interface_vertices']) and row['original_partition_faces_found_as_any_face']==len(left['interface'])
        expected=0 if ranks==1 else 16 if ranks==2 else 30
        assert result['original_partition_vertices_on_physical_boundary']==expected
        checks.append('translated_grid_and_boundary_intersections_p%d'%ranks)
    target=Path(args.output)
    with target.open('x',encoding='utf-8') as f:json.dump(dict(schema_version=1,kind='ns_exo_parmmg_interface_tolerance_controls',passed=True,checks=checks,
        scope='Synthetic numerical matching controls only',new_MPI=0,new_native_queries=0,pde_qualified=False,performance_qualified=False),f,indent=2);f.write('\n')
    print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':main()
