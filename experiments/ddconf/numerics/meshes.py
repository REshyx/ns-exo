"""Stdlib TET4 fixtures, TetGen audit and Exodus writer for new E0-E2 runs."""
import ctypes
import hashlib
import itertools
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools'))
from exodus_netcdf import load_netcdf, nc_check

FACES = ((0, 1, 3), (1, 2, 3), (0, 3, 2), (0, 2, 1))


def determinant(a, b, c):
    return (a[0]*(b[1]*c[2]-b[2]*c[1]) - a[1]*(b[0]*c[2]-b[2]*c[0])
            + a[2]*(b[0]*c[1]-b[1]*c[0]))


def delta(a, b):
    return [a[d]-b[d] for d in range(3)]


def orient(points, tets):
    result = []
    for tet in tets:
        tet = list(tet)
        p = [points[i] for i in tet]
        det = determinant(*[delta(q, p[0]) for q in p[1:]])
        if abs(det) <= 1.e-14:
            raise ValueError('degenerate tetrahedron')
        if det < 0:
            tet[0], tet[1] = tet[1], tet[0]
        result.append(tet)
    return result


def structured_box(n):
    """Six Freudenthal tetrahedra per Cartesian cell, with exact unit boundary."""
    points = [[i/n, j/n, k/n] for i in range(n+1) for j in range(n+1) for k in range(n+1)]
    def idx(q):
        i, j, k = q
        return (i*(n+1)+j)*(n+1)+k
    tets = []
    for i, j, k in itertools.product(range(n), repeat=3):
        for permutation in itertools.permutations(range(3)):
            q = [i, j, k]
            vertices = [idx(q)]
            for axis in permutation:
                q = q[:]
                q[axis] += 1
                vertices.append(idx(q))
            tets.append(vertices)
    return points, orient(points, tets)


def boundary(points, tets):
    faces = {}
    for cell, tet in enumerate(tets, 1):
        for side, pattern in enumerate(FACES, 1):
            vertices = [tet[j] for j in pattern]
            key = tuple(sorted(vertices))
            faces.setdefault(key, []).append((cell, side, vertices))
    groups = {'inlet1': [], 'wall': [], 'outlet1': []}
    for owners in faces.values():
        if len(owners) != 1:
            if len(owners) != 2:
                raise ValueError('nonmanifold mesh')
            continue
        cell, side, vertices = owners[0]
        xyz = [points[v] for v in vertices]
        if all(abs(p[0]) < 1.e-12 for p in xyz):
            group = 'inlet1'
        elif all(abs(p[0]-1) < 1.e-12 for p in xyz):
            group = 'outlet1'
        elif any(all(abs(p[d]-value) < 1.e-12 for p in xyz) for d in (1, 2) for value in (0, 1)):
            group = 'wall'
        else:
            raise ValueError('unexpected external face inside unit box')
        groups[group].append((cell, side, vertices))
    if not all(groups.values()):
        raise ValueError('missing boundary')
    return groups


def quality(points, tets, required_edges=()):
    edges = set()
    volumes, mean_ratios = [], []
    for tet in tets:
        p = [points[i] for i in tet]
        det = determinant(*[delta(q, p[0]) for q in p[1:]])
        volume = det/6
        if volume <= 0:
            raise ValueError('inverted tetrahedron')
        edge2 = 0
        for a, b in itertools.combinations(tet, 2):
            edges.add(tuple(sorted((a, b))))
            edge2 += sum((points[a][d]-points[b][d])**2 for d in range(3))
        volumes.append(volume)
        mean_ratios.append(12*(3*volume)**(2/3)/edge2)
    groups = boundary(points, tets)
    constrained = set(v for group in ('inlet1', 'wall') for _, _, face in groups[group] for v in face)
    retained = sum(tuple(sorted(edge)) in edges for edge in required_edges)
    return {'nodes': len(points), 'tetrahedra': len(tets), 'volume': sum(volumes),
            'minimum_volume': min(volumes), 'minimum_mean_ratio': min(mean_ratios),
            'mean_mean_ratio': sum(mean_ratios)/len(mean_ratios),
            'p1_unconstrained_dofs': 4*len(points)-3*len(constrained),
            'boundary_faces': {name: len(value) for name, value in groups.items()},
            'required_edges': len(required_edges), 'retained_edges': retained,
            'point_sha256': hashlib.sha256(json.dumps(points, separators=(',', ':')).encode()).hexdigest()}


