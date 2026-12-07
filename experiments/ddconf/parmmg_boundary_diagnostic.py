"""Independent node-ID incidence diagnostics for incomplete Face Sets snapshots.

This reader reports missing global records. It never admits an incomplete label
map and does not change the original strict interface audit or native outcome.
"""
from collections import Counter, defaultdict
from itertools import combinations
import math

import parmmg_interface_audit as strict
from parmmg_interface_tolerance import match_points


def inspect(records):
    require = strict.require
    require(isinstance(records,list) and records, 'No records')
    ranks = strict.integer(records[0].get('ranks'),1)
    require(ranks in (1,2,4) and len(records) == ranks, 'Bounded complete rank set required')
    vertices, reverse, cells, labels, label_ranks, local_faces = {}, {}, {}, {}, defaultdict(set), defaultdict(set)
    seen_ranks, phases, ghosts, measured, essential_ids = set(), set(), [], set(), None
    per_rank=[]
    for record in records:
        require(record.get('schema_version') == 1 and record.get('kind') == 'ns_exo_parmmg_interface_rank_snapshot', 'Snapshot schema differs')
        rank = strict.integer(record.get('rank')); require(rank < ranks and rank not in seen_ranks and record['ranks'] == ranks, 'Rank duplicate/P differs')
        seen_ranks.add(rank); phases.add(record.get('phase'))
        ids = tuple(sorted(strict.integer(v,1) for v in record['essential_face_ids']))
        require(len(ids) == len(set(ids)), 'Essential marker duplicate')
        if essential_ids is None: essential_ids=ids
        require(ids == essential_ids, 'Essential marker list differs')
        if record.get('measured_p1_dofs') is not None: measured.add(strict.integer(record['measured_p1_dofs'],1))
        local={}
        for value in record['vertices']:
            p,g = strict.integer(value['id']),strict.integer(value['global_id']);xyz=strict.coordinate(value['xyz'])
            require(p not in local and (g not in vertices or vertices[g] == xyz), 'Local/global vertex conflict')
            require(xyz not in reverse or reverse[xyz] == g, 'Coincident distinct global IDs')
            local[p]=g;vertices[g]=xyz;reverse[xyz]=g
        def key(points,n):
            require(isinstance(points,list) and len(points) == n and all(type(v) is int and v in local for v in points), 'Invalid connectivity')
            out=tuple(sorted(local[v] for v in points));require(len(set(out)) == n, 'Repeated simplex vertex');return out
        local_cells=set()
        for cell in record['cells']:
            k=key(cell['vertices'],4);owner=strict.integer(cell['owner'])
            require(owner < ranks and type(cell['owned']) is bool and k not in local_cells, 'Bad ownership/duplicate local tet')
            local_cells.add(k)
            for face in combinations(k,3): local_faces[face].add(rank)
            if cell['owned']:
                require(owner == rank and k not in cells, 'Duplicate/wrong owned tet');cells[k]=owner
            else:
                require(owner != rank,'Ghost owner equals rank');ghosts.append((k,owner))
        local_labels={}
        for face in record['face_labels']:
            k=key(face['vertices'],3);value=strict.integer(face['value'],1)
            require(k not in local_labels and rank in local_faces[k], 'Duplicate/nonlocal face record')
            require(k not in labels or labels[k] == value,'Conflicting global Face Sets value')
            local_labels[k]=value;labels[k]=value;label_ranks[k].add(rank)
        per_rank.append(dict(rank=rank,local_tetrahedra=len(local_cells),owned_tetrahedra=sum(v==rank for v in cells.values()),
            local_face_label_records=len(local_labels),exported_marker_values=sorted(set(local_labels.values())),
            local_markers=dict(sorted(Counter(local_labels.values()).items()))))
    require(seen_ranks == set(range(ranks)) and len(phases) == 1 and next(iter(phases)) in ('before','adapted','overlap'), 'Rank/phase incomplete')
    require(0 < len(cells) <= 20000 and len(vertices) <= 20000, 'Small diagnostic bound')
    require(all(cells.get(k) == owner for k,owner in ghosts), 'Ghost has no correct global owned tet')
    require(len(measured) <= 1 and (not measured or all(r.get('measured_p1_dofs') is not None for r in records)), 'Inconsistent measured dimensions')
    faces=defaultdict(list);edges=set();used=set();volumes=[]
    for tet,owner in cells.items():
        used.update(tet);edges.update(combinations(tet,2));volumes.append(strict.volume(tuple(vertices[v] for v in tet)))
        for face in combinations(tet,3):faces[face].append(owner)
    require(used == set(vertices) and all(len(v) in (1,2) for v in faces.values()), 'Unused vertex/nonmanifold face')
    boundary={f for f,owners in faces.items() if len(owners)==1}
    require(set(labels) <= boundary, 'Face Sets entry is absent/nonphysical')
    missing=boundary-set(labels);ghost_only={f for f in labels if faces[f][0] not in label_ranks[f]}
    partition={f:frozenset(owners) for f,owners in faces.items() if len(owners)==2 and owners[0]!=owners[1]}
    p_edges={e for f in partition for e in combinations(f,2)};p_vertices={v for f in partition for v in f}
    essential={v for f,value in labels.items() if value in essential_ids for v in f}
    measured_value=next(iter(measured)) if measured else None
    def xyz_key(entity):return tuple(sorted(vertices[v] for v in entity))
    stats=dict(owned_tetrahedra=len(cells),vertices=len(vertices),ghost_records=len(ghosts),
        physical_boundary_faces=len(boundary),global_face_label_records=len(labels),missing_boundary_faces=len(missing),
        ghost_only_label_records=len(ghost_only),partition_faces=len(partition),partition_edges=len(p_edges),partition_vertices=len(p_vertices),
        global_markers={str(k):v for k,v in sorted(Counter(labels.values()).items())},
        owner_local_markers={str(k):v for k,v in sorted(Counter(labels[f] for f in labels if faces[f][0] in label_ranks[f]).items())},
        ghost_only_markers={str(k):v for k,v in sorted(Counter(labels[f] for f in ghost_only).items())},
        boundary_area_by_marker_cm2={str(value):math.fsum(strict.area(xyz_key(f)) for f,marker in labels.items() if marker==value) for value in sorted(set(labels.values()))},
        missing_boundary_area_cm2=math.fsum(strict.area(xyz_key(f)) for f in missing),
        missing_by_owner={str(k):v for k,v in sorted(Counter(faces[f][0] for f in missing).items())},
        absolute_tet_volume_sum_cm3=math.fsum(volumes),actual_probe_p1_dofs=measured_value,
        free_dofs_from_observed_essential_union=4*len(vertices)-3*len(essential),essential_vertices=len(essential),
        actual_dof_matches_observed_union=None if measured_value is None else measured_value==4*len(vertices)-3*len(essential))
    return dict(ranks=ranks,phase=next(iter(phases)),vertices={*vertices.values()},
        cells={xyz_key(k):v for k,v in cells.items()},faces={xyz_key(k):v for k,v in faces.items()},
        edges={xyz_key(k) for k in edges},labels={xyz_key(k):v for k,v in labels.items()},
        interface={xyz_key(k):v for k,v in partition.items()},interface_edges={xyz_key(k) for k in p_edges},
        interface_vertices={vertices[v] for v in p_vertices},
        missing={xyz_key(k):dict(global_vertex_ids=list(k),owner=faces[k][0],local_copy_ranks=sorted(local_faces[k])) for k in missing},
        per_rank=sorted(per_rank,key=lambda r:r['rank']),counts=stats,
        complete_global_face_sets=not missing,
        coverage_classification='missing_from_all_exported_rank_face_labels' if missing else
            'global_complete_with_ghost_only_records' if ghost_only else 'global_complete_including_owner_records',
        scope='All exported local face records merged;owned global tet incidence. Missing labels remain invalid;no library-internal tag claim')


