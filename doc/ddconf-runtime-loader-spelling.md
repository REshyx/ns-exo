# Runtime loader spelling and retained file identity

Native job `2191858` failed in the formal controller before its main solver
launched. Its original evidence remains failed. The actual host was `cn12115`.
The pinned build-derived probe config named
`.../petsc-arm64-opt/lib/libpetsc.so.3.025`, while the same-job host `ldd` named
`.../petsc-arm64-opt//lib/libpetsc.so.3.025`. Frozen SDK004's own verifier already
uses `os.path.normpath`; the independent formal verifier compared raw strings.
Changing the loader review cannot change this config field: the frozen probe
derives it directly from the immutable build receipt's original `ldd`.

`large_runtime_audit.loader_path` now accepts only this narrower equivalence:
redundant interior POSIX separators. It rejects relative paths, dot/parent
components, a leading `//` root, trailing slash and control/whitespace. It does
not resolve paths on the auditor's host or accept an arbitrary basename, alias,
different prefix or SONAME. Both original path spellings stay in the original
records. The same spelling policy applies to all seven KML loader paths.

The independent content checks remain mandatory: all seven actual per-host
descriptors must have positive byte counts, SHA256, an explicit absolute
`resolved_path`, the same real path and content as the pinned config/review,
and compatible recorded raw paths. The host witness still binds the actual
elected worker, app/profile before/after, loader environment and original `ldd`.
The frozen probe, external observer, native allocation protocol and app are not
modified.

The existing SDK004 host witness hashes the seven KML files, not PETSc on each
host. The replay therefore does **not** invent a historical per-host PETSc hash.
It separately verifies the pinned review/build actual PETSc identity (48cd...) and
the lexical host `ldd` correspondence. At main entry, the unchanged public
`run.py::runtime_dependency_match` independently resolves and hashes the current
loader-selected PETSc, compares it with its actual-library receipt and build,
and rejects a different prefix library. The later
`large_run_audit.provenance` compares build/prelaunch/actual-launch library
contents and normalized complete `ldd` maps; the final strict runtime audit
replays the full probe and same-allocation main CPU/library closure again.
This patch adds no bypass for those downstream checks and does not qualify the
unexecuted main run.

The closed original probe was replayed offline using 153 small originals
(3,112,099 bytes), including original external RUNNING capture, 128 ranks and
one host. Five mutations of copies—different PETSc prefix/SONAME and KML
SHA/byte-count/real-path changes—were rejected. No native query, MPI, mesh scan or
library hash was performed during replay. An initial local replay adapter
incorrectly passed a `{files:...}` wrapper to the existing list-only resolver;
that precheck failure was retained. The corrected replay's success is a raw
probe consistency result, not a rewrite of `2191858`.

The synthetic suite additionally accepts only duplicate-separator spellings and
rejects traversal/dot/root aliases, missing real paths and conflicting library
identities. Its fabricated main success is parser/contract coverage, not a real
compute result. Real PDE and performance acceptance still require a new reviewed
attempt and all original numerical/native/public gates.
