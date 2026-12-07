"""Independent small-output checks for E6; no TetGen success-code shortcut."""
import itertools
import math

from e6_geometry import FACES, add, barycentric, cross, dot, mesh_quality, mul, norm, require, sub, volume
from e6_plc import exo, incidence, point_key, signature


def backend_point_observations(data, points):
    """Failure diagnostics only; never changes the prescribed input contract."""
    out = data.get("points", []); require(isinstance(out, list) and len(out) <= 40000, "Small raw point bound")
    expected = {point_key(p) for p in points}; keys = [point_key(p) for p in out]; actual = set(keys)
    unexpected = [(i, p) for i, (p, key) in enumerate(zip(out, keys)) if key not in expected]
    return {"input_points": len(points), "output_points": len(out), "input_coordinates_present": len(expected & actual),
            "missing_input_coordinates": len(expected-actual), "unexpected_output_coordinates": len(actual-expected),
            "duplicate_output_coordinates": len(keys)-len(actual), "unexpected_point_samples": unexpected[:20],
            "added_backend_points_when_all_inputs_preserved": len(actual-expected) if expected <= actual else None,
            "policy": "exact float64 coordinates, signed zero canonicalized only; observation does not waive failure"}


def backend_output(data, points, facets, prescribed_edges, source):
    require(data.get("backend") == "TetGen-1.6" and data.get("policy") == "fixed-input-observed" and
            data.get("switches") == "pYQzS0O0" and data.get("optimizer_disabled_claim") is False, "Unexpected backend policy")
    out = data["points"]; require(4 <= len(out) <= 20000 and len(out) == len(points), "Backend added/lost points")
    expected = {point_key(p): i for i, p in enumerate(points)}
    require(len(expected) == len(points), "Input coordinate collision")
    keys = [point_key(p) for p in out]
    require(len(set(keys)) == len(keys) and set(keys) == set(expected), "Backend moved/duplicated a point")
    to_input = [expected[k] for k in keys]; inverse = {v: i for i, v in enumerate(to_input)}
    tets, flipped = [], 0
    require(1 <= len(data["tetrahedra"]) <= 200000, "Small tetrahedron output bound")
    for row in data["tetrahedra"]:
        require(len(row) == 4 and all(type(v) is int and 0 <= v < len(out) for v in row), "Invalid backend TET4 index")
        tet = tuple(to_input[v] for v in row); signed = volume([points[v] for v in tet])
        require(math.isfinite(signed) and signed != 0, "Degenerate backend TET4")
        if signed < 0: tet = (tet[1], tet[0], tet[2], tet[3]); flipped += 1
        tets.append(tet)
    require({v for tet in tets for v in tet} == set(range(len(points))), "Backend left an input point unused")
    faces = incidence(tets); exterior = {k: v[0] for k, v in faces.items() if len(v) == 1}
    expected_faces = {tuple(sorted(f)): marker for f, marker in facets}
    require(len(expected_faces) == len(facets) and set(exterior) == set(expected_faces), "Backend changed prescribed exterior facets")
    output_faces = {}
    for row in data["boundary_faces"]:
        require(len(row) == 4 and all(type(v) is int for v in row) and all(0 <= v < len(out) for v in row[:3]), "Invalid backend facet record")
        key = tuple(sorted(to_input[v] for v in row[:3]))
        require(len(set(key)) == 3 and key in exterior and key not in output_faces, "Repeated/nonexterior backend facet")
        output_faces[key] = row[3]
    require(output_faces == expected_faces, "Backend lost/changed a facet marker")
    edges = {tuple(sorted(pair)) for tet in tets for pair in itertools.combinations(tet, 2)}
    retained = [tuple(sorted(e)) in edges for e in prescribed_edges]
    quality = mesh_quality(points, tets)
    require(abs(quality["volume"]-source["fine_volume"]) <= 1.e-10*source["fine_volume"], "Output/source PLC volume mismatch")
    # Exhaustive fixed-tolerance no-overlap incidence is complemented by one fine
    # locator for every coarse-cell centroid. It is not a generic exact-arithmetic
    # proof of arbitrary tetrahedral embeddedness.
    for row in quality["rows"]: source["domain"].locate(row["centroid"])
    return tets, edges, {"point_bijection": {"output_to_input": to_input, "input_to_output": [inverse[i] for i in range(len(points))],
              "normalization": "float64 exact, signed zero canonicalized only", "maximum_coordinate_displacement": 0.,
              "all_input_points_used": True, "added_points": 0, "lost_points": 0},
        "raw_negative_orientation_tets_normalized": flipped, "boundary_facets": len(exterior),
        "interior_faces": sum(len(v) == 2 for v in faces.values()), "mesh_edges": len(edges),
        "exterior_markers_exact": True, "face_incidence_one_or_two": True,
        "prescribed_segments": len(prescribed_edges), "prescribed_segments_existing_as_mesh_edges": sum(retained),
        "segment_retention": retained, "quality": quality,
        "tet_connectivity_signature": signature(sorted(tuple(sorted(t)) for t in tets)),
        "cell_centroid_source_coverage": {"checked": len(tets), "unresolved": 0,
             "scope": "every coarse centroid located without projection; with exact PLC/positive volume/incidence/volume checks"}}


