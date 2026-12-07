# ddconf platform launch and submission

For SZ submissions, optional `submit.py --node-list 'cn12078'` selects a native
candidate host; `--node-list '!cn12062'` excludes one. The installed `dsub --help`
documents `-nl, --node-list` and `!host15`. The expression is passed as one
literal `-nl` argument without a shell and recorded as `node_list` in the receipt.
Omitting the option preserves the original scheduler argv. Dawn rejects it as
unsupported. Node selection is a request; actual allocation, binding, pre-hook
completion and rank evidence still determine whether execution passed.

The campaign CLI owns the fresh run directory and solver snapshot. Launch with:

```bash
export DDCONF_RUN_DIR=/absolute/path/to/new/run
bash experiments/ddconf/platforms/launch.sh szcs 4 "$DDCONF_RUN_DIR/solver" [PETSc options]
```

`local` uses the current MPI environment. `dawn` requires `SLURM_JOB_ID` and uses
the MPICH Slurm launcher. `szcs` requires `CCS_JOB_ID` and a readable
`CCS_ALLOC_FILE`; it rejects a rank count above the allocated CPU slots. Source
the installed toolchain through `NS_EXO_PLATFORM_ENV`, or put the szcs environment
at the existing sibling `jobs/szcs-env.sh` location. No site configuration or SSH
authentication is changed. `HYDRA_LAUNCHER=fork` inherited from old launchers is
unset.

The szcs default launches a Donau job step using `drun -mpi pmix` with typed
`core=1` resources, scheduler core binding and a block:cyclic layout. The HMPI
library is loaded on every rank. The submission adapter therefore requests
`dsub -R core=1,mem=...`, not generic `cpu=1`. Generic CPU requests did not
permit drun's affinity options. `DDCONF_SZCS_PLM=rsh` selects the diagnostic
HMPI launcher with Donau resource discovery and an allocation-derived hostfile;
`donau` tests the installed native Open MPI PLM explicitly. There is no
automatic rerun after a failed formal launch.

For a memory-heavy serial preparation, `submit.py --ranks 1 --nodes 1
--cores-per-rank 16 --memory-mb-per-rank 262144` requests one scheduler replica
with 16 typed cores and 256 GiB of memory. This avoids expressing a serial
conversion as 16 replicas with 16 separate memory requests. It does not turn
the cache conversion into 16 MPI ranks or enable solver threads. The actual
allocation, CPU affinity and memory limits still need to be recorded; a sort
worker count cannot exceed its observed affinity. Default solver submissions
remain one reserved core and one compute thread per rank.

Native Donau PLM selection failed in development jobs 2180098, 2180122 and the
native subtest of 2180172. `drun` is absent on the login node but available
inside compute allocations at `/opt/batch/agent/tools/drun`; presence did not
resolve native PLM selection. Its underlying integration cause is not established.

Development job 2180125 used the default rsh path successfully on cn12038 and
cn12039 with two ranks on each host. All four ranks retained distinct physical
cores before exec and after `MPI_Init`; all runtime samplers observed them.
The MPI collective returned the expected rank sum 6. This verifies launch,
placement and a collective, not Navier–Stokes performance or scalability.
The raw evidence remains under
`/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-platform-dev-20261119/probe-bootstrap/`.

Job 2180156 additionally verified that the rsh-launched ranks entered that
job's Donau cpu/memory/cpuset cgroups. Its generic CPU allocation nevertheless
gave the entry process a broad 592-core mask, so it is not a performance
isolation result. Job 2180172 used typed cores: the scheduler entry was limited
to cores 0–1 on cn12038, and the direct PMIx step assigned cores 1–2 on cn12039.
All four MPI-initialized ranks retained those distinct assigned cores and the
collective returned 6. `PMIX_RANK` was exposed before MPI initialization;
`PMIX_LOCAL_RANK` was absent. Per-host startup-window locks therefore elect the
runtime sampler without requiring a local-rank environment variable.

The complete submission-to-evidence path passed in job 2180192: the committed
submission interface requested `core=1,mem=512MB`, two nodes and four replicas;
the default PMIx launcher observed two ranks on each host, all four runtime
samplers, distinct MPI-initialized cores, the expected collective sum and job
cgroup membership. `launch-evidence.json` reported `passed=true`. The raw
receipt is `probe-bootstrap/submission-integrated/submission.json` and the
launch evidence is `probe-bootstrap/integrated-pmix-two-node/launch-evidence.json`
under the development root above. The 147-second scheduler wall time is a
development launch measurement, not an application performance result.

