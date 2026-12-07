"""Independent, small-case FE readback of one shared post-RAS coarse update.

Only pinned local snapshots, PETSc Vec maps and CDF1/2 TET4 geometry are read.
No PETSc, NumPy, netCDF library, MPI, solver or scheduler is invoked.
"""
import argparse
from collections import defaultdict
import csv
import hashlib
import itertools
import json
import math
from pathlib import Path
import re
import struct
import sys
import time

MAX_FILE = 64 * 1024**2
MAX_NODES = 50000
MAX_CELLS = 200000
MAX_DOFS = 25000
MAX_NNZ = 2000000
COORD_TOL = 1.e-11  # absolute, in the declared mesh coordinate unit
COMPONENT_TOL = 1.e-10
FACES = ((0,1,3), (1,2,3), (0,3,2), (0,2,1))
SHA = re.compile(r"[0-9a-f]{64}")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def finite(value):
    require(type(value) in (int, float) and math.isfinite(value), "Expected a finite real")
    return float(value)


def strict_json(raw):
    def pairs(items):
        out = {}
        for name, value in items:
            require(name not in out, "Duplicate JSON key: " + name)
            out[name] = value
        return out
    def number(token):
        value = float(token)
        require(math.isfinite(value), "Nonfinite JSON number")
        return value
    def constant(token):
        raise ValueError("Nonfinite JSON constant: " + token)
    return json.loads(raw, object_pairs_hook=pairs, parse_float=number, parse_constant=constant)


def fp(path):
    path = Path(path)
    raw = path.read_bytes()
    return dict(path=str(path), bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())


class Inputs:
    def __init__(self, seconds=180):
        require(type(seconds) is int and 30 <= seconds <= 600, "Readback budget must be 30..600 seconds")
        self.start, self.cpu = time.monotonic(), time.process_time()
        self.end = self.start + seconds
        self.observed, self.read_bytes = {}, 0

    def tick(self):
        require(time.monotonic() < self.end, "Offline readback deadline exceeded")

    def read(self, path, ref=None):
        self.tick()
        path = Path(path)
        require(path.is_file() and not path.is_symlink(), "Expected a regular pinned local input")
        before = path.stat()
        require(0 < before.st_size <= MAX_FILE, "Small input size bound exceeded")
        with path.open("rb") as stream:
            data = stream.read(before.st_size+1)
        after = path.stat()
        require(len(data) == before.st_size and
                (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns) ==
                (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns), "Input changed during bounded read")
        self.read_bytes += len(data)
        require(self.read_bytes <= 256*1024**2, "Aggregate small readback budget exceeded")
        actual = dict(path=str(path), bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        if ref is not None:
            require(isinstance(ref, dict) and type(ref.get("bytes")) is int and
                    SHA.fullmatch(str(ref.get("sha256", ""))) and
                    all(actual[k] == ref[k] for k in ("bytes","sha256")), "Input fingerprint differs: " + str(path))
        old = self.observed.setdefault(str(path), actual)
        require(old == actual, "Previously observed input changed")
        return data

    def pinned(self, ref):
        require(isinstance(ref, dict) and isinstance(ref.get("path"), str), "Complete input descriptor required")
        return self.read(ref["path"], ref)

    def after(self):
        for ref in list(self.observed.values()):
            self.read(ref["path"], ref)


class Binary:
    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, n):
        require(type(n) is int and n >= 0 and self.at+n <= len(self.data), "Truncated binary object")
        value = self.data[self.at:self.at+n]
        self.at += n
        return value

    def unpack(self, kind, n=1):
        size = struct.calcsize(">"+kind)
        require(0 <= n <= MAX_NNZ, "Binary item-count bound exceeded")
        return struct.unpack(">"+str(n)+kind, self.take(size*n))

    def vec(self):
        kind, size = self.unpack("i", 2)
        require(kind == 1211214 and 0 <= size <= MAX_DOFS, "Expected real-double/int32 PETSc Vec")
        values = self.unpack("d", size)
        require(all(math.isfinite(x) for x in values), "Nonfinite PETSc Vec")
        return values

    def matrix(self):
        kind, rows, columns, nnz = self.unpack("i", 4)
        require(kind == 1211216 and 0 < rows == columns <= MAX_DOFS and 0 <= nnz <= MAX_NNZ,
                "Expected small real-double/int32 square PETSc AIJ")
        counts = self.unpack("i", rows)
        require(all(n >= 0 for n in counts) and sum(counts) == nnz, "Invalid AIJ row lengths")
        indices, values = self.unpack("i", nnz), self.unpack("d", nnz)
        require(all(0 <= j < columns for j in indices) and all(math.isfinite(x) for x in values), "Invalid AIJ column or value")
        csr, offset = [], 0
        for count in counts:
            cols = indices[offset:offset+count]
            require(len(set(cols)) == count, "Repeated stored AIJ column")
            csr.append(tuple(zip(cols, values[offset:offset+count])))
            offset += count
        return csr

    def done(self):
        require(self.at == len(self.data), "Trailing bytes or unexpected extra binary object")


