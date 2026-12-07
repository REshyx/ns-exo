# Reuse a completed cache-reader stage

`mesh_stream_resume.py` creates a fresh **serial** sort → complete comparison →
admission attempt from an already closed MPI reader. It never launches MPI,
reconstructs the source DM, rereads the HDF5 through PETSc, or submits a job. The
original reader/sort attempt and every partial file remain unchanged.

Supply the passed `prepared.json`, old `reader/stream.json`, closed outer
`reader-execution.json`, its exact `launch-evidence.json`, and the actual reader
P. The outer stage, launcher, every rank report, producer/build/PETSc/crypto,
same-cache identity and complete owned-cell coverage must agree. A current
validator small backend gate is mandatory: raw/prewrite/read1/2/4 executions
and all five native negative controls must use the selected utility build.

Planning requires a fresh `--plan-output` and leaves prospective `--output`
uncreated. It hashes bounded proof/code/library metadata and only stats large
inputs and binary descriptors. `--run` rechecks source/cache hashes and executes
within an explicit single-replica serial allocation. The reader P is independent
of this allocation's rank count. The original controller's reader defaults do
not change.

```sh
python3 -B experiments/ddconf/mesh_stream_resume.py \
  --application-root "$APP" --application-commit "$APP_COMMIT" \
  --prepared "$PREPARED" --reader-ranks 128 \
  --reader-stream "$OLD/reader/stream.json" \
  --reader-execution "$OLD/reader-execution.json" \
  --reader-launch "$OLD/reader/launch/launch-evidence.json" \
  --validator-script "$VALIDATOR_SCRIPT" --validator-driver "$VALIDATOR_DRIVER" \
  --validator-gate "$CURRENT_SMALL_GATE" \
  --cache-script "$CACHE_SCRIPT" --cache-driver "$CACHE_DRIVER" \
  --output "$APP/runs/ddconf/stream-proof/resort-p128-001" \
  --scratch-root "$CAMPAIGN" --plan-output "$CONTROLS/resort-plan.json"
```

For execution replace `--plan-output` with `--run --allocation-receipt PATH`,
and explicitly set `--reserved-cores`, `--requested-memory-mib`,
`--total-seconds`, `--sort-seconds`, `--comparison-seconds`,
`--admission-seconds` and `--disk-limit-bytes` to the reviewed allocation.
`--previous-reader` adds an already sorted P-specific reader, so comparison
always repeats raw versus prewrite and raw versus **every** listed reader.
`--original-attempt-evidence` pins retained failure/operator receipts without
changing their status.

The explicit frozen application root must be a real clean checkout matching
the supplied commit; it may be an older geometry-only application. Outputs
must be fresh under its `runs` and the same monitored campaign as the reused
reader. Source-link pinning, finite deadlines, remaining-budget limits,
before/after scans, nested-session cleanup and failure retention reuse the
existing campaign controller. Budget monitoring is not a filesystem quota.
The validator writes `admission-candidate.json`; only after all final identity
guards pass is an exact fresh copy published as `admission.json` alongside
`result.json`. This proves geometric input equivalence at the actual reader P;
it does not turn an old failure into success or establish PDE acceptance.

`--reader-execution-kind embedded-stream` is restricted to read-only small
plans using a completed group receipt such as C5. Formal `--run` always requires
the original closed outer allocation-stage receipt.

Validation: `python3 -B verify/check-ddconf-stream-resume.py` exercises receipt
and P separation, failed/mismatched closures, exact tool identities, all-pair
commands, clean source guards and a real nested-session timeout.
