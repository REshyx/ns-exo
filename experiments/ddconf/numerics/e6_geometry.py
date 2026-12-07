"""Small, bounded TET4/PLC geometry for E6; no projection or solver code."""
from bisect import bisect_right
import itertools
import math

FACES = ((0, 1, 3), (1, 2, 3), (0, 3, 2), (0, 2, 1))


def require(value, message):
    if not value: raise ValueError(message)


def sub(a, b): return tuple(x-y for x, y in zip(a, b))
def add(a, b): return tuple(x+y for x, y in zip(a, b))
def mul(a, s): return tuple(x*s for x in a)
def dot(a, b): return sum(x*y for x, y in zip(a, b))
def cross(a, b): return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])
def norm(a): return math.sqrt(dot(a, a))
def det(a, b, c): return dot(a, cross(b, c))
def volume(p): return det(*(sub(q, p[0]) for q in p[1:]))/6


def barycentric(p, tet):
    a, b, c = (sub(q, tet[0]) for q in tet[1:]); q = sub(p, tet[0]); d = det(a, b, c)
    require(d != 0, "Degenerate tetrahedron in locator")
    r = (det(q, b, c)/d, det(a, q, c)/d, det(a, b, q)/d)
    return (1-sum(r), *r)


def point_segment(p, a, b):
    ab = sub(b, a); square = dot(ab, ab)
    require(square > 0, "Zero-length segment")
    t = max(0., min(1., dot(sub(p, a), ab)/square))
    return norm(sub(p, add(a, mul(ab, t))))


def segment_distance(a, b, c, d):
    """Minimum of two closed segments, including parallel/endpoint cases."""
    u, v, w = sub(b, a), sub(d, c), sub(a, c)
    aa, bb, cc, dd, ee = dot(u, u), dot(u, v), dot(v, v), dot(u, w), dot(v, w)
    require(aa > 0 and cc > 0, "Zero-length segment")
    denominator = aa*cc-bb*bb
    candidates = [point_segment(p, c, d) for p in (a, b)] + [point_segment(p, a, b) for p in (c, d)]
    if denominator > 1.e-15*aa*cc:
        s, t = (bb*ee-cc*dd)/denominator, (aa*ee-bb*dd)/denominator
        if 0 <= s <= 1 and 0 <= t <= 1: candidates.append(norm(sub(add(a, mul(u, s)), add(c, mul(v, t)))))
    return min(candidates)


def audit_segments(points, edges, margin):
    require(len({tuple(sorted(edge)) for edge in edges}) == len(edges), "Duplicate constraint segment")
    for a, b in edges:
        require(0 <= a < len(points) and 0 <= b < len(points) and a != b, "Invalid constraint segment")
        require(norm(sub(points[a], points[b])) > margin, "Short constraint segment")
        for i, point in enumerate(points):
            if i not in (a, b): require(point_segment(point, points[a], points[b]) > margin, "Unsplit point on/near constraint segment")
    for left, right in itertools.combinations(edges, 2):
        shared = set(left) & set(right)
        if not shared:
            require(segment_distance(*(points[v] for v in (*left, *right))) > margin, "Nonadjacent constraint segments cross/overlap/near-touch")
        else:
            joint = next(iter(shared)); a = next(v for v in left if v != joint); b = next(v for v in right if v != joint)
            require(point_segment(points[a], points[joint], points[b]) > margin and point_segment(points[b], points[joint], points[a]) > margin, "Adjacent constraint segments overlap")
    return {"segments": len(edges), "point_segment_tests": len(edges)*max(0, len(points)-2),
            "segment_pairs": len(edges)*(len(edges)-1)//2, "minimum_separation_cm": margin,
            "scope": "all prescribed point-segment and segment-pair tests at fixed tolerance; shared endpoints allowed"}


