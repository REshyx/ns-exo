# Separate offline TET4 red refinement

`red_refine.py` builds, previews and runs a separate C++/netCDF C tool. It creates
one uniformly refined fine-mesh Exodus file in a new directory. It never invokes
PETSc, creates a DM hierarchy, changes a solver or passes `-dm_refine`. The source
Exodus and the original BC files are opened for reading and preserved.

This is a **solver-input projection**, not a lossless Exodus conversion. Its
supported scope is deliberately explicit:

- Nonempty 3D TET4 blocks, with original block ID/name and block ordering.
- Every original SideSet element/face connection, ID and name. Each source
  triangle maps to four child faces, with element numbers adjusted across blocks.
- The three nodal fields named by the current BC manifest's `fields.normal`.
  Original nodes are unchanged; shared-edge midpoint values are endpoint means.
  This exactly represents the parent's piecewise affine velocity field.
- One source field time step, double-precision output and current solver int32
  mesh indexing. No `amplitude`, spatial pressure field or other field contract
  is accepted. Separately interpolating normal and amplitude would change their
  product, so that case needs a separate design.

NodeSets, unused nodal fields, side-set variables, maps and other unused source
variables are explicitly listed as omitted. Source global attributes that are
not inherited are listed too. The output regenerates standard Exodus metadata
and the selected nodal-field name table. No source data are silently described
as preserved. Source manifold/exterior completeness is not independently proved
for an arbitrary imported mesh, and no mesh repair is attempted.

The `mesh_length_unit` must be `m`, `cm` or `mm`. Coordinates are never rescaled.
The declaration is inherited into the output and a contradictory existing
`ddconf_mesh_length_unit` attribute fails. An unlabeled input's physical units
cannot be independently recovered from its coordinate values.

## Build and header-only preview

Source the selected platform environment first; Dawn's system `python3` is too
old. The commands below use its selected Python and existing libnetcdf, with no
third-party Python dependencies:

```bash
source ./dawn-env.sh
PY="${BENCH_PYTHON:-python3}"
BUILD=build/ddconf-red-refiner-UNIQUE
"$PY" experiments/ddconf/red_refine.py build --output-dir "$BUILD"

"$PY" experiments/ddconf/red_refine.py plan \
  --mesh geometry/patient/cm/clipAndRemeshFine1_cm.e \
  --bc cases/boundary/cl-paper/boundary.json \
  --driver "$BUILD/tet4-red-refine" --output Fine1-refine-plan-UNIQUE.json
```

`build` requires a fresh output directory and records compiler/version/argv,
source and binary hashes, the selected netCDF header/library and the actual
loader-selected `libnetcdf` from `ldd`. The driver must match its adjacent passing
`build.json`, current C++ source and current library hashes. `--netcdf-prefix`
and `--cxx` can select an explicit installed dependency/compiler.

`plan` reads metadata, names and IDs, without reading coordinates, connectivity
or nodal field values. Its target tetrahedron count is exact; its target node
count is unknown until unique edges are counted. No source mesh hash is claimed
from a header-only read. The manifest and referenced waveform/RC files are small
and are hashed. Existing plan files are never overwritten. A plan has
`status=planned`, `generated=false`, `passed=false`; it is not a generated result.

## Generation in a dedicated allocation

After tiny regression checks and resource review, use a dedicated generation
allocation and a new directory:

```bash
"$PY" experiments/ddconf/red_refine.py generate \
  --mesh geometry/patient/cm/clipAndRemeshFine1_cm.e \
  --bc cases/boundary/cl-paper/boundary.json \
  --driver "$BUILD/tet4-red-refine" \
  --output-dir runs/ddconf/mesh-inputs/Fine1-red-UNIQUE \
  --max-working-mb 1024 --allow-large-generation \
  --canonicalize-runtime-nonfinite
```

This is a preparation example, not evidence that this generation has run. Above
100,000 source tetrahedra the wrapper requires explicit
`--allow-large-generation` and a recognized Donau/Slurm allocation environment.
The environment is retained as an observation; it is not a memory guarantee.
`--max-working-mb` must cover the vector-payload estimate plus 25% and 64 MiB
headroom. This is a pre-allocation check, not an OS memory limit or solver-memory
admission. The `1024` above is an example to compare against the actual plan.

The implementation retains source coordinates and one source scalar field,
sorts and deduplicates packed 64-bit edge keys, then streams child connectivity
and output nodal values. It does not hold all eight-times-larger connectivity or
Python objects for all new nodes. With `T` source tetrahedra, `N` source nodes,
`S` source side faces and chunk size `C`, the planned vector payload is:

```
48 T + 32 N + 48 S + 256 C bytes
```

The edge-key vector reserves `6T` entries and does not duplicate itself while
deduplicating. Search uses the sorted unique keys. The central octahedron uses
the shortest of its three diagonals, with a deterministic local-order tie break;
all outer face subdivisions are independent of that choice. Every child must
have positive determinant and one eighth of its parent's absolute volume within
the declared floating-point tolerance. Negative source orientations are counted
and children reoriented. Every source SideSet entry must map to exactly four
child faces. Invalid/duplicate SideSet faces or degenerate/nonfinite data fail.

