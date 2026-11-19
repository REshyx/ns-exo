#!/usr/bin/env python3
"""Copy an IOSS tetra4 Exodus to a PETSc-readable TET4 Exodus.

Normalize the first tetrahedral block elem_type for the reference PETSc Exodus reader.
IOSS writes tetra4. Connectivity, side sets, and nodal fields are left unchanged.

  python3 exo_tet4_petsc.py clipAndRemeshCourse.e clipAndRemeshCourse_petsc.e
"""
from __future__ import print_function

import argparse
import ctypes
import os
import shutil
import sys


from exodus_netcdf import load_netcdf, nc_check


def get_att_text(lib, ncid, varid, name):
    NC_CHAR = 2
    atype = ctypes.c_int()
    alen = ctypes.c_size_t()
    nc_check(lib, lib.nc_inq_att(ncid, varid, name, ctypes.byref(atype), ctypes.byref(alen)),
             "nc_inq_att " + name.decode())
    buf = ctypes.create_string_buffer(int(alen.value) + 1)
    nc_check(lib, lib.nc_get_att_text(ncid, varid, name, buf), "nc_get_att_text " + name.decode())
    return buf.value.decode("ascii", "replace")


def set_elem_type(path, new_type="TET4"):
    NC_WRITE = 1
    lib = load_netcdf()
    ncid = ctypes.c_int()
    nc_check(lib, lib.nc_open(path.encode("utf-8"), NC_WRITE, ctypes.byref(ncid)), "nc_open " + path)
    try:
        varid = ctypes.c_int()
        nc_check(lib, lib.nc_inq_varid(ncid, b"connect1", ctypes.byref(varid)), "nc_inq_varid connect1")
        old = get_att_text(lib, ncid, varid, b"elem_type")
        payload = new_type.encode("ascii")
        nc_check(lib, lib.nc_put_att_text(ncid, varid, b"elem_type", len(payload), payload),
                 "nc_put_att_text elem_type")
        print("  connect1:elem_type  %r -> %r" % (old, new_type))
    finally:
        nc_check(lib, lib.nc_close(ncid), "nc_close")


def dump_char_rows(lib, ncid, varname):
    varid = ctypes.c_int()
    rc = lib.nc_inq_varid(ncid, varname, ctypes.byref(varid))
    if rc != 0:
        print("  %s: (missing)" % varname.decode())
        return
    ndims = ctypes.c_int()
    dimids = (ctypes.c_int * 4)()
    nc_check(lib, lib.nc_inq_varndims(ncid, varid, ctypes.byref(ndims)), "nc_inq_varndims")
    nc_check(lib, lib.nc_inq_vardimid(ncid, varid, dimids), "nc_inq_vardimid")
    lens = []
    for i in range(ndims.value):
        n = ctypes.c_size_t()
        nc_check(lib, lib.nc_inq_dimlen(ncid, dimids[i], ctypes.byref(n)), "nc_inq_dimlen")
        lens.append(int(n.value))
    nrec, width = lens[0], lens[1]
    buf = (ctypes.c_char * (nrec * width))()
    nc_check(lib, lib.nc_get_var_text(ncid, varid, buf), "nc_get_var_text " + varname.decode())
    raw = bytes(buf)
    print("  %s:" % varname.decode())
    for i in range(nrec):
        row = raw[i * width:(i + 1) * width].split(b"\0", 1)[0].decode("ascii", "replace").strip()
        print("    [%d] %s" % (i, row))


def dump_ints(lib, ncid, varname):
    varid = ctypes.c_int()
    rc = lib.nc_inq_varid(ncid, varname, ctypes.byref(varid))
    if rc != 0:
        print("  %s: (missing)" % varname.decode())
        return
    dimid = ctypes.c_int()
    nc_check(lib, lib.nc_inq_vardimid(ncid, varid, ctypes.byref(dimid)), "nc_inq_vardimid")
    n = ctypes.c_size_t()
    nc_check(lib, lib.nc_inq_dimlen(ncid, dimid, ctypes.byref(n)), "nc_inq_dimlen")
    n = int(n.value)
    arr = (ctypes.c_int * n)()
    nc_check(lib, lib.nc_get_var_int(ncid, varid, arr), "nc_get_var_int")
    print("  %s: %s" % (varname.decode(), list(arr)))


def dump_coord_span(lib, ncid):
    for name in (b"coordx", b"coordy", b"coordz"):
        varid = ctypes.c_int()
        nc_check(lib, lib.nc_inq_varid(ncid, name, ctypes.byref(varid)), "nc_inq_varid")
        dimid = ctypes.c_int()
        nc_check(lib, lib.nc_inq_vardimid(ncid, varid, ctypes.byref(dimid)), "nc_inq_vardimid")
        n = ctypes.c_size_t()
        nc_check(lib, lib.nc_inq_dimlen(ncid, dimid, ctypes.byref(n)), "nc_inq_dimlen")
        n = int(n.value)
        arr = (ctypes.c_double * n)()
        nc_check(lib, lib.nc_get_var_double(ncid, varid, arr), "nc_get_var_double")
        lo = hi = arr[0]
        for i in range(1, n):
            if arr[i] < lo:
                lo = arr[i]
            if arr[i] > hi:
                hi = arr[i]
        print("  %s: n=%d  [%g, %g]  span=%g" % (name.decode(), n, lo, hi, hi - lo))


def dump_mesh(path, label):
    NC_NOWRITE = 0
    lib = load_netcdf()
    ncid = ctypes.c_int()
    nc_check(lib, lib.nc_open(path.encode("utf-8"), NC_NOWRITE, ctypes.byref(ncid)), "nc_open " + path)
    print("%s %s" % (label, path))
    try:
        varid = ctypes.c_int()
        nc_check(lib, lib.nc_inq_varid(ncid, b"connect1", ctypes.byref(varid)), "nc_inq_varid connect1")
        print("  connect1:elem_type = %r" % get_att_text(lib, ncid, varid, b"elem_type"))
        dump_coord_span(lib, ncid)
        dump_ints(lib, ncid, b"ss_prop1")
        dump_char_rows(lib, ncid, b"ss_names")
        dump_char_rows(lib, ncid, b"name_nod_var")
    finally:
        nc_check(lib, lib.nc_close(ncid), "nc_close")


def main(argv):
    ap = argparse.ArgumentParser(description="Rewrite IOSS tetra4 -> PETSc TET4; copy other arrays as-is.")
    ap.add_argument("src")
    ap.add_argument("dst", nargs="?")
    ap.add_argument("--dump-only", action="store_true")
    args = ap.parse_args(argv)
    src = os.path.abspath(args.src)
    if not os.path.isfile(src):
        raise SystemExit("missing input mesh: %s" % src)
    if args.dump_only:
        dump_mesh(src, "DUMP")
        return 0
    if args.dst:
        dst = os.path.abspath(args.dst)
    else:
        root, ext = os.path.splitext(src)
        dst = root + "_petsc" + (ext if ext else ".e")
    if os.path.abspath(dst) == src:
        raise SystemExit("refusing to overwrite the source mesh")
    print("Copy %s -> %s" % (src, dst))
    shutil.copy2(src, dst)
    set_elem_type(dst, "TET4")
    dump_mesh(dst, "WROTE")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
