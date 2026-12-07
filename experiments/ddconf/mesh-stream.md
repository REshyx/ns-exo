# Exhaustive topology cache records

`mesh_stream.py` is a separate netCDF oracle and external sorter. It never
submits jobs or builds a PETSc DM. A cache admission covers only the actual
reader rank counts in its proof; it does not admit PDE solves or memory use.

The shared `mesh_stream_format.hxx` defines `ddconf-mesh-stream-v1`:

| Stream | Bytes | Meaning |
| --- | ---: | --- |
| E | 104 | Depth, zero padding, 1–4 numerically sorted binary64 XYZ vertices |
| I | 128 | Actual cell-cone triangle E key and its opposite vertex XYZ |
| L | 120 | E key, registry index, reserved zero, signed int64 label value |

All coordinates retain their binary64 value; only negative zero becomes
positive zero. Registry names are sorted by UTF8 bytes, and complete names,
default values and output flags are compared. All labels, including `depth`
and `celltype`, are emitted. Physically coincident distinct owned entities are
rejected. The producer separately verifies actual simplicial cones and positive
PETSc cell geometry. The oracle checks positive original Exodus determinants.

The oracle reads coordinates into a packed 24-byte-per-node vector and reads
connectivity and all SideSet/NodeSet entries in bounded chunks. It independently
derives all edges/faces and resolves the four original Exodus TET4 side numbers.
SideSet references are private 32-byte records sorted by global element ID,
then joined to the same single sequential connectivity scan. This avoids a
netCDF connectivity read for every boundary face. Missing and explicitly empty
SideSet names both use the reader's `Face Sets` fallback. The source summary
records connectivity/vector chunk calls and verifies zero per-face random reads.
Only its derived edge/face candidates may be deduplicated. Neither original
vertex/cell duplicates nor duplicate owned cache records are discarded.

```bash
python3 experiments/ddconf/mesh_stream.py build --output build/mesh-stream
python3 experiments/ddconf/mesh_stream.py oracle --driver build/mesh-stream/mesh_stream_tool \
  --source geometry/input.e --output runs/oracle --buffer-mib 256 \
  --disk-limit-bytes 1099511627776 --bucket-bits 6
python3 experiments/ddconf/mesh_stream.py sort --driver build/mesh-stream/mesh_stream_tool \
  --input runs/conversion/prewrite/stream.json --output runs/prewrite-sorted \
  --buffer-mib 256 --disk-limit-bytes 1099511627776 --bucket-bits 6
# Apply sort to each actual reader stream group, then:
python3 experiments/ddconf/mesh_stream.py compare --oracle runs/oracle/sorted.json \
  --prewrite runs/prewrite-sorted/sorted.json --reader runs/reader4-sorted/sorted.json \
  --expected-reader-ranks 4 --output runs/comparison.json
python3 experiments/ddconf/mesh_stream.py admit --comparison runs/comparison.json \
  --generation runs/conversion/generation.json --output runs/admission.json
```

New builds may explicitly select `build --sha256-backend openssl-evp` and
`--optimization-level O2|O3` (defaults: `portable`, `O2`). Fast-math is disabled.
The driver rejects a requested backend different from its compiled backend.
The build records the actual compiler-resolved OpenSSL headers and `ldd`
provider file; each operation records and checks the actual loaded provider
via `dladdr`, including resolved path, bytes, SHA256 and version. Portable
builds retain the self-contained SHA implementation. Use the wrapper frozen
with A003 for its existing receipt; a new wrapper requires the explicit new
backend receipt. All E/I/L bytes and geometry checks remain the same, and any
new utility must pass a fresh small complete-record equivalence gate before
being selected for large preparation. This option alone establishes no speedup.

All paths must be new. A byte cap is mandatory, checks current filesystem free
space, and covers this invocation's generated binary/sort files plus a 1MiB
metadata reserve. Retained proof directories need a separate aggregate caller
budget. The packed coordinate vector and sort buffer coexist during the oracle;
the process RSS is recorded and is not bounded by the sort-buffer argument alone.
Successful private partition/run files are removed only after all canonical
outputs and geometry checks pass and `driver-result.json` exists. The explicit
cleanup plan and per-file journal remain. On failure no scratch cleanup occurs.

Sorting and fan-in-32 merging occur in C++, using the configured bounded buffer;
Python only reads small JSON and compares complete binary files in 8MiB chunks.
Native progress is emitted at stage boundaries and at most once per configured
interval (default 30 seconds) within a stage; resource receipts include wall,
user/system CPU seconds and Linux `ru_maxrss` in KiB. No extrapolation from toy
wall time is used to assert that a large conversion fits a requested deadline.
FNV selects deterministic buckets and SHA256 records artifact identity. Equality
always reads and compares every byte. The geometry merge verifies entity/label
membership, depth/celltype, positive nondegenerate volume, face incidence 1/2,
opposite sides for internal faces, complete unique Face Sets boundary coverage,
and each set's area and outward area-normal. For TET4, `I=4T=2F-boundary_faces`.

Failure diagnostics are `failure.json` (native data/runtime code) and
`controller-failure.json`; a timeout/crash without a matching native data error
does not count as an expected negative test. The small regression is:

```bash
python3 verify/check-ddconf-mesh-stream.py --driver build/mesh-stream/mesh_stream_tool
```

`schema_version=2`, policy `streaming-exhaustive-v1` admissions retain raw,
same-conversion prewrite, exact comparison, generation, build/runtime/library and
P-specific reader proof identities. Adding a new P reuses the existing raw and
prewrite canonical baselines and creates a fresh reader/comparison/admission.
