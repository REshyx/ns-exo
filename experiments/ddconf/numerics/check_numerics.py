#!/usr/bin/env python3
"""Independent geometry and numerical-receipt checks, without optional packages."""
import math
import tempfile
import unittest
from pathlib import Path

from meshes import boundary, quality, structured_box, tetgen_input
from suite import fresh, read_records, location_checks
from compare_dofs import compare


class NumericalFixtureChecks(unittest.TestCase):
    def test_partition_of_unit_volume_and_boundary(self):
        for n in (2, 3, 5):
            points, tets = structured_box(n)
            metrics = quality(points, tets)
            self.assertEqual(len(tets), 6*n**3)
            self.assertAlmostEqual(metrics['volume'], 1.0, places=12)
            groups = boundary(points, tets)
            self.assertEqual(len(groups['inlet1']), 2*n*n)
            self.assertEqual(len(groups['outlet1']), 2*n*n)
            self.assertEqual(len(groups['wall']), 8*n*n)

    def test_points_and_edges_are_separate_controls(self):
        with tempfile.TemporaryDirectory() as directory:
            points, _ = tetgen_input(Path(directory)/'points.txt', centerline=True)
            edges_points, edges = tetgen_input(Path(directory)/'edges.txt', centerline=True, constrained=True)
            self.assertEqual(points, edges_points)
            self.assertEqual(len(edges), 4)
            self.assertEqual(len(points), 69)

    def test_manufactured_force_from_independent_finite_difference(self):
        # Independent finite differences of the exact polynomial, not the C++ force.
        nu, y, z, epsilon = .1, .31, .67, 1.e-4
        def velocity(yy, zz): return yy*(1-yy)*zz*(1-zz)
        laplacian = ((velocity(y+epsilon,z)-2*velocity(y,z)+velocity(y-epsilon,z)) +
                     (velocity(y,z+epsilon)-2*velocity(y,z)+velocity(y,z-epsilon)))/epsilon**2
        force = 2*nu*(y*(1-y)+z*(1-z))
        self.assertAlmostEqual(-nu*laplacian, force, places=8)

    def test_records_do_not_drop_failures(self):
        rows = read_records('DDCONF_E2 check=pressure_affine passed=0 max_error=1.0e-2\n', 'DDCONF_E2')
        self.assertEqual(rows[0]['passed'], 0)
        self.assertEqual(rows[0]['max_error'], .01)

    def test_fresh_directory_cannot_destroy_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'run'
            fresh(path)
            (path/'result.json').write_text('{}')
            with self.assertRaises(ValueError): fresh(path)

    def test_location_miss_is_not_silently_accepted(self):
        text = 'locate owned verts 40: inCoarseOwned 39 inCoarseHalo 0 bboxSnap 0 NOT_FOUND 1\nwrap: ifaceMiss=0 centroidMiss=0\n'
        self.assertFalse(location_checks(text)['passed'])
        self.assertFalse(location_checks(text.replace('NOT_FOUND 1','NOT_FOUND 0'))['passed'])
        actual = 'BENCH transfer_assembly owner_rows=1 vertex_p1=1 owned_vertices=40 snapped_vertices=0 max_snap=0 min_weight=0\n'
        self.assertTrue(location_checks(text+actual,40)['passed'])
        self.assertFalse(location_checks(text+actual.replace('snapped_vertices=0','snapped_vertices=1'),40)['passed'])
        self.assertFalse(location_checks(text+actual,41)['passed'])

    def test_layout_comparison_detects_changed_values_and_missing_dofs(self):
        first = {(3,0.,0.,0.):1.,(3,1.,0.,0.):2.}
        reordered = {(3,1.,0.,0.):2.,(3,0.,0.,0.):1.}
        self.assertTrue(compare(first,reordered,1.e-10,1.e-12)['passed'])
        self.assertFalse(compare(first,{(3,0.,0.,0.):1.},1.e-10,1.e-12)['passed'])
        reordered[(3,1.,0.,0.)] += .01
        self.assertFalse(compare(first,reordered,1.e-10,1.e-12)['passed'])


if __name__ == '__main__':
    unittest.main()
