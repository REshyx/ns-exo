/* Bounded structural and PC-lifecycle test. This is not a PDE benchmark.
   The exact candidate header is copied into a fresh build directory. */
#include <petscdmplex.h>
#include <petscksp.h>
#include <petsclog.h>

#include "wk_rc_graph_preallocation.hxx"
#ifndef DDCONF_REGISTERED_PATTERN
#define DDCONF_REGISTERED_PATTERN 0
#endif
#if DDCONF_REGISTERED_PATTERN
#include "fine_pattern_pc.hxx"
#endif

#include <algorithm>
#include <array>
#include <cerrno>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <fcntl.h>
#include <fstream>
#include <iomanip>
#include <sstream>
#include <string>
#include <vector>
#include <unistd.h>

namespace {
constexpr PetscInt N = 6;
constexpr const char *HistoryKey = "__ns_exo_wk_rc_graph_history_v1";
constexpr const char *MatchedReferencePolicy = "reference-singleis-before-each-setup-v1";
PetscBool ReferenceSingleIS = PETSC_FALSE;
using Dense = std::array<PetscScalar, N * N>;

std::string Quote(const std::string &value)
{
  std::ostringstream out;
  out << '"';
  for (unsigned char c : value) {
    if (c == '"' || c == '\\') out << '\\' << c;
    else if (c == '\n') out << "\\n";
    else if (c == '\r') out << "\\r";
    else if (c == '\t') out << "\\t";
    else if (c < 32) out << "\\u" << std::hex << std::setw(4) << std::setfill('0') << (unsigned)c << std::dec;
    else out << c;
  }
  return out.str() + '"';
}

template <typename T> std::string Array(const std::vector<T> &values)
{
  std::ostringstream out;
  out << std::setprecision(17) << '[';
  for (size_t i = 0; i < values.size(); ++i) { if (i) out << ','; out << values[i]; }
  return out.str() + ']';
}

PetscErrorCode ExclusiveWrite(const std::string &path, const std::string &text)
{
  PetscFunctionBegin;
  int fd = open(path.c_str(), O_WRONLY | O_CREAT | O_EXCL, 0600);
  PetscCheck(fd >= 0, PETSC_COMM_SELF, PETSC_ERR_FILE_OPEN, "Cannot exclusively create %s: %s", path.c_str(), std::strerror(errno));
  size_t done = 0;
  while (done < text.size()) {
    const ssize_t count = write(fd, text.data() + done, text.size() - done);
    if (count < 0 && errno == EINTR) continue;
    if (count <= 0) { const int saved = errno; (void)close(fd); SETERRQ(PETSC_COMM_SELF, PETSC_ERR_FILE_WRITE, "Writing %s failed: %s", path.c_str(), std::strerror(saved)); }
    done += (size_t)count;
  }
  PetscCheck(close(fd) == 0, PETSC_COMM_SELF, PETSC_ERR_FILE_WRITE, "Closing %s failed", path.c_str());
  PetscFunctionReturn(PETSC_SUCCESS);
}

struct Checkpoints {
  std::string directory;
  PetscMPIInt rank = 0, ranks = 0;
  PetscErrorCode Write(PetscInt callback, const char *name, const char *phase, const std::string &payload) const {
    std::ostringstream path, out;
    PetscFunctionBegin;
    path << directory << "/checkpoint-r" << std::setw(6) << std::setfill('0') << rank
         << "-c" << std::setw(3) << callback << '-' << phase << ".json";
    out << "{\"schema_version\":1,\"kind\":\"rc_graph_lifecycle_checkpoint\",\"rank\":" << rank
        << ",\"ranks\":" << ranks << ",\"callback\":" << callback << ",\"case\":" << Quote(name)
        << ",\"phase\":" << Quote(phase) << ",\"scope\":\"partial-diagnostic-evidence-only\",\"payload\":" << payload << "}\n";
    PetscCall(ExclusiveWrite(path.str(), out.str()));
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  PetscErrorCode Lifetime(PetscInt callback, const char *name, const char *role, const char *phase, const std::string &payload) const {
    std::ostringstream path, out;
    PetscFunctionBegin;
    path << directory << "/lifetime-r" << std::setw(6) << std::setfill('0') << rank
         << "-c" << std::setw(3) << callback << '-' << role << '-' << phase << ".json";
    out << "{\"schema_version\":1,\"kind\":\"rc_graph_lifecycle_phase_checkpoint\",\"rank\":" << rank
        << ",\"ranks\":" << ranks << ",\"callback\":" << callback << ",\"case\":" << Quote(name)
        << ",\"role\":" << Quote(role) << ",\"phase\":" << Quote(phase)
        << ",\"scope\":\"public-reference-lifetime-observation-only\",\"payload\":" << payload << "}\n";
    PetscCall(ExclusiveWrite(path.str(), out.str()));
    PetscFunctionReturn(PETSC_SUCCESS);
  }
};

struct Stencil {
  std::vector<PetscInt> globalDofs;
  std::vector<PetscScalar> globalWeights;
  PetscMPIInt firstOwned = 0, ownedCount = 0;
};
struct Outlet {
  PetscInt n = 2;
  Stencil *stencil;
  PetscReal *tangent;
};
struct Case {
  const char *name;
  PetscReal tangent[2];
  PetscInt variant;
  bool fresh;
};
const Case Cases[] = {
  {"inactive_base", {0., 0.}, 0, false},
  {"activate_first", {.5, 0.}, 0, false},
  {"same_graph_new_values", {.75, 0.}, 1, false},
  {"activate_overlap", {.75, .25}, 1, false},
  {"both_inactive", {0., 0.}, 2, false},
  {"reactivate_same_graph", {.125, .5}, 2, false},
  {"fresh_matrix", {.125, 0.}, 2, true},
};

Dense ClosedMatrix(const Case &test)
{
  Dense matrix = {};
  for (PetscInt i = 0; i < N; ++i) {
    matrix[N * i + i] = 8. + i + .5 * test.variant;
    if (i) matrix[N * i + i - 1] = -.25;
    if (i + 1 < N) matrix[N * i + i + 1] = -.25;
  }
  const PetscInt vertices[2][3] = {{0, 2, 4}, {0, 2, 5}};
  const PetscScalar weights[2][3] = {{1., 2., -1.}, {.5, -1., 2.}};
  for (PetscInt k = 0; k < 2; ++k) for (PetscInt i = 0; i < 3; ++i) for (PetscInt j = 0; j < 3; ++j)
    matrix[N * vertices[k][i] + vertices[k][j]] += test.tangent[k] * weights[k][i] * weights[k][j];
  return matrix;
}

PetscErrorCode Stencils(PetscInt first, PetscInt last, Stencil values[2])
{
  const PetscInt vertices[2][3] = {{0, 2, 4}, {0, 2, 5}};
  const PetscScalar weights[2][3] = {{1., 2., -1.}, {.5, -1., 2.}};
  PetscFunctionBegin;
  for (PetscInt k = 0; k < 2; ++k) {
    auto &s = values[k];
    s.globalDofs.assign(vertices[k], vertices[k] + 3);
    s.globalWeights.assign(weights[k], weights[k] + 3);
    s.firstOwned = s.ownedCount = 0;
    while (s.firstOwned < 3 && s.globalDofs[s.firstOwned] < first) ++s.firstOwned;
    while (s.firstOwned + s.ownedCount < 3 && s.globalDofs[s.firstOwned + s.ownedCount] < last) ++s.ownedCount;
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Keep this loop in the original production order: outlet, owned row, column,
   ADD_VALUES. The reference never calls Ensure. */
PetscErrorCode OriginalNumericAdd(const Outlet &wk, Mat matrix)
{
  std::vector<PetscScalar> values;
  PetscFunctionBegin;
  PetscCall(MatSetOption(matrix, MAT_NEW_NONZERO_ALLOCATION_ERR, PETSC_FALSE));
  for (PetscInt k = 0; k < wk.n; ++k) {
    const auto &s = wk.stencil[k];
    if (!s.ownedCount || wk.tangent[k] == 0.) continue;
    const PetscInt count = (PetscInt)s.globalDofs.size();
    values.resize(count);
    for (PetscMPIInt row = s.firstOwned; row < s.firstOwned + s.ownedCount; ++row) {
      const PetscScalar scale = wk.tangent[k] * s.globalWeights[row];
      for (PetscInt j = 0; j < count; ++j) values[j] = scale * s.globalWeights[j];
      PetscCall(MatSetValues(matrix, 1, &s.globalDofs[row], count, s.globalDofs.data(), values.data(), ADD_VALUES));
    }
  }
  PetscCall(MatAssemblyBegin(matrix, MAT_FINAL_ASSEMBLY));
  PetscCall(MatAssemblyEnd(matrix, MAT_FINAL_ASSEMBLY));
  PetscFunctionReturn(PETSC_SUCCESS);
}

struct Metadata {
  DM dm = nullptr;
  ISLocalToGlobalMapping row = nullptr, col = nullptr;
  MatNullSpace nullspace = nullptr, transpose = nullptr, near = nullptr;
  std::vector<PetscInt> blocks;
  ~Metadata() {
    (void)MatNullSpaceDestroy(&near); (void)MatNullSpaceDestroy(&transpose); (void)MatNullSpaceDestroy(&nullspace);
    (void)ISLocalToGlobalMappingDestroy(&col); (void)ISLocalToGlobalMappingDestroy(&row); (void)DMDestroy(&dm);
  }
  PetscErrorCode Create(MPI_Comm comm, PetscMPIInt rank, PetscInt first, PetscInt last) {
    const PetscInt cell[2] = {0, 1}; const PetscReal coordinates[2] = {0., 1.};
    std::vector<PetscInt> rows, columns;
    PetscFunctionBegin;
    PetscCall(DMPlexCreateFromCellListPetsc(comm, 1, rank ? 0 : 1, rank ? 0 : 2, 2, PETSC_FALSE, cell, 1, coordinates, &dm));
    for (PetscInt i = first; i < last; ++i) rows.push_back(i);
    for (PetscInt i = 0; i < N; ++i) columns.push_back(i);
    PetscCall(ISLocalToGlobalMappingCreate(comm, 1, (PetscInt)rows.size(), rows.data(), PETSC_COPY_VALUES, &row));
    PetscCall(ISLocalToGlobalMappingCreate(comm, 1, N, columns.data(), PETSC_COPY_VALUES, &col));
    PetscCall(MatNullSpaceCreate(comm, PETSC_FALSE, 0, nullptr, &nullspace));
    PetscCall(MatNullSpaceCreate(comm, PETSC_FALSE, 0, nullptr, &transpose));
    PetscCall(MatNullSpaceCreate(comm, PETSC_TRUE, 0, nullptr, &near));
    if (last - first == 6) blocks = {2, 4};
    else for (PetscInt i = first; i < last; i += 2) blocks.push_back(2);
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  PetscErrorCode Attach(Mat matrix, const char *role) {
    PetscFunctionBegin;
    PetscCall(MatSetDM(matrix, dm));
    PetscCall(MatSetLocalToGlobalMapping(matrix, row, col));
    PetscCall(MatSetNullSpace(matrix, nullspace));
    PetscCall(MatSetTransposeNullSpace(matrix, transpose));
    PetscCall(MatSetNearNullSpace(matrix, near));
    PetscCall(MatSetBlockSizes(matrix, 2, 2));
    PetscCall(MatSetVariableBlockSizes(matrix, (PetscInt)blocks.size(), blocks.data()));
    PetscCall(MatSetVecType(matrix, VECSTANDARD));
    PetscCall(PetscObjectSetName((PetscObject)matrix, role));
    const std::string prefix = std::string(role) + "_";
    PetscCall(PetscObjectSetOptionsPrefix((PetscObject)matrix, prefix.c_str()));
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  PetscErrorCode RefCounts(std::vector<PetscInt> *counts) const {
    const PetscObject objects[] = {(PetscObject)dm, (PetscObject)row, (PetscObject)col,
                                  (PetscObject)nullspace, (PetscObject)transpose, (PetscObject)near};
    PetscFunctionBegin;
    counts->clear();
    for (auto object : objects) { PetscInt count; PetscCall(PetscObjectGetReference(object, &count)); counts->push_back(count); }
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  PetscErrorCode Refs(std::string *json) const {
    std::vector<PetscInt> counts;
    PetscFunctionBegin;
    PetscCall(RefCounts(&counts)); *json = Array(counts);
    PetscFunctionReturn(PETSC_SUCCESS);
  }
};

PetscErrorCode CheckEnsureReferences(Mat matrix, const Metadata &metadata, const std::vector<PetscInt> &before,
                                    PetscInt beforeMatrixReferences, PetscBool changed)
{
  std::vector<PetscInt> after; PetscInt matrixReferences;
  PetscFunctionBegin;
  PetscCall(metadata.RefCounts(&after)); PetscCall(PetscObjectGetReference((PetscObject)matrix, &matrixReferences));
  PetscCheck(metadata.row && metadata.col && metadata.row != metadata.col,
             PetscObjectComm((PetscObject)matrix), PETSC_ERR_PLIB, "The lifetime fixture requires distinct row/column mapping objects");
  PetscCheck(before.size() == 6 && after.size() == 6 && matrixReferences == beforeMatrixReferences,
             PetscObjectComm((PetscObject)matrix), PETSC_ERR_PLIB, "Ensure changed the public Mat reference count");
  for (size_t i = 0; i < before.size(); ++i) {
    const PetscInt delta = after[i] - before[i];
    const bool mappingWindow = changed && (i == 1 || i == 2);
    PetscCheck(mappingWindow ? (delta == 0 || delta == 1) : delta == 0,
               PetscObjectComm((PetscObject)matrix), PETSC_ERR_PLIB,
               "Ensure public reference delta outside the reviewed old-layout ownership window at slot %zu", i);
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode MakeMatrix(MPI_Comm comm, PetscInt local, Metadata &metadata, const char *role, Mat *out)
{
  PetscFunctionBegin;
  PetscCall(MatCreateAIJ(comm, local, local, N, N, 3, nullptr, 3, nullptr, out));
  PetscCall(MatSetOption(*out, MAT_NEW_NONZERO_ALLOCATION_ERR, PETSC_FALSE));
  PetscCall(MatSetOption(*out, MAT_IGNORE_ZERO_ENTRIES, PETSC_FALSE));
  PetscCall(metadata.Attach(*out, role));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode FillBase(Mat matrix, PetscInt variant)
{
  PetscInt first, last;
  PetscFunctionBegin;
  PetscCall(MatZeroEntries(matrix));
  PetscCall(MatGetOwnershipRange(matrix, &first, &last));
  for (PetscInt row = first; row < last; ++row) {
    std::vector<PetscInt> cols; std::vector<PetscScalar> vals;
    if (row) { cols.push_back(row - 1); vals.push_back(-.25); }
    cols.push_back(row); vals.push_back(8. + row + .5 * variant);
    if (row + 1 < N) { cols.push_back(row + 1); vals.push_back(-.25); }
    PetscCall(MatSetValues(matrix, 1, &row, (PetscInt)cols.size(), cols.data(), vals.data(), INSERT_VALUES));
  }
  PetscCall(MatAssemblyBegin(matrix, MAT_FINAL_ASSEMBLY));
  PetscCall(MatAssemblyEnd(matrix, MAT_FINAL_ASSEMBLY));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode Snapshot(Mat matrix, const Metadata &metadata, std::string *json)
{
  PetscObjectId id; PetscObjectState state, nonzero;
  PetscInt objectReferences;
  PetscLayout rowLayout, columnLayout;
  PetscObjectId rowMappingId = 0, columnMappingId = 0;
  PetscInt first, last, rowBS, colBS, count; const PetscInt *sizes;
  DM dm; ISLocalToGlobalMapping rowMap, colMap; MatNullSpace spaces[3];
  const char *name, *prefix; VecType vecType; MatType type;
  PetscOptions privateOptions;
  PetscObject history;
  PetscBool known[4] = {}, value[4] = {}, symmetryEternal;
  std::string refs; std::ostringstream out;
  PetscFunctionBegin;
  PetscCall(PetscObjectGetId((PetscObject)matrix, &id));
  PetscCall(PetscObjectGetReference((PetscObject)matrix, &objectReferences));
  PetscCall(PetscObjectStateGet((PetscObject)matrix, &state));
  PetscCall(MatGetNonzeroState(matrix, &nonzero));
  PetscCall(MatGetOwnershipRange(matrix, &first, &last));
  PetscCall(MatGetLayouts(matrix, &rowLayout, &columnLayout));
  PetscCall(MatGetDM(matrix, &dm)); PetscCall(MatGetLocalToGlobalMapping(matrix, &rowMap, &colMap));
  if (rowMap) PetscCall(PetscObjectGetId((PetscObject)rowMap, &rowMappingId));
  if (colMap) PetscCall(PetscObjectGetId((PetscObject)colMap, &columnMappingId));
  PetscCall(MatGetNullSpace(matrix, &spaces[0])); PetscCall(MatGetTransposeNullSpace(matrix, &spaces[1])); PetscCall(MatGetNearNullSpace(matrix, &spaces[2]));
  PetscCall(MatGetBlockSizes(matrix, &rowBS, &colBS)); PetscCall(MatGetVariableBlockSizes(matrix, &count, &sizes));
  std::vector<PetscInt> actualBlocks; if (count) actualBlocks.assign(sizes, sizes + count);
  PetscCall(MatGetVecType(matrix, &vecType)); PetscCall(MatGetType(matrix, &type));
  PetscCall(PetscObjectGetName((PetscObject)matrix, &name)); PetscCall(PetscObjectGetOptionsPrefix((PetscObject)matrix, &prefix));
  PetscCall(PetscObjectGetOptions((PetscObject)matrix, &privateOptions));
  PetscCall(MatIsSymmetricKnown(matrix, &known[0], &value[0]));
  PetscCall(MatIsHermitianKnown(matrix, &known[1], &value[1]));
  PetscCall(MatIsStructurallySymmetricKnown(matrix, &known[2], &value[2]));
  PetscCall(MatIsSPDKnown(matrix, &known[3], &value[3]));
  PetscCall(MatGetOption(matrix, MAT_SYMMETRY_ETERNAL, &symmetryEternal));
  PetscCall(PetscObjectQuery((PetscObject)matrix, HistoryKey, &history));
  std::vector<PetscInt> historyWords; PetscObjectId historyId = 0; PetscClassId historyClass = 0;
  if (history) {
    PetscCall(PetscObjectGetId(history, &historyId)); PetscCall(PetscObjectGetClassId(history, &historyClass));
    if (historyClass == IS_CLASSID) {
      PetscInt size; PetscCall(ISGetLocalSize((IS)history, &size));
      if (size == 13) { const PetscInt *data; PetscCall(ISGetIndices((IS)history, &data)); historyWords.assign(data, data + 13); PetscCall(ISRestoreIndices((IS)history, &data)); }
    }
  }
  PetscCall(metadata.Refs(&refs));
  const bool exact = dm == metadata.dm && rowMap == metadata.row && colMap == metadata.col &&
    spaces[0] == metadata.nullspace && spaces[1] == metadata.transpose && spaces[2] == metadata.near &&
    rowBS == 2 && colBS == 2 && actualBlocks == metadata.blocks && vecType && std::string(vecType) == VECSTANDARD;
  out << std::setprecision(17) << "{\"object_id\":" << (unsigned long long)id << ",\"object_state\":" << (long long)state
      << ",\"object_reference_count\":" << objectReferences
      << ",\"layout_addresses\":[" << (unsigned long long)(std::uintptr_t)rowLayout << ',' << (unsigned long long)(std::uintptr_t)columnLayout << ']'
      << ",\"mapping_object_ids\":[" << (unsigned long long)rowMappingId << ',' << (unsigned long long)columnMappingId << ']'
      << ",\"mapping_addresses\":[" << (unsigned long long)(std::uintptr_t)rowMap << ',' << (unsigned long long)(std::uintptr_t)colMap << ']'
      << ",\"mapping_objects_distinct\":" << (rowMap && colMap && rowMap != colMap ? "true" : "false")
      << ",\"nonzero_state\":" << (long long)nonzero << ",\"first\":" << first << ",\"last\":" << last
      << ",\"mat_type\":" << Quote(type ? type : "") << ",\"name\":" << Quote(name ? name : "")
      << ",\"prefix\":" << Quote(prefix ? prefix : "") << ",\"vector_type\":" << Quote(vecType ? vecType : "")
      << ",\"private_options_present\":" << (privateOptions ? "true" : "false")
      << ",\"private_options_address\":" << (unsigned long long)(std::uintptr_t)privateOptions
      << ",\"history_object_id\":" << (unsigned long long)historyId << ",\"history_class_id\":" << historyClass
      << ",\"history_words\":" << Array(historyWords)
      << ",\"fixed_block_sizes\":[" << rowBS << ',' << colBS << "],\"variable_block_sizes\":" << Array(actualBlocks)
      << ",\"metadata_exact\":" << (exact ? "true" : "false") << ",\"metadata_refs\":" << refs << ",\"symmetry_metadata\":{";
  const char *symmetryNames[4] = {"symmetric", "hermitian", "structurally_symmetric", "spd"};
  for (PetscInt i = 0; i < 4; ++i) {
    if (i) out << ',';
    out << Quote(symmetryNames[i]) << ":{\"known\":" << (known[i] ? "true" : "false")
        << ",\"value\":" << (known[i] ? (value[i] ? "true" : "false") : "null") << '}';
  }
  out << ",\"eternal\":" << (symmetryEternal ? "true" : "false") << "},\"rows\":[";
  for (PetscInt r = first; r < last; ++r) {
    PetscInt n; const PetscInt *c; const PetscScalar *v;
    PetscCall(MatGetRow(matrix, r, &n, &c, &v));
    std::vector<PetscInt> columns; std::vector<PetscReal> values;
    for (PetscInt j = 0; j < n; ++j) { columns.push_back(c[j]); values.push_back(PetscRealPart(v[j])); }
    PetscCall(MatRestoreRow(matrix, r, &n, &c, &v));
    if (r != first) out << ',';
    out << "{\"row\":" << r << ",\"columns\":" << Array(columns) << ",\"values\":" << Array(values) << '}';
  }
  out << "]}"; *json = out.str();
  PetscCheck(exact, PetscObjectComm((PetscObject)matrix), PETSC_ERR_PLIB, "Candidate lost public DM/L2G/nullspace/vbs/vector metadata");
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Independent content copies, not references to an IS subsequently compared
   with itself. These six-DOF test domains are not production ASM domains. */
PetscErrorCode DomainSnapshot(PC pc, std::string *json)
{
  PetscBool hasA, hasP, as, reuse, ilu, lu, inplace = PETSC_FALSE;
  const char *type;
  PetscInt refs; PetscObjectId pcId;
  std::ostringstream out;
  PetscFunctionBegin;
  PetscCall(PCGetOperatorsSet(pc, &hasA, &hasP));
  PetscCall(PCGetType(pc, &type)); PetscCall(PetscObjectGetReference((PetscObject)pc, &refs));
  PetscCall(PetscObjectGetId((PetscObject)pc, &pcId));
  PetscCall(PetscObjectTypeCompare((PetscObject)pc, PCASM, &as));
  PetscCall(PCGetReusePreconditioner(pc, &reuse));
  PetscCall(PetscObjectTypeCompare((PetscObject)pc, PCILU, &ilu)); PetscCall(PetscObjectTypeCompare((PetscObject)pc, PCLU, &lu));
  if (ilu || lu) PetscCall(PCFactorGetUseInPlace(pc, &inplace));
  out << "{\"pc_type\":" << Quote(type ? type : "") << ",\"pc_object_id\":" << (unsigned long long)pcId << ",\"pc_reference_count\":" << refs
      << ",\"has_a\":" << (hasA ? "true" : "false") << ",\"has_p\":" << (hasP ? "true" : "false")
      << ",\"reuse_preconditioner\":" << (reuse ? "true" : "false") << ",\"factor_inplace\":" << ((ilu || lu) ? (inplace ? "true" : "false") : "null");
  if (hasA && hasP) {
    Mat a, p; PetscObjectId aid, pid;
    PetscCall(PCGetOperators(pc, &a, &p)); PetscCall(PetscObjectGetId((PetscObject)a, &aid)); PetscCall(PetscObjectGetId((PetscObject)p, &pid));
    out << ",\"a_object_id\":" << (unsigned long long)aid << ",\"p_object_id\":" << (unsigned long long)pid;
  }
  if (hasA && hasP && as) {
    PetscInt n; IS *outer, *inner; PCASMType mode;
    PetscCall(PCASMGetLocalSubdomains(pc, &n, &outer, &inner)); PetscCall(PCASMGetType(pc, &mode));
    out << ",\"asm_type\":" << (int)mode << ",\"restrict\":" << (mode == PC_ASM_RESTRICT ? "true" : "false")
        << ",\"local_subdomains\":" << n << ",\"domains\":[";
    PetscCheck(n >= 0 && n <= 2 && (!n || (outer && inner)), PetscObjectComm((PetscObject)pc), PETSC_ERR_SUP, "Probe diagnostic domain capture exceeds its two-domain bound");
    for (PetscInt i = 0; i < n; ++i) {
      if (i) out << ',';
      out << '{';
      const IS sets[2] = {outer[i], inner[i]};
      for (PetscInt kind = 0; kind < 2; ++kind) {
        PetscInt size; const PetscInt *indices; std::vector<PetscInt> copied;
        PetscCheck(sets[kind], PetscObjectComm((PetscObject)pc), PETSC_ERR_PLIB, "Probe domain IS missing");
        PetscCall(ISGetLocalSize(sets[kind], &size));
        PetscCheck(size >= 0 && size <= N, PETSC_COMM_SELF, PETSC_ERR_SUP, "Probe IS exceeds six-row bound");
        PetscCall(ISGetIndices(sets[kind], &indices)); if (size) copied.assign(indices, indices + size); PetscCall(ISRestoreIndices(sets[kind], &indices));
        if (kind) out << ',';
        out << (kind ? "\"inner\":" : "\"outer\":") << Array(copied);
      }
      out << '}';
    }
    out << ']';
  } else out << ",\"domains\":null,\"domain_scope\":\"operator unset or unsupported type; no lazy operator created\"";
  *json = out.str() + '}';
  PetscFunctionReturn(PETSC_SUCCESS);
}

struct Events {
  PetscLogStage stage;
  PetscLogEvent symbolic, numeric, pcSetup;
  PetscErrorCode Init(PetscLogStage s) {
    PetscFunctionBegin; stage = s;
    PetscCall(PetscLogEventGetId("MatILUFactorSym", &symbolic));
    PetscCall(PetscLogEventGetId("MatLUFactorNum", &numeric));
    PetscCall(PetscLogEventGetId("PCSetUp", &pcSetup));
    PetscCheck(symbolic >= 0 && numeric >= 0 && pcSetup >= 0, PETSC_COMM_WORLD, PETSC_ERR_SUP, "Actual PETSc factor/setup events unavailable; unknown is not passed");
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  PetscErrorCode Counts(std::vector<PetscInt> *out) const {
    PetscEventPerfInfo s = {}, n = {};
    PetscFunctionBegin;
    PetscCall(PetscLogEventGetPerfInfo(stage, symbolic, &s));
    PetscCall(PetscLogEventGetPerfInfo(stage, numeric, &n));
    *out = {s.count, n.count}; PetscFunctionReturn(PETSC_SUCCESS);
  }
  PetscErrorCode SetupCount(PetscInt *count) const {
    PetscEventPerfInfo info = {};
    PetscFunctionBegin;
    PetscCall(PetscLogEventGetPerfInfo(stage, pcSetup, &info)); *count = info.count;
    PetscFunctionReturn(PETSC_SUCCESS);
  }
};

PetscErrorCode CaptureError(MPI_Comm, int, const char *, const char *, PetscErrorCode, PetscErrorType, const char *, void *);

PetscErrorCode SmallOperator(Mat matrix, std::string *json)
{
  PetscObjectId id; PetscObjectState state, nonzero;
  PetscInt first, last, m, n; MatType type;
  PetscFunctionBegin;
  PetscCall(PetscObjectGetId((PetscObject)matrix, &id));
  PetscCall(PetscObjectStateGet((PetscObject)matrix, &state)); PetscCall(MatGetNonzeroState(matrix, &nonzero));
  PetscCall(MatGetSize(matrix, &m, &n)); PetscCall(MatGetOwnershipRange(matrix, &first, &last)); PetscCall(MatGetType(matrix, &type));
  PetscCheck(m == N && n == N && first >= 0 && last <= N, PetscObjectComm((PetscObject)matrix), PETSC_ERR_SUP,
             "The bounded identity-subdomain observer only permits the actual six-by-six operator");
  std::ostringstream out;
  out << std::setprecision(17) << "{\"object_id\":" << (unsigned long long)id << ",\"object_state\":" << (long long)state
      << ",\"nonzero_state\":" << (long long)nonzero << ",\"mat_type\":" << Quote(type ? type : "")
      << ",\"size\":[" << m << ',' << n << "],\"first\":" << first << ",\"last\":" << last << ",\"rows\":[";
  for (PetscInt row = first; row < last; ++row) {
    PetscInt count; const PetscInt *columns; const PetscScalar *values;
    PetscCall(MatGetRow(matrix, row, &count, &columns, &values));
    std::vector<PetscInt> c; std::vector<PetscReal> v;
    for (PetscInt i = 0; i < count; ++i) { c.push_back(columns[i]); v.push_back(PetscRealPart(values[i])); }
    PetscCall(MatRestoreRow(matrix, row, &count, &columns, &values));
    if (row != first) out << ',';
    out << "{\"row\":" << row << ",\"columns\":" << Array(c) << ",\"values\":" << Array(v) << '}';
  }
  *json = out.str() + "]}";
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Getter-only: explicit domains may yield success with a NULL sub-KSP array
   before setup. Default domains can instead return the exact ORDER error.
   first_local is deliberately NULL: this observation must not add MPI_Scan. */
PetscErrorCode SubdomainOperators(KSP ksp, std::string *json)
{
  PC pc; const char *pcType; PetscBool hasA, hasP; PetscInt count = -1; KSP *sub = nullptr;
  std::string message;
  PetscFunctionBegin;
  PetscCall(KSPGetPC(ksp, &pc)); PetscCall(PCGetType(pc, &pcType));
  PetscCheck(pcType && std::string(pcType) == PCASM, PetscObjectComm((PetscObject)ksp), PETSC_ERR_SUP, "The observer requires the declared ASM fixture");
  PetscCall(PCGetOperatorsSet(pc, &hasA, &hasP));
  PetscCall(PetscPushErrorHandler(CaptureError, &message));
  const PetscErrorCode code = PCASMGetSubKSP(pc, &count, nullptr, &sub);
  PetscCall(PetscPopErrorHandler());
  if (code && code != PETSC_ERR_ORDER) PetscFunctionReturn(code);
  std::ostringstream out;
  out << "{\"pc_type\":\"asm\",\"parent_a_set\":" << (hasA ? "true" : "false")
      << ",\"parent_p_set\":" << (hasP ? "true" : "false") << ",\"get_sub_ksp_error\":" << code
      << ",\"first_local_requested\":false"
      << ",\"get_sub_ksp_message\":" << Quote(message) << ",\"subksp_array_present\":" << (sub ? "true" : "false");
  if (code) {
    out << ",\"status\":\"not-materialized-order\",\"local_subdomains\":null,\"operator_a\":null,\"operator_p\":null}";
  } else if (!sub) {
    out << ",\"status\":\"not-materialized-null\",\"local_subdomains\":" << count << ",\"operator_a\":null,\"operator_p\":null}";
  } else {
    PetscCheck(count == 1 && sub[0], PetscObjectComm((PetscObject)ksp), PETSC_ERR_PLIB, "The actual fixed-domain observer requires one non-NULL sub-KSP");
    PetscObjectId childId; PetscBool subA, subP;
    PetscCall(PetscObjectGetId((PetscObject)sub[0], &childId)); PetscCall(KSPGetOperatorsSet(sub[0], &subA, &subP));
    out << ",\"local_subdomains\":1,\"subksp_object_id\":" << (unsigned long long)childId
        << ",\"sub_a_set\":" << (subA ? "true" : "false") << ",\"sub_p_set\":" << (subP ? "true" : "false");
    PetscCheck(subA == subP, PetscObjectComm((PetscObject)ksp), PETSC_ERR_ARG_WRONGSTATE, "Partially set observed sub-KSP operators");
    if (!subA) out << ",\"status\":\"sub-operators-unset\",\"operator_a\":null,\"operator_p\":null}";
    else {
      Mat a, p; std::string aJson, pJson;
      PetscCall(KSPGetOperators(sub[0], &a, &p));
      PetscCall(SmallOperator(a, &aJson)); PetscCall(SmallOperator(p, &pJson));
      out << ",\"status\":\"materialized\",\"operator_a\":" << aJson << ",\"operator_p\":" << pJson << '}';
    }
  }
  *json = out.str();
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Small public observations, never a setter or a factor/setup call. Each
   phase is exclusively written before proceeding so a later failure leaves
   the actual ownership window instead of an invented terminal summary. */
PetscErrorCode VectorLifetime(Vec vector, PetscLayout rowLayout, PetscLayout columnLayout, std::string *json)
{
  PetscObjectId id, mappingId = 0;
  PetscInt references;
  PetscLayout layout;
  ISLocalToGlobalMapping mapping;
  PetscFunctionBegin;
  if (!vector) { *json = "null"; PetscFunctionReturn(PETSC_SUCCESS); }
  PetscCall(PetscObjectGetId((PetscObject)vector, &id));
  PetscCall(PetscObjectGetReference((PetscObject)vector, &references));
  PetscCall(VecGetLayout(vector, &layout)); PetscCall(VecGetLocalToGlobalMapping(vector, &mapping));
  if (mapping) PetscCall(PetscObjectGetId((PetscObject)mapping, &mappingId));
  std::ostringstream out;
  out << "{\"object_id\":" << (unsigned long long)id << ",\"object_reference_count\":" << references
      << ",\"layout_address\":" << (unsigned long long)(std::uintptr_t)layout
      << ",\"mapping_object_id\":" << (unsigned long long)mappingId
      << ",\"mapping_address\":" << (unsigned long long)(std::uintptr_t)mapping
      << ",\"shares_matrix_row_layout\":" << (layout == rowLayout ? "true" : "false")
      << ",\"shares_matrix_column_layout\":" << (layout == columnLayout ? "true" : "false") << '}';
  *json = out.str();
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode LifetimePhase(Mat matrix, KSP ksp, const Metadata &metadata, const Events &events,
                            const Checkpoints &checkpoints, PetscInt callback, const char *name,
                            const char *role, const char *phase, PetscBool localVectorsAlive,
                            PetscBool referenceSetterAccepted, std::vector<std::string> *phases)
{
  std::string snapshot, rhsJson, solutionJson, subdomainJson; std::vector<PetscInt> counts;
  PetscLayout rowLayout, columnLayout; Vec rhs, solution;
  PetscFunctionBegin;
  PetscCall(Snapshot(matrix, metadata, &snapshot)); PetscCall(events.Counts(&counts));
  PetscCall(MatGetLayouts(matrix, &rowLayout, &columnLayout));
  PetscCall(KSPGetRhs(ksp, &rhs)); PetscCall(KSPGetSolution(ksp, &solution));
  PetscCall(VectorLifetime(rhs, rowLayout, columnLayout, &rhsJson));
  PetscCall(VectorLifetime(solution, rowLayout, columnLayout, &solutionJson));
  PetscCall(SubdomainOperators(ksp, &subdomainJson));
  std::ostringstream out;
  out << "{\"phase\":" << Quote(phase) << ",\"matrix\":" << snapshot
      << ",\"factor_event_counts\":" << Array(counts)
      << ",\"local_work_vectors_alive\":" << (localVectorsAlive ? "true" : "false")
      << ",\"ksp_public_rhs\":" << rhsJson << ",\"ksp_public_solution\":" << solutionJson
      << ",\"subdomain_operators\":" << subdomainJson
      << ",\"reference_singleis_setter_accepted\":" << (referenceSetterAccepted ? "true" : "false")
      << ",\"algorithm_workspace_scope\":\"Private GMRES/subKSP work vectors are not enumerated; source ownership audit is separate\"}";
  const std::string observation = out.str();
  PetscCall(checkpoints.Lifetime(callback, name, role, phase, observation));
  phases->push_back(observation);
  PetscFunctionReturn(PETSC_SUCCESS);
}

struct Solver {
  KSP ksp = nullptr; IS outer = nullptr, inner = nullptr;
  ~Solver() { (void)KSPDestroy(&ksp); (void)ISDestroy(&inner); (void)ISDestroy(&outer); }
  PetscErrorCode Create(MPI_Comm comm, PetscInt first, PetscInt last, const char *role) {
    std::vector<PetscInt> all, owned; PC pc;
    PetscFunctionBegin;
    for (PetscInt i = 0; i < N; ++i) all.push_back(i);
    for (PetscInt i = first; i < last; ++i) owned.push_back(i);
    PetscCall(ISCreateGeneral(PETSC_COMM_SELF, N, all.data(), PETSC_COPY_VALUES, &outer));
    PetscCall(ISCreateGeneral(PETSC_COMM_SELF, (PetscInt)owned.size(), owned.data(), PETSC_COPY_VALUES, &inner));
    PetscCall(KSPCreate(comm, &ksp));
    const std::string prefix = std::string(role) + "_";
    PetscCall(KSPSetOptionsPrefix(ksp, prefix.c_str()));
    PetscCall(KSPSetType(ksp, KSPGMRES)); PetscCall(KSPGMRESSetRestart(ksp, N));
    PetscCall(KSPSetPCSide(ksp, PC_RIGHT)); PetscCall(KSPSetNormType(ksp, KSP_NORM_UNPRECONDITIONED));
    PetscCall(KSPSetTolerances(ksp, 1.e-12, 1.e-14, PETSC_DEFAULT, 30));
    PetscCall(KSPSetErrorIfNotConverged(ksp, PETSC_TRUE));
    PetscCall(KSPGetPC(ksp, &pc)); PetscCall(PCSetType(pc, PCASM));
    PetscCall(PCASMSetType(pc, PC_ASM_RESTRICT)); PetscCall(PCASMSetOverlap(pc, 0));
    PetscCall(PCASMSetLocalSubdomains(pc, 1, &outer, &inner));
    const std::string sub = "-" + prefix + "sub_";
    PetscCall(PetscOptionsSetValue(nullptr, (sub + "ksp_type").c_str(), "preonly"));
    PetscCall(PetscOptionsSetValue(nullptr, (sub + "pc_type").c_str(), "ilu"));
    PetscCall(PetscOptionsSetValue(nullptr, (sub + "pc_factor_levels").c_str(), "0"));
    PetscCall(PetscOptionsSetValue(nullptr, (sub + "pc_factor_mat_solver_type").c_str(), "petsc"));
    PetscCall(KSPSetFromOptions(ksp));
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  PetscErrorCode Solve(Mat matrix, const Metadata &metadata, const char *role, const Case &test,
                       const Events &events, const Checkpoints &checkpoints, PetscInt callback, std::string *json) {
    Vec b, x, residual; PC pc; PetscInt first, last, its, nlocal, offset; KSP *sub;
    KSPConvergedReason reason; PetscReal trueNorm, bnorm, error;
    std::vector<PetscInt> before, setup, solved; std::vector<PetscReal> localB, localX, localR;
    std::vector<std::string> phases;
    PetscBool referenceSetterAccepted = PETSC_FALSE;
    const Dense closed = ClosedMatrix(test);
    PetscFunctionBegin;
    PetscCall(LifetimePhase(matrix, ksp, metadata, events, checkpoints, callback, test.name, role, "before-local-vectors", PETSC_FALSE, referenceSetterAccepted, &phases));
    PetscCall(MatCreateVecs(matrix, &x, &b)); PetscCall(VecDuplicate(b, &residual));
    PetscCall(LifetimePhase(matrix, ksp, metadata, events, checkpoints, callback, test.name, role, "after-local-vectors", PETSC_TRUE, referenceSetterAccepted, &phases));
    PetscCall(VecGetOwnershipRange(b, &first, &last));
    for (PetscInt row = first; row < last; ++row) {
      PetscScalar value = 0.;
      for (PetscInt j = 0; j < N; ++j) value += closed[N * row + j] * ((j + 1.) / 8. + test.variant / 16.);
      PetscCall(VecSetValue(b, row, value, INSERT_VALUES)); localB.push_back(PetscRealPart(value));
    }
    PetscCall(VecAssemblyBegin(b)); PetscCall(VecAssemblyEnd(b)); PetscCall(VecSet(x, 0.));
    PetscCall(KSPSetOperators(ksp, matrix, matrix)); PetscCall(KSPGetPC(ksp, &pc));
    PetscCall(PCSetReusePreconditioner(pc, PETSC_FALSE));
    if (ReferenceSingleIS && std::string(role) == "reference") {
      PetscCall(MatSetOption(matrix, MAT_SUBMAT_SINGLEIS, PETSC_TRUE));
      referenceSetterAccepted = PETSC_TRUE;
    }
    PetscCall(LifetimePhase(matrix, ksp, metadata, events, checkpoints, callback, test.name, role, "after-set-operators", PETSC_TRUE, referenceSetterAccepted, &phases));
    PetscCall(events.Counts(&before)); PetscCall(KSPSetUp(ksp)); PetscCall(events.Counts(&setup));
    PetscCall(LifetimePhase(matrix, ksp, metadata, events, checkpoints, callback, test.name, role, "after-ksp-setup", PETSC_TRUE, referenceSetterAccepted, &phases));
    PetscCall(PCASMGetSubKSP(pc, &nlocal, &offset, &sub));
    PetscCheck(nlocal == 1, PetscObjectComm((PetscObject)matrix), PETSC_ERR_PLIB, "Expected one explicit full-graph subdomain per rank");
    const char *actualKsp, *actualPc; MatSolverType actualSolver; PC subpc; PetscInt actualLevels; PetscBool subReuse, subInplace;
    PetscCall(KSPGetType(sub[0], &actualKsp)); PetscCall(KSPGetPC(sub[0], &subpc));
    PetscCall(PCGetType(subpc, &actualPc)); PetscCall(PCFactorGetMatSolverType(subpc, &actualSolver));
    PetscCall(PCFactorGetLevels(subpc, &actualLevels));
    PetscCall(PCGetReusePreconditioner(subpc, &subReuse)); PetscCall(PCFactorGetUseInPlace(subpc, &subInplace));
    PetscCheck(std::string(actualKsp) == KSPPREONLY && std::string(actualPc) == PCILU && actualSolver && std::string(actualSolver) == MATSOLVERPETSC,
               PetscObjectComm((PetscObject)matrix), PETSC_ERR_PLIB, "Actual subsolver differs from declared PETSc ILU(0)");
    PetscCall(KSPSolve(ksp, b, x)); PetscCall(events.Counts(&solved));
    PetscCall(LifetimePhase(matrix, ksp, metadata, events, checkpoints, callback, test.name, role, "after-ksp-solve", PETSC_TRUE, referenceSetterAccepted, &phases));
    PetscCall(KSPGetConvergedReason(ksp, &reason)); PetscCall(KSPGetIterationNumber(ksp, &its));
    PetscCall(MatMult(matrix, x, residual)); PetscCall(VecAXPY(residual, -1., b));
    PetscCall(VecNorm(residual, NORM_2, &trueNorm)); PetscCall(VecNorm(b, NORM_2, &bnorm));
    const PetscScalar *a, *r;
    PetscCall(VecGetArrayRead(x, &a)); PetscCall(VecGetArrayRead(residual, &r));
    PetscReal localError = 0.;
    for (PetscInt i = first; i < last; ++i) {
      localX.push_back(PetscRealPart(a[i - first])); localR.push_back(PetscRealPart(r[i - first]));
      localError = PetscMax(localError, PetscAbsScalar(a[i - first] - ((i + 1.) / 8. + test.variant / 16.)));
    }
    PetscCall(VecRestoreArrayRead(residual, &r)); PetscCall(VecRestoreArrayRead(x, &a));
    PetscCallMPI(MPI_Allreduce(&localError, &error, 1, MPIU_REAL, MPI_MAX, PetscObjectComm((PetscObject)matrix)));
    const PetscReal target = PetscMax(1.e-12, 1.e-11 * bnorm);
    PetscCheck(reason > 0 && trueNorm <= target && error < 1.e-10, PetscObjectComm((PetscObject)matrix), PETSC_ERR_NOT_CONVERGED, "Independent closed-vector/true-residual check failed");
    std::string domains; PetscCall(DomainSnapshot(pc, &domains));
    std::ostringstream out;
    out << std::setprecision(17) << "{\"reason\":" << (int)reason << ",\"iterations\":" << its << ",\"true_residual\":" << trueNorm
        << ",\"rhs_norm\":" << bnorm << ",\"target\":" << target << ",\"closed_solution_max_error\":" << error
        << ",\"factor_events_before\":" << Array(before) << ",\"factor_events_after_setup\":" << Array(setup)
        << ",\"factor_events_after_solve\":" << Array(solved) << ",\"symbolic_event\":\"MatILUFactorSym\",\"numeric_event\":\"MatLUFactorNum\""
        << ",\"sub_ksp_type\":" << Quote(actualKsp) << ",\"sub_pc_type\":" << Quote(actualPc) << ",\"sub_factor_solver\":" << Quote(actualSolver)
        << ",\"sub_factor_levels\":" << actualLevels << ",\"asm_domains\":" << domains
        << ",\"sub_reuse_preconditioner\":" << (subReuse ? "true" : "false") << ",\"sub_factor_inplace\":" << (subInplace ? "true" : "false")
        << ",\"reference_extraction_policy\":" << Quote(ReferenceSingleIS ? MatchedReferencePolicy : "legacy-unhinted-reference")
        << ",\"reference_singleis_setter_accepted\":" << (referenceSetterAccepted ? "true" : "false")
        << ",\"extraction_policy_scope\":\"Reference setter acknowledgement only; candidate receives no extra observer setter; actual submatrix state and rows are separate public observations\""
        << ",\"rhs\":" << Array(localB) << ",\"solution\":" << Array(localX) << ",\"residual_vector\":" << Array(localR);
    PetscCall(VecDestroy(&residual)); PetscCall(VecDestroy(&x)); PetscCall(VecDestroy(&b));
    PetscCall(LifetimePhase(matrix, ksp, metadata, events, checkpoints, callback, test.name, role, "after-local-vector-destroy", PETSC_FALSE, referenceSetterAccepted, &phases));
    out << ",\"reference_lifetime_phases\":" << Array(phases) << '}';
    *json = out.str();
    PetscFunctionReturn(PETSC_SUCCESS);
  }
};

PetscErrorCode CandidateEnsure(Outlet &wk, Mat matrix, PetscInt callback, PC pc, PetscBool *changed, std::string *witness, PC secondConsumer = nullptr)
{
  PetscFunctionBegin;
  *changed = PETSC_FALSE;
#if DDCONF_REGISTERED_PATTERN
  wk_rc_graph::DirectPatternContext context;
  context.pcs = {pc, secondConsumer ? secondConsumer : pc}; // default pre/post alias must be deduplicated
  auto handler = wk_rc_graph::MakeDirectPCPatternHandler(&context);
  std::string before, after, secondBefore, secondAfter;
  PetscCall(DomainSnapshot(pc, &before));
  if (secondConsumer) PetscCall(DomainSnapshot(secondConsumer, &secondBefore));
  const PetscErrorCode code = wk_rc_graph::Ensure(&wk, matrix, callback, "candidate", &handler, changed);
  const PetscErrorCode destroyCode = fine_pattern_pc::Destroy(&context.plan);
  const PetscErrorCode snapshotCode = DomainSnapshot(pc, &after);
  const PetscErrorCode secondSnapshotCode = secondConsumer ? DomainSnapshot(secondConsumer, &secondAfter) : PETSC_SUCCESS;
  const auto &s = context.summary;
  std::ostringstream out;
  out << "{\"registered\":true,\"name\":" << Quote(handler.name ? handler.name : "") << ",\"requested_consumers\":2"
      << ",\"preflight_calls\":" << context.preflight_calls << ",\"commit_calls\":" << context.commit_calls
      << ",\"plan_cleanup_error\":" << destroyCode << ",\"domain_snapshot_error\":" << snapshotCode
      << ",\"before_domains\":" << before << ",\"after_domains\":" << (after.empty() ? "null" : after)
      << ",\"distinct_second_consumer\":" << (secondConsumer && secondConsumer != pc ? "true" : "false")
      << ",\"second_domain_snapshot_error\":" << secondSnapshotCode
      << ",\"second_before_domains\":" << (secondBefore.empty() ? "null" : secondBefore)
      << ",\"second_after_domains\":" << (secondAfter.empty() ? "null" : secondAfter)
      << ",\"summary\":{\"pcs_seen\":" << s.pcs_seen << ",\"unique_pcs\":" << s.unique_pcs
      << ",\"operators_unset\":" << s.operators_unset << ",\"unassociated\":" << s.unassociated
      << ",\"matched\":" << s.matched << ",\"invalidated\":" << s.invalidated
      << ",\"asm_domains_verified\":" << s.asm_domains_verified
      << ",\"singleis_reapplied\":" << (s.singleis_reapplied ? "true" : "false") << "}}";
  *witness = out.str();
  if (code) PetscFunctionReturn(code);
  PetscCall(destroyCode); PetscCall(snapshotCode); PetscCall(secondSnapshotCode);
#else
  *witness = "{\"registered\":false,\"preflight_calls\":0,\"commit_calls\":0}";
  PetscCall(wk_rc_graph::Ensure(&wk, matrix, callback, "candidate"));
#endif
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CaptureError(MPI_Comm, int, const char *, const char *, PetscErrorCode code, PetscErrorType, const char *message, void *context)
{
  auto &text = *static_cast<std::string *>(context);
  if (message && text.size() < 4096) { if (!text.empty()) text += '\n'; text += message; if (text.size() > 4096) text.resize(4096); }
  return code;
}

PetscErrorCode Rejected(Outlet &wk, Mat matrix, const Metadata &metadata, PetscInt callback,
                        const char *name, const char *token, std::string *json, const Checkpoints &checkpoints,
                        PC consumer = nullptr, const Events *events = nullptr, PC secondConsumer = nullptr)
{
  std::string before, after, message, patternWitness = "null";
  std::vector<PetscInt> countsBefore, countsAfter;
  PetscInt setupBefore = -1, setupAfter = -1;
  PetscBool patternChanged = PETSC_FALSE;
  PetscFunctionBegin;
  PetscCall(Snapshot(matrix, metadata, &before));
  PetscCall(checkpoints.Write(callback, name, "before-expected-refusal", before));
  if (events) { PetscCall(events->Counts(&countsBefore)); PetscCall(events->SetupCount(&setupBefore)); }
  PetscCall(PetscPushErrorHandler(CaptureError, &message));
  const PetscErrorCode code = consumer ? CandidateEnsure(wk, matrix, callback, consumer, &patternChanged, &patternWitness, secondConsumer)
                                       : wk_rc_graph::Ensure(&wk, matrix, callback, "candidate");
  PetscCall(PetscPopErrorHandler()); PetscCall(Snapshot(matrix, metadata, &after));
  const PetscErrorCode countsCode = events ? events->Counts(&countsAfter) : PETSC_SUCCESS;
  const PetscErrorCode setupCode = events ? events->SetupCount(&setupAfter) : PETSC_SUCCESS;
  const bool passed = code == PETSC_ERR_SUP && message.find(token) != std::string::npos && before == after && !patternChanged && !countsCode && !setupCode && countsBefore == countsAfter && setupBefore == setupAfter;
  PetscMPIInt matrixCommunicatorSize;
  PetscCallMPI(MPI_Comm_size(PetscObjectComm((PetscObject)matrix), &matrixCommunicatorSize));
  std::ostringstream out;
  out << "{\"name\":" << Quote(name) << ",\"passed\":" << (passed ? "true" : "false") << ",\"error_code\":" << code
      << ",\"expected_error_code\":" << PETSC_ERR_SUP << ",\"required_token\":" << Quote(token) << ",\"message\":" << Quote(message)
      << ",\"matrix_communicator_size\":" << matrixCommunicatorSize
      << ",\"pattern_changed\":" << (patternChanged ? "true" : "false") << ",\"pattern_handler\":" << patternWitness
      << ",\"factor_counts_before\":" << Array(countsBefore) << ",\"factor_counts_after\":" << Array(countsAfter) << ",\"factor_counts_error\":" << countsCode
      << ",\"pc_setup_count_before\":" << setupBefore << ",\"pc_setup_count_after\":" << setupAfter << ",\"pc_setup_count_error\":" << setupCode
      << ",\"before\":" << before << ",\"after\":" << after << ",\"unchanged\":" << (before == after ? "true" : "false") << '}';
  *json = out.str();
  PetscCall(checkpoints.Write(callback, name, "expected-refusal-result", *json));
  PetscCheck(passed, PetscObjectComm((PetscObject)matrix), PETSC_ERR_PLIB, "Expected precise negative %s was not rejected without mutation", name);
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode Run()
{
  PetscMPIInt rank, ranks; PetscInt local, first = 0, last; char directory[PETSC_MAX_PATH_LEN]; PetscBool found;
  PetscLogStage stage; Events events;
  Metadata referenceMetadata, candidateMetadata; Solver referenceSolver, candidateSolver;
  Mat reference = nullptr, candidate = nullptr; Stencil stencils[2]; PetscReal tangents[2] = {0., 0.}; Outlet wk{2, stencils, tangents};
  std::string referenceBaseline, candidateBaseline; std::vector<std::string> records, negatives;
  std::string lastCandidateAfterSolve = "null";
  Checkpoints checkpoints;
  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(PETSC_COMM_WORLD, &rank)); PetscCallMPI(MPI_Comm_size(PETSC_COMM_WORLD, &ranks));
  PetscCheck(ranks == 1 || ranks == 2 || ranks == 4, PETSC_COMM_WORLD, PETSC_ERR_SUP, "Only explicitly declared 1/2/4 layouts are supported");
  local = ranks == 1 ? 6 : ranks == 2 ? (rank ? 2 : 4) : (rank == 3 ? 0 : 2);
  PetscCallMPI(MPI_Exscan(&local, &first, 1, MPIU_INT, MPI_SUM, PETSC_COMM_WORLD)); if (!rank) first = 0; last = first + local;
  PetscCall(PetscOptionsGetString(nullptr, nullptr, "-rc_lifecycle_output", directory, sizeof(directory), &found));
  PetscCheck(found && directory[0], PETSC_COMM_WORLD, PETSC_ERR_USER_INPUT, "-rc_lifecycle_output is required and must be a fresh wrapper-owned directory");
  PetscCall(PetscOptionsGetBool(nullptr, nullptr, "-rc_lifecycle_reference_singleis", &ReferenceSingleIS, nullptr));
  checkpoints.directory = directory; checkpoints.rank = rank; checkpoints.ranks = ranks;
  PetscCall(PetscLogStageRegister("RC lifecycle bounded cases", &stage)); PetscCall(PetscLogStagePush(stage));
  PetscCall(referenceMetadata.Create(PETSC_COMM_WORLD, rank, first, last)); PetscCall(candidateMetadata.Create(PETSC_COMM_WORLD, rank, first, last));
  PetscCall(referenceMetadata.Refs(&referenceBaseline)); PetscCall(candidateMetadata.Refs(&candidateBaseline));
  PetscCall(referenceSolver.Create(PETSC_COMM_WORLD, first, last, "reference")); PetscCall(candidateSolver.Create(PETSC_COMM_WORLD, first, last, "candidate"));
  PetscCall(MakeMatrix(PETSC_COMM_WORLD, local, referenceMetadata, "reference", &reference));
  PetscCall(MakeMatrix(PETSC_COMM_WORLD, local, candidateMetadata, "candidate", &candidate));
  PetscCall(Stencils(first, last, stencils)); PetscCall(events.Init(stage));
  for (PetscInt index = 0; index < (PetscInt)(sizeof(Cases) / sizeof(Cases[0])); ++index) {
    const auto &test = Cases[index];
    if (test.fresh) {
      PetscCall(MatDestroy(&reference)); PetscCall(MatDestroy(&candidate));
      PetscCall(MakeMatrix(PETSC_COMM_WORLD, local, referenceMetadata, "reference", &reference));
      PetscCall(MakeMatrix(PETSC_COMM_WORLD, local, candidateMetadata, "candidate", &candidate));
    }
    tangents[0] = test.tangent[0]; tangents[1] = test.tangent[1];
    PetscCall(FillBase(reference, test.variant)); PetscCall(FillBase(candidate, test.variant));
    std::string before, after, refMatrix, candMatrix, refSolve, candSolve;
    std::vector<PetscInt> refsBeforeEnsure; PetscInt matrixReferencesBeforeEnsure;
    PetscCall(Snapshot(candidate, candidateMetadata, &before)); PetscCall(candidateMetadata.RefCounts(&refsBeforeEnsure));
    PetscCall(PetscObjectGetReference((PetscObject)candidate, &matrixReferencesBeforeEnsure));
    std::vector<PetscInt> countsBefore; PetscCall(events.Counts(&countsBefore));
    std::ostringstream pre;
    pre << "{\"matrix\":" << before << ",\"factor_event_counts\":" << Array(countsBefore)
        << ",\"previous_operator_observed_after_solve\":" << (test.fresh ? "null" : lastCandidateAfterSolve)
        << ",\"pc_internal_cached_state\":null,\"pc_cache_scope\":\"only public operator observations, no private PC fields read\"}";
    PetscCall(checkpoints.Write(index + 1, test.name, "before-ensure", pre.str()));
    std::string ensureMessage, patternWitness;
    PetscBool patternChanged = PETSC_FALSE; PC consumer;
    PetscCall(KSPGetPC(candidateSolver.ksp, &consumer));
    PetscCall(PetscPushErrorHandler(CaptureError, &ensureMessage));
    const PetscErrorCode ensureCode = CandidateEnsure(wk, candidate, index + 1, consumer, &patternChanged, &patternWitness);
    PetscCall(PetscPopErrorHandler());
    if (ensureCode) {
      std::string afterError, snapshotMessage;
      PetscCall(PetscPushErrorHandler(CaptureError, &snapshotMessage));
      const PetscErrorCode snapshotCode = Snapshot(candidate, candidateMetadata, &afterError);
      PetscCall(PetscPopErrorHandler());
      std::vector<PetscInt> countsAfter; const PetscErrorCode countsCode = events.Counts(&countsAfter);
      std::ostringstream failure;
      failure << "{\"error_code\":" << ensureCode << ",\"message\":" << Quote(ensureMessage) << ",\"before\":" << before
              << ",\"after\":" << (afterError.empty() ? "null" : afterError) << ",\"after_snapshot_error\":" << snapshotCode
              << ",\"after_snapshot_message\":" << Quote(snapshotMessage) << ",\"factor_counts_error\":" << countsCode
              << ",\"factor_counts_before\":" << Array(countsBefore) << ",\"factor_counts_after\":" << Array(countsAfter)
              << ",\"previous_operator_observed_after_solve\":" << (test.fresh ? "null" : lastCandidateAfterSolve)
              << ",\"pattern_changed\":" << (patternChanged ? "true" : "false") << ",\"pattern_handler\":" << (patternWitness.empty() ? "null" : patternWitness)
              << ",\"completed_cases_before_failure\":" << records.size() << ",\"original_failure_preserved\":true}";
      const PetscErrorCode checkpointCode = checkpoints.Write(index + 1, test.name, "ensure-failed", failure.str());
      PetscCall(PetscPrintf(PETSC_COMM_WORLD, "RC_LIFECYCLE ensure_failed callback=%" PetscInt_FMT " case=%s original_error=%d checkpoint_error=%d message=%s\n", index + 1, test.name, (int)ensureCode, (int)checkpointCode, ensureMessage.c_str()));
      PetscFunctionReturn(ensureCode); // diagnostic evidence cannot turn failure into success
    }
    PetscCall(Snapshot(candidate, candidateMetadata, &after));
    PetscCall(checkpoints.Write(index + 1, test.name, "after-ensure", after));
    PetscCall(CheckEnsureReferences(candidate, candidateMetadata, refsBeforeEnsure, matrixReferencesBeforeEnsure, patternChanged));
    PetscCall(OriginalNumericAdd(wk, reference)); PetscCall(OriginalNumericAdd(wk, candidate));
    PetscCall(Snapshot(reference, referenceMetadata, &refMatrix)); PetscCall(Snapshot(candidate, candidateMetadata, &candMatrix));
    PetscCall(referenceSolver.Solve(reference, referenceMetadata, "reference", test, events, checkpoints, index + 1, &refSolve));
    PetscCall(candidateSolver.Solve(candidate, candidateMetadata, "candidate", test, events, checkpoints, index + 1, &candSolve));
    std::ostringstream record;
    record << "{\"name\":" << Quote(test.name) << ",\"variant\":" << test.variant << ",\"fresh\":" << (test.fresh ? "true" : "false")
           << ",\"pattern_changed\":" << (patternChanged ? "true" : "false") << ",\"pattern_handler\":" << patternWitness
           << ",\"tangents\":[" << test.tangent[0] << ',' << test.tangent[1] << "],\"candidate_before\":" << before
           << ",\"candidate_after_ensure\":" << after << ",\"reference\":{\"matrix\":" << refMatrix << ",\"solve\":" << refSolve
           << "},\"candidate\":{\"matrix\":" << candMatrix << ",\"solve\":" << candSolve << "}}";
    records.push_back(record.str());
    PetscCall(Snapshot(candidate, candidateMetadata, &lastCandidateAfterSolve));
    PetscCall(checkpoints.Write(index + 1, test.name, "case-completed", record.str()));
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "RC_LIFECYCLE case=%s completed=1\n", test.name));
  }
  std::string negative;
#if DDCONF_REGISTERED_PATTERN
  {
    Metadata unregisteredMetadata;
    Mat unregistered = nullptr;
    Stencil selfStencils[2]; PetscReal selfTangents[2] = {.5, 0.}; Outlet selfWk{2, selfStencils, selfTangents};
    PetscCall(unregisteredMetadata.Create(PETSC_COMM_SELF, 0, 0, N));
    PetscCall(Stencils(0, N, selfStencils));
    PetscCall(MakeMatrix(PETSC_COMM_SELF, N, unregisteredMetadata, "candidate", &unregistered));
    PetscCall(FillBase(unregistered, 0));
    PetscCall(Rejected(selfWk, unregistered, unregisteredMetadata, 99, "unregistered_state_collision", "RC_GRAPH_STATE_NOT_NEWER", &negative, checkpoints)); negatives.push_back(negative);
    PetscCall(MatDestroy(&unregistered));
  }
#endif
#if DDCONF_REGISTERED_PATTERN
  {
    const char *names[] = {"unknown_consumer_unset", "unknown_consumer_unassociated", "consumer_reuse_true", "consumer_factor_inplace", "consumer_multi_domain"};
    for (PetscInt test = 0; test < 5; ++test) {
      Metadata selfMetadata, otherMetadata;
      Mat fresh = nullptr, unrelated = nullptr; PC unsupported = nullptr;
      IS split[2] = {nullptr, nullptr};
      Stencil selfStencils[2]; PetscReal selfTangents[2] = {.5, 0.}; Outlet selfWk{2, selfStencils, selfTangents};
      PetscCall(selfMetadata.Create(PETSC_COMM_SELF, 0, 0, N)); PetscCall(Stencils(0, N, selfStencils));
      PetscCall(MakeMatrix(PETSC_COMM_SELF, N, selfMetadata, "candidate", &fresh)); PetscCall(FillBase(fresh, 0));
      PetscCall(PCCreate(PETSC_COMM_SELF, &unsupported));
      if (test < 2) PetscCall(PCSetType(unsupported, PCSHELL));
      else if (test < 4) PetscCall(PCSetType(unsupported, PCILU));
      else PetscCall(PCSetType(unsupported, PCASM));
      if (test == 1) {
        PetscCall(otherMetadata.Create(PETSC_COMM_SELF, 0, 0, N));
        PetscCall(MakeMatrix(PETSC_COMM_SELF, N, otherMetadata, "reference", &unrelated)); PetscCall(FillBase(unrelated, 0));
        PetscCall(PCSetOperators(unsupported, unrelated, unrelated));
      } else if (test >= 2) PetscCall(PCSetOperators(unsupported, fresh, fresh));
      if (test == 2) PetscCall(PCSetReusePreconditioner(unsupported, PETSC_TRUE));
      if (test == 3) PetscCall(PCFactorSetUseInPlace(unsupported, PETSC_TRUE));
      if (test == 4) {
        const PetscInt firstHalf[] = {0, 1, 2}, secondHalf[] = {3, 4, 5};
        PetscCall(ISCreateGeneral(PETSC_COMM_SELF, 3, firstHalf, PETSC_COPY_VALUES, &split[0]));
        PetscCall(ISCreateGeneral(PETSC_COMM_SELF, 3, secondHalf, PETSC_COPY_VALUES, &split[1]));
        PetscCall(PCASMSetType(unsupported, PC_ASM_RESTRICT)); PetscCall(PCASMSetOverlap(unsupported, 0));
        PetscCall(PCASMSetLocalSubdomains(unsupported, 2, split, split));
      }
      // No unsupported consumer is set up, factored, or applied merely to query it.
      PetscCall(Rejected(selfWk, fresh, selfMetadata, 90 + test, names[test], "RC_PATTERN_PC_UNSUPPORTED", &negative, checkpoints, unsupported, &events));
      negatives.push_back(negative);
      PetscCall(PCDestroy(&unsupported)); PetscCall(MatDestroy(&unrelated)); PetscCall(MatDestroy(&fresh));
      PetscCall(ISDestroy(&split[1])); PetscCall(ISDestroy(&split[0]));
    }
  }
  {
    Metadata selfMetadata; Mat fresh = nullptr; PC firstASM = nullptr, secondASM = nullptr;
    Stencil selfStencils[2]; PetscReal selfTangents[2] = {.5, 0.}; Outlet selfWk{2, selfStencils, selfTangents};
    PetscCall(selfMetadata.Create(PETSC_COMM_SELF, 0, 0, N)); PetscCall(Stencils(0, N, selfStencils));
    PetscCall(MakeMatrix(PETSC_COMM_SELF, N, selfMetadata, "candidate", &fresh)); PetscCall(FillBase(fresh, 0));
    PetscCall(PCCreate(PETSC_COMM_SELF, &firstASM)); PetscCall(PCSetType(firstASM, PCASM));
    PetscCall(PCCreate(PETSC_COMM_SELF, &secondASM)); PetscCall(PCSetType(secondASM, PCASM));
    // Both distinct ASMs are intentionally unset: the registry guard applies
    // before association and must not set up either merely to inspect it.
    PetscCall(Rejected(selfWk, fresh, selfMetadata, 95, "multiple_asm_unset", "RC_PATTERN_PC_MULTIPLE_ASM_UNSUPPORTED",
                       &negative, checkpoints, firstASM, &events, secondASM));
    negatives.push_back(negative);
    PetscCall(PCDestroy(&secondASM)); PetscCall(PCDestroy(&firstASM)); PetscCall(MatDestroy(&fresh));
  }
#endif
  PetscOptions privateOptions;
  PetscCall(PetscOptionsCreate(&privateOptions)); PetscCall(PetscObjectSetOptions((PetscObject)candidate, privateOptions));
  PetscCall(Rejected(wk, candidate, candidateMetadata, 100, "private_options", "private options", &negative, checkpoints)); negatives.push_back(negative);
  PetscCall(PetscObjectSetOptions((PetscObject)candidate, nullptr)); PetscCall(PetscOptionsDestroy(&privateOptions));
  PetscCall(PetscOptionsSetValue(nullptr, "-candidate_mat_unknown_rc_fixture", "true"));
  PetscCall(Rejected(wk, candidate, candidateMetadata, 101, "unknown_mat_option", "controlled CPU AIJ", &negative, checkpoints)); negatives.push_back(negative);
  PetscCall(PetscOptionsClearValue(nullptr, "-candidate_mat_unknown_rc_fixture"));
  PetscObject history;
  PetscCall(PetscObjectQuery((PetscObject)candidate, HistoryKey, &history));
  PetscCheck(history, PETSC_COMM_WORLD, PETSC_ERR_PLIB, "Successful Ensure did not publish its required typed history");
  PetscCall(PetscObjectReference(history));
  PetscContainer unknown; PetscCall(PetscContainerCreate(PETSC_COMM_SELF, &unknown));
  PetscCall(PetscObjectCompose((PetscObject)candidate, HistoryKey, (PetscObject)unknown));
  PetscCall(Rejected(wk, candidate, candidateMetadata, 102, "unknown_history_type", "RC_GRAPH_HISTORY_INVALID", &negative, checkpoints)); negatives.push_back(negative);
  PetscCall(PetscObjectCompose((PetscObject)candidate, HistoryKey, history)); PetscCall(PetscContainerDestroy(&unknown));
  PetscInt invalid[13] = {2}; IS malformed;
  PetscCall(ISCreateGeneral(PETSC_COMM_SELF, 13, invalid, PETSC_COPY_VALUES, &malformed));
  PetscCall(PetscObjectCompose((PetscObject)candidate, HistoryKey, (PetscObject)malformed));
  PetscCall(Rejected(wk, candidate, candidateMetadata, 103, "invalid_history_schema", "RC_GRAPH_HISTORY_INVALID", &negative, checkpoints)); negatives.push_back(negative);
  PetscCall(PetscObjectCompose((PetscObject)candidate, HistoryKey, history)); PetscCall(ISDestroy(&malformed)); PetscCall(PetscObjectDereference(history));
  /* Same handle, real deletion, same final nnz but a different prospective
     outlet graph. A residual alone would not prove a symbolic PC refresh. */
  PetscCall(FillBase(reference, 2)); PetscCall(FillBase(candidate, 2));
  PetscCall(MatEliminateZeros(reference, PETSC_TRUE)); PetscCall(MatEliminateZeros(candidate, PETSC_TRUE));
  /* The pinned MPIAIJ eliminatezeros method edits its SeqAIJ components.
     Assemble the parent explicitly so its public nonzero state represents
     those real changes before testing the external-pattern refusal. */
  PetscCall(MatAssemblyBegin(reference, MAT_FINAL_ASSEMBLY)); PetscCall(MatAssemblyEnd(reference, MAT_FINAL_ASSEMBLY));
  PetscCall(MatAssemblyBegin(candidate, MAT_FINAL_ASSEMBLY)); PetscCall(MatAssemblyEnd(candidate, MAT_FINAL_ASSEMBLY));
  tangents[0] = 0.; tangents[1] = .125;
  PetscCall(Rejected(wk, candidate, candidateMetadata, 104, "external_graph_removal", "RC_GRAPH_EXTERNAL_PATTERN_CHANGE", &negative, checkpoints)); negatives.push_back(negative);
  const Case removal{"reference_changed_equal_cardinality_graph", {0., .125}, 2, false};
  PetscCall(OriginalNumericAdd(wk, reference));
  std::string refMatrix, refSolve;
  PetscCall(Snapshot(reference, referenceMetadata, &refMatrix));
  PetscCall(referenceSolver.Solve(reference, referenceMetadata, "reference", removal, events, checkpoints, 8, &refSolve));
  std::string beforeCandidateDestroy, beforeReferenceDestroy;
  PetscCall(Snapshot(candidate, candidateMetadata, &beforeCandidateDestroy));
  PetscCall(Snapshot(reference, referenceMetadata, &beforeReferenceDestroy));
  PetscCall(checkpoints.Write(9, "final_cleanup", "before-final-destroy",
    "{\"candidate\":" + beforeCandidateDestroy + ",\"reference\":" + beforeReferenceDestroy + '}'));
  PetscCall(MatDestroy(&candidate)); PetscCall(MatDestroy(&reference));
  std::string afterMatReference, afterMatCandidate;
  PetscCall(referenceMetadata.Refs(&afterMatReference)); PetscCall(candidateMetadata.Refs(&afterMatCandidate));
  PetscCall(checkpoints.Write(9, "final_cleanup", "after-mat-destroy",
    "{\"candidate_refs\":" + afterMatCandidate + ",\"reference_refs\":" + afterMatReference + '}'));
  PetscCall(KSPDestroy(&candidateSolver.ksp)); PetscCall(KSPDestroy(&referenceSolver.ksp));
  std::string finalReference, finalCandidate;
  PetscCall(referenceMetadata.Refs(&finalReference)); PetscCall(candidateMetadata.Refs(&finalCandidate));
  PetscCall(checkpoints.Write(9, "final_cleanup", "after-mat-ksp-destroy",
    "{\"candidate_refs\":" + finalCandidate + ",\"reference_refs\":" + finalReference +
    ",\"candidate_creation_baseline\":" + candidateBaseline + ",\"reference_creation_baseline\":" + referenceBaseline + '}'));
  PetscCheck(finalReference == referenceBaseline && finalCandidate == candidateBaseline, PETSC_COMM_WORLD, PETSC_ERR_PLIB, "Metadata references did not return to creation baseline after Mat/KSP cleanup");
  PetscCall(PetscLogStagePop());
  std::ostringstream out;
  out << "{\"schema_version\":1,\"kind\":\"rc_graph_lifecycle_rank\",\"passed\":true,\"scope\":\"generic-graph-and-pc-lifecycle-diagnostic\",\"rank\":" << rank
      << ",\"ranks\":" << ranks << ",\"global_size\":" << N << ",\"first\":" << first << ",\"last\":" << last
      << ",\"reference_extraction_policy\":" << Quote(ReferenceSingleIS ? MatchedReferencePolicy : "legacy-unhinted-reference")
      << ",\"reference_baseline_refs\":" << referenceBaseline << ",\"candidate_baseline_refs\":" << candidateBaseline
      << ",\"reference_final_refs\":" << finalReference << ",\"candidate_final_refs\":" << finalCandidate << ",\"cases\":[";
  for (size_t i = 0; i < records.size(); ++i) { if (i) out << ','; out << records[i]; }
  out << "],\"negatives\":[";
  for (size_t i = 0; i < negatives.size(); ++i) { if (i) out << ','; out << negatives[i]; }
  out << "],\"reference_real_graph_change\":{\"matrix\":" << refMatrix << ",\"solve\":" << refSolve
      << "},\"candidate_real_graph_change_policy\":\"strict-reject-before-mutation\",\"performance_qualified\":false}\n";
  std::ostringstream path; path << directory << "/rank-" << std::setw(6) << std::setfill('0') << rank << ".json";
  PetscCall(ExclusiveWrite(path.str(), out.str()));
  PetscFunctionReturn(PETSC_SUCCESS);
}
} // namespace

int main(int argc, char **argv)
{
  PetscCall(PetscInitialize(&argc, &argv, nullptr, "Bounded RC graph and persistent PC lifecycle diagnostic\n"));
  PetscCall(PetscLogDefaultBegin());
  const PetscErrorCode code = Run();
  if (code) { (void)PetscFinalize(); return (int)code; }
  PetscCall(PetscFinalize());
  return 0;
}
