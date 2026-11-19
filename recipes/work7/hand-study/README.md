# Paired coarse spaces and synthetic bifurcations

Submit these jobs from the ns-exo project root after building ns_fem:

```bash
sbatch recipes/work7/hand-study/paired-3d.job 0.1135
sbatch recipes/work7/hand-study/bifurcation.job y30
BENCH_PHASE=transient STUDY_VARIANT=coarse-on sbatch recipes/work7/hand-study/bifurcation.job y65 -ts_max_steps 1000 -ts_max_time 1.0
```

The paired entry runs ParMMG and the hand mesh on the original medium patient
mesh in centimetres, using the supplied ParMMG target size. The bifurcation
entry supports y30, y65, or an explicit generated directory containing fine.e,
graph.txt, boundary.json and the selected coarse mesh files. Its variants are
asm, coarse-off, coarse-off-matched, coarse-on and centerline. STUDY_VARIANT
selects one variant. BENCH_PHASE selects linear/setup/transient/mesh as in
the common benchmark. STUDY_NP sets direct-run ranks; Slurm ranks take priority.

All variants in a submission run sequentially on the allocated node, keep
the existing multiplicative composition and unit coarse weight, and share
caller PETSc options. The common benchmark retains its structural-option
guards. Each output suite freezes the executable and launcher files, records
input checksums, and collects per-variant logs and summary.csv. A failed
variant is retained and the remaining variants still run.

The CSV preserves variant names even when three variants all use the hand
method. It reports comparability against ASM when present, otherwise the
first paired method; missing evidence is unknown. Failed and incomplete
solves retain their recorded status. Target edge size alone does not guarantee
matched coarse DOFs; use the recorded actual coarse sizes when comparing.

Generate a new case with geometry/generators/bifurcation.py. It now emits
boundary.json and outlets.csv alongside the original Exodus, graph and wave
files. The meshing algorithm and packaged frozen geometries are unchanged.

This migration checks launcher syntax, paths and argument forwarding only.
No new numerical baseline or transient cycle has been submitted.
