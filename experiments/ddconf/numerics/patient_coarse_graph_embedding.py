"""Match the physical centerline to the interior vertices and edges of the patient coarse mesh."""
import argparse
from collections import Counter, defaultdict
import hashlib
from itertools import combinations, product
import json
from pathlib import Path

import netCDF4
import numpy as np
from scipy.spatial import cKDTree

from centerline_morphology import branch_paths, parse_graph, require
from meshes import FACES


EVIDENCE = Path(__file__).resolve().parents[1]/"evidence/20261120"
TOL = 1.e-6


def simplices(tets, positions):
    rows = np.vstack([tets[:,idx] for idx in positions])
    return np.unique(np.sort(rows,axis=1), axis=0, return_counts=True)


def match_vertices(xyz,graph,tolerance):
    tree=cKDTree(xyz)
    distance,index=tree.query(graph,k=2,p=np.inf)
    require(np.all(distance[:,0]<=tolerance) and np.all(distance[:,1]>tolerance),
            "Missing or ambiguous graph coordinate")
    mapping=index[:,0]
    require(len(set(mapping))==len(mapping),"Several graph vertices matched one Exodus vertex")
    # Independent lookup checks all candidates in the 27 adjoining coordinate bins.
    bins=defaultdict(list)
    for j,b in enumerate(np.floor(xyz/tolerance).astype(np.int64)):
        bins[tuple(b)].append(j)
    offsets=list(product((-1,0,1),repeat=3))
    for i,point in enumerate(graph):
        key=np.floor(point/tolerance).astype(np.int64)
        hits=[j for d in offsets for j in bins.get(tuple(key+d),()) if np.max(abs(xyz[j]-point))<=tolerance]
        require(hits==[mapping[i]],"Independent inclusive coordinate match differs")
    return mapping,distance


