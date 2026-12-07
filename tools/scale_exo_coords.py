#!/usr/bin/env python3
"""Scale Exodus coordx/coordy/coordz (default 0.1: mm -> cm).

Connectivity and side sets are left unchanged.  Nodal vector fields are NOT
scaled unless you name them, because whether they carry a length unit depends on
the generator: a field written in mm-space that is proportional to a length has
to come down by the same factor, while a unit normal must not be touched at all.

  python3 scale_exo_coords.py mesh/clipAndRemesh_petsc.e mesh/clipAndRemesh_petsc_cm.e
  python3 scale_exo_coords.py in_mm.e out_cm.e \
      --scale-field BoundaryRadialValueNormal_x --scale-field BoundaryRadialValueNormal_y \
      --scale-field BoundaryRadialValueNormal_z

A named field is scaled by --factor as well.  The tool prints the before/after
magnitude so the change is visible in the log.
"""
from __future__ import print_function

import argparse
import ctypes
import math
import os
import shutil
import sys


from exodus_netcdf import load_netcdf, nc_check


def _var_len(lib, ncid, varid, name):
    dimid = ctypes.c_int()
    nc_check(lib, lib.nc_inq_vardimid(ncid, varid, ctypes.byref(dimid)), "nc_inq_vardimid " + name)
    ndims = ctypes.c_int()
    nc_check(lib, lib.nc_inq_varndims(ncid, varid, ctypes.byref(ndims)), "nc_inq_varndims " + name)
    dimids = (ctypes.c_int * ndims.value)()
    nc_check(lib, lib.nc_inq_vardimid(ncid, varid, dimids), "nc_inq_vardimid " + name)
    n = ctypes.c_size_t()
    nc_check(lib, lib.nc_inq_dimlen(ncid, dimids[ndims.value - 1], ctypes.byref(n)), "nc_inq_dimlen " + name)
    return int(n.value), ndims.value


def _dim_len(lib, ncid, name):
    dimid = ctypes.c_int()
    nc_check(lib, lib.nc_inq_dimid(ncid, name.encode("utf-8"), ctypes.byref(dimid)), "nc_inq_dimid " + name)
    n = ctypes.c_size_t()
    nc_check(lib, lib.nc_inq_dimlen(ncid, dimid, ctypes.byref(n)), "nc_inq_dimlen " + name)
    return int(n.value)


def nodal_variable(lib, ncid, field):
    """Exodus keeps nodal names in name_nod_var and the data in vals_nod_var<k>."""
    count, width = _dim_len(lib, ncid, "num_nod_var"), _dim_len(lib, ncid, "len_name")
    varid = ctypes.c_int()
    nc_check(lib, lib.nc_inq_varid(ncid, b"name_nod_var", ctypes.byref(varid)), "nc_inq_varid name_nod_var")
    buf = (ctypes.c_char * (count * width))()
    nc_check(lib, lib.nc_get_var_text(ncid, varid, buf), "nc_get_var_text name_nod_var")
    raw = bytes(buf)
    names = [raw[i * width:(i + 1) * width].split(b"\0", 1)[0].decode("ascii", "replace").strip()
             for i in range(count)]
    if field not in names:
        raise SystemExit("nodal variable %r not in %s" % (field, names))
    return "vals_nod_var%d" % (names.index(field) + 1)


def scale_coords(path, factor, fields=()):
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
        for field in fields:
            varname = nodal_variable(lib, ncid, field)
            varid = ctypes.c_int()
            nc_check(lib, lib.nc_inq_varid(ncid, varname.encode("utf-8"), ctypes.byref(varid)),
                     "nc_inq_varid " + varname)
            n, ndims = _var_len(lib, ncid, varid, varname)
            if ndims != 2:
                raise SystemExit("field %s has %d dimensions; expected (time_step, n)" % (field, ndims))
            arr = (ctypes.c_double * n)()
            nc_check(lib, lib.nc_get_var_double(ncid, varid, arr), "nc_get_var_double " + varname)
            finite = [abs(v) for v in arr if not math.isnan(v)]
            before = max(finite) if finite else 0.0
            for i in range(n):
                arr[i] *= factor
            nc_check(lib, lib.nc_put_var_double(ncid, varid, arr), "nc_put_var_double " + varname)
            print("  %s (in %s): n=%d  max|v| %g -> %g" % (field, varname, n, before, before * abs(factor)))
    finally:
        nc_check(lib, lib.nc_close(ncid), "nc_close")


def main(argv):
    ap = argparse.ArgumentParser(description="Scale Exodus node coordinates; normals only when named.")
    ap.add_argument("src", help="input Exodus file (mm)")
    ap.add_argument("dst", nargs="?", help="output Exodus file (default: <src>_cm.e)")
    ap.add_argument("-f", "--factor", type=float, default=0.1, help="coordinate scale factor (default 0.1)")
    ap.add_argument("--field-scale", action="append", default=[], metavar="NAME",
                    help="also multiply the nodal variable NAME by the factor (repeatable)")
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
    scale_coords(dst, args.factor, args.field_scale)
    print("Wrote %s" % dst)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

