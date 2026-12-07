"""Draw the recorded Y30 coarse P1 hat across a face inside one fine tetrahedron."""
import argparse
import hashlib
from io import BytesIO
import itertools
import json
from pathlib import Path, PurePosixPath

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import numpy as np
from scipy.io import netcdf_file

from compare_dofs import keyed_dofs
from compare_frozen import read_csr
from e6_construction_summary import Originals
from e6_geometry import require
from e6_small_fe import Y30
from e6_small_fe_replay import checked_archive


def mesh(raw):
    with netcdf_file(BytesIO(raw), mmap=False) as nc:
        points = np.column_stack([nc.variables["coord"+axis][:] for axis in "xyz"])
        elements = nc.variables["connect1"][:].astype(int)-1
        require(elements.shape[1] == 4 and np.all((elements >= 0) & (elements < len(points))), "Expected TET4 mesh")
        return points, elements


def weights(tet, point):
    rest = np.linalg.solve((tet[1:]-tet[0]).T, point-tet[0])
    return np.r_[1-rest.sum(), rest]


def clip_face(triangle, tet):
    polygon = list(triangle)
    for i in range(4):
        if not polygon:
            break
        clipped = []
        for a, b in zip(polygon[-1:]+polygon[:-1], polygon):
            wa, wb = weights(tet, a)[i], weights(tet, b)[i]
            if (wa >= 0) != (wb >= 0):
                clipped.append(a+(b-a)*(wa/(wa-wb)))
            if wb >= 0:
                clipped.append(b)
        polygon = clipped
    require(len(polygon) >= 3 and all(min(weights(tet, p)) > -1e-12 for p in polygon), "Empty face intersection")
    return np.array(polygon)


def verify_pressure_hat(root, replay, point, coarse_ref, fine_ref):
    archive = checked_archive(root,replay["archive"]["index_sha256"])
    require(archive==replay["archive"] and replay["original_experiment_passed"] and replay["geometry"]==Y30.name
            and replay["coarse_files"]["P"]==coarse_ref["sha256"], "FE and construction mesh differ")
    fine = root/"ns-exo"/Y30.input_name/"fine.e"
    require(hashlib.sha256(fine.read_bytes()).hexdigest()==fine_ref["sha256"], "FE fine mesh differs")
    key = (3, *[round(float(x),12) for x in point])
    by_rank = []
    for ranks in (1,2,4):
        public = root/"ns-exo/runs/ddconf"/Y30.campaign/f"linear-e6-P-p{ranks}"
        argv = json.loads((public/"run.json").read_bytes())["argv"]
        require(argv.count("-pres_petscspace_degree")==1 and argv[argv.index("-pres_petscspace_degree")+1]=="1",
                "The fine pressure space is not P1")
        directory = root/"execution-001"/f"transfer-P-p{ranks}"
        fine_keys = list(keyed_dofs(directory/"transfer-nonaffine")[0])
        coarse_keys = list(keyed_dofs(directory/"transfer-coarse-sample")[0])
        col = coarse_keys.index(key)
        matrix = directory/"transfer-P.bin"
        nr,nc,lengths,columns,values = read_csr(matrix)
        require((nr,nc)==(len(fine_keys),len(coarse_keys)), "FE transfer shape differs")
        rows = np.repeat(np.arange(nr),lengths)[(np.asarray(columns)==col) & (np.asarray(values)!=0.)]
        require(len(rows)>0 and all(fine_keys[i][0]==3 for i in rows), "Expected a supported pressure column")
        by_rank.append(dict(ranks=ranks,zero_based_coarse_column=col,
                            supported_fine_pressure_rows=len(set(rows)),matrix_sha256=hashlib.sha256(matrix.read_bytes()).hexdigest()))
    return dict(archive=archive,coarse_pressure_coordinate_cm=point.tolist(),rows=by_rank)


