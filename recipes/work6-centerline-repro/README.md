# work6-centerline-repro

This suite keeps the original recipe names and ordered parameter blocks.
All entries use the shared ns_fem. The two Work6 suites share
recipes/centerline-common.sh, while retaining their different time-step,
Jacobian and convergence controls. Boundary inputs are explicit in boundary.json.

Recipes: asm, cl, cl-paper, cl-residual, cl-galerkin, cl-galerkin-residual, hand. Default: asm.
Submit from this directory using run.onestep.job and the recipe name.
The original optional leading -- separator is supported.
The Work6 repro one-step job retains its one-step/VTK defaults before caller
flags. The handVScl onestep-named job retains its original argument behavior:
it changes the time allocation but does not itself force one TS step.

The Work5 suite uses the Fine1 patient mesh in millimetres and traction.
The Work6 suites use Fine1 in centimetres and RC outlets. Mesh aliases remain
package-relative. The repro HV_MESH and HV_EXE overrides remain available.

The current corrected centerline model is used. The historical Work5
matrix is intentionally not restored, so these entries do not claim exact
historical numerical equivalence. The coarse KSP uses the coarse_ prefix;
caller options follow the presets and retain priority. Use
-bench_coarse_weight and -coarse_factor_solver for the current interface.

Only syntax, input paths and ordered launch arguments are checked in this
migration. No additional numerical comparison or long-run job was requested
or submitted. See recipes/centerline-presets.json and the shared parameter table.
