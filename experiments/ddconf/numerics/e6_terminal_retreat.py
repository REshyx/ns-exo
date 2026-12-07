"""Y65 K64 P: fixed-quarter quotas, three declared terminal retreat factors.

The old quarter-radius sampler remains untouched.  This module redistributes
each branch's existing number of points, including its endpoint, by arc length.
It does not sample a new volume control or prescribe TetGen edges.
"""
import bisect
import math


FACTORS = (.25, .50, 1.00)
QUOTAS = (22, 22, 19)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def norm(a, b):
    difference = tuple(x-y for x, y in zip(a, b))
    return math.sqrt(sum(x*x for x in difference))


def graph_points(text):
    lines = text.splitlines()
    n, m, ends = map(int, lines[0].split())
    require(4 <= n <= 10000 and m == n-1 and ends == 3, 'Three-arm tree required')
    values = [tuple(map(float, line.split())) for line in lines[1:n+1]]
    require(len(values) == n and all(len(p) == 4 and all(map(math.isfinite, p))
                                   and p[3] > 0 for p in values), 'Graph XYZ/radius invalid')
    edges = set()
    for line in lines[n+1:n+1+m]:
        a, b = map(int, line.split())
        require(0 <= a < n and 0 <= b < n and a != b, 'Graph edge invalid')
        key = tuple(sorted((a, b)))
        require(key not in edges, 'Repeated graph edge')
        edges.add(key)
    require(len(edges) == m, 'Incomplete graph edges')
    return values, edges


def redistribute(graph, quarter_recipe, quarter_points, factor):
    """Return 64 points and evidence; no domain predicate is approximated here."""
    require(type(factor) in (int, float) and factor in FACTORS, 'Undeclared retreat factor')
    values, edges = graph_points(graph)
    branches = quarter_recipe['branches']
    require(len(branches) == 3 and tuple(p['allocated_points'] for p in branches) == QUOTAS,
            'Must preserve the actual .25 Y65 K64 quotas 22/22/19')
    require(len(quarter_points) == 64 and all(len(p) == 3 and all(map(math.isfinite, p))
                                            for p in quarter_points), 'Quarter point table invalid')
    junctions = {p['ids'][0] for p in branches}
    require(len(junctions) == 1, 'Branches disagree on junction')
    junction = next(iter(junctions))
    require(tuple(quarter_points[0]) == values[junction][:3], 'Quarter junction differs')
    baseline, result, records, used_edges = [values[junction][:3]], [values[junction][:3]], [], set()
    offset = 1
    for branch, count in zip(branches, QUOTAS):
        ids, lengths = branch['ids'], branch['lengths']
        require(len(ids) == len(lengths) >= 2 and len(set(ids)) == len(ids) and
                all(type(i) is int and 0 <= i < len(values) for i in ids), 'Invalid branch path')
        actual = [0.]
        for a, b in zip(ids, ids[1:]):
            edge = tuple(sorted((a, b)))
            require(edge in edges and edge not in used_edges, 'Branch edge missing/repeated')
            used_edges.add(edge)
            step = norm(values[a][:3], values[b][:3])
            require(step > 0, 'Zero graph segment')
            actual.append(actual[-1]+step)
        require(actual == lengths, 'Quarter arc lengths differ from the original graph')
        radius = values[ids[-1]][3]
        require(branch['retreat_cm'] == .25*radius and
                branch['length'] == lengths[-1]-.25*radius, 'Quarter radius/retreat identity differs')
        new_length = lengths[-1]-factor*radius
        require(lengths[-1] > 2*factor*radius and new_length > 0, 'Unsupported short branch')
        def sample(length):
            out = []
            for j in range(1, count+1):
                arc = length*j/count
                k = min(len(ids)-2, bisect.bisect_right(lengths, arc)-1)
                require(k >= 0 and lengths[k+1] > lengths[k], 'Bad arc interval')
                a, b = [values[ids[i]][:3] for i in (k, k+1)]
                t = (arc-lengths[k])/(lengths[k+1]-lengths[k])
                out.append(tuple(a[d]+(b[d]-a[d])*t for d in range(3)))
            return out
        old, new = sample(branch['length']), sample(new_length)
        baseline.extend(old); result.extend(new)
        records.append(dict(terminal_graph_id=ids[-1], terminal_radius_cm=radius,
            allocated_points=count, old_retreat_cm=branch['retreat_cm'], retreat_cm=factor*radius,
            terminal_point_index=offset+count-1, endpoint_xyz_cm=new[-1],
            full_graph_arc_cm=lengths[-1], retained_arc_cm=new_length))
        offset += count
    require(used_edges == edges, 'Branches do not cover the complete original graph')
    require(baseline == [tuple(p) for p in quarter_points], 'Original .25 point bytes/ordering not reproduced')
    require(len(result) == 64 and len(set(result)) == 64, 'Changed point count/collision')
    if factor == .25:
        # Use the actual original values, after checking the generating formula.
        result = [tuple(p) for p in quarter_points]
    return result, dict(kind='ns_exo_e6_terminal_retreat_recipe', factor=factor,
        baseline_factor=.25, budget=64, fixed_quotas=list(QUOTAS), branches=records,
        changed_points=sum(a != tuple(b) for a, b in zip(result, quarter_points)),
        policy='same ordered PLC and graph; baseline branch quotas; uniform arc redistribution; P only; no prescribed edges')


