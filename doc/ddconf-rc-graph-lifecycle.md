# RC structure and persistent-PC lifecycle diagnostic

This standalone tool tests `wk_rc_graph::Ensure` from an exact, frozen candidate
header. It does not include the FEM application and does not qualify PDE,
boundary constraints, production ASM decomposition, or performance. Production
y30 off/on frozen-system validation is a separate gate. Defaults of the solver
and all existing experiments remain unchanged.

The final candidate for the proposed MPI gate is B's commit
`ef3bd4f71ba9c39ba867e142e498f72605ee55a2`, header SHA-256
`28f04fd19f1951cc0a2ed2183c8d2a1843a2b378a6ba05ad97e5e281b08be422`.
The earlier 7a38/af403 compile remains only its own software-build record.
The driver requires the fixed `RC_GRAPH_*` refusal contract and typed 13-integer
IS history. A different header must be explicitly repinned and requalified.

The six-row real CPU AIJ matrix has a strict diagonal base and two overlapping
outer products. The 1/2/4-rank ownership layouts are respectively `[6]`, `[4,2]`,
and `[2,2,2,0]`. Each matrix carries a real DMPlex object, separate row/column
L2G mappings, two non-NULL zero-dimensional nullspace objects, a non-NULL
constant nearspace object, fixed block sizes 2, nonempty variable block sizes
on nonempty ranks, and explicit vector type/name/prefix. Object reference counts
are read through the public API before and after Ensure and after all Mat/KSP
objects are destroyed. This checks those public references; it is not a general
allocator-leak proof.

The reference retains the original outlet/owned-row/column `ADD_VALUES` order.
The candidate runs Ensure and then the same numerical loop. Seven positive
callbacks cover inactive tangents, activation, new values on the same graph,
overlapping activation, numerical zeroing with stored graph retained,
reactivation, and a fresh Mat attached to the same persistent KSP/PC.

Both persistent PCs use ASM/RESTRICT with an explicitly fixed full six-DOF
outer IS on every rank and each rank's actual owned-row inner IS. This deliberate
small decomposition makes every factor see the entire graph, including changes
which ordinary block Jacobi would miss. Sub-KSP is PREONLY with PETSc ILU(0).
Actual PETSc `MatILUFactorSym` and `MatLUFactorNum` counters are sampled around
setup and solve. A required symbolic refresh cannot be replaced by a passing
residual. Unchanged graph callbacks require symbolic reuse and numeric refresh.

The true graph-removal fixture uses `MatEliminateZeros`, not `MatZeroEntries`,
and explicitly assembles the MPIAIJ parent afterward (the pinned eliminatezeros
method changes the child SeqAIJ matrices):
the cached A outlet `{0,2,4}` and prospective B outlet `{0,2,5}` have equal stored
cardinality but different columns. The current candidate's monotonic-graph
contract must reject this before mutation with
`PETSC_ERR_SUP/RC_GRAPH_EXTERNAL_PATTERN_CHANGE`. The reference completes that
changed graph and must execute actual symbolic factorization again. This is an
explicit unsupported path, not candidate support for arbitrary external graph
replacement. Additional negatives cover private options, unknown matrix options,
unknown history object type, and malformed history schema. Exact error token,
code 56 for this PETSc contract, unchanged complete rows/state/metadata, and
unchanged public references are all required.

Per-rank JSON contains all six-row stored entries, including explicit zeros,
states, metadata, factor-event samples, RHS/solution/residual vectors, and exact
negative evidence. The independent stdlib checker derives the matrix from the
dyadic closed formula and checks full stored columns and float64 values, RHS,
closed solution and all four own/cross true residuals. It does not trust a rank's
`passed` flag by itself. MatInfo cumulative mallocs are not used as event counts
and are never subtracted across HeaderReplace.

Build inside a new ignored build directory after sourcing the approved platform
environment. `build` compiles only; it never executes a PETSc binary or MPI:

