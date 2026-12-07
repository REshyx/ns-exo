# E3 controls and E5 fixed mesh pilot batches

`campaign.py` expands the committed `matrix.json` into an inspectable plan.
Its default is preview only: no MPI process, result directory or scheduler
submission is created. Execution requires `--run`, an explicit unique batch
ID, and exactly one selected rank count. It runs sequentially inside an
allocation prepared by the coordinator; it never submits or escalates jobs.

## Stages

| Stage | Cases | Default methods | Ranks | Scope |
| --- | --- | --- | --- | --- |
| `e3-synthetic` | y30 and y65 | ras, coarse-off, coarse-on, centerline, parmmg | 4 | Shared controlled frozen system |
| `e3-medium` | medium | ras, hand, centerline, parmmg | 16 | Shared controlled frozen system |
| `e5-strong-pilot` | Fine1 | ras, hand, centerline, parmmg | 32, 64, 128, 256, 512 | Existing fixed mesh; separate setup and linear runs |
| `e5-strong-multinode` | Fine1 | ras, hand, centerline, parmmg | 1024, 2048 | Next reviewed stage, not automatic escalation |

The E5 stages do not create or refine a new large mesh. They exercise the
existing packaged Fine1 mesh at increasing rank counts. They cannot establish
larger geometry or mesh scale than the input. Construction-only `setup` results
must not be plotted as converged solve performance. Actual coarse cells and
free DOFs, memory, communication and numerical acceptance must accompany later
scaling claims.

## Preview and execute

Source the platform environment and use its selected Python. On Dawn use
`$BENCH_PYTHON`, not the system Python 3.6.

```bash
"${BENCH_PYTHON:-python3}" experiments/ddconf/campaign.py \
  --stage e3-synthetic --campaign controls-v1 --batch-id y30-y65-np4 \
  --platform szcs --ranks 4
"${BENCH_PYTHON:-python3}" experiments/ddconf/campaign.py \
  --stage e5-strong-pilot --campaign strong-v1
"${BENCH_PYTHON:-python3}" experiments/ddconf/campaign.py \
  --stage e5-strong-multinode --campaign strong-v1
```

Review the JSON, allocate the selected resources through the existing platform
submission adapter, then run the same command with `--run` inside that allocation:

```bash
"${BENCH_PYTHON:-python3}" experiments/ddconf/campaign.py \
  --stage e3-synthetic --campaign controls-v1 --batch-id y30-y65-np4 \
  --platform szcs --ranks 4 --run
"${BENCH_PYTHON:-python3}" experiments/ddconf/campaign.py \
  --stage e5-strong-pilot --campaign strong-v1 --batch-id fine1-linear-np32 \
  --platform szcs --ranks 32 --phase linear --run
```

E5 requires an explicit `--phase setup` or `--phase linear` for execution.
Each allocation runs only its selected rank count; the campaign does not launch
1024 ranks from a 32-rank job. Resource entries in the plan are initial templates,
with at most 256 ranks per node at the default 1024 MB per rank. The 512/1024/2048
templates use at least 2/4/8 nodes. At 2048 MB per rank, the separate
`szcs_resources_2048mb_per_rank` metadata gives 256/512/1024 ranks on 2/4/8 nodes
with 128 ranks per node; select those resources explicitly in `submit.py`.
The coordinator must choose actual memory, runtime, distribution and exclusivity
from measured evidence. The szcs submission ceiling is 450000 MB of schedulable
ordinary memory and 592 usable cores; approximately 565 GiB physical memory is
not the scheduler's ordinary-memory budget.

Use `--cases`, `--methods` or `--profiles` to select declared subsets, and
`--repeats N` to plan explicit repetitions. E3 can also select a construction or
transient scope, for example `--phase transient --steps 20`. Stage names, run IDs,
profiles and scope remain explicit. Missing coarse inputs are never substituted.

## Controlled and ILU3 profiles

