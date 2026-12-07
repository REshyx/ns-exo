#!/usr/bin/env python3
"""Offline unique physical matching; never converts tolerance into PDE admission."""
import argparse
from bisect import bisect_left, bisect_right
from collections import Counter
from fractions import Fraction
import json
import math
from pathlib import Path

import parmmg_interface_audit as audit


def match_points(original, current, tolerance):
    audit.require(type(tolerance) is float and math.isfinite(tolerance) and tolerance >= 0,
                  'Finite nonnegative absolute tolerance required')
    points=sorted(current);xs=[p[0] for p in points];limit=Fraction.from_float(tolerance)
    mapping={};missing=set();ambiguous=set();any_candidate=set();candidate_pairs=0
    for p in sorted(original):
        if tolerance==0:
            candidates=[p] if p in current else []
        else:
            # One outward ULP encloses each rounded x +/- tolerance endpoint.
            low=math.nextafter(p[0]-tolerance,-math.inf);high=math.nextafter(p[0]+tolerance,math.inf)
            candidates=[]
            for q in points[bisect_left(xs,low):bisect_right(xs,high)]:
                if all(abs(Fraction.from_float(x)-Fraction.from_float(y))<=limit for x,y in zip(p,q)):
                    candidates.append(q)
        candidate_pairs+=len(candidates)
        if candidates:any_candidate.add(p)
        if len(candidates)==1:mapping[p]=candidates[0]
        elif not candidates:missing.add(p)
        else:ambiguous.add(p)
    multiplicity=Counter(mapping.values());many_to_one={p for p,q in mapping.items() if multiplicity[q]>1}
    for p in many_to_one:del mapping[p]
    maximum=max((float(max(abs(Fraction.from_float(x)-Fraction.from_float(y)) for x,y in zip(p,q)))
                 for p,q in mapping.items()),default=0.0)
    return mapping,dict(tolerance_cm=tolerance,original_points=len(original),points_with_any_candidate=len(any_candidate),
        uniquely_bijectively_matched_points=len(mapping),missing_points=len(missing),multiple_candidate_points=len(ambiguous),
        many_to_one_points=len(many_to_one),candidate_pairs=candidate_pairs,max_absolute_component_delta_cm=maximum)


def compare(before,after,tolerances,essential_ids):
    audit.require(tolerances==sorted(set(tolerances)) and tolerances[0]==0.,'Increasing declared tolerances starting at0 required')
    original=before['interface_vertices'];rows=[]
    for tolerance in tolerances:
        mapping,counts=match_points(original,after['vertices'],tolerance)
        def mapped(entity):
            return tuple(sorted(mapping[p] for p in entity)) if all(p in mapping for p in entity) else None
        faces={old:mapped(old) for old in before['interface']}
        edges={old:mapped(old) for old in before['interface_edges']}
        rows.append(dict(**counts,
            original_partition_edges_found_as_any_edge=sum(key in after['edges'] for key in edges.values() if key is not None),
            original_partition_faces_found_as_any_face=sum(key in after['faces'] for key in faces.values() if key is not None),
            original_partition_faces_still_partition_faces=sum(key in after['interface'] for key in faces.values() if key is not None),
            retained_partition_faces_with_same_rank_sets=sum(key in after['interface'] and before['interface'][old]==after['interface'][key]
                for old,key in faces.items() if key is not None)))
    exact=audit.compare(before,after)['observations']
    audit.require(rows[0]['uniquely_bijectively_matched_points']==exact['original_partition_vertices_found_exactly'] and
        rows[0]['original_partition_faces_found_as_any_face']==exact['original_partition_faces_found_as_any_face'],
        'Independent exact signature/matcher disagreement')
    audit.require(all(a['points_with_any_candidate']<=b['points_with_any_candidate'] for a,b in zip(rows,rows[1:])),
        'Candidate existence is not monotone in tolerance')
    physical={p for face in before['labels'] for p in face}
    essential={p for face,value in before['labels'].items() if value in essential_ids for p in face}
    return dict(schema_version=1,kind='ns_exo_parmmg_interface_absolute_tolerance_comparison',passed=True,
        scope='Exhaustive small unique coordinate correspondence and unoriented physical entity survival;not point-ID tracking',
        metric='absolute_componentwise_Linf_cm_with_exact_dyadic_threshold_comparison',rows=rows,
        original_partition_vertices_on_physical_boundary=len(original&physical),
        original_partition_vertices_in_declared_essential_union=len(original&essential),
        original_partition_vertices_on_each_physical_marker={str(value):len(original&{p for face,v in before['labels'].items() if v==value for p in face})
            for value in sorted(set(before['labels'].values()))},
        required_entity_flags_observed=False,pde_qualified=False,performance_qualified=False,
        limitations=['Tolerance match is accepted only for a one-to-one correspondence;ambiguous points remain unresolved.',
            'Candidate existence is monotone;unique matches need not be monotone if another candidate enters the band.',
            'Retained points/faces are physical-coordinate entities,not the remesher historical vertex IDs.',
            'No full PLC/domain/all-label/PDE equivalence or interface-lock guarantee is inferred.'])


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--directory',type=Path,required=True);p.add_argument('--boundary',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    authority=json.loads(args.boundary.read_bytes());audit.require(authority.get('mesh_length_unit')=='cm','Original explicit cm BC authority required')
    ids={x['id'] for k in ('inlets','walls') for x in authority[k]}
    before,first=audit.read_snapshot(args.directory,'before');after,second=audit.read_snapshot(args.directory,'adapted')
    result=compare(before,after,[0.,1e-12,1e-10],ids)
    result.update(snapshot_files=first+second,boundary_authority=audit.fingerprint(args.boundary),source_files=[audit.fingerprint(__file__),audit.fingerprint(audit.__file__)])
    with args.output.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2,allow_nan=False);f.write('\n')
    print(json.dumps(dict(passed=True,rows=result['rows'])))


if __name__=='__main__':main()