```bash
PY=/usr/bin/python3.9
TOOL=/absolute/frozen/utility/experiments/ddconf/rc_graph_lifecycle.py
"$PY" -B "$TOOL" build \
  --candidate-root /absolute/clean/candidate \
  --candidate-commit ef3bd4f71ba9c39ba867e142e498f72605ee55a2 \
  --candidate-header-sha256 28f04fd19f1951cc0a2ed2183c8d2a1843a2b378a6ba05ad97e5e281b08be422 \
  --output /absolute/clean/utility/build/rc-lifecycle-001 --timeout 180
```

The build copies the exact header and records source commits, original/copied
header hashes, compiler include dependencies, binary, PETSc config and actual
ldd-resolved shared library. Both repositories must be clean. `plan` validates
these identities without MPI and creates only a fresh small plan file:

```bash
"$PY" -B "$TOOL" plan --platform szcs --ranks 4 \
  --driver /absolute/clean/utility/build/rc-lifecycle-001/rc_graph_lifecycle \
  --platform-env /absolute/frozen/szcs-neon.sh \
  --run-output /absolute/clean/utility/runs/ddconf/rc-lifecycle-p4-001 \
  --output /absolute/controls/rc-lifecycle-p4-plan.json --timeout 180
```

ROOT can review one proposed allocation with one node, four replicas/core1,
2048 MiB per replica, exclusive, fixed NEON profile and TCP; total 900 seconds,
sequential P1/P2/P4 children capped at 180 seconds each. These are finite proposed
limits, not measured runtime or current submission authorization. Produce three
plans with distinct output paths. Only inside ROOT's allocation, execute each:

```bash
"$PY" -B "$TOOL" run --plan /absolute/controls/rc-lifecycle-p4-plan.json \
  --plan-sha256 EXACT_REVIEWED_PLAN_SHA256
```

The wrapper uses the existing platform launcher, observed rank/layout/binding
and PETSc runtime evidence, finite owned-process cleanup, and pre/post source and
input hashes. Every directory is exclusive and failures are retained. It never
submits, retries, cancels, raises budgets or modifies source. Final qualification
also needs ROOT's native scheduler terminal receipt; `result.json` alone is not
that receipt. All timings belong to this diagnostic and grant no performance
qualification.

Local bounded checks (no compiler or MPI):

```bash
python3 -B verify/check-rc-graph-lifecycle.py
```

## Append-only state diagnostic after 2188562

The original SDK004 job failed at P1 callback 2 with
`RC_GRAPH_STATE_NOT_NEWER`. P2/P4 never started. Its original source, guards,
budgets and all 46 archived originals remain unchanged. SDK004 wrote terminal
rank JSON only at successful end, so its first callback's exact factor counters
are unknown and cannot be reconstructed from a completion message.

The new driver writes exclusive per-rank JSON checkpoints before every Ensure,
after a successful Ensure, after each completed callback, and immediately after
an Ensure failure. Failure capture preserves the original nonzero PETSc exit.
The checkpoint contains complete public matrix/metadata snapshots, typed history
words, actual factor event samples, original error/message, and the last public
operator observation after solve. That observation is explicitly not a private
PC cached-state getter. Expected-negative attempts are also checkpointed before
their final acceptance assertion.

The source-only candidate for this append is B's commit
`6cfb05f128d18ec12875039075b62781fbba1465`, header SHA-256
`897e4e40cf67aa163ea538a3fd4621217ae8ed5b3018ac30828bdcdcb07a3fe1`.
Only the refusal branch adds a flushed bounded public-state diagnostic line;
the guard, error 56 and accepted numerical path are unchanged. No FEM application
is compiled or qualified for this diagnostic. A fresh standalone build copies
that exact header; old ef3 and SDK004 software records remain separate.

Plan only P1, using `plan ... --ranks 1 --purpose state-refusal --timeout 180`.
The proposed single-node allocation is one replica/core1/2048 MiB, exclusive,
fixed NEON/TCP and literal `!cn12062`, child cap180/controller240/native360.
The original seven callbacks and all mathematical parameters stay unchanged;
the expected execution stops at the original callback-2 refusal. Do not prefill
P2/P4 execution or claim a successful lifecycle from this expected failure.

