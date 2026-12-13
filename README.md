# PETSc Navier–Stokes on Dawn

> **2026-12-13 注**：仓库现在按四台机器协作，角色、分支、同步与发布看 [`AGENTS.md`](AGENTS.md)，
> 术语看 [`GLOSSARY.md`](GLOSSARY.md)，文档索引看 [`doc/INDEX.md`](doc/INDEX.md)。
> 本文正文是 2026-11 的构建与验证历史，保留原样；“从 GitHub 更新”的旧流程已由 `AGENTS.md` §3 取代。


`ns_fem` uses the solver and centerline preconditioner from `work7-coarse-benchmark`. `ns_fvm` uses the cell-centered solver from `work5-FVM`. The two builds share the byte-identical `bc_data` sources. See `baseline/application-sources.sha256` for the imported source files.

The shared GitHub repository is [REshyx/ns-exo](https://github.com/REshyx/ns-exo).
See [Git synchronization and large-input handling](doc/git-workflow.md) for
the local, Dawn and szcs workflow, and [the performance audit](doc/dawn-szcs-performance-20261119.md)
for the controlled 16-rank comparison.

## Build

```bash
cd /work1/siat_crl_2/SHYX/SoftWare/petsc/ns-exo
source ./dawn-env.sh
make -j2 ns_fem ns_fvm
```

The Makefile uses the GCC 11 toolchain and the archived PETSc build. `baseline/petsc/commit.txt`, `source.patch` and `source-status.txt` record the starting source tree. The snapshot also contains the headers, configured link libraries and MPI launcher. `files.sha256` covers the copied files. `dawn-env.sh` selects those libraries at runtime. The PETSc source diff records the state at capture. A separate library rebuild has yet to be compared with the captured binary.

## Representative replays

`baseline/23137592` contains the original Fine1 centerline run, including its archived executable and input checksums. The original executable matches the `work7` executable at capture. `baseline/23137786` contains the original FVM `schur_amg` logs and the `work5-FVM` executable found at capture. The FVM job log has no executable hash from submission time.

Each baseline holds its inputs, original launcher command, ordered replay arguments and Slurm accounting. The replays preserve option order and replace paths with the frozen inputs and per-job output paths. Each Slurm job saves its executable, arguments, resolved libraries and results under `runs/<job>`.

```bash
sbatch -J ns-exo-fem-verify -p debug -n 30 --ntasks-per-node=30 --mem=60G -t 00:45:00 --time-min=00:30:00 verify/run.job fem
sbatch -J ns-exo-fvm-verify -p debug -n 16 --ntasks-per-node=16 --mem=58992M -t 00:18:00 verify/run.job fvm
```

Check that Slurm reports `COMPLETED` with exit `0:0`, then compare the numerical records.

```bash
/usr/bin/python3 verify/check.py fem <fem-job-id>
/usr/bin/python3 verify/check.py fvm <fvm-job-id>
```

## 2026-11-17 verification

Both builds resolved `libpetsc.so.3.025` from `baseline/petsc` on the compute nodes.

| Target | Reference job | Replay job | Slurm | Numerical comparison |
|---|---:|---:|---|---|
| `ns_fem` | 23137592 | 23215151 | COMPLETED, 0:0, 25m02s | Accepted one step to `t=0.005`. Mesh layout, ASM signature, 10 Newton iterations, 996 KSP iterations and solution norm matched. Explicit residuals matched within comparison tolerance. |
| `ns_fvm` | 23137786 | 23215152 | COMPLETED, 0:0, 5m34s | Accepted one step to `t=0.001`. Inlet sampling, SNES norms and KSP convergence events matched. |

See `runs/23215151/comparison.txt`, `runs/23215152/comparison.txt` and `runs/sacct.txt`.

## FEM case settings

- The Work 3 round tube uses the mesh with the named nodal fields and side sets in the round-tube boundary manifest. The manifest also selects the inlet time table and outlet model.
- On simplex meshes, P2 velocity samples inlet edge midpoints with inverse-distance weights from up to two nearby Exodus nodes. Use `-vel_petscspace_degree 2 -pres_petscspace_degree 1 -stabilization false` for the Work 6 P2–P1 configuration.
- For the paper run use `-bench_coarse_weight 0.001 -coarse_factor_solver petsc_default -coarse_ksp_type preonly -coarse_pc_type lu`. The centerline coarse KSP reads the `coarse_` prefix. Its default factor solver is MUMPS. The `petsc_default` setting leaves the selection to PETSc.

### Compatibility baselines

Each directory under `baseline/${case}` contains its reference and candidate binaries, copied inputs, arguments and build log. The Slurm script runs them on the same node in independent output directories. Run these from the project root.

```bash
sbatch -J ns-tube-bc -p debug,normal -n 16 --ntasks-per-node=16 --mem=32G -t 00:20:00 verify/compat.job round-tube
sbatch -J ns-p2p1-bc -p debug,normal -n 24 --ntasks-per-node=24 --mem=88488M -t 00:12:00 verify/compat.job p2p1
sbatch -J ns-cl-paper -p debug,normal -n 8 --ntasks-per-node=8 --mem=29496M -t 00:24:00 verify/compat.job cl-paper
python3 verify/compat-check.py <case> <job>
```

The round-tube reference has a known teardown error after the first accepted step. Slurm propagates that process error. The comparison script checks the accepted step, nonlinear and linear traces, and successful candidate exit. The P2–P1 comparison uses the original mesh and time-step settings and stops after the initial SNES residual. The `cl-paper` comparison uses the three-step case from job 23125641.

### 2026-11-17 compatibility results

| Case | Replay job | Result |
|---|---:|---|
| Round tube | 23217461 | Both solvers accepted one step to `t=0.01` and matched the SNES and KSP traces. The candidate exited 0. Slurm reported failure because the reference exited 15 during teardown. |
| P2–P1 | 23217524 | Both assemblies reproduced the initial SNES norm `0.982002` from job 21877333. The replay stops before solving the first linear system. |
| `cl-paper` | 23217537 | Both solvers accepted three steps to `t=0.015`. The 24 SNES monitor entries, 20 linear solve records and directional Jacobian relative difference `2.81437e-09` matched. |
| FVM regression | 23217538 | Accepted one step to `t=0.001` with the same inlet sampling, SNES norms and KSP convergence records as job 23137786. |

See `runs/<job>/comparison.txt` for each comparison. The per-case input and binary hashes are recorded under `baseline/`.

## Native PETSc FEM recipes

The ten categories from both Work 5 and Work 6 are available under `recipes/work5` and `recipes/work6`. Both launch `ns_fem` with the native PETSc PC and load the suite's `boundary.json`. The argument blocks remain in their original order, including the caller's options and the final P2–P1 and R100 settings. Work 6 sets `-mesh_coarsen_profile work6` to select its original CGS coarsening bounds and ratio-mode option precedence. Both suites write the per-run `.opts` table with `-options_view_file`.

Use the original Slurm entry points from their migrated directories.

```bash
cd /work1/siat_crl_2/SHYX/SoftWare/petsc/ns-exo/recipes/work6/08_fieldsplit
sbatch run.job schur_a11s_p5_dt01
```

The argument audit covers 181 named entries with and without caller overrides, plus the direct and Slurm defaults for all 20 category launchers. It compares each argument in sequence, including repeated options, after normalizing paths and translating the retired defaults. The previous migration is archived in `baseline/fem-recipes/`. The current comparison is in `baseline/retired-options/argv-comparison.tsv`.

```bash
cd /work1/siat_crl_2/SHYX/SoftWare/petsc/ns-exo
python3 verify/recipe-argv.py retired
```

The ten numerical comparisons use an 8-rank single-node allocation per category with the frozen Coarse1 input in the recipe's original units. Each pair runs the same preset with a one-step TS cap, a one-iteration SNES cap and a three-iteration outer KSP cap. This exercises native PC setup and the initial linear solver monitor. For the four native PCMG cases the comparison also sets the target edge length to 3 mm (Work 5) or 0.30 cm (Work 6) so the smaller fixture is coarsened. The production launchers retain the original metric and time-stepping settings. The reference option table goes to its log through the legacy boolean PETSc option.

```bash
sbatch -J ns-fem-recipes -p debug,normal --array=1-10%5 --mem=40G -t 00:20:00 --time-min=00:12:00 verify/fem-recipes.job
python3 verify/check-fem-recipes.py <array-job-id>
```

The WSL prevalidation passed all ten comparisons using the Dawn binaries, libraries and input copies with the same test overrides. Evidence and input hashes are under `baseline/fem-recipes/wsl-replay/`. Legacy reference aborts during teardown are recorded separately from the matched solve trace and candidate exit status.

### 2026-11-17 native PETSc FEM results

All ten categories passed their Dawn comparison. The candidate exited 0 and wrote its option table in every run. The two solvers matched the active PC hierarchy, initial SNES norm and first three explicit KSP residuals under the smoke limits. The reference processes had a recorded invalid-pointer error during teardown after the measured solve.

| Slurm array | Compared tasks |
|---|---|
| 23219309 | 1, 3, 7, 8, 10 |
| 23219567 | 2 (HYPRE replay) |
| 23219605 | 4, 5, 6, 9 (Coarse1 metric overrides) |

See `baseline/fem-recipes/representatives.tsv` for the recipe selection, `runs/fem-recipes-dawn.txt` for the per-case comparisons and `runs/fem-recipes-dawn.sacct` for the Slurm records.

## Boundary input

Both solvers accept a version 1 JSON file through the PETSc option
`-bc_config file`. Pass the Exodus mesh separately with `-mesh mesh.e`. The four migrated boundary
configurations are in `cases/boundary/`. Their data paths are relative to
the JSON file, and their reference meshes and arguments are archived in
`baseline/boundary-config/`.

- `mesh_length_unit` records the coordinate convention. The solver uses coordinates
  and values as stored. The round-tube manifest records native coordinates
  from the frozen reference.
- `fields.normal` contains the three exact names of the Exodus nodal
  fields for the inlet directions, in x/y/z order. Optional `fields.amplitude`
  supplies the nodal velocity amplitude. Without it the amplitude is one.
  Optional `fields.pressure` supplies the prescribed nodal outlet pressure.
- Each entry in `inlets` binds the side-set name and ID and records the
  legacy inlet number for its optional `scale_file`. `walls` binds
  the no-slip side sets. A top-level `inlet_scale_file` supplies a
  time table for inlets without an inlet-specific table. `inlet_scale`
  defaults to one. The existing two-column time tables retain linear interpolation
  and hold the first or last sample outside the table.
- `outlet.model` selects traction, dirichlet, face_pressure, rc, rcr
  or rcrl. For prescribed pressure, `outlet.side_sets` lists the name/ID
  pairs. Supply either the named nodal pressure field or `outlet.pressure`
  for a uniform value. The default pressure is zero. `face_pressure` selects
  the FVM face flux path.
- For RC, RCR or RCRL, `outlet.parameters` names `outlets.csv`,
  whose header is `outlet_index,side_set,face_set_id,Rp,Rd,C,L`. Each row binds
  one side set by its name and ID. Index one corresponds to the smallest outlet
  Face Set ID, as in the legacy arrays. Rows can be rearranged without changing
  their meaning. The RC and RCR model reductions are unchanged. Optional `outlet.pv` and `outlet.pd0`
  set the venous and initial distal pressures. The consistent RC Jacobian remains
  a FEM solver option.

The manifest supplies the inlet tables, Exodus field names and side-set
bindings. An inlet's own table takes precedence over the fallback table.
Explicit `-inlet_scale` and, in FEM, `-outlet_bc`,
`-outlet_wk_pv` and `-outlet_wk_pd0` override the corresponding
manifest defaults. To change an inlet waveform or a Windkessel coefficient, update
the referenced table or pass a different manifest with `-bc_config`.

The shared reader validates the exact field names and all fine-mesh Side Sets
before assembly. FEM continues to sample its P1 and P2 degrees of freedom.
FVM averages the sampled nodal data at the vertices of each boundary face.

### Boundary verification

The original comparison used two frozen binaries under
`baseline/boundary-config/`. It checked every resolved side-set profile,
time table and effective Windkessel row. These commands rebuild the four
manifests from their frozen inputs and repeat that boundary comparison.

```bash
cd /work1/siat_crl_2/SHYX/SoftWare/petsc/ns-exo
source ./dawn-env.sh
python3 verify/prepare-boundary.py
bash verify/boundary-audit.sh
```

To audit a single explicit boundary configuration with the fixed reference mesh,
use the stored mesh path and the boundary JSON in the case directory.

```bash
cd /work1/siat_crl_2/SHYX/SoftWare/petsc/ns-exo
source ./dawn-env.sh
read -r mesh < baseline/boundary-config/work6-rcrl/mesh.txt
mpiexec -n 1 ./ns_fem -mesh "$mesh" \
  -bc_config "$PWD/cases/boundary/work6-rcrl/boundary.json" -bc_audit_only
```

The build uses the Dawn Jansson development headers and libjansson used by
both targets. Archived build output, argument vectors, checksums and audit
reports are in `baseline/boundary-config/`. Each Slurm replay saves library resolution,
both solver logs and a comparison summary in `runs/<job>/`.

### 2026-11-18 boundary configuration results

The two input paths matched for 186 Side Set records and 112 effective
Windkessel rows across the four cases. Both solvers exited 0 in all four final
numerical comparisons.

| Case | Dawn job | Numerical comparison |
|---|---|---|
| Round tube | 23235306 | One accepted step to t=0.01. Seven SNES and 255 KSP residual records matched. |
| Work 6 RCRL | 23235308 | One accepted step to t=0.01 on the original mesh with 30 ranks. All 56 outlets and 8,012 KSP residual records matched. The legacy pass also matches the first step in job 21857966. |
| cl-paper | 23235307 | Three accepted steps to t=0.015. All 56 RC outlets and the directional Jacobian difference matched. |
| FVM schur_amg | 23235132 | One accepted step to t=0.001. Inlet sampling, SNES and KSP records matched. |

The first FEM attempt exposed duplicate PETSc finalization after successful
solves. The corrected binaries were used for the final comparison. In job
23235307 the solver processes exited 0 and the initial comparison script
returned 1 because this recipe uses its convergence-reason output. The
corrected script passed on the preserved logs from that job.

See `runs/boundary-config-dawn.txt` for the comparisons and `runs/boundary-config-dawn.sacct` for all Slurm states.

## Retired solver options

`ns_fem` and `ns_fvm` reject retired options at startup with a suggested
replacement and a nonzero exit code. Options loaded from PETSc option files
or `PETSC_OPTIONS` go through the same check.

| Retired input | Migration |
|---|---|
| `-bc_exodus_profile` | For true, pass `-bc_config file` and bind the Exodus fields by name. Start from the round-tube manifest for that mesh. For false, drop the flag. |
| `-inlet_scale_file`, `-inletN_scale_file` | Use the fallback `inlet_scale_file` and each matching inlet's `scale_file` in the manifest. |
| `-outlet_pressure_type` | For FEM set `outlet.model` to `traction` or `dirichlet`, or pass the corresponding `-outlet_bc`. If both old flags were supplied, keep the explicit `-outlet_bc`. For FVM set `outlet.model` to `face_pressure`. |
| `-outlet_wk_rp_file`, `-outlet_wk_rd_file`, `-outlet_wk_c_file`, `-outlet_wk_l_file` | Set `outlet.parameters` to one indexed `outlets.csv`. Transfer the effective coefficients, including any old column overrides, to the corresponding rows by side-set ID. |
| `-mesh_coarsen_work6` | Use `-mesh_coarsen_profile work6` for true or `-mesh_coarsen_profile standard` for false. |
| `-centerline_weight` and coarse PETSc options under `centerline_` | For the paper setup use `-bench_coarse_weight`, `-coarse_factor_solver petsc_default` and the same coarse PETSc options under `coarse_`. If the old command supplied `-bench_coarse_weight`, keep that value and its `coarse_` settings. |
| `-options_view :filename` | Use `-options_view_file filename`. PETSc's boolean `-options_view` still controls output to the log. |
| `-jac_reordered_mat_view` | Use `-jac_ordered_mat_view` with the same viewer argument. |
| `-centerline_legacy_search`, `-centerline_legacy_velocity` | Use `-centerline_search (bvh\|bin24)` and `-centerline_velocity_basis (nodal\|segment)`. Old true selects bin24 or segment, old false selects bvh or nodal. |
| `-pin_pressure` and FVM `-stab_freeze_tau` | Drop these flags. FEM `-stab_freeze_tau` still controls the stabilization Jacobian. |

The original job inputs and binaries remain available for historical replays.
The translated live verification arguments and the migration audit are under
`baseline/retired-options/`.

### Retired option verification

All 402 launcher traces matched the translated historical argument order.
Resolved boundary inputs matched for the four boundary cases and the Fine1
verification command. The Dawn replays compared the staged solver with the
frozen legacy traces. The final startup guard and help changes were checked
on the released binaries through the boundary input and option error paths.

| Case | Dawn job | Comparison |
|---|---:|---|
| Round tube | 23236613 | One accepted step with matching SNES and KSP traces |
| Work 6 RCRL | 23236615 | One accepted step on 30 ranks with 56 matching outlets and 8,012 matching KSP residuals |
| cl-paper | 23236616 | Three accepted steps with matching RC outlets and directional Jacobian check |
| FVM schur_amg | 23236618 | One accepted step with matching inlet sampling and solver traces |
| Native Work 5 ASM and Work 6 PCMG | 23236619_1, 23236619_5 | Matching initial SNES/KSP traces and PC settings under the smoke limits |

See `baseline/retired-options/dawn-comparison.txt`,
`dawn.sacct` and `argv-comparison.tsv` for the recorded results.

## Work7 coarse-space experiments

Run the Slurm launchers from the ns-exo project root. `BENCH_CASE`
selects `fine1`, `medium`, `y30` or `y65`.
Fine1 and medium use the frozen patient meshes and RC boundary manifest.
The Y cases use the staged meshes and their own manifests under
`cases/boundary/`. The launchers apply the shared defaults, coarse
method options, caller overrides and the final capture or replay controls in
that order.

On the Fine1 mesh, `BENCH_PARMMG_HSIZ=0.127` gives 70,010 free coarse
DOFs in the 30-rank calibration. `BENCH_PHASE=mesh` measures the mesh
and DOF counts before a solve.

```bash
BENCH_CASE=fine1 BENCH_PHASE=mesh BENCH_PARMMG_HSIZ=0.127 \
  sbatch -n 30 --ntasks-per-node=30 recipes/work7/run.job parmmg

BENCH_CASE=y30 STUDY_METHODS="centerline hand asm" \
  sbatch -n 4 --ntasks-per-node=4 -t 00:05:00 \
  recipes/work7/snapshot.job pilot 3 0,1,2 -check_jacobian_direction
```

The snapshot job accepts `capture`, `pilot`, `replay`
and `coarse-error`. To replay, supply a capture job ID or an absolute
run directory and the captured step indices. Retain the capture's MPI rank
count, fine mesh, discretization and boundary inputs. The job records its own
binary, arguments and linear residual checks in `runs/`.

```bash
BENCH_CASE=y30 STUDY_METHODS="centerline hand" \
  sbatch -n 4 --ntasks-per-node=4 recipes/work7/snapshot.job \
  replay source_job 0,1,2 -ksp_type gmres -ksp_gmres_restart 30 \
  -sub_pc_factor_levels 1 -bench_post_ilu_levels 3

BENCH_CASE=y30 sbatch -n 4 --ntasks-per-node=4 \
  recipes/work7/snapshot.job coarse-error source_job 0
```

Capture uses `-bench_snapshot_dir directory` and
`-bench_snapshot_steps indices` in the transient phase. Linear replay
adds `-bench_replay` and uses PETSc's binary matrix and vector loading.
The stored header contains the fine layout, time step, stage time, Jacobian
shift and Windkessel tangents. The driver checks the layout and outlet count.
`snapshots.csv` also checks the ASM subdomain signature and RHS norm
against the capture log. Each selected system starts from a zero guess.

For the multiplicative Work7 shell, `-sub_pc_factor_levels` sets
the pre-smoothing ILU fill and `-bench_post_ilu_levels levels`
selects a second PETSc PCASM on the same subdomains. Omit the latter to reuse
the pre-smoother. For native PCMG use `-pc_mg_distinct_smoothup` and
the appropriate level-specific options, for example
`-mg_levels_1_sub_pc_factor_levels 1` and
`-mg_levels_1_up_sub_pc_factor_levels 3` after setting up each
side with ASM and ILU.

The coarse-error job first solves the stored system with tighter KSP tolerances
in the centerline run. It writes a shared reference solution, RAS update and
residual to `-bench_error_dir directory`. The hand run uses the same
vectors. `-bench_error_graph graphfile` defines the axial and
transverse velocity projections and the pressure bins.
`coarse-error.csv` records the error before and after one coarse
correction.

The FEM Windkessel flux visits every point in the outlet face closure.
For transient three-dimensional P1 velocity, RCR and RCRL now assemble the
consistent outlet tangent by default. It includes the derivative of proximal
resistance and the inertance term with PETSc's Jacobian shift.
Use `-outlet_wk_consistent_jacobian` to enable the consistent path for RC
or P2 velocity, or to override the P1 RCR/RCRL default. Corrected flux and pressure are checked
against corrected references and fresh runs. Old zero-flux snapshots remain
available for historical linear-system replay.

### Work7 migration verification

| Check | Dawn job or jobs | Result |
|---|---|---|
| Corrected Y30 transient and snapshot pilot | 23237814, 23239028 | Three accepted steps, matched outlet fluxes and pressures, and nine replay solves across centerline, hand and ASM |
| Y30 and Y65 split smoothers | 23237881 through 23237888 | The 1/1, 3/1, 1/3 and 3/3 pairs match the archived option order and the convergence decisions and iteration counts of all 32 solves |
| Native PCMG | 23238193 | Fine-level pre- and post-smoothers use ILU(1) and ILU(3) through PETSc options |
| Coarse-error diagnostic | 23239026, 23239027 | Corrected Y30 output and comparison with the frozen Work7 diagnostic |
| Fine1 ParMMG mesh calibration | 23238183 | 70,010 coarse DOFs at 0.127 cm on 30 ranks |
| Fine1 corrected Newton snapshot | 23237864 | Step 33 replay converged in 45 iterations and matched the archived layout, ASM subdomains, stage and RHS |
| cl-paper RC | 23239029 | Three accepted steps and directional Jacobian relative difference 2.81434e-9 |
| Work6 RCRL | 23238142 | Accepted one step at the original step size 0.01 on 30 ranks with 56 resolved outlets |
| RCRL P2 with inertance | 23239920, 23239921 | Default outlet waveforms match the prior executable. Explicit consistent coupling accepts one step and matches the directional derivative to 2.15e-11 |
| RCRL P1 default | 23239922 | Enables the consistent outlet tangent and accepts one step |
| Published Y65 launcher | 23239897 | Replays both snapshots with ILU(1) and ILU(3) on the production path |

Job 23238184 is the two-method replay of corrected Fine1 steps 33 and 54.
Its dependency is the existing capture job 23232268. The migration evidence
and job IDs are under `baseline/work7-experiments/`.

## Serial MMG before partitioning

With `-mesh_coarsen_serial_first`, rank zero copies the undistributed
fine mesh into a DMPlex on `PETSC_COMM_SELF` and builds all requested
MMG coarse levels there. The application republishes each level on the
original mesh communicator with the complete level on rank zero and empty
meshes on the other ranks. The copy retains cone orientations, vertex
coordinates and mesh labels.

FEM then follows the existing partitioning controls. The default independently
partitions each level with ParMETIS. Add `-mesh_coarse_repart wrap`
to partition the fine level first and assign the coarse cells by the existing
fine-interface voting procedure. The local coarse point search also uses a
`PETSC_COMM_SELF` mesh. All processes with a valid point SF
participate in interface-degree computation, including processes with zero
leaves. FVM uses its existing ParMETIS hierarchy distribution.

The option order and metric policies are shared with the parallel ParMMG
path. Keep the old `-mesh_coarsen_profile`, ratio, edge-length,
growth and surface settings when reproducing an experiment.
Without `-mesh_coarsen_serial_first`, multiple ranks use parallel
ParMMG. `-dm_plex_metric_nobalancing true` retains the final
partition assignment. `-dm_plex_metric_no_surf true` controls
physical-surface modification in either adaptation path.

The two Y30 FEM probes run with four MPI processes.

```bash
cd /work1/siat_crl_2/SHYX/SoftWare/petsc/ns-exo
source ./dawn-env.sh
mpiexec -n 4 ./ns_fem \
  -mesh "$PWD/cases/boundary/y30/fine.e" \
  -bc_config "$PWD/cases/boundary/y30/boundary.json" -outlet_bc traction \
  -mesh_coarsen_serial_first -parmmg_coarsen_levels 1 \
  -mesh_coarsen_hsiz 0.18 -mesh_coarsen_hmin_frac 0.65 \
  -dm_plex_metric_num_iterations 1 -dm_plex_hash_location \
  -mesh_fine_overlap 1 -mesh_coarse_overlap 1 -mesh_interp_probe
```

Repeat with `-mesh_coarse_repart wrap` for the second probe.
The regression entry point records the actual binary, mesh and boundary
checksums and runs the locked-interface reference with the same arguments.

```bash
sbatch -p debug,normal -n 4 --ntasks-per-node=4 --mem=12G \
  -t 00:15:00 verify/serial-mmg.job y30 all

sbatch -p debug,normal -n 30 --ntasks-per-node=30 --mem=96G \
  -t 02:00:00 verify/serial-mmg.job work5 serial-parmetis

sbatch -p debug,normal -n 30 --ntasks-per-node=30 --mem=96G \
  -t 02:00:00 verify/serial-mmg.job work5 serial-wrap

sbatch -p debug,normal -n 30 --ntasks-per-node=30 --mem=96G \
  -t 02:00:00 verify/serial-mmg.job work5 locked
```

The Work5 probes use the frozen byte-identical original mesh and the
R200 ratio settings from the overlap experiments. The probe constructs the
interpolation matrix and applies restriction and prolongation to test
vectors. It exits before a time integration solve. Evidence and pre-change
executables are under `baseline/serial-mmg/`.

### Verified Dawn probes

The candidate uses the frozen PETSc build in `baseline/petsc`. The Work5
mesh matches the original Work5 Exodus file byte for byte. The matrix sizes
below count global unconstrained degrees of freedom.

| Fixture and path | MPI ranks | Coarse cells | Fine by coarse interpolation | Dawn job |
| --- | --- | --- | --- | --- |
| Y30 serial MMG then ParMETIS | 4 | 6,330 | 4,432 by 3,682 | 23245251 |
| Y30 serial MMG then wrap | 4 | 6,330 | 4,432 by 3,682 | 23245251 |
| Y30 locked-interface ParMMG | 4 | 6,685 | 4,432 by 3,837 | 23245251 |
| Work5 R200 serial MMG then ParMETIS | 30 | 64,578 | 899,569 by 35,210 | 23245257 |
| Work5 R200 serial MMG then wrap | 30 | 64,578 | 899,569 by 35,210 | 23245258 |
| Work5 R200 locked-interface ParMMG | 30 | 80,012 | 899,569 by 43,795 | 23245259 |

The locked-interface comparisons use the archived executable with identical
arguments on the same allocated node. Coarse cell counts, boundary labels,
partition layouts, interpolation sizes and printed transfer-probe norms
match the reference. Both wrap serial probes report zero interface-point
and centroid-location misses.

Job 23245251 also covers a second serial coarse level, native
`-dm_plex_metric_no_surf` and two-level FVM serial coarsening.
Job 23246149 checks existing-file wrap ownership and transfer results
against the archived executable and confirms collective termination after
a rank-zero MMG error. The zero-leaf point-SF correction includes all valid
roots in interface voting. The existing-file regression preserves the
coarse ownership and transfer results with the corrected voting counters.

The final comparison report is `baseline/serial-mmg/dawn-comparison.txt`.
The scheduler record `baseline/serial-mmg/dawn.sacct` also retains the
earlier diagnostic attempts.

The published entry-point regression, job 23247975, repeats all Y30 probes
using the production executables and the installed verification script.
It completed successfully in 54 seconds. The executed executable checksums
match the staged Work5-tested executables and the production entry points.


## Centerline ablation and field sampling

The FEM centerline transfer accepts two independent choices.

| Option | Default | Effect |
| --- | --- | --- |
| `-centerline_search (bvh\|bin24)` | bvh | Uses the bounding-volume hierarchy search or the original 24-bin search. |
| `-centerline_velocity_basis (nodal\|segment)` | nodal | Uses node tangents with homogeneous inlet basis functions, or the original segment tangents and inlet-basis treatment. |

The segment choice reproduces the complete former velocity ablation switch.
Both choices apply to Galerkin and multiplicative centerline experiments.
The retired boolean switches exit with code 62 and suggest these choices,
including the mappings for their false values.

Both executables accept `-bc_field_sampling (auto|node|idw2)`.

- `auto` selects nearest-two inverse-distance sampling separately for each
  FEM field above degree one. Remaining FEM fields and FVM use exact
  Exodus node matching.
- `node` selects exact node matching for both fields.
- `idw2` selects the Work6 rule for both fields, including newly created
  coarse-mesh points. It retains the coordinate tolerance and the fallback
  to one neighbor when the second is absent or too distant.

The shared sampler interpolates nodal velocities with their optional
amplitudes. A prescribed constant pressure applies at every queried point.
A nodal pressure field uses the same inverse-distance rule as velocity
when that sampling policy is selected.

Work6 recipes set `-bc_field_sampling idw2` before caller options.
Caller sampling options retain their position and priority. The final
P2-P1 and R100 overlays keep their existing order. All 402 ordered-argument
traces also exercise an explicit caller sampling override.

The ablation reference combines the pre-change driver, boundary reader
and frozen PETSc build with the original ablation generator and search
implementation. Field samples are compared independently with the original
Work6 sampler, including nonzero pressure and the one-neighbor case.
The normal-entry field probes compare P3-P2, P2-P2 and P1-P1 initial
assembly on Y30. Separate verification executables export transfer matrices
through PETSc's binary viewer for direct matrix comparison.

Run these Slurm entry points from the ns-exo root with the corresponding
MPI rank count and memory allocation.

| Script arguments | MPI ranks | Memory |
| --- | --- | --- |
| `verify/ablation-sampling.job ablation y30` | 4 | 12G |
| `verify/ablation-sampling.job transfer medium` | 16 | 58992M |
| `verify/ablation-sampling.job fields y30` | 4 | 12G |
| `verify/ablation-sampling.job regression cl-paper` | 8 | 28G |
| `verify/ablation-sampling.job regression p2p1` | 24 | 88488M |
| `verify/ablation-sampling.job regression p2-transient` | 4 | 12G |

The P2-P1 transient comparison reuses the successful argument sequence
from job 23239921, including MUMPS and the explicit consistent RCRL
outlet Jacobian. The original patient P2-P1 regression retains its
initial-assembly limit. References, verification source and build records
are under `baseline/ablation-sampling/`.


### Dawn verification for ablation and sampling

| Check | Dawn job | Result |
| --- | --- | --- |
| Four Y30 ablation modes | 23252527 | Transfer diagnostics and both linear-solve outcomes match. |
| Four patient-mesh transfer matrices on 16 ranks | 23253907 | All matrices are 899,569 by 7,665, with exactly zero difference. |
| Work6 field samples and Y30 higher-order assembly | 23253507 | Nonzero pressure, velocity, one-neighbor and node-policy comparisons pass. P3-P2, P2-P2 and P1-P1 initial norms match. |
| Existing cl-paper on 8 ranks | 23253532 | Three accepted steps with matching SNES norms, convergence decisions and outlets. |
| Existing patient P2-P1 on 24 ranks | 23253535 | Initial assembly and SNES norm match under the original baseline limit. |
| P2-P1 RCRL with MUMPS and consistent tangent | 23254538 | One accepted step with matching SNES norms, solve outcomes and outlets. |
| Ordered recipe arguments | argv-check.txt | All 402 traces match the translated default and caller override order. |

The patient-mesh linear comparison in job 23252565 reproduces the reference
additive true-residual failures in all four modes. Multiplicative solves
converge in nine iterations in both versions. The initial checker demanded
close residual values even for failed additive solves. The corrected
comparison checks their failure classification, iteration count, RHS and
target. Successful solves retain the numerical residual comparison.
Independent transfer-matrix comparisons show zero differences for all modes.

Job 23254538 completed both solver processes successfully. Its initial
checker did not parse PETSc's shortened residual notation below 1.e-11.
The corrected parser passes on the saved logs. The scheduler record also
retains the earlier launcher and solver-configuration diagnostic attempts.
The final comparisons are in baseline/ablation-sampling/dawn-comparison.txt.


The production entry-point rechecks completed with exit 0 in jobs 23255394
(Y30 ablation), 23255396 (field sampling and higher-order assembly), and
23255399 (P2-P1 transient with MUMPS and the consistent tangent).
The executed production binary matches the staged, regression-tested binary.


## Native PETSc FVM recipes

All ten Work5-FVM categories and 50 original recipe names are available
under `recipes/work5-FVM/`. The launchers use `ns_fvm` with
its native PETSc PC configuration. The suite uses its own `boundary.json`,
local inlet tables and a link to the byte-identical archived original mesh.

| Category | Recipe names | Default |
| --- | --- | --- |
| `01_alg_dd` | 5 | `asm` |
| `02_alg_mg` | 3 | `hypre` |
| `03_geo_dd` | 3 | `asm_dm` |
| `04_geo_mg` | 4 | `mumps` |
| `05_geo_mg_asm` | 1 | `mg_asm` |
| `06_geo_dd_coarse` | 7 | `asm_coarse` |
| `07_alg_dd_coarse` | 6 | `hpddm` |
| `08_fieldsplit` | 11 | `fieldsplit` |
| `09_hybrid_mg` | 4 | `hybrid` |
| `10_bddc` | 6 | `bddc` |

The actual default for category 04 is `mumps`. The argument audit
captures the shell scripts' direct defaults, Slurm defaults and each named
recipe with and without caller overrides. All 120 ordered launch traces
match after translating the retired boundary defaults into the manifest.
The original `schur_amg` SNES overrides keep their final position.

Build from the ns-exo root and submit from a migrated category.

```bash
cd /work1/siat_crl_2/SHYX/SoftWare/petsc/ns-exo
source ./dawn-env.sh
make ns_fvm
cd recipes/work5-FVM/08_fieldsplit
sbatch run.job schur_amg
```

The recipe files preserve the original production mesh, metric values,
time-step controls, PC parameters and argument order. The Slurm working
directories point to the migrated categories and select the frozen
PETSc environment.

### FVM recipe comparisons on Dawn

Array 23257305 compares one representative per category on eight ranks,
using the frozen Coarse1 mesh with 157,343 owned tetrahedra in the
original millimetre coordinates. Both executables use the same inputs
and argument overrides on the same allocated node. The MG comparisons
set the target edge length to 3 mm for this smaller verification mesh.

The comparisons request a one-step TS limit, one SNES iteration and three
outer KSP iterations. The original final `schur_amg` SNES overlay
retains its 24-iteration setting. The TS step-failure exit is disabled
for these bounded comparisons. This measures PC setup and the initial
solver trace. The recorded DIVERGED_ITS results match the three-iteration
limit. BDDC converges in one KSP iteration under this fixture.

| Category | Representative | Native PC |
| --- | --- | --- |
| `01_alg_dd` | `asm_ov1` | `asm` |
| `02_alg_mg` | `hypre` | `hypre` |
| `03_geo_dd` | `asm_dm_ilu1` | `asm` |
| `04_geo_mg` | `mumps` | `mg` |
| `05_geo_mg_asm` | `mg_asm` | `mg` |
| `06_geo_dd_coarse` | `asm_coarse_c5` | `mg` |
| `07_alg_dd_coarse` | `hpddm_nev3` | `hpddm` |
| `08_fieldsplit` | `schur_amg` | `fieldsplit` |
| `09_hybrid_mg` | `hybrid_hypre` | `mg` |
| `10_bddc` | `bddc` | `bddc` |

All ten pairs exit successfully. The compared records include PC hierarchy,
mesh levels, metric settings, FVM interpolation, inlet samples, SNES norms,
linear and nonlinear decisions, explicit KSP residuals and TS records.

The three-level cases exposed a missing temporary reference in the
FVM overlap path. The fix retains child DMs while replacing hierarchy
members, releases the temporary references after relinking, and reacquires
the borrowed level pointers. It uses the existing FEM hierarchy pattern.

To check argument order or repeat the bounded native PC comparisons,
run these from the ns-exo root.

```bash
python3 verify/fvm-recipe-argv.py
sbatch -p debug,normal --array=1-10%3 --mem=28G -t 00:35:00 verify/fvm-recipes.job
```

The frozen reference, actual argument vectors, inputs, source patch and
comparison records are under `baseline/fvm-recipes/`.

The published category entry was also exercised through its own
run.job: job 23258054 ran mg_asm on eight ranks and matched the frozen
reference trace. Job 23257990 separately regressed two coarse levels
on the four-rank Y30 fixture with zero overlap. Both the rank-zero serial
MMG route and the parallel ParMMG route matched the previous executable.
The installed scripts then passed the 120-trace argument audit again.

## Geometry inputs and portable source bundle

Production meshes and centerlines are collected under geometry/patient/mm,
geometry/patient/cm, geometry/round-tube, geometry/y30 and geometry/y65.
The synthetic inputs include coarse-on, coarse-off and coarse-off-matched.
The original coordinates, fields and labels are retained byte-for-byte.
geometry/catalog.json records content hashes, units and source provenance;
cases/inputs.json maps the cases to their meshes, graphs and manifests.

Production boundary manifests carry their waveform tables locally, and
all production input links are relative and stay inside the project.
Category Slurm jobs use the submission directory: cd into the category
before sbatch run.job. The original resources and recipe parameter order
are retained. Work7 launchers still run from the project root.

Run python3 tools/check-inputs.py to check input closure and checksums,
or python3 tools/package.py to create a source-and-input archive.
PORTABLE.md describes extraction, dependency selection, rebuilding and
running after moving the directory. The clean bundle omits compiled
applications, PETSc/MPI binaries and the historical baseline/run archive;
config/petsc records the reference PETSc build. On Dawn the full project
continues to use its frozen dependency by default.


## Work5 overlap and locate experiment suite

The original 18 parameter groups and four modes are available under
recipes/work5/11_overlap_locate. The run.sh/run.job entries select ns_fem
and retain the shared-default, R200, group, mode, caller and fixed-output
argument order. recipes.tsv records the effective group parameters;
the category README describes names, suffixes and submission.
The 148 launch comparisons include all 72 names with caller overrides,
the direct and Slurm defaults and the optional leading -- separator.
The original ten-category FEM argument checker keeps its 402-trace scope;
verify/overlap-argv.py audits the experiment separately.

The selected eight interpolation probes and two bounded native-PCMG
solves use four-rank pilot / eight-rank main comparisons on Coarse1
in the original millimetre units and with the R200 metric unchanged.
The serial-first ParMETIS probe uses the original 30-rank default after
both eight-rank versions exceeded the probe deadline.
The hand input uses the smaller Y30 fine/coarse-on pair as test-only overrides.
Its stable structural and transfer fields match, but two interior transfer
means vary between identical frozen runs. They are checked against the
observed frozen-reference range [1.07397, 1.07544]; full numeric equality
is not claimed and the cause is not established by this migration.
The frozen verified ns_fem baseline uses the translated original commands.
Supported key probes also compare the original Work5 binary, recording
its historical teardown failures separately from the measured results.
No full 60/100-step matrix was submitted. Category verification.json
records the final main-array outcomes and limits.

The existing source-and-input packager includes this suite, parameter table
and verification summary. The portable input checker now checks 31 category
launchers and all 18 group names in addition to geometry/boundary closure.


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
