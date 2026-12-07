#!/usr/bin/env python3
"""Small exact mapping/geometry tests; --netcdf adds actual Exodus round trips."""
import argparse
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/ddconf/numerics"))
from e6_geometry import (Domain, FACES, audit_segments, audit_surface, barycentric,
                         mesh_quality, segment_distance, volume)
from e6_plc import boundary_bindings, exo, incidence, point_key, write_exodus
from e6_audit import backend_output, backend_point_observations, inlet_shape_flux, reread_exodus

POINTS = [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.), (0., 0., 1.)]
TETS = [(0, 1, 2, 3)]
FACETS = [(f, m) for f, m in zip(FACES, (11, 21, 101, 102))]
GROUPS = [{"id": m, "name": n} for m, n in ((11, "inlet1"), (21, "wall"), (101, "out1"), (102, "out2"))]
FIELDS = {"Normal_x": [1., 2., 3., 4.], "Normal_y": [0.]*4, "Normal_z": [0.]*4}


def fixture():
    return {"backend": "TetGen-1.6", "policy": "fixed-input-observed", "switches": "pYQzS0O0", "optimizer_disabled_claim": False,
            "points": list(POINTS), "tetrahedra": [list(TETS[0])], "boundary_faces": [[*f, m] for f, m in FACETS]}


def source(): return {"fine_volume": 1/6, "domain": Domain(POINTS, TETS, FACETS)}


class Geometry(unittest.TestCase):
    def test_slab_location_matches_exhaustive_first_cell(self):
        # Shared faces, repeated cells and cuts through vertices exercise ties.
        for axis in range(3):
            points, cells = [], []
            for offset in range(18):
                local = [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.), (0., 0., 1.)]
                base = len(points)
                for point in local:
                    p = list(point)
                    p[axis] += offset
                    points.append(tuple(p))
                cells.append(tuple(base + i for i in range(4)))
            cells.insert(1, cells[0])
            domain = Domain(points, cells, [])
            self.assertEqual(domain.slab_axis, axis)
            xs = list(points) + [tuple(sum(points[v][d] for v in tet)/4 for d in range(3)) for tet in cells]
            for cut in domain.slab_cuts:
                for delta in (-domain.epsilon, 0., domain.epsilon):
                    p = [.125, .125, .125]
                    p[axis] = cut + delta
                    xs.append(tuple(p))
            for point in xs:
                original = None
                for cell, tet in enumerate(cells):
                    lower, upper = domain.boxes[cell]
                    if all(lower[d] - domain.epsilon <= point[d] <= upper[d] + domain.epsilon for d in range(3)):
                        weights = barycentric(point, [points[v] for v in tet])
                        if min(weights) >= -1.e-12:
                            original = cell, weights
                            break
                if original is None:
                    with self.assertRaises(ValueError):
                        domain.locate(point)
                else:
                    self.assertEqual(domain.locate(point), original)

    def test_volume_and_barycentric(self):
        self.assertEqual(volume(POINTS), 1/6); self.assertEqual(barycentric((.25, .25, .25), POINTS), (.25,)*4)

    def test_quality_closed_known_shape(self):
        q = mesh_quality(POINTS, TETS); self.assertAlmostEqual(q["volume"], 1/6)
        self.assertAlmostEqual(q["distributions"]["minimum_height"]["min"], 1/(3**.5))
        self.assertAlmostEqual(q["distributions"]["minimum_dihedral_degrees"]["min"], 54.735610317245346)
        self.assertAlmostEqual(q["distributions"]["radius_edge"]["min"], (3**.5)/2)

    def test_closed_surface(self):
        self.assertAlmostEqual(audit_surface(POINTS, FACETS, 1.e-11)["signed_volume"], 1/6)

    def test_surface_negative(self):
        for facets in ([], FACETS[:-1], FACETS+[FACETS[0]], [(FACETS[0][0][::-1], 11)]+FACETS[1:]):
            with self.subTest(facets=facets), self.assertRaises(ValueError): audit_surface(POINTS, facets, 1.e-11)

    def test_strict_inside(self):
        d = source()["domain"]; self.assertEqual(d.check_point((.1, .1, .1))["fine_cell"], 0)
        for p in ((0., 0., 0.), (.8, .8, .8), (-.1, .1, .1)):
            with self.subTest(p=p), self.assertRaises(ValueError): d.check_point(p)

    def test_endpoints_inside_not_segment_inside(self):
        second = [(x+3, y, z) for x, y, z in POINTS]; points = POINTS+second
        facets = FACETS+[(tuple(i+4 for i in f), m) for f, m in FACETS]
        d = Domain(points, TETS+[(4, 5, 6, 7)], facets)
        d.check_point((.1, .1, .1)); d.check_point((3.1, .1, .1))
        with self.assertRaisesRegex(ValueError, "intersects PLC"): d.check_segment((.1, .1, .1), (3.1, .1, .1))

    def test_segment_pair_cross_and_unsplit(self):
        for points, edges in [([(0, 0, 0), (1, 1, 0), (1, 0, 0), (0, 1, 0)], [(0, 1), (2, 3)]),
                              ([(0, 0, 0), (1, 0, 0), (.5, 0, 0)], [(0, 1)])]:
            with self.assertRaises(ValueError): audit_segments(points, edges, 1.e-9)

    def test_adjacent_antiparallel_is_allowed(self):
        self.assertEqual(audit_segments([(-1, 0, 0), (0, 0, 0), (1, 0, 0)], [(0, 1), (1, 2)], 1.e-9)["segments"], 2)
        self.assertEqual(segment_distance((0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0)), 1)

    def test_exact_point_key(self):
        self.assertEqual(point_key((0., -0., 1.)), point_key((-0., 0., 1.)))
        self.assertNotEqual(point_key((1., 0., 0.)), point_key((1.0000000000000002, 0., 0.)))
        for p in ((float("nan"), 0, 0), (True, 0, 0)):
            with self.assertRaises(ValueError): point_key(p)

    def test_actual_frozen_boundary_helper_contract(self):
        for case in ("y30", "y65"):
            path = ROOT / "cases/boundary" / case / "boundary.json"
            boundary, roles = exo.boundary_config(path)
            labels = [{"id": row["id"], "name": row["side_set"]} for _, row in roles]
            actual, role_map, closure = boundary_bindings(path, labels)
            self.assertEqual(actual, boundary); self.assertEqual(sorted(role_map.values()), ["inlet", "outlet", "outlet", "wall"])
            self.assertEqual(len(closure), 3)