def snapshot(data):
    reader = Binary(data)
    layout = reader.take(17)
    require(re.fullmatch(rb"[0-9a-f]{16}\0", layout), "Expected the 17-byte fine-layout snapshot prefix")
    dt, physical_time, shift = reader.unpack("d", 3)
    outlets, = reader.unpack("i")
    require(all(math.isfinite(x) for x in (dt, physical_time, shift)) and dt > 0 and shift > 0
            and 0 <= outlets <= 256, "Invalid snapshot metadata")
    tangents = reader.unpack("d", outlets)
    require(all(math.isfinite(x) for x in tangents), "Nonfinite outlet tangents")
    matrix, rhs = reader.matrix(), reader.vec()
    require(len(matrix) == len(rhs), "J and b dimensions differ")
    reader.done()
    return dict(layout=layout[:-1].decode(), dt=dt, time=physical_time, shift=shift,
                outlet_count=outlets, tangents=tangents, matrix=matrix, rhs=rhs)


def shared_vectors(data, size):
    reader = Binary(data)
    vectors = [reader.vec() for _ in range(3)]
    reader.done()
    require(all(len(v) == size for v in vectors), "Shared ref/RAS/r sizes differ from J")
    return vectors


class ClassicExodus:
    """Minimal read-only CDF1/2 metadata and fixed-variable decoder."""
    SIZES = {1:1,2:1,3:2,4:4,5:4,6:8}
    FORMATS = {1:"b",3:"h",4:"i",5:"f",6:"d"}

    def __init__(self, data):
        self.reader, self.raw = Binary(data), data
        magic = self.reader.take(4)
        require(magic in (b"CDF\x01", b"CDF\x02"), "Only small classic CDF1/2 Exodus is supported")
        self.version = magic[-1]
        self.records = self.u32()
        require(self.records != 0xffffffff, "Streaming netCDF record count is unsupported")
        self.dimensions = {}
        for _ in range(self.list_count(10)):
            name, size = self.name(), self.u32()
            require(name not in self.dimensions, "Duplicate netCDF dimension")
            self.dimensions[name] = size
        self.dim_names = list(self.dimensions)
        self.attributes()
        self.variables = {}
        for _ in range(self.list_count(11)):
            name, rank = self.name(), self.u32()
            require(name not in self.variables and rank <= 8, "Duplicate or high-rank netCDF variable")
            dims = [self.u32() for _ in range(rank)]
            require(all(i < len(self.dim_names) for i in dims), "Invalid netCDF dimension index")
            attrs, kind, size = self.attributes(), self.u32(), self.u32()
            begin, = self.reader.unpack("I" if self.version == 1 else "Q")
            require(kind in self.SIZES and begin % 4 == 0, "Unknown netCDF type or unaligned offset")
            self.variables[name] = dict(dims=[self.dim_names[i] for i in dims], attrs=attrs, kind=kind, size=size, begin=begin)
        self.header_size = self.reader.at

    def u32(self):
        return self.reader.unpack("I")[0]

    def name(self):
        n = self.u32()
        require(n <= 256, "Oversized netCDF name")
        raw = self.reader.take(n)
        self.reader.take((-n) % 4)
        return raw.decode("utf-8")

    def list_count(self, tag):
        actual, count = self.u32(), self.u32()
        require((actual == 0 and count == 0) or actual == tag, "Invalid netCDF list tag")
        require(count <= 4096, "Oversized netCDF metadata list")
        return count

    def attributes(self):
        attrs = {}
        for _ in range(self.list_count(12)):
            name, kind, count = self.name(), self.u32(), self.u32()
            require(name not in attrs and kind in self.SIZES and count*self.SIZES[kind] <= 1024**2, "Invalid netCDF attribute")
            n = count*self.SIZES[kind]
            attrs[name] = (kind, self.reader.take(n))
            self.reader.take((-n) % 4)
        return attrs

    def values(self, name):
        require(name in self.variables, "Missing Exodus variable: " + name)
        var = self.variables[name]
        shape = [self.dimensions[d] for d in var["dims"]]
        require(all(n > 0 for n in shape), "Essential geometry cannot use an unlimited record dimension")
        count = math.prod(shape)
        length = count*self.SIZES[var["kind"]]
        require(self.header_size <= var["begin"] and var["begin"]+length <= len(self.raw)
                and length <= var["size"] < length+4 and length <= MAX_FILE,
                "Invalid fixed netCDF variable extent")
        raw = self.raw[var["begin"]:var["begin"]+length]
        if var["kind"] == 2:
            return shape, raw
        values = struct.unpack(">"+str(count)+self.FORMATS[var["kind"]], raw)
        require(all(math.isfinite(x) for x in values), "Nonfinite Exodus geometry")
        return shape, values

    def mesh(self, boundary):
        dims = self.dimensions
        n, cells = dims.get("num_nodes", 0), dims.get("num_elem", 0)
        require(dims.get("num_dim") == 3 and 0 < n <= MAX_NODES and 0 < cells <= MAX_CELLS, "Expected a small 3D Exodus mesh")
        if "coordx" in self.variables:
            axes = []
            for axis in "xyz":
                shape, values = self.values("coord"+axis)
                require(shape == [n] and self.variables["coord"+axis]["kind"] in (5,6), "Real coordinate variable shape/type differs")
                axes.append(values)
        else:
            shape, values = self.values("coord")
            require(shape == [3,n] and self.variables["coord"]["kind"] in (5,6), "Real compact coordinate shape/type differs")
            axes = [values[i*n:(i+1)*n] for i in range(3)]
        coords = list(zip(*axes))
        require(len(set(coords)) == n, "Duplicate raw mesh coordinates cannot be silently merged")
        connectivity = []
        for block in range(1, dims.get("num_el_blk", 0)+1):
            name = "connect"+str(block)
            shape, values = self.values(name)
            require(len(shape) == 2 and shape[1] == 4 and self.variables[name]["kind"] == 4, "Only int32 TET4 blocks are supported")
            attr = self.variables[name]["attrs"].get("elem_type")
            require(attr and attr[0] == 2 and attr[1].strip(b"\0 ").upper() in (b"TET4",b"TETRA",b"TETRA4"), "Exodus element type is not TET4")
            for i in range(shape[0]):
                tet = tuple(x-1 for x in values[4*i:4*i+4])
                require(len(set(tet)) == 4 and all(0 <= x < n for x in tet), "Invalid tetrahedron vertex IDs")
                connectivity.append(tet)
        require(len(connectivity) == cells and len({tuple(sorted(t)) for t in connectivity}) == cells, "Missing or duplicated TET4 cells")
        require(boundary.get("version") == 1 and boundary.get("outlet", {}).get("model") in ("rc","rcr","rcrl","traction"),
                "Pressure must be unconstrained under the declared boundary model")
        sides, names = self.values("ss_prop1")[1], self.values("ss_names")
        require(self.variables["ss_prop1"]["kind"] == 4 and self.variables["ss_names"]["kind"] == 2
                and len(names[0]) == 2 and names[0][0] == len(sides) and len(set(sides)) == len(sides), "Invalid side-set IDs/names")
        width = names[0][1]
        side_names = [names[1][i*width:(i+1)*width].split(b"\0",1)[0].decode().strip() for i in range(len(sides))]
        bindings = boundary.get("inlets", []) + boundary.get("walls", [])
        require(boundary.get("inlets") and boundary.get("walls") and len({r["id"] for r in bindings}) == len(bindings), "Ambiguous velocity boundary bindings")
        constrained = set()
        for binding in bindings:
            require(binding["id"] in sides, "Boundary face set is absent from fine Exodus")
            index = sides.index(binding["id"])+1
            require(side_names[index-1] == binding["side_set"], "Boundary side-set name differs")
            elems, faces = self.values("elem_ss"+str(index))[1], self.values("side_ss"+str(index))[1]
            require(len(elems) == len(faces) > 0 and self.variables["elem_ss"+str(index)]["kind"] == 4
                    and self.variables["side_ss"+str(index)]["kind"] == 4, "Missing/integer velocity boundary faces")
            for cell, face in zip(elems, faces):
                require(1 <= cell <= cells and 1 <= face <= 4, "Invalid side-set cell or face")
                constrained.update(connectivity[cell-1][j] for j in FACES[face-1])
        return coords, connectivity, constrained


