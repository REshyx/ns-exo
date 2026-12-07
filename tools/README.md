# Exodus input tools

Source dawn-env.sh first so PETSC_DIR/PETSC_ARCH identify the selected PETSc
and libnetcdf. Both tools use only Python's standard library and libnetcdf;
the shared exodus_netcdf.py also supports the system libnetcdf lookup.

```bash
"$BENCH_PYTHON" tools/exo_tet4_petsc.py input.e output_petsc.e
"$BENCH_PYTHON" tools/exo_tet4_petsc.py input.e --dump-only
"$BENCH_PYTHON" tools/scale_exo_coords.py input_mm.e output_cm.e --factor 0.1
```

The first tool retains the original first-block TET4 normalization and mesh
metadata dump. The second copies then scales coordx/coordy/coordz, retaining
connectivity, side sets and nodal fields. Both refuse an identical source and
destination path. Coordinate scaling does not scale inlet vectors, centerline
graphs or physical parameters: supply these consistently in the chosen units.
Keep experiment outputs separate from the frozen geometry inputs.

The synthetic bifurcation generator is under geometry/generators/bifurcation.py.
It requires Gmsh, NumPy and netCDF4, and writes the unified boundary inputs.
Only syntax, help and path checks were requested for this tool migration.

## VTKHDF export

Primary path -- in-solver, per-vertex values never touch the disk:

    srun -n 1024 ./ns_fem ... -vtkhdf_file <out.vtkhdf> -checkpoint_dir <ckpt dir>

* reads every ckpt_*.bin under -checkpoint_dir, writes ONE VTKHDF time series
  (UnstructuredGrid, float32, ~173 MB per step;
  Type/Version=[2,0] layout with Steps/PointOffsets, readable by ParaView 6);
* Dirichlet values (inlet profile, wall 0) are inserted with
  DMPlexInsertBoundaryValues before the vertices are read, so the inlet is not
  zero -- the checkpoints do not contain those dofs;
* needs the same rank count as the checkpoints (1024 here) and one allocation.

Fallback without MPI -- tools/ckpt2vtkhdf_serial.py:

    python ckpt2vtkhdf_serial.py -layout <layout dir> -ckpt <ckpt dir> -o out.vtkhdf

* one process, no queue, ~20 min for 480 frames;
* needs a one-off `-dump_layout` dump (mesh coordinates/connectivity/pid,
  written once by the solver on the same partition);
* reproduces the solver's per-vertex values, and fills the inlet from
  tools/inlet_profile_wholebody.npz (682 inlet vertices x 80 phases, extracted
  from a validated in-solver export; the checkpoints carry no boundary dofs);
  writes VTKHDF v2, like the in-solver export.

Removed 2026-12: -dump_values / -dump_list and tools/ckpt2vtkhdf.cxx.  They
wrote 347 MB per step to disk (166 GB for 480 frames) and are superseded by
-vtkhdf_file.  -dump_layout is kept: it is the fallback's mesh input.

Per-step inlet sidecar: every checkpoint now also writes the Dirichlet inlet
values the solver inserts at its owned inlet vertices, base64-encoded into
ckpt_NNNNNN.json as "inlet" (~35 KB/step):
    int32 nranks | int32 count[nranks] | per rank: count * (pid, vx, vy, vz) doubles
ckpt2vtkhdf_serial.py uses it per frame (exact); without it the converter falls
back to tools/inlet_profile_wholebody.npz (80 phases, 0.04% flux error).