def persistence(adapted, overlap):
    strict.require(adapted['ranks'] == overlap['ranks'], 'P differs')
    same=adapted['cells']==overlap['cells']
    return dict(same_owned_geometry_and_owners=same,same_global_labels=adapted['labels']==overlap['labels'],
        missing_before=len(adapted['missing']),missing_after=len(overlap['missing']),
        missing_still_missing=sum(f in overlap['missing'] for f in adapted['missing']),
        recovered_by_overlap=sum(f in overlap['labels'] for f in adapted['missing']),
        scope='Coordinate-keyed same physical face,all exported owner/ghost labels;not a replacement for missing-tag admission')


def paired_label_diagnosis(before, actual, complete_reference):
    strict.require(before['ranks'] == actual['ranks'] == complete_reference['ranks'] and complete_reference['complete_global_face_sets'],
                   'Paired reference must have complete global labels at same P')
    old={r['rank']:set(r['exported_marker_values']) for r in before['per_rank']}
    matched,unknown,prediction_match,rows=Counter(),0,0,[]
    for face,record in sorted(actual['missing'].items()):
        marker=complete_reference['labels'].get(face)
        if marker is None:unknown+=1
        else:matched[marker]+=1;prediction_match+=marker not in old[record['owner']]
        rows.append(dict(xyz_cm=face,**record,paired_reference_marker=marker,
            old_owner_exported_marker_values=sorted(old[record['owner']]),
            old_owner_missing_that_marker=None if marker is None else marker not in old[record['owner']]))
    known=0;predicted_missing=0;predicted_observed=0
    for face,owners in actual['faces'].items():
        if len(owners)!=1 or face not in complete_reference['labels']:continue
        known+=1;marker=complete_reference['labels'][face]
        if marker not in old[owners[0]]:
            predicted_missing+=1;predicted_observed+=face in actual['labels']
    return dict(missing_faces=len(rows),exact_coordinate_reference_matches=sum(matched.values()),
        missing_by_paired_reference_marker={str(k):v for k,v in sorted(matched.items())},unknown_reference_marker=unknown,
        missing_where_old_owner_had_no_exported_marker=prediction_match,
        reference_matched_boundary_faces=known,predicted_missing_by_old_marker_presence=predicted_missing,
        predicted_missing_but_actually_labelled=predicted_observed,faces=rows,
        interpretation='Missing from all exported ranks,not merely an owned-only filter;paired markers are exact same three XYZ,not guessed by position.',
        static_guard_hypothesis='PETSc parmmgadapt.c:451-452 tests old rank-local bdLabel stratum before setting new boundary label.',
        limitations=['Old exported marker presence is observed;empty DMLabel stratum metadata itself was not exported.',
                    'Returned DM records do not expose PMMG_Get_triangles faceTagsNew or internal required flags.',
                    'Current PETSc source has no immutable original compiled-source inventory;source hypothesis is separate from raw observation.'])


def interface_survival(before, after):
    rows=[]
    for tolerance in (0.,1.e-12,1.e-10):
        mapping,counts=match_points(before['interface_vertices'],after['vertices'],tolerance)
        def key(entity):return tuple(sorted(mapping[p] for p in entity)) if all(p in mapping for p in entity) else None
        fs={f:key(f) for f in before['interface']};es={e:key(e) for e in before['interface_edges']}
        rows.append(dict(**counts,edges_as_any_edge=sum(e in after['edges'] for e in es.values() if e is not None),
            faces_as_any_face=sum(f in after['faces'] for f in fs.values() if f is not None),
            faces_still_partition_faces=sum(f in after['interface'] for f in fs.values() if f is not None),
            faces_same_rank_sets=sum(f in after['interface'] and before['interface'][old]==after['interface'][f]
                                    for old,f in fs.items() if f is not None)))
    physical={p for f in before['labels'] for p in f}
    return dict(rows=rows,old_partition_vertices_on_physical_boundary=len(before['interface_vertices']&physical),
        original_global_face_sets_complete=before['complete_global_face_sets'],
        output_global_face_sets_complete=after['complete_global_face_sets'],
        scope='Small unique XYZ correspondence and unoriented face/edge survival,not historical-ID or PDE admission')