def lumped_weights(coords, tets):
    pieces = [[] for _ in coords]
    volumes, reversed_cells = [], 0
    for tet in tets:
        a,b,c,d = (coords[i] for i in tet)
        u,v,w = ([p[j]-a[j] for j in range(3)] for p in (b,c,d))
        det = math.fsum(u[j]*(v[(j+1)%3]*w[(j+2)%3]-v[(j+2)%3]*w[(j+1)%3]) for j in range(3))
        require(math.isfinite(det) and det != 0, "Zero/nonfinite tetrahedron volume")
        volume = abs(det)/6
        reversed_cells += det < 0
        volumes.append(volume)
        for node in tet:
            pieces[node].append(volume/4)
    weights = [math.fsum(x) for x in pieces]
    require(all(math.isfinite(x) and x > 0 for x in weights), "Unreferenced vertex or nonpositive lumped mass")
    total = math.fsum(volumes)
    require(math.isclose(total,math.fsum(weights),rel_tol=8e-15), "Lumped volume does not partition tetrahedra")
    return weights, total, reversed_cells


def graph(data):
    lines = [line.partition("#")[0].split() for line in data.decode().splitlines()]
    lines = [line for line in lines if line]
    require(lines and len(lines[0]) == 3, "Invalid graph header")
    n, m, terminal = map(int, lines[0])
    require(1 < n <= MAX_NODES and 0 < m <= 20000 and terminal > 0 and len(lines) == 1+n+m+terminal, "Invalid graph count")
    points = []
    for row in lines[1:n+1]:
        require(len(row) == 4, "Expected graph x,y,z,radius")
        x,y,z,r = map(float, row)
        require(all(math.isfinite(a) for a in (x,y,z,r)) and r > 0, "Invalid graph coordinate or radius")
        points.append((x,y,z))
    segments = []
    for row in lines[1+n:1+n+m]:
        require(len(row) == 2, "Invalid graph segment columns")
        a,b = map(int,row)
        require(0 <= a < n and 0 <= b < n and a != b, "Invalid graph segment endpoint")
        delta = tuple(points[b][j]-points[a][j] for j in range(3))
        square = sum(x*x for x in delta)
        require(square > 0 and math.isfinite(square), "Zero/nonfinite graph segment")
        segments.append((points[a],delta,square,tuple(x/math.sqrt(square) for x in delta)))
    require(len({tuple(sorted(map(int,row))) for row in lines[1+n:1+n+m]}) == m, "Repeated graph segment")
    for row in lines[1+n+m:]:
        require(len(row) == 3 and 0 <= int(row[0]) < n and int(row[2]) in (0,1), "Invalid graph terminal")
    return segments