def tetgen_input(path, n=3, centerline=False, constrained=False):
    points, tets = structured_box(n)
    groups = boundary(points, tets)
    facets = [(v, {'inlet1': 11, 'wall': 21, 'outlet1': 101}[name])
              for name, rows in groups.items() for _, _, v in rows]
    # Move only ordinary interior points; all surface triangles remain identical.
    for p in points:
        if all(0 < x < 1 for x in p):
            p[1] += 0.025*math.sin(7*p[0]+3*p[2])
            p[2] += 0.02*math.cos(5*p[1]+p[0])
    edges = []
    if centerline:
        ids = []
        for i in range(1, 6):
            ids.append(len(points))
            points.append([i/6, 0.5+0.09*math.sin(math.pi*i/6), 0.5+0.04*math.sin(2*math.pi*i/6)])
        edges = list(zip(ids[:-1], ids[1:]))
    enabled = edges if constrained else []
    rows = [f'{len(points)} {len(facets)} {len(enabled)}']
    rows += [' '.join(format(x, '.17g') for x in p) for p in points]
    rows += [' '.join(map(str, [*face, marker])) for face, marker in facets]
    rows += [' '.join(map(str, edge)) for edge in enabled]
    path.write_text('\n'.join(rows)+'\n')
    return points, edges


def edge_recovery_input(path, constrained=False):
    """A five-point interior bipyramid: the long axial edge is non-Delaunay.

    The equatorial radius .1 is smaller than the apex half-distance .2, so
    unconstrained empty-sphere tetrahedra use the equatorial triangular face.
    Recovering the axial segment requires changing tetrahedral connectivity.
    No other input point lies on that segment.
    """
    points, tets = structured_box(1)
    groups = boundary(points, tets)
    points += [[.5,.5,.3], [.5,.5,.7], [.6,.5,.5],
               [.45,.5+math.sqrt(3)*.05,.5], [.45,.5-math.sqrt(3)*.05,.5]]
    facets = [(v, {'inlet1':11,'wall':21,'outlet1':101}[name])
              for name, rows in groups.items() for _,_,v in rows]
    rows = [f'{len(points)} {len(facets)} {1 if constrained else 0}']
    rows += [' '.join(format(x,'.17g') for x in p) for p in points]
    rows += [' '.join(map(str,[*face,marker])) for face,marker in facets]
    if constrained: rows.append('8 9')
    path.write_text('\n'.join(rows)+'\n')
    return points, [(8,9)]


def audit_plc_surface(path, mesh):
    """Check prescribed facets and markers against the actual TetGen output."""
    rows = Path(path).read_text().splitlines()
    count, facets, _ = map(int, rows[0].split())
    prescribed = [list(map(float, row.split())) for row in rows[1:count+1]]
    def key(points, face):
        return (tuple(sorted(tuple(round(v, 13) for v in points[i]) for i in face[:3])), int(face[3]))
    expected = {key(prescribed, list(map(int, row.split()))) for row in rows[count+1:count+facets+1]}
    observed = [key(mesh['points'], face) for face in mesh['boundary_faces']]
    return {'input_facets': facets, 'output_facets': len(observed),
            'retained_facets_and_markers': len(expected.intersection(observed)),
            'output_markers': sorted({face[3] for face in mesh['boundary_faces']}),
            'passed': len(expected) == facets and len(observed) == len(set(observed)) == facets and set(observed) == expected}


