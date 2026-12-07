"""Show the actual coarse-grid edges along the physical graph and a junction's tetrahedral star."""
import argparse
import hashlib
from itertools import combinations
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.lines import Line2D
import numpy as np

from centerline_morphology import parse_graph, require
from patient_coarse_figure import surface_mesh, unit


def draw(mesh,graph,proof,output):
    record=json.loads(proof.read_bytes())
    raw=graph.read_bytes()
    require(hashlib.sha256(raw).hexdigest()==record["graph"]["sha256"] and
            hashlib.sha256(mesh.read_bytes()).hexdigest()==record["geometry"]["sha256"],"Different embedding inputs")
    xyz,tets,_,_=surface_mesh(mesh)
    point_data,adj,_=parse_graph(raw)
    ids=np.asarray(record["graph_0based_to_exodus_vertex_1based"])-1
    edges=np.array([(ids[i],ids[j]) for i,ne in enumerate(adj) for j in sorted(ne) if i<j])
    require(len(edges)==record["matched_direct_graph_segments"],"Graph edge count differs")
    def smallest_angle(i):
        rays=[unit(xyz[ids[j]]-xyz[ids[i]]) for j in sorted(adj[i])]
        return min(float(np.degrees(np.arccos(np.clip(a@b,-1.,1.)))) for a,b in combinations(rays,2))
    anchor=max((i for i,ne in enumerate(adj) if len(ne)==3),key=smallest_angle)
    radius=point_data[anchor][3]
    centre=xyz[ids[anchor]]
    star=tets[(tets==ids[anchor]).any(axis=1)]
    local_edges=np.unique(np.sort(np.vstack([star[:,e] for e in combinations(range(4),2)]),axis=1),axis=0)
    incident=edges[(edges==ids[anchor]).any(axis=1)]
    require(len(incident)==3 and set(map(tuple,np.sort(incident,axis=1)))<=set(map(tuple,local_edges)),
            "Missing a junction edge in the actual tetrahedral star")
    plt.rcParams.update({"font.family":"DejaVu Sans","text.color":"#17333d"})
    fig,axes=plt.subplots(1,2,figsize=(11.5,4.7),gridspec_kw={"width_ratios":[1.16,1]})
    left,right=axes
    normal=unit(np.array([.16,-1.,.09]))
    ex=unit(np.cross([0,0,1],normal))
    xy=xyz@np.column_stack([ex,np.cross(normal,ex)])
    left.add_collection(LineCollection(xy[edges],colors="#187f78",linewidths=1.0))
    left.scatter(*xy[ids[anchor]],s=90,facecolors="none",edgecolors="#ae5831",linewidths=1.8)
    left.autoscale_view()
    # Project onto the least-squares plane of the three unit rays at the junction.
    segment_vectors=xyz[[int(b if a==ids[anchor] else a) for a,b in incident]]-centre
    _,_,u=np.linalg.svd(segment_vectors/np.linalg.norm(segment_vectors,axis=1)[:,None])
    plane=u[:2].T
    screen=(xyz-centre)@plane
    right.add_collection(LineCollection(screen[local_edges],colors="#a1b5ba",linewidths=.73,alpha=.80))
    right.add_collection(LineCollection(screen[incident],colors="#007d6f",linewidths=3.25))
    selected=np.unique(incident)
    right.scatter(*screen[selected].T,s=26,facecolors="#006d61",edgecolors="white",linewidths=.7,zorder=3)
    right.autoscale_view()
    def style(axis):
        axis.set_aspect("equal");axis.set_axis_off();axis.margins(.07)
    for axis in axes:style(axis)
    fig.legend(handles=[Line2D([0],[0],color="#007d6f",lw=3,label="Centerline edge"),
                          Line2D([0],[0],color="#93a9af",lw=1.3,label="Other tetrahedral edge")],
                 loc="center",bbox_to_anchor=(.745,.065),frameon=False,ncol=2,fontsize=10,
                 handlelength=1.45,columnspacing=1.2,borderaxespad=0)
    fig.text(.282,.917,"The embedded patient graph",ha="center",fontsize=15,weight="semibold")
    fig.text(.746,.917,"Three edges at one junction",ha="center",fontsize=15,weight="semibold")
    fig.text(.282,.065,"Circle marks the junction shown at right.",ha="center",fontsize=10)
    fig.subplots_adjust(left=.025,right=.98,bottom=.13,top=.87,wspace=.09)
    with output.open("xb")as out:fig.savefig(out,format="png",facecolor="white",dpi=180)
    plt.close(fig)
    return dict(zero_based_graph_vertex=anchor,local_radius_cm=radius,incident_tetrahedra=len(star),
                selection="Largest minimum angle between incident graph edges",minimum_pair_angle_deg=smallest_angle(anchor))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ("mesh","graph","proof","output"):p.add_argument("--"+k,type=Path,required=True)
    a=p.parse_args()
    print(json.dumps(draw(a.mesh,a.graph,a.proof,a.output)))


if __name__=="__main__":
    main()
