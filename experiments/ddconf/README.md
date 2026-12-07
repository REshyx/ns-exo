# Fresh ns-exo experiments

This is the entry for new E0–E7 experiments described in
[`doc/ddconf-research-plan.md`](../../doc/ddconf-research-plan.md).
Historical `work*`, `baseline/` and earlier `runs/` numerical results are not
imported. A packaged mesh is an input, not a new result.

The [37M-tetrahedron results](../../doc/ddconf-large-current-results.md) link the patient mesh figure, native job records, transfer measurements and accepted solver timings. The [experiment checklist](../../doc/ddconf-experiment-checklist.md) tracks runs still in progress.

## Commands

Use the Linux checkout with real input links, a newly built `ns_fem`, and the
selected platform environment. Windows checkouts with symlink text files are
not numerical runtime installations. The runner uses only Python's standard
library.

Source the selected platform environment, then force and fingerprint the build:

```bash
"${BENCH_PYTHON:-python3}" experiments/ddconf/build.py -j 4
```

This runs `make -B -j4 ns_fem`, retains the full build log, compiler probes,
PETSc configuration/library hashes, source commit and a content hash of all
tracked `src/`, `Makefile`, and `config/petsc/` files. The current receipt is
`build/ddconf-build.json`; every attempt is also retained under
`build/ddconf-builds/`. Failed builds invalidate the current receipt. Formal
solver and E0/E2 tool runs require a passed receipt matching the current
numerical source collection, binary and dependency files. Documentation and
launcher-only commits do not require recompilation. Source the Dawn environment
and use `$BENCH_PYTHON` there; its system `/usr/bin/python3` is too old.
Both build and run receipts fingerprint the PETSc configuration files and the
prefix library, and independently resolve and hash the actual PETSc shared
library selected by `ldd`. Formal runs reject missing fingerprints, a library
selected from another build through `LD_LIBRARY_PATH`, or any runtime/build
hash mismatch. E0/E2 apply this check to every solver launch in their receipt.

```bash
python3 experiments/ddconf/run.py list
python3 experiments/ddconf/run.py check --case y30 --method ras
python3 experiments/ddconf/run.py dry-run --platform szcs --ranks 4 \
  --campaign pilot-v1 --run-id y30-ras-linear-np4 --case y30 --method ras
```

`dry-run` validates all selected inputs, the executable, profile and platform
entry and emits the exact command and hashes. It creates no result directory
and submits no job. `check` checks the executable and complete selected boundary
input closure without running MPI.

Run the same command with `run` inside an allocation created by the selected
platform's submission entry. It calls
`platforms/launch.sh PLATFORM RANKS EXECUTABLE [ARGS...]`; it does not submit
another job or use a Dawn launcher on szcs. See `platforms/README.md` for the
site-specific submission interface.

```bash
python3 experiments/ddconf/run.py run --platform szcs --ranks 4 \
  --campaign pilot-v1 --run-id y30-ras-linear-np4 --case y30 --method ras
python3 experiments/ddconf/run.py run --platform szcs --ranks 4 \
  --campaign pilot-v1 --run-id y30-coarse-on-transient-np4 \
  --case y30 --method coarse-on --phase transient -- -ts_max_steps 20
python3 experiments/ddconf/run.py summarize --campaign pilot-v1 --format csv
```

The `--` suffix accepts recorded solver-parameter changes such as time-step
limits, restart length or ILU fill. Mesh, boundary, coarse-space, composition,
evidence-output and failure-hiding options cannot be overridden there. Define
a named profile or case in a versioned manifest for a structural change.
`PETSC_OPTIONS` and `PETSC_OPTIONS_YAML` must be unset. The command always adds
`-skip_petscrc` to skip default per-user and working-directory option files.
Options actually seen by PETSc are saved in `options.txt`.

`--role formal` is the default and requires a clean committed source tree.
`--role validation` permits development checks but those runs are never marked
`formal_accepted` in the summary. A nonzero process exit, missing evidence,
interruption, timeout or failed residual criterion remains a failed result.

## Cases and methods

