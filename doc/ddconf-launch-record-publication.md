# Launcher record publication and bounded visibility

The original candidate P256 capacity job `2191715` remains failed. Its solver
reached `BENCH ready setup_s=1592.776656560` and completed, and `drun` exited 0.
The subsequent old launcher failed with `Expecting value: line 1 column 1` while
loading a rank or affinity JSON. The exception did not include a path. All 256
rank-placement files and all three runtime-affinity windows are valid in the
closed archive. This supports investigating a visibility/publication race; it
does not identify the specific historical file or prove the exact filesystem
failure. No old result or original evidence is rewritten.

The old rank wrapper opened the final rank filename and then streamed JSON into
it. The affinity sampler could therefore encounter that final name during a
partial write. The sampler used a temporary-file rename for its own snapshots,
but the launcher still performed both JSON reads without a visibility retry.

The isolated revision changes only the launcher, rank wrapper and sampler:

* Each rank record is serialized into a private same-directory file, flushed and
  fsynced before no-replace link publication; its private link is then removed.
  This links only the newly created inode, never an existing input/evidence file.
  A publication failure retains the private file. A duplicate final rank record
  cannot overwrite the first record.
* A sampler publishes each complete snapshot by the same helper and atomic
  replacement owned by that sampler. Its final snapshot explicitly marks
  completion. Each new rank record declares the exact local host/window
  filename; path traversal or an inconsistent window is rejected.
* Collection has one global visibility-retry deadline, default 15 seconds
  (`DDCONF_RECORD_VISIBILITY_SECONDS`, finite 0..120), not that delay per rank.
  Every present record gets at least one actual read even if valid large-scale
  sequential processing has already used that interval. Existing valid records
  are not rejected merely for processing time. Missing/empty/truncated records
  can become readable within the shared retry bound.
  Syntax-incomplete JSON and an observed changing file can retry. Complete
  semantic failures (duplicate keys, nonfinite values, non-object records) fail
  immediately, even if another writer would later replace them with good JSON.
  Permanent bad JSON, wrong rank IDs,
  oversized files, missing coverage and foreign/bad runtime samples fail. A
  valid JSON record with the wrong schema/identity does not get a retry that
  could erase the semantic failure. Permission/EIO failures are not hidden as
  transient visibility. Errors and the read journal include filenames, byte
  counts, attempts and deadline; every original record stays in place.
* All runtime windows are retained and all samples undergo the original physical
  binding check. A completion marker cannot substitute for rank/CPU coverage.
  Historical rank records without window declarations remain readable; their
  existing runtime windows are all collected and their actual coverage checked.
  Explicit sampling duration zero retains its no-sampler diagnostic contract,
  with empty runtime coverage explicitly recorded. It supplies no performance
  qualification. Local/Dawn/Donau allocation and transport logic are unchanged.
* If MPI itself returned 0 but record acceptance fails, the launcher now exits 3
  and writes a failed launch receipt. It never changes the retained native MPI
  exit or mistakes an observational failure for a numerical solver result.

The reader limits individual rank/window files to 16 MiB and cumulative collection
to 256 MiB/8192 attempts. Every actual retry read contributes its bytes and attempt
to the shared journal and budget, not only the final successful parse. Final combined launcher evidence has no single-record size
cap: it is streamed with `iterencode` into a private inode and then atomically
published, preserving the original ability to write P1024/P2048 metadata larger
than 16 MiB. The
independent numerical/runtime/native gates remain mandatory and are not replaced
by successful JSON publication.

The no-MPI test suite additionally writes/reads an aggregate larger than 16 MiB,
processes 1024 already-present records after the retry interval, rejects an entire
topology containing even one malformed item, and exercises delayed missing/empty/truncated records, final
names invisible before fsync, no-overwrite publication, bounded global waits,
permanent corruption and size/permission failures, missing/misnumbered ranks,
zero-duration and historical schemas, declared windows, physical coverage even
with completion set, and a bad earlier sample retained across multiple windows.
The original platform allocation/binding/transport suite is also run.

An offline replay copies only archived small records to a private local fixture,
verifies their original SHA256, and exercises the new collector and the original
binding/transport checks: 256 ranks on `cn12057,cn12098`, three windows containing
383 envelopes, all pass for the **current closed bytes**. This is not a repaired
capacity certificate or a new MPI run. The old failure and all original raw files
remain immutable; a future actual attempt needs its own full closure.

The first real two-node probe, 2192228, failed before either rank wrapper ran:
drun reconstructed the inline Python `-c` argument as unquoted shell source.
Both hosts reported a shell syntax error, MPI exited 255, and no rank records
existed. The later missing-record error is a consequence; it does not qualify
the new publication path. That failed attempt is retained unchanged. A separate
probe revision passes a pinned `publication_probe_worker.py` file path instead;
its no-MPI Linux regression also executes the payload through this shell layer.
