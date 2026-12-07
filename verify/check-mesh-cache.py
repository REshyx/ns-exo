#!/usr/bin/env python3
"""Physical cache identities must survive repartition and expose label changes."""
import copy
import importlib.util
import itertools
import json
from pathlib import Path
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / 'experiments/ddconf'))
spec = importlib.util.spec_from_file_location('mesh_cache', root / 'experiments/ddconf/mesh_cache.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
tet = [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.), (0., 0., 1.)]
points = [[len(vertices)-1, sorted(vertices)] for size in range(1, 5) for vertices in itertools.combinations(tet, size)]
labels = [{'name': 'Face Sets', 'default_value': -1, 'entries': [[11+i, p] for i, p in enumerate(points) if p[0] == 2]},
          {'name': 'named-cell', 'default_value': -1, 'entries': [[7, p] for p in points if p[0] == 3]}]

def physical(directory, name, ranks, mutated=None):
    records = []
    for rank in range(ranks):
        owned = (mutated or points)[rank::ranks]
        keys = {module.canonical(x) for x in owned}
        record = {'rank': rank, 'ranks': ranks, 'points': list(reversed(owned)), 'labels': [
            {**label, 'entries': [row for row in label['entries'] if module.canonical(row[1]) in keys]} for label in labels]}
        path = directory / (name+'-'+str(rank)+'.json')
        path.write_text(json.dumps(record))
        records.append(path)
    return module.physical_probe(records, ranks)

with tempfile.TemporaryDirectory() as tmp:
    directory = Path(tmp)
    original = physical(directory, 'one', 1)
    assert original == physical(directory, 'two', 2) == physical(directory, 'four', 4)
    assert original['face_sets_cover_boundary_once']
    assert original['counts']['boundary_faces'] == 4
    labels[0]['entries'][0][0] += 100
    changed = physical(directory, 'changed', 2)
    assert changed['sha256'] != original['sha256']
    labels[0]['entries'].pop()
    assert not physical(directory, 'missing', 2)['face_sets_cover_boundary_once']
    try:
        physical(directory, 'coincident', 1, points+[copy.deepcopy(points[0])])
    except ValueError:
        pass
    else:
        raise AssertionError('Duplicate physical owned entity was accepted')
print('PASS cache physical identity: reordered/repartitioned entities, labels, missing faces, duplicates')