`manifest.json` is schema version 1. It separates experiments, case input
paths, methods, common solver profiles and numerical tools. Add new cases by
writing a committed manifest and passing the global `--manifest PATH` option.
All case files must stay within the checkout; use package-relative symlinks
for shared inputs. Boundary waveform tables and outlet parameter files are
resolved relative to their boundary JSON and hashed with the meshes.

The initial cases are `y30`, `y65`, `medium`, and `fine1`. Supported methods
are `ras`, `coarse-off`, `coarse-off-matched`, `coarse-points`, `coarse-on`,
`hand`, `centerline`, and `parmmg`. A case must explicitly provide a selected
three-dimensional coarse mesh; the runner never substitutes another mesh
for a missing point/edge ablation. The packaged y30/y65 coarse-on/off meshes
do not by themselves isolate point placement from edge constraints.

The controlled profile uses stabilized P1–P1, BDF2, GMRES(30), RAS/ILU(1),
one layer of overlap, and consistent RC outlet tangents. This is a shared
comparison configuration, not an optimized configuration or a promise of
convergence. Coarse methods use the same selected composition and weight;
ParMMG requires at least two ranks. Its target edge size is case-specific,
and the resulting coarse cells and unconstrained DOFs must be reported.

`setup` and `mesh` phases verify construction only. `linear` requires explicit
true-residual evidence. `transient` additionally requires a successful TS
reason and completion of the requested step/time endpoint. They are distinct
acceptance scopes and must not be described as the same result.

Optional admitted PETSc HDF5 topology with an explicit raw Exodus BC source is
described in [the dual-input contract](../../doc/ddconf-bc-source-mesh.md) and
[the converter/probe guide](mesh-cache.md). The small y30 round trip and
physical J/RHS comparison passed; the current bounded probe does not admit
37M inputs. Default Exodus cases need no new fields or flags.

## Evidence and acceptance

Each new run atomically creates
`runs/ddconf/<campaign>/<run_id>/`; existing directories are never overwritten.
The solver executable is copied into that directory before launch. The entry
saves `run.json`, `command.json`, `inputs.sha256`, `solve.log`, `options.txt`,
`petsc.log`, the platform's `launch-evidence.json`, and `result.json`.

The metadata records source commit and working-tree state, executable and
manifest hashes, input closure and hashes, ordered arguments, common-option
identity, dependency fingerprints, resource requests and observed platform
evidence. The platform captures the actual ranks, hosts and binding under
`DDCONF_RUN_DIR`. Source changes during execution invalidate acceptance.
Inputs, the selected manifest, external construction drivers and the frozen
executable are hashed again after execution. Changes to ignored large meshes
therefore invalidate acceptance even when Git reports a clean source tree.

Process exit, numerical acceptance and evidence acceptance are separate.
The entry independently checks finite explicit residuals against the printed
target and requires a successful convergence reason. `CONVERGED_ITS` does not
establish convergence. A timeout stops the launch process group; the failed
run and its raw logs remain available. Missing numerical evidence is a
failure, not a zero-valued measurement.

Use an immutable campaign checkout for scheduled runs while implementation
branches continue to merge. The project freeze entry prepares this checkout;
run all builds and commands from its root and retain its freeze receipt.

The summary reads only this new campaign. It never scans historical logs.
Rows include the run role and acceptance scope; failed and incomplete rows
are retained. Separate setup, mesh and linear results from completed transient
results when preparing scientific comparisons.

## E0–E2 tool interface

The `tools` map registers Python argv lists with `experiment_id`,
`expected_scope`, `requires_solver`, and optional `required_files`.
Template fields are `{python}`, `{root}`, `{run_dir}`, `{ranks}`, `{platform}`,
and `{executable}`. There is no shell-string execution.

```bash
python3 experiments/ddconf/run.py tool TOOL_NAME --platform szcs --ranks 4 \
  --campaign pilot-v1 --run-id TOOL_NAME-np4
```

The entry freezes `ns_fem` when required and sets `DDCONF_EXECUTABLE` and
`DDCONF_RUN_DIR`. Numerical tools write their scoped verdict to
`products/result.json`. A successful process with `passed=true` and the exact
registered scope is required; mesh generation cannot count as E0 flow-solver
verification. The original receipt is retained under `numerical_acceptance`.
