"""Locate unused coarse DOFs in the original constrained-meshing point recipes."""
import argparse
import math
from pathlib import Path

from compare_dofs import keyed_dofs
from compare_frozen import read_csr
from e6_small_fe import GEOMETRIES
from e6_small_fe_replay import checked_archive
from transfer_point_compare import fingerprint, read, require, save


def coordinates(path):
    points = [tuple(map(float, line.split())) for line in path.read_text().splitlines()]
    require(all(len(p) == 3 and all(map(math.isfinite, p)) for p in points), 'Bad recipe coordinates')
    return points


def empty_columns(root, geometry, method, ranks):
    inputs = root/'ns-exo'/geometry.input_name
    point_file = inputs/(method+'-points.txt')
    points = coordinates(point_file)
    plc = read(inputs/'proofs/PLC.json', 4*1024**2)
    boundary_count = len(plc['points'])
    require(len(points) == boundary_count+geometry.budget and
            all(tuple(p) == q for p,q in zip(plc['points'],points)), 'Wrong PLC or interior point order')
    recipe = read(inputs/(method+'-recipe.json'))
    witnesses = recipe['point_witnesses' if method=='P' else 'witnesses']
    require(len(witnesses) == geometry.budget, 'Missing point witnesses')
    fine = read(inputs/'original-coordinates.json')['coordinates']
    require(len(fine) == geometry.vertices, 'Wrong original vertex count')
    positions = {tuple(round(x,12) for x in point): i for i,point in enumerate(points)}
    require(len(positions) == len(points), 'Rounded recipe coordinate collision')
    directory = root/'execution-001'/f'transfer-{method}-p{ranks}'
    keys = list(keyed_dofs(directory/'transfer-coarse-sample')[0])
    matrix = directory/'transfer-P.bin'
    nr,nc,_,cols,vals = read_csr(matrix)
    require((nr,nc) == (geometry.fine_dofs,geometry.coarse_dofs) and nc == len(keys), 'Wrong transfer shape')
    nonzero = {col for col,value in zip(cols,vals) if value != 0.0}
    missing = {}
    for col in sorted(set(range(nc))-nonzero):
        tag,*xyz = keys[col]
        p = positions[tuple(xyz)]
        missing.setdefault(p,[]).append(tag)
    located = []
    for pos,components in sorted(missing.items()):
        interior = pos-boundary_count
        point = points[pos]
        located.append(dict(ordered_point_index=pos,interior_index=interior if interior>=0 else None,
                            xyz_cm=point,empty_components=sorted(components),source='interior' if interior>=0 else 'PLC',
                            minimum_distance_to_a_fine_vertex_cm=min(math.dist(point,p) for p in fine),
                            accepted_original_point_witness=witnesses[interior] if interior>=0 else None))
    return dict(method=method,ranks=ranks,empty_columns=nc-len(nonzero),locations=located,
                matrix_sha256=fingerprint(matrix)['sha256'],ordered_points_sha256=fingerprint(point_file)['sha256'])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--archive',type=Path,required=True)
    parser.add_argument('--replay',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    evidence = read(args.replay)
    require(evidence['replay_completed'], 'Expected closed FE replay')
    geometry = GEOMETRIES[evidence['geometry']]
    archive = checked_archive(args.archive,evidence['archive']['index_sha256'])
    require(archive == evidence['archive'], 'Archive differs from FE source')
    rows = [empty_columns(args.archive,geometry,method,ranks) for method in ('V','P') for ranks in (1,2,4)]
    save(args.output,dict(kind='ns_exo_small_FE_empty_columns',geometry=geometry.name,archive=archive,
         original_experiment_passed=evidence['original_experiment_passed'],rows=rows,
         scope='Indices are zero-based. Components 0,1,2 are velocity, 3 is pressure. Exact zero means no nonzero coefficient in the captured prolongation column.'))