def write_exodus(path, points, tets):
    """Use libnetcdf directly, without NumPy or the Python netCDF4 package."""
    lib = load_netcdf()
    ncid = ctypes.c_int()
    nc_check(lib, lib.nc_create(str(path).encode(), 512, ctypes.byref(ncid)), 'nc_create')
    dims, variables = {}, {}
    def dim(name, size):
        value = ctypes.c_int()
        nc_check(lib, lib.nc_def_dim(ncid, name.encode(), ctypes.c_size_t(size), ctypes.byref(value)), name)
        dims[name] = value.value
    def var(name, kind, names):
        value = ctypes.c_int()
        ids = (ctypes.c_int*len(names))(*[dims[n] for n in names])
        nc_check(lib, lib.nc_def_var(ncid, name.encode(), kind, len(names), ids, ctypes.byref(value)), name)
        variables[name] = value.value
        return value.value
    def attr(varid, name, value):
        text = value.encode()
        nc_check(lib, lib.nc_put_att_text(ncid, varid, name.encode(), len(text), text), name)
    def put(name, values, kind):
        ctype = ctypes.c_double if kind == 6 else ctypes.c_int
        data = (ctype*len(values))(*values)
        method = lib.nc_put_var_double if kind == 6 else lib.nc_put_var_int
        nc_check(lib, method(ncid, variables[name], data), name)
    groups = boundary(points, tets)
    try:
        for name, size in {'time_step': 0, 'len_string': 33, 'len_line': 81, 'len_name': 33,
                           'four': 4, 'num_dim': 3, 'num_nodes': len(points), 'num_elem': len(tets),
                           'num_el_blk': 1, 'num_el_in_blk1': len(tets), 'num_nod_per_el1': 4,
                           'num_side_sets': 3, 'num_nod_var': 3}.items():
            dim(name, size)
        attr(-1, 'title', 'DDCONF controlled unit-box manufactured flow')
        for name, value in [('api_version', 8.0), ('version', 8.0)]:
            number = ctypes.c_float(value)
            nc_check(lib, lib.nc_put_att_float(ncid, -1, name.encode(), 5, 1, ctypes.byref(number)), name)
        for name, value in [('floating_point_word_size', 8), ('file_size', 1)]:
            number = ctypes.c_int(value)
            nc_check(lib, lib.nc_put_att_int(ncid, -1, name.encode(), 4, 1, ctypes.byref(number)), name)
        var('time_whole', 6, ['time_step'])
        for i, axis in enumerate('xyz', 1):
            var('coord'+axis, 6, ['num_nodes'])
            var('vals_nod_var'+str(i), 6, ['time_step', 'num_nodes'])
        var('name_nod_var', 2, ['num_nod_var', 'len_string'])
        var('eb_status', 4, ['num_el_blk'])
        attr(var('eb_prop1', 4, ['num_el_blk']), 'name', 'ID')
        attr(var('connect1', 4, ['num_el_in_blk1', 'num_nod_per_el1']), 'elem_type', 'TET4')
        var('ss_status', 4, ['num_side_sets'])
        attr(var('ss_prop1', 4, ['num_side_sets']), 'name', 'ID')
        var('ss_names', 2, ['num_side_sets', 'len_name'])
        for i, rows in enumerate(groups.values(), 1):
            name = 'num_side_ss'+str(i)
            dim(name, len(rows))
            var('elem_ss'+str(i), 4, [name])
            var('side_ss'+str(i), 4, [name])
        nc_check(lib, lib.nc_enddef(ncid), 'nc_enddef')
        for d, axis in enumerate('xyz'):
            put('coord'+axis, [p[d] for p in points], 6)
            field = [p[1]*(1-p[1])*p[2]*(1-p[2]) if d == 0 and abs(p[0]) < 1.e-12 else 0.0 for p in points]
            starts = (ctypes.c_size_t*2)(0, 0)
            counts = (ctypes.c_size_t*2)(1, len(points))
            values = (ctypes.c_double*len(field))(*field)
            nc_check(lib, lib.nc_put_vara_double(ncid, variables['vals_nod_var'+str(d+1)], starts, counts, values), 'nodal field')
        start, count, time = (ctypes.c_size_t*1)(0), (ctypes.c_size_t*1)(1), (ctypes.c_double*1)(0)
        nc_check(lib, lib.nc_put_vara_double(ncid, variables['time_whole'], start, count, time), 'time')
        names = b''.join(('Normal_'+a).encode().ljust(33, b'\0') for a in 'xyz')
        nc_check(lib, lib.nc_put_var_text(ncid, variables['name_nod_var'], names), 'field names')
        put('eb_status', [1], 4)
        put('eb_prop1', [1], 4)
        put('connect1', [v+1 for tet in tets for v in tet], 4)
        put('ss_status', [1, 1, 1], 4)
        put('ss_prop1', [11, 21, 101], 4)
        nc_check(lib, lib.nc_put_var_text(ncid, variables['ss_names'], b''.join(name.encode().ljust(33, b'\0') for name in groups)), 'side names')
        for i, rows in enumerate(groups.values(), 1):
            put('elem_ss'+str(i), [r[0] for r in rows], 4)
            put('side_ss'+str(i), [r[1] for r in rows], 4)
    finally:
        nc_check(lib, lib.nc_close(ncid), 'nc_close')


def write_boundary(directory):
    obj = {'version': 1, 'mesh_length_unit': 'cm',
           'fields': {'normal': ['Normal_x', 'Normal_y', 'Normal_z']},
           'inlets': [{'side_set': 'inlet1', 'id': 11, 'number': 1}],
           'walls': [{'side_set': 'wall', 'id': 21}],
           'outlet': {'model': 'traction', 'pressure': 0.0,
                      'side_sets':[{'side_set':'outlet1','id':101}]}}
    (directory/'boundary.json').write_text(json.dumps(obj, indent=2)+'\n')


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
