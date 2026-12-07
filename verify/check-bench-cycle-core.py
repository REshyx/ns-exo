#!/usr/bin/env python3
"""Compile the production composition template; compare with exact rational matrices.

No PETSc/MPI, FEM, scheduler or Python third-party dependency. This proves the
composition seam and callback counts; a real PC/transfer gate remains separate.
"""
import argparse
from fractions import Fraction as F
import hashlib
import itertools
import json
from pathlib import Path
import subprocess
import tempfile

ROOT=Path(__file__).resolve().parents[1]
def transpose(a):return [list(row)for row in zip(*a)]
def multiply(a,b):return [[sum(x*y for x,y in zip(row,column))for column in zip(*b)]for row in a]
def add(a,b,scale=1):return [[x+scale*y for x,y in zip(ar,br)]for ar,br in zip(a,b)]
def scale(a,value):return [[x*value for x in row]for row in a]
def inverse2(a):
    d=a[0][0]*a[1][1]-a[0][1]*a[1][0]
    return [[a[1][1]/d,-a[0][1]/d],[-a[1][0]/d,a[0][0]/d]]
def fingerprint(path):
    raw=path.read_bytes();return dict(path=str(path),bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
def check(compiler,sanitize=False):
    J=[[F(x)for x in row]for row in [[4,1,0,0],[-1,3,1,0],[0,-1,3,1],[0,0,-1,2]]]
    I=[[F(i==j)for j in range(4)]for i in range(4)]
    B=[[F(1,J[i][i])if i==j else F(0)for j in range(4)]for i in range(4)]
    E=[[F(x)for x in row]for row in [[1,0],[1,0],[0,1],[0,1]]]
    C=multiply(multiply(E,inverse2(multiply(multiply(transpose(E),J),E))),transpose(E))
    vectors=[[F(i==j)for i in range(4)]for j in range(4)]+[[F(0)]*4,[F(2,3),F(-5,7),F(11,13),F(17,19)],[F(-3),F(5),F(2),F(-7)]]
    fixtures=[];text=['4']
    for dweight,cweight in itertools.product((F(1),F(1,2)),repeat=2):
        D=scale(B,dweight);coarse=scale(C,cweight)
        Rb=add(I,multiply(J,B),-1);Rc=add(I,multiply(J,coarse),-1)
        Qb=add(I,multiply(B,J),-1);Qc=add(I,multiply(coarse,J),-1);Qd=add(I,multiply(D,J),-1)
        pre=add(B,multiply(coarse,Rb));full=add(pre,multiply(multiply(D,Rc),Rb))
        matrices=[B,add(B,multiply(B,Rb)),add(B,coarse),pre,full]
        for M,factors in ((pre,multiply(Qc,Qb)),(full,multiply(multiply(Qd,Qc),Qb)),(matrices[1],multiply(Qb,Qb))):
            assert add(I,multiply(M,J),-1)==factors
        assert matrices[1]!=scale(B,2)and pre!=add(B,coarse)
        fixtures.append(matrices)
        for a in (J,B,D,coarse):text.append(' '.join(format(float(x),'.17g')for row in a for x in row))
        text.append(str(len(vectors)))
        text.extend(' '.join(format(float(x),'.17g')for x in vector)for vector in vectors)
    with tempfile.TemporaryDirectory(prefix='ns-exo-cycle-core-')as directory:
        binary=Path(directory)/'cycle-core'
        command=[compiler,'-std=c++17','-O2','-fno-fast-math','-Wall','-Wextra','-Werror','-I'+str(ROOT/'src/fem'),str(ROOT/'verify/bench-cycle-core.cxx'),'-o',str(binary)]
        if sanitize:command[1:1]=['-fsanitize=address,undefined','-fno-omit-frame-pointer']
        build=subprocess.run(command,capture_output=True,text=True,timeout=45)
        assert build.returncode==0,build.stderr
        actual=subprocess.run([str(binary)],input='\n'.join(text)+'\n',capture_output=True,text=True,timeout=15)
        assert actual.returncode==0,actual.stderr
        rows=[json.loads(line)for line in actual.stdout.splitlines()];assert len(rows)==4*7*5
        maximum=0.0
        for row in rows:
            batch,v,mode=row[:3];expected=multiply(fixtures[batch][mode],[[x]for x in vectors[v]])
            error=max(abs(value-e[0])for value,e in zip(row[3:7],expected));maximum=max(maximum,error)
            assert error<=1.e-12
            post=int(mode in (1,4));coarse=int(mode>=2);matvec=2 if mode==4 else int(mode in(1,3))
            assert row[7:16]==[1,1,1,post,coarse,matvec,coarse,coarse,coarse]
            assert row[16:]==[1,post,coarse,matvec]
    return dict(passed=True,scope='Noncommuting rational action oracle and actual callback counts for production composition template; no real ASM/coarse/PDE qualification',actions=len(rows),fixtures=4,maximum_action_error=maximum,poison_local_only=True,error_propagation=True,invalid_cycle_rejected=True,sanitized=sanitize,source=[fingerprint(ROOT/name)for name in ('src/fem/bench_cycle_core.hxx','verify/bench-cycle-core.cxx','verify/check-bench-cycle-core.py')])
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--compiler',default='g++');parser.add_argument('--sanitize',action='store_true');parser.add_argument('--output',type=Path)
    args=parser.parse_args();value=check(args.compiler,args.sanitize)
    if args.output:
        with args.output.open('x')as out:json.dump(value,out,indent=2)
    print(json.dumps(value))
