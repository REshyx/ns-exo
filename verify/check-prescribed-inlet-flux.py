"""Analytic oriented inlet integrals in split and compact Exodus encodings."""
import gzip
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parent/"experiments/ddconf"))
import prescribed_inlet_flux as flux


def main():
    spec=importlib.util.spec_from_file_location("refine_fixture",here/"check-ddconf-red-refine.py")
    fixture=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        config=root/"boundary.json"
        config.write_text(json.dumps(dict(version=1,mesh_length_unit="cm",fields={"normal":["Ux","Uy","Uz"]},
            inlet_scale=2.,inlets=[dict(id=11,number=1,side_set="inlet1",scale_file="wave.dat")],
            walls=[dict(id=21,side_set="wall")],outlet=dict(model="rc",parameters="outlets.csv",pv=0))))
        (root/"wave.dat").write_text("# time  scale\n0 1\n1 3\n")
        (root/"outlets.csv").write_text("outlet_index,side_set,face_set_id,Rp,Rd,C,L\n1,outlet1,101,1,2,3,0\n")
        for compact in (False,True):
            name=str(int(compact))
            mesh=root/(name+".e")
            fixture.write_fixture(mesh,compact=compact)
            output=root/(name+"-trace.json.gz")
            proof=flux.analyse(mesh,config,[-.5,.25,1.,2.],flux.source.sha256(mesh),output)
            row,=proof["inlets"]
            assert row["faces"]==2 and row["vertices"]==row["rim_vertices"]==4 and row["area"]==1.
            assert row["unit_scale_outward_flux"]==-3.5 and row["unit_scale_outward_flux_with_zero_rim"]==0.
            assert [s["outward_flux"] for s in row["samples"]]==[-7.,-10.5,-21.,-21.]
            with gzip.open(output) as stream: data=json.load(stream)
            assert len(data["inlets"][0]["face_and_opposite_vertex"])==2 and len(data["nodal_velocities"])==4
        try:
            flux.analyse(mesh,config,[0.],"bad sha")
        except ValueError:
            pass
        else:
            raise AssertionError("Wrong Exodus source was accepted")
    print("PASS oriented mixed tetrahedra, exact affine unit-square integral, compact/split fields, rim alternatives, waveform and source")


if __name__=="__main__":
    main()
