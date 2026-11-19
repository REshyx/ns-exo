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