def nearest_segments(coords, segments, tick=lambda:None):
    require(len(coords)*len(segments) <= 20000000, "Exhaustive small-geometry work bound exceeded")
    assignments, near_ties = [], []
    for node,p in enumerate(coords):
        if node % 128 == 0:
            tick()
        distances = []
        for a,d,square,_ in segments:
            t = max(0.,min(1.,sum((p[j]-a[j])*d[j] for j in range(3))/square))
            distances.append(sum((p[j]-(a[j]+t*d[j]))**2 for j in range(3)))
        smallest = min(distances)
        require(math.isfinite(smallest), "Nonfinite nearest-segment distance")
        tied = [i for i,s in enumerate(distances) if abs(s-smallest) <= 1.e-18]
        winner = min(tied)
        if len(tied) > 1:
            near_ties.append(dict(node=node,segments=tied,minimum_squared_distance=smallest,
                                  squared_distance_spread=max(distances[i] for i in tied)-smallest))
        assignments.append(winner)
    return assignments, near_ties


def physical_map(coords, constrained, vectors):
    require(set(vectors) == {"x","y","z","component"} and len({len(x) for x in vectors.values()}) == 1, "Incomplete map Vecs")
    bins = defaultdict(list)
    for node,p in enumerate(coords):
        bins[tuple(math.floor(x/COORD_TOL) for x in p)].append(node)
    order, rows, maximum, tag_error = [], {}, 0., 0.
    for row,(x,y,z,component) in enumerate(zip(*(vectors[k] for k in ("x","y","z","component")))):
        p=(x,y,z);base=tuple(math.floor(v/COORD_TOL) for v in p)
        candidates=[]
        for shift in itertools.product((-1,0,1),repeat=3):
            for node in bins.get(tuple(base[j]+shift[j] for j in range(3)),()):
                distance=max(abs(p[j]-coords[node][j])for j in range(3))
                if distance<=COORD_TOL:candidates.append((node,distance))
        require(len(candidates)==1,"DOF coordinate has no unique original mesh vertex within the fixed tolerance")
        node,distance=candidates[0];tag=round(component)
        require(tag in (0,1,2,3) and abs(component-tag)<=COMPONENT_TOL,"Invalid projected component tag")
        require((node,tag)not in rows,"Duplicate physical DOF; no coordinate rounding/merging")
        rows[(node,tag)]=row;order.append((node,tag));maximum=max(maximum,distance);tag_error=max(tag_error,abs(component-tag))
    expected={(node,component)for node in range(len(coords))for component in ((3,)if node in constrained else(0,1,2,3))}
    require(rows.keys()==expected,"Free DOF map differs from P1 pressure/all-or-none wall/inlet velocity constraints")
    signature=hashlib.sha256(b''.join(struct.pack('>IB',*key)for key in order)).hexdigest()
    return order,rows,dict(ordered_node_component_sha256=signature,coordinate_match_abs_tolerance=COORD_TOL,
        max_coordinate_error=maximum,component_match_abs_tolerance=COMPONENT_TOL,max_component_error=tag_error,
        pressure_dofs=len(coords),free_velocity_vertices=len(coords)-len(constrained),constrained_velocity_vertices=len(constrained),
        missing_constrained_velocity_components=3*len(constrained))


