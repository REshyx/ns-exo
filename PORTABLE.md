# ns-exo source and geometry bundle

This bundle contains the FEM/FVM application sources, production recipes,
Exodus meshes, centerlines, boundary manifests and waveform tables.
Input files and symbolic links resolve inside the extracted directory.
The patient inputs retain their separate millimetre and centimetre copies.
No coordinates, fields, side sets or numerical recipe parameters are changed.

The archive omits PETSc/MPI binaries, compiled applications and the Dawn
baseline/run history. Build the applications against a compatible PETSc
installation on the destination machine. The reference PETSc commit,
source changes and configure options are in `config/petsc/`.
The source uses C++20 and Jansson for boundary JSON.
Recipes also require the PETSc optional packages they select.

## Extract and check

```bash
tar -xzf ns-exo-source-inputs-20261119.tar.gz
cd ns-exo
sha256sum -c PACKAGE.sha256
python3 tools/check-inputs.py
```

## Build

For a configured PETSc source tree:

```bash
export PETSC_DIR=/path/to/petsc
export PETSC_ARCH=your-configured-arch
source ./dawn-env.sh
make -j2 ns_fem ns_fvm
```

For an installed PETSc prefix, set `PETSC_ARCH=""`.
`NS_EXO_PETSC_DIR` and `NS_EXO_PETSC_ARCH` explicitly override
the dependency chosen by the environment helper.
On Dawn, the full project continues to select its frozen PETSc by default.
The GCC 11 location is used when available; other machines use their
configured compiler and MPI. Set `DAWN_GCC_ROOT` to select another
GCC toolchain when needed.

## Geometry layout

```text
geometry/
  patient/mm/       Original patient meshes and centerline in millimetres
  patient/cm/       Patient meshes and centerline in centimetres
  round-tube/       Original round-tube Exodus mesh, native units
  y30/              Fine, coarse-on, coarse-off, coarse-off-matched and graph
  y65/              Fine, coarse-on, coarse-off, coarse-off-matched and graph
  generators/       Original synthetic bifurcation generator
  catalog.json      Content hashes, units and source provenance
cases/
  inputs.json       Case-to-mesh, graph and boundary manifest mapping
  boundary/         Local boundary manifests, inlet waveforms and outlet tables
```

Files ending in `_petsc.e` are the PETSc-readable tetrahedral inputs.
The patient directory also retains the supplied source/alternative meshes
under their original names. The geometry catalog identifies all copies.
The synthetic generator requires its original Gmsh, NumPy and netCDF4
dependencies; the already generated meshes are included.

## Run

From a category directory, use the original recipe name:

```bash
cd recipes/work5-FVM/08_fieldsplit
sbatch run.job schur_amg
# Or directly: ./run.sh schur_amg 8
```

The category Slurm scripts use the submission directory.
Submit them after changing to their category; cluster-specific partition,
account and resource requests remain the original Dawn settings.
Work7 launchers run from the project root:

```bash
BENCH_CASE=y30 sbatch -n 4 --ntasks-per-node=4 recipes/work7/run.job centerline
```

To select another synthetic 3D coarse mesh:

```bash
BENCH_CASE=y30 BENCH_HAND_MESH="$PWD/geometry/y30/coarse-off-matched.e" \
  sbatch -n 4 --ntasks-per-node=4 recipes/work7/run.job hand
```

To build another source-and-input archive:

```bash
python3 tools/package.py
```

The package retains current solver behavior. Previous functional audit
limitations, including the historic Work5 Stokes formula and incomplete
long-transient validation, are unaffected by moving the inputs.


## Work5 overlap / locate presets

The 18 original groups, including layer overlap, balancing/recutting,
serial-first ParMETIS/wrap, coarse-boundary removal and hand-mesh wrap,
are under recipes/work5/11_overlap_locate. Each group accepts the original
_probe, unsuffixed one-step, _s60 and _dt01 forms. There are 72 named
forms. The default is base_f1c1_probe. See the category README,
recipes.tsv and verification.json for parameters and validation scope.

After building ns_fem, change into recipes/work5/11_overlap_locate and
submit sbatch run.job base_f1c1_probe. The original 30-rank resource
default and optional leading -- separator are retained. Longer modes
are available on demand; this migration checks selected probes and bounded
solves rather than running every 60/100-step combination.


## Remaining centerline workflows and mesh tools

The 8 Work5 category-12 names, 3 work6-handVScl names and 7
work6-centerline-repro names now launch the shared ns_fem. See
recipes/centerline-presets.json and centerline-presets.tsv for names,
ordered parameters and interface translations. The Work6 profiles share
centerline-common.sh while retaining their separate Jacobian, time-step and
convergence controls. Submit from each category using its original job name.
The repro one-step job applies step/VTK defaults before caller overrides.
The handVScl onestep-named job preserves its original parameter behavior:
it changes the allocation time but does not itself force a single TS step.

From the project root, submit recipes/work7/hand-study/paired-3d.job with
the target edge size (for example 0.1135), or bifurcation.job with y30, y65
or a generated case directory. STUDY_VARIANT selects one of asm, coarse-off,
coarse-off-matched, coarse-on and centerline. BENCH_PHASE and trailing PETSc
options select transient controls. The jobs snapshot the binary and launchers,
record input hashes, run variants sequentially on the allocated node and
collect variant-aware CSVs. See recipes/work7/hand-study/README.md.

The Exodus TET4 and coordinate-scaling utilities are under tools/, sharing
one portable libnetcdf loader. See tools/README.md for their unchanged CLI
forms, units and examples. The bifurcation generator now also writes
boundary.json and outlets.csv; its meshing algorithm and frozen meshes
are unchanged. BENCH_PROJECT and BENCH_BC_CONFIG let the common benchmark
launcher reuse the project dependency environment and explicit boundary
selection when launched from a snapshot.

The current corrected centerline model remains the default. The historical
Work5 matrix and old visualization website are intentionally excluded.
This batch checked syntax, paths, tool help, 72 ordered centerline launch
comparisons and 34 recording-stub study commands. No MPI numerical solver,
baseline simulation or long-run job was launched. Solver sources and binaries
are unchanged. Previous numerical baselines retain their original scope;
this batch makes no additional numerical equivalence or convergence claim.
