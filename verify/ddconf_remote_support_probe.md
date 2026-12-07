This two-rank probe checks the collective remote P1 support helper without a
mesh generator or input files. Rank 0 owns one tetrahedron, constrains one
velocity component, and has no queries. Rank 1 owns no coarse cells and asks
for one interior and one global exterior point. It checks the physical weights,
the constrained column `-1`, all remaining nonlocal global column numbers, and
preservation of every member of the unresolved exterior candidate. A second
call with no queries on either rank must also complete.

Build from the repository root after loading the pinned PETSc/MPI environment:

```sh
mpicxx -std=c++11 -O2 -I"$PETSC_DIR/include" \
  verify/ddconf_remote_support_probe.cxx src/fem/mesh_transfer_remote.cxx \
  -L"$PETSC_DIR/lib" -Wl,-rpath,"$PETSC_DIR/lib" -lpetsc \
  -o verify/ddconf_remote_support_probe
```

Run through `experiments/ddconf/platforms/launch.sh szcs 2` **inside a real
two-rank allocation**, with an existing fresh `DDCONF_RUN_DIR`. The expected
first report is `moved_vertices=2 queries=1 repaired=1 unresolved=1`, with 136
bytes of coordinate/index/response payload for double precision and 32-bit
PETSc indices; the second report has zero queries. The final marker is
`DDCONF_REMOTE_PROBE passed=1`.

SZCS job 2180555 ran this probe on cn12038 and cn12039 on 2026-11-19 and passed
all assertions; its launcher evidence also passed. Raw evidence remains at
`/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-platform-dev-20261119/ns-exo/runs/ddconf-platform/remote-support-probe-20261119-210153/`.
This is a correctness probe, not a scaling measurement. Nonlocal columns here
are owned by the responder; responder-side halo columns require the distributed
E2 mesh test as a separate check.

`BENCH transfer_remote` reports application request and response payload as
`bytes`. `bbox_logical_bytes` and `counts_logical_bytes` describe logical
inter-rank collective payload, excluding self-copies and MPI implementation
details. `comm_max_seconds` is the maximum, across ranks, of the sum of elapsed
time in bbox/count/query/response collectives; it includes waiting for peers.
`total_max_seconds` includes support evaluation and packing as well. Both timings
exclude the final statistics reductions. Each rank stores O(P) coarse bounding
boxes, so this prototype does not establish optimal communication at large P.