def point_triangle(p, a, b, c):
    ab, ac, ap = sub(b, a), sub(c, a), sub(p, a); d1, d2 = dot(ab, ap), dot(ac, ap)
    if d1 <= 0 and d2 <= 0: return norm(ap)
    bp = sub(p, b); d3, d4 = dot(ab, bp), dot(ac, bp)
    if d3 >= 0 and d4 <= d3: return norm(bp)
    vc = d1*d4-d3*d2
    if vc <= 0 and d1 >= 0 and d3 <= 0: return norm(sub(p, add(a, mul(ab, d1/(d1-d3)))))
    cp = sub(p, c); d5, d6 = dot(ab, cp), dot(ac, cp)
    if d6 >= 0 and d5 <= d6: return norm(cp)
    vb = d5*d2-d1*d6
    if vb <= 0 and d2 >= 0 and d6 <= 0: return norm(sub(p, add(a, mul(ac, d2/(d2-d6)))))
    va = d3*d6-d5*d4
    if va <= 0 and d4-d3 >= 0 and d5-d6 >= 0:
        return norm(sub(p, add(b, mul(sub(c, b), (d4-d3)/((d4-d3)+(d5-d6))))))
    n = cross(ab, ac); return abs(dot(ap, n))/norm(n)


def orient2(a, b, c): return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])


def segment_triangle_hits(p, q, tri, epsilon):
    """Closed intersections, including coplanar overlap endpoints."""
    a, b, c = tri; n = cross(sub(b, a), sub(c, a)); length = norm(n)
    require(length > 0, "Zero-area triangle")
    direction = sub(q, p); denominator = dot(n, direction); distance = dot(n, sub(p, a))
    axis = max(range(3), key=lambda i: abs(n[i])); dims = [i for i in range(3) if i != axis]
    project = lambda x: tuple(x[d] for d in dims)
    triangle = list(map(project, tri)); sign = orient2(*triangle)
    tol = epsilon * max(norm(sub(b, a)), norm(sub(c, a)), norm(sub(c, b)))
    def inside(x):
        values = [orient2(triangle[i], triangle[(i+1)%3], project(x)) for i in range(3)]
        return all(v >= -tol for v in values) if sign > 0 else all(v <= tol for v in values)
    if abs(denominator) > epsilon * length:
        t = -distance/denominator
        if -epsilon <= t <= 1+epsilon:
            x = add(p, mul(direction, max(0., min(1., t))))
            return [x] if inside(x) else []
        return []
    if abs(distance) > epsilon * length: return []
    found = [x for x in (p, q) if inside(x)]; pp, qq = project(p), project(q)
    u = sub(qq, pp)
    for i in range(3):
        aa, bb = triangle[i], triangle[(i+1)%3]; v = sub(bb, aa); w = sub(aa, pp)
        denominator2 = u[0]*v[1]-u[1]*v[0]
        if abs(denominator2) > tol:
            t = (w[0]*v[1]-w[1]*v[0])/denominator2; s = (w[0]*u[1]-w[1]*u[0])/denominator2
            if -epsilon <= t <= 1+epsilon and -epsilon <= s <= 1+epsilon:
                found.append(add(p, mul(direction, max(0., min(1., t)))))
        else:
            for vertex in (tri[i], tri[(i+1)%3]):
                if point_segment(vertex, p, q) <= epsilon: found.append(vertex)
    return found


def bounds(points): return (tuple(min(p[d] for p in points) for d in range(3)), tuple(max(p[d] for p in points) for d in range(3)))
def overlap(a, b, eps): return all(a[0][d] <= b[1][d]+eps and b[0][d] <= a[1][d]+eps for d in range(3))