`partial-check.json` independently checks the completed first callback's full
stored graph, closed RHS, four residuals and actual factor events. It then
cross-checks the candidate's `BENCH rc_graph_state_refusal` before/new/history
min/max fields against the public snapshot and typed history. It verifies no
matrix/reference/value change or factor setup during refusal. Even complete
diagnostic evidence leaves `result.json.passed=false` and preserves the original
failure exit. Generic/PDE/performance qualification remains false. Source/file
identities are checked and recorded after failure as well as success.

## Registered direct-PC successor

The next positive driver uses the exact shared public helper and caller-owned
`wk_rc_graph::DirectPatternContext`, not a replacement reset implementation in
the test. The reviewed source-only candidate is
`0076dd957d7ef1f40cf4e5c7c400a57f6d765478`; its two independent identities are:

| File | SHA-256 |
| --- | --- |
| `wk_rc_graph_preallocation.hxx` | `9b4245deb8aa88b0f2cadfdd58eae107faf81cda356468d7b4c82d653fa824d1` |
| `fine_pattern_pc.hxx` | `5a486afa8ea28d22c588e4cd3f46690016297885e00b2f1d411786ec457d2d25` |

`build` additionally requires the explicit shared-header identity for this mode:

```bash
"$PY" -B "$TOOL" build --candidate-root /absolute/clean/0076-candidate \
  --candidate-commit 0076dd957d7ef1f40cf4e5c7c400a57f6d765478 \
  --candidate-header-sha256 9b4245deb8aa88b0f2cadfdd58eae107faf81cda356468d7b4c82d653fa824d1 \
  --pc-pattern-header-sha256 5a486afa8ea28d22c588e4cd3f46690016297885e00b2f1d411786ec457d2d25 \
  --output /absolute/clean/utility/build/rc-registered-001 --timeout 180
```

Both source headers are copied, fingerprinted and included in the compiler
dependency closure. New `full-lifecycle` plans reject a build without this
explicit registered-header mode. Historical state-refusal builds and results
retain their original source and scope; they are not silently promoted.

Before each candidate Ensure, the context borrows the same live PC twice,
representing a shared pre/post consumer. Actual helper summaries must show
deduplication to one PC. The preflight/commit counters, content copies of the
actual ASM index sets, public PC/Mat references, and Plan cleanup are recorded.
The test checks that warm graph changes really invalidate the matching PC;
a fresh Mat is distinguished from the old matrix still bound to that PC.
The registered path may have equal before/after Mat counters. Complete graph
differences plus actual symbolic/numeric event deltas establish the lifecycle,
not a cross-object counter ordering assumption or a residual alone.

The seven positive numerical callbacks and fixed 1/2/4 WORLD layouts remain
unchanged. Each worker also executes these eleven precise negative checks:

1. A fresh SELF SeqAIJ N6 fixture preserves the measured old unregistered 2-to-2
   `RC_GRAPH_STATE_NOT_NEWER` refusal. This is not an assumption that all MPIAIJ
   layouts have that same numerical counter value.
2. Unknown PCSHELL with no operators.
3. Unknown PCSHELL formally associated with a different matrix.
4. Known ILU consumer with reuse-preconditioner=true.
5. Known ILU consumer with factor-in-place=true.
6. Known ASM consumer with two explicit domains.
7. Private matrix options database.
8. Unknown matrix option.
9. Unknown history object class.
10. Malformed typed history.
11. Actual external graph removal plus explicit parent assembly.

Checks 2–6 are independent fresh SELF N6 fixtures and invoke the same complete
registered factory Prepare. No unknown consumer is set up, factored or applied
for inspection. Direct public getters prove the bad flags and unset/unassociated
states. Exact `PETSC_ERR_SUP/RC_PATTERN_PC_UNSUPPORTED`, no commit, unchanged
matrix/metadata/domain/reference snapshots and unchanged actual PCSetUp and
factor-event counters are required. Capturing two domains for a negative does
not relax the positive one-domain support contract. All negatives retain their
original error data and exclusive checkpoints.