class BackendAudit(unittest.TestCase):
    def test_positive(self):
        tets, _, result = backend_output(fixture(), POINTS, FACETS, [(0, 1)], source())
        self.assertEqual(tets, TETS); self.assertEqual(result["segment_retention"], [True])

    def test_reordered_output_point_ids(self):
        data = fixture(); data["points"] = data["points"][::-1]
        data["tetrahedra"] = [[3-i for i in t] for t in data["tetrahedra"]]
        data["boundary_faces"] = [[*(3-i for i in row[:3]), row[3]] for row in data["boundary_faces"]]
        self.assertEqual(backend_output(data, POINTS, FACETS, [], source())[0], TETS)

    def test_negative_raw_orientation_normalized(self):
        data = fixture(); data["tetrahedra"] = [[0, 2, 1, 3]]
        self.assertEqual(backend_output(data, POINTS, FACETS, [], source())[2]["raw_negative_orientation_tets_normalized"], 1)

    def test_added_moved_and_duplicate_points_rejected(self):
        for points in ([*POINTS, (.1, .1, .1)], [(1.e-16, 0, 0), *POINTS[1:]], [POINTS[0]]*4):
            data = fixture(); data["points"] = points
            with self.subTest(points=points), self.assertRaises(ValueError): backend_output(data, POINTS, FACETS, [], source())

    def test_failed_extra_point_is_observed_without_admission(self):
        data = fixture(); data["points"].append((.1, .1, .1))
        observation = backend_point_observations(data, POINTS)
        self.assertEqual(observation["added_backend_points_when_all_inputs_preserved"], 1)
        self.assertEqual(observation["missing_input_coordinates"], 0)
        with self.assertRaises(ValueError): backend_output(data, POINTS, FACETS, [], source())

    def test_marker_missing_changed_and_duplicate_rejected(self):
        for variant in ("missing", "changed", "duplicate"):
            data = fixture()
            if variant == "missing": data["boundary_faces"].pop()
            if variant == "changed": data["boundary_faces"][0][3] = 999
            if variant == "duplicate": data["boundary_faces"].append(data["boundary_faces"][0])
            with self.subTest(variant=variant), self.assertRaises(ValueError): backend_output(data, POINTS, FACETS, [], source())

    def test_duplicate_tet_rejected(self):
        data = fixture(); data["tetrahedra"] *= 2
        with self.assertRaises(ValueError): backend_output(data, POINTS, FACETS, [], source())

    def test_input_unused_point_rejected(self):
        data = fixture(); data["points"].append((.1, .1, .1))
        with self.assertRaisesRegex(ValueError, "unused"): backend_output(data, [*POINTS, (.1, .1, .1)], FACETS, [], source())

    def test_inlet_static_flux(self):
        result = inlet_shape_flux(POINTS, FACETS, FIELDS, list(FIELDS), {11})
        self.assertEqual(result["11"]["nodes"], 3); self.assertEqual(result["11"]["shape_flux"], 0.)


class NetCDF(unittest.TestCase):
    def test_two_outlets_and_fields_roundtrip(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mesh.e"
            write_exodus(path, POINTS, TETS, FACETS, GROUPS, FIELDS)
            self.assertTrue(reread_exodus(path, POINTS, TETS, FACETS, GROUPS, FIELDS)["passed"])
            with self.assertRaisesRegex(ValueError, "Fresh"): write_exodus(path, POINTS, TETS, FACETS, GROUPS, FIELDS)

    def test_writer_missing_marker_rejected_before_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mesh.e"
            with self.assertRaises(ValueError): write_exodus(path, POINTS, TETS, FACETS[:-1], GROUPS, FIELDS)
            self.assertFalse(path.exists())

    def test_readback_rejects_wrong_expected_marker(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mesh.e"; write_exodus(path, POINTS, TETS, FACETS, GROUPS, FIELDS)
            altered = [(f, (21 if m == 11 else m)) for f, m in FACETS]
            with self.assertRaises(ValueError): reread_exodus(path, POINTS, TETS, altered, GROUPS, FIELDS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(); parser.add_argument("--netcdf", action="store_true"); args = parser.parse_args()
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in (Geometry, BackendAudit, *([NetCDF] if args.netcdf else [])))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print(json.dumps({"kind": "ns_exo_e6_software_checks", "tests": result.testsRun, "passed": result.wasSuccessful(), "actual_netcdf_roundtrip": args.netcdf,
                      "pde_qualification": False, "performance_qualification": False}))
    sys.exit(0 if result.wasSuccessful() else 1)
