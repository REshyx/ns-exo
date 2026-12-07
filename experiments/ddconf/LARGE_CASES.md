# New large patient input

`manifest-large-v4.json` registers `fine1-red1`; `matrix-large-v4.json` stages its
construction and converged linear tests. `geometry/catalog-large-v4.json`
freezes the new fine input, the selected existing hand coarse input and the
centerline. The original default catalog remains usable on installations that
do not have the new large file.

The accepted input from job 2180821 has 7,183,990 nodes and 37,563,960 TET4 cells,
975,748,264 bytes, SHA256
`585d00735179fd10571905bbf3bc0200b178e17a33c5521bfb4f1c92fb1094fe`.
The independent source/target byte copy is installed at
`geometry/patient/cm/clipAndRemeshFine1_red1_cm.e` on szcs. It is intentionally
ignored by Git; the versioned catalog and construction evidence identify it.

This is one offline red refinement of the supplied Fine1 input. It preserves
the planar parent surface, SideSet IDs/names, volume and parent P1 inlet field.
It increases resolution, not anatomical complexity. All 37,563,960 children
have positive volume; their total is 10.158914367482149 cm^3. All 1,634 new inlet
nodes passed exact, finite, unambiguous self-coverage checks.

The source normal fields contain NaN at every non-inlet node, while all 455
original inlet nodes are finite. The first strict generation failed and remains
recorded. The accepted generator de38dac explicitly uses
`--canonicalize-runtime-nonfinite`: it first applies the existing solver's
`isfinite(value) ? value : 0` rule, then prolongs the resulting P1 field. Raw
inlet nonfinite values remain fatal. The source file is unchanged. This policy
is recorded with component counts, protected inlet IDs and hashes; it is not a
general interpolation of separate normal/amplitude factors.

The copied boundary JSON, four waveforms and RC table are byte-identical to
`cases/boundary/cl-paper`, so the new case reuses that closure. Boundary samples
come from the **new** fine mesh selected by `-mesh`; the old node table cannot
supply exact values at its new midpoint nodes.

## Freeze and execute

From the clean installation containing the catalogued files:

```bash
python3 experiments/ddconf/freeze.py --source "$PWD" \
  --catalog geometry/catalog-large-v4.json \
  --destination /absolute/path/to/new-large-campaign/ns-exo
```

Load the platform environment and force `build.py` in that independent checkout.
Use the public entry with its global manifest argument:

```bash
python3 experiments/ddconf/run.py --manifest experiments/ddconf/manifest-large-v4.json \
  dry-run --experiment E5 --case fine1-red1 --method ras --phase mesh \
  --platform szcs --ranks 128 --campaign large-v5 --run-id mesh-np128
```

Submit the corresponding `run` only inside a real allocation. A completed mesh
phase measures actual PETSc primary free DOFs and input/partition/discretization
cost; it does not establish PDE convergence. `setup` additionally builds the
selected coarse transfer. A `linear` result must pass the unchanged true
residual criterion. Keep these scopes separate.

The input-derived P1-P1 prediction is 23,151,328 free primary DOFs:
`4*7,183,990 - 3*1,861,544`, where the latter count is the unique union of wall
and inlet vertices. It assumes the specified natural RC pressure treatment and
no extra gauge, multiplier or auxiliary unknown. Actual PETSc measurement is
required before reporting this as the solver's DOF count.

Initial P128 planning uses 3,072 MiB/rank, one node, 384 GiB total. The measured
current BC arrays alone cost 489,615,520 bytes/rank, or 62.6708 GB / 58.3667 GiB
over 128 ranks. Meshes, matrices, ILU, Krylov storage, coarse factors and transient
allocations are additional. This is a scoped estimate, not whole-job admission.
Recheck the actual node's allocatable ordinary memory and MemAvailable before
execution; physical MemTotal includes memory that the scheduler reserves.

The first v3 wrap centroid search used `DM_POINTLOCATION_NONE` with partial-hit
SF semantics that lose later hits in the pinned PETSc. The subsequent large
cohort must use the separately tested `REMOVE` mapping fix. Do not update a
running frozen checkout. Preserve source/build hashes and compare coherent
cohorts rather than merging pre-fix timing samples into final rankings.

Construction and source-field summaries are under `evidence/20261119/`. Full
generation, admission, independent input audit and scheduler evidence remain
in the generator checkout and the local `large-input-evidence` archive.

## First constructor result and next admission scope

The v6 P128 mesh-only job 2181350 reached its original 1740-second public
deadline before reporting `mesh_time`, `ready`, or actual free DOFs. Source,
input and frozen executable hashes were unchanged. Scheduler accounting
`totalMaxMem=105989` MiB is an incomplete aggregate observation, not a per-rank
RSS or a proven bound for a completed constructor. No PDE solve was entered.
The timeout and reader audit are retained under `evidence/20261119/`.

The native cache converter and explicit Exodus BC-source path have passed a
small y30 correctness test: one rank wrote PETSc HDF5 storage 3.0.0, readers
at 1/2/4 ranks preserved physical entities and all labels; the two FEM paths
had the same 4432 free DOFs and physical J/RHS. See
`../../doc/ddconf-bc-source-mesh.md`. This is not a large-file admission or
a measured speedup. The current full-JSON probe has a small-mesh limit; do not
raise it for 37M or reuse the toy admission against another file hash.

The next large-cache branch needs a separate `streaming-exhaustive-v1`
verification policy, still **not implemented**:

1. Read raw Exodus coordinates/connectivity/SideSets in bounded chunks as an
   independent oracle. During the one real Exodus-to-DMPlex conversion, emit
   the prewrite DM reference without constructing that source DM a second time.
2. Emit canonical binary entity/association/label records with full float64
   precision, normalizing only signed zero. Reject ambiguous coincident entity
   keys. Use hash buckets and external merges to compare complete records;
   rank zero receives summaries rather than the whole mesh.
3. Perform one exhaustive distributed HDF5 reload, checking SF ownership,
   face incidence, all label defaults/values/members, boundary coverage,
   positive volumes and side areas/outward normals. Fixed-order geometric
   reductions use a declared tolerance. JSON stores fingerprints and counts.
4. Version the admission schema and record actual reader ranks and the raw
   oracle/prewrite/reload proofs. Do not pretend this is the existing toy
   source-1/cache-1/2/4 protocol. Only then run the target-P constructor gate;
   it still does not count as a converged PDE.

A first conversion reservation could be one node/one rank, 256 GiB memory,
at least 256 GiB dedicated scratch and 7200 seconds, with measured stage/RSS/HWM
and resource exit guards. These are exploratory planning values, not measured
requirements or upper bounds. No such large conversion has been submitted.
