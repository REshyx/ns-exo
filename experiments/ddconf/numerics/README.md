# Fresh E0 E1 E2 numerical pilots

These tools create new inputs and call the current ns-exo solver. Historical
work* numerical measurements are never read. `suite.py e0|e1|e2 --output DIR`
writes `result.json`, raw commands and raw solver/mesher logs. Existing output
is refused. E0 and E2 invoke the shared platform launcher in separate child
run directories and require successful observed-rank/binding evidence as well
as numerical checks. The campaign entry freezes `DDCONF_EXECUTABLE`.

## E0 manufactured core FEM check

The exact steady solution on the unit cube is
`u=(y(1-y)z(1-z),0,0), p=drop*(1-x)`. The default `drop=0` can be changed with
`suite.py e0 --pressure-drop 1` (solver `-ddconf_mms_pressure_drop 1`) to exercise
nonzero pressure/velocity coupling. Convection and divergence vanish, and the
independent force is `f=(2 nu [y(1-y)+z(1-z)]-drop,0,0)`. For the application's
`nu grad(u)-p I` weak flux, the x=1 natural traction is zero. The inlet is
evaluated analytically at every FE dual point; the other four walls are zero.
The exact flux is 1/36 and exact velocity L2 norm is 1/30.

The opt-in `-ddconf_mms` path requires steady NS, traction, Taylor-Hood P2-P1
and disabled P1 stabilization. Default production physics is unchanged. It
prints L2 velocity and pressure errors, integrated boundary fluxes and an
independent finite-difference/Jacobian directional comparison at the solution.
The pilot runs resolutions 3 and 5, requires nonlinear convergence, a bounded
velocity error, flux balance, Jacobian consistency and velocity L2 refinement
order above 1.5. It also requires outlet-flux error below 1% against the exact
1/36, pressure error below `nu*max(u)=.00625`, and decreasing pressure and
outlet-flux errors with refinement. These gates are fixed before the new
refinement measurements. This is a steady core-FEM pilot, not a completed transient or
Windkessel accuracy study. Those remain separate experiments.

The pinned PETSc L2 routine includes halo cells. The MMS report instead
integrates only cell owners using FE basis tabulation and quadrature, then
reduces the squared errors. Every suite run exports the free DOF solution,
xyz and component tag. For the same fixture at several MPI layouts, compare
the discrete solution by physical coordinates rather than global numbering:

```bash
python3 experiments/ddconf/numerics/compare_dofs.py --experiment-id E0 \
  --prefixes runs/ddconf/e0-np1/mms-n3 runs/ddconf/e0-np2/mms-n3 \
  --output runs/ddconf/new-coordinate-comparison.json
```

`suite.py e0-nullspace` separately assembles the production P1-P1 stabilized
traction, pressure-Dirichlet and RC matrices on a new small fixture. It checks
`J*(u=0,p=1)`, the pressure block, and the exact Schur complement (MUMPS velocity
inverse), plus the actual frozen-system linear residual. Prescribed absolute
traction or pressure and fixed Windkessel Pv/Pd0 remove the coupled constant
pressure mode. A pressure-block constant mode alone does not establish a
constant mode of the coupled system. The former pressure-field `nullspace`
hint incorrectly propagated through PETSc fieldsplit onto Schur matrices and
has been removed. This diagnostic is not an RC time-accuracy test.

## E1 real prescribed-point and internal-edge construction

Build the small adapter against a pinned external TetGen 1.6 source/library:

```bash
bash experiments/ddconf/numerics/build-tetgen-driver.sh /path/TetGen-1.6.0 /new/path/tetgen-driver
export DDCONF_TETGEN_DRIVER=/new/path/tetgen-driver
python3 experiments/ddconf/numerics/suite.py e1 --output runs/ddconf/new-e1
```

The dependency retains its own TetGen license and source hashes. The adapter
input is a generic PLC: point/facet/edge counts, point xyz rows, triangle index
triples plus marker, and optional internal edge pairs. The adapter passes
`edgelist` to TetGen, not PETSc's ctetgen port, whose current implementation does
not read input edges. Output retains points, tetrahedra and triangle markers
for future non-box geometry adapters.

The controlled box keeps its surface fixed. It generates ordinary internal
points, those points plus a curved centerline sample, and the identical point
set with four internal edge constraints. The exact backend switches are
`pYQzS0O0`. The suite independently rejects changes to the actual point
coordinates/set or PLC facets/markers; all accepted pilot outputs passed
these checks. The switches alone are not a general guarantee that TetGen
performs no recovery-point insertion or optimization: in the pinned 1.6
source, the mesh Steiner budget is set in the quality-refinement path, and
PLC improvement/repair can still execute with O0. Future geometry adapters
must retain these output gates and explicitly document backend repair.
The checks verify the actual
output point set, each required edge, positive volumes, unit total volume,
boundary closure, quality and unconstrained P1 DOF counts. E1 records all
inputs/outputs, timing and driver/header/library hashes. It establishes a
small reproducible construction experiment, not patient-mesh superiority.

A separate, necessary negative control uses an interior triangular bipyramid.
The unconstrained tetrahedral mesh must lack the long axial edge; with that
one prescribed segment the mesh must contain it, using the same point set.
This distinguishes actual edge recovery from constraints that happened to be
present already. Both controls verify the actual TetGen surface triangles
and their boundary markers against the input PLC before exporting Exodus.

## E2 admissible nonnested interpolation checks

Fine resolution 7 and independent coarse resolution 3 do not share interior
nodes or cell hierarchies. Production constrained spaces must reproduce
constant and affine pressure with zero velocity. Nonzero global affine
velocity is not a homogeneous-wall function, so that diagnostic runs only
with explicit `-mesh_coarse_skip_bc`. Both checks use the current nonnested
PETSc interpolator, wrap ownership, and actual MPI distribution.

The source prints maximum algebraic reproduction error and zero-row counts.
Zero rows are not automatically classified as failed location: velocity rows
can have no support after eliminating essential coarse boundary columns.
This pilot does not yet fully classify every zero row or establish general
nonmatching-surface robustness. Multi-rank and multi-node repetition uses the
same command and records new platform evidence.

Run the package-free fixture tests with
`python3 experiments/ddconf/numerics/check_numerics.py`.