def audit_surface(points, facets, epsilon):
    require(len(points) >= 4 and len(facets) >= 4, "Closed PLC needs at least four points/facets")
    keys, edges, adjacency = set(), {}, [set() for _ in facets]
    for i, (face, marker) in enumerate(facets):
        require(len(set(face)) == 3 and marker > 0 and all(0 <= v < len(points) for v in face), "Invalid facet/marker")
        key = tuple(sorted(face)); require(key not in keys, "Duplicate surface facet"); keys.add(key)
        a, b, c = [points[j] for j in face]
        require(norm(cross(sub(b, a), sub(c, a))) > epsilon**2, "Zero/near-zero surface area")
        for u, v in zip(face, face[1:]+face[:1]): edges.setdefault(tuple(sorted((u, v))), []).append((i, u, v))
    for rows in edges.values():
        require(len(rows) == 2 and rows[0][1:] == rows[1][1:][::-1], "Nonclosed/nonoriented surface edge")
        a, b = rows[0][0], rows[1][0]; adjacency[a].add(b); adjacency[b].add(a)
    visited, pending = set(), [0]
    while pending:
        cell = pending.pop()
        if cell in visited: continue
        visited.add(cell); pending.extend(adjacency[cell]-visited)
    require(len(visited) == len(facets), "Multiple boundary components unsupported by route-A pilot")
    boxes = [bounds([points[v] for v in f]) for f, _ in facets]; order = sorted(range(len(facets)), key=lambda i: boxes[i][0][0]); tests = 0
    for pos, i in enumerate(order):
        for j in order[pos+1:]:
            if boxes[j][0][0] > boxes[i][1][0]+epsilon: break
            if not overlap(boxes[i], boxes[j], epsilon): continue
            common = set(facets[i][0]) & set(facets[j][0]); allowed = [points[v] for v in common]
            def permitted(x):
                return (any(norm(sub(x, v)) <= 4*epsilon for v in allowed) or
                        len(allowed) == 2 and point_segment(x, *allowed) <= 4*epsilon)
            ti, tj = [[points[v] for v in facets[k][0]] for k in (i, j)]; tests += 1
            for one, other in ((ti, tj), (tj, ti)):
                for a, b in zip(one, one[1:]+one[:1]):
                    require(all(permitted(x) for x in segment_triangle_hits(a, b, other, epsilon)), "PLC self-intersection beyond shared feature")
    signed_volume = sum(dot(points[f[0]], cross(points[f[1]], points[f[2]]))/6 for f, _ in facets)
    require(signed_volume > 0, "PLC outward volume is not positive")
    return {"faces": len(facets), "surface_edges": len(edges), "surface_components": 1, "signed_volume": signed_volume,
            "intersection_candidate_pairs_checked": tests, "intersection_epsilon": epsilon,
            "intersection_scope": "exhaustive AABB-filtered triangle intersections at fixed geometric tolerance; no exact-arithmetic claim"}


class Domain:
    def __init__(self, points, tets, facets):
        self.points, self.tets, self.facets = points, tets, facets
        lo, hi = bounds(points); self.scale = norm(sub(hi, lo)); self.epsilon = self.scale*1.e-11; self.margin = self.scale*1.e-5
        self.triangles = [[points[i] for i in face] for face, _ in facets]
        self.boxes = [bounds([points[i] for i in tet]) for tet in tets]
        # Preserve the original TET4 order within each slab, including shared faces.
        self.slab_axis = max(range(3), key=lambda d: hi[d] - lo[d])
        axis = self.slab_axis
        slab_count = max(1, min(128, math.ceil(len(tets) ** (1 / 3)) * 2))
        self.slab_cuts = [lo[axis] + (hi[axis] - lo[axis]) * i / slab_count for i in range(1, slab_count)]
        self.slab_cells = [[] for _ in range(slab_count)]
        for cell, (lower, upper) in enumerate(self.boxes):
            first = bisect_right(self.slab_cuts, lower[axis] - self.epsilon)
            last = bisect_right(self.slab_cuts, upper[axis] + self.epsilon)
            for slab in range(first, last + 1):
                self.slab_cells[slab].append(cell)

    def distance(self, point): return min(point_triangle(point, *tri) for tri in self.triangles)

    def locate(self, point):
        slab = bisect_right(self.slab_cuts, point[self.slab_axis])
        for i in self.slab_cells[slab]:
            box = self.boxes[i]
            if not all(box[0][d]-self.epsilon <= point[d] <= box[1][d]+self.epsilon for d in range(3)): continue
            weights = barycentric(point, [self.points[v] for v in self.tets[i]])
            if min(weights) >= -1.e-12: return i, weights
        raise ValueError("Point is outside fine tetrahedra; no projection")

    def check_point(self, point):
        distance = self.distance(point); require(distance > self.margin, "Interior point too close to PLC")
        total = 0.
        for tri in self.triangles:
            a, b, c = [sub(v, point) for v in tri]; aa, bb, cc = map(norm, (a, b, c))
            total += 2*math.atan2(det(a, b, c), aa*bb*cc+dot(a, b)*cc+dot(b, c)*aa+dot(c, a)*bb)
        require(abs(abs(total)-4*math.pi) < 1.e-7, "Point not strictly inside PLC by solid angle")
        cell, weights = self.locate(point)
        return {"fine_cell": cell, "barycentric": weights, "surface_distance": distance, "solid_angle": total}

    def check_segment(self, p, q):
        require(norm(sub(p, q)) > self.margin, "Zero/short constrained segment")
        for tri in self.triangles:
            if overlap(bounds([p, q]), bounds(tri), self.epsilon):
                require(not segment_triangle_hits(p, q, tri, self.epsilon), "Constrained segment intersects PLC")
        witnesses = [self.check_point(add(p, mul(sub(q, p), t))) for t in (0., .25, .5, .75, 1.)]
        return {"surface_intersections": 0, "minimum_witness_surface_distance": min(x["surface_distance"] for x in witnesses)}


