#pragma once

#include <petscdm.h>
#include <petscmat.h>
#include <petscoptions.h>
#include <petscis.h>
#include <petscviewer.h>
#include "fine_pattern_pc.hxx"

#include <algorithm>
#include <array>
#include <cstdint>
#include <iterator>
#include <limits>
#include <sstream>
#include <string>
#include <vector>
#if defined(__linux__)
#include <sys/resource.h>
#endif

/* This is deliberately a restricted, opt-in CPU AIJ experiment, not a
   replacement for arbitrary Mat options. The caller retains its original
   numerical RC insertion loop. No cache assumes that a reused Mat kept its
   graph, or that a previously inactive outlet will remain inactive. */
namespace wk_rc_graph {

static constexpr const char *historyKey = "__ns_exo_wk_rc_graph_history_v1";

/* A synchronous caller-owned protocol, not a Mat composition. Every graph
   replacement needs a complete preflight/commit/cleanup handler, irrespective
   of fresh-matrix nonzero-counter ordering. A context may borrow live solver
   owners only for this Ensure call; it must never introduce a Mat <-> PC cycle. */
struct PatternChange {
  Mat matrix = nullptr;
  PetscInt callback = 0;
  const char *role = nullptr;
  PetscInt64 added_unique = 0;
  PetscObjectState before_nz = 0, replacement_nz = 0, history_max_nz = 0;
};

struct PatternChangeHandler {
  const char *name = nullptr;
  void *context = nullptr;
  PetscErrorCode (*preflight)(const PatternChange &, void *) = nullptr;
  PetscErrorCode (*commit)(const PatternChange &, void *) = nullptr;
  PetscErrorCode (*cleanup)(void *) = nullptr;
};

struct HandlerCleanup {
  const PatternChangeHandler *handler = nullptr;
  ~HandlerCleanup() { if (handler) (void)handler->cleanup(handler->context); }
  PetscErrorCode Close()
  {
    const PatternChangeHandler *held = handler;
    handler = nullptr;
    return held ? held->cleanup(held->context) : PETSC_SUCCESS;
  }
};

struct DirectPatternContext {
  std::vector<PC> pcs; // borrowed owners outlive synchronous Ensure
  fine_pattern_pc::Policy policy;
  fine_pattern_pc::Plan *plan = nullptr;
  fine_pattern_pc::Summary summary;
  PetscInt preflight_calls = 0, commit_calls = 0;
};

static PetscErrorCode DirectPreflight(const PatternChange &change, void *opaque)
{
  auto *context = static_cast<DirectPatternContext *>(opaque);
  PetscFunctionBegin;
  ++context->preflight_calls;
  PetscCheck(!context->plan, PetscObjectComm((PetscObject)change.matrix), PETSC_ERR_ARG_WRONGSTATE, "Direct pattern context has an active plan");
  PetscCall(fine_pattern_pc::Prepare(context->pcs, change.matrix, context->policy, &context->plan));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode DirectCommit(const PatternChange &, void *opaque)
{
  auto *context = static_cast<DirectPatternContext *>(opaque);
  PetscFunctionBegin;
  ++context->commit_calls;
  PetscCheck(context->plan, PETSC_COMM_SELF, PETSC_ERR_ARG_WRONGSTATE, "Direct pattern context has no prepared plan");
  PetscCall(fine_pattern_pc::Commit(context->plan, &context->summary));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode DirectCleanup(void *opaque)
{
  auto *context = static_cast<DirectPatternContext *>(opaque);
  PetscFunctionBegin;
  PetscCall(fine_pattern_pc::Destroy(&context->plan));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PatternChangeHandler MakeDirectPCPatternHandler(DirectPatternContext *context)
{
  return {"direct_cpu_aij_pattern_change_v1", context, DirectPreflight, DirectCommit, DirectCleanup};
}

/* Typed IS data avoids dereferencing unknown PetscContainer user pointers.
   Four 16-bit chunks represent each public object/state integer losslessly
   even with this installation's 32-bit PetscInt. It is a safety guard only,
   never a replacement for reading the actual sparse graph. */
static void PackState(std::uint64_t value, PetscInt *out)
{
  for (PetscInt i = 0; i < 4; ++i) out[i] = (PetscInt)((value >> (16 * i)) & 65535);
}

static bool UnpackState(const PetscInt *in, std::uint64_t *value)
{
  *value = 0;
  for (PetscInt i = 0; i < 4; ++i) {
    if (in[i] < 0 || in[i] > 65535) return false;
    *value |= (std::uint64_t)in[i] << (16 * i);
  }
  return true;
}

struct Work {
  Mat preallocator = nullptr, zeros = nullptr;
  IS history = nullptr;
  DM dm = nullptr;
  ISLocalToGlobalMapping rowMap = nullptr, columnMap = nullptr;
  MatNullSpace nullspace = nullptr, transposeNullspace = nullptr, nearNullspace = nullptr;
  ~Work()
  {
    (void)MatDestroy(&zeros);
    (void)MatDestroy(&preallocator);
    (void)ISDestroy(&history);
    (void)MatNullSpaceDestroy(&nullspace);
    (void)MatNullSpaceDestroy(&transposeNullspace);
    (void)MatNullSpaceDestroy(&nearNullspace);
    (void)ISLocalToGlobalMappingDestroy(&rowMap);
    (void)ISLocalToGlobalMappingDestroy(&columnMap);
    (void)DMDestroy(&dm);
  }
};

static PetscErrorCode CheckHistory(Mat matrix, PetscObjectState current, PetscObjectState *maximum)
{
  PetscObject object = nullptr;
  PetscObjectId owner;
  PetscInt bad = 0, external = 0, globalBad, globalExternal;

  PetscFunctionBegin;
  *maximum = current;
  PetscCall(PetscObjectGetId((PetscObject)matrix, &owner));
  PetscCall(PetscObjectQuery((PetscObject)matrix, historyKey, &object));
  if (object) {
    PetscClassId id;
    PetscBool general = PETSC_FALSE;
    PetscCall(PetscObjectGetClassId(object, &id));
    if (id != IS_CLASSID) bad = 1;
    else {
      PetscInt size, globalSize;
      PetscCall(PetscObjectTypeCompare(object, ISGENERAL, &general));
      PetscCall(ISGetLocalSize((IS)object, &size));
      PetscCall(ISGetSize((IS)object, &globalSize));
      if (!general || size != 13 || globalSize != 13) bad = 1;
      else {
        const PetscInt *data;
        std::array<PetscInt, 13> snapshot;
        std::uint64_t savedOwner, last, max;
        PetscCall(ISGetIndices((IS)object, &data));
        std::copy(data, data + 13, snapshot.begin());
        PetscCall(ISRestoreIndices((IS)object, &data));
        bad = snapshot[0] != 1 || !UnpackState(snapshot.data() + 1, &savedOwner) || !UnpackState(snapshot.data() + 5, &last) || !UnpackState(snapshot.data() + 9, &max);
        if (!bad) {
          bad = savedOwner != (std::uint64_t)owner || max < last || max > (std::uint64_t)std::numeric_limits<PetscObjectState>::max();
          if (!bad) {
            *maximum = (PetscObjectState)max;
            external = last != (std::uint64_t)current;
          }
        }
      }
    }
  }
  PetscCallMPI(MPI_Allreduce(&bad, &globalBad, 1, MPIU_INT, MPI_MAX, PetscObjectComm((PetscObject)matrix)));
  PetscCallMPI(MPI_Allreduce(&external, &globalExternal, 1, MPIU_INT, MPI_MAX, PetscObjectComm((PetscObject)matrix)));
  PetscCheck(!globalBad, PetscObjectComm((PetscObject)matrix), PETSC_ERR_SUP, "RC_GRAPH_HISTORY_INVALID: unknown or malformed typed graph history");
  PetscCheck(!globalExternal, PetscObjectComm((PetscObject)matrix), PETSC_ERR_SUP, "RC_GRAPH_EXTERNAL_PATTERN_CHANGE: only the reviewed MatZeroEntries/monotonic RC graph path is supported");
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode StoreHistory(Mat matrix, PetscObjectState maximum, Work *work)
{
  PetscObjectId owner;
  PetscObjectState current;
  std::array<PetscInt, 13> data = {};

  PetscFunctionBegin;
  PetscCall(PetscObjectGetId((PetscObject)matrix, &owner));
  PetscCall(MatGetNonzeroState(matrix, &current));
  data[0] = 1;
  PackState((std::uint64_t)owner, data.data() + 1);
  PackState((std::uint64_t)current, data.data() + 5);
  PackState((std::uint64_t)PetscMax(current, maximum), data.data() + 9);
  PetscCall(ISCreateGeneral(PETSC_COMM_SELF, (PetscInt)data.size(), data.data(), PETSC_COPY_VALUES, &work->history));
  PetscCall(PetscObjectCompose((PetscObject)matrix, historyKey, (PetscObject)work->history));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode RejectSpecialMatrixOptions(Mat matrix)
{
  PetscOptions options;
  const char *prefix = nullptr;
  char *all = nullptr;
  PetscInt bad = 0, globalBad;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetOptions((PetscObject)matrix, &options));
  /* Header replacement does not retain a private PetscObject options database.
     This candidate intentionally rejects it, even if it has no -mat_* key. */
  bad = options ? 1 : 0;
  PetscCall(PetscObjectGetOptionsPrefix((PetscObject)matrix, &prefix));
  PetscCall(PetscOptionsGetAll(options, &all));
  const std::string prefixed = std::string("-") + (prefix ? prefix : "") + "mat_";
  std::istringstream tokens(all ? all : "");
  std::string token;
  while (tokens >> token) {
    if (token.compare(0, 5, "-mat_") == 0 || token.compare(0, prefixed.size(), prefixed) == 0) bad = 1;
  }
  PetscCall(PetscFree(all));
  PetscCallMPI(MPI_Allreduce(&bad, &globalBad, 1, MPIU_INT, MPI_MAX, PetscObjectComm((PetscObject)matrix)));
  PetscCheck(!globalBad, PetscObjectComm((PetscObject)matrix), PETSC_ERR_SUP, "RC graph preallocation supports the controlled CPU AIJ defaults only; private options databases and explicit target -mat_* options are not supported");
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode StoredEntries(Mat matrix, PetscInt64 *local)
{
  MatInfo info = {};
  PetscFunctionBegin;
  PetscCall(MatGetInfo(matrix, MAT_LOCAL, &info));
  PetscCheck(info.nz_used >= 0 && info.nz_used <= (PetscLogDouble)PETSC_MAX_INT, PETSC_COMM_SELF, PETSC_ERR_SUP, "RC graph preallocation requires local CPU AIJ stored-entry count representable by PetscInt");
  *local = (PetscInt64)info.nz_used;
  PetscCheck((PetscLogDouble)*local == info.nz_used, PETSC_COMM_SELF, PETSC_ERR_PLIB, "Nonintegral stored-entry count");
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Add only absent structural entries. MATPREALLOCATOR deduplicates overlaps
   between outlets. Every proposed row must be an actual owned global DOF;
   every column comes from the existing unconstrained global WK stencil. */
template <typename Outlet>
static PetscErrorCode MissingEntries(const Outlet *wk, Mat matrix, Mat preallocator, PetscInt64 *missingCandidates, PetscInt64 *visitedRows)
{
  std::vector<PetscInt> wanted, existing, missing;
  std::vector<PetscScalar> zeros;

  PetscFunctionBegin;
  *missingCandidates = *visitedRows = 0;
  for (PetscInt k = 0; k < wk->n; ++k) {
    const auto &stencil = wk->stencil[k];
    if (!stencil.ownedCount || wk->tangent[k] == 0.0) continue;
    wanted = stencil.globalDofs;
    std::sort(wanted.begin(), wanted.end());
    wanted.erase(std::unique(wanted.begin(), wanted.end()), wanted.end());
    for (PetscMPIInt i = stencil.firstOwned; i < stencil.firstOwned + stencil.ownedCount; ++i) {
      const PetscInt row = stencil.globalDofs[i];
      PetscInt count;
      const PetscInt *columns;
      PetscCall(MatGetRow(matrix, row, &count, &columns, nullptr));
      existing.clear();
      if (count) existing.assign(columns, columns + count);
      PetscCall(MatRestoreRow(matrix, row, &count, &columns, nullptr));
      std::sort(existing.begin(), existing.end());
      missing.clear();
      std::set_difference(wanted.begin(), wanted.end(), existing.begin(), existing.end(), std::back_inserter(missing));
      ++*visitedRows;
      *missingCandidates += (PetscInt64)missing.size();
      if (preallocator && !missing.empty()) {
        zeros.assign(missing.size(), 0.0);
        PetscInt n;
        PetscCall(PetscIntCast(missing.size(), &n));
        PetscCall(MatSetValues(preallocator, 1, &row, n, missing.data(), zeros.data(), INSERT_VALUES));
      }
    }
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

template <typename Outlet>
static PetscErrorCode Ensure(const Outlet *wk, Mat matrix, PetscInt callback, const char *role, const PatternChangeHandler *handler = nullptr, PetscBool *changed = nullptr)
{
  Work work;
  HandlerCleanup handlerCleanup;
  MPI_Comm comm = PetscObjectComm((PetscObject)matrix);
  MatType type;
  PetscBool aij, assembled, noOffProc, noOffProcZeroRows, symmetryEternal;
  PetscBool known[4], value[4];
  const MatOption symmetryOptions[] = {MAT_SYMMETRIC, MAT_HERMITIAN, MAT_STRUCTURALLY_SYMMETRIC, MAT_SPD};
  PetscInt m, n, M, N, first, last, columnFirst, columnLast, rowBlockSize, columnBlockSize;
  PetscInt bad = 0, globalBad, minOutlets, maxOutlets;
  PetscInt64 missing, globalMissing, rows, globalRows, before, after, added = 0, globalAdded;
  PetscLogDouble start, end, elapsed, minElapsed, maxElapsed;
  PetscInt variableCount;
  const PetscInt *variableSizes;
  std::vector<PetscInt> variableBlocks;
  VecType vectorType;
  std::string savedVectorType;
  std::string savedName, savedPrefix;
  PetscBool hadPrefix;
  PetscObjectState previousNonzeroState, replacementNonzeroState, maximumHistoricalState;

  PetscFunctionBegin;
  if (changed) *changed = PETSC_FALSE;
#if defined(PETSC_USE_COMPLEX)
  SETERRQ(comm, PETSC_ERR_SUP, "RC graph preallocation is currently qualified only for real CPU AIJ");
#endif
  PetscCall(PetscTime(&start));
  PetscCall(PetscObjectTypeCompareAny((PetscObject)matrix, &aij, MATSEQAIJ, MATMPIAIJ, ""));
  PetscCall(MatAssembled(matrix, &assembled));
  bad = !aij || !assembled || !wk || (wk && (wk->n < 0 || (wk->n && (!wk->stencil || !wk->tangent))));
  PetscCallMPI(MPI_Allreduce(&bad, &globalBad, 1, MPIU_INT, MPI_MAX, comm));
  PetscCheck(!globalBad, comm, PETSC_ERR_SUP, "RC graph preallocation requires an assembled CPU SeqAIJ/MPIAIJ and complete WK stencils on every rank");
  PetscCallMPI(MPI_Allreduce(&wk->n, &minOutlets, 1, MPIU_INT, MPI_MIN, comm));
  PetscCallMPI(MPI_Allreduce(&wk->n, &maxOutlets, 1, MPIU_INT, MPI_MAX, comm));
  PetscCheck(minOutlets == maxOutlets, comm, PETSC_ERR_ARG_INCOMP, "WK outlet counts differ between ranks");
  PetscCall(RejectSpecialMatrixOptions(matrix));
  PetscCall(MatGetNonzeroState(matrix, &previousNonzeroState));
  PetscCall(CheckHistory(matrix, previousNonzeroState, &maximumHistoricalState));
  PetscCall(MatGetType(matrix, &type));
  PetscCall(MatGetSize(matrix, &M, &N));
  PetscCall(MatGetLocalSize(matrix, &m, &n));
  PetscCall(MatGetOwnershipRange(matrix, &first, &last));
  PetscCall(MatGetOwnershipRangeColumn(matrix, &columnFirst, &columnLast));
  PetscCall(MatGetBlockSizes(matrix, &rowBlockSize, &columnBlockSize));
  PetscCall(MatGetDM(matrix, &work.dm));
  if (work.dm) PetscCall(PetscObjectReference((PetscObject)work.dm));
  PetscBool plex = PETSC_FALSE;
  if (work.dm) PetscCall(PetscObjectTypeCompare((PetscObject)work.dm, DMPLEX, &plex));
  bad = !plex || M != N;
  std::vector<PetscInt> active(wk->n), activeMin(wk->n), activeMax(wk->n);
  for (PetscInt k = 0; k < wk->n; ++k) {
    const auto &s = wk->stencil[k];
    active[k] = wk->tangent[k] != 0.0;
    if (PetscIsInfOrNanReal(wk->tangent[k]) || s.globalDofs.size() > (size_t)PETSC_MAX_INT || s.firstOwned < 0 || s.ownedCount < 0 || (size_t)s.firstOwned + (size_t)s.ownedCount > s.globalDofs.size()) { bad = 1; continue; }
    if (!active[k]) continue;
    for (PetscInt c : s.globalDofs) if (c < 0 || c >= N) bad = 1;
    for (PetscMPIInt i = s.firstOwned; i < s.firstOwned + s.ownedCount; ++i) if (s.globalDofs[i] < first || s.globalDofs[i] >= last) bad = 1;
  }
  PetscCallMPI(MPI_Allreduce(&bad, &globalBad, 1, MPIU_INT, MPI_MAX, comm));
  PetscCheck(!globalBad, comm, PETSC_ERR_ARG_INCOMP, "RC graph preallocation requires square DMPlex matrices and valid owned-row/global-column stencils");
  PetscMPIInt outletCount;
  PetscCall(PetscMPIIntCast(wk->n, &outletCount));
  PetscCallMPI(MPI_Allreduce(active.data(), activeMin.data(), outletCount, MPIU_INT, MPI_MIN, comm));
  PetscCallMPI(MPI_Allreduce(active.data(), activeMax.data(), outletCount, MPIU_INT, MPI_MAX, comm));
  PetscCheck(activeMin == activeMax, comm, PETSC_ERR_ARG_INCOMP, "Active WK tangent masks differ between ranks");

  PetscCall(MatCreate(comm, &work.preallocator));
  PetscCall(MatSetSizes(work.preallocator, m, n, M, N));
  PetscCall(MatSetType(work.preallocator, MATPREALLOCATOR));
  PetscCall(MatSetUp(work.preallocator));
  PetscCall(MatSetOption(work.preallocator, MAT_NO_OFF_PROC_ENTRIES, PETSC_TRUE));
  PetscCall(MissingEntries(wk, matrix, work.preallocator, &missing, &rows));
  PetscCallMPI(MPI_Allreduce(&missing, &globalMissing, 1, MPIU_INT64, MPI_SUM, comm));
  PetscCallMPI(MPI_Allreduce(&rows, &globalRows, 1, MPIU_INT64, MPI_SUM, comm));
  if (globalMissing) {
    PetscCall(StoredEntries(matrix, &before));
    PetscCall(MatGetLocalToGlobalMapping(matrix, &work.rowMap, &work.columnMap));
    if (work.rowMap) PetscCall(PetscObjectReference((PetscObject)work.rowMap));
    if (work.columnMap) PetscCall(PetscObjectReference((PetscObject)work.columnMap));
    PetscCall(MatGetNullSpace(matrix, &work.nullspace));
    PetscCall(MatGetTransposeNullSpace(matrix, &work.transposeNullspace));
    PetscCall(MatGetNearNullSpace(matrix, &work.nearNullspace));
    if (work.nullspace) PetscCall(PetscObjectReference((PetscObject)work.nullspace));
    if (work.transposeNullspace) PetscCall(PetscObjectReference((PetscObject)work.transposeNullspace));
    if (work.nearNullspace) PetscCall(PetscObjectReference((PetscObject)work.nearNullspace));
    PetscCall(MatGetVariableBlockSizes(matrix, &variableCount, &variableSizes));
    if (variableCount) variableBlocks.assign(variableSizes, variableSizes + variableCount);
    PetscCall(MatGetVecType(matrix, &vectorType));
    if (vectorType) savedVectorType = vectorType;
    PetscCall(MatGetOption(matrix, MAT_NO_OFF_PROC_ENTRIES, &noOffProc));
    PetscCall(MatGetOption(matrix, MAT_NO_OFF_PROC_ZERO_ROWS, &noOffProcZeroRows));
    PetscCall(MatGetOption(matrix, MAT_SYMMETRY_ETERNAL, &symmetryEternal));
    PetscCall(MatIsSymmetricKnown(matrix, &known[0], &value[0]));
    PetscCall(MatIsHermitianKnown(matrix, &known[1], &value[1]));
    PetscCall(MatIsStructurallySymmetricKnown(matrix, &known[2], &value[2]));
    PetscCall(MatIsSPDKnown(matrix, &known[3], &value[3]));
    bad = symmetryEternal && !known[0];
    PetscCallMPI(MPI_Allreduce(&bad, &globalBad, 1, MPIU_INT, MPI_MAX, comm));
    PetscCheck(!globalBad, comm, PETSC_ERR_SUP, "RC_GRAPH_SYMMETRY_METADATA_INVALID: eternal symmetry requires a known symmetric value");
    PetscCall(MatAssemblyBegin(work.preallocator, MAT_FINAL_ASSEMBLY));
    PetscCall(MatAssemblyEnd(work.preallocator, MAT_FINAL_ASSEMBLY));
    PetscCall(MatCreate(comm, &work.zeros));
    PetscCall(MatSetSizes(work.zeros, m, n, M, N));
    PetscCall(MatSetType(work.zeros, type));
    PetscCall(MatSetOption(work.zeros, MAT_IGNORE_ZERO_ENTRIES, PETSC_FALSE));
    PetscCall(MatPreallocatorPreallocate(work.preallocator, PETSC_TRUE, work.zeros));
    PetscCall(MatDestroy(&work.preallocator));
    PetscCall(StoredEntries(work.zeros, &added));
    /* Never call the pinned MatHeaderMerge path on the original J, which
       owns generic nullspace/vbs metadata that type destroy does not free.
       The fresh zero target has none of it. Its row/column layouts must first
       carry the original fixed block sizes. */
    PetscCall(MatSetBlockSizes(work.zeros, rowBlockSize, columnBlockSize));
    PetscCall(MatAXPY(work.zeros, 1.0, matrix, DIFFERENT_NONZERO_PATTERN));
    PetscCall(MatGetNonzeroState(work.zeros, &replacementNonzeroState));
    PetscCallMPI(MPI_Allreduce(&added, &globalAdded, 1, MPIU_INT64, MPI_SUM, comm));
    const PetscInt complete = handler && handler->name && handler->name[0] && handler->context && handler->preflight && handler->commit && handler->cleanup ? 1 : 0;
    PetscInt minimumComplete, maximumComplete;
    PetscCallMPI(MPI_Allreduce(&complete, &minimumComplete, 1, MPIU_INT, MPI_MIN, comm));
    PetscCallMPI(MPI_Allreduce(&complete, &maximumComplete, 1, MPIU_INT, MPI_MAX, comm));
    PetscCheck(minimumComplete == maximumComplete, comm, PETSC_ERR_SUP, "RC_GRAPH_HANDLER_REQUIRED: complete handler registration differs between ranks");
    bad = replacementNonzeroState <= PetscMax(previousNonzeroState, maximumHistoricalState);
    PetscCallMPI(MPI_Allreduce(&bad, &globalBad, 1, MPIU_INT, MPI_MAX, comm));
    if (!complete && globalBad) {
      const PetscInt64 local[3] = {(PetscInt64)previousNonzeroState, (PetscInt64)replacementNonzeroState, (PetscInt64)maximumHistoricalState};
      PetscInt64 minimum[3], maximum[3];
      PetscCallMPI(MPI_Allreduce(local, minimum, 3, MPIU_INT64, MPI_MIN, comm));
      PetscCallMPI(MPI_Allreduce(local, maximum, 3, MPIU_INT64, MPI_MAX, comm));
      PetscCall(PetscPrintf(comm, "BENCH rc_graph_state_refusal callback=%" PetscInt_FMT " matrix=%s reason=RC_GRAPH_STATE_NOT_NEWER before_nz_min=%" PetscInt64_FMT " before_nz_max=%" PetscInt64_FMT " replacement_nz_min=%" PetscInt64_FMT " replacement_nz_max=%" PetscInt64_FMT " history_max_min=%" PetscInt64_FMT " history_max_max=%" PetscInt64_FMT " guard_unchanged=1 numeric_insert_started=0\n", callback, role, minimum[0], maximum[0], minimum[1], maximum[1], minimum[2], maximum[2]));
      PetscCall(PetscViewerFlush(PETSC_VIEWER_STDOUT_(comm)));
    }
    PetscCheck(complete || !globalBad, comm, PETSC_ERR_SUP, "RC_GRAPH_STATE_NOT_NEWER: refusing possible stale PC symbolic reuse without an audited pattern-change handler");
    PetscCheck(complete, comm, PETSC_ERR_SUP, "RC_GRAPH_HANDLER_REQUIRED: a fresh nonzero counter is not a solver cache invalidation protocol");
    const PatternChange change = {matrix, callback, role, globalAdded, previousNonzeroState, replacementNonzeroState, maximumHistoricalState};
    handlerCleanup.handler = handler;
    PetscCall(handler->preflight(change, handler->context));
    /* GetName may lazily assign an initially absent name. Delay it until
       after refusal guards, so rejected replacements leave it untouched. */
    const char *name, *prefix;
    PetscCall(PetscObjectGetName((PetscObject)matrix, &name));
    PetscCall(PetscObjectGetOptionsPrefix((PetscObject)matrix, &prefix));
    savedName = name;
    hadPrefix = prefix ? PETSC_TRUE : PETSC_FALSE;
    if (prefix) savedPrefix = prefix;
    /* Publicly documented for TS IJacobian replacement: the old original
       matrix gets full MatDestroy, releasing its generic references/bsizes.
       Only the reviewed DMCreateMatrix metadata contract is reconstructed;
       arbitrary composed application objects are outside this experiment. */
    PetscCall(MatHeaderReplace(matrix, &work.zeros));
    PetscCall(PetscObjectSetName((PetscObject)matrix, savedName.c_str()));
    PetscCall(PetscObjectSetOptionsPrefix((PetscObject)matrix, hadPrefix ? savedPrefix.c_str() : nullptr));
    PetscCall(MatSetDM(matrix, work.dm));
    PetscCall(MatSetLocalToGlobalMapping(matrix, work.rowMap, work.columnMap));
    PetscCall(MatSetNullSpace(matrix, work.nullspace));
    PetscCall(MatSetTransposeNullSpace(matrix, work.transposeNullspace));
    PetscCall(MatSetNearNullSpace(matrix, work.nearNullspace));
    if (variableCount) PetscCall(MatSetVariableBlockSizes(matrix, variableCount, variableBlocks.data()));
    if (!savedVectorType.empty()) PetscCall(MatSetVecType(matrix, savedVectorType.c_str()));
    PetscCall(MatSetOption(matrix, MAT_NO_OFF_PROC_ENTRIES, noOffProc));
    PetscCall(MatSetOption(matrix, MAT_NO_OFF_PROC_ZERO_ROWS, noOffProcZeroRows));
    for (PetscInt i = 0; i < 4; ++i) if (known[i]) PetscCall(MatSetOption(matrix, symmetryOptions[i], value[i]));
    /* A fresh controlled AIJ has symmetry_eternal=false. The public setter
       requires a known MAT_SYMMETRIC value even when setting false, so do not
       manufacture a symmetric classification just to reapply that default.
       True is restored only after the original known symmetry above. */
    if (symmetryEternal) PetscCall(MatSetOption(matrix, MAT_SYMMETRY_ETERNAL, PETSC_TRUE));
    PetscBool actualSymmetryEternal;
    PetscCall(MatGetOption(matrix, MAT_SYMMETRY_ETERNAL, &actualSymmetryEternal));
    bad = actualSymmetryEternal != symmetryEternal;
    PetscCallMPI(MPI_Allreduce(&bad, &globalBad, 1, MPIU_INT, MPI_MAX, comm));
    PetscCheck(!globalBad, comm, PETSC_ERR_PLIB, "RC graph union did not restore eternal-symmetry policy");
    /* CPU AIJ controlled defaults; nondefault target matrix options were
       rejected before the union. The original caller subsequently applies
       its original MAT_NEW_NONZERO_ALLOCATION_ERR=false operation. */
    PetscCall(MatSetOption(matrix, MAT_ROW_ORIENTED, PETSC_TRUE));
    PetscCall(MatSetOption(matrix, MAT_IGNORE_ZERO_ENTRIES, PETSC_FALSE));
    PetscCall(MatSetOption(matrix, MAT_KEEP_NONZERO_PATTERN, PETSC_FALSE));
    // Explicitly reconstruct the approved one-domain ASM extraction hint. This
    // is a setter under the fixed caller contract, not a purported option read.
    PetscCall(MatSetOption(matrix, MAT_SUBMAT_SINGLEIS, PETSC_TRUE));
    PetscCall(StoredEntries(matrix, &after));
    bad = after != before + added;
    PetscInt a, b, c, d, e, f;
    PetscCall(MatGetOwnershipRange(matrix, &a, &b));
    PetscCall(MatGetOwnershipRangeColumn(matrix, &c, &d));
    PetscCall(MatGetBlockSizes(matrix, &e, &f));
    bad = bad || a != first || b != last || c != columnFirst || d != columnLast || e != rowBlockSize || f != columnBlockSize;
    DM actualDM;
    ISLocalToGlobalMapping actualRow, actualColumn;
    PetscCall(MatGetDM(matrix, &actualDM));
    PetscCall(MatGetLocalToGlobalMapping(matrix, &actualRow, &actualColumn));
    bad = bad || actualDM != work.dm || actualRow != work.rowMap || actualColumn != work.columnMap;
    PetscCallMPI(MPI_Allreduce(&bad, &globalBad, 1, MPIU_INT, MPI_MAX, comm));
    PetscCheck(!globalBad, comm, PETSC_ERR_PLIB, "RC graph union changed stored-entry union cardinality or DM/L2G/layout metadata");
    PetscCall(MissingEntries(wk, matrix, nullptr, &missing, &rows));
    PetscCallMPI(MPI_Allreduce(&missing, &globalMissing, 1, MPIU_INT64, MPI_SUM, comm));
    PetscCheck(!globalMissing, comm, PETSC_ERR_PLIB, "RC graph union lost explicit zero structural entries");
    PetscCall(handler->commit(change, handler->context));
    PetscCall(handlerCleanup.Close());
    if (changed) *changed = PETSC_TRUE;
    PetscCall(PetscPrintf(comm, "BENCH rc_graph_pattern_change callback=%" PetscInt_FMT " matrix=%s handler=%s preflight=1 commit=1 singleis_setter_called=1 state_order_is_not_qualification=1\n", callback, role, handler->name));
  }
  PetscCall(StoreHistory(matrix, maximumHistoricalState, &work));
  PetscCallMPI(MPI_Allreduce(&added, &globalAdded, 1, MPIU_INT64, MPI_SUM, comm));
  PetscCall(PetscTime(&end));
  elapsed = end - start;
  PetscCallMPI(MPI_Allreduce(&elapsed, &minElapsed, 1, MPIU_PETSCLOGDOUBLE, MPI_MIN, comm));
  PetscCallMPI(MPI_Allreduce(&elapsed, &maxElapsed, 1, MPIU_PETSCLOGDOUBLE, MPI_MAX, comm));
  PetscInt hwmAvailable = 0, allHwmAvailable;
  PetscInt64 hwm = 0, minHwm, maxHwm, sumHwm;
#if defined(__linux__)
  struct rusage usage;
  if (!getrusage(RUSAGE_SELF, &usage) && usage.ru_maxrss >= 0 && (PetscInt64)usage.ru_maxrss <= std::numeric_limits<PetscInt64>::max() / 1024) {
    hwmAvailable = 1;
    hwm = (PetscInt64)usage.ru_maxrss * 1024;
  }
#endif
  PetscCallMPI(MPI_Allreduce(&hwmAvailable, &allHwmAvailable, 1, MPIU_INT, MPI_MIN, comm));
  PetscCallMPI(MPI_Allreduce(&hwm, &minHwm, 1, MPIU_INT64, MPI_MIN, comm));
  PetscCallMPI(MPI_Allreduce(&hwm, &maxHwm, 1, MPIU_INT64, MPI_MAX, comm));
  PetscCallMPI(MPI_Allreduce(&hwm, &sumHwm, 1, MPIU_INT64, MPI_SUM, comm));
  PetscCall(PetscPrintf(comm, "BENCH rc_graph_preallocation enabled=1 callback=%" PetscInt_FMT " matrix=%s owned_row_visits=%" PetscInt64_FMT " added_unique_entries=%" PetscInt64_FMT " union_performed=%d elapsed_min_s=%.9e elapsed_max_s=%.9e policy=controlled_real_cpu_aij_actual_graph_each_callback malloc_counter_scope=%s hwm_available_all=%" PetscInt_FMT " min_rank_hwm_bytes=%" PetscInt64_FMT " max_rank_hwm_bytes=%" PetscInt64_FMT " sum_rank_hwm_bytes=%" PetscInt64_FMT " hwm_scope=since_process_start_at_ensure_end\n", callback, role, globalRows, globalAdded, globalAdded ? 1 : 0, (double)minElapsed, (double)maxElapsed, globalAdded ? "new_storage_after_header_replacement" : "existing_storage_unchanged", allHwmAvailable, minHwm, maxHwm, sumHwm));
  PetscFunctionReturn(PETSC_SUCCESS);
}

} // namespace wk_rc_graph