def column_support(keys, lengths, columns, values, points, surface_count):
    """Count actual nonzero transfer coefficients by prescribed point/component.

    Physical-key rounding follows the existing keyed_dofs reader (12 decimals).
    Empty interior columns are observations, never a domain-containment test.
    """
    require(type(surface_count) is int and len(points)-surface_count == 64, 'Fixed interior budget required')
    positions = {tuple(round(float(v), 12) for v in p): i for i, p in enumerate(points)}
    require(len(positions) == len(points), 'Rounded point coordinates collide')
    require(all(type(n) is int and n >= 0 for n in lengths) and sum(lengths) == len(columns) == len(values), 'CSR lengths differ')
    require(all(type(c) is int and 0 <= c < len(keys) for c in columns) and
            all(math.isfinite(v) for v in values), 'CSR columns/values invalid')
    counts, absolute, squared = [0]*len(keys), [[] for _ in keys], [[] for _ in keys]
    start = 0
    for size in lengths:
        row = columns[start:start+size]
        require(len(set(row)) == len(row), 'Duplicate stored CSR column')
        start += size
    for c, v in zip(columns, values):
        if v != 0:
            counts[c] += 1; absolute[c].append(abs(v)); squared[c].append(v*v)
    seen, result = set(), [dict(ordered_point_index=i, xyz_cm=list(p),
        source='PLC' if i < surface_count else 'interior', components={}) for i, p in enumerate(points)]
    for c, key in enumerate(keys):
        require(len(key) == 4 and type(key[0]) is int and key[0] in (0, 1, 2, 3), 'Physical component key invalid')
        xyz = tuple(round(float(v), 12) for v in key[1:])
        require(xyz in positions, 'Coarse DOF missing from prescribed point table')
        point, component = positions[xyz], key[0]
        require((point, component) not in seen, 'Duplicate physical coarse DOF')
        seen.add((point, component))
        result[point]['components'][str(component)] = dict(column=c, nonzero_rows=counts[c],
            coefficient_l1=math.fsum(absolute[c]), coefficient_l2=math.sqrt(math.fsum(squared[c])))
    for row in result[surface_count:]:
        require(set(row['components']) == {'0', '1', '2', '3'}, 'An interior point lacks an actual free component')
    return dict(kind='ns_exo_e6_terminal_retreat_column_support', rows=result,
        actual_coarse_dofs=len(keys), actual_fine_dofs=len(lengths),
        empty_columns=sum(n == 0 for n in counts),
        fully_empty_interior_points=[r['ordered_point_index']-surface_count for r in result[surface_count:]
            if all(c['nonzero_rows'] == 0 for c in r['components'].values())],
        scope='actual nonzero coefficients of captured constrained PETSc interpolation; no PDE/containment/performance proof')