def make_figure(report, files, fine_path, fe_root, fe_replay, output):
    row, = [r for r in report["completed_rows"] if (r["case"],r["budget"],r["method"]) == ("y30",32,"P")]
    require(report["native_and_generation_passed"] and row["generation_passed"], "Unaccepted source geometry")
    record, original = files.document(row["record"]["path"], row["record"])
    source, source_ref = files.document(str(PurePosixPath(original["path"]).parents[2]/"source.json"))
    fine_raw = fine_path.read_bytes()
    require(len(fine_raw) == source["source"]["bytes"] and hashlib.sha256(fine_raw).hexdigest() == source["source"]["sha256"],
            "Example fine mesh differs from the construction input")
    fine_points, fine_tets = mesh(fine_raw)
    coarse_raw, coarse_ref = files.read(record["output"]["path"], record["output"])
    coarse_points, coarse_tets = mesh(coarse_raw)
    w = record["nonnested"]
    require(w["found"] and w == row["nonnested_scalar_hat"], "Witness and reported row differ")
    tet = fine_points[fine_tets[w["fine_cell"]]]
    ids = coarse_tets[w["coarse_cells"]]
    require(set(ids[0]) & set(ids[1]) == set(w["coarse_face"]), "Coarse face incidence differs")
    face = coarse_points[w["coarse_face"]]
    left, center, right = (np.asarray(w[k]) for k in ("left","center","right"))
    require(np.allclose(center, face.mean(axis=0), rtol=0, atol=1e-13) and np.allclose(center,(left+right)/2,rtol=0,atol=1e-13),
            "Probe segment no longer bisects the recorded face")
    segment = np.linspace(left,right,101)
    fine_weights = np.array([weights(tet,p) for p in segment])
    require(fine_weights.min() > 0 and np.allclose(fine_weights[[0,-1]], [w["fine_barycentric_left"],w["fine_barycentric_right"]]),
            "Probe segment leaves the fine tetrahedron")
    hat = w["coarse_hat_vertex"]
    values = []
    for point in segment:
        local = []
        for neighbors in ids:
            bary = weights(coarse_points[neighbors],point)
            if min(bary) >= -1e-12:
                local.append(float(bary[list(neighbors).index(hat)]) if hat in neighbors else 0.)
        require(bool(local) and max(local)-min(local)<1e-12, "Missing or discontinuous coarse P1 value")
        values.append(max(0.,sum(local)/len(local)))
    values = np.array(values)
    chord = np.linspace(values[0],values[-1],len(values))
    defect = abs(chord[50]-values[50])
    require(np.allclose(values[[0,50,100]],w["hat_values_left_center_right"],rtol=1e-12,atol=1e-13)
            and np.isclose(defect,w["midpoint_affinity_defect"],rtol=1e-12), "Midpoint defect differs")
    pressure_hat = verify_pressure_hat(fe_root,fe_replay,coarse_points[hat],coarse_ref,source["source"])

    polygon = clip_face(face,tet)
    n = (right-left)/np.linalg.norm(right-left)
    u = (face[1]-face[0])/np.linalg.norm(face[1]-face[0])
    v = np.cross(n,u); v = v/np.linalg.norm(v)
    azimuth = np.deg2rad(200.)
    u = np.cos(azimuth)*u+np.sin(azimuth)*v
    basis = np.column_stack([u,.70*np.cross(n,u)+np.sqrt(1-.70**2)*n])
    xy = (tet-center)@basis
    face_xy = (polygon-center)@basis
    dark, teal, brown, muted = "#193840","#007E72","#955126","#536B77"
    fig, (geo,ax) = plt.subplots(1,2,figsize=(12.3,4.0),gridspec_kw={"width_ratios":[.88,1.28]})
    fig.subplots_adjust(left=.04, right=.98, top=.90, bottom=.23, wspace=.29)
    for i,j in itertools.combinations(range(4),2):
        geo.plot(*xy[[i,j]].T,color=muted,lw=1.65,zorder=2)
    geo.fill(*face_xy.T,facecolor="#A0DBCE",edgecolor=teal,lw=1.6,zorder=3)
    geo.scatter(*xy.T,s=17,c=muted,zorder=4)
    geo.scatter([0],[0],s=40,c=brown,edgecolors="white",linewidths=.9,zorder=4)
    geo.set_aspect("equal"); geo.autoscale(); geo.margins(.11); geo.axis("off")
    geo.set_title("A coarse face cuts a fine tetrahedron",loc="left",fontsize=14,color=dark,pad=10)
    geo.legend(handles=[Line2D([],[],color=muted,lw=1.6,label="Fine tetrahedron edges"),
        Patch(facecolor="#A0DBCE",edgecolor=teal,label="Coarse face inside this cell"),
        Line2D([],[],ls="none",marker="o",color=brown,label="Segment midpoint")],loc="upper left",
        bbox_to_anchor=(0,-.016),frameon=False,fontsize=10,ncol=1,borderaxespad=0)
    half_um=np.linalg.norm(right-left)*5000
    x=np.linspace(-half_um,half_um,len(values))
    ax.plot(x,chord,"--",lw=2,color=muted,label="Affine line through the endpoints")
    ax.plot(x,values,lw=3,color=teal,label="Coarse P1 pressure basis")
    ax.scatter(x[[0,50,100]],values[[0,50,100]],s=28,color=teal,zorder=4)
    ax.vlines(0,values[50],chord[50],color=brown,lw=1.6)
    ax.annotate(f"Midpoint gap  {defect:.5f}",xy=(0,defect*.54),xytext=(.45*half_um,defect*.65),
                va="center",ha="left",fontsize=11,color=brown,arrowprops=dict(arrowstyle="-",color=brown))
    ax.set_title("One coarse basis function on an interior segment",loc="left",fontsize=14,color=dark,pad=10)
    ax.set_xlabel("Signed distance from coarse face (µm)",fontsize=11); ax.set_ylabel("Basis value",fontsize=11)
    ax.margins(x=.025,y=.08); ax.spines[["top","right"]].set_visible(False)
    ax.grid(axis="y",color="#DFE7E6",lw=.8); ax.tick_params(labelsize=10); ax.legend(fontsize=10,frameon=False,loc="upper right")
    fig.savefig(output,dpi=170,facecolor="white",bbox_inches="tight",pad_inches=.09);plt.close(fig)
    return dict(kind="ns_exo_nonnested_fine_cell_section",job=report["job"],case="y30",budget=32,method="P",
                coarse_mesh=coarse_ref,fine_mesh=source["source"],construction=original,source=source_ref,
                saved_witness=w,samples=int(len(values)),min_fine_barycentric_weight=float(fine_weights.min()),
                segment_half_length_um=float(half_um),coarse_hat_midpoint=float(values[50]),
                endpoint_chord_midpoint=float(chord[50]),midpoint_gap=float(defect),
                clipped_coarse_face_vertices_cm=polygon.tolist(),actual_pressure_space=pressure_hat)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("report","fine","fe-archive","fe-replay","output","evidence"):
        parser.add_argument("--"+name,type=Path,required=True)
    parser.add_argument("--index",type=Path)
    a=parser.parse_args()
    require(not a.output.exists() and not a.evidence.exists(),"Output already exists")
    result=make_figure(json.loads(a.report.read_bytes()),Originals(a.index),a.fine,a.fe_archive,json.loads(a.fe_replay.read_bytes()),a.output)
    with a.evidence.open("x",encoding="utf-8",newline="\n") as f:
        json.dump(result,f,indent=2,allow_nan=False);f.write("\n")


if __name__=="__main__":
    main()