def analyse(mesh,graph_path):
    accepted=json.loads((EVIDENCE/"root-linear-p256-hand-004-accepted.json").read_bytes())
    case=accepted["selected_run"]
    registered=case["configuration"]["method_input_fingerprints"]["-mesh_coarse"]
    source=json.loads((EVIDENCE/"patient-centerline-morphology-szcs.json").read_bytes())
    graph_ref=source["szcs"]["inputs_and_outputs"]["baseline"]["input"]
    mesh_sha=hashlib.sha256(mesh.read_bytes()).hexdigest()
    raw=graph_path.read_bytes()
    require(accepted["passed"] and mesh_sha==registered["sha256"] and mesh.stat().st_size==registered["bytes"]
            and hashlib.sha256(raw).hexdigest()==graph_ref["sha256"],"Different solver mesh or physical graph")
    pts,adj,terminals=parse_graph(raw)
    graph=np.asarray(pts)[:,:3]
    with netCDF4.Dataset(mesh) as ds:
        ds.set_auto_maskandscale(False)
        xyz=np.column_stack([ds["coord"+s][:] for s in "xyz"])
        require(len(ds.dimensions["num_el_blk"])==1 and ds["connect1"].elem_type=="TET4","Expected TET4 block")
        tets=ds["connect1"][:].astype(np.int64)-1
        require(tets.shape==(int(case["mesh"]["coarse_cells"]),4) and np.all(tets>=0) and np.all(tets<len(xyz))
                and len(np.unique(tets))==len(xyz),"Invalid tetrahedra or unused mesh nodes")
        marked={}
        labels={}
        for i,(idval,name) in enumerate(zip(ds["ss_prop1"][:],ds["ss_names"][:]),1):
            tag=int(idval);name=name.tobytes().split(b"\0",1)[0].decode()
            require(tag not in marked,"Repeated SideSet ID")
            cells=ds[f"elem_ss{i}"][:].astype(int)-1
            sides=ds[f"side_ss{i}"][:].astype(int)-1
            require(len(cells)>0 and np.all((cells>=0)&(cells<len(tets))) and np.all((sides>=0)&(sides<4)),
                    "Invalid marked triangle")
            marked[tag]=np.sort(np.take_along_axis(tets[cells],np.asarray(FACES)[sides],axis=1),axis=1)
            labels[tag]=name
    tet_faces,multiplicity=simplices(tets,FACES)
    require(np.all((multiplicity==1)|(multiplicity==2)),"Nonmanifold tetrahedral incidence")
    exterior=tet_faces[multiplicity==1]
    supplied=np.vstack(list(marked.values()))
    require(len(supplied)==len(exterior) and np.array_equal(np.unique(supplied,axis=0),exterior),
            "Marked surface differs from the complete tetrahedral boundary")
    surface=np.unique(exterior)
    interior=np.setdiff1d(np.arange(len(xyz)),surface)
    require(set(labels)==set(range(63,124)) and labels[63]=="wall" and
            all(labels[k]==f"inlet{k-63}" for k in range(64,68)),"Patient markers changed")
    constrained=np.unique(np.vstack([marked[i] for i in range(63,68)]))
    require(4*len(xyz)-3*len(constrained)==int(case["mesh"]["coarse_dofs"]),"Mismatch with actual coarse section")
    mapping,dist=match_vertices(xyz,graph,TOL)
    require(np.array_equal(np.sort(mapping),interior),"Matched graph nodes do not cover the interior one-to-one")
    graph_edges=[(i,j) for i,neighbors in enumerate(adj) for j in sorted(neighbors) if i<j]
    mesh_edges,edge_count=simplices(tets,list(combinations(range(4),2)))
    interior_mask=np.isin(mesh_edges,interior).all(axis=1)
    interior_edges={tuple(edge):int(n) for edge,n in zip(mesh_edges[interior_mask],edge_count[interior_mask])}
    vertex_stars=defaultdict(set)
    is_interior=np.isin(np.arange(len(xyz)),interior)
    for j,col in enumerate(tets.T):
        for cell in np.flatnonzero(is_interior[col]):
            vertex_stars[tets[cell,j]].add(int(cell))
    support=[]
    for u,v in graph_edges:
        a,b=sorted((mapping[u],mapping[v]))
        cells=vertex_stars[a]&vertex_stars[b]
        require(bool(cells) and len(cells)==interior_edges.get((a,b)),"Graph segment lacks direct tet edge support")
        support.append(len(cells))
    return dict(kind="ns_exo_patient_3d_centerline_embedding", schema_version=1,
        geometry=registered, graph={k:graph_ref[k] for k in ("bytes","sha256")},
        formal_solver_job=accepted["job_id"], formal_final=accepted["original_one_shot_final"],
        mesh_vertices=len(xyz), tetrahedra=len(tets), actual_free_coarse_dofs=int(case["mesh"]["coarse_dofs"]),
        marked_triangles=len(exterior), surface_vertices=len(surface), interior_vertices=len(interior),
        inlet_wall_vertices=len(constrained), boundary_marker_count=len(marked),
        geometry_cm=dict(tolerance_componentwise=TOL,max_component_difference=float(dist[:,0].max()),
            max_euclidean_difference=float(np.linalg.norm(xyz[mapping]-graph,axis=1).max()),
            min_second_neighbor_component_distance=float(dist[:,1].min()),
            graph_vertices_within_nearest_tolerance={str(t):int((dist[:,0]<=t).sum()) for t in (0,1e-12,1e-8,1e-7,1e-6,1e-5)}),
        matched_graph_vertices=len(mapping), matched_direct_graph_segments=len(support),
        graph_edges=len(graph_edges), graph_branches=len(branch_paths(adj)), graph_terminals=len(terminals),
        all_tet_edges=len(mesh_edges), all_interior_to_interior_edges=len(interior_edges),
        other_interior_to_interior_edges=len(interior_edges)-len(support),
        tetrahedra_incident_per_graph_edge={str(k):n for k,n in sorted(Counter(support).items())},
        graph_0based_to_exodus_vertex_1based=(mapping+1).tolist(),
        scope="Geometric incidence of the frozen patient solver input. Inclusion of the edges is measured; the generator's constraint flags and their counterfactual effect require a new construction.")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for name in ("mesh","graph","output"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    result=analyse(a.mesh,a.graph)
    with a.output.open("x",encoding="utf-8",newline="\n")as f:
        json.dump(result,f,indent=2,allow_nan=False);f.write("\n")
    print(json.dumps({k:v for k,v in result.items() if k in ("tetrahedra","matched_graph_vertices","matched_direct_graph_segments","other_interior_to_interior_edges","geometry_cm")}))


if __name__=="__main__":
    main()
