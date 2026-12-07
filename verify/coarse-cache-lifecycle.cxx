/* Cache-API-only qualifier. Include the exact reviewed implementation so the
   synthetic cl_t can be inspected without adding production test hooks. This
   does not call CoarseMeshPCCreate or establish a geometric/PDE claim. */
#ifndef NS_EXO_COARSE_CACHE_SOURCE
#define NS_EXO_COARSE_CACHE_SOURCE "../src/fem/centerline_pc.cxx"
#endif
#include NS_EXO_COARSE_CACHE_SOURCE
#include "wk_rc_graph_preallocation.hxx"
#include <petsclog.h>
#include <cerrno>
#include <fcntl.h>
#include <fstream>
#include <iomanip>
#include <sstream>
#include <string>
#include <unistd.h>

#if defined(PETSC_USE_COMPLEX)
#error This bounded fixture is qualified only for real PETSc.
#endif

namespace cache_qual {
constexpr PetscInt N = 6, C = 3;
using Fine = std::array<PetscReal, N * N>;
const PetscReal Interpolation[N * C] = {1.,0.,0., .5,.5,0., 0.,1.,0., 0.,.5,.5, 0.,0.,1., 0.,0.,1.};
const PetscInt Support[2][2] = {{0,5},{1,4}};
const PetscReal Weights[2][2] = {{1.,.75},{.5,1.}};
const PetscReal Tangent[2] = {.4,.2};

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

template <typename Range> std::string Array(const Range &values)
{
  std::ostringstream out;
  out << std::setprecision(17) << '[';
  bool first = true;
  for (auto value : values) { if (!first) out << ','; out << value; first = false; }
  return out.str() + ']';
}

PetscErrorCode Write(const std::string &path, const std::string &value)
{
  PetscFunctionBegin;
  const int fd = open(path.c_str(), O_CREAT | O_EXCL | O_WRONLY, 0600);
  PetscCheck(fd >= 0, PETSC_COMM_SELF, PETSC_ERR_FILE_OPEN, "Fresh qualifier output required: %s: %s", path.c_str(), std::strerror(errno));
  size_t done = 0;
  while (done < value.size()) {
    const ssize_t count = write(fd, value.data() + done, value.size() - done);
    if (count < 0 && errno == EINTR) continue;
    if (count <= 0) { (void)close(fd); SETERRQ(PETSC_COMM_SELF, PETSC_ERR_FILE_WRITE, "Cannot write qualifier result"); }
    done += (size_t)count;
  }
  PetscCheck(close(fd) == 0, PETSC_COMM_SELF, PETSC_ERR_FILE_WRITE, "Cannot close qualifier result");
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode Checkpoint(const char *directory,const char *name,PetscMPIInt rank,PetscMPIInt ranks,const char *phase,const std::string &payload)
{
  std::ostringstream path,out;PetscFunctionBegin;
  path<<directory<<"/rank-"<<std::setw(6)<<std::setfill('0')<<rank<<'-'<<name<<'-'<<phase<<".json";
  out<<"{\"schema_version\":1,\"kind\":\"ns_exo_coarse_cache_lifecycle_checkpoint\",\"scope\":\"partial_cache_observation_not_admission\",\"rank\":"<<rank<<",\"ranks\":"<<ranks<<",\"case\":"<<Quote(name)<<",\"phase\":"<<Quote(phase)<<",\"payload\":"<<payload<<"}\n";
  PetscCall(Write(path.str(),out.str()));PetscFunctionReturn(PETSC_SUCCESS);
}

/* An external metadata owner, not a Mat-composed PC owner or a six-DOF FEM.
   The bounded line DM is the same type of metadata fixture as the successful
   independent generic lifecycle test. Local rows here can be odd, so bs=1. */
struct FineMetadata {
  DM dm=nullptr;
  ISLocalToGlobalMapping row=nullptr,column=nullptr;
  MatNullSpace nullspace=nullptr,transpose=nullptr,near=nullptr;
  std::array<PetscInt,6> baseline={};
  std::array<PetscObjectId,6> creationIds={};
  FineMetadata()=default;
  FineMetadata(const FineMetadata&)=delete;
  FineMetadata& operator=(const FineMetadata&)=delete;
  ~FineMetadata(){(void)MatNullSpaceDestroy(&near);(void)MatNullSpaceDestroy(&transpose);(void)MatNullSpaceDestroy(&nullspace);(void)ISLocalToGlobalMappingDestroy(&column);(void)ISLocalToGlobalMappingDestroy(&row);(void)DMDestroy(&dm);}
  std::array<PetscObject,6> Objects() const {return {(PetscObject)dm,(PetscObject)row,(PetscObject)column,(PetscObject)nullspace,(PetscObject)transpose,(PetscObject)near};}
  PetscErrorCode Refs(std::array<PetscInt,6> *refs) const {
    const auto objects=Objects();PetscFunctionBegin;
    for(PetscInt i=0;i<6;++i){PetscCheck(objects[i],PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Complete external metadata owner required");PetscCall(PetscObjectGetReference(objects[i],&(*refs)[i]));}
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  PetscErrorCode CreateAndAttach(Mat matrix,const char *name) {
    PetscInt first,last,m,n;PetscMPIInt rank;const PetscInt cell[2]={0,1};const PetscReal xyz[2]={0.,1.};std::vector<PetscInt> rows,columns,blocks;
    PetscFunctionBegin;
    PetscCheck(!dm&&!row&&!column&&!nullspace&&!transpose&&!near,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Metadata owner cannot be reused");
    PetscCallMPI(MPI_Comm_rank(PETSC_COMM_WORLD,&rank));PetscCall(MatGetOwnershipRange(matrix,&first,&last));PetscCall(MatGetLocalSize(matrix,&m,&n));
    PetscCheck(m==n&&m==last-first,PETSC_COMM_WORLD,PETSC_ERR_ARG_SIZ,"Tiny square local row/column layout required");
    PetscCall(DMPlexCreateFromCellListPetsc(PETSC_COMM_WORLD,1,rank?0:1,rank?0:2,2,PETSC_FALSE,cell,1,xyz,&dm));
    for(PetscInt i=first;i<last;++i){rows.push_back(i);blocks.push_back(1);}for(PetscInt i=0;i<N;++i)columns.push_back(i);
    PetscCall(ISLocalToGlobalMappingCreate(PETSC_COMM_WORLD,1,m,rows.data(),PETSC_COPY_VALUES,&row));
    PetscCall(ISLocalToGlobalMappingCreate(PETSC_COMM_WORLD,1,N,columns.data(),PETSC_COPY_VALUES,&column));
    PetscCall(MatNullSpaceCreate(PETSC_COMM_WORLD,PETSC_FALSE,0,nullptr,&nullspace));
    PetscCall(MatNullSpaceCreate(PETSC_COMM_WORLD,PETSC_FALSE,0,nullptr,&transpose));
    // A constant near-space hint is not the kernel of this nonsingular SPD J.
    PetscCall(MatNullSpaceCreate(PETSC_COMM_WORLD,PETSC_TRUE,0,nullptr,&near));
    const auto objects=Objects();for(PetscInt i=0;i<6;++i)PetscCall(PetscObjectGetId(objects[i],&creationIds[i]));PetscCall(Refs(&baseline));
    PetscCall(MatSetDM(matrix,dm));PetscCall(MatSetLocalToGlobalMapping(matrix,row,column));
    PetscCall(MatSetNullSpace(matrix,nullspace));PetscCall(MatSetTransposeNullSpace(matrix,transpose));PetscCall(MatSetNearNullSpace(matrix,near));
    PetscCall(MatSetBlockSizes(matrix,1,1));PetscCall(MatSetVariableBlockSizes(matrix,m,blocks.data()));PetscCall(MatSetVecType(matrix,VECSTANDARD));
    PetscCall(PetscObjectSetName((PetscObject)matrix,name));const std::string prefix=std::string(name)+"_";PetscCall(PetscObjectSetOptionsPrefix((PetscObject)matrix,prefix.c_str()));
    PetscCall(MatSetOption(matrix,MAT_IGNORE_ZERO_ENTRIES,PETSC_FALSE));PetscCall(MatSetOption(matrix,MAT_ROW_ORIENTED,PETSC_TRUE));PetscCall(MatSetOption(matrix,MAT_KEEP_NONZERO_PATTERN,PETSC_FALSE));
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  PetscErrorCode Finish(std::string *json) {
    std::array<PetscInt,6> refs;PetscFunctionBegin;PetscCall(Refs(&refs));
    PetscCheck(refs==baseline,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"KSP/cl/fine destruction did not restore every external metadata owner reference baseline");
    PetscCall(MatNullSpaceDestroy(&near));PetscCall(MatNullSpaceDestroy(&transpose));PetscCall(MatNullSpaceDestroy(&nullspace));PetscCall(ISLocalToGlobalMappingDestroy(&column));PetscCall(ISLocalToGlobalMappingDestroy(&row));PetscCall(DMDestroy(&dm));
    const PetscBool empty=(PetscBool)(!dm&&!row&&!column&&!nullspace&&!transpose&&!near);PetscCheck(empty,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"External owner handles were not destroyed");
    *json="{\"creation_ids\":"+Array(creationIds)+",\"creation_baseline_refs\":"+Array(baseline)+",\"after_matrix_destroy_refs\":"+Array(refs)+",\"all_owner_handles_destroyed\":true}";
    PetscFunctionReturn(PETSC_SUCCESS);
  }
};

PetscErrorCode MetadataSnapshot(Mat matrix,std::string *json)
{
  DM dm;ISLocalToGlobalMapping row,column;MatNullSpace spaces[3];PetscOptions options;VecType vecType;MatType type;const char *name,*prefix;PetscBool plex,assembled,eternal,noOffProc,noOffProcZeroRows;
  PetscInt M,Ncol,m,n,first,last,cf,cl,bsr,bsc,vcount;const PetscInt *vbs;std::vector<PetscInt> blocks,indices[2];PetscInt mapbs[2],mapSize[2];std::array<PetscObjectId,6> ids;std::array<PetscInt,6> refs;std::array<PetscInt,3> constants,nvectors;PetscObject history=nullptr;PetscObjectId matrixId;PetscObjectState nz;int comparison;
  PetscFunctionBegin;
  PetscCall(MatGetType(matrix,&type));PetscCall(MatAssembled(matrix,&assembled));PetscCall(MatGetDM(matrix,&dm));
  PetscCheck(dm,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Fixture MatDM must exist before any cold/Ensure path");PetscCall(PetscObjectTypeCompare((PetscObject)dm,DMPLEX,&plex));
  PetscCallMPI(MPI_Comm_compare(PetscObjectComm((PetscObject)matrix),PetscObjectComm((PetscObject)dm),&comparison));
  PetscCall(MatGetSize(matrix,&M,&Ncol));PetscCall(MatGetLocalSize(matrix,&m,&n));PetscCall(MatGetOwnershipRange(matrix,&first,&last));PetscCall(MatGetOwnershipRangeColumn(matrix,&cf,&cl));PetscCall(MatGetBlockSizes(matrix,&bsr,&bsc));PetscCall(MatGetVariableBlockSizes(matrix,&vcount,&vbs));if(vcount)blocks.assign(vbs,vbs+vcount);
  PetscCall(MatGetLocalToGlobalMapping(matrix,&row,&column));PetscCall(MatGetNullSpace(matrix,&spaces[0]));PetscCall(MatGetTransposeNullSpace(matrix,&spaces[1]));PetscCall(MatGetNearNullSpace(matrix,&spaces[2]));
  PetscCall(MatGetVecType(matrix,&vecType));PetscCall(PetscObjectGetName((PetscObject)matrix,&name));PetscCall(PetscObjectGetOptionsPrefix((PetscObject)matrix,&prefix));PetscCall(PetscObjectGetOptions((PetscObject)matrix,&options));
  PetscCall(MatGetOption(matrix,MAT_SYMMETRY_ETERNAL,&eternal));PetscCall(MatGetOption(matrix,MAT_NO_OFF_PROC_ENTRIES,&noOffProc));PetscCall(MatGetOption(matrix,MAT_NO_OFF_PROC_ZERO_ROWS,&noOffProcZeroRows));
  PetscCheck(assembled&&plex&&(comparison==MPI_IDENT||comparison==MPI_CONGRUENT)&&M==N&&Ncol==N&&m==n&&first==cf&&last==cl&&bsr==1&&bsc==1&&vcount==m&&std::all_of(blocks.begin(),blocks.end(),[](PetscInt v){return v==1;})&&row&&column&&row!=column&&spaces[0]&&spaces[1]&&spaces[2]&&vecType&&std::string(vecType)==VECSTANDARD&&!options&&!eternal&&!noOffProc&&!noOffProcZeroRows,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Complete reviewed synthetic metadata factory contract required");
  PetscCheck(std::string(type)==MATSEQAIJ||std::string(type)==MATMPIAIJ,PETSC_COMM_WORLD,PETSC_ERR_SUP,"Only exact real CPU AIJ fixture types are supported");
  const PetscObject objects[6]={(PetscObject)dm,(PetscObject)row,(PetscObject)column,(PetscObject)spaces[0],(PetscObject)spaces[1],(PetscObject)spaces[2]};
  for(PetscInt i=0;i<6;++i){PetscCall(PetscObjectGetId(objects[i],&ids[i]));PetscCall(PetscObjectGetReference(objects[i],&refs[i]));}
  const ISLocalToGlobalMapping maps[2]={row,column};
  for(PetscInt i=0;i<2;++i){const PetscInt *data;PetscCall(ISLocalToGlobalMappingGetBlockSize(maps[i],&mapbs[i]));PetscCall(ISLocalToGlobalMappingGetSize(maps[i],&mapSize[i]));PetscCall(ISLocalToGlobalMappingGetIndices(maps[i],&data));if(mapSize[i])indices[i].assign(data,data+mapSize[i]);PetscCall(ISLocalToGlobalMappingRestoreIndices(maps[i],&data));}
  std::vector<PetscInt> expectedRows,expectedColumns;for(PetscInt i=first;i<last;++i)expectedRows.push_back(i);for(PetscInt i=0;i<N;++i)expectedColumns.push_back(i);
  PetscCheck(mapbs[0]==1&&mapbs[1]==1&&indices[0]==expectedRows&&indices[1]==expectedColumns,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Actual bs1 distinct owned-row/full-column mappings differ");
  for(PetscInt i=0;i<3;++i){PetscBool constant;const Vec *vectors;PetscCall(MatNullSpaceGetVecs(spaces[i],&constant,&nvectors[i],&vectors));constants[i]=constant;}
  PetscCheck((constants==std::array<PetscInt,3>{0,0,1}&&nvectors==std::array<PetscInt,3>{0,0,0}),PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"True/transpose kernel must be empty; constant is near-space metadata only");
  PetscCall(wk_rc_graph::RejectSpecialMatrixOptions(matrix));
  PetscCall(PetscObjectGetId((PetscObject)matrix,&matrixId));PetscCall(MatGetNonzeroState(matrix,&nz));PetscCall(PetscObjectQuery((PetscObject)matrix,wk_rc_graph::historyKey,&history));
  std::string h="null";
  if(history){PetscClassId cls;PetscBool general;PetscInt size,global;const PetscInt *data;std::array<PetscInt,13> words;PetscCall(PetscObjectGetClassId(history,&cls));PetscCheck(cls==IS_CLASSID,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Typed history IS required");PetscCall(PetscObjectTypeCompare(history,ISGENERAL,&general));PetscCall(ISGetLocalSize((IS)history,&size));PetscCall(ISGetSize((IS)history,&global));PetscCheck(general&&size==13&&global==13,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"History must be bounded SELF GENERAL13");PetscCall(ISGetIndices((IS)history,&data));std::copy(data,data+13,words.begin());PetscCall(ISRestoreIndices((IS)history,&data));h=Array(words);}
  std::ostringstream o;o<<"{\"scope\":\"bounded_line_DMPlex_metadata_not_six_DOF_FEM\",\"matrix_object_id\":"<<matrixId<<",\"nonzero_state\":"<<nz<<",\"mat_type\":"<<Quote(type)<<",\"global_size\":["<<M<<','<<Ncol<<"],\"local_size\":["<<m<<','<<n<<"],\"owned_rows\":["<<first<<','<<last<<"],\"owned_columns\":["<<cf<<','<<cl<<"],\"dm_type\":\"plex\",\"comm_congruent\":true,\"ids\":"<<Array(ids)<<",\"refs\":"<<Array(refs)<<",\"fixed_block_sizes\":["<<bsr<<','<<bsc<<"],\"variable_blocks\":"<<Array(blocks)<<",\"row_indices\":"<<Array(indices[0])<<",\"column_indices\":"<<Array(indices[1])<<",\"mapping_block_sizes\":["<<mapbs[0]<<','<<mapbs[1]<<"],\"nullspace_constants\":"<<Array(constants)<<",\"nullspace_vector_counts\":"<<Array(nvectors)<<",\"vec_type\":"<<Quote(vecType)<<",\"name\":"<<Quote(name)<<",\"prefix\":"<<Quote(prefix?prefix:"")<<",\"private_options\":false,\"symmetry_eternal\":false,\"no_off_proc_entries\":false,\"no_off_proc_zero_rows\":false,\"history_words\":"<<h<<'}';*json=o.str();
  PetscFunctionReturn(PETSC_SUCCESS);
}

struct Snapshot {
  std::vector<PetscReal> values;
  std::vector<PetscInt> present;
  PetscObjectId objectId=0;PetscObjectState state=0,nonzeroState=0;PetscInt references=0;
  PetscErrorCode Read(Mat matrix)
  {
    PetscInt m, n, begin, end;
    PetscFunctionBegin;
    PetscCall(MatGetSize(matrix, &m, &n));
    PetscCheck(m <= N && n <= N, PETSC_COMM_WORLD, PETSC_ERR_ARG_SIZ, "Only tiny matrices are allowed");
    values.assign(m * n, 0.); present.assign(m * n, 0);
    PetscCall(MatGetOwnershipRange(matrix, &begin, &end));
    for (PetscInt row = begin; row < end; ++row) {
      PetscInt count; const PetscInt *columns; const PetscScalar *data;
      PetscCall(MatGetRow(matrix, row, &count, &columns, &data));
      for (PetscInt k = 0; k < count; ++k) { values[row * n + columns[k]] = PetscRealPart(data[k]); present[row * n + columns[k]] = 1; }
      PetscCall(MatRestoreRow(matrix, row, &count, &columns, &data));
    }
    PetscCallMPI(MPI_Allreduce(MPI_IN_PLACE, values.data(), m * n, MPIU_REAL, MPI_SUM, PETSC_COMM_WORLD));
    PetscCallMPI(MPI_Allreduce(MPI_IN_PLACE, present.data(), m * n, MPIU_INT, MPI_SUM, PETSC_COMM_WORLD));
    for (auto count : present) PetscCheck(count == 0 || count == 1, PETSC_COMM_WORLD, PETSC_ERR_PLIB, "Owned-row coverage is not unique");
    PetscCall(PetscObjectGetId((PetscObject)matrix,&objectId));PetscCall(PetscObjectStateGet((PetscObject)matrix,&state));
    PetscCall(MatGetNonzeroState(matrix,&nonzeroState));PetscCall(PetscObjectGetReference((PetscObject)matrix,&references));
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  std::string Json() const { std::ostringstream o;o<<"{\"values\":"<<Array(values)<<",\"stored\":"<<Array(present)<<",\"object_id\":"<<objectId<<",\"state\":"<<state<<",\"nonzero_state\":"<<nonzeroState<<",\"references\":"<<references<<'}';return o.str(); }
  bool operator==(const Snapshot &other) const { return values == other.values && present == other.present && objectId==other.objectId && state==other.state && nonzeroState==other.nonzeroState && references==other.references; }
};

Fine Closed(PetscBool numeric,PetscInt variant=0)
{
  Fine matrix = {};
  for (PetscInt i = 0; i < N; ++i) {
    matrix[i * N + i] = 4. + .25 * i + .125 * variant;
    if (i) matrix[i * N + i - 1] = -.125;
    if (i + 1 < N) matrix[i * N + i + 1] = -.125;
  }
  if (numeric) for (PetscInt k = 0; k < 2; ++k) for (PetscInt i = 0; i < 2; ++i) for (PetscInt j = 0; j < 2; ++j)
    matrix[Support[k][i] * N + Support[k][j]] += Tangent[k] * Weights[k][i] * Weights[k][j];
  return matrix;
}

PetscErrorCode FillSameGraph(Mat matrix,PetscBool numeric,PetscInt variant)
{
  const Fine values=Closed(numeric,variant);PetscInt begin,end;PetscFunctionBegin;
  PetscCall(MatZeroEntries(matrix));PetscCall(MatGetOwnershipRange(matrix,&begin,&end));
  for(PetscInt row=begin;row<end;++row)for(PetscInt col=0;col<N;++col)if(values[row*N+col]!=0.)PetscCall(MatSetValue(matrix,row,col,values[row*N+col],INSERT_VALUES));
  PetscCall(MatAssemblyBegin(matrix,MAT_FINAL_ASSEMBLY));PetscCall(MatAssemblyEnd(matrix,MAT_FINAL_ASSEMBLY));PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CreateFine(Mat *matrix,FineMetadata *metadata,const char *name)
{
  const Fine values = Closed(PETSC_FALSE);
  PetscInt begin, end;
  PetscFunctionBegin;
  PetscCall(MatCreateAIJ(PETSC_COMM_WORLD, PETSC_DECIDE, PETSC_DECIDE, N, N, 3, nullptr, 3, nullptr, matrix));
  PetscCall(MatSetOption(*matrix, MAT_NEW_NONZERO_ALLOCATION_ERR, PETSC_FALSE));
  PetscCall(metadata->CreateAndAttach(*matrix,name));
  PetscCall(MatGetOwnershipRange(*matrix, &begin, &end));
  for (PetscInt row = begin; row < end; ++row) for (PetscInt col = PetscMax(0,row-1); col <= PetscMin(N-1,row+1); ++col)
    PetscCall(MatSetValue(*matrix, row, col, values[row * N + col], INSERT_VALUES));
  PetscCall(MatAssemblyBegin(*matrix, MAT_FINAL_ASSEMBLY)); PetscCall(MatAssemblyEnd(*matrix, MAT_FINAL_ASSEMBLY));
  std::string observed;PetscCall(MetadataSnapshot(*matrix,&observed));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CreateE(Mat *matrix)
{
  PetscInt begin, end;
  PetscFunctionBegin;
  PetscCall(MatCreateAIJ(PETSC_COMM_WORLD, PETSC_DECIDE, PETSC_DECIDE, N, C, 3, nullptr, 3, nullptr, matrix));
  PetscCall(MatGetOwnershipRange(*matrix, &begin, &end));
  for (PetscInt row = begin; row < end; ++row) for (PetscInt col = 0; col < C; ++col)
    if (Interpolation[row * C + col] != 0.) PetscCall(MatSetValue(*matrix, row, col, Interpolation[row * C + col], INSERT_VALUES));
  PetscCall(MatAssemblyBegin(*matrix, MAT_FINAL_ASSEMBLY)); PetscCall(MatAssemblyEnd(*matrix, MAT_FINAL_ASSEMBLY));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode ConfigureASM(PC pc, Mat fine, const char *prefix)
{
  IS outer, inner;
  PetscInt begin, end;
  PetscFunctionBegin;
  PetscCall(PCSetType(pc, PCASM)); PetscCall(PCASMSetType(pc, PC_ASM_RESTRICT));
  PetscCall(PCASMSetOverlap(pc,0)); PetscCall(PCASMSetDMSubdomains(pc,PETSC_FALSE));
  PetscCall(PCSetOptionsPrefix(pc, prefix));
  PetscCall(MatGetOwnershipRange(fine, &begin, &end));
  PetscCall(ISCreateStride(PETSC_COMM_SELF, N, 0, 1, &outer));
  PetscCall(ISCreateStride(PETSC_COMM_SELF, end - begin, begin, 1, &inner));
  PetscCall(PCASMSetLocalSubdomains(pc, 1, &outer, &inner));
  PetscCall(ISDestroy(&outer)); PetscCall(ISDestroy(&inner));
  const std::string base = std::string("-") + prefix + "sub_";
  PetscCall(PetscOptionsSetValue(nullptr, (base + "ksp_type").c_str(), "preonly"));
  PetscCall(PetscOptionsSetValue(nullptr, (base + "pc_type").c_str(), "ilu"));
  PetscCall(PetscOptionsSetValue(nullptr, (base + "pc_factor_levels").c_str(), "1"));
  PetscCall(PetscOptionsSetValue(nullptr, (base + "pc_factor_mat_solver_type").c_str(), "petsc"));
  PetscCall(PCSetFromOptions(pc));
  PetscFunctionReturn(PETSC_SUCCESS);
}

struct Events {
  // These are this rank's current-stage aggregates, not an MPI event sum.
  PetscLogStage stage,calibrationStage;
  PetscLogEvent lu, ilu, numeric;
  PetscErrorCode Init()
  {
    PetscFunctionBegin;
    // This observer runs before the first MatCreate in any case. Matrix log
    // events are otherwise registered lazily, so initialize the public package
    // explicitly while retaining the hard requirement for all actual events.
    PetscCall(MatInitializePackage());
    PetscCall(PetscLogStageRegister("Tiny product ownership calibration", &calibrationStage));
    PetscCall(PetscLogStageRegister("Tiny project coarse cache", &stage)); PetscCall(PetscLogStagePush(stage));
    PetscCall(PetscLogEventGetId("MatLUFactorSym", &lu)); PetscCall(PetscLogEventGetId("MatILUFactorSym", &ilu)); PetscCall(PetscLogEventGetId("MatLUFactorNum", &numeric));
    PetscCheck(lu >= 0 && ilu >= 0 && numeric >= 0, PETSC_COMM_WORLD, PETSC_ERR_SUP, "Actual factor events are required, not inferred");
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  PetscErrorCode Read(std::array<PetscInt,3> *counts) const
  {
    const PetscLogEvent events[3] = {lu, ilu, numeric};
    PetscFunctionBegin;
    for (PetscInt i = 0; i < 3; ++i) { PetscEventPerfInfo info; PetscCall(PetscLogEventGetPerfInfo(stage, events[i], &info)); (*counts)[i] = info.count; }
    PetscFunctionReturn(PETSC_SUCCESS);
  }
};

PetscErrorCode Id(PetscObject object, PetscObjectId *id)
{
  PetscFunctionBegin;
  *id = 0; if (object) PetscCall(PetscObjectGetId(object, id));
  PetscFunctionReturn(PETSC_SUCCESS);
}

enum class CoarseGetterPhase { MaterializedAfterSolve, OperatorsUnset };
struct Ids {
  std::array<PetscObjectId,6> ids = {}; // product, KSP, rhs, solution, factor ID, public factor state
  PetscBool hasA=PETSC_FALSE,hasP=PETSC_FALSE,factorObserved=PETSC_FALSE;
  PCFailedReason failedReason=PC_NOERROR;
  PetscErrorCode Read(CenterlinePC *cl,CoarseGetterPhase phase=CoarseGetterPhase::MaterializedAfterSolve)
  {
    PC pc;
    PetscFunctionBegin;
    ids={};factorObserved=PETSC_FALSE;
    PetscCheck(cl&&cl->ksp&&cl->ycl&&cl->zcl,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"An existing coarse KSP/vector owner set is required for observation");
    PetscCall(Id((PetscObject)cl->A, &ids[0])); PetscCall(Id((PetscObject)cl->ksp, &ids[1]));
    PetscCall(Id((PetscObject)cl->ycl, &ids[2])); PetscCall(Id((PetscObject)cl->zcl, &ids[3]));
    // The PC already exists at every callsite: either an actual completed
    // Solve/SetUp, or the explicitly owned independent unset-PC preflight.
    // PCGetOperatorsSet does not manufacture missing matrix operands.
    PetscCall(KSPGetPC(cl->ksp,&pc));PetscCall(PCGetOperatorsSet(pc,&hasA,&hasP));PetscCall(PCGetFailedReason(pc,&failedReason));
    PetscCheck(hasA==hasP,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Partial coarse operator binding is unsupported");
    if(phase==CoarseGetterPhase::OperatorsUnset){
      PetscCheck(cl->galerkin&&!cl->A&&!hasA&&!hasP,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Unset observation requires the explicit pending coarse state");
      // PCFactorGetMatrix itself calls PCFactorSetUpMatSolverType and can
      // create a factor. It is illegal after NULL-reset; do not call it here.
      PetscFunctionReturn(PETSC_SUCCESS);
    }
    PetscCheck(cl->A&&hasA&&hasP,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Materialized factor observations require completed actual Solve/SetUp and bound operators");
    Mat a,p,factor;PetscObjectState state;PetscCall(PCGetOperators(pc,&a,&p));PetscCheck(a==cl->A&&p==cl->A,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Observed coarse operators differ from the actual product");
    // All materialized callsites are after the real original Solve/SetUp.
    // Their event/state/true-residual records independently witness that work.
    PetscCall(PCFactorGetMatrix(pc,&factor));PetscCheck(factor,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Actual materialized coarse factor is absent");
    PetscCall(Id((PetscObject)factor,&ids[4]));PetscCall(PetscObjectStateGet((PetscObject)factor,&state));ids[5]=state;factorObserved=PETSC_TRUE;
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  std::string ValuesJson() const {
    std::ostringstream o;o<<'['<<ids[0]<<','<<ids[1]<<','<<ids[2]<<','<<ids[3]<<',';
    if(factorObserved)o<<ids[4]<<','<<ids[5];else o<<"null,null";return o.str()+']';
  }
  std::string StatusJson() const {
    std::ostringstream o;o<<"{\"factor_observed\":"<<(factorObserved?"true":"false")<<",\"factor_scope\":"<<Quote(factorObserved?"after_actual_solve_materialized":"operators_unset_unobserved")<<",\"operator_flags\":["<<(hasA?"true":"false")<<','<<(hasP?"true":"false")<<"],\"pc_failed_reason\":"<<(PetscInt)failedReason<<'}';return o.str();
  }
};

PetscErrorCode ObserverPreflight(const char *directory,PetscMPIInt rank,PetscMPIInt ranks,const Events &events)
{
  CenterlinePC isolated={};PC pc;Ids observed;std::array<PetscInt,3> eventsBefore,eventsAfter,refsBefore,refsAfter;
  PetscObjectId pcBefore,pcAfter;PetscBool hasA,hasP;std::ostringstream path,out;
  PetscFunctionBegin;
  PetscCall(events.Read(&eventsBefore));isolated.comm=PETSC_COMM_WORLD;isolated.rank=rank;isolated.ncl=C;isolated.galerkin=PETSC_TRUE;
  PetscCall(KSPCreate(PETSC_COMM_WORLD,&isolated.ksp));PetscCall(KSPSetType(isolated.ksp,KSPPREONLY));PetscCall(KSPGetPC(isolated.ksp,&pc));PetscCall(PCSetType(pc,PCLU));PetscCall(PCFactorSetMatSolverType(pc,MATSOLVERMUMPS));
  PetscCall(VecCreateMPI(PETSC_COMM_WORLD,PETSC_DECIDE,C,&isolated.ycl));PetscCall(VecDuplicate(isolated.ycl,&isolated.zcl));PetscCall(Id((PetscObject)pc,&pcBefore));
  const PetscObject objects[3]={(PetscObject)isolated.ksp,(PetscObject)isolated.ycl,(PetscObject)isolated.zcl};
  for(PetscInt i=0;i<3;++i)PetscCall(PetscObjectGetReference(objects[i],&refsBefore[i]));
  PetscCall(observed.Read(&isolated,CoarseGetterPhase::OperatorsUnset));
  PetscCall(KSPGetPC(isolated.ksp,&pc));PetscCall(Id((PetscObject)pc,&pcAfter));PetscCall(PCGetOperatorsSet(pc,&hasA,&hasP));
  for(PetscInt i=0;i<3;++i)PetscCall(PetscObjectGetReference(objects[i],&refsAfter[i]));
  PetscCall(events.Read(&eventsAfter));PetscCheck(pcBefore==pcAfter&&refsBefore==refsAfter&&eventsBefore==eventsAfter&&!hasA&&!hasP&&!observed.factorObserved,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Independent unset-getter preflight mutated owners/operators or performed factor work");
  PetscCall(KSPDestroy(&isolated.ksp));PetscCall(VecDestroy(&isolated.ycl));PetscCall(VecDestroy(&isolated.zcl));
  PetscCheck(!isolated.ksp&&!isolated.ycl&&!isolated.zcl&&!isolated.A,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Independent getter-preflight owner cleanup failed");
  path<<directory<<"/rank-"<<std::setw(6)<<std::setfill('0')<<rank<<"-observer-preflight.json";
  out<<"{\"schema_version\":1,\"kind\":\"ns_exo_coarse_cache_observer_preflight\",\"scope\":\"isolated_unset_coarse_getter_contract_only\",\"passed\":true,\"rank\":"<<rank<<",\"ranks\":"<<ranks<<",\"ids\":"<<observed.ValuesJson()<<",\"observer\":"<<observed.StatusJson()<<",\"pc_ids\":["<<pcBefore<<','<<pcAfter<<"],\"refs_before\":"<<Array(refsBefore)<<",\"refs_after\":"<<Array(refsAfter)<<",\"events_before\":"<<Array(eventsBefore)<<",\"events_after\":"<<Array(eventsAfter)<<",\"original_live_objects_used\":false,\"owner_handles_destroyed\":true}\n";
  PetscCall(Write(path.str(),out.str()));PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CoarseConfig(CenterlinePC *cl,std::string *json)
{
  PC pc;const char *type,*kspType,*prefix;MatSolverType solver;PetscBool reuse,inplace;PetscReal pivot;
  PetscFunctionBegin;
  PetscCall(KSPGetPC(cl->ksp,&pc));PetscCall(KSPGetType(cl->ksp,&kspType));PetscCall(PCGetType(pc,&type));PetscCall(KSPGetOptionsPrefix(cl->ksp,&prefix));
  PetscCall(PCFactorGetMatSolverType(pc,&solver));PetscCall(PCGetReusePreconditioner(pc,&reuse));PetscCall(PCFactorGetUseInPlace(pc,&inplace));PetscCall(PCFactorGetZeroPivot(pc,&pivot));
  std::ostringstream o;o<<std::setprecision(17)<<"{\"ksp_type\":"<<Quote(kspType?kspType:"")<<",\"pc_type\":"<<Quote(type?type:"")<<",\"prefix\":"<<Quote(prefix?prefix:"")<<",\"solver\":"<<Quote(solver?solver:"")<<",\"reuse\":"<<(reuse?"true":"false")<<",\"inplace\":"<<(inplace?"true":"false")<<",\"zero_pivot\":"<<pivot<<'}';*json=o.str();
  PetscFunctionReturn(PETSC_SUCCESS);
}

struct LocalFactors {
  std::vector<PetscObjectId> pcs, factors;
  std::vector<PetscObjectState> factorStates;
  std::vector<Snapshot> operators;
  std::vector<std::string> configuration;
  PetscErrorCode Read(CenterlinePC *cl)
  {
    const PC values[2] = {cl->inner, cl->post};
    PetscFunctionBegin;
    pcs.clear(); factors.clear();factorStates.clear(); operators.clear();configuration.clear();
    for (PetscInt i = 0; i < 2; ++i) {
      if (!values[i] || (i && values[i] == values[0])) continue;
      PetscInt n; KSP *sub; PC factorPC; Mat factor, a, p; PetscObjectId id;
      PetscCall(PCASMGetSubKSP(values[i], &n, nullptr, &sub));
      PetscCheck(n == 1 && sub && sub[0], PETSC_COMM_WORLD, PETSC_ERR_PLIB, "One materialized subsolver is required");
      PetscCall(KSPGetPC(sub[0], &factorPC)); PetscCall(Id((PetscObject)factorPC, &id)); pcs.push_back(id);
      PetscCall(PCFactorGetMatrix(factorPC, &factor)); PetscCall(Id((PetscObject)factor, &id)); factors.push_back(id);
      PetscObjectState factorState;PetscCall(PetscObjectStateGet((PetscObject)factor,&factorState));factorStates.push_back(factorState);
      const char *kt,*pt;MatSolverType solver;PetscInt levels;PetscBool reuse,inplace;
      PetscCall(KSPGetType(sub[0],&kt));PetscCall(PCGetType(factorPC,&pt));PetscCall(PCFactorGetMatSolverType(factorPC,&solver));PetscCall(PCFactorGetLevels(factorPC,&levels));PetscCall(PCGetReusePreconditioner(factorPC,&reuse));PetscCall(PCFactorGetUseInPlace(factorPC,&inplace));
      std::ostringstream config;config<<"{\"ksp_type\":"<<Quote(kt?kt:"")<<",\"pc_type\":"<<Quote(pt?pt:"")<<",\"solver\":"<<Quote(solver?solver:"")<<",\"levels\":"<<levels<<",\"reuse\":"<<(reuse?"true":"false")<<",\"inplace\":"<<(inplace?"true":"false")<<'}';configuration.push_back(config.str());
      PetscBool hasA,hasP;PetscCall(KSPGetOperatorsSet(sub[0],&hasA,&hasP));PetscCheck(hasA&&hasP,PETSC_COMM_SELF,PETSC_ERR_ARG_WRONGSTATE,"Solved subsolver has no actual operators");PetscCall(KSPGetOperators(sub[0], &a, &p));
      // All-local-domain submatrices are sequential replicas. Do not MPI-sum
      // these: each one must separately have the complete expected 6x6 CSR.
      Snapshot local; local.values.assign(N*N,0.); local.present.assign(N*N,0);
      PetscInt m, ncol; PetscCall(MatGetSize(p,&m,&ncol));
      PetscCheck(m == N && ncol == N, PETSC_COMM_SELF, PETSC_ERR_PLIB, "Unexpected fixed local domain layout");
      for (PetscInt row=0;row<N;++row) {
        PetscInt count; const PetscInt *columns; const PetscScalar *data;
        PetscCall(MatGetRow(p,row,&count,&columns,&data));
        for(PetscInt k=0;k<count;++k) { local.values[row*N+columns[k]]=PetscRealPart(data[k]); local.present[row*N+columns[k]]=1; }
        PetscCall(MatRestoreRow(p,row,&count,&columns,&data));
      }
      PetscCall(PetscObjectGetId((PetscObject)p,&local.objectId));PetscCall(PetscObjectStateGet((PetscObject)p,&local.state));PetscCall(MatGetNonzeroState(p,&local.nonzeroState));PetscCall(PetscObjectGetReference((PetscObject)p,&local.references));
      operators.push_back(local);
    }
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  std::string Json() const
  {
    std::ostringstream out; out << "{\"factor_pc_ids\":" << Array(pcs) << ",\"factor_ids\":" << Array(factors) << ",\"factor_states\":"<<Array(factorStates)<<",\"operators\":[";
    for(size_t i=0;i<operators.size();++i) { if(i)out<<',';out<<operators[i].Json(); }out<<"],\"configuration\":[";for(size_t i=0;i<configuration.size();++i){if(i)out<<',';out<<configuration[i];}return out.str()+"]}";
  }
};

PetscErrorCode Solve(KSP ksp, Mat matrix, const Fine &closed, std::string *json)
{
  Vec rhs, x, residual; PetscInt begin,end,iterations; PetscReal bn,rn,error; KSPConvergedReason reason;
  PetscFunctionBegin;
  PetscCall(MatCreateVecs(matrix,&x,&rhs)); PetscCall(VecDuplicate(rhs,&residual)); PetscCall(VecSet(x,0.));
  PetscCall(VecGetOwnershipRange(rhs,&begin,&end));
  for(PetscInt i=begin;i<end;++i) { PetscScalar b=0.;for(PetscInt j=0;j<N;++j)b+=closed[i*N+j]*(1.+.1*j); PetscCall(VecSetValue(rhs,i,b,INSERT_VALUES)); }
  PetscCall(VecAssemblyBegin(rhs)); PetscCall(VecAssemblyEnd(rhs)); PetscCall(KSPSetOperators(ksp,matrix,matrix)); PetscCall(KSPSolve(ksp,rhs,x));
  PetscCall(KSPGetConvergedReason(ksp,&reason)); PetscCall(KSPGetIterationNumber(ksp,&iterations));
  std::array<PetscReal,N> globalX={},globalB={};const PetscScalar *array;
  PetscCall(VecGetArrayRead(x,&array));for(PetscInt i=begin;i<end;++i)globalX[i]=PetscRealPart(array[i-begin]);PetscCall(VecRestoreArrayRead(x,&array));
  PetscCall(VecGetArrayRead(rhs,&array));for(PetscInt i=begin;i<end;++i)globalB[i]=PetscRealPart(array[i-begin]);PetscCall(VecRestoreArrayRead(rhs,&array));
  PetscCallMPI(MPI_Allreduce(MPI_IN_PLACE,globalX.data(),N,MPIU_REAL,MPI_SUM,PETSC_COMM_WORLD));PetscCallMPI(MPI_Allreduce(MPI_IN_PLACE,globalB.data(),N,MPIU_REAL,MPI_SUM,PETSC_COMM_WORLD));
  PetscCall(MatMult(matrix,x,residual)); PetscCall(VecAXPY(residual,-1.,rhs)); PetscCall(VecNorm(rhs,NORM_2,&bn)); PetscCall(VecNorm(residual,NORM_2,&rn));
  for(PetscInt i=begin;i<end;++i) PetscCall(VecSetValue(residual,i,-(1.+.1*i),INSERT_VALUES));
  PetscCall(VecAssemblyBegin(residual)); PetscCall(VecAssemblyEnd(residual)); PetscCall(VecAXPY(residual,1.,x)); PetscCall(VecNorm(residual,NORM_INFINITY,&error));
  const PetscReal target=PetscMax(1.e-13,1.e-12*bn);
  PetscCheck(reason>0 && reason!=KSP_CONVERGED_ITS && !PetscIsInfOrNanReal(rn) && rn<=target && error<1.e-10,PETSC_COMM_WORLD,PETSC_ERR_NOT_CONVERGED,"Tiny solve failed original declared target");
  std::ostringstream out;out<<std::setprecision(17)<<"{\"reason\":"<<Quote(KSPConvergedReasons[reason])<<",\"iterations\":"<<iterations<<",\"rhs_norm\":"<<bn<<",\"true_residual\":"<<rn<<",\"target\":"<<target<<",\"rtol\":1e-12,\"atol\":1e-13,\"x_inf_error\":"<<error<<",\"x\":"<<Array(globalX)<<",\"rhs\":"<<Array(globalB)<<'}';*json=out.str();
  PetscCall(VecDestroy(&rhs)); PetscCall(VecDestroy(&x)); PetscCall(VecDestroy(&residual));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CoarseSolve(CenterlinePC *cl,PetscBool numeric,PetscInt variant,std::string *json)
{
  std::array<PetscReal,C*C> closed={};const Fine fine=Closed(numeric,variant);PetscInt begin,end;
  PetscFunctionBegin;
  if(cl->galerkin)for(PetscInt i=0;i<C;++i)for(PetscInt j=0;j<C;++j)for(PetscInt a=0;a<N;++a)for(PetscInt b=0;b<N;++b)closed[i*C+j]+=Interpolation[a*C+i]*fine[a*N+b]*Interpolation[b*C+j];
  else for(PetscInt i=0;i<C;++i)closed[i*C+i]=2.+i;
  PetscCall(VecGetOwnershipRange(cl->ycl,&begin,&end));
  for(PetscInt i=begin;i<end;++i){PetscScalar b=0.;for(PetscInt j=0;j<C;++j)b+=closed[i*C+j]*((j+1.)/2.);PetscCall(VecSetValue(cl->ycl,i,b,INSERT_VALUES));}
  PetscCall(VecAssemblyBegin(cl->ycl));PetscCall(VecAssemblyEnd(cl->ycl));PetscCall(KSPSolve(cl->ksp,cl->ycl,cl->zcl));
  Vec residual;PetscReal rn,bn,error;PetscCall(VecDuplicate(cl->ycl,&residual));PetscCall(MatMult(cl->A,cl->zcl,residual));PetscCall(VecAXPY(residual,-1.,cl->ycl));
  PetscCall(VecNorm(residual,NORM_2,&rn));PetscCall(VecNorm(cl->ycl,NORM_2,&bn));
  std::array<PetscReal,C> x={},rhs={};const PetscScalar *data;
  PetscCall(VecGetArrayRead(cl->zcl,&data));for(PetscInt i=begin;i<end;++i)x[i]=PetscRealPart(data[i-begin]);PetscCall(VecRestoreArrayRead(cl->zcl,&data));
  PetscCall(VecGetArrayRead(cl->ycl,&data));for(PetscInt i=begin;i<end;++i)rhs[i]=PetscRealPart(data[i-begin]);PetscCall(VecRestoreArrayRead(cl->ycl,&data));
  PetscCallMPI(MPI_Allreduce(MPI_IN_PLACE,x.data(),C,MPIU_REAL,MPI_SUM,PETSC_COMM_WORLD));PetscCallMPI(MPI_Allreduce(MPI_IN_PLACE,rhs.data(),C,MPIU_REAL,MPI_SUM,PETSC_COMM_WORLD));
  error=0.;for(PetscInt i=0;i<C;++i)error=PetscMax(error,PetscAbsReal(x[i]-(i+1.)/2.));const PetscReal target=PetscMax(1.e-13,1.e-12*bn);
  PetscCheck(!PetscIsInfOrNanReal(rn)&&rn<=target&&error<1.e-10,PETSC_COMM_WORLD,PETSC_ERR_NOT_CONVERGED,"Direct coarse factor failed independent closed RHS/true residual");
  KSPConvergedReason reason;PetscCall(KSPGetConvergedReason(cl->ksp,&reason));PetscCheck(reason>0,PETSC_COMM_WORLD,PETSC_ERR_NOT_CONVERGED,"Coarse KSP reason is not converged");
  std::ostringstream o;o<<std::setprecision(17)<<"{\"reason\":"<<Quote(KSPConvergedReasons[reason])<<",\"rhs_norm\":"<<bn<<",\"true_residual\":"<<rn<<",\"target\":"<<target<<",\"check_rtol\":1e-12,\"check_atol\":1e-13,\"x_inf_error\":"<<error<<",\"x\":"<<Array(x)<<",\"rhs\":"<<Array(rhs)<<'}';*json=o.str();
  PetscCall(VecDestroy(&residual));PetscFunctionReturn(PETSC_SUCCESS);
}

struct Observation {
  Snapshot fine,coarse;Ids ids;LocalFactors factors;std::array<PetscInt,3> events={},probeBefore={},probeAfter={};
  std::string solve,coarseSolve,configuration,metadata;
  std::string Json() const {
    return "{\"fine\":"+fine.Json()+",\"fine_metadata\":"+metadata+",\"coarse\":"+coarse.Json()+",\"ids\":"+ids.ValuesJson()+",\"coarse_observer\":"+ids.StatusJson()+",\"coarse_configuration\":"+configuration+",\"local_factors\":"+factors.Json()+",\"events\":"+Array(events)+",\"coarse_probe_events_before\":"+Array(probeBefore)+",\"coarse_probe_events_after\":"+Array(probeAfter)+",\"solve\":"+solve+",\"coarse_solve\":"+coarseSolve+'}';
  }
};
PetscErrorCode Observe(KSP ksp,Mat fine,CenterlinePC *cl,PetscBool numeric,PetscInt variant,PetscBool first,const Events &events,Observation *o)
{
  PetscFunctionBegin;
  PetscCall(Solve(ksp,fine,Closed(numeric,variant),&o->solve));
  if(first){PC pc;PetscCall(KSPGetPC(cl->ksp,&pc));PetscCall(PCFactorSetZeroPivot(pc,2.e-13));}
  PetscCall(CoarseConfig(cl,&o->configuration));PetscCall(events.Read(&o->probeBefore));PetscCall(CoarseSolve(cl,numeric,variant,&o->coarseSolve));PetscCall(events.Read(&o->probeAfter));
  PetscCheck(o->probeBefore==o->probeAfter,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Closed factor action unexpectedly refactored");
  PetscCall(o->fine.Read(fine));PetscCall(MetadataSnapshot(fine,&o->metadata));PetscCall(o->coarse.Read(cl->A));PetscCall(o->ids.Read(cl));PetscCall(o->factors.Read(cl));PetscCall(events.Read(&o->events));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Calibrate this backend's complete product dependency lifetime separately.
   No extra reference extends the product destroyed by the real notification.
   The independent product uses the exact original setup call/operands; its
   creation and destruction are outside the formal factor-event stage. */
PetscErrorCode CalibrateProductOwnership(Mat fine,CenterlinePC *cl,const Events &events,PetscInt *fineReferencesReleased,std::string *json)
{
  Mat probe=nullptr,a,b,c,ka,kp;MatProductType liveType,probeType;MatProductAlgorithm liveAlgorithm,probeAlgorithm;
  Snapshot fineBefore,fineDuring,fineAfter,eBefore,eAfter,coarseBefore,coarseAfter,probeSnapshot;
  Ids idsBefore,idsAfter;std::string metadataBefore,metadataAfter,configurationBefore,configurationAfter;
  std::array<PetscInt,3> eventBefore,eventAfter;PetscInt fineRefsBefore,fineRefsDuring,fineRefsAfter,eRefsBefore,eRefsDuring,eRefsAfter,probeRefs;
  std::array<PetscObjectId,3> liveOperands={},probeOperands={};std::array<PetscObjectId,2> kspBefore={},kspAfter={};PetscBool hasA,hasP;
  PetscFunctionBegin;
  PetscCheck(cl->galerkin&&cl->A&&cl->E&&cl->ksp,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"An actual warm PtAP product is required for ownership calibration");
  PetscCall(MatProductGetType(cl->A,&liveType));PetscCall(MatProductGetAlgorithm(cl->A,&liveAlgorithm));PetscCall(MatProductGetMats(cl->A,&a,&b,&c));
  PetscCheck(liveType==MATPRODUCT_PtAP&&liveAlgorithm&&a==fine&&b==cl->E&&!c,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Calibration must concern the actual matched PtAP operands");
  PetscCall(Id((PetscObject)a,&liveOperands[0]));PetscCall(Id((PetscObject)b,&liveOperands[1]));PetscCall(Id((PetscObject)c,&liveOperands[2]));
  const std::string algorithm=liveAlgorithm;
  PetscCall(KSPGetOperatorsSet(cl->ksp,&hasA,&hasP));PetscCheck(hasA&&hasP,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Warm coarse operators are required");PetscCall(KSPGetOperators(cl->ksp,&ka,&kp));
  PetscCheck(ka==cl->A&&kp==cl->A,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Warm KSP operands differ from the actual product");PetscCall(Id((PetscObject)ka,&kspBefore[0]));PetscCall(Id((PetscObject)kp,&kspBefore[1]));
  PetscCall(fineBefore.Read(fine));PetscCall(eBefore.Read(cl->E));PetscCall(coarseBefore.Read(cl->A));PetscCall(idsBefore.Read(cl));PetscCall(MetadataSnapshot(fine,&metadataBefore));PetscCall(CoarseConfig(cl,&configurationBefore));PetscCall(events.Read(&eventBefore));
  fineRefsBefore=fineBefore.references;eRefsBefore=eBefore.references;
  PetscCall(PetscLogStagePop());PetscCall(PetscLogStagePush(events.calibrationStage));
  PetscCall(MatGalerkin(cl->E,fine,cl->E,MAT_INITIAL_MATRIX,PETSC_DETERMINE,&probe));
  PetscCall(MatProductGetType(probe,&probeType));PetscCall(MatProductGetAlgorithm(probe,&probeAlgorithm));PetscCall(MatProductGetMats(probe,&a,&b,&c));
  PetscCheck(probeType==liveType&&probeAlgorithm&&algorithm==probeAlgorithm&&a==fine&&b==cl->E&&!c,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Ownership calibration selected a different product backend or operands");
  PetscCall(Id((PetscObject)a,&probeOperands[0]));PetscCall(Id((PetscObject)b,&probeOperands[1]));PetscCall(Id((PetscObject)c,&probeOperands[2]));
  const std::string calibratedAlgorithm=probeAlgorithm;
  PetscCall(fineDuring.Read(fine));PetscCall(probeSnapshot.Read(probe));PetscCall(PetscObjectGetReference((PetscObject)fine,&fineRefsDuring));PetscCall(PetscObjectGetReference((PetscObject)cl->E,&eRefsDuring));PetscCall(PetscObjectGetReference((PetscObject)probe,&probeRefs));
  PetscCheck(fineDuring.values==fineBefore.values&&fineDuring.present==fineBefore.present&&fineDuring.objectId==fineBefore.objectId&&fineDuring.state==fineBefore.state&&fineDuring.nonzeroState==fineBefore.nonzeroState&&probeSnapshot.values==coarseBefore.values&&probeSnapshot.present==coarseBefore.present&&probeRefs==1&&fineRefsDuring>fineRefsBefore&&eRefsDuring>eRefsBefore,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Independent ownership calibration changed the input/product or did not create bounded operand dependencies");
  PetscCall(MatDestroy(&probe));
  PetscCall(PetscLogStagePop());PetscCall(PetscLogStagePush(events.stage));
  PetscCall(fineAfter.Read(fine));PetscCall(eAfter.Read(cl->E));PetscCall(coarseAfter.Read(cl->A));PetscCall(idsAfter.Read(cl));PetscCall(MetadataSnapshot(fine,&metadataAfter));PetscCall(CoarseConfig(cl,&configurationAfter));PetscCall(events.Read(&eventAfter));
  PetscCall(KSPGetOperatorsSet(cl->ksp,&hasA,&hasP));PetscCheck(hasA&&hasP,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Calibration detached the live coarse KSP");PetscCall(KSPGetOperators(cl->ksp,&ka,&kp));
  PetscCall(Id((PetscObject)ka,&kspAfter[0]));PetscCall(Id((PetscObject)kp,&kspAfter[1]));
  fineRefsAfter=fineAfter.references;eRefsAfter=eAfter.references;
  PetscCheck(!probe&&fineBefore==fineAfter&&eBefore==eAfter&&coarseBefore==coarseAfter&&idsBefore.ids==idsAfter.ids&&metadataBefore==metadataAfter&&configurationBefore==configurationAfter&&eventBefore==eventAfter&&ka==cl->A&&kp==cl->A,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Independent ownership calibration failed to restore all observed input/coarse/KSP/metadata/event state");
  *fineReferencesReleased=fineRefsDuring-fineRefsBefore;
  std::ostringstream out;out<<"{\"scope\":\"separate_backend_product_reference_calibration_not_notification\",\"product_type\":\"PtAP\",\"algorithm\":"<<Quote(algorithm)<<",\"probe_algorithm\":"<<Quote(calibratedAlgorithm)<<",\"operands\":"<<Array(liveOperands)<<",\"probe_operands\":"<<Array(probeOperands)<<",\"live_product_id\":"<<coarseBefore.objectId<<",\"probe_product_id\":"<<probeSnapshot.objectId<<",\"probe_product_references\":"<<probeRefs<<",\"probe_destroyed\":true,\"outside_formal_event_stage\":true,\"fine_refs\":["<<fineRefsBefore<<','<<fineRefsDuring<<','<<fineRefsAfter<<"],\"E_refs\":["<<eRefsBefore<<','<<eRefsDuring<<','<<eRefsAfter<<"],\"fine_reference_dependency_count\":"<<*fineReferencesReleased<<",\"fine_before\":"<<fineBefore.Json()<<",\"fine_after\":"<<fineAfter.Json()<<",\"E_before\":"<<eBefore.Json()<<",\"E_after\":"<<eAfter.Json()<<",\"coarse_before\":"<<coarseBefore.Json()<<",\"coarse_after\":"<<coarseAfter.Json()<<",\"probe\":"<<probeSnapshot.Json()<<",\"metadata_before\":"<<metadataBefore<<",\"metadata_after\":"<<metadataAfter<<",\"ids_before\":"<<Array(idsBefore.ids)<<",\"ids_after\":"<<Array(idsAfter.ids)<<",\"configuration_before\":"<<configurationBefore<<",\"configuration_after\":"<<configurationAfter<<",\"coarse_ksp_operands_before\":"<<Array(kspBefore)<<",\"coarse_ksp_operands_after\":"<<Array(kspAfter)<<",\"events_before\":"<<Array(eventBefore)<<",\"events_after\":"<<Array(eventAfter)<<'}';*json=out.str();
  PetscFunctionReturn(PETSC_SUCCESS);
}

struct Stencil { std::vector<PetscInt> globalDofs; std::vector<PetscScalar> globalWeights; PetscMPIInt firstOwned=0,ownedCount=0; };
struct Outlet { PetscInt n=2; Stencil *stencil=nullptr; PetscReal *tangent=nullptr; };
PetscErrorCode Stencils(Mat matrix,Stencil stencil[2])
{
  PetscInt begin,end; PetscFunctionBegin;
  PetscCall(MatGetOwnershipRange(matrix,&begin,&end));
  for(PetscInt k=0;k<2;++k) {auto &s=stencil[k];s.globalDofs.assign(Support[k],Support[k]+2);s.globalWeights.assign(Weights[k],Weights[k]+2);while(s.firstOwned<2 && s.globalDofs[s.firstOwned]<begin)++s.firstOwned;while(s.firstOwned+s.ownedCount<2 && s.globalDofs[s.firstOwned+s.ownedCount]<end)++s.ownedCount;}
  PetscFunctionReturn(PETSC_SUCCESS);
}
PetscErrorCode CheckStencils(const Outlet &outlet,Mat matrix)
{
  PetscInt begin,end;std::array<PetscReal,2> low,high;PetscFunctionBegin;
  PetscCall(MatGetOwnershipRange(matrix,&begin,&end));PetscCheck(outlet.n==2&&outlet.stencil&&outlet.tangent,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Exact two-outlet fixture required");
  for(PetscInt k=0;k<2;++k){const auto &s=outlet.stencil[k];PetscCheck(s.globalDofs.size()==2&&s.globalWeights.size()==2&&!PetscIsInfOrNanReal(outlet.tangent[k]),PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Finite complete fixture stencil required");
    PetscCheck(s.firstOwned>=0&&s.ownedCount>=0&&s.firstOwned<=2&&s.ownedCount<=2-s.firstOwned,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Bad fixture owned stencil window");
    for(PetscInt i=0;i<2;++i)PetscCheck(s.globalDofs[i]==Support[k][i]&&s.globalWeights[i]==Weights[k][i]&&!PetscIsInfOrNanScalar(s.globalWeights[i])&&((i>=s.firstOwned&&i<s.firstOwned+s.ownedCount)==(s.globalDofs[i]>=begin&&s.globalDofs[i]<end)),PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Owned-row coverage or exact finite weights differ");
  }
  PetscCallMPI(MPI_Allreduce(outlet.tangent,low.data(),2,MPIU_REAL,MPI_MIN,PETSC_COMM_WORLD));PetscCallMPI(MPI_Allreduce(outlet.tangent,high.data(),2,MPIU_REAL,MPI_MAX,PETSC_COMM_WORLD));PetscCheck(low==high,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Fixture tangent values must match on every rank");
  PetscFunctionReturn(PETSC_SUCCESS);
}
PetscErrorCode Numeric(const Outlet &outlet,Mat matrix)
{
  PetscFunctionBegin;
  for(PetscInt k=0;k<outlet.n;++k) {const auto &s=outlet.stencil[k];for(PetscMPIInt i=s.firstOwned;i<s.firstOwned+s.ownedCount;++i) {PetscScalar values[2];for(PetscInt j=0;j<2;++j)values[j]=outlet.tangent[k]*s.globalWeights[i]*s.globalWeights[j];PetscCall(MatSetValues(matrix,1,&s.globalDofs[i],2,s.globalDofs.data(),values,ADD_VALUES));}}
  PetscCall(MatAssemblyBegin(matrix,MAT_FINAL_ASSEMBLY)); PetscCall(MatAssemblyEnd(matrix,MAT_FINAL_ASSEMBLY));
  PetscFunctionReturn(PETSC_SUCCESS);
}

struct Context {
  PC outer=nullptr; CenterlinePC *cl=nullptr;
  fine_pattern_pc::Plan *outerPlan=nullptr; CenterlineFinePatternPlan *coarsePlan=nullptr;
  fine_pattern_pc::Summary outerSummary; CenterlineFinePatternSummary summary={};
  PetscInt preflight=0,commit=0,cleanup=0;
  ~Context(){(void)fine_pattern_pc::Destroy(&outerPlan);(void)CenterlinePCDestroyFinePatternPlan(&coarsePlan);}
};
PetscErrorCode Prepare(const wk_rc_graph::PatternChange &change,void *opaque)
{
  auto *c=static_cast<Context*>(opaque);void *actual=nullptr;fine_pattern_pc::Policy policy;
  PetscFunctionBegin;++c->preflight;
  PetscCall(PCShellGetContext(c->outer,&actual));PetscCheck(actual==c->cl,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONGSTATE,"Unknown project shell");policy.allow_project_shell=PETSC_TRUE;
  PetscCall(fine_pattern_pc::Prepare({c->outer},change.matrix,policy,&c->outerPlan));
  PetscCall(CenterlinePCPrepareFinePatternChange(c->cl,change.matrix,&c->coarsePlan));
  PetscFunctionReturn(PETSC_SUCCESS);
}
PetscErrorCode Commit(const wk_rc_graph::PatternChange &,void *opaque)
{
  auto *c=static_cast<Context*>(opaque);PetscFunctionBegin;++c->commit;
  PetscCall(fine_pattern_pc::Commit(c->outerPlan,&c->outerSummary));PetscCall(CenterlinePCCommitFinePatternChange(c->coarsePlan,&c->summary));PetscFunctionReturn(PETSC_SUCCESS);
}
PetscErrorCode Cleanup(void *opaque)
{
  auto *c=static_cast<Context*>(opaque);PetscFunctionBegin;++c->cleanup;
  const PetscErrorCode a=fine_pattern_pc::Destroy(&c->outerPlan),b=CenterlinePCDestroyFinePatternPlan(&c->coarsePlan);PetscCall(a);PetscCall(b);PetscFunctionReturn(PETSC_SUCCESS);
}
std::string Notification(const Context &c)
{
  const auto &s=c.summary;std::ostringstream o;o<<"{\"preflight\":"<<c.preflight<<",\"commit\":"<<c.commit<<",\"cleanup\":"<<c.cleanup
   <<",\"outer_invalidated\":"<<c.outerSummary.invalidated<<",\"inner_post_unique\":"<<s.unique_pcs<<",\"inner_post_invalidated\":"<<s.invalidated
   <<",\"asm_domains\":"<<s.asm_domains_verified<<",\"singleis_setter\":"<<(s.singleis_reapplied?"true":"false")
   <<",\"product_matched\":"<<(s.galerkin_product_matched?"true":"false")<<",\"product_dropped\":"<<(s.galerkin_product_dropped?"true":"false")
   <<",\"rebuild_pending\":"<<(s.galerkin_rebuild_pending?"true":"false")<<",\"physical_retained\":"<<(s.physical_coarse_retained?"true":"false")<<'}';return o.str();
}
PetscErrorCode Ensure(Outlet &outlet,Mat matrix,PetscInt callback,Context *context,PetscBool *changed)
{
  const wk_rc_graph::PatternChangeHandler handler={"tiny_exact_centerline_cache_api_v1",context,Prepare,Commit,Cleanup};
  PetscFunctionBegin;PetscCall(CheckStencils(outlet,matrix));PetscCall(wk_rc_graph::Ensure(&outlet,matrix,callback,"qualifier",&handler,changed));PetscFunctionReturn(PETSC_SUCCESS);
}
PetscErrorCode CaptureError(MPI_Comm,int,const char*,const char*,PetscErrorCode code,PetscErrorType,const char *message,void *opaque)
{ if(message){auto *text=static_cast<std::string*>(opaque);*text+=message;*text+='\n';} return code; }

PetscErrorCode RequireNumericRefresh(const Observation &before,const Observation &after,PetscBool galerkin)
{
  PetscFunctionBegin;
  PetscCheck(before.fine.objectId==after.fine.objectId,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Numeric-only fine object identity changed");
  PetscCheck(before.ids.ids[0]==after.ids.ids[0]&&before.ids.ids[4]==after.ids.ids[4]&&before.configuration==after.configuration,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Numeric-only coarse identities/settings changed");
  for(PetscInt i=1;i<4;++i)PetscCheck(before.ids.ids[i]==after.ids.ids[i],PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Numeric-only changed coarse owners");
  PetscCheck(galerkin ? after.ids.ids[5]>before.ids.ids[5] : after.ids.ids==before.ids.ids,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Coarse numeric refresh/physical retention not observed");
  const auto &a=before.factors;const auto &b=after.factors;
  PetscCheck(a.pcs==b.pcs&&a.factors==b.factors&&a.factorStates.size()==b.factorStates.size(),PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Numeric-only changed local configured PC/factor identities");
  for(size_t i=0;i<a.factorStates.size();++i)PetscCheck(b.factorStates[i]>a.factorStates[i]&&b.operators[i].objectId==a.operators[i].objectId&&b.operators[i].state>a.operators[i].state,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Local submatrix/factor numeric state did not advance");
  PetscCheck(before.events[0]==after.events[0]&&before.events[1]==after.events[1]&&after.events[2]>before.events[2],PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Numeric-only factor events do not match the reviewed reuse path");
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode ExpectRefusal(Outlet &outlet,Mat target,Mat activeFine,PC outer,CenterlinePC *cl,PetscInt callback,const char *token,const Observation &original,const Events &events,std::string *json)
{
  Snapshot before,after,fineAfter,coarseAfter;Ids beforeIds,afterIds;std::array<PetscInt,3> beforeEvents,afterEvents;PetscInt refsBefore[4],refsAfter[4];
  std::string metadataBefore,metadataAfter,oldMetadataAfter;
  PetscFunctionBegin;
  PetscCall(before.Read(target));PetscCall(MetadataSnapshot(target,&metadataBefore));PetscCall(beforeIds.Read(cl));PetscCall(events.Read(&beforeEvents));
  const PetscObject objects[4]={(PetscObject)activeFine,(PetscObject)target,(PetscObject)cl->ksp,(PetscObject)cl->A};
  for(PetscInt i=0;i<4;++i)PetscCall(PetscObjectGetReference(objects[i],&refsBefore[i]));
  Context context;context.cl=cl;context.outer=outer;std::string error;PetscBool changed=PETSC_FALSE;
  PetscCall(PetscPushErrorHandler(CaptureError,&error));const PetscErrorCode code=Ensure(outlet,target,callback,&context,&changed);PetscCall(PetscPopErrorHandler());
  PetscCheck(code==PETSC_ERR_SUP&&error.find(token)!=std::string::npos&&!changed,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Refusal did not have the exact reviewed cause");
  PetscCall(after.Read(target));PetscCall(MetadataSnapshot(target,&metadataAfter));PetscCall(fineAfter.Read(activeFine));PetscCall(MetadataSnapshot(activeFine,&oldMetadataAfter));PetscCall(coarseAfter.Read(cl->A));PetscCall(afterIds.Read(cl));PetscCall(events.Read(&afterEvents));
  for(PetscInt i=0;i<4;++i)PetscCall(PetscObjectGetReference(objects[i],&refsAfter[i]));
  PetscCheck(before==after&&fineAfter==original.fine&&coarseAfter==original.coarse&&beforeIds.ids==afterIds.ids&&beforeEvents==afterEvents&&std::equal(refsBefore,refsBefore+4,refsAfter)&&metadataBefore==metadataAfter&&oldMetadataAfter==original.metadata,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Rejected transition changed matrix/owners/references/factors");
  std::ostringstream o;o<<"{\"code\":"<<code<<",\"message\":"<<Quote(error)<<",\"before\":"<<before.Json()<<",\"after\":"<<after.Json()<<",\"metadata_before\":"<<metadataBefore<<",\"metadata_after\":"<<metadataAfter<<",\"old_metadata_after\":"<<oldMetadataAfter<<",\"old_fine_after\":"<<fineAfter.Json()<<",\"old_coarse_after\":"<<coarseAfter.Json()<<",\"ids_before\":"<<Array(beforeIds.ids)<<",\"ids_after\":"<<Array(afterIds.ids)<<",\"events_before\":"<<Array(beforeEvents)<<",\"events_after\":"<<Array(afterEvents)<<",\"refs_before\":"<<Array(refsBefore)<<",\"refs_after\":"<<Array(refsAfter)<<",\"preflight\":"<<context.preflight<<",\"commit\":"<<context.commit<<",\"cleanup\":"<<context.cleanup<<'}';*json=o.str();
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode RunCase(const char *name,PetscBool galerkin,PetscInt postMode,const char *directory,Events &events)
{
  Mat fine;KSP outerKSP;PC original,outer;CenterlinePC *cl;PetscMPIInt rank,ranks;PetscInt begin,end;FineMetadata metadata;
  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(PETSC_COMM_WORLD,&rank));PetscCallMPI(MPI_Comm_size(PETSC_COMM_WORLD,&ranks));
  PetscCall(CreateFine(&fine,&metadata,name));PetscCall(MatGetOwnershipRange(fine,&begin,&end));
  PetscCall(PetscNew(&cl));cl->comm=PETSC_COMM_WORLD;cl->rank=rank;cl->ncl=C;cl->weight=1.;cl->galerkin=galerkin;cl->multiplicative=PETSC_TRUE;
  PetscCall(CreateE(&cl->E));
  if(!galerkin){
    cl->Rt=cl->E;PetscCall(PetscObjectReference((PetscObject)cl->Rt));
    PetscCall(MatCreateAIJ(PETSC_COMM_WORLD,PETSC_DECIDE,PETSC_DECIDE,C,C,1,nullptr,1,nullptr,&cl->A));
    PetscInt a,b;PetscCall(MatGetOwnershipRange(cl->A,&a,&b));for(PetscInt i=a;i<b;++i)PetscCall(MatSetValue(cl->A,i,i,2.+i,INSERT_VALUES));
    PetscCall(MatAssemblyBegin(cl->A,MAT_FINAL_ASSEMBLY));PetscCall(MatAssemblyEnd(cl->A,MAT_FINAL_ASSEMBLY));
  }
  PetscCall(KSPCreate(PETSC_COMM_WORLD,&outerKSP));PetscCall(KSPSetType(outerKSP,KSPGMRES));PetscCall(KSPSetPCSide(outerKSP,PC_RIGHT));
  PetscCall(KSPSetNormType(outerKSP,KSP_NORM_UNPRECONDITIONED));PetscCall(KSPSetTolerances(outerKSP,1.e-12,1.e-13,PETSC_DEFAULT,50));
  PetscCall(KSPGetPC(outerKSP,&original));PetscCall(ConfigureASM(original,fine,"cache_outer_"));
  PetscCall(CenterlinePCAttachKSP(cl,outerKSP));PetscCall(KSPGetPC(outerKSP,&outer));
  if(postMode==1){cl->post=cl->inner;cl->postLevels=1;PetscCall(PetscObjectReference((PetscObject)cl->post));}
  if(postMode==2){PetscCall(PCCreate(PETSC_COMM_WORLD,&cl->post));PetscCall(ConfigureASM(cl->post,fine,"cache_post_"));cl->postLevels=1;}
  // Explicitly establish the reviewed fixed-domain extraction contract once.
  // No subsequent numeric-only step may compensate by setting this hint.
  PetscCall(MatSetOption(fine,MAT_SUBMAT_SINGLEIS,PETSC_TRUE));
  Observation cold;PetscCall(Observe(outerKSP,fine,cl,PETSC_FALSE,0,PETSC_TRUE,events,&cold));
  Snapshot initialE;PetscCall(initialE.Read(cl->E));PetscCall(Checkpoint(directory,name,rank,ranks,"cold",cold.Json()));
  std::ostringstream out;out<<std::setprecision(17)<<"{\"schema_version\":1,\"kind\":\"ns_exo_coarse_cache_lifecycle_raw\",\"scope\":\"synthetic_cache_api_not_geometry_or_PDE\",\"extraction_policy\":\"explicit_initial_singleis_then_owner_commit_v1\",\"metadata_policy\":\"external_synthetic_DMPlex_bs1_owner_v1\",\"ownership_policy\":\"separate_product_calibration_then_natural_commit_v1\",\"numeric_only_external_hint_setters\":0,\"case\":"<<Quote(name)<<",\"rank\":"<<rank<<",\"ranks\":"<<ranks<<",\"fine_owned\":["<<begin<<','<<end<<"],\"galerkin\":"<<(galerkin?"true":"false")<<",\"post_mode\":"<<postMode<<",\"expected_unsupported\":"<<(postMode==2?"true":"false")<<",\"E\":"<<initialE.Json()<<",\"cold\":"<<cold.Json();
  out<<",\"observer_policy\":\"after_solve_factor_or_explicit_unset_unobserved_v1\"";
  Stencil stencil[2];PetscCall(Stencils(fine,stencil));PetscReal tangent[2]={Tangent[0],0.};Outlet outlet={2,stencil,tangent};
  if(postMode==2){
    std::string refusal;PetscCall(ExpectRefusal(outlet,fine,fine,outer,cl,1,"RC_PATTERN_CENTERLINE_DISTINCT_POST_UNSUPPORTED",cold,events,&refusal));
    PetscCall(Checkpoint(directory,name,rank,ranks,"distinct_post_refusal",refusal));out<<",\"graph_refusal\":"<<refusal;
  }else{
    // No notification or compensating SINGLEIS setter is permitted on either
    // numeric-only step. The actual owner must refresh its existing factor.
    PetscCall(FillSameGraph(fine,PETSC_FALSE,1));Observation coldNumeric;
    PetscCall(Observe(outerKSP,fine,cl,PETSC_FALSE,1,PETSC_FALSE,events,&coldNumeric));PetscCall(RequireNumericRefresh(cold,coldNumeric,galerkin));
    PetscCall(Checkpoint(directory,name,rank,ranks,"cold_numeric",coldNumeric.Json()));
    PetscInt calibratedFineReferences=0;std::string calibration="null";
    if(galerkin){PetscCall(CalibrateProductOwnership(fine,cl,events,&calibratedFineReferences,&calibration));PetscCall(Checkpoint(directory,name,rank,ranks,"ownership_calibration",calibration));}
    out<<",\"cold_numeric\":"<<coldNumeric.Json()<<",\"ownership_calibration\":"<<calibration<<",\"notifications\":[";
    for(PetscInt turn=0;turn<2;++turn){
      if(turn)tangent[1]=Tangent[1];Context context;context.cl=cl;context.outer=outer;PetscBool changed=PETSC_FALSE;
      Snapshot fineBefore,fineAfter;std::array<PetscInt,6> refsBefore,refsAfter;std::string metadataBefore,metadataAfter;PetscInt oldCoarseReferences=0;
      PetscCall(fineBefore.Read(fine));PetscCall(metadata.Refs(&refsBefore));PetscCall(MetadataSnapshot(fine,&metadataBefore));
      if(cl->A)PetscCall(PetscObjectGetReference((PetscObject)cl->A,&oldCoarseReferences));
      PetscCall(Ensure(outlet,fine,turn+1,&context,&changed));PetscCheck(changed,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Both graph growths must add real entries");
      PetscCall(fineAfter.Read(fine));PetscCall(metadata.Refs(&refsAfter));PetscCall(MetadataSnapshot(fine,&metadataAfter));
      const PetscInt dependencyRelease=galerkin&&!turn?calibratedFineReferences:0;
      PetscCheck(fineBefore.references-fineAfter.references==dependencyRelease&&fineBefore.values==fineAfter.values,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Natural matched product destruction differs from the separately calibrated operand dependencies or changed numeric values");
      std::vector<PetscInt> expectedStored=fineBefore.present;for(PetscInt k=0;k<=turn;++k)for(PetscInt i=0;i<2;++i)for(PetscInt j=0;j<2;++j)expectedStored[Support[k][i]*N+Support[k][j]]=1;
      PetscCheck(fineAfter.present==expectedStored,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Notification did not preserve the exact old graph plus active RC outer product entries");
      for(PetscInt i=0;i<6;++i)PetscCheck(i==1||i==2 ? refsAfter[i]==refsBefore[i]||refsAfter[i]==refsBefore[i]+1 : refsAfter[i]==refsBefore[i],PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Notification changed an external metadata reference outside the reviewed temporary L2G window");
      PetscCheck(cl->ksp&&cl->ycl&&cl->zcl,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Notification lost coarse owners");
      PetscBool hasA,hasP;std::array<PetscObjectId,2> coarseOperands={};PetscCall(KSPGetOperatorsSet(cl->ksp,&hasA,&hasP));
      if(galerkin){PetscCheck(!cl->A&&!hasA&&!hasP,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Old product was not naturally dropped from cl and both KSP operands");}
      else {Mat a,p;PetscCheck(cl->A&&hasA&&hasP,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Physical coarse KSP lost its operators");PetscCall(KSPGetOperators(cl->ksp,&a,&p));PetscCheck(a==cl->A&&p==cl->A,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Physical KSP changed its actual coarse operands");PetscCall(Id((PetscObject)a,&coarseOperands[0]));PetscCall(Id((PetscObject)p,&coarseOperands[1]));}
      Ids ids;PetscCall(ids.Read(cl,galerkin?CoarseGetterPhase::OperatorsUnset:CoarseGetterPhase::MaterializedAfterSolve));for(PetscInt i=1;i<4;++i)PetscCheck(ids.ids[i]==cold.ids.ids[i],PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Notification changed KSP/vector identity");
      const std::string observation="{\"ids\":"+ids.ValuesJson()+",\"coarse_observer\":"+ids.StatusJson()+",\"notification\":"+Notification(context)+",\"fine_before\":"+fineBefore.Json()+",\"fine_after\":"+fineAfter.Json()+",\"metadata_before\":"+metadataBefore+",\"metadata_after\":"+metadataAfter+",\"metadata_owner_refs_before\":"+Array(refsBefore)+",\"metadata_owner_refs_after\":"+Array(refsAfter)+",\"calibrated_fine_dependency_release\":"+std::to_string(dependencyRelease)+",\"old_coarse_references\":"+std::to_string(oldCoarseReferences)+",\"coarse_ksp_operators_set\":["+(hasA?"true":"false")+','+(hasP?"true":"false")+"],\"coarse_ksp_operands_after\":"+Array(coarseOperands)+",\"extra_main_product_holds\":0}";
      PetscCall(Checkpoint(directory,name,rank,ranks,turn?"pending_graph":"first_graph",observation));
      if(turn)out<<',';out<<"{\"turn\":"<<turn+1<<','<<observation.substr(1);
    }
    std::array<PetscInt,3> afterEnsure;PetscCall(events.Read(&afterEnsure));PetscCheck(afterEnsure==coldNumeric.events,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Notification performed factor work");
    PetscCall(Numeric(outlet,fine));Observation warm;PetscCall(Observe(outerKSP,fine,cl,PETSC_TRUE,1,PETSC_FALSE,events,&warm));
    PetscCheck(cold.configuration==warm.configuration,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Coarse public settings changed");
    for(PetscInt i=1;i<4;++i)PetscCheck(warm.ids.ids[i]==cold.ids.ids[i],PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Warm rebuild lost coarse owners");
    PetscCheck(galerkin ? warm.ids.ids[0]!=cold.ids.ids[0] : warm.ids.ids==cold.ids.ids,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"INITIAL/physical retention failed");
    PetscCall(Checkpoint(directory,name,rank,ranks,"warm",warm.Json()));
    PetscCall(FillSameGraph(fine,PETSC_TRUE,2));Observation warmNumeric;PetscCall(Observe(outerKSP,fine,cl,PETSC_TRUE,2,PETSC_FALSE,events,&warmNumeric));
    PetscCall(RequireNumericRefresh(warm,warmNumeric,galerkin));PetscCall(Checkpoint(directory,name,rank,ranks,"warm_numeric",warmNumeric.Json()));
    out<<"],\"events_after_notifications\":"<<Array(afterEnsure)<<",\"warm\":"<<warm.Json()<<",\"warm_numeric\":"<<warmNumeric.Json();
    if(galerkin){
      Mat fresh;FineMetadata freshMetadata;const std::string freshName=std::string(name)+"_fresh";PetscCall(CreateFine(&fresh,&freshMetadata,freshName.c_str()));Stencil freshStencil[2];PetscCall(Stencils(fresh,freshStencil));Outlet freshOutlet={2,freshStencil,tangent};std::string refusal;
      PetscCall(ExpectRefusal(freshOutlet,fresh,fine,outer,cl,3,"RC_PATTERN_CENTERLINE_FUTURE_FINE_P_REQUIRED",warmNumeric,events,&refusal));
      PetscCall(Checkpoint(directory,name,rank,ranks,"fresh_warm_refusal",refusal));out<<",\"fresh_warm_rejection\":"<<refusal;PetscCall(MatDestroy(&fresh));std::string freshOwnerCleanup;PetscCall(freshMetadata.Finish(&freshOwnerCleanup));out<<",\"fresh_metadata_owner_cleanup\":"<<freshOwnerCleanup;
    }else out<<",\"fresh_warm_rejection\":null,\"fresh_metadata_owner_cleanup\":null";
  }
  PetscCall(KSPDestroy(&outerKSP));PetscCall(CenterlinePCDestroy(&cl));PetscInt finalFineRefs;PetscCall(PetscObjectGetReference((PetscObject)fine,&finalFineRefs));
  PetscCheck(!outerKSP&&!cl&&finalFineRefs==1,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Final owner cleanup left a Mat/PC/KSP reference cycle");
  PetscCall(MatDestroy(&fine));std::string ownerCleanup;PetscCall(metadata.Finish(&ownerCleanup));
  out<<",\"final_fine_references\":"<<finalFineRefs<<",\"fine_handle_destroyed\":"<<(!fine?"true":"false")<<",\"metadata_owner_cleanup\":"<<ownerCleanup<<",\"owning_handles_destroyed\":true,\"passed\":true}\n";
  std::ostringstream path;path<<directory<<"/rank-"<<std::setw(6)<<std::setfill('0')<<rank<<'-'<<name<<"-result.json";PetscCall(Write(path.str(),out.str()));
  PetscFunctionReturn(PETSC_SUCCESS);
}
} // namespace cache_qual

int main(int argc,char **argv)
{
  PetscErrorCode code=PetscInitialize(&argc,&argv,nullptr,"Bounded project coarse-cache API qualifier\n");if(code)return (int)code;
  char directory[PETSC_MAX_PATH_LEN];PetscBool set;PetscMPIInt rank,ranks;
  PetscCall(PetscOptionsGetString(nullptr,nullptr,"-qual_output_dir",directory,sizeof(directory),&set));PetscCheck(set,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONG,"-qual_output_dir requires a fresh prepared directory");
  PetscCallMPI(MPI_Comm_size(PETSC_COMM_WORLD,&ranks));PetscCheck(ranks==1||ranks==2||ranks==4,PETSC_COMM_WORLD,PETSC_ERR_ARG_OUTOFRANGE,"Only bounded P1/2/4 cache qualification is allowed");
  PetscCall(PetscLogDefaultBegin());cache_qual::Events events;PetscCall(events.Init());
  PetscCallMPI(MPI_Comm_rank(PETSC_COMM_WORLD,&rank));PetscCall(cache_qual::ObserverPreflight(directory,rank,ranks,events));
  PetscCall(cache_qual::RunCase("ptap_shared",PETSC_TRUE,0,directory,events));
  PetscCall(cache_qual::RunCase("ptap_alias",PETSC_TRUE,1,directory,events));
  PetscCall(cache_qual::RunCase("ptap_independent_post",PETSC_TRUE,2,directory,events));
  PetscCall(cache_qual::RunCase("physical_shared",PETSC_FALSE,0,directory,events));
  PetscCall(PetscLogStagePop());PetscCall(PetscPrintf(PETSC_COMM_WORLD,"COARSE_CACHE_QUALIFIER_COMPLETE cache_api_only=1 geometry=0 PDE=0 performance=0\n"));
  return (int)PetscFinalize();
}
