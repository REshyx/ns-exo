#!/usr/bin/env python3
"""Scale Exodus coordx/coordy/coordz (default 0.1: mm -> cm).

Connectivity, side sets, and nodal fields (inlet normals) are left unchanged.
Uses PETSc's libnetcdf so no extra Python packages are required.

  python3 scale_exo_coords.py mesh/clipAndRemesh_petsc.e mesh/clipAndRemesh_petsc_cm.e
"""
from __future__ import print_function

import argparse
import ctypes
import os
import shutil
import sys


from exodus_netcdf import load_netcdf, nc_check


def scale_coords(path, factor):
    NC_WRITE = 1
    lib = load_netcdf()
    ncid = ctypes.c_int()
    nc_check(lib, lib.nc_open(path.encode("utf-8"), NC_WRITE, ctypes.byref(ncid)), "nc_open " + path)
    print("Scaled %s coordinates by %g (mm -> cm if factor=0.1):" % (path, factor))
    try:
        for name in (b"coordx", b"coordy", b"coordz"):
            varid = ctypes.c_int()
            nc_check(lib, lib.nc_inq_varid(ncid, name, ctypes.byref(varid)), "nc_inq_varid " + name.decode())
            dimid = ctypes.c_int()
            nc_check(lib, lib.nc_inq_vardimid(ncid, varid, ctypes.byref(dimid)), "nc_inq_vardimid " + name.decode())
            n = ctypes.c_size_t()
            nc_check(lib, lib.nc_inq_dimlen(ncid, dimid, ctypes.byref(n)), "nc_inq_dimlen " + name.decode())
            n = int(n.value)
            arr = (ctypes.c_double * n)()
            nc_check(lib, lib.nc_get_var_double(ncid, varid, arr), "nc_get_var_double " + name.decode())
            for i in range(n):
                arr[i] *= factor
            lo = hi = arr[0]
            for i in range(1, n):
                if arr[i] < lo:
                    lo = arr[i]
                if arr[i] > hi:
                    hi = arr[i]
            nc_check(lib, lib.nc_put_var_double(ncid, varid, arr), "nc_put_var_double " + name.decode())
            print("  %s: n=%d  [%g, %g]  span=%g" % (name.decode(), n, lo, hi, hi - lo))
    finally:
        nc_check(lib, lib.nc_close(ncid), "nc_close")


def main(argv):
    ap = argparse.ArgumentParser(description="Scale Exodus node coordinates; leave normals/connectivity untouched.")
    ap.add_argument("src", help="input Exodus file (mm)")
    ap.add_argument("dst", nargs="?", help="output Exodus file (default: <src>_cm.e)")
    ap.add_argument("-f", "--factor", type=float, default=0.1, help="coordinate scale factor (default 0.1)")
    args = ap.parse_args(argv)
    src = os.path.abspath(args.src)
    if not os.path.isfile(src):
        raise SystemExit("missing input mesh: %s" % src)
    if args.factor == 0.0:
        raise SystemExit("factor must be nonzero")
    if args.dst:
        dst = os.path.abspath(args.dst)
    else:
        root, ext = os.path.splitext(src)
        dst = root + "_cm" + (ext if ext else ".e")
    if os.path.abspath(dst) == src:
        raise SystemExit("refusing to overwrite the source mesh; pass a different destination")
    print("Copy %s -> %s" % (src, dst))
    shutil.copy2(src, dst)
    scale_coords(dst, args.factor)
    print("Wrote %s" % dst)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
