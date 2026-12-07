# E0–E2 development evidence, 2026-11-19

This is a debugging/pilot record. These runs were created from the new ns-exo
code and generated inputs; no work* measurements are imported. They do not
replace the campaign's required source/PETSc/binary build receipt and formal
reruns after integration. The small pilots establish bounded claims only.

All remote paths below are relative to:

`/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-agent-numerics-20261119/`

## E0: independent manufactured core FEM pilot

Fresh Donau jobs 2180363, 2180364 and 2180365 used respectively 1 rank/1 node,
2 ranks/1 node and 4 ranks/2 nodes, with observed PMIx rank placement. The
compiled `ns_fem_owned` was built from `293c669`:

`sha256 dba8aa2d9c179aaffab8081d5189abf225430ff941ac6324dee16de9124fe3ef`

Each run used the analytic inlet and `p=1-x` manufactured solution at n=3 and
n=5, P2-P1 without stabilization, nu=0.1, direct MUMPS Newton solves. All
predeclared error/flux/Jacobian and refinement gates passed.

| Quantity | n=3 | n=5 |
|---|---:|---:|
| Global owned tetrahedra | 162 | 750 |
| Velocity L2 error | 5.6143329755e-4 | 1.2587851098e-4 |
| Pressure L2 error | 3.6335806924e-4 | 5.8740043039e-5 |
| Outlet flux relative error against 1/36 | 0.00308642 | 0.0004 |
| Velocity L2 observed order | — | 2.92698 |

Boundary flux balance was below 4e-16; directional finite-difference/Jacobian
relative discrepancies were 2.0e-8 to 5.3e-8. Owned-cell error integration
agreed across all three MPI layouts. The five-vector coordinate/component
exports were independently reordered and compared by `compare_dofs.py`:
maximum velocity difference below 1.1e-16, pressure difference below 1.34e-15.

Evidence: `runs/ddconf/e0-owned-np{1,2,4}/result.json`, raw logs, commands,
inputs, binary solution and physical-DOF exports; cross-layout receipts are
`runs/ddconf/e0-owned-cross-np-n{3,5}.json`.

The earlier pinned PETSc `DMComputeL2FieldDiff_Plex` loops over all local
cells and overcounts halo cells. The opt-in ns-exo MMS report now integrates
only point-SF cell owners. This correction is essential before interpreting
parallel error norms.

This establishes the steady quartic-velocity/linear-pressure core check.
It does not yet establish transient/BDF convergence, independent Windkessel
ODE accuracy, or accuracy of the production P1-P1 stabilization.

Fresh job 2180373 additionally compared the previous and corrected pressure
field metadata in six small production frozen-system runs: traction,
pressure-Dirichlet and RC, before and after removing the exact-nullspace hint.
All six rank-placement and true-residual checks passed. The full Jacobian
action on `(u=0,p=1)` was nonzero (norm 0.222222 for traction/RC and 0.157190
for Dirichlet), and every exact Schur complement rejected a constant null
mode. The pressure block alone had a constant null mode for traction/RC.
The correction changed field hint 1 to 0; each model retained identical RHS,
Jacobian probe and linear true residual (relative residual below 1.1e-14).
Evidence is `runs/ddconf/pressure-nullspace-ab/`, including six logs and
platform receipts. The new `suite.py e0-nullspace` entry replays the corrected
production diagnostic; it remains separate from RC ODE/time accuracy.

## E1: actual TetGen point/segment and surface-marker controls

`runs/ddconf/e1-surface-audit/result.json` passed using the pinned, externally
built TetGen 1.6 adapter. It records driver/header/library/source identities,
all generated input/output hashes, mesh quality and volume, the actual output
surface facets and their markers, and Exodus files with boundary labels.

The three box variants use ordinary interior points, additional centerline
points, and the same point set plus four centerline edges. Those four edges
happened to exist even without constraints, so they alone are insufficient
to demonstrate constraint activation. A required independent triangular-
bipyramid control lacks the axial edge without its constraint and recovers
it with the same points when constrained. That negative control passed.

This demonstrates reproducible construction and edge recovery on a small
PLC. Patient geometry, meshing cost/quality tradeoffs, coarse-space efficacy
and the situations in which centerline constraints improve results remain
new experiments.

## E2: a real parallel transfer failure, still blocking solver rankings

The independent fine n=7/coarse n=3 meshes pass the admissible constant and
affine pressure checks in serial (job 2180212), including the optional
unconstrained-coarse affine velocity diagnostic. The same fixture on
4 ranks/2 nodes fails despite zero owned-vertex location misses and zero
wrap centroid/interface misses. Geometric coverage is insufficient evidence
for a correct interpolation matrix.

Job 2180331 compared the original path with the first owner-row filter using
the same binary, inputs and allocation. Original pressure constant error was
2, affine error 4.238095. The first filter reduced constant error to roundoff,
but affine pressure error remained 1.333333 and affine velocity error
0.666667. It is therefore an incomplete repair and is not accepted.

Evidence: `runs/ddconf/e2-owner-ab/{false,true}/result.json`; original faulty
matrix/vector/field-IS exports are `runs/ddconf/e2-debug-np4/transfer-*.bin`;
owner-filter exports are `runs/ddconf/e2-owner-debug-np4/transfer-*.bin`.

The nonaffine sample export interface uses a fixed coarse nodal FE function,
`p=sin(pi*x)*cos(pi*y)+z*z`, and exports its transfer by physical DOF keys. It
must be compared across MPI layouts, rather than against the analytic
nonlinear function in the fine space. That cross-layout validation is still
required after the affine failure is repaired. No hand/ParMMG multilevel
ranking should be accepted before these transfer gates pass.
