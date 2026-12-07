#!/usr/bin/env python3
"""Prepare only small fixed diagnostic inputs using the existing libnetcdf API."""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import sys
from meshes import ROOT,structured_box,write_exodus,write_boundary,load_netcdf,nc_check


def fp(path):
    data=path.read_bytes();assert len(data)<=16*1024**2
    return dict(path=str(path.resolve()),bytes=len(data),sha256=hashlib.sha256(data).hexdigest())


def coordinates(path):
    lib=load_netcdf();mesh=ctypes.c_int();nc_check(lib,lib.nc_open(str(path).encode(),0,ctypes.byref(mesh)),'open original')
    try:
        dim=ctypes.c_int();count=ctypes.c_size_t();nc_check(lib,lib.nc_inq_dimid(mesh,b'num_nodes',ctypes.byref(dim)),'num_nodes');nc_check(lib,lib.nc_inq_dimlen(mesh,dim,ctypes.byref(count)),'num_nodes length');assert 0<count.value<=100000
        fields=[]
        for name in [b'coordx',b'coordy',b'coordz']:
            var=ctypes.c_int()
            if lib.nc_inq_varid(mesh,name,ctypes.byref(var))!=0:break
            data=(ctypes.c_double*count.value)();nc_check(lib,lib.nc_get_var_double(mesh,var,data),'original coordinates');fields.append(list(data))
        if len(fields)!=3:
            var=ctypes.c_int();nc_check(lib,lib.nc_inq_varid(mesh,b'coord',ctypes.byref(var)),'coord');data=(ctypes.c_double*(3*count.value))();nc_check(lib,lib.nc_get_var_double(mesh,var,data),'coord');fields=[list(data[i*count.value:(i+1)*count.value])for i in range(3)]
        return [list(row)for row in zip(*fields)]
    finally:nc_check(lib,lib.nc_close(mesh),'close original')


def save(path,value):
    with path.open('x',encoding='utf-8',newline='\n')as stream:json.dump(value,stream,indent=2,allow_nan=False);stream.write('\n')


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);a=p.parse_args();a.output.mkdir(parents=True,exist_ok=False)
    box=a.output/'box';box.mkdir();write_boundary(box)
    for n,name in [(7,'fine'),(3,'coarse')]:
        points,tets=structured_box(n);write_exodus(box/(name+'.e'),points,tets)
    cases=[dict(name='y30',fine=ROOT/'geometry/y30/fine.e',coarse=ROOT/'geometry/y30/coarse-off.e',boundary=ROOT/'cases/boundary/y30/boundary.json',extra=[]),
           dict(name='box-constrained',fine=box/'fine.e',coarse=box/'coarse.e',boundary=box/'boundary.json',extra=[]),
           dict(name='box-coarse-unconstrained',fine=box/'fine.e',coarse=box/'coarse.e',boundary=box/'boundary.json',extra=['-mesh_coarse_skip_bc'])]
    for case in cases:
        original=a.output/(case['name']+'-original.json');save(original,dict(schema_version=1,kind='ns_exo_transfer_original_coordinates',mesh=fp(case['fine']),coordinates=coordinates(case['fine'])))
        case['original_coordinates']=str(original);case['inputs']={key:fp(case[key])for key in ['fine','coarse','boundary']}
        for key in ['fine','coarse','boundary']:case[key]=str(case[key])
    save(a.output/'cases.json',dict(kind='ns_exo_transfer_point_fixed_small_cases',cases=cases,new_MPI=0,new_submissions=0,scope='Fresh small geometry and original Exodus coordinates only'))
    print(a.output/'cases.json')


if __name__=='__main__':main()