The default `controlled` profile copies the committed common profile unchanged.
Selecting `--profiles robust-ilu3` creates a resolved manifest in the new batch
directory. The only option changes are `-sub_pc_factor_levels 3` and
`-bench_post_ilu_levels 3`; physical parameters and convergence tolerances stay
unchanged. RAS still has its single local application; a multiplicative coarse
cycle has its pre and post applications. Compare those costs as well as iterations.

Profiles are selected before execution. A failed method does not trigger a new
profile, tolerance, time step or physical configuration. To test another profile,
select it explicitly as a distinct recorded run. The sequence continues after a
method fails, preserving its log and receipt before trying the remaining methods.

## Outputs and grouping

Each child uses the common `run.py` and its immutable directory under
`runs/ddconf/<campaign>/<run_id>/`. The batch saves its plan, resolved manifest,
child invocation logs, `batch.json` and `summary.json` under
`runs/ddconf/<campaign>/batches/<batch_id>/`. Existing child or batch directories
cannot be reused. Keep the immutable campaign checkout while its jobs run.

```bash
"${BENCH_PYTHON:-python3}" experiments/ddconf/campaign.py \
  --stage e3-synthetic --campaign controls-v1 --batch-id y30-y65-np4 \
  --platform szcs --ranks 4 --summarize
```

Summary groups separate run role, actual source commit, executable, shared
configuration, case, method, profile, phase, platform, rank count and measured
fine/coarse sizes. Missing coarse-size evidence does not enter timing medians.
Failed or incomplete solves remain rows and do not enter accepted timing
statistics. RAS comparability additionally checks the measured fine layout,
subdomains and frozen-system signatures through the common comparison routine.
Absence of a matching RAS control is `unknown`, not proof of equivalence.

## Read only large input audit

The following findings describe the numerical source inspected while defining
the first matrix; they are separate from completed experiments. They explain
why no `-dm_refine` shortcut appears in this matrix.

1. `src/fem/ns_exo_overlap_test.cxx`, `CreateMesh`, calls `DMSetFromOptions`.
   PETSc refinement can leave an implicit coarse DM. In `Run`, the benchmark
   path attaches `CoarseMeshPCCreate` whenever `DMGetCoarseDM` returns a DM,
   without checking that a coarse method was explicitly requested. A nominal
   RAS run can therefore acquire a coarse correction, and a centerline run can
   conflict with it. The minimum future change is explicit coarse-space intent
   and provenance, together with a separate input-generation/refinement path;
   blindly deleting coarse DMs can break real hierarchy links.
2. `SetupDiscretization` selects IDW2 in `auto` only above degree one.
   `src/common/bc_data.cxx`, `BcDataSampleField`, initializes values to zero
   and returns for an unmatched node in node mode. Newly inserted P1 boundary
   points may therefore get zero inlet fields. `BcDataVerifyMeshCoords` checks
   only the first 20 vertices on rank zero and prints mismatches; it is not a
   global boundary coverage test. A refined-mesh path needs parent-face/element
   field transfer or a reconstructed inlet profile, plus all-rank owned-boundary
   coverage and flux validation. Merely enabling IDW2 does not establish physical
   equivalence.
3. `BcDataAllocate` allocates coordinates (3N), normals (3N), speed (N) and
   pressure (N) on every rank, even when some fields are constant.
   `BcDataReadExodus` broadcasts these whole-mesh arrays, and `BcDataBuildGrid`
   builds the full search grid on each rank. In double precision the eight arrays
   alone use at least 64N bytes/rank, about 640 MB/rank at ten million nodes, or
   328 GB over 512 ranks. Root-side coordinate and temporary field arrays add
   roughly another 32N bytes during reading, before DMPlex/Exodus overhead.
   A minimal scalable redesign first stores only boundary-relevant samples and
   then distributes samples needed by local boundary queries; coordinate
   validation should use local/distributed coordinates. The full-volume read and
   broadcast must be measured independently from the distributed solve.

These numerical changes belong to the reviewed numerical implementation branch.
The batch runner does not silently repair fields, detach DMs or change a solver.
