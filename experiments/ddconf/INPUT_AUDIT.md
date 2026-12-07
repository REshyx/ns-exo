# Read only input and replicated boundary memory preflight

`input_audit.py` reads Exodus through the existing libnetcdf loader using only
Python's standard library and ctypes. It opens inputs with `NC_NOWRITE` and never
changes geometry, nodal fields, interpolation policy, source inputs or a solver.

## Header and complete inlet checks

```bash
"${BENCH_PYTHON:-python3}" experiments/ddconf/input_audit.py \
  --mesh geometry/patient/cm/clipAndRemeshFine1_cm.e \
  --bc cases/boundary/cl-paper/boundary.json \
  --ranks 512 --ranks-per-node 512 --node-memory-mb 524288
```

The default is a header-only inspection: dimensions, block types/counts,
side-set IDs/names/counts, nodal field names and boundary bindings. It does not
read coordinates, connectivity or volume nodal arrays. Inlet coverage remains
`unknown` and the top-level status is `incomplete`, never passed from metadata
alone. PETSc type sizes are inferred from the selected `petscconf.h`; an explicit
`--petsc-config`, `--real-bytes`, or `--int-bytes` can identify another build.
Unknown sizes remain unknown.

Add `--check-inlets` to read every actual inlet face and node, rather than the
solver's rank-zero first-20-vertices diagnostic. All TET4 blocks and the Exodus
face order are respected. The audit reads only the needed connectivity and
profile entries. It streams the source coordinate arrays in bounded chunks,
without keeping the full-volume coordinates in memory. This gives the real
global bounding box and detects a conflicting coordinate duplicate outside
the inlet patch, which the solver's global node sampler could otherwise select.

```bash
"${BENCH_PYTHON:-python3}" experiments/ddconf/input_audit.py \
  --mesh source.e --target-mesh candidate-refined.e --bc boundary.json \
  --check-inlets --ranks 512 --ranks-per-node 512 \
  --node-memory-mb 524288 --output input-preflight-unique.json
```

`--target-mesh` models querying another mesh's inlet vertices against the original
boundary sample coordinates, including a proposed refinement of an existing DM.
Every queried coordinate must have an exact source match in the expected inlet,
with finite, unambiguous source profile data. Nearest-node tolerance is never
reported as an exact match. A new edge midpoint absent from the old Exodus is
therefore detected. Without `--target-mesh`, every source inlet is checked against
itself, including finite-field and global-coordinate-duplicate checks.

This is a coverage test, not an interpolator or a proof of physical profile
accuracy. A newly exported mesh with correctly transferred fields should be
audited as its own BC source, and its parent-field/flux accuracy must be validated
independently. Zero inlet vectors are counted; they are not automatically errors,
since patch-rim zeros or a physical zero profile can be legitimate.

Peak single-read values and per-variable read counts are included in the JSON.
`--chunk-size` bounds each data read and `--max-boundary-nodes` bounds retained
boundary/global-match candidates. An exceeded bound fails the audit rather than
silently sampling fewer inlet nodes. Existing output files are not overwritten.

## Exact payload and resource scope

For `N` Exodus nodes, dimension `D`, `R=sizeof(PetscReal)` and
`I=sizeof(PetscInt)`, the current implementation allocates on every MPI rank:

- Coordinates and normals plus speed and pressure: `(2D+2) N R` bytes.
- Search-grid next pointers: `N I` bytes.
- Search-grid heads: `gridNx gridNy gridNz I` bytes.
- Inlet/wall/outlet ID arrays and loaded waveform arrays, counted separately.

Speed and pressure arrays are allocated even when the selected boundary model
uses constant values. Complete coordinate streaming gives the exact grid-head
count from the current `BcDataBuildGrid` formula. Header-only mode reports a
conservative grid-head interval and does not invent a bounding box. Root's
three coordinate vectors and temporary nodal field add approximately `32N`
bytes while reading in 3D double precision; this is a separate transient payload.

These numbers are exact requested array payloads when type sizes and bounding
box are known. They omit C++ struct padding, allocator overhead, Exodus internals,
DMPlex, matrices, factors, Krylov vectors and all other solver memory. Whole-job
admission is always separately marked `unknown`/false. A scoped preflight pass
only establishes inlet integrity and that these BC arrays fit the declared
budget; it never establishes that the entire simulation fits or scales.

The per-node budget must be explicitly supplied through `--node-memory-mb` and
the packing through `--ranks-per-node`. No budget is inferred from login-node
`MemAvailable`. Affinity, allocation environment, `/proc/meminfo` and readable
cgroup files are retained as observations, not promoted to a per-node job limit.
Exit codes are 0 for the scoped preflight pass, 1 for failure and 3 for incomplete.

## Minimal next large mesh route

Do not pass `-dm_refine` to a nominal RAS study as an input-generation shortcut:
`CreateMesh` can retain a coarse DM and `Run` can attach a coarse PC implicitly.
The independent prototype route is offline TET4 red-refinement into a new Exodus
input, with shared-edge midpoint deduplication, positive child tetrahedra,
original side-set IDs mapped to child faces, and current three-component inlet
values transferred by parent P1 interpolation. It must not alter the source or
change the runtime boundary sampler.
The standalone tool and its exact supported projection scope are documented in
[RED_REFINE.md](RED_REFINE.md); its tiny real-netCDF/Exodus regressions do not
generate a large mesh or establish PDE correctness.

One uniform 1-to-8 refinement of the existing 4,695,495-tetrahedron Fine1 input
would give 37,563,960 tetrahedra. This is a planning count, not a generated result;
actual node count, free DOFs, footprint and solve outcome must be measured. The
first implementation should support the current no-amplitude boundary manifest,
because separately interpolating normal and amplitude does not preserve their
product. General adaptive refinement is outside this first tool.

Before a large generation, validate a tiny fixture's child orientation, total
volume, complete boundary labels, independent coordinate fields and inlet flux.
Then use a dedicated generation allocation and a new output path. Re-audit the
new Exodus as its own BC source and run numerical correctness checks before
using it in E3/E5. No large generation is performed by this preflight tool.