Every rank writes observed hostname, CPU affinity, physical socket/core IDs and
MPI rank identity after launcher binding. One bounded sampler per host/startup
window checks affinity after entering the executable; late ranks start a new
window rather than silently missing runtime sampling. `DDCONF_RUNTIME_AUDIT_SECONDS` defaults
to 2 and is recorded; set 0 to disable and retain that limitation in the report.
The MPI probe also records affinity after `MPI_Init` and verifies a collective.
`launch-evidence.json` records observed rank count, per-host distribution,
binding validation, scheduler allocation, launcher version, actual PETSc paths
and hashes, `ldd`, command and exit. Numerical convergence is the campaign's
separate responsibility. Pre-exec binding, runtime samples and MPI-initialized
probe observations have different labels.

Rank and runtime records also retain `/proc` cgroup membership and effective
CPU/memory cpuset files. Submission records capture each scheduler entry's
initial affinity before the leader guard. Distinct rank cores alone do not
prove that cores were exclusively granted by the scheduler. A job ID in a
cgroup path is recorded as a containment clue; absence can also reflect a
cgroup namespace and is not by itself proof of escape. Inspect these records
before performance runs; use exclusive node allocations when the site does not
provide per-job core isolation.
On the tested nodes, direct reads of job cpuset control files were denied by
site permissions. The attempted paths and EACCES errors are retained alongside
the readable `/proc` CPU/memory masks and job/step cgroup membership.

The currently verified interface supports one compute thread per rank. Distinct
ranks must have distinct physical cores. `DDCONF_EXPECT_NODES` checks actual
host count and is set by the submission adapter.

The observed `CCS_ALLOC_FILE` rows have three fields: host, allocated CPU/core
slots and replica count. A prior 16-CPU/single-replica request recorded `16 1`;
the new two-rank-per-host requests recorded `2 2`. The second field is used as
the hard slot ceiling; the third controls the maximum replicas per node. Rank
identity and actual placement always come from rank observations, not this file.

Submit one collective campaign command from the login node:

```bash
python3 experiments/ddconf/platforms/submit.py \
  --platform szcs --ranks 4 --nodes 2 --ranks-per-node 2 \
  --memory-mb-per-rank 1024 --timeout-seconds 300 \
  --project "$PWD" --submission-dir "$PWD/runs/ddconf/submissions/probe-unique" \
  --platform-env /home/share/nsls_chenrl/ns-exo-port-20261119/jobs/szcs-env.sh \
  -- python3 experiments/ddconf/run.py run [campaign CLI arguments]
```

Use `--dry-run` to inspect the exact resource request and script without
submitting or writing. Submission directories cannot be reused. The script has
a shared-filesystem leader guard in case a scheduler invokes the command for
more than one replica. The campaign command itself must run only once and launch
all ranks through the collective launcher.

At the default 1024 MB per rank, initial geometries are 128/1, 256/1, 512/2,
1024/4 and 2048/8 ranks/nodes, with at most 256 ranks per node. These are plans,
not completed scaling results. At 2048 MB per rank, use 256/2, 512/4 and 1024/8
ranks/nodes with 128 ranks per node. Dry-run receipts show the per-node sum.
Memory per rank must be chosen from observed application footprint; CPU counts
alone do not establish that a case fits. The conservative szcs defaults are
450000 MB of schedulable ordinary memory and 592 usable cores per node; Dawn
remains 128000 MB and 32 cores. A 512-rank, one-node request at 1024 MB per rank
requires 524288 MB and is rejected before submission. Splitting it over two
nodes with 256 ranks each requires 262144 MB per node and passes the capacity
preview. An explicitly reviewed 128-rank request at 3072 MB per rank requires
393216 MB and also remains within the ceiling. Use
`--node-memory-mb` and `--cores-per-node` only after checking the chosen node
type. The queue defaults are q_hpcapp for szcs and normal for Dawn. A real
4-rank/2-node probe must pass before larger jobs are used. `--exclusive` is
optional and off by default; performance jobs should explicitly select it when
per-job CPU isolation is not established.

