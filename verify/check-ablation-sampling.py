#!/usr/bin/env python3
"""Compare ablation and sampling records with their frozen references."""
from pathlib import Path
import math
import re
import sys
root=Path(sys.argv[1])
mode=sys.argv[2]
if mode=="ablation":
    for search in ("bvh","bin24"):
        for basis in ("nodal","segment"):
            name=f"{search}-{basis}"
            logs=[(root/name/version/"centerline.log").read_text(errors="replace") for version in ("reference","candidate")]
            exits=[re.findall(r"Process exit=(\d+)",text) for text in logs]
            assert exits[0]==exits[1] and exits[0] and exits[0][0]!="124",(name,exits)
            patterns=(r"^centerline transfer: .*",r"^  overlap-part level .*")
            for pattern in patterns:
                records=[re.findall(pattern,text,re.M) for text in logs]
                assert records[0] and records[0]==records[1],(name,pattern,records)
            solves=[re.findall(r"^BENCH linear (.*)$",text,re.M) for text in logs]
            assert len(solves[0])==2 and len(solves[1])==2,(name,solves)
            for old,new in zip(*solves):
                before=dict(re.findall(r"(\w+)=([^\s]+)",old))
                after=dict(re.findall(r"(\w+)=([^\s]+)",new))
                for key in ("composition","solve","iterations","reason","passed"):
                    assert before[key]==after[key],(name,key,before,after)
                for key in ("rhs_norm","target"):
                    assert math.isclose(float(before[key]),float(after[key]),rel_tol=1e-7,abs_tol=1e-11),(name,key,before,after)
                for key in ("true_residual","true_relative"):
                    assert all(math.isfinite(float(record[key])) for record in (before,after)),(name,key)
                    if before["passed"]=="1":
                        assert math.isclose(float(before[key]),float(after[key]),rel_tol=1e-7,abs_tol=1e-11),(name,key,before,after)
                if before["passed"]=="0":
                    if before["reason"].startswith("CONVERGED"):
                        assert all(float(record["true_residual"])>float(record["target"]) for record in (before,after)),name
                    print(f"MATCH expected {before['composition']} true-residual failure in {name}; compare transfer matrices separately")
            print(f"PASS {name} transfer diagnostics and both linear-solve outcomes match")
elif mode=="transfer":
    for search in ("bvh","bin24"):
        for basis in ("nodal","segment"):
            name=f"{search}-{basis}"
            text=(root/name/"comparison.txt").read_text()
            assert "PASS transfer " in text,name
            print(f"{name} {text.strip()}")
elif mode=="fields":
    for flavor in ("idw2","single","node"):
        logs=[(root/f"{flavor}-{version}.log").read_text() for version in ("reference","candidate")]
        samples=[re.findall(r"^sample (\d+) (.*)$",log,re.M) for log in logs]
        assert len(samples[0])==len(samples[1])==7,flavor
        for old,new in zip(*samples):
            assert old[0]==new[0],flavor
            assert all(math.isclose(float(a),float(b),rel_tol=1e-13,abs_tol=1e-13) for a,b in zip(old[1].split(),new[1].split())),(flavor,old,new)
        if flavor=="idw2":
            profile=re.findall(r"^profile (.*)$",logs[1],re.M)
            assert profile and [float(x) for x in profile[0].split()]==[7.,9.5,12.,12.5],profile
        print(f"PASS {flavor} velocity and pressure samples match")
    for space in ("p3p2","p2p2","p1p1"):
        logs=[(root/space/version/"solver.log").read_text(errors="replace") for version in ("reference","candidate")]
        norms=[re.findall(r"^\s*\d+ SNES Function norm (\S+)",log,re.M) for log in logs]
        assert all("Process exit=0" in log for log in logs),(space,"exit")
        assert len(norms[0])==len(norms[1])==1 and float(norms[0][0])>0,(space,norms)
        assert math.isclose(float(norms[0][0]),float(norms[1][0]),rel_tol=1e-6),(space,norms)
        policy="idw2" if space=="p1p1" else "auto"
        assert f"policy={policy} velocity=idw2 pressure=idw2" in logs[1],space
        print(f"PASS {space} normal-entry assembly matches Work6 ({norms[0][0]})")
    for old,replacement in (("centerline_legacy_search","-centerline_search"),("centerline_legacy_velocity","-centerline_velocity_basis")):
        log=(root/f"{old}.log").read_text()
        assert replacement in log and "coarse_legacy_" not in log and "Process exit=62" in log,old
    print("PASS retired ablation options report valid replacements and exit 62")
elif mode=="regression":
    logs=[(root/version/"solver.log").read_text(errors="replace") for version in ("reference","candidate")]
    assert all("Process exit=0" in log for log in logs),"exit"
    for pattern in (r"^\s*\d+ SNES Function norm ([^\n]+)",r"^\s*Linear solve (.*)$",r"^\s*Nonlinear solve (.*)$",r"^(\d+ TS dt .*time .*?)$"):
        records=[re.findall(pattern,log,re.M) for log in logs]
        if "Linear solve" in pattern and not records[0] and not records[1]:
            assert all(re.search(r"DIVERGED_MAX_IT iterations 0",log) for log in logs),"missing solves"
            continue
        assert records[0] and len(records[0])==len(records[1]),(pattern,records)
        if "SNES Function norm" in pattern:
            for a,b in zip(*records):
                if a.strip().startswith("<") or b.strip().startswith("<"):
                    assert a.strip()==b.strip(),(a,b)
                else:
                    assert math.isclose(float(a),float(b),rel_tol=1e-6,abs_tol=1e-12),(a,b)
        else:
            assert records[0]==records[1],(pattern,records)
    outlets=[re.findall(r"^WK step .*",log,re.M) for log in logs]
    assert outlets[0]==outlets[1],"outlets"
    jacobians=[re.findall(r"directional Jacobian check: .*relative=(\S+)",log) for log in logs]
    if any(jacobians):
        assert all(values and all(float(value)<1.e-7 for value in values) for values in jacobians),jacobians
    print("PASS existing recipe SNES norms, convergence decisions, time steps and outlet records match")
else:
    raise ValueError(mode)
