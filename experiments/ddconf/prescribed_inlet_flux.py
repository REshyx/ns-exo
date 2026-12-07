"""Integrate the prescribed nodal P1 velocity over each oriented inlet triangle."""
import argparse
import bisect
import gzip
import json
import math
from pathlib import Path

import input_audit as source


def require(ok, message):
    if not ok:
        raise ValueError(message)


def fingerprint(path):
    return dict(path=str(path), bytes=path.stat().st_size, sha256=source.sha256(path))


def waveform(path):
    samples = []
    for line in path.read_text(encoding="utf-8").splitlines():
        row = line.partition("#")[0].split()
        if not row:
            continue
        require(len(row) == 2, "Expected a time and a scale per waveform row")
        time, value = map(float,row)
        require(math.isfinite(time) and math.isfinite(value) and (not samples or time > samples[-1][0]),
                "Invalid or repeated waveform time")
        samples.append((time,value))
    require(samples, "Empty waveform")
    return samples


def interpolate(samples, time):
    i = bisect.bisect_left([t for t,_ in samples], time)
    if i == 0:
        return samples[0][1]
    if i == len(samples):
        return samples[-1][1]
    t0,y0 = samples[i-1]
    t1,y1 = samples[i]
    return y0+(y1-y0)*(time-t0)/(t1-t0)


def dot(a,b):
    return math.fsum(x*y for x,y in zip(a,b))


def oriented_area(tet, coords):
    a,b,c,d = [coords[i] for i in tet]
    ab,ac,ad = [[y-x for x,y in zip(a,v)] for v in (b,c,d)]
    normal = [(ab[(i+1)%3]*ac[(i+2)%3]-ab[(i+2)%3]*ac[(i+1)%3])/2 for i in range(3)]
    side = dot(normal,ad)
    require(math.isfinite(side) and side != 0, "Degenerate inlet triangle or incident tetrahedron")
    return normal if side < 0 else [-x for x in normal]


def integrate(incident, coords, velocity, rim):
    total, interior, area = [], [], []
    seen = set()
    for tet in incident:
        face = tuple(sorted(tet[:3]))
        require(face not in seen and len(set(tet)) == 4, "Duplicate inlet triangle or tetrahedron vertex")
        seen.add(face)
        av = oriented_area(tet,coords)
        contributions = [dot(av,velocity[node])/3 for node in face]
        total.append(math.fsum(contributions))
        interior.append(math.fsum(v for n,v in zip(face,contributions) if n not in rim))
        area.append(math.sqrt(dot(av,av)))
    return dict(area=math.fsum(area), unit_scale_outward_flux=math.fsum(total),
                unit_scale_outward_flux_with_zero_rim=math.fsum(interior),
                rim_nonzero_velocity_nodes=sum(any(velocity[n]) for n in rim))


def analyse(mesh, boundary, times, mesh_sha, surface_path=None):
    mesh_ref = fingerprint(mesh)
    require(mesh_ref["sha256"] == mesh_sha, "Mesh differs from the prescribed input")
    config, roles = source.boundary_config(boundary)
    reader = source.Exodus(mesh)
    try:
        header = reader.header()
        complete = source.bindings(header,config,roles)
        require(complete["passed"], str(complete["errors"]))
        patches = source.inlet_nodes(reader,header,config,200000,include_incident_tets=True)
        surface_ids = set().union(*(p["nodes"] for p in patches.values()))
        ids = surface_ids | {tet[3] for p in patches.values() for tet in p["incident"]}
        require(len(ids) <= 400000, "Unexpected inlet surface size")
        coords = reader.selected_coordinates(ids)
        fields = config["fields"]
        components = [reader.field(header["nodal_fields"].index(n),surface_ids) for n in fields["normal"]]
        amplitudes = reader.field(header["nodal_fields"].index(fields["amplitude"]),surface_ids) if fields.get("amplitude") else None
        velocity = {n:[a[n]*(amplitudes[n] if amplitudes else 1.) for a in components] for n in surface_ids}
        require(all(math.isfinite(v) for row in [*coords.values(),*velocity.values()] for v in row),
                "Nonfinite inlet coordinates or prescribed velocities")
        bounded_reads = dict(values=dict(reader.reads), max_read_values=reader.max_read_values)
    finally:
        reader.close()
    require(times and all(math.isfinite(t) for t in times) and list(times) == sorted(set(times)), "Invalid physical endpoints")
    results, physical_inputs = [], [fingerprint(boundary)]
    multiplier = float(config.get("inlet_scale",1.))
    for inlet in config["inlets"]:
        tag = inlet["id"]
        wave = boundary.parent/inlet.get("scale_file", config.get("inlet_scale_file",""))
        require(wave.is_file() and math.isfinite(multiplier), "Missing inlet waveform or scale")
        samples = waveform(wave)
        physical_inputs.append(fingerprint(wave))
        p = patches[tag]
        counts = integrate(p["incident"],coords,velocity,p["rim"])
        rows = []
        for t in times:
            scale = multiplier*interpolate(samples,t)
            rows.append(dict(time=t, scale=scale, outward_flux=scale*counts["unit_scale_outward_flux"],
                             outward_flux_with_zero_rim=scale*counts["unit_scale_outward_flux_with_zero_rim"]))
        results.append(dict(face_set=tag, inlet=inlet["number"], faces=p["faces"], vertices=len(p["nodes"]),
                            rim_vertices=len(p["rim"]), **counts, samples=rows))
    surface = None
    if surface_path:
        extract = dict(coordinates=[[n,*coords[n]] for n in sorted(coords)],
                       nodal_velocities=[[n,*velocity[n]] for n in sorted(velocity)],
                       inlets=[dict(face_set=tag, rim=sorted(p["rim"]), face_and_opposite_vertex=p["incident"])
                               for tag,p in sorted(patches.items())])
        with surface_path.open("xb") as binary:
            with gzip.GzipFile(fileobj=binary,mode="wb",mtime=0) as packed:
                packed.write(json.dumps(extract,separators=(",",":"),allow_nan=False).encode())
        surface=fingerprint(surface_path)
    require(fingerprint(mesh) == mesh_ref and all(fingerprint(Path(x["path"]))==x for x in physical_inputs),
            "Physical input changed during integration")
    return dict(kind="ns_exo_prescribed_P1_inlet_flux", mesh=mesh_ref, boundary_and_waves=physical_inputs,
                mesh_nodes=header["nodes"],tetrahedra=header["elements"],libnetcdf=header["libnetcdf"],
                inlets=results, bounded_data_reads=bounded_reads, surface_extract=surface,
                sign="Outward area vector. Negative flux flows into the domain.",
                scope="Direct integral of Exodus nodal P1 boundary data and prescribed waveform. Both possible rim assignments are reported.")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("mesh", "boundary", "output"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--mesh-sha256",required=True)
    p.add_argument("--times",type=float,nargs="+",required=True)
    p.add_argument("--surface-output",type=Path)
    args=p.parse_args()
    require(not args.output.exists() and (not args.surface_output or not args.surface_output.exists()), "Output already exists")
    result=analyse(args.mesh,args.boundary,args.times,args.mesh_sha256,args.surface_output)
    with args.output.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(result,f,indent=2,allow_nan=False)
        f.write("\n")
    print(json.dumps(dict(inlets=len(result["inlets"]), cells=result["tetrahedra"], vertices=result["mesh_nodes"])))


if __name__ == "__main__":
    main()