def quantiles(values):
    ordered = sorted(values)
    def at(f):
        pos = (len(ordered)-1)*f; i = int(pos)
        return ordered[i] + (ordered[min(i+1, len(ordered)-1)]-ordered[i])*(pos-i)
    return {"min": ordered[0], "p05": at(.05), "median": at(.5), "p95": at(.95), "max": ordered[-1]}


def mesh_quality(points, tets):
    rows = []; scale = norm(sub(*bounds(points)[::-1])); det_tol = 1.e-14*scale**3
    for cell, tet in enumerate(tets):
        p = [points[i] for i in tet]; determinant = 6*volume(p)
        require(determinant > det_tol, "Nonpositive/near-degenerate output TET4")
        lengths = [norm(sub(a, b)) for a, b in itertools.combinations(p, 2)]; v = determinant/6
        ratio = 12*(3*v)**(2/3)/sum(x*x for x in lengths)
        normals = [cross(sub(p[f[1]], p[f[0]]), sub(p[f[2]], p[f[0]])) for f in FACES]
        angles = [180-math.degrees(math.acos(max(-1., min(1., dot(a, b)/norm(a)/norm(b))))) for a, b in itertools.combinations(normals, 2)]
        a, b, c = [sub(q, p[0]) for q in p[1:]]
        center = mul(add(add(mul(cross(b, c), dot(a, a)/2), mul(cross(c, a), dot(b, b)/2)), mul(cross(a, b), dot(c, c)/2)), 1/determinant)
        rows.append({"cell": cell, "volume": v, "mean_ratio": ratio, "radius_edge": norm(center)/min(lengths),
                     "minimum_dihedral_degrees": min(angles), "maximum_dihedral_degrees": max(angles),
                     "minimum_edge": min(lengths), "minimum_height": 6*v/max(map(norm, normals)),
                     "centroid": tuple(sum(p[i][d] for i in range(4))/4 for d in range(3))})
    require(rows and all(math.isfinite(v) for r in rows for k, v in r.items() if isinstance(v, (int, float))), "Nonfinite quality")
    keys = ("volume", "mean_ratio", "radius_edge", "minimum_dihedral_degrees", "maximum_dihedral_degrees", "minimum_edge", "minimum_height")
    return {"tetrahedra": len(tets), "volume": sum(r["volume"] for r in rows), "distributions": {k: quantiles([r[k] for r in rows]) for k in keys},
            "sliver_counts": {"mean_ratio_below_0.01": sum(r["mean_ratio"] < .01 for r in rows), "minimum_dihedral_below_1_degree": sum(r["minimum_dihedral_degrees"] < 1 for r in rows)},
            "determinant_tolerance": det_tol, "rows": rows}