def inlet_shape_flux(points, facets, fields, field_names, inlet_markers):
    result = {str(marker): {"area": 0., "shape_flux": 0., "facets": 0, "nodes": set()} for marker in inlet_markers}
    for face, marker in facets:
        if marker not in inlet_markers: continue
        a, b, c = [points[v] for v in face]; area_vector = mul(cross(sub(b, a), sub(c, a)), .5)
        mean = tuple(sum(fields[name][v] for v in face)/3 for name in field_names)
        row = result[str(marker)]; row["area"] += norm(area_vector); row["shape_flux"] += dot(mean, area_vector)
        row["facets"] += 1; row["nodes"].update(face)
    for row in result.values(): row["nodes"] = len(row["nodes"])
    return result


def reread_exodus(path, points, tets, facets, side_sets, fields):
    reader = exo.Exodus(path)
    try:
        header = reader.header()
        require(header["dimension"] == 3 and header["nodes"] == len(points) and header["elements"] == len(tets), "Exodus count mismatch")
        require([point_key(p) for p in reader.coordinates(0, len(points))] == [point_key(p) for p in points], "Exodus coordinate/point-ID mismatch")
        require(len(header["blocks"]) == 1 and header["blocks"][0]["elem_type"] == "TET4", "Exodus block identity mismatch")
        stored = reader.read("connect1", [0, 0], [len(tets), 4], "int")
        require(stored == [v+1 for tet in tets for v in tet], "Exodus connectivity mismatch")
        require([(s["id"], s["name"]) for s in header["side_sets"]] == [(s["id"], s["name"]) for s in side_sets], "Exodus label ID/name mismatch")
        actual = {}
        for group in header["side_sets"]:
            n = group["faces"]; elements = reader.read("elem_ss"+str(group["index"]), [0], [n], "int"); sides = reader.read("side_ss"+str(group["index"]), [0], [n], "int")
            for cell, side in zip(elements, sides):
                require(1 <= cell <= len(tets) and 1 <= side <= 4, "Exodus invalid elem/side")
                key = tuple(sorted(tets[cell-1][v] for v in FACES[side-1]))
                require(key not in actual, "Exodus duplicate marked facet"); actual[key] = group["id"]
        require(actual == {tuple(sorted(face)): marker for face, marker in facets}, "Exodus reconstructed facet/marker mismatch")
        require(header["nodal_fields"] == list(fields), "Exodus field-name mismatch")
        for i, (name, expected) in enumerate(fields.items()):
            data = reader.field(i, range(len(points)))
            require([float(data[j]).hex() for j in range(len(points))] == [float(v).hex() for v in expected], "Exodus nodal field bits changed")
        require(reader.text_attribute(-1, "mesh_length_unit") == "cm", "Exodus units missing/changed")
        return {"passed": True, "nodes": len(points), "tetrahedra": len(tets), "exterior_facets": len(actual),
                "fields": list(fields), "all_elem_side_markers_reconstructed": True, "coordinate_and_field_bits_equal": True,
                "libnetcdf": header["libnetcdf"]}
    finally: reader.close()


def nonnested_witness(points, tets, source, max_faces=5000):
    """A scalar coarse P1 hat violating fine-cell affinity, when found."""
    checked = 0; domain = source["domain"]
    for key, rows in sorted(incidence(tets).items()):
        if len(rows) != 2: continue
        checked += 1
        if checked > max_faces: break
        a, b, c = [points[v] for v in key]; center = mul(add(add(a, b), c), 1/3)
        try: cell, weights = domain.locate(center)
        except ValueError: continue
        if min(weights) <= 1.e-7: continue
        p0 = next(v for v in tets[rows[0][0]] if v not in key); p1 = next(v for v in tets[rows[1][0]] if v not in key)
        n = cross(sub(b, a), sub(c, a)); n = mul(n, 1/norm(n))
        if dot(n, sub(points[p0], center)) < 0: n = mul(n, -1)
        for fraction in (1.e-4, 1.e-5, 1.e-6):
            delta = domain.scale*fraction; left, right = add(center, mul(n, delta)), add(center, mul(n, -delta))
            fine_tet = [source["points"][v] for v in source["tets"][cell]]
            wl, wr = barycentric(left, fine_tet), barycentric(right, fine_tet)
            cl = barycentric(left, [points[v] for v in tets[rows[0][0]]]); cr = barycentric(right, [points[v] for v in tets[rows[1][0]]])
            if min(wl+wr+cl+cr) <= 1.e-10: continue
            value = cl[tets[rows[0][0]].index(p0)]
            if value <= 1.e-10: continue
            return {"found": True, "scope": "scalar unconstrained P1 coarse basis not affine on one fine tetrahedron; not a PDE/transfer gate",
                    "coarse_face": key, "coarse_cells": [r[0] for r in rows], "coarse_hat_vertex": p0,
                    "fine_cell": cell, "center": center, "left": left, "right": right,
                    "hat_values_left_center_right": [value, 0., 0.], "midpoint_affinity_defect": value/2,
                    "fine_barycentric_left": wl, "fine_barycentric_right": wr, "faces_examined": checked}
    return {"found": False, "scope": "bounded search did not establish scalar P1 nonnestedness", "faces_examined": min(checked, max_faces)}
