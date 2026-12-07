"""Bounded algebraic projection-oracle controls, without PETSc or MPI."""
import argparse
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'experiments/ddconf/numerics'))
import transfer_point_compare as points
import transfer_point_projection as projection


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    assert not args.output.exists()
    checks = []

    def check(name, value):
        assert value, name
        checks.append(dict(name=name, passed=True))

    def reject(name, function):
        try:
            function()
        except (ValueError, OSError, KeyError, TypeError, struct.error):
            checks.append(dict(name=name, passed=True))
            return
        raise AssertionError(name)

    with tempfile.TemporaryDirectory() as directory:
        d = Path(directory)
        prefix = d / 'original'
        canonical = d / 'canonical.bin'
        group = d / 'group.json'

        def vec(name, values):
            Path(str(prefix) + '-' + name + '.bin').write_bytes(struct.pack('>2i', 1211214, len(values)) + struct.pack('>' + str(len(values)) + 'd', *values))

        fixture_counter = [0]

        def setup(weights=(.5,.5), component=(3.,3.), distance=.1, flags=9, projected=1, repaired=0, copies=1):
            nonlocal prefix, canonical, group
            fixture_counter[0] += 1
            one = d / str(fixture_counter[0])
            one.mkdir()
            prefix, canonical, group = one/'original', one/'canonical.bin', one/'group.json'
            Path(str(prefix)+'-P.bin').write_bytes(struct.pack('>4i',1211216,1,2,2)+struct.pack('>3i',2,0,1)+struct.pack('>2d',*weights))
            for name, values in [('x',[.2]),('y',[.3]),('z',[.4]),('component',[3.])]:
                vec('nonaffine-'+name, values)
            for name, values in [('x',[.2,.4]),('y',[.3,.3]),('z',[.4,.4]),('component',component)]:
                vec('coarse-sample-'+name, values)
            raw = points.RECORD.pack(.2,.3,.4,distance,0,0,8,0,0,0,0,flags)
            canonical.write_bytes(raw*copies)
            points.save(group, dict(kind='ns_exo_transfer_point_group',passed=True,canonical=points.fingerprint(canonical),counts=dict(projected_vertices=projected,repaired=repaired)))

        setup()
        got = projection.verify(group,prefix,16384)
        check('independent-pressure-E-action-reconstructs-distance',got['passed'] and got['point_count']==1 and got['max_distance_error']<1e-15)
        setup(distance=0.,flags=0,projected=0,weights=(1.,0.))
        check('unprojected-point-uses-original-coordinate',projection.verify(group,prefix,16384)['max_distance_error']==0.)
        setup(distance=0.,flags=7,projected=0,repaired=1,weights=(1.,0.))
        check('synthetic-repaired-projection-action-only',projection.verify(group,prefix,16384)['repaired']==1)
        for name, kwargs in [('wrong-displacement',dict(distance=.2)),('nonunit-pressure-row',dict(weights=(.4,.5))),('velocity-column-in-pressure-row',dict(component=(0.,3.))),('projected-flag-disagrees',dict(flags=1)),('nonzero-repaired-displacement',dict(flags=13,repaired=1)),('rounded-coordinate-collision',dict(copies=2)),('derived-count-mismatch',dict(projected=0))]:
            setup(**kwargs)
            reject(name,lambda:projection.verify(group,prefix,16384))
        setup()
        reject('original-export-byte-cap',lambda:projection.verify(group,prefix,64))
        canonical.write_bytes(canonical.read_bytes()+b'X')
        reject('closed-canonical-drift',lambda:projection.verify(group,prefix,16384))
    report = dict(kind='ns_exo_small_projection_synthetic_controls',passed=True,checks=checks,new_MPI=0,new_scheduler_queries=0,scope='Fabricated small CSR and coordinate fields only; not repaired-branch compute coverage',sources=[points.fingerprint(Path(__file__)),points.fingerprint(Path(projection.__file__)),points.fingerprint(Path(points.__file__))])
    points.save(args.output,report)
    print(json.dumps(dict(passed=True,controls=len(checks))))


if __name__=='__main__':
    main()