The output contains `mesh.e`, `construction.json`, `generation.log`,
`receipt.json` and a copied `boundary/` closure. The JSON, fallback/inlet
waveforms and RC CSV are copied byte for byte with their relative paths and
checked hashes. Referenced source symlinks are resolved for reading; output
files are copies. The initial scope accepts relative closure paths inside the
manifest directory, rather than relocating a manifest with `../` or absolute
references. Source mesh/closure hashes are checked again after generation.

Failure retains the new output directory, logs, failed receipt and any partial
mesh. A partial mesh is not accepted. Existing directories, meshes and reports
are never overwritten. A construction pass remains explicitly separate from
numerical acceptance.

## Explicit runtime-compatible nonfinite policy

The default remains strict: any nonfinite selected source field value fails.
The optional `--canonicalize-runtime-nonfinite` flag first forms the existing
runtime-effective nodal field `isfinite(value) ? value : 0`, then prolongs that
field by P1 endpoint averaging. This follows `BcDataReadExodusLocal` in
`src/common/bc_data.cxx`; the reference source hash and policy are recorded.
It does not separately interpolate an amplitude or change a waveform.

Every `generate`, in either mode, first runs a strict source-inlet audit over
every original inlet node and its global coordinate matches. A nonfinite raw
inlet value fails **both** modes before any output mesh is created. No inlet
value is repaired. The passing audit and sorted protected inlet-node list are
saved and hashed. In opt-in mode C++ additionally protects those node IDs during
field loading, and records per-field NaN/positive-Inf/negative-Inf replacement
counts and up to 20 original node IDs. The input, raw fields and BC closure are
unchanged. The original coordinates and finite nodal values are preserved;
nonfinite off-inlet values become the zeros already used by the runtime reader.
The additional protected-ID memory allowance is conservatively 8,000,000 bytes.

The original strict Fine1 generation on 2026-11-19 was retained as a failure,
rather than accepted after changing a threshold. A bounded full-field audit
found, in each of the three normal fields, 455 finite inlet nodes and 1,010,340
NaNs: 466,450 other-boundary nodes and 543,890 interior nodes. There were no
infinities and no nonfinite inlet values. The source SHA256 was
`25105276ea61fc739a0268863047d5fab0bf29a67aad16ef8e6f191dcfe198b1`.
This is an input-data observation, not a PDE result. An opt-in retry uses a new
generator commit/driver/output directory and preserves the strict failure.

## Checks and the Fine1 planning count

```bash
"$PY" verify/check-ddconf-red-refine.py
```

This actually compiles C++ and uses the installed netCDF C library. A tiny
two-block unit box is refined from 6 to 48 tetrahedra and from 8 to 27 shared
nodes. The check independently verifies every exterior face label, positive
volume and total volume, three analytic affine fields at every output node,
inlet flux and divergence-theorem total flux. Both separate and compact Exodus
coordinate/field layouts are tested. It also checks exact BC closure copies,
generated-mesh inlet self-coverage, rejection of querying new midpoints against
the old BC mesh, unit conflicts, amplitude, low-memory and degenerate failures,
and no-overwrite behavior.
An independent reader also opens the output through the installed Exodus C API
used by the solver, and reads its blocks, SideSets, coordinates and nodal fields.
Extra fixtures prove that off-inlet NaN/Inf fails by default, explicit
canonicalization equals an independent runtime-zero parent-P1 field (including
boundary flux), and raw inlet NaN/Inf fails in both modes.

One level of Fine1 refinement plans **37,563,960** tetrahedra from the existing
4,695,495. The source has 1,010,795 nodes. No large mesh is generated by the test
or by `plan`; actual new nodes and actual free DOFs remain unknown. The report
distinguishes `4N_new` nominal P1-P1 unknowns before constraints from the actual
free-DOF count, which must be measured with the selected solver discretization.
No node/DOF superiority over Liu is inferred from the tetrahedron factor alone.
Uniform refinement increases resolution, and does not add anatomical branches
or independently establish greater geometric complexity.

A header-only Dawn check on 2026-11-19 found 933,810 source side faces, planning
3,735,240 output side faces. At the default chunk size, the current planned
vector payload is 319,329,296 bytes; the declared budget check including its
headroom is 466,270,484 bytes. The unknown unique-edge count gives a loose output
array-payload interval of 679,423,440--2,031,726,000 bytes, excluding metadata and
filesystem/library overhead. These are plans, not measured generation RSS or
output size. `plan` produces the corresponding machine-readable fields from
the selected real input.

Before E3/E5, audit the exported mesh against its own BC source with
`input_audit.py --check-inlets`, measure resource use and solver free DOFs, and
run correctness checks. Select the hand/centerline/ParMMG coarse mesh explicitly
and recheck its transfer relation. A fine mesh generated offline contains no
embedded coarse DM; nesting with its original input does not establish the
relationship to a separately generated hand coarse space.
