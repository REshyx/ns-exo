# Work5 overlap / locate experiments

This suite retains the original 18 group names and four execution modes.
It launches the shared `ns_fem` executable through the ordinary mesh
and native PETSc PCMG paths. `recipes.tsv` lists the effective group
parameters captured from the actual launch commands.

The production defaults remain the Work5 patient mesh in millimetres,
30 MPI ranks, traction outlets, `nu=0.03`, `dt=0.001`,
one coarsening level and the nominal R200 metric
(`-mesh_coarsen_ratio 0.005 -mesh_coarsen_hsiz 0`).
Actual coarsening depends on the mesh and interface/surface constraints.
The two-level native PCMG recipe keeps fine GMRES(2)+ASM/ILU(2)
and coarse GMRES(5)+ASM/ILU(0).

## Groups

| Family | Original group names |
| --- | --- |
| Layer overlap | `base_f1c1`, `f0c0`, `f1c0`, `f0c1`, `f2c0`, `f1c2`, `f2c1` |
| Balancing / recutting | `rebal_f1c1`, `niter3_f1c1`, `niter3_rebal_f1c1`, `repart_coarse_f1c1`, `repart_both_f1c1` |
| Serial MMG first | `unlock_parmetis_f1c1`, `unlock_wrap_f1c1`, `unlock_wrap_f1c0`, `unlock_wrap_f0c0` |
| Coarse boundary ablation | `pmat_nobc_f1c1` |
| Supplied independent coarse mesh | `hand_wrap_f1c1` |

The `fNcM` suffix selects fine overlap N and coarse overlap M.
The parameter table separately records `-dm_distribute_overlap`,
both mesh overlap levels and `-mesh_repart_both`, so the two repartition
groups remain distinct. `coarsen_levels` records the requested level count;
an explicit hand mesh bypasses automatic coarsening.
An unset coarse recut retains the existing default: serial-first uses
the existing ParMETIS route; ordinary ParMMG keeps its partitions.
The hand group retains `mesh/clipAndRemeshCourse_petsc.e`,
including the original spelling, relative to the Work5 suite.
The explicit coarse input takes precedence over the coarsening-level flag.
Balancing changes and iteration sweeps remain available on demand.

## Modes and argument precedence

| Name suffix | Original behavior |
| --- | --- |
| `_probe` | Build the mesh hierarchy and interpolation, report transfer diagnostics, then exit |
| No suffix | Request one TS step |
| `_s60` | Request 60 steps with the shared `dt=0.001` defaults |
| `_dt01` | Apply `dt=0.01`, 100 steps, KSP cap 800, SNES cap 20 and restart 200 |

The default is `base_f1c1_probe`. The shared defaults, R200 overlay,
group factors, mode-specific controls, solver/PC blocks, dt01 overlay
and caller flags retain their original ordering. The common helper's
fixed diagnostic output flags keep their final position after caller flags.
The probe path retains its original shorter sequence without the solve blocks.
The Slurm launcher retains the original optional leading `--` handling.

From the category directory:

```bash
sbatch run.job base_f1c1_probe
sbatch run.job -- unlock_wrap_f0c0_probe
./run.sh f1c0_probe 4 -mesh_hierarchy_vtk_dir ""
```

Slurm uses the submission directory. Adjust the original Dawn resource
requests for another cluster. The mesh and boundary inputs use only
package-relative links and files.

## Verification scope

The migration audits all 72 names both with and without caller overrides,
plus direct/Slurm defaults and leading-separator handling: 148 ordered
argument comparisons in total.

The selected numerical checks use the frozen Coarse1 patient mesh in
millimetres on eight ranks, with the original R200 metric settings.
The serial-first ParMETIS probe is repeated at the original 30-rank
default after both eight-rank versions exceeded the probe deadline.
They cover the baseline, fine/coarse zero overlap, serial MMG followed
by ParMETIS or wrap, independent Exodus wrap and coarse-boundary removal.
The independent hand-mesh check uses the smaller packaged Y30 fine/coarse-on
pair and its boundary manifest as explicit test-only caller overrides.
The production hand preset retains the original patient Course mesh.
Two solve cases exercise initial native PCMG/KSP traces under explicit
one-step / one-SNES-iteration / three-KSP-iteration test limits.
The inherited `-ksp_converged_maxits` can report `CONVERGED_ITS` at this
cap; these checks do not establish full residual convergence.
The production presets keep their original limits.

The numerical baseline is the verified `ns_fem` frozen before adding
this suite, driven by the translated ordered original commands.
This includes the already repaired serial-MMG path.
Supported key probe cases are additionally compared with the frozen
original Work5 executable, recording its known teardown behavior separately.
This migration does not schedule all 60/100-step combinations.
The final selected results are recorded in `verification.json`.

For the independent hand-mesh probe, repeated runs of the identical frozen
binary with identical effective numerical options vary in two fine-prolong
interior means. All other structural and transfer fields match. The two
means are checked against the observed frozen-reference range
`[1.07397, 1.07544]`; this is a scoped compatibility check, not full numeric
equality. The cause is not established here. Raw first attempts and repeat
logs remain in the baseline archive.

The full Dawn workspace additionally retains the original scripts,
argument traces and numerical logs under its overlap-locate baseline archive.