def norm(values):
    values=list(values);scale=max(map(abs,values),default=0.)
    require(all(math.isfinite(x)for x in values),"Nonfinite norm input")
    value=scale*math.sqrt(math.fsum((x/scale)**2 for x in values))if scale else 0.
    require(math.isfinite(value),"Norm is outside finite binary64 range")
    return value


def residual(matrix,rhs,x):
    result,bounds=[],[]
    eps=math.ulp(1.)
    for b,row in zip(rhs,matrix):
        terms=[a*x[j]for j,a in row]
        value=b-math.fsum(terms)
        require(math.isfinite(value),"Nonfinite recomputed residual")
        result.append(value)
        bounds.append(8*eps*(len(row)+1)*(abs(b)+math.fsum(map(abs,terms))))
    return result,norm(bounds)


def ratio(after,before):
    value=after/before if before else None
    status="finite"if value is not None and math.isfinite(value)else"zero_denominator"if not before else"overflow"
    return dict(value=value if status=="finite"else None,status=status,numerator=after,denominator=before,
                zero_denominator=not bool(before),zero_case=("both_zero"if not after else"nonzero_after")if not before else None)


def modes(error,coords,weights,total,assignments,segments,rows):
    axial,transverse,source_transverse,total_velocity=[],[],[],[]
    pressure_by_segment=defaultdict(list)
    for node,weight in enumerate(weights):
        velocity=[error[rows[(node,c)]]if(node,c)in rows else 0. for c in range(3)]
        tangent=segments[assignments[node]][3]
        projection=sum(a*b for a,b in zip(velocity,tangent))
        square=sum(x*x for x in velocity)
        axial.append(weight*projection*projection)
        transverse.append(weight*math.fsum((velocity[j]-projection*tangent[j])**2 for j in range(3)))
        source_transverse.append(weight*max(0.,square-projection*projection))
        total_velocity.append(weight*square)
        pressure_by_segment[assignments[node]].append((node,weight,error[rows[(node,3)]]))
    mean_parts,fluctuation_parts,pressure_parts=[],[],[]
    segment_rows=[]
    for segment in range(len(segments)):
        samples=pressure_by_segment[segment]
        volume=math.fsum(w for _,w,_ in samples)
        if not volume:
            segment_rows.append(dict(segment=segment,nodes=0,volume=0.,pressure_mean=None,pressure_fluctuation_RMS=None))
            continue
        mean=math.fsum(w*p for _,w,p in samples)/volume
        fluctuation=math.fsum(w*(p-mean)**2 for _,w,p in samples)
        square=math.fsum(w*p*p for _,w,p in samples)
        mean_parts.append(volume*mean*mean);fluctuation_parts.append(fluctuation);pressure_parts.append(square)
        segment_rows.append(dict(segment=segment,nodes=len(samples),volume=volume,pressure_mean=mean,
                                 pressure_fluctuation_RMS=math.sqrt(fluctuation/volume)))
    sums=[math.fsum(v)/total for v in(axial,transverse,source_transverse,total_velocity,mean_parts,fluctuation_parts,pressure_parts)]
    require(all(math.isfinite(x) and x>=0 for x in sums),"Nonfinite lumped mode measure")
    keys=("axial","transverse","source_formula_transverse","velocity_total","pressure_segment_mean","pressure_within_segment","pressure_total")
    out={key:math.sqrt(value)for key,value in zip(keys,sums)}
    defect=sums[6]-sums[4]-sums[5]
    require(abs(defect)<=128*math.ulp(1.)*max(sums[6],sums[4]+sums[5],1.e-300),"Pressure mean/fluctuation energy partition differs")
    out.update(pressure_energy_partition_defect=defect,segments=segment_rows)
    return out


