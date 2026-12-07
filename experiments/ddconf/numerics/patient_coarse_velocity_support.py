"""Measure the homogeneous P1 velocity correction space on the actual patient coarse grid."""
import argparse
import hashlib
import json
import math
from pathlib import Path

import netCDF4
import numpy as np

from centerline_morphology import require
from meshes import FACES


def summarize(mask, volumes):
    vol = math.fsum(volumes[mask])
    return dict(cells=int(mask.sum()), volume_cm3=vol)


def analyse(mesh, embedding):
    ref = json.loads(embedding.read_bytes())
    require(ref["kind"] == "ns_exo_patient_3d_centerline_embedding" and
            mesh.stat().st_size == ref["geometry"]["bytes"] and
            hashlib.sha256(mesh.read_bytes()).hexdigest() == ref["geometry"]["sha256"],
            "Mesh differs from the verified patient embedding")
    with netCDF4.Dataset(mesh) as ds:
        ds.set_auto_maskandscale(False)
        xyz = np.column_stack([ds["coord"+c][:] for c in "xyz"])
        tets = ds["connect1"][:].astype(int)-1
        tags = ds["ss_prop1"][:].tolist()
        require(ds["connect1"].elem_type == "TET4" and len(ds.dimensions["num_el_blk"]) == 1 and
                tets.shape == (ref["tetrahedra"],4) and len(xyz) == ref["mesh_vertices"] and
                set(tags) == set(range(63,124)) and len(tags) == 61, "Different patient mesh layout")
        sets = {}
        for i,tag in enumerate(tags,1):
            owner = ds[f"elem_ss{i}"][:].astype(int)-1
            side = ds[f"side_ss{i}"][:].astype(int)-1
            sets[tag] = np.take_along_axis(tets[owner],np.asarray(FACES)[side],axis=1)
    surface = np.vstack(list(sets.values()))
    uv_fixed = np.zeros(len(xyz),dtype=bool)
    uv_fixed[np.unique(np.vstack([sets[i] for i in range(63,68)]))] = True
    graph = np.zeros(len(xyz),dtype=bool)
    graph[np.asarray(ref["graph_0based_to_exodus_vertex_1based"],dtype=int)-1] = True
    wall_inlet = int(uv_fixed.sum())
    ngraph = int(graph.sum())
    outlet = ~uv_fixed & ~graph
    free = ngraph + int(outlet.sum())
    require(len(np.unique(surface)) == ref["surface_vertices"] and wall_inlet == ref["inlet_wall_vertices"]
            and np.array_equal(np.unique(surface),np.flatnonzero(~graph))
            and ngraph == ref["matched_graph_vertices"] and not np.any(graph & uv_fixed)
            and len(xyz)+3*free == ref["actual_free_coarse_dofs"], "Nodal field or boundary count differs")

    edges = xyz[tets[:,1:]]-xyz[tets[:,[0]]]
    volumes = np.linalg.det(edges)/6
    require(np.all(np.isfinite(volumes)) and volumes.min() > 0, "Degenerate or inverted TET4")
    total = math.fsum(volumes)
    # Outward face orientations follow the positive Exodus TET4 numbering.
    faces = xyz[surface]-xyz.mean(axis=0)
    signed_surface_volume = math.fsum(np.einsum("ij,ij->i",faces[:,0],
                                              np.cross(faces[:,1],faces[:,2])))/6
    require(math.isclose(signed_surface_volume,total,rel_tol=1e-12), "Surface and cell volumes disagree")
    kg = graph[tets].sum(axis=1)
    ko = outlet[tets].sum(axis=1)
    by_support = [dict(graph_vertices=g, unconstrained_outlet_vertices=o,**summarize((kg==g)&(ko==o),volumes))
                  for g in range(5) for o in range(5-g)]
    require(sum(row["cells"] for row in by_support) == len(tets) and
            math.isclose(math.fsum(row["volume_cm3"] for row in by_support),total,rel_tol=1e-13),
            "Incomplete cell partition")
    return dict(kind="ns_exo_patient_coarse_P1_velocity_support",schema_version=1,
                mesh=ref["geometry"],embedding_sha256=hashlib.sha256(embedding.read_bytes()).hexdigest(),
                formal_solver_job=ref["formal_solver_job"],matched_free_dofs=ref["actual_free_coarse_dofs"],
                pressure_dofs=len(xyz),velocity_dofs=3*free,velocity_nodes=free,
                velocity_nodes_on_graph=ngraph,velocity_nodes_on_outlet_only=int(outlet.sum()),
                wall_or_inlet_vertices=wall_inlet,cells=len(tets),volume_cm3=total,
                surface_volume_crosscheck_cm3=signed_surface_volume,
                by_graph_and_free_outlet_vertices=by_support,
                touches_graph=summarize(kg>0,volumes),
                has_free_velocity_support=summarize(kg+ko>0,volumes),
                homogeneous_velocity_identically_zero=summarize(kg+ko==0,volumes),
                scope="TET4 cells of the coarse geometry with at least one free P1 velocity basis function. "
                      "A cell with four constrained nodes has identically zero homogeneous coarse velocity. "
                      "Counts concern the coarse space and do not give zero rows of the fine-grid prolongation.")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ("mesh","embedding","output"):
        parser.add_argument("--"+key,type=Path,required=True)
    args=parser.parse_args()
    record=analyse(args.mesh,args.embedding)
    with args.output.open("x",encoding="utf-8",newline="\n") as output:
        json.dump(record,output,indent=2,allow_nan=False)
        output.write("\n")
    print(json.dumps({k:record[k] for k in ("velocity_nodes","touches_graph","homogeneous_velocity_identically_zero")}))


if __name__=="__main__":
    main()
