# Fixed baseline runtime-evidence retries

This controller revision is based on formal SDK003 commit
`01804c23b533adcbf507b4f838f9cce82b5f547b`. The baseline APP, numerical source,
capacity controller, hardware SDK004 and runtime auditor remain byte identical.
It does not repair or promote any failed original job.

Two IDs have a fixed policy; all other IDs retain the original command and
bootstrap path:

| New ID | Preserved failed ID/job | Required accepted same-method parent | Main observation |
| --- | --- | --- | --- |
| `linear-p256-hand-005` | `linear-p256-hand-003` / 2192025 | `linear-p256-hand-004` | 10 seconds |
| `linear-p256-centerline-006` | `linear-p256-centerline-003` / 2192630 | `linear-p256-centerline-002` | 2 seconds |

The hand original has 256 placement records and 255 runtime records, with rank 0
absent. Its original sampler did not record skip reasons; the precise cause is
unknown. The longer interval provides another opportunity to observe ranks and
does not supply the missing observation. The centerline original failed in the
hardware stage before the main program. Its new ID preserves the original
two-second observation protocol. Neither retry grants future acceptance.

`large_baseline_repeat_retry.py` appends the hand row to the exact 31-row plan,
then appends centerline to that preserved 32-row revision. It verifies the closed
failed execution, native terminal, original preparation/final and an accepted
same-P/method final by their fingerprints. Every old row and field is preserved.
The tool only reads metadata and writes a fresh plan file. It has no submission,
native-query or MPI capability.

The fixed duration is exported by the native bootstrap after the profile is
sourced and by the inner `/usr/bin/env` around public `run.py`. That inner env
also restores the request's actual `BENCH_PYTHON`: the unchanged legacy profile
wrapper sets it from its first command argument, which is now `/usr/bin/env`.
The controller checks the actual launcher duration and its explicit forwarding
assignment. The unchanged auditor still requires all 256 observed ranks, physical
binding, same-allocation coverage, runtime libraries and the original numerical
target. A ten-second label cannot make the original 255-rank evidence pass.

The ten-second result is a separate observation protocol and must not be pooled
with original two-second measurements. The final and plan state this distinction.
The two-second centerline retry remains in the original observation group if its
complete actual acceptance succeeds. A dry-run is only preparation evidence.

ROOT also authorized a separate ordinary `linear-p256-hand-006` measurement to
complete the original two-second timing group. `large_baseline_hand006_repeat.py`
only appends this ID to the exact 33-row plan and requires the actual accepted
`hand-004` prerequisite. It uses original formal SDK003 and its unchanged default
bootstrap/public command, rather than the fixed ten-second path. Its future
actual launcher must report two seconds and satisfy all original strict checks;
the metadata tool grants neither observation nor numerical acceptance.

## Verification and execution checklist

1. Run the original final-controller controls, fixed-duration controls and
   metadata controls on Windows, Linux and the actual ARM Python 3.9 installation.
2. Check the frozen baseline capacity/runtime/APP source hashes. Inspect the
   source diff and independent review before installing into a fresh SDK path.
3. On actual Linux, intercept the real baseline launcher's subprocess call before
   MPI to inspect the forwarded 10/2-second assignments. Mark the allocation as
   mocked; this is not compute or binding evidence.
4. Publish and verify a complete Git archive, all regular source bytes and link
   payloads without following geometry links. Keep the source tree read-only and
   installation controls outside it.
5. Create fresh 32/33-row metadata and fresh requests. Retain source, plan, failed
   proof, accepted-parent and publication fingerprints. Run official prepare and
   public/native dry-runs; preserve any failure.
6. Hand the exact submission argv and review bundle to ROOT for the unique
   submission and broker. This source change does not submit or arm an observer.
7. After execution, require the actual 10/2-second launcher value and all original
   runtime/numerical/finalize checks. Retain every failure and report construction,
   numerical convergence and formal acceptance separately.