def records(text,prefix):
    output=[]
    for line in text.splitlines():
        if line.startswith(prefix+" "):
            row={}
            for token in line[len(prefix)+1:].split():
                require("="in token,"Malformed BENCH record")
                key,value=token.split("=",1)
                require(key not in row,"Repeated BENCH column")
                row[key]=value
            output.append(row)
    return output


def check_log(text,expected,size,kind):
    meshes=records(text,"BENCH mesh")
    require(len(meshes)==1 and meshes[0]["fine_layout"]==expected["layout"]and int(meshes[0]["fine_dofs"])==size,
            "Producer log layout or global row count differs")
    rows=[r for r in records(text,"BENCH snapshot_"+kind)if int(r["step"])==expected["step"]]
    require(len(rows)==1 and float(rows[0]["t"])==expected["time"]and float(rows[0]["shift"])==expected["shift"],
            "Snapshot physical time, shift or step differs from source log")
    return meshes[0]


def analyse(config,inputs,map_writer):
    require(config["schema_version"]==1 and config["kind"]=="ns_exo_coarse_correction_readback_inputs","Unknown input schema")
    require(config["input_scope"]in("development_single_snapshot","archived_replay"),"Explicit source scope is required")
    expected=config["expected"]
    require(type(expected["step"])is int and expected["step"]>=0 and re.fullmatch(r"[0-9a-f]{16}",expected["layout"]),"Invalid declared step/layout")
    files=config["files"]
    require(set(files)=={"mesh","boundary","graph","snapshot","shared","capture_log"},"Incomplete shared artifact roles")
    raw={name:inputs.pinned(ref)for name,ref in files.items()}
    state=snapshot(raw["snapshot"])
    require(all(state[key]==expected[key]for key in("layout","dt","time","shift")),"Pinned snapshot metadata/layout differs from declared replay")
    size=len(state["rhs"])
    reference,ras,stored=shared_vectors(raw["shared"],size)
    boundary=strict_json(raw["boundary"])
    require(isinstance(boundary.get("mesh_length_unit"),str)and boundary["mesh_length_unit"]==config["coordinate_unit"],"Coordinate unit differs from boundary input")
    coords,tets,constrained=ClassicExodus(raw["mesh"]).mesh(boundary)
    weights,volume,reversed_cells=lumped_weights(coords,tets)
    source_mesh=check_log(raw["capture_log"].decode(),expected,size,"write")
    require(int(source_mesh["fine_cells"])==len(tets),"Snapshot and pinned fine mesh cell counts differ")
    segments=graph(raw["graph"])
    assignments,ties=nearest_segments(coords,segments,inputs.tick)
    bnorm=norm(state["rhs"])
    reference_r,reference_roundoff=residual(state["matrix"],state["rhs"],reference)
    ras_r,ras_roundoff=residual(state["matrix"],state["rhs"],ras)
    reference_norm,before_norm=norm(reference_r),norm(ras_r)
    mismatch=norm(a-b for a,b in zip(stored,ras_r))
    allowance=1.e-10*max(bnorm,before_norm,norm(stored))+ras_roundoff
    require(mismatch<=allowance,"Stored post-RAS residual does not match b-J*RAS")
    relative=reference_norm/bnorm if bnorm else None
    require((relative if bnorm else reference_norm)<=1.e-8,"Shared reference residual exceeds diagnostic accuracy")
    corrections=config["corrections"]
    require(isinstance(corrections,list)and corrections and len({x["method"]for x in corrections})==len(corrections),"Missing or repeated correction method")
    output,common_map=[],None
    for method in corrections:
        inputs.tick()
        require(method["method"]in("centerline","hand"),"Unknown correction reader")
        require(set(method["files"])=={"solution","x","y","z","component","solver_log"},"Expected five Vecs and the original solver log")
        products={name:inputs.pinned(ref)for name,ref in method["files"].items()}
        vectors={}
        for name in("solution","x","y","z","component"):
            r=Binary(products[name]);vectors[name]=r.vec();r.done()
            require(len(vectors[name])==size,"Correction/map Vec has another global size")
        order,rows,mapping=physical_map(coords,constrained,{k:vectors[k]for k in("x","y","z","component")})
        if common_map is None:common_map=order
        require(order==common_map,"Correction readers use different row-to-physical-DOF order")
        log=products["solver_log"].decode()
        check_log(log,expected,size,"read")
        before=[a-b for a,b in zip(reference,ras)]
        after=[e-c for e,c in zip(before,vectors["solution"])]
        pre=modes(before,coords,weights,volume,assignments,segments,rows)
        post=modes(after,coords,weights,volume,assignments,segments,rows)
        corrected=[a+c for a,c in zip(ras,vectors["solution"])]
        after_r,after_roundoff=residual(state["matrix"],state["rhs"],corrected)
        after_norm=norm(after_r)
        native_after,native_after_roundoff=residual(state["matrix"],stored,vectors["solution"])
        native_after_norm=norm(native_after)
        printed=[r for r in records(log,"BENCH coarse_error")if int(r["step"])==expected["step"]]
        require(len(printed)==1,"Missing or repeated actual coarse-error record")
        record=printed[0]
        comparisons=[]
        values={"reference_rel":relative if bnorm else reference_norm,"residual_before":norm(stored),"residual_after":native_after_norm}
        for window,data in(("before",pre),("after",post)):
            values.update({"axial_"+window:data["axial"],"transverse_"+window:data["source_formula_transverse"],
                           "pressure_"+window:data["pressure_segment_mean"]})
        for name,value in values.items():
            given=float(record[name]);require(math.isfinite(given)and given>=0,"Invalid printed diagnostic metric")
            roundoff=reference_roundoff/(bnorm if bnorm else 1.)if name=="reference_rel"else ras_roundoff if name=="residual_before"else native_after_roundoff if name=="residual_after"else 0.
            tolerance=8e-12*max(abs(given),abs(value))+roundoff+1e-14
            require(abs(given-value)<=tolerance,"Independent readback differs from BENCH coarse_error: "+name)
            comparisons.append(dict(metric=name,printed=given,recomputed=value,absolute_difference=abs(given-value),tolerance=tolerance))
        for row,(node,component)in enumerate(order):
            map_writer(dict(method=method["method"],step=expected["step"],row=row,node=node,component=component,
                x=coords[node][0],y=coords[node][1],z=coords[node][2],exported_x=vectors["x"][row],exported_y=vectors["y"][row],exported_z=vectors["z"][row],
                lumped_volume=weights[node],segment=assignments[node],node_velocity_constrained=int(node in constrained),
                reference=reference[row],ras=ras[row],stored_residual=stored[row],correction=vectors["solution"][row],error_before=before[row],error_after=after[row]))
        output.append(dict(method=method["method"],mapping=mapping,files=method["files"],before=pre,after=post,
            after_over_before={name:ratio(post[name],pre[name])for name in("axial","transverse","pressure_segment_mean","pressure_within_segment","pressure_total")},
            true_residual=dict(before=before_norm,after=after_norm,after_over_before=ratio(after_norm,before_norm),
                after_matvec_roundoff_envelope=after_roundoff,source_saved_r_minus_Jc_norm=native_after_norm,
                source_saved_r_minus_Jc_vector_difference=norm(a-b for a,b in zip(native_after,after_r))),printed_comparisons=comparisons))
    provenance=config.get("provenance",[])
    require(isinstance(provenance,list),"Provenance must be explicit pinned local files")
    for ref in provenance:inputs.pinned(ref)
    return dict(kind="ns_exo_coarse_correction_FE_readback",schema_version=1,passed=True,input_scope=config["input_scope"],
        scope="Independent arithmetic/geometry readback of one pinned shared post-RAS update; improvement and original native acceptance are not predicates",
        expected=expected,files=files,provenance=provenance,geometry=dict(vertices=len(coords),tetrahedra=len(tets),
            volume=volume,reversed_raw_tetrahedra=reversed_cells,quadrature="TET4 geometric volume/4 at each vertex",
            pressure_vertices=len(coords),constrained_velocity_vertices=len(constrained),segments=len(segments),near_ties=ties,
            segment_assignment="Exhaustive Euclidean segment projection, clipped endpoints, global minimum with 1e-18 squared-distance tie envelope then smaller source segment index"),
        units=dict(coordinates=config["coordinate_unit"],lumped_volume=config["coordinate_unit"]+"^3",
            velocity_modes="same native unit as velocity Vec entries",pressure_modes="same native unit as pressure Vec entries",
            conversion="none; graph coordinate unit is asserted to match the pinned mesh, not inferred from its unitless text"),
        shared_reference=dict(rhs_norm=bnorm,true_residual=reference_norm,relative_true_residual=relative,
            zero_rhs=not bool(bnorm),reference_matvec_roundoff_envelope=reference_roundoff),
        stored_RAS_residual=dict(norm=norm(stored),recomputed_norm=before_norm,mismatch_norm=mismatch,
            allowance=allowance,offline_matvec_roundoff_envelope=ras_roundoff),methods=output,
        limitations=["Constrained velocity errors are homogeneous zero, not reconstructed physical boundary velocities.",
                     "Errors are relative to the stored tight linear reference, not a continuum exact solution; its residual alone is not a conditioning bound.",
                     "The opaque distributed fine_layout hash is checked against pinned producer logs, not regenerated from raw Exodus.",
                     "Coordinate matching is unique within fixed tolerances; coordinates are never rounded into merged keys.",
                     "Graph near-tie decisions and empty segments remain explicit. No gauge shift is applied to pressure errors.",
                     "Lumped RMS values are nodal quadrature measures, not exact integrals of squared P1 fields.",
                     "A successful offline readback can show worsening error or residual; it is not a PDE/performance gate."],
        new_MPI=0,new_native_submissions=0,new_scheduler_queries=0,new_PDE_qualification=False,performance_qualified=False)


