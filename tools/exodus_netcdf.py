"""Shared libnetcdf loader for the standalone Exodus mesh tools."""
import ctypes
import ctypes.util
import os


def load_netcdf():
    candidates = []
    petsc_dir = os.environ.get('PETSC_DIR')
    if petsc_dir:
        candidates.append(os.path.join(petsc_dir, os.environ.get('PETSC_ARCH', ''), 'lib', 'libnetcdf.so'))
    found = ctypes.util.find_library('netcdf')
    if found:
        candidates.append(found)
    candidates.append('libnetcdf.so')
    last = None
    for path in candidates:
        try:
            return ctypes.CDLL(path)
        except OSError as exc:
            last = exc
    raise SystemExit('Could not load libnetcdf; source dawn-env.sh or set PETSC_DIR/PETSC_ARCH: %s' % last)


def nc_check(lib, rc, what):
    if rc == 0:
        return
    lib.nc_strerror.restype = ctypes.c_char_p
    raise RuntimeError('%s: %s (rc=%s)' % (what, lib.nc_strerror(rc), rc))
