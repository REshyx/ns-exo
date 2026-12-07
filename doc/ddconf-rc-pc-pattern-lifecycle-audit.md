# Public matrix duplication and PC pattern invalidation audit

This is source-level design evidence, not a qualified implementation. It reads
the current configured PETSc tree associated with installed lib48 and the
unchanged application `centerline_pc.cxx` (SHA-256
`a5b9f6c38df2f6462eec8ed689d913564a113e28032c15c81e108ce6fa91532c`).
There is no complete immutable historical PETSc source inventory. Exact source
snapshots and line anchors are recorded in the companion JSON; actual behavior
still requires controlled tests against lib48.

The separate state diagnostic 2188693 preserved the original failure. Its P1
callback-2 measurements are beforeNZ=2, replacementNZ=2, historyMax=2. The first
callback's complete matrix and actual symbolic/numeric events were independently
checked, but no later positive callback or P2/P4 execution occurred. These facts
are not a successful generic, PDE or performance gate.

## MatDuplicate is not a complete metadata or cross-object state clone

The common wrapper `matrix.c:5088–5133` copies selected VecType, stencil,
no-off-process flags and DM/COO composed objects, propagates symmetry for
`MAT_COPY_VALUES`, and increases the new object's state. It does not copy the
three nullspace fields or variable block-size array.

The SeqAIJ implementation references row/column layouts, copies CSR structure
and selected type options, and explicitly assigns the old nonzero state
(`aij.c:4866–4948`, especially 4944). Fixed block sizes and L2G follow those
layouts; general `bsizes` and nullspaces are separate fields.

The MPIAIJ implementation duplicates its diagonal/off-diagonal SeqAIJ children
and layout metadata (`mpiaij.c:2976–3035`). It does not explicitly copy the parent
nonzero-state field. A later MPI assembly derives the parent state from the
children (`mpiaij.c:839–842`). The exact runtime state of a newly duplicated
MPIAIJ object was not measured by this audit. Neither implementation establishes
a globally ordered state across different Mat objects. Arbitrary composed
application objects, including the reserved graph-history key, are not copied by
the common wrapper's selected-object whitelist.

## A NULL operator roundtrip invalidates one direct PC's counters

`PCSetOperators` sets cached `matstate` and `matnonzerostate` to -1 only when the
Pmat pointer changes (`precon.c:1288–1292`). Publicly detaching both operators and
restoring held A/P references reaches that branch even when the final P pointer
is the original one. Strong references must be acquired before detach; borrowed
`PCGetOperators` pointers can otherwise be destroyed. This is a fixed-layout
strategy and requires reuse-preconditioner=false, since `PCSetUp` can return
early when reuse is enabled (`precon.c:1087–1108`). It is not implemented here.

For ASM, the DIFFERENT flag destroys old submatrices and extracts fresh ones
(`asm.c:277–298`); new submatrix pointers reach persistent sub-KSPs at 403.
However, the existing domain/overlap index sets are retained because
`setupcalled` is not reset. This can be appropriate for explicitly fixed domains,
but it is different from `PCReset_ASM`, which also resets child KSPs and destroys
domains, scatter/work vectors and multiplicative blocks (`asm.c:645–679`). A full
reset can change rebuilt domain signatures and must not silently alter a cohort.

Actual factor-event checks are still required. A passing residual alone cannot
prove that the intended symbolic/numeric lifecycle ran.

## The application shell has additional owners

The configured Shell PC constructor has no reset operation
(`shellpc.c:915–963`); a generic outer `PCReset` does not reset application context
objects. `CenterlinePCSetUp` forwards the same A/P pointers to `cl->inner` at 1149
and independently to `cl->post` at 1093. These child PCs have their own state
caches. Resetting the outer shell alone cannot qualify their update behavior.

For the 3D hand space, `CoarseMeshPCCreate` enables Galerkin at 304. Once `cl->A`
exists, setup uses `MatGalerkin(..., MAT_REUSE_MATRIX, ..., &cl->A)` at 1155.
The PETSc wrapper selects PtAP when restriction and interpolation are the same
object (`matrix.c:11522–11555`). The generic product replacement code only
rebuilds symbolic data for selected type/symmetry changes
(`matproduct.c:229–285`); it provides no general changed-graph reanalysis promise.
Specific product backends may reject incompatible reuse, which is different from
proving safe reuse.

A future registered protocol must therefore define child inner/post invalidation,
old RAP product disposal and INITIAL reconstruction, and coarse KSP factor
refresh together. Destroying only a product descriptor and then requesting
REUSE is not a complete policy. Fixed coarse vector layouts, explicit nullspaces,
subdomain signatures and all reference ownership also need validation. A Mat
strongly owning its PC while that PC owns the same Mat creates a cycle unless
the registration has an explicit detach/lifetime contract.

No source in PETSc, the frozen applications or active jobs was changed during
this audit. No extra MPI, solver, scheduler or observer invocation was made.
