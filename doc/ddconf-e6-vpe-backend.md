# E6 route-A V/P/E backend

`experiments/ddconf/construct.py` is a construction-only entry. It freezes the
complete labelled exterior of `geometry/y30/fine.e` or `geometry/y65/fine.e`,
retains its original surface vertices and three nodal BC components, and replaces
the old interior vertices with a prescribed small budget. It does not modify the
fine mesh, solver, catalog, or any formal input manifest.

The first matrix is `y30,y65 × K=32,64 × V,P,E`, seed offset 0, background B empty.
V samples the fine tetrahedra by volume CDF with deterministic Halton candidates
and exponential simplex weights. P samples the graph junction and three branches
by arc length, with terminal retreat equal to one quarter of terminal radius. E
reads the very same ordered P point file and adds only its internal segments.
All methods use the identical marked PLC, insertion order convention, pinned
TetGen 1.6 library, and `pYQzS0O0` switches.

`S0` and `O0` are recorded switches, not proof of immobility or a claim that the
post optimizer was bypassed. Acceptance requires an exact float64 coordinate
bijection (only signed zero normalized), no additional/lost/unused points, every
prescribed surface triangle and marker unchanged, oriented face incidence 1/2,
positive nondegenerate tetrahedra, and volume agreement. Coarse centroids are also
located in the original fine mesh without projection. PLC triangle intersections,
point/segment containment and nonadjacent segment intersections are checked at a
recorded scale-dependent tolerance; this is not an exact-arithmetic kernel.

E requires every adjacent prescribed segment to be an actual tetrahedral mesh
edge. P reports how many of those edges already exist. The mechanism receipt
reports changed edges and tetrahedra, including a valid zero-effect result.
Quality distributions retain slivers instead of selecting a winner. Output
`coarse.e` is reopened through libnetcdf; coordinates, TET4 connectivity, every
`(elem,side) → marker`, original side-set names, units and all nodal-field values
are compared. Complete boundary JSON/waveform/RC CSV bytes are copied and hashed.
Inlet static profile flux is compared before/after; no time accuracy is claimed.

Every group writes `construction.json`, including failures. `generation_passed`
is distinct from `fe_admission_passed=null` and `solve_passed=null`. Reported
`4*N - 3*|inlet∪wall|` is an input-derived P1 prediction; actual PETSc coarse DOF
remains null until a separate mesh-phase experiment. A found scalar P1 hat-function
non-affinity witness establishes one geometric nonnestedness example, not a
transfer or PDE gate. A bounded search finding no witness is reported as unknown.

## Commands

Source the site environment before using libnetcdf. The driver has its own fresh
build directory and is never substituted for an old formal solver binary.

```bash
source /home/share/nsls_chenrl/ns-exo-port-20261119/jobs/szcs-env.sh
python3 -B experiments/ddconf/construct.py build \
  --tetgen-dir /home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-deps-20261119/TetGen-1.6.0 \
  --output build/e6-tetgen-001
python3 -B verify/check-ddconf-e6.py --netcdf
python3 -B experiments/ddconf/construct.py inspect-plc \
  --root "$PWD" --cases y30 y65 --output runs/ddconf/e6/inspect-001
python3 -B experiments/ddconf/construct.py plan \
  --driver "$PWD/build/e6-tetgen-001/e6_tetgen_driver" \
  --root "$PWD" --output runs/ddconf/e6/formal-plan-001 \
  --total-timeout 1800 --child-timeout 120 --require-allocation
```

`plan` saves the exact argv and twelve ordered rows; it does not generate a mesh.
The complete first matrix is run once in a bounded single-core allocation, with
`OMP_NUM_THREADS=OPENBLAS_NUM_THREADS=MKL_NUM_THREADS=1`. ROOT reviews and submits
that batch. `--require-allocation` requires a real scheduler identity, exactly one
CPU in the process affinity, clean constructor source and the fixed twelve-row
matrix. No automatic policy fallback, hidden seed search, overwriting or retry is
performed. Login-node smoke uses a separate output and is explicitly unsuitable
for conference construction-time comparisons. Child process cleanup follows the
reviewed PID/start-time descendant tracker across session boundaries.

The build receipt pins external TetGen source/header/library, adapter source,
compiler command/version, binary and actual dynamic libraries. Run receipts pin
all constructor/helper sources, loaded netCDF and dependencies, original fine and
graph/BC closure, hardware location/affinity, point/segment tables, backend output,
and separated stage wall/CPU and process-HWM observations. HWM fields are process
high-water marks with the stated lifetime, not stage-specific allocation deltas.

## Limits and follow-up

This first implementation accepts only small connected y30/y65 TET4 cases and the
three-arm graph format. It rejects rather than repairs nonfinite fields, unsafe
segments, extra Steiner points or changed surface facets. It is not a general
surface simplifier or adaptive quality mesher. Patient route B and ordinary-volume
seed robustness are separate future recipes. Same-domain serial/distributed
transfer, constrained coarse DOF, frozen-system correction, setup cost and PDE
convergence all need new experiments after these construction receipts.