The actual complete generic gate, including native terminal closure and both
header identities, must be independently reviewed by ROOT before production
pair prepare is admitted. Compile-only records, local fixtures and the expected
failed state diagnostic cannot satisfy that prerequisite. The generic test has
its own binary/build; it does not claim to be the FEM application binary. The
production pair must separately close its actual numerical source/binary/build,
constraints and physical-system equivalence. No producer admission schema or
successful result is fabricated here.

## Phase observations after failed registered pilot 2189024

SDK007/job2189024 remains an original failure: P1 completed `inactive_base`,
then callback2 returned PETSc73 during restoration of
`MAT_SYMMETRY_ETERNAL=false` on a matrix with unknown symmetry. P2/P4 were not
executed. Its partial matrix already contained six added stored zeros and its
two mapping reference counts increased from2 to3; this is not a refusal before
mutation, and no final no-leak claim can be made from that interrupted window.

The new separate driver targets source-only candidate
`47287358216ee3cffdbc5cb3fb6a24409d9525f1`, with WK header SHA-256
`eda03ce68c19a5a345bcce210d9d20f29dedd0fd1299634ef708bb7d670f197d`
and unchanged shared header
`5a486afa8ea28d22c588e4cd3f46690016297885e00b2f1d411786ec457d2d25`.
Old source, binaries, runs and failures are not changed or reclassified.

The audited PETSc path gives `MatCreateVecs` vectors shared public layouts.
`KSPSolve` holds RHS/solution references, and GMRES work vectors can retain an
older shared layout across later `KSPSetUp` calls. An older ASM submatrix can
also hold that layout. A new matrix layout holding the same mapping therefore
adds a mapping owner without proving a leak; setup alone is not the end of all
those lifetimes. In this deliberately restricted fixture the row and column
mapping objects are distinct. On a successful changed Ensure, each mapping
reference count may increase by zero or one. It cannot decrease. The DM,
three nullspace objects and Mat reference count must remain exactly equal.
Without a graph change all six metadata counts must remain exactly equal.
The independent Python checker enforces the same precise policy. This is not
permission for an arbitrary increase or for a different mapping identity.

Each solver call writes six exclusive `lifetime-*.json` observations: before
and after local vector creation, after `KSPSetOperators`, after `KSPSetUp`,
after `KSPSolve`, and after destruction of the caller's local vectors. Every
observation includes full matrix/metadata references, cumulative real factor
events, and existing public `KSPGetRhs`/`KSPGetSolution` witnesses. Matrix and
vector layout addresses are compared only within the same process lifetime;
layouts are not cast to PetscObject or read through private fields. The
private GMRES/subKSP workspace is not enumerated through these public getters.
All 90 observations per rank are bound to the successful final rank records.
Failure retains whatever phase files were actually written.

There are also exclusive before-destroy, after-Mat-destroy and
after-Mat-and-KSP-destroy checkpoints. The last point must equal the original
metadata creation baseline in both C++ and the independent checker. That hard
gate is preserved even when a valid intermediate reference owner exists.
Complete stored CSR (including zeros), original insertion order, eleven
precise negatives, actual symbolic/numeric refreshes, domain contents, and
four own/cross residual targets stay unchanged.

Every matrix snapshot now records all four public known/value classifications
(symmetric, Hermitian, structurally symmetric, SPD), plus the eternal policy.
An unknown value is serialized as null rather than a known false value.
Ensure must preserve each known flag, its value when known, and the eternal
policy. The existing seven positive cases exercise the actual unknown/false
path; they do not establish real execution coverage of eternal=true. A bounded
contract fixture for known values does not upgrade that execution scope.

This successor still requires a fresh pinned build, reviewed allocation,
actual complete 1/2/4 results and ROOT's native/source audit. Source changes or
bounded fixture success alone cannot satisfy the production pair prerequisite.

## Explicit matched reference extraction successor