HMPI hostfile and environment forwarding follow the vendor's
[parameter guide](https://www.hikunpeng.com/developer/techArticles/20260528-4).

## Dawn Slurm verification and Python selection

The complete Dawn submission-to-collector chain passed in Slurm job 23277235
on f04r1n12: two ranks, one node, exit 0:0, observed physical CPUs 7 and 15,
runtime sampling for both ranks and collective sum 1. MPICH 5.0.1 used the
Slurm bootstrap. The original attempt 23277089 failed before MPI startup
because the compute node's bare `python3` could not import pathlib. The
submission adapter now pins its internal bootstrap to the submitting Python's
absolute `sys.executable`. Payloads beginning with bare `python` or `python3`
are pinned to that same interpreter; both requested and effective argument
vectors are recorded. An explicitly selected interpreter is preserved.

`launch.sh` loads the platform environment and `dawn-env.sh` before selecting
`BENCH_PYTHON`, checks Python >= 3.8 and forwards that absolute interpreter to
rank wrappers and samplers. The tested Dawn environment selects the installed
Miniconda Python 3.11.5. Do not assume the login and compute PATHs select the
same Python.

For this account, the verified Slurm submission uses an explicit account and
QOS:

```bash
source ./dawn-env.sh
"$BENCH_PYTHON" experiments/ddconf/platforms/submit.py \
  --platform dawn --ranks 2 --nodes 1 --queue debug,normal \
  --account siat_crl_2 --qos user_siat_crl_2 \
  --memory-mb-per-rank 1024 --timeout-seconds 300 \
  --project "$PWD" --submission-dir "$PWD/runs/ddconf/submissions/dawn-unique" \
  -- "$BENCH_PYTHON" experiments/ddconf/run.py run [campaign CLI arguments]
```

Use the compiler recorded by the selected PETSc build when compiling a probe.
The Dawn frozen archive contains MPICH mpiexec/mpicxx but not mpicc; a bare
PATH `mpicc` selected the unrelated HPC-X/Open MPI installation. The verified
probe used the matching original PETSc arch/bin/mpicc, then resolved its MPI
library through the frozen runtime. No global compiler or shell configuration
was changed.

## Resource preparation records

`resource_probe.py` reads CPU, memory, NUMA, cgroup and installed runtime
metadata only inside a compute allocation. Load the selected platform
environment first, then pass `--platform`, `--project`, optional `--executable`
and a fresh `--output` path. Version headers, build variables, configuration and
actual loaded PETSc library hashes are retained; no numerical solve is performed.

The dated [resource preparation record](resource-preparation-20261119.json)
includes the real szcs snapshot from job 2180299 on cn12038. It reports 608
physical cores, two sockets and 32 NUMA nodes (16 CPU and 16 memory-only nodes).
Total visible memory was approximately 565.0 GiB, but available memory at that
instant was only 22.7 GiB. That snapshot is not a reservation: large jobs must
request sufficient memory and recheck availability in their actual allocation.

The later `dnode -J cn12067` snapshot distinguishes the scheduler's resource
pools: physical visible memory is about 565 GiB, while Donau reports native
ordinary memory 514380 MB and a separate 64180 MB huge-page pool. It reserves
61440 MB ordinary memory and 16 CPU IDs for the OS, leaving 452940 MB ordinary
memory and 592 cores schedulable. These amounts are not interchangeable with
`/proc/meminfo` total or transient `MemAvailable`. The updated 450000 MB ceiling
is conservatively below ordinary capacity; it does not reserve that memory or
guarantee application fit. The dated preparation record retains the original
physical snapshot and adds this scheduler observation separately.

The v3 runs were prepared with the older capacity ceiling. Their actual P32
request (65536 MB) and P128 request (262144 MB) remain below the newly observed
ordinary limit; their source, binary, requests and results are left unchanged.

For an explicitly selected **single-node** HUCX diagnostic or campaign profile,
source the reviewed platform environment and `export UCX_TLS=sm,self` before
calling the common entry point inside the allocation. This is an opt-in
environment setting; the launcher does not change the default transport.
The launcher rejects an SZCS allocation with multiple hosts when the selected
allowlist contains only `sm`/`shm`/`self`. A successful single-node test does not
validate inter-node communication.

Job 2181149 verified this setting on cn12128 with 128 actual ranks and 128 distinct
bound cores. The MPI_DOUBLE payloads were 1048576, 24259080 and 172415760 bytes;
every value was checked on every rank and collective mismatch totals were zero.
All 384 rank/stage receipts passed, and all actual rank environment records
contained `UCX_TLS=sm,self`. This is a communication correctness gate, not a
solver scaling result. Raw results and compute-node `ucx_info -v/-f/-d` captures:
`/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-platform-dev-20261119/ns-exo/runs/ddconf-platform/bcast-transport-20261119-220503/sm-self/`.

Transport settings are forwarded explicitly through Donau's `/usr/bin/env`
payload, or Open MPI's `-x` path. Set `UCX_*`, `UCG_*`, `HCOLL_*` settings and
the recorded MCA selectors before launch; arbitrary unrelated environment
variables are not added to this forwarding set. Every
`rank_records[i].transport_environment` is a version-1 object with
`stage=after_launcher_before_exec`, `recorded_keys` and `values`. Baseline keys
are always present; unset keys have JSON null values. Additional set UCX/UCG/
HCOLL keys are included. The launcher checks that explicitly requested settings
actually reached every observed rank. Top-level
`transport_environment_requested` describes only the controller's request and
must not substitute for per-rank observations. These values record the actual
process environment, not UCX's internal wire-transport choice.

The [OpenUCX FAQ](https://openucx.readthedocs.io/en/master/faq.html) documents the
shared-memory aliases and environment selection. The
[HMPI tuning documentation](https://www.hikunpeng.com/doc_center/source/en/kunpenghpcs/hpcindapp/tngg/topic_0221266045.html)
describes UCX P2P/collective integration. Use the installed HUCX `ucx_info`
results for device and transport availability; do not infer device support
from examples for a different vendor's hardware.
The installed real-double/32-bit-index PETSc is a 3.25.3 development build
(`PETSC_VERSION_RELEASE=0`) using GCC 12.3.1, HMPI/KML 25.2.1 and
`-O3 -mcpu=tsv110`. Its actual loaded library hash matches the configured
prefix. These preparation facts are not application scaling results.

## SZCS transport gates, 2026-11-19

Three fresh, exclusive diagnostic allocations used the same MPI-only executable
(`sha256=23f64afa18bb6e72db7cdcf17d23be99cb4e6c51c1077e3b6ba0fd9094c8c9f1`),
128 ranks, 1024 MB per rank, and the three payload sizes above. The installed
HUCX 1.15.0/v26.0.x build reported TCP, shared-memory and self transports in
compute-node `ucx_info -d`; the TCP test selected no guessed network device.

| Actual environment | Job and placement | Result | Compact audit |
| --- | --- | --- | --- |
| `UCX_TLS` unset | 2181148, cn12108, 128 ranks | Failed/255: same-node RoCE UD timeout before the first payload completed | [default](evidence/20261119/bcast-default-128.json) |
| `UCX_TLS=sm,self` | 2181149, cn12128, 128 ranks | Passed: all 384 rank/stage receipts, every value correct | [single node](evidence/20261119/bcast-sm-self-128.json) |
| `UCX_TLS=tcp,sm,self` | 2181240, cn12069/cn12071, 64 ranks each | Passed: all 384 rank/stage receipts, every value correct | [two nodes](evidence/20261119/bcast-tcp-sm-self-2nodes-128.json) |

Both successful tests observed exactly ranks 0--127, one bound CPU after
`MPI_Init` on every rank, collective rank sum 8128, and the explicitly selected
`UCX_TLS` in every pre-exec rank record. Their largest rank high-water memory
was 194793472 and 196792320 bytes respectively. The audits retain controller
hashes checked against submission-time plans, executable hashes, raw artifact
paths, receipt-manifest hashes, environment groups and per-stage checks. No raw
large log is duplicated in the repository.

The shared-memory profile is restricted to one node. The two-node TCP result is
a communication correctness gate with its own runtime identity; it does not
validate larger rank counts or establish a PDE scaling curve. Default, shared
memory and TCP application timings must remain in separate groups. The default
failure is retained as an infrastructure failure rather than a numerical
solver failure.

To reproduce a probe, compile `mpi_bcast_probe.c` with the selected HMPI compiler,
create a fresh controller and submission directory, and submit through
`submit.py`. The controller must source the reviewed environment, explicitly
select the candidate, set a fresh `DDCONF_RUN_DIR`, then invoke the common
launcher. For example, inside an allocated two-node/128-rank job:

```bash
source /home/share/nsls_chenrl/ns-exo-port-20261119/jobs/szcs-env.sh
export UCX_TLS=tcp,sm,self
export DDCONF_RUN_DIR="$FRESH_PROBE_DIRECTORY/launch"
exec bash experiments/ddconf/platforms/launch.sh szcs 128 \
  "$PWD/build/ddconf_mpi_bcast_probe"
```

The tested two-node submission requested `--ranks 128 --nodes 2
--ranks-per-node 64 --memory-mb-per-rank 1024 --timeout-seconds 900 --exclusive`.
The single-node tests requested 128 ranks on one node and 600 seconds. None of
these commands should run outside a scheduler allocation or reuse an evidence
directory. Raw profiles remain below
`/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-platform-dev-20261119/ns-exo/runs/ddconf-platform/bcast-transport-20261119-220503/`.