MAP_COLUMNS=("method","step","row","node","component","x","y","z","exported_x","exported_y","exported_z",
             "lumped_volume","segment","node_velocity_constrained","reference","ras","stored_residual","correction","error_before","error_after")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config",type=Path,required=True)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--map-output",type=Path,required=True)
    parser.add_argument("--timeout-seconds",type=int,default=180)
    args=parser.parse_args()
    require(not args.output.exists()and not args.map_output.exists()and args.output.resolve()!=args.map_output.resolve(),"Outputs must be distinct and fresh")
    inputs=Inputs(args.timeout_seconds);count=0
    try:
        config=strict_json(inputs.read(args.config))
        with args.map_output.open("x",encoding="utf-8",newline="\n")as stream:
            writer=csv.DictWriter(stream,fieldnames=MAP_COLUMNS,lineterminator="\n");writer.writeheader()
            def put(row):
                nonlocal count
                count+=1;require(count<=2*MAX_DOFS,"Small row-map export cap exceeded")
                writer.writerow(row)
            result=analyse(config,inputs,put)
        inputs.after()
    except(OSError,ValueError,KeyError,TypeError,ArithmeticError,struct.error,UnicodeError)as error:
        result=dict(kind="ns_exo_coarse_correction_FE_readback",schema_version=1,passed=False,error=str(error),
                    scope="Failed read-only arithmetic/geometry readback; no original result is promoted",new_MPI=0,new_native_submissions=0,new_scheduler_queries=0)
    result.update(configuration=inputs.observed.get(str(args.config)),source=fp(Path(__file__)),map_rows=count,
        row_map=fp(args.map_output)if args.map_output.is_file()else None,
        readback=dict(read_bytes=inputs.read_bytes,wall_seconds=time.monotonic()-inputs.start,process_CPU_seconds=time.process_time()-inputs.cpu,
                      observed_inputs=list(inputs.observed.values())))
    with args.output.open("x",encoding="utf-8",newline="\n")as stream:
        json.dump(result,stream,indent=2,allow_nan=False);stream.write("\n")
    print(json.dumps(dict(passed=result["passed"],methods=[r["method"]for r in result.get("methods",[])],map_rows=count,output=fp(args.output))))
    return 0 if result["passed"]else 1


if __name__=="__main__":sys.exit(main())