SDK008/job2189313 stays FAILED. P1 passed its full original checker. P2 wrote
both successful rank results, but the original independent checker rejected
the persistent reference's zero numeric-factor event deltas in callbacks3/5/6;
P4 never started. The closed parent state data shows that its numeric object
state advanced while its nonzero state stayed unchanged. SDK008 did not record
submatrix state, so that missing observation is not reconstructed or invented.

The next separate source keeps both KSP/ASM objects persistent and preserves
all original factor-count requirements. It uses an explicitly selected
reference policy, `reference-singleis-before-each-setup-v1`. After the reference
`KSPSetOperators` and before its original `KSPSetUp`, it reasserts
`MAT_SUBMAT_SINGLEIS=true` for the existing fixed single identity domain,
including the fresh-Mat case. It does not reset a PC, change domains, recreate
a KSP, or call the candidate Ensure/union/handler on the reference. The
candidate receives no extra observer setter: its reviewed handler and original
ASM path remain under test. This controls extraction behavior without making
the oracle depend on the tested graph-change implementation. A cold KSP on
every reference callback would instead require a different symbolic-work
expectation and would cease to be this persistent-PC reference control.

New full-lifecycle plans make that policy explicit in both JSON and the actual
argv, `-rc_lifecycle_reference_singleis true`. Final rank records and independent
checks carry the policy marker; old unhinted outputs cannot be promoted by the
new checker. Setter success is recorded as an acknowledgement and never as a
public getter observation of the consumed hint. The legacy state-refusal
purpose retains the false selection and its separate diagnostic scope.

Every existing six-phase lifetime file also records the actual unique
sub-KSP's A/P operator IDs, public object/nonzero states, and complete bounded
six-by-six stored rows. `PCASMGetSubKSP` receives a NULL first-local pointer to
avoid introducing its optional MPI_Scan. Before setup, an explicit-domain ASM
can return success with count1 and a NULL sub-KSP array; a default-domain ASM
can return the exact ORDER58 error. Both observations remain nonmaterialized.
An array is dereferenced only when present, and operators are borrowed through
`KSPGetOperators` only after `KSPGetOperatorsSet` proves both exist. No observer
calls setup, creates a lazy matrix, reads a private PC cache, or examines a
factored matrix in place. Other errors are retained as real failures.

After actual setup, the complete child CSR, including stored zeros, must match
the independently derived current closed matrix. Across callbacks, a reused
child identity with changed stored graph or values must have a newer public
object state. No ordering is inferred between different child objects. The
same actual symbolic/numeric refresh, fixed ILU(0), seven cases, original eleven
negatives, three cleanup checkpoints, six metadata reference gates and four
true-residual requirements remain in force. Existing six phases and their
90 files per rank are retained; submatrix fields add bounded content to those
same files rather than new setup calls.

The proposed fresh allocation remains one node, four replicas/core1/2048MiB,
exclusive, fixed NEON/TCP and `!cn12062`, with child180/controller780/native900
second finite caps. It is a new numerical diagnostic scope, not an isolated
timing comparison or permission to relabel the old failure. Qualification
requires actual 1/2/4 completion and ROOT's independent native/source closure.

The final two-header tuple for this successor is source-only commit
`4527d45df9b37623cc45a1afd0e6d2988285148b`: WK remains
`eda03ce68c19a5a345bcce210d9d20f29dedd0fd1299634ef708bb7d670f197d`,
while the shared helper is
`602e136c4731675760992ff780eed8d05ce2ee2f9c0bff3b4227f9c18f8eb50c`.
That helper explicitly rejects a registry with more than one unique ASM,
including unset or unassociated ASMs. Repeated references to the same PC still
count as one. The new driver therefore adds a twelfth SELF negative,
`multiple_asm_unset`, using two distinct public PC IDs. It requires the exact
`PETSC_ERR_SUP/RC_PATTERN_PC_MULTIPLE_ASM_UNSUPPORTED`, one preflight and zero
commits, both consumer snapshots and references unchanged, no setup or factor
events, and an unchanged matrix. This is additional rejection coverage, not
relaxation of any of the original eleven checks. The positive shared pre/post
alias continues to prove actual deduplication to one supported ASM.
