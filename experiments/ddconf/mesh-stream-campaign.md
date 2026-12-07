# Allocation-only preparation and reader controller

`mesh_stream_campaign.py` previews by default. It never submits a job, builds a
utility, edits the application, or automatically retries. Root owns scheduling.
`prepare --run` requires a passed small backend gate, the matching pinned utility
binary/build/script/actual PETSc library, and an allocation receipt for one node,
one replica, at least 16 cores and 262144MiB. The C++ sort is currently one worker;
reserved cores do not imply a measured 16-thread throughput improvement.

Set these paths after the application freeze and small gate are ready:

```bash
APP=/home/share/nsls_chenrl/ns-exo-port-20261119/campaigns/ddconf-large-stream-v7-20261120/ns-exo
CAMPAIGN=${APP%/ns-exo}
A=/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-stream-oracle-dev-v3-20261120/ns-exo
B=/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-cache-reuse-cap-dev-20261120/ns-exo
OUT=$CAMPAIGN/stream-proof/prepare-001
CACHE=$APP/runs/ddconf/mesh-inputs/fine1-cache-v7
# GATE is the passed gate from C's independent small validation, not a
# generation receipt and not any of the preserved failed controller receipts.
```

Preview the actual preparation (omit `--backend-proof` while it is pending;
such a preview explicitly reports that execution is blocked):

```bash
python3 "$APP/experiments/ddconf/mesh_stream_campaign.py" prepare \
  --source "$APP/geometry/patient/cm/clipAndRemeshFine1_red1_cm.e" \
  --output "$OUT" --cache-output "$CACHE" --scratch-root "$CAMPAIGN" \
  --oracle-script "$A/experiments/ddconf/mesh_stream.py" \
  --oracle-driver "$A/build/stream-oracle-003/mesh_stream_tool" \
  --cache-script "$B/experiments/ddconf/mesh_cache.py" \
  --cache-driver "$B/build/cache-reuse-002/mesh_cache" \
  --source-backend indexed --backend-proof "$GATE" \
  --disk-limit-bytes 1099511627776 --buffer-mib 256 --euler-characteristic 0 \
  --total-seconds 21600 --oracle-seconds 5400 --conversion-seconds 10800 \
  --sort-seconds 3600 --comparison-seconds 1200
```

A preview reserves its output directory. Use a new output/cache path for the
actual run, adding `--run --allocation-receipt ABSOLUTE_SUBMISSION_JSON` inside
the allocation. The explicit backend is passed as B's `--exodus-reader`; builtin
key reuse comes from the small gate's actual observed boolean. No fallback is
allowed. The chosen aggregate monitor root is the exclusive campaign directory,
including the frozen application, cache under `ROOT/runs`, all private proof
files and retained previous failures. Do not use `/tmp` or unwritable scratch.

The exact byte model includes raw candidates `(11T+V)E`, `4T I`, source labels,
partitions, initial runs, all retained merge levels, canonicals and additional
reader copies. It never assumes bucket balance. Euler estimates are optional
and conditional; observed raw counts replace them. For the new Fine1 header,
the explicitly conditional chi=0 estimate is 82,552,396,960 bytes per full set.
It is not a measured topology or a completion-time prediction.

Each stage is capped by the single controller-wide remaining deadline minus
60 seconds. Each tool's new binary cap is reduced to the remaining aggregate
space minus 16MiB. Producer cap defaults to 160GiB per rank and reader cap to
8GiB per rank. The aggregate scan is budget monitoring, not a filesystem quota;
HDF5/log writes may exceed the budget between snapshots. Unconditional scans
before and after every stage reject an over-budget attempt, including a quick
child. Shared-FS publish/cleanup races skip disappeared files only in snapshots.
The stable final scan remains mandatory.

Existing frozen source/input symlinks have a narrow exception: the controller
pins committed Git mode-120000 entries (excluding `ROOT/runs`) and checks each
link body against its Git blob. A saved allowlist records their link-byte size
and target-payload hash. Every scan verifies that each pinned item is still the
same link, counts only `lstat` link bytes, and explicitly prunes linked
directories. Targets are never followed. Missing, replaced, changed, untracked
or output links fail. Original owned-output path components are checked before
resolve/mkdir so a link ancestor cannot hide a write outside the campaign.
The real Linux frozen-clone regression retains all 60 repository links:

```bash
python3 verify/check-ddconf-stream-links.py
```

Observed local descendants are followed across new sessions using PID and
start ticks. Timeout, cap or monitor failure triggers postorder TERM/KILL and
records remaining processes. Remote rank termination is delegated to the owned
launcher/scheduler and is not falsely reported as independently observed. All
failed outputs remain. Memory/cgroup/quota observations retain their scope and
unknown values. The nested-session and monitor-fault fixtures are executable:

```bash
python3 verify/check-ddconf-stream-campaign.py
```

After `prepared.json` passes, `reader` needs only that receipt, the same pinned
utilities, a new output directory, explicit `--ranks P`, actual per-node memory
budget and its own matching allocation receipt. It issues HDF5 probe, bounded
sort, exhaustive comparison and a new P-specific admission. It never invokes
raw oracle or source conversion. `--previous-reader SORTED_JSON` can retain an
explicit union of proven P values; otherwise each new admission covers only the
current P. `--reuse-oracle SORTED_JSON` is available for a new preparation attempt
after an earlier partial failure, provided its full source identity still agrees.
