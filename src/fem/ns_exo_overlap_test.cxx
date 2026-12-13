static char help[] = "Incompressible NS FEM on an Exodus tet mesh with velocity inlet and pressure outlet.\n\
  Extra: -mesh_fine_overlap / -mesh_coarse_overlap / -mesh_coarse_repart none|parmetis|wrap\n\
         -mesh_coarse / -mesh_repart_both / -mesh_interp_probe / -mesh_coarse_skip_bc\n\
         -centerline <graph.txt> / -centerline_setup_only\n\
  Probe VTK: part_level_*.vtu (rank, owned cells), overlap_level_*.vtu (owned=1/halo=0, includes halo),\n\
         bc_cell/bc_vert_level_*.vtu (bcClass 1=wall 2=inlet 3=outlet) and xfer_*.vtu (|u| after restrict/prolong).\n\
  -bc_config file : boundary.json with Exodus field names, side sets and boundary data\n\
  -coarse_factor_solver mumps|petsc_default : centerline coarse factor selection\n\n"
"  -bc_field_sampling (auto|node|idw2) : non-node Exodus field sampling\n  -centerline_search (bvh|bin24) : centerline transfer segment search\n  -centerline_velocity_basis (nodal|segment) : centerline velocity transfer basis\n";

#include "bc_data.hxx"
#include "mesh_serial.hxx"
#include "bc_config.hxx"
#include "solver_options.hxx"
#include "centerline_pc.hxx"
#include "mesh_transfer.hxx"
#include "mesh_cache.hxx"

#include <petscdmplex.h>
#include <petsc/private/dmpleximpl.h>
#include <petscpartitioner.h>
#include <petscsf.h>
#include <petscsnes.h>
#include <petscts.h>
#include <petscds.h>
#include <petscfe.h>
#include <petscviewer.h>
#include <petsclog.h>

#include "bench_ijacobian_stages.hxx"
#include "wk_rc_graph_preallocation.hxx"

#include <algorithm>
#include <cctype>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>
#include <sys/resource.h>
#include <cstdio>
#include <unistd.h>
#include "vtkhdf_export.h"
#include "dump_layout.h"

typedef struct {
  DM       dm;
  SNES     snes;
  char     outdir[PETSC_MAX_PATH_LEN];
  char     prefix[PETSC_MAX_PATH_LEN];
  PetscInt kspInterval;
  PetscInt snesInterval;
  PetscInt tsInterval;
} VtkMonitorCtx;

static PetscErrorCode VtkMonitorEnsureDir(const char *dir)
{
  PetscMPIInt rank;
  PetscBool   exists = PETSC_FALSE;

  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(PETSC_COMM_WORLD, &rank));
  /* Only one rank may create the directory: every rank testing and then creating it
     races, and the losers fail the VTU write with PETSC_ERR_FILE_UNEXPECTED. */
  if (rank == 0) {
    PetscCall(PetscTestDirectory(dir, 'w', &exists));
    if (!exists) {
      PetscErrorCode ierr = PetscMkdir(dir);
      if (ierr) { /* a concurrent writer may have won the race */
        PetscCall(PetscTestDirectory(dir, 'w', &exists));
        if (!exists) PetscCall(PetscMkdir(dir));
      }
    }
  }
  PetscCallMPI(MPI_Barrier(PETSC_COMM_WORLD));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Overlap cells are point-SF leaves. PETSc VTU writes them unless "vtk"=1, and
   FEM residual/Jacobian skip only the "ghost" label (FV convention). Mark both
   so partition halos are neither plotted nor assembled onto owned interface
   DOFs. */
static PetscErrorCode DMPlexMarkOwnedCellsForVTK(DM dm)
{
  PetscSF         sf = NULL;
  DMLabel         vtk, ghost;
  PetscInt        pStart, pEnd, cStart, cEnd, c, nleaves = 0, i;
  const PetscInt *ilocal = NULL;
  PetscInt       *isLeaf;

  PetscFunctionBegin;
  PetscCall(DMRemoveLabel(dm, "vtk", NULL));
  PetscCall(DMRemoveLabel(dm, "ghost", NULL));
  PetscCall(DMCreateLabel(dm, "vtk"));
  PetscCall(DMCreateLabel(dm, "ghost"));
  PetscCall(DMGetLabel(dm, "vtk", &vtk));
  PetscCall(DMGetLabel(dm, "ghost", &ghost));
  PetscCall(DMPlexGetChart(dm, &pStart, &pEnd));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  PetscCall(PetscCalloc1(PetscMax(pEnd - pStart, (PetscInt)0), &isLeaf));
  PetscCall(DMGetPointSF(dm, &sf));
  if (sf) PetscCall(PetscSFGetGraph(sf, NULL, &nleaves, &ilocal, NULL));
  if (nleaves < 0) nleaves = 0;
  for (i = 0; i < nleaves; ++i) {
    const PetscInt p = ilocal ? ilocal[i] : i;

    if (p < pStart || p >= pEnd) continue;
    isLeaf[p - pStart] = 1;
    PetscCall(DMLabelSetValue(ghost, p, 1));
  }
  for (c = cStart; c < cEnd; ++c) {
    if (!isLeaf[c - pStart]) PetscCall(DMLabelSetValue(vtk, c, 1));
  }
  PetscCall(PetscFree(isLeaf));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode VtkViewSolution(Vec x, const char *filename, PetscInt step, PetscReal time)
{
  PetscViewer viewer;
  DM          dm;

  PetscFunctionBegin;
  PetscCall(VecGetDM(x, &dm));
  if (dm) PetscCall(DMSetOutputSequenceNumber(dm, step, time));
  PetscCall(PetscViewerVTKOpen(PetscObjectComm((PetscObject)x), filename, FILE_MODE_WRITE, &viewer));
  PetscCall(PetscViewerPushFormat(viewer, PETSC_VIEWER_VTK_VTU));
  PetscCall(VecView(x, viewer));
  PetscCall(PetscViewerPopFormat(viewer));
  PetscCall(PetscViewerDestroy(&viewer));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode VtkMonitorWriteSolution(MPI_Comm comm, Vec x, VtkMonitorCtx *mctx, PetscInt snesIter, PetscInt kspIter, PetscBool finalStep)
{
  char filename[PETSC_MAX_PATH_LEN];

  PetscFunctionBegin;
  (void)comm;
  if (finalStep) {
    PetscCall(PetscSNPrintf(filename, sizeof(filename), "%s/%ssnes_%04" PetscInt_FMT "_final.vtu", mctx->outdir, mctx->prefix, snesIter));
  } else {
    PetscCall(PetscSNPrintf(filename, sizeof(filename), "%s/%ssnes_%04" PetscInt_FMT "_ksp_%04" PetscInt_FMT ".vtu", mctx->outdir, mctx->prefix, snesIter, kspIter));
  }
  PetscCall(VtkViewSolution(x, filename, snesIter, 0.0));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode KSPMonitorWriteVTK(KSP ksp, PetscInt iter, PetscReal rnorm, void *ctx)
{
  VtkMonitorCtx *mctx = (VtkMonitorCtx *)ctx;
  Vec            x;
  PetscInt       snesIter = 0;
  MPI_Comm       comm;

  PetscFunctionBegin;
  if (mctx->kspInterval <= 0) PetscFunctionReturn(PETSC_SUCCESS);
  if ((iter % mctx->kspInterval) != 0) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(KSPBuildSolution(ksp, NULL, &x));
  PetscCall(PetscObjectGetComm((PetscObject)ksp, &comm));
  if (mctx->snes) PetscCall(SNESGetIterationNumber(mctx->snes, &snesIter));
  PetscCall(VtkMonitorWriteSolution(comm, x, mctx, snesIter, iter, PETSC_FALSE));
  PetscCall(PetscPrintf(comm, "SNES %" PetscInt_FMT " KSP %" PetscInt_FMT " rnorm %g -> %s/%ssnes_%04" PetscInt_FMT "_ksp_%04" PetscInt_FMT ".vtu\n", snesIter, iter, (double)rnorm, mctx->outdir, mctx->prefix, snesIter, iter));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode VtkMonitorWriteTsSolution(Vec x, VtkMonitorCtx *mctx, PetscInt step, PetscReal time)
{
  char filename[PETSC_MAX_PATH_LEN];

  PetscFunctionBegin;
  PetscCall(PetscSNPrintf(filename, sizeof(filename), "%s/%sts_%04" PetscInt_FMT ".vtu", mctx->outdir, mctx->prefix, step));
  PetscCall(VtkViewSolution(x, filename, step, time));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode TSMonitorWriteVTK(TS ts, PetscInt step, PetscReal time, Vec u, void *ctx)
{
  VtkMonitorCtx *mctx = (VtkMonitorCtx *)ctx;
  MPI_Comm       comm;

  PetscFunctionBegin;
  if (mctx->tsInterval <= 0) PetscFunctionReturn(PETSC_SUCCESS);
  if ((step % mctx->tsInterval) != 0) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscObjectGetComm((PetscObject)ts, &comm));
  PetscCall(VtkMonitorWriteTsSolution(u, mctx, step, time));
  PetscCall(PetscPrintf(comm, "TS %" PetscInt_FMT " time %g -> %s/%sts_%04" PetscInt_FMT ".vtu\n", step, (double)time, mctx->outdir, mctx->prefix, step));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode SNESMonitorWriteVTK(SNES snes, PetscInt iter, PetscReal fnorm, void *ctx)
{
  VtkMonitorCtx *mctx = (VtkMonitorCtx *)ctx;
  Vec            x;
  MPI_Comm       comm;

  PetscFunctionBegin;
  if (mctx->snesInterval <= 0) PetscFunctionReturn(PETSC_SUCCESS);
  if ((iter % mctx->snesInterval) != 0) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(SNESGetSolution(snes, &x));
  PetscCall(PetscObjectGetComm((PetscObject)snes, &comm));
  PetscCall(VtkMonitorWriteSolution(comm, x, mctx, iter, -1, PETSC_TRUE));
  PetscCall(PetscPrintf(comm, "SNES %" PetscInt_FMT " accepted fnorm %g -> %s/%ssnes_%04" PetscInt_FMT "_final.vtu\n", iter, (double)fnorm, mctx->outdir, mctx->prefix, iter));
  PetscFunctionReturn(PETSC_SUCCESS);
}

typedef enum {
  PHYS_NS        = 0,
  PHYS_STEADY_NS = 1
} PhysicsType;

typedef enum {
  OUTLET_BC_TRACTION  = 0,
  OUTLET_BC_DIRICHLET = 1,
  OUTLET_BC_RC        = 2,
  OUTLET_BC_RCR       = 3,
  OUTLET_BC_RCRL      = 4
} OutletBcType;

enum BenchPhase { BENCH_OFF, BENCH_SETUP, BENCH_LINEAR, BENCH_TRANSIENT, BENCH_MESH };
enum BenchComposition { BENCH_ADDITIVE, BENCH_MULTIPLICATIVE, BENCH_COMPARE };

struct WkStencil {
  std::vector<PetscInt> localDofs, globalDofs;
  std::vector<PetscScalar> localWeights, globalWeights;
  PetscMPIInt firstOwned, ownedCount;
};

typedef struct {
  PetscInt   n;
  PetscBool  allocated;
  PetscBool  havePrev;
  PetscBool  pd0Set;
  PetscReal  pd0;
  char       pdFile[PETSC_MAX_PATH_LEN];
  PetscReal  pv;
  PetscReal *Rp, *Rd, *C, *L, *Pv;
  PetscReal *area, *centroid, *navg;
  PetscReal *Q, *dQdt, *P, *Pd;
  PetscReal *Pd_commit, *Pd_commit_prev;
  WkStencil *stencil;
  PetscReal *tangent;
} WkOutlet;

typedef struct {
  PetscReal    G[9];
  PetscReal    tau_m;
  PetscReal    tau_c;
  PetscReal    dtau_m[3];
  PetscReal    dtau_c[3];
  PetscScalar  vel[3];
  PetscReal    R[3];
  PetscBool    transient;
} StabState;

typedef struct {
  BcData             *bc;
  const BcConfig     *boundary;
  DM                  dm;
  PhysicsType         physics;
  OutletBcType        outletBc;
  PetscBool           work6Coarsening;
  PetscBool           wkConsistentJacobian, wkConsistentJacobianSet;
  PetscBool           checkJacobianDirection;
  PetscBool           ddconfMms, ddconfTransferCheck, ddconfPressureNullspaceCheck;
  WkOutlet            wk;
  TS                  ts;
  PetscReal           nu;
  PetscReal           Reynolds;
  PetscReal           dt;
  PetscReal           inletScale;
  PetscReal           ddconfMmsPressureDrop;
  PetscReal           hCell;
  PetscBool           stabilization;
  PetscBool           stabFreezeTau;
  PetscBool    vtkMonitor;
  PetscInt     vtkMonitorKspInterval;
  PetscInt     vtkMonitorSnesInterval;
  PetscInt     vtkMonitorTsInterval;
  PetscBool    meshCoarsenOnly;
  PetscBool    meshCoarsenSerialFirst;
  PetscBool    meshInterpProbe;
  PetscBool    meshRepartBoth;
  PetscBool    meshCoarseSkipBc;
  PetscInt     parmmgCoarsenLevels;
  PetscInt     meshFineOverlap;
  PetscInt     meshCoarseOverlap;
  char         meshCoarseRepart[32];
  char         meshfile[PETSC_MAX_PATH_LEN];
  char         meshCacheWrite[PETSC_MAX_PATH_LEN];
  char         meshCacheRead[PETSC_MAX_PATH_LEN];
  char         bcSourceMesh[PETSC_MAX_PATH_LEN];
  char         meshCoarseFile[PETSC_MAX_PATH_LEN];
  char         centerlineFile[PETSC_MAX_PATH_LEN];
  PetscBool    centerlineSetupOnly;
  CenterlinePC *centerlinePC;
  char         vtkMonitorDir[PETSC_MAX_PATH_LEN];
  char         vtkMonitorPrefix[PETSC_MAX_PATH_LEN];
  char         meshHierarchyVtkDir[PETSC_MAX_PATH_LEN];
  PetscLogDouble tSolve;
  PetscLogDouble tLast;
  BenchPhase     benchPhase;
  BenchComposition benchComposition;
  PetscBool      benchMultiplicative;
  PetscInt       benchCycle; // -1 retains the original composition path
  BenchmarkCyclePC *benchCyclePC; // borrowed from the explicit-cycle KSP shell
  PetscLogDouble benchKspStart;
  PetscInt       benchKspCount;
  PetscBool      benchFailed;
  PetscBool      benchIJacobianStages;
  PetscInt       benchIJacobianStageCalls, benchIJacobianStageCount;
  PetscBool      wkRcPreallocateGraph;
  PetscInt       wkRcGraphCalls;
  char           benchSnapshotDir[PETSC_MAX_PATH_LEN], benchFineLayout[17];
  PetscInt       benchSnapshotSteps[16], benchSnapshotCount, benchLastSnapshot;
  PetscReal      benchJacobianTime, benchJacobianShift;
  PetscBool      benchReplay;
  char           benchErrorDir[PETSC_MAX_PATH_LEN], benchErrorGraph[PETSC_MAX_PATH_LEN];
  char           benchCorrectionDir[PETSC_MAX_PATH_LEN];
  char           checkpointDir[PETSC_MAX_PATH_LEN], restartFrom[PETSC_MAX_PATH_LEN];
  char           vtkhdfFile[PETSC_MAX_PATH_LEN];
  char           dumpLayoutDir[PETSC_MAX_PATH_LEN];
  char           dumpRefVtu[PETSC_MAX_PATH_LEN], dumpRefCkpt[PETSC_MAX_PATH_LEN];
  char           watchFile[PETSC_MAX_PATH_LEN], watchVtkDir[PETSC_MAX_PATH_LEN];
  PetscInt       checkpointEvery, checkpointKeep;
} AppCtx;

static PetscErrorCode WriteSolutionCheckpoint(AppCtx *user, Vec u, PetscInt step, PetscReal ptime);
static PetscErrorCode WatchCookieDump(AppCtx *user, Vec u, PetscInt step, PetscReal ptime);

static AppCtx *g_app = NULL;

/* Only a short synchronous call borrows the TS/SNES/KSP and CenterlinePC
   owners. No handler or solver reference is composed onto a matrix. */
struct WkPatternContext {
  AppCtx *user = nullptr;
  fine_pattern_pc::Plan *outer = nullptr;
  CenterlineFinePatternPlan *centerline = nullptr;
  fine_pattern_pc::Summary outerSummary;
  CenterlineFinePatternSummary centerlineSummary = {};
  ~WkPatternContext()
  {
    (void)fine_pattern_pc::Destroy(&outer);
    (void)CenterlinePCDestroyFinePatternPlan(&centerline);
  }
};

static PetscErrorCode WkPatternPreflight(const wk_rc_graph::PatternChange &change, void *opaque)
{
  auto *context = static_cast<WkPatternContext *>(opaque);
  AppCtx *user = context->user;
  MPI_Comm comm = PetscObjectComm((PetscObject)change.matrix);
  std::vector<PC> pcs;
  fine_pattern_pc::Policy policy;
  PetscInt bad = 0;

  PetscFunctionBegin;
  PetscCheck(user && !context->outer && !context->centerline, comm, PETSC_ERR_ARG_WRONGSTATE, "RC production pattern context is invalid or already prepared");
  if (user->ts) {
    SNES snes;
    KSP ksp;
    PC pc;
    PetscBool hasA, hasP;
    PetscCall(TSGetSNES(user->ts, &snes));
    PetscCall(SNESGetKSP(snes, &ksp));
    PetscCall(KSPGetOperatorsSet(ksp, &hasA, &hasP));
    if (hasA != hasP) bad = 1;
    PetscCall(KSPGetPC(ksp, &pc));
    pcs.push_back(pc);
    PetscBool shell;
    PetscCall(PetscObjectTypeCompare((PetscObject)pc, PCSHELL, &shell));
    if (user->benchCyclePC && !shell) bad = 1;
    if (shell) {
      void *shellContext = nullptr;
      PetscCall(PCShellGetContext(pc, &shellContext));
      // A wrapped local solver may retain the old fine matrix independently
      // of the shell's A/P. Register each known owner exactly once.
      if (user->benchCyclePC && shellContext == user->benchCyclePC) {
        PC inner = nullptr;
        PetscCall(BenchmarkCycleGetFinePatternLocal(user->benchCyclePC, user->centerlinePC, &inner));
        if (!inner) bad = 1;
        else {
          policy.allow_project_shell = PETSC_TRUE;
          // With a coarse space the verified alias is handled by its own plan.
          if (!user->centerlinePC) pcs.push_back(inner);
        }
      } else if (!user->benchCyclePC && user->centerlinePC && shellContext == user->centerlinePC) {
        policy.allow_project_shell = PETSC_TRUE;
      } else bad = 1;
    }
  }
  PetscCall(fine_pattern_pc::CollectiveSupported(comm, bad, "partial outer operators or unknown shell owner registry"));
  // Both plans are complete before either component performs any setter.
  PetscCall(fine_pattern_pc::Prepare(pcs, change.matrix, policy, &context->outer));
  if (user->centerlinePC) PetscCall(CenterlinePCPrepareFinePatternChange(user->centerlinePC, change.matrix, &context->centerline));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WkPatternCommit(const wk_rc_graph::PatternChange &change, void *opaque)
{
  auto *context = static_cast<WkPatternContext *>(opaque);
  PetscFunctionBegin;
  PetscCall(fine_pattern_pc::Commit(context->outer, &context->outerSummary));
  if (context->centerline) PetscCall(CenterlinePCCommitFinePatternChange(context->centerline, &context->centerlineSummary));
  const auto &a = context->outerSummary;
  const auto &b = context->centerlineSummary;
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)change.matrix), "BENCH rc_graph_solver_notification callback=%" PetscInt_FMT " matrix=%s outer_seen=%" PetscInt_FMT " outer_matched=%" PetscInt_FMT " outer_invalidated=%" PetscInt_FMT " outer_asm_domains=%" PetscInt_FMT " inner_post_seen=%" PetscInt_FMT " inner_post_matched=%" PetscInt_FMT " inner_post_invalidated=%" PetscInt_FMT " inner_post_asm_domains=%" PetscInt_FMT " galerkin_product_matched=%d galerkin_product_dropped=%d galerkin_rebuild_pending=%d coarse_ksp_preserved=%d coarse_vectors_preserved=%d physical_coarse_retained=%d scope=rank_local_known_registry\n", change.callback, change.role, a.unique_pcs, a.matched, a.invalidated, a.asm_domains_verified, b.unique_pcs, b.matched, b.invalidated, b.asm_domains_verified, (int)b.galerkin_product_matched, (int)b.galerkin_product_dropped, (int)b.galerkin_rebuild_pending, (int)b.coarse_ksp_preserved, (int)b.coarse_vectors_preserved, (int)b.physical_coarse_retained));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WkPatternCleanup(void *opaque)
{
  auto *context = static_cast<WkPatternContext *>(opaque);
  PetscFunctionBegin;
  const PetscErrorCode outerError = fine_pattern_pc::Destroy(&context->outer);
  const PetscErrorCode innerError = CenterlinePCDestroyFinePatternPlan(&context->centerline);
  PetscCall(outerError);
  PetscCall(innerError);
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Independent unit-box manufactured solution for the opt-in E0 experiment.
   u=(y(1-y)z(1-z),0,0), p=drop*(1-x) has div(u)=0 and (u.grad)u=0.
   For f1=nu grad(u)-p I, -div(f1)=(2 nu [y(1-y)+z(1-z)]-drop) e_x.
   The x=1 natural traction is exactly zero; the other four walls are no-slip. */
static PetscErrorCode DdconfExactVelocity(PetscInt dim, PetscReal, const PetscReal x[], PetscInt Nc, PetscScalar value[], void *)
{
  PetscFunctionBeginUser;
  for (PetscInt c = 0; c < Nc; ++c) value[c] = 0.0;
  PetscCheck(dim == 3 && Nc == 3, PETSC_COMM_SELF, PETSC_ERR_SUP, "DDCONF MMS requires 3D velocity");
  value[0] = x[1] * (1.0 - x[1]) * x[2] * (1.0 - x[2]);
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode DdconfExactPressure(PetscInt, PetscReal, const PetscReal x[], PetscInt Nc, PetscScalar value[], void *ctx)
{
  PetscFunctionBeginUser;
  for (PetscInt c = 0; c < Nc; ++c) value[c] = 0.0;
  if (ctx) value[0] = *static_cast<PetscReal *>(ctx) * (1.0 - x[0]);
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscBool WkEnabled(const AppCtx *user)
{
  return (user && (user->outletBc == OUTLET_BC_RC || user->outletBc == OUTLET_BC_RCR || user->outletBc == OUTLET_BC_RCRL)) ? PETSC_TRUE : PETSC_FALSE;
}

static const char *WkTypeName(OutletBcType t)
{
  switch (t) {
  case OUTLET_BC_DIRICHLET:
    return "dirichlet";
  case OUTLET_BC_RC:
    return "rc";
  case OUTLET_BC_RCR:
    return "rcr";
  case OUTLET_BC_RCRL:
    return "rcrl";
  case OUTLET_BC_TRACTION:
  default:
    return "traction";
  }
}

static PetscErrorCode WkDestroy(WkOutlet *wk)
{
  PetscFunctionBegin;
  if (!wk || !wk->allocated) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscFree5(wk->Rp, wk->Rd, wk->C, wk->L, wk->Pv));
  PetscCall(PetscFree5(wk->area, wk->Q, wk->dQdt, wk->P, wk->Pd));
  PetscCall(PetscFree4(wk->Pd_commit, wk->Pd_commit_prev, wk->centroid, wk->navg));
  delete[] wk->stencil;
  wk->stencil = NULL;
  PetscCall(PetscFree(wk->tangent));
  wk->allocated = PETSC_FALSE;
  wk->n         = 0;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscInt WkNearestOutlet(const AppCtx *user, const PetscReal x[])
{
  const WkOutlet *wk = &user->wk;
  PetscInt        k, kbest = 0, dim = 3;
  PetscReal       dbest = PETSC_MAX_REAL;

  if (!wk->allocated || wk->n < 1) return 0;
  if (user->bc) dim = user->bc->dim;
  for (k = 0; k < wk->n; ++k) {
    PetscReal d2 = 0.0;
    PetscInt  d;

    for (d = 0; d < dim; ++d) {
      const PetscReal diff = x[d] - wk->centroid[k * 3 + d];
      d2 += diff * diff;
    }
    if (d2 < dbest) {
      dbest = d2;
      kbest = k;
    }
  }
  return kbest;
}

static PetscErrorCode WkFaceIsOwned(DM dm, PetscInt face, PetscBool *owned)
{
  DMLabel  ghost = NULL;
  PetscInt gval  = -1;

  PetscFunctionBegin;
  *owned = PETSC_TRUE;
  PetscCall(DMGetLabel(dm, "ghost", &ghost));
  if (ghost) {
    PetscCall(DMLabelGetValue(ghost, face, &gval));
    if (gval == 1) *owned = PETSC_FALSE;
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WkFaceOutward(DM dm, PetscInt face, PetscInt dim, PetscReal *area, PetscReal centroid[], PetscReal nout[])
{
  PetscInt        nsupp = 0, d;
  const PetscInt *supp  = NULL;
  PetscReal       n[3] = {0.0, 0.0, 0.0}, cc[3] = {0.0, 0.0, 0.0}, c[3] = {0.0, 0.0, 0.0}, a = 0.0, flip = 0.0;

  PetscFunctionBegin;
  PetscCall(DMPlexComputeCellGeometryFVM(dm, face, &a, c, n));
  PetscCall(DMPlexGetSupportSize(dm, face, &nsupp));
  if (nsupp >= 1) {
    PetscCall(DMPlexGetSupport(dm, face, &supp));
    PetscCall(DMPlexComputeCellGeometryFVM(dm, supp[0], NULL, cc, NULL));
    for (d = 0; d < dim; ++d) flip += (c[d] - cc[d]) * n[d];
    if (flip < 0.0) {
      for (d = 0; d < dim; ++d) n[d] = -n[d];
    }
  }
  if (area) *area = a;
  for (d = 0; d < dim; ++d) {
    if (centroid) centroid[d] = c[d];
    if (nout) nout[d] = n[d];
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Face-mean velocity for Q = u_mean · n * area. P1: vertex mean (exact for linear
   triangles). P2: 3-midpoint rule on edges (exact for quadratics); 2D Simpson. */
static PetscErrorCode WkFaceAverageVelocity(DM dm, const PetscScalar *arr, PetscInt face, PetscInt dim, PetscScalar u[])
{
  PetscSection section = NULL;
  PetscInt    *closure = NULL, nclosure = 0;
  PetscInt     vStart = 0, vEnd = 0, eStart = 0, eEnd = 0, nVert = 0, nEdge = 0, i, d;
  PetscScalar  uVert[3] = {0.0, 0.0, 0.0}, uEdge[3] = {0.0, 0.0, 0.0};

  PetscFunctionBegin;
  for (d = 0; d < dim; ++d) u[d] = 0.0;
  if (!arr) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(DMGetLocalSection(dm, &section));
  PetscCall(DMPlexGetDepthStratum(dm, 0, &vStart, &vEnd));
  PetscCall(DMPlexGetDepthStratum(dm, 1, &eStart, &eEnd));
  PetscCall(DMPlexGetTransitiveClosure(dm, face, PETSC_TRUE, &nclosure, &closure));
  for (i = 0; i < 2 * nclosure; i += 2) {
    const PetscInt p = closure[i];
    PetscInt       off;
    PetscScalar   *acc;
    PetscInt      *cnt;

    if (p >= vStart && p < vEnd) {
      acc = uVert;
      cnt = &nVert;
    } else if (p >= eStart && p < eEnd) {
      acc = uEdge;
      cnt = &nEdge;
    } else continue;
    {
      PetscInt fdof = 0;

      PetscCall(PetscSectionGetFieldDof(section, p, 0, &fdof));
      if (fdof < dim) continue;
    }
    PetscCall(PetscSectionGetFieldOffset(section, p, 0, &off));
    if (off < 0) continue;
    for (d = 0; d < dim; ++d) acc[d] += arr[off + d];
    ++(*cnt);
  }
  PetscCall(DMPlexRestoreTransitiveClosure(dm, face, PETSC_TRUE, &nclosure, &closure));
  if (nEdge > 0) {
    if (dim == 2 && nVert == 2) {
      for (d = 0; d < dim; ++d) u[d] = (uVert[d] + 4.0 * uEdge[d] / (PetscScalar)nEdge) / 6.0;
    } else {
      for (d = 0; d < dim; ++d) u[d] = uEdge[d] / (PetscScalar)nEdge;
    }
  } else if (nVert > 0) {
    for (d = 0; d < dim; ++d) u[d] = uVert[d] / (PetscScalar)nVert;
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WkForEachOwnedFace(DM dm, PetscInt outletId, PetscErrorCode (*fn)(DM, PetscInt, PetscInt, void *), void *ctx)
{
  DMLabel        label;
  IS             is = NULL;
  const PetscInt *faces;
  PetscInt       n = 0, i, fStart, fEnd, dim;

  PetscFunctionBegin;
  PetscCall(DMGetDimension(dm, &dim));
  PetscCall(DMGetLabel(dm, "Face Sets", &label));
  PetscCheck(label, PetscObjectComm((PetscObject)dm), PETSC_ERR_ARG_WRONG, "Mesh has no Face Sets label");
  PetscCall(DMPlexGetHeightStratum(dm, 1, &fStart, &fEnd));
  PetscCall(DMLabelGetStratumIS(label, outletId, &is));
  if (!is) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(ISGetLocalSize(is, &n));
  PetscCall(ISGetIndices(is, &faces));
  for (i = 0; i < n; ++i) {
    const PetscInt face = faces[i];
    PetscBool      owned;

    if (face < fStart || face >= fEnd) continue;
    PetscCall(WkFaceIsOwned(dm, face, &owned));
    if (!owned) continue;
    PetscCall((*fn)(dm, face, dim, ctx));
  }
  PetscCall(ISRestoreIndices(is, &faces));
  PetscCall(ISDestroy(&is));
  PetscFunctionReturn(PETSC_SUCCESS);
}

typedef struct {
  PetscScalar *weights;
  PetscInt     depth;
} WkFluxStencil;

/* Vertex averaging integrates P1 over a triangle. Edge midpoint averaging integrates P2. */
static PetscErrorCode WkStencilFace(DM dm, PetscInt face, PetscInt dim, void *ctx)
{
  auto        *stencil = static_cast<WkFluxStencil *>(ctx);
  PetscSection section;
  PetscInt     start, end, size, *closure = NULL, nodes = 0;
  PetscReal    area, normal[3];

  PetscFunctionBegin;
  PetscCall(WkFaceOutward(dm, face, dim, &area, NULL, normal));
  PetscCall(DMGetLocalSection(dm, &section));
  PetscCall(DMPlexGetDepthStratum(dm, stencil->depth, &start, &end));
  PetscCall(DMPlexGetTransitiveClosure(dm, face, PETSC_TRUE, &size, &closure));
  for (PetscInt i = 0; i < 2 * size; i += 2) {
    if (closure[i] >= start && closure[i] < end) ++nodes;
  }
  PetscCheck(nodes > 0, PETSC_COMM_SELF, PETSC_ERR_ARG_WRONGSTATE, "Windkessel face has no velocity nodes");
  for (PetscInt i = 0; i < 2 * size; i += 2) {
    const PetscInt point = closure[i];
    PetscInt       dof, offset;

    if (point < start || point >= end) continue;
    PetscCall(PetscSectionGetFieldDof(section, point, 0, &dof));
    PetscCheck(dof == dim, PETSC_COMM_SELF, PETSC_ERR_SUP, "Windkessel Jacobian needs nodal velocity at each flux quadrature point");
    PetscCall(PetscSectionGetFieldOffset(section, point, 0, &offset));
    for (PetscInt d = 0; d < dim; ++d) stencil->weights[offset + d] += area * normal[d] / nodes;
  }
  PetscCall(DMPlexRestoreTransitiveClosure(dm, face, PETSC_TRUE, &size, &closure));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WkBuildStencils(DM dm, AppCtx *user)
{
  WkOutlet   *wk = &user->wk;
  MPI_Comm    comm = PetscObjectComm((PetscObject)dm);
  PetscMPIInt rank, size;
  PetscInt    dim, degree, first, last, nloc;
  PetscObject field;
  PetscSpace  basis;
  Vec         local, global;
  const bool  automatic = !user->wkConsistentJacobianSet && user->physics == PHYS_NS &&
                          (user->outletBc == OUTLET_BC_RCR || user->outletBc == OUTLET_BC_RCRL);
  bool        supported;

  PetscFunctionBegin;
  if (!user->wkConsistentJacobian && !automatic) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(DMGetDimension(dm, &dim));
  PetscCall(DMGetField(dm, 0, NULL, &field));
  PetscCall(PetscFEGetBasisSpace((PetscFE)field, &basis));
  PetscCall(PetscSpaceGetDegree(basis, &degree, NULL));
  supported = user->physics == PHYS_NS && WkEnabled(user) && dim == 3 && (degree == 1 || degree == 2);
  PetscCheck(!user->wkConsistentJacobian || supported, comm, PETSC_ERR_SUP, "Consistent Windkessel outlet Jacobian requires transient 3D P1 or P2 velocity and an RC, RCR or RCRL outlet");
  if (!supported || (automatic && degree != 1)) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCallMPI(MPI_Comm_size(comm, &size));
  PetscCall(DMGetLocalVector(dm, &local));
  PetscCall(DMGetGlobalVector(dm, &global));
  PetscCall(VecGetLocalSize(local, &nloc));
  PetscCall(VecGetOwnershipRange(global, &first, &last));
  wk->stencil = new WkStencil[wk->n];
  PetscCall(PetscMalloc1(wk->n, &wk->tangent));
  std::vector<PetscMPIInt> counts(size), displs(size);
  std::vector<PetscInt> dofs;
  std::vector<PetscScalar> values;
  for (PetscInt k = 0; k < wk->n; ++k) {
    WkStencil &s = wk->stencil[k];
    PetscScalar *a;
    const PetscScalar *g;
    PetscMPIInt   count, total = 0;
    WkFluxStencil stencil = {NULL, degree - 1};

    PetscCall(VecZeroEntries(local));
    PetscCall(VecGetArray(local, &a));
    stencil.weights = a;
    PetscCall(WkForEachOwnedFace(dm, user->bc->outletIds[k], WkStencilFace, &stencil));
    for (PetscInt i = 0; i < nloc; ++i) {
      if (a[i] == 0.0) continue;
      s.localDofs.push_back(i);
      s.localWeights.push_back(a[i]);
    }
    PetscCall(VecRestoreArray(local, &a));
    PetscCall(VecZeroEntries(global));
    PetscCall(DMLocalToGlobalBegin(dm, local, ADD_VALUES, global));
    PetscCall(DMLocalToGlobalEnd(dm, local, ADD_VALUES, global));
    dofs.clear();
    values.clear();
    PetscCall(VecGetArrayRead(global, &g));
    for (PetscInt i = 0; i < last - first; ++i) {
      if (g[i] == 0.0) continue;
      dofs.push_back(first + i);
      values.push_back(g[i]);
    }
    PetscCall(VecRestoreArrayRead(global, &g));
    PetscCall(PetscMPIIntCast(dofs.size(), &count));
    PetscCallMPI(MPI_Allgather(&count, 1, MPI_INT, counts.data(), 1, MPI_INT, comm));
    for (PetscMPIInt p = 0; p < size; ++p) {
      displs[p] = total;
      total += counts[p];
    }
    s.firstOwned = displs[rank];
    s.ownedCount = count;
    s.globalDofs.resize(total);
    s.globalWeights.resize(total);
    PetscCallMPI(MPI_Allgatherv(dofs.data(), count, MPIU_INT, s.globalDofs.data(), counts.data(), displs.data(), MPIU_INT, comm));
    PetscCallMPI(MPI_Allgatherv(values.data(), count, MPIU_SCALAR, s.globalWeights.data(), counts.data(), displs.data(), MPIU_SCALAR, comm));
  }
  PetscCall(DMRestoreGlobalVector(dm, &global));
  PetscCall(DMRestoreLocalVector(dm, &local));
  PetscCall(PetscPrintf(comm, "Windkessel %s: using Face Set P%" PetscInt_FMT " flux/traction and consistent outlet Jacobian on %" PetscInt_FMT " outlets\n", WkTypeName(user->outletBc), degree, wk->n));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static void WkUpdateTangents(WkOutlet *wk, PetscReal dt, PetscReal shift)
{
  const PetscReal distalShift = (wk->havePrev ? 1.5 : 1.0) / dt;
  for (PetscInt k = 0; k < wk->n; ++k) {
    const PetscReal distal = wk->Rd[k] > 0.0 ? 1.0 / (1.0 / wk->Rd[k] + distalShift * PetscMax(wk->C[k], 0.0)) : 0.0;
    wk->tangent[k] = wk->Rp[k] + distal + shift * wk->L[k];
  }
}

static PetscErrorCode WkAddOutletJacobian(WkOutlet *wk, Mat J, const BenchIJacobianTrace &trace, const char *matrixRole, PetscBool preallocateGraph, PetscInt graphCallback, AppCtx *user)
{
  std::vector<PetscScalar> values;
  MPI_Comm comm = MPI_COMM_NULL;
  PetscLogDouble stageStart = 0.0;

  PetscFunctionBegin;
  if (preallocateGraph) {
    WkPatternContext context;
    context.user = user;
    const wk_rc_graph::PatternChangeHandler handler = {"ns_exo_outer_inner_post_galerkin_v1", &context, WkPatternPreflight, WkPatternCommit, WkPatternCleanup};
    PetscCall(wk_rc_graph::Ensure(wk, J, graphCallback, matrixRole, &handler));
    PetscCall(BenchIJacobianMatrixInfo(trace, J, "after_rc_graph_preallocation", matrixRole));
  }
  if (trace.active) {
    PetscCall(PetscObjectGetComm((PetscObject)J, &comm));
    PetscCall(BenchIJacobianStageBegin(trace, comm, "rc_insert", matrixRole, &stageStart));
  }
  PetscCall(MatSetOption(J, MAT_NEW_NONZERO_ALLOCATION_ERR, PETSC_FALSE));
  for (PetscInt k = 0; k < wk->n; ++k) {
    const WkStencil &s = wk->stencil[k];
    if (!s.ownedCount || wk->tangent[k] == 0.0) continue;
    const PetscInt count = (PetscInt)s.globalDofs.size();
    values.resize(count);
    for (PetscMPIInt row = s.firstOwned; row < s.firstOwned + s.ownedCount; ++row) {
      const PetscScalar scale = wk->tangent[k] * s.globalWeights[row];
      for (PetscInt j = 0; j < count; ++j) values[j] = scale * s.globalWeights[j];
      PetscCall(MatSetValues(J, 1, &s.globalDofs[row], count, s.globalDofs.data(), values.data(), ADD_VALUES));
    }
  }
  if (trace.active) {
    PetscCall(BenchIJacobianStageEnd(trace, comm, "rc_insert", matrixRole, stageStart));
    PetscCall(BenchIJacobianStageBegin(trace, comm, "rc_assembly", matrixRole, &stageStart));
  }
  PetscCall(MatAssemblyBegin(J, MAT_FINAL_ASSEMBLY));
  PetscCall(MatAssemblyEnd(J, MAT_FINAL_ASSEMBLY));
  if (trace.active) {
    PetscCall(BenchIJacobianStageEnd(trace, comm, "rc_assembly", matrixRole, stageStart));
    PetscCall(BenchIJacobianMatrixInfo(trace, J, "after_rc_assembly", matrixRole));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

typedef struct {
  PetscReal area, aC[3], aN[3];
} WkGeomAcc;

static PetscErrorCode WkGeomFace(DM dm, PetscInt face, PetscInt dim, void *ctx)
{
  WkGeomAcc *acc = (WkGeomAcc *)ctx;
  PetscReal  area = 0.0, c[3] = {0.0, 0.0, 0.0}, n[3] = {0.0, 0.0, 0.0};
  PetscInt   d;

  PetscFunctionBegin;
  PetscCall(WkFaceOutward(dm, face, dim, &area, c, n));
  acc->area += area;
  for (d = 0; d < dim; ++d) {
    acc->aC[d] += area * c[d];
    acc->aN[d] += area * n[d];
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

typedef struct {
  const PetscScalar *u, *ut;
  PetscReal          Q, dQdt;
} WkFlowAcc;

static PetscErrorCode WkFlowFace(DM dm, PetscInt face, PetscInt dim, void *ctx)
{
  WkFlowAcc   *acc = (WkFlowAcc *)ctx;
  PetscReal    area = 0.0, c[3] = {0.0, 0.0, 0.0}, n[3] = {0.0, 0.0, 0.0};
  PetscScalar  vel[3] = {0.0, 0.0, 0.0}, vt[3] = {0.0, 0.0, 0.0};
  PetscInt     d;

  PetscFunctionBegin;
  PetscCall(WkFaceOutward(dm, face, dim, &area, c, n));
  PetscCall(WkFaceAverageVelocity(dm, acc->u, face, dim, vel));
  for (d = 0; d < dim; ++d) acc->Q += PetscRealPart(vel[d]) * n[d] * area;
  if (acc->ut) {
    PetscCall(WkFaceAverageVelocity(dm, acc->ut, face, dim, vt));
    for (d = 0; d < dim; ++d) acc->dQdt += PetscRealPart(vt[d]) * n[d] * area;
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WkComputeFlow(DM dm, Vec locX, Vec locX_t, PetscInt outletId, PetscReal *Q, PetscReal *dQdt)
{
  WkFlowAcc          acc;
  const PetscScalar *u = NULL, *ut = NULL;
  MPI_Comm           comm;
  PetscReal          loc[2], glob[2];

  PetscFunctionBegin;
  acc.Q    = 0.0;
  acc.dQdt = 0.0;
  acc.u    = NULL;
  acc.ut   = NULL;
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  if (locX) {
    PetscCall(VecGetArrayRead(locX, &u));
    acc.u = u;
  }
  if (locX_t) {
    PetscCall(VecGetArrayRead(locX_t, &ut));
    acc.ut = ut;
  }
  PetscCall(WkForEachOwnedFace(dm, outletId, WkFlowFace, &acc));
  if (locX) PetscCall(VecRestoreArrayRead(locX, &u));
  if (locX_t) PetscCall(VecRestoreArrayRead(locX_t, &ut));
  loc[0] = acc.Q;
  loc[1] = acc.dQdt;
  PetscCallMPI(MPIU_Allreduce(loc, glob, 2, MPIU_REAL, MPI_SUM, comm));
  if (Q) *Q = glob[0];
  if (dQdt) *dQdt = glob[1];
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WkUpdateFromLocal(DM dm, Vec locX, Vec locX_t, AppCtx *user)
{
  WkOutlet *wk = &user->wk;
  BcData   *bc = user->bc;
  PetscReal dt = user->dt;
  PetscBool transient, bdf2;
  PetscInt  k;

  PetscFunctionBegin;
  if (!WkEnabled(user) || !wk->allocated) PetscFunctionReturn(PETSC_SUCCESS);
  if (user->ts) PetscCall(TSGetTimeStep(user->ts, &dt));
  transient = (PetscBool)(user->physics == PHYS_NS && locX_t && dt > 0.0);
  bdf2      = (PetscBool)(transient && wk->havePrev);
  for (k = 0; k < wk->n; ++k) {
    PetscReal Q = 0.0, dQdt = 0.0, Pd = 0.0, Pv, Rd, C, Rp, L;

    PetscCall(WkComputeFlow(dm, locX, locX_t, bc->outletIds[k], &Q, &dQdt));
    if (!transient) dQdt = 0.0;
    Rp = wk->Rp[k];
    Rd = wk->Rd[k];
    C  = wk->C[k];
    L  = wk->L[k];
    Pv = wk->Pv[k];
    if (!transient) {
      /* Steady: C dPd/dt = 0, L dQ/dt = 0 */
      Pd = Pv + Rd * Q;
    } else if (Rd <= 0.0) {
      Pd = Pv;
    } else if (C <= 0.0) {
      Pd = Pv + Rd * Q;
    } else if (bdf2) {
      const PetscReal shift = 1.5 * C / dt;
      const PetscReal den   = shift + 1.0 / Rd;
      const PetscReal rhs   = Q + Pv / Rd + (C / dt) * (2.0 * wk->Pd_commit[k] - 0.5 * wk->Pd_commit_prev[k]);
      Pd                    = rhs / den;
    } else {
      const PetscReal shift = C / dt;
      const PetscReal den   = shift + 1.0 / Rd;
      const PetscReal rhs   = Q + Pv / Rd + shift * wk->Pd_commit[k];
      Pd                    = rhs / den;
    }
    wk->Q[k]    = Q;
    wk->dQdt[k] = dQdt;
    wk->Pd[k]   = Pd;
    wk->P[k]    = Rp * Q + L * dQdt + Pd;
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WkCommit(AppCtx *user)
{
  WkOutlet *wk = &user->wk;
  PetscInt  k;

  PetscFunctionBegin;
  if (!WkEnabled(user) || !wk->allocated) PetscFunctionReturn(PETSC_SUCCESS);
  for (k = 0; k < wk->n; ++k) {
    wk->Pd_commit_prev[k] = wk->Pd_commit[k];
    wk->Pd_commit[k]      = wk->Pd[k];
  }
  wk->havePrev = PETSC_TRUE;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WkPrintState(MPI_Comm comm, const AppCtx *user, const char *when)
{
  const WkOutlet *wk = &user->wk;
  PetscInt        k;

  PetscFunctionBegin;
  if (!WkEnabled(user) || !wk->allocated) PetscFunctionReturn(PETSC_SUCCESS);
  for (k = 0; k < wk->n; ++k) {
    PetscCall(PetscPrintf(comm, "WK %s outlet%" PetscInt_FMT " FaceSet=%" PetscInt_FMT " Q=%g dQdt=%g P=%g Pd=%g\n", when, k + 1, user->bc->outletIds[k], (double)wk->Q[k], (double)wk->dQdt[k], (double)wk->P[k], (double)wk->Pd[k]));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WkPostStep(TS ts)
{
  AppCtx *user = g_app;

  PetscFunctionBegin;
  if (!user) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(WkCommit(user));
  PetscCall(WkPrintState(PetscObjectComm((PetscObject)ts), user, "step"));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WkReadParameters(MPI_Comm comm, const AppCtx *user, PetscReal *rp, PetscReal *rd, PetscReal *c, PetscReal *l)
{
  const BcConfig *boundary = user->boundary;
  const PetscInt  n = user->bc->numOutlets;
  PetscReal      *values[] = {rp, rd, c, l};

  PetscFunctionBegin;
  PetscCheck(boundary && !boundary->outletTable.empty(), comm, PETSC_ERR_ARG_WRONG, "-outlet_bc %s requires -bc_config with outlet.parameters set to an indexed outlets.csv", WkTypeName(user->outletBc));
  const auto &outlets = boundary->outlets;
  PetscCheck(outlets.size() == static_cast<size_t>(n), comm, PETSC_ERR_ARG_INCOMP, "Windkessel CSV and mesh outlet counts differ");
  for (PetscInt k = 0; k < n; ++k) {
    PetscCheck(outlets[k].side.id == user->bc->outletIds[k], comm, PETSC_ERR_ARG_INCOMP, "Windkessel CSV ordering does not match the resolved Side Sets");
    for (size_t i = 0; i < 4; ++i) values[i][k] = outlets[k].parameters[i];
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static void WkApplyModel(OutletBcType model, PetscReal *rp, PetscReal *l)
{
  if (model == OUTLET_BC_RC) *rp = 0.0;
  if (model == OUTLET_BC_RC || model == OUTLET_BC_RCR) *l = 0.0;
}

static PetscErrorCode WkAudit(MPI_Comm comm, const AppCtx *user)
{
  const auto n = user->bc->numOutlets;
  const WkOutlet *wk = &user->wk;
  std::vector<PetscReal> rp(n), rd(n), c(n), l(n);

  PetscFunctionBegin;
  PetscCall(PetscPrintf(comm, "BC_AUDIT outlet_model=%s consistent=%d\n", WkTypeName(user->outletBc), (int)user->wkConsistentJacobian));
  if (WkEnabled(user)) {
    PetscCall(WkReadParameters(comm, user, rp.data(), rd.data(), c.data(), l.data()));
    for (PetscInt k = 0; k < n; ++k) {
      WkApplyModel(user->outletBc, &rp[k], &l[k]);
      PetscCall(PetscPrintf(comm, "BC_AUDIT wk id=%" PetscInt_FMT " Rp=%.17g Rd=%.17g C=%.17g L=%.17g Pv=%.17g Pd0=%.17g\n", user->bc->outletIds[k], (double)rp[k], (double)rd[k], (double)c[k], (double)l[k], (double)wk->pv, (double)(wk->pd0Set ? wk->pd0 : wk->pv)));
    }
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WkSetup(DM dm, AppCtx *user)
{
  WkOutlet *wk = &user->wk;
  BcData   *bc = user->bc;
  MPI_Comm  comm;
  PetscInt  k, n, dim;

  PetscFunctionBegin;
  if (!WkEnabled(user)) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  n = bc->numOutlets;
  PetscCheck(n > 0, comm, PETSC_ERR_ARG_WRONGSTATE, "Windkessel requested but mesh has no outlets");
  PetscCall(DMGetDimension(dm, &dim));
  PetscCall(WkDestroy(wk));
  wk->n = n;
  PetscCall(PetscCalloc5(n, &wk->Rp, n, &wk->Rd, n, &wk->C, n, &wk->L, n, &wk->Pv));
  PetscCall(PetscCalloc5(n, &wk->area, n, &wk->Q, n, &wk->dQdt, n, &wk->P, n, &wk->Pd));
  PetscCall(PetscCalloc4(n, &wk->Pd_commit, n, &wk->Pd_commit_prev, 3 * n, &wk->centroid, 3 * n, &wk->navg));
  wk->allocated = PETSC_TRUE;
  wk->havePrev  = PETSC_FALSE;

  PetscCall(WkReadParameters(comm, user, wk->Rp, wk->Rd, wk->C, wk->L));
  for (k = 0; k < n; ++k) wk->Pv[k] = wk->pv;
  PetscCall(PetscPrintf(comm, "WK indexed outlet table %s  Pv=%g\n", user->boundary->outletTable.c_str(), (double)wk->pv));

  for (k = 0; k < n; ++k) {
    WkGeomAcc acc;
    PetscReal glob[7], loc[7];
    PetscInt  d;

    if (user->outletBc == OUTLET_BC_RC) {
      if (wk->Rp[k] != 0.0 || wk->L[k] != 0.0) {
        PetscCall(PetscPrintf(comm, "Warning: -outlet_bc rc zeros Rp=%g L=%g on outlet%" PetscInt_FMT "\n", (double)wk->Rp[k], (double)wk->L[k], k + 1));
      }
    } else if (user->outletBc == OUTLET_BC_RCR) {
      if (wk->L[k] != 0.0) PetscCall(PetscPrintf(comm, "Warning: -outlet_bc rcr zeros L=%g on outlet%" PetscInt_FMT "\n", (double)wk->L[k], k + 1));
    }
    WkApplyModel(user->outletBc, &wk->Rp[k], &wk->L[k]);
    acc.area = 0.0;
    for (d = 0; d < 3; ++d) {
      acc.aC[d] = 0.0;
      acc.aN[d] = 0.0;
    }
    PetscCall(WkForEachOwnedFace(dm, bc->outletIds[k], WkGeomFace, &acc));
    loc[0] = acc.area;
    for (d = 0; d < 3; ++d) loc[1 + d] = acc.aC[d];
    for (d = 0; d < 3; ++d) loc[4 + d] = acc.aN[d];
    PetscCallMPI(MPIU_Allreduce(loc, glob, 7, MPIU_REAL, MPI_SUM, comm));
    wk->area[k] = glob[0];
    PetscCheck(wk->area[k] > 0.0, comm, PETSC_ERR_ARG_WRONG, "Outlet%" PetscInt_FMT " Face Set %" PetscInt_FMT " has zero area", k + 1, bc->outletIds[k]);
    for (d = 0; d < dim; ++d) {
      wk->centroid[k * 3 + d] = glob[1 + d] / wk->area[k];
      wk->navg[k * 3 + d]     = glob[4 + d] / wk->area[k];
    }
    {
      PetscReal nn = 0.0;
      for (d = 0; d < dim; ++d) nn += wk->navg[k * 3 + d] * wk->navg[k * 3 + d];
      nn = PetscSqrtReal(nn);
      if (nn > 0.0) {
        for (d = 0; d < dim; ++d) wk->navg[k * 3 + d] /= nn;
      }
    }
    wk->Pd_commit[k]      = wk->pd0Set ? wk->pd0 : wk->Pv[k];
    wk->Pd_commit_prev[k] = wk->Pd_commit[k];
    wk->Pd[k]             = wk->Pd_commit[k];
    wk->P[k]              = wk->Pd[k];
    PetscCall(PetscPrintf(comm, "WK outlet%" PetscInt_FMT " FaceSet=%" PetscInt_FMT " area=%g centroid=(%g,%g,%g) n_avg=(%g,%g,%g)\n", k + 1, bc->outletIds[k], (double)wk->area[k], (double)wk->centroid[k * 3 + 0], (double)wk->centroid[k * 3 + 1], (double)wk->centroid[k * 3 + 2], (double)wk->navg[k * 3 + 0], (double)wk->navg[k * 3 + 1], (double)wk->navg[k * 3 + 2]));
    PetscCall(PetscPrintf(comm, "  Rp=%g Rd=%g C=%g L=%g Pv=%g Pd0=%g\n", (double)wk->Rp[k], (double)wk->Rd[k], (double)wk->C[k], (double)wk->L[k], (double)wk->Pv[k], (double)wk->Pd_commit[k]));
  }
  if (user->wk.pdFile[0]) {
    FILE    *fseed = std::fopen(user->wk.pdFile, "r");
    PetscInt seeded = 0;
    char     line[256];
    PetscCheck(fseed, comm, PETSC_ERR_FILE_OPEN, "Cannot open -outlet_wk_pd_file %s", user->wk.pdFile);
    while (std::fgets(line, sizeof(line), fseed)) {
      long     idx;
      double   pd = 0.0, pdp = 0.0;
      PetscInt nf;
      if (line[0] == '#' || line[0] == '\n' || line[0] == '\r') continue;
      nf = std::sscanf(line, "%ld %lf %lf", &idx, &pd, &pdp);
      if (nf < 2 || idx < 1 || idx > wk->n) continue;
      if (nf < 3) pdp = pd;
      wk->Pd_commit[idx - 1]      = (PetscReal)pd;
      wk->Pd_commit_prev[idx - 1] = (PetscReal)pdp;
      wk->Pd[idx - 1]             = (PetscReal)pd;
      wk->P[idx - 1]              = (PetscReal)pd;
      seeded++;
    }
    std::fclose(fseed);
    PetscCall(PetscPrintf(comm, "WK per-outlet Pd seed %s: %" PetscInt_FMT "/%" PetscInt_FMT " outlets\n", user->wk.pdFile, seeded, wk->n));
  }
  if (user->physics == PHYS_STEADY_NS) {
    PetscCall(PetscPrintf(comm, "Warning: -outlet_bc %s with steady_ns uses P=(Rp+Rd)Q+Pv (no C, no L)\n", WkTypeName(user->outletBc)));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WkSNESFunction(DM dm, Vec locX, Vec locF, void *ctx)
{
  AppCtx *user = (AppCtx *)ctx;

  PetscFunctionBegin;
  PetscCall(WkUpdateFromLocal(dm, locX, NULL, user));
  PetscCall(DMPlexSNESComputeResidualFEM(dm, locX, locF, ctx));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WkSNESJacobian(DM dm, Vec locX, Mat Jac, Mat JacP, void *ctx)
{
  AppCtx *user = (AppCtx *)ctx;

  PetscFunctionBegin;
  PetscCall(WkUpdateFromLocal(dm, locX, NULL, user));
  PetscCall(DMPlexSNESComputeJacobianFEM(dm, locX, Jac, JacP, ctx));
  PetscFunctionReturn(PETSC_SUCCESS);
}


/* NS volume kernels (ex71 / ex46) */

static void f0_steady_ns_u(PetscInt dim, PetscInt, PetscInt, const PetscInt uOff[], const PetscInt[], const PetscScalar u[], const PetscScalar[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, const PetscReal x[], PetscInt numConstants, const PetscScalar constants[], PetscScalar f0[])
{
  const PetscInt Ncomp = dim;
  PetscInt       c, d;

  for (c = 0; c < Ncomp; ++c) {
    for (d = 0; d < dim; ++d) f0[c] += u[uOff[0] + d] * u_x[c * dim + d];
  }
  if (numConstants > 3 && PetscRealPart(constants[3]) != 0.0) f0[0] -= 2.0 * constants[0] * (x[1] * (1.0 - x[1]) + x[2] * (1.0 - x[2]));
  if (numConstants > 4 && PetscRealPart(constants[3]) != 0.0) f0[0] += constants[4];
}

static void f0_ns_u(PetscInt dim, PetscInt, PetscInt, const PetscInt uOff[], const PetscInt[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, const PetscReal[], PetscInt, const PetscScalar[], PetscScalar f0[])
{
  const PetscInt Ncomp = dim;
  PetscInt       c, d;

  for (c = 0; c < Ncomp; ++c) {
    for (d = 0; d < dim; ++d) f0[c] += u[uOff[0] + d] * u_x[c * dim + d];
    f0[c] += u_t[uOff[0] + c];
  }
}

static void f1_ns_u(PetscInt dim, PetscInt, PetscInt, const PetscInt uOff[], const PetscInt[], const PetscScalar u[], const PetscScalar[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, const PetscReal[], PetscInt, const PetscScalar constants[], PetscScalar f1[])
{
  const PetscReal nu = PetscRealPart(constants[0]);
  const PetscInt  Ncomp = dim;
  PetscInt        comp, d;

  for (comp = 0; comp < Ncomp; ++comp) {
    for (d = 0; d < dim; ++d) f1[comp * dim + d] = nu * u_x[comp * dim + d];
    f1[comp * dim + comp] -= u[uOff[1]];
  }
}

static void f0_p(PetscInt dim, PetscInt, PetscInt, const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, const PetscReal[], PetscInt, const PetscScalar[], PetscScalar f0[])
{
  PetscInt d;
  for (d = 0, f0[0] = 0.0; d < dim; ++d) f0[0] += u_x[d * dim + d];
}

/* Empty coarse ranks must use the nonempty ranks' reference-cell family.
   DMPlexIsSimplex() alone returns false on an empty local cell stratum. */
static PetscErrorCode MeshIsSimplexCollective(DM dm, PetscBool *simplex)
{
  PetscInt       cStart, cEnd, dim, localType = 0, globalType;
  DMPolytopeType simplexType, tensorType;
  MPI_Comm       comm = PetscObjectComm((PetscObject)dm);

  PetscFunctionBegin;
  PetscCall(DMGetDimension(dm, &dim));
  PetscCheck(dim > 0 && dim <= 3, comm, PETSC_ERR_SUP, "Expected a one-, two- or three-dimensional mesh");
  simplexType = dim == 1 ? DM_POLYTOPE_SEGMENT : dim == 2 ? DM_POLYTOPE_TRIANGLE : DM_POLYTOPE_TETRAHEDRON;
  tensorType = dim == 1 ? DM_POLYTOPE_SEGMENT : dim == 2 ? DM_POLYTOPE_QUADRILATERAL : DM_POLYTOPE_HEXAHEDRON;
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  for (PetscInt c = cStart; c < cEnd; ++c) {
    DMPolytopeType type;
    PetscCall(DMPlexGetCellType(dm, c, &type));
    localType |= type == simplexType ? 1 : type == tensorType ? 2 : 4;
  }
  PetscCallMPI(MPI_Allreduce(&localType, &globalType, 1, MPIU_INT, MPI_BOR, comm));
  PetscCheck(globalType == 1 || globalType == 2, comm, PETSC_ERR_SUP, "A nonempty mesh with one consistent simplex/tensor cell family is required");
  *simplex = (PetscBool)(globalType == 1);
  PetscFunctionReturn(PETSC_SUCCESS);
}

// G_ij = sum_a (dN_a/dx_i)(dN_a/dx_j) from velocity P1 tabulation and cell invJ
static PetscErrorCode StabComputeMetricCell(DM dm, PetscInt cell, PetscInt dim, PetscReal G[])
{
  PetscFE         fe;
  PetscTabulation T;
  PetscReal       v0[3], J[9], invJ[9], detJ;
  PetscInt        Nb, Nc, a, i, j, e, d;

  PetscFunctionBegin;
  for (i = 0; i < dim * dim; ++i) G[i] = 0.0;
  PetscCall(DMGetField(dm, 0, NULL, (PetscObject *)&fe));
  PetscCall(PetscFEGetCellTabulation(fe, 1, &T));
  PetscCall(DMPlexComputeCellGeometryAffineFEM(dm, cell, v0, J, invJ, &detJ));
  Nb = T->Nb;
  Nc = T->Nc;
  for (a = 0; a < Nb; ++a) {
    PetscReal gradRef[3] = {0.0, 0.0, 0.0};
    PetscReal gradPhys[3];

    for (d = 0; d < dim; ++d) gradRef[d] = PetscRealPart(T->T[1][(a * Nc + 0) * dim + d]);
    for (i = 0; i < dim; ++i) {
      gradPhys[i] = 0.0;
      for (e = 0; e < dim; ++e) gradPhys[i] += invJ[e * dim + i] * gradRef[e];
    }
    for (i = 0; i < dim; ++i) {
      for (j = 0; j < dim; ++j) G[i * dim + j] += gradPhys[i] * gradPhys[j];
    }
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode StabPrecomputeMetrics(DM dm)
{
  DM                 auxDM = NULL, coordinateDM;
  PetscFE            primary, metricFE = NULL;
  PetscSpace         primarySpace;
  DMField            coordinateField;
  PetscSection       section;
  Vec                metric = NULL, existing = NULL, installed = NULL;
  PetscScalar       *array;
  const PetscInt    *dofs;
  PetscInt           cStart, cEnd, dim, components, fields, localSize, degree, maxDegree;
  PetscBool          simplex;

  PetscFunctionBegin;
  PetscCall(DMGetAuxiliaryVec(dm, NULL, 0, 0, &existing));
  PetscCall(PetscObjectQuery((PetscObject)dm, "ns_exo_stab_metric_aux", (PetscObject *)&installed));
  if (installed) {
    PetscCheck(existing == installed, PetscObjectComm((PetscObject)dm), PETSC_ERR_ARG_WRONGSTATE, "Stabilization auxiliary field was replaced after setup");
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  PetscCheck(!existing, PetscObjectComm((PetscObject)dm), PETSC_ERR_ARG_WRONGSTATE, "Stabilization metric cannot overwrite an existing auxiliary field");
  PetscCall(DMGetDimension(dm, &dim));
  PetscCheck(dim > 0 && dim <= 3, PetscObjectComm((PetscObject)dm), PETSC_ERR_SUP, "Unsupported stabilization metric dimension %" PetscInt_FMT, dim);
  components = dim * dim;
  PetscCall(MeshIsSimplexCollective(dm, &simplex));
  PetscCheck(simplex, PetscObjectComm((PetscObject)dm), PETSC_ERR_SUP, "Cellwise stabilization metrics currently require simplex cells");
  PetscCall(DMGetField(dm, 0, NULL, (PetscObject *)&primary));
  PetscCall(PetscFEGetBasisSpace(primary, &primarySpace));
  PetscCall(PetscSpaceGetDegree(primarySpace, &degree, &maxDegree));
  PetscCheck(degree == 1 && maxDegree == 1, PetscObjectComm((PetscObject)dm), PETSC_ERR_SUP, "The cellwise stabilization metric is defined for P1 velocity; higher-order stabilized velocity is not implemented");
  /* Coordinate-field lazy creation can require collective cell-type setup.
     Do it on every rank here, before FEM integration skips empty cell ranks. */
  PetscCall(DMGetCoordinateField(dm, &coordinateField));
  PetscCheck(coordinateField, PetscObjectComm((PetscObject)dm), PETSC_ERR_ARG_WRONGSTATE, "Stabilization setup requires a coordinate field on every rank");
  PetscCall(DMGetCoordinateDM(dm, &coordinateDM));
  PetscCall(DMClone(dm, &auxDM));
  PetscCall(DMSetCoordinateDM(auxDM, coordinateDM));
  PetscCall(DMGetNumFields(auxDM, &fields));
  PetscCheck(!fields, PetscObjectComm((PetscObject)dm), PETSC_ERR_PLIB, "Expected an empty cloned auxiliary discretization");
  PetscCall(PetscFECreateLagrange(PETSC_COMM_SELF, dim, components, simplex, 0, PETSC_DETERMINE, &metricFE));
  PetscCall(PetscFECopyQuadrature(primary, metricFE));
  PetscCall(PetscFEGetNumDof(metricFE, &dofs));
  for (PetscInt d = 0; d <= dim; ++d) PetscCheck(dofs[d] == (d == dim ? components : 0), PetscObjectComm((PetscObject)dm), PETSC_ERR_PLIB, "Metric FE must have exactly one cellwise P0 value per tensor component");
  PetscCall(PetscObjectSetName((PetscObject)metricFE, "cellwise_stabilization_metric"));
  PetscCall(DMSetField(auxDM, 0, NULL, (PetscObject)metricFE));
  PetscCall(DMCreateDS(auxDM));
  PetscCall(DMCreateLocalVector(auxDM, &metric));
  PetscCall(PetscObjectSetName((PetscObject)metric, "cellwise_stabilization_metric"));
  PetscCall(DMGetLocalSection(auxDM, &section));
  PetscCall(VecGetLocalSize(metric, &localSize));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  PetscCheck((PetscInt64)localSize == (PetscInt64)components * (cEnd - cStart), PetscObjectComm((PetscObject)dm), PETSC_ERR_PLIB, "Metric auxiliary storage is not one tensor per local cell");
  PetscCall(VecGetArray(metric, &array));
  for (PetscInt c = cStart; c < cEnd; ++c) {
    PetscReal G[9];
    PetscInt  count, offset;

    PetscCall(PetscSectionGetFieldDof(section, c, 0, &count));
    PetscCall(PetscSectionGetFieldOffset(section, c, 0, &offset));
    PetscCheck(count == components && offset >= 0 && offset + components <= localSize, PetscObjectComm((PetscObject)dm), PETSC_ERR_PLIB, "Invalid P0 metric cell section");
    PetscCall(StabComputeMetricCell(dm, c, dim, G));
    for (PetscInt i = 0; i < components; ++i) {
      PetscCheck(!PetscIsInfOrNanReal(G[i]), PetscObjectComm((PetscObject)dm), PETSC_ERR_FP, "Nonfinite stabilization metric at local cell %" PetscInt_FMT, c);
      array[offset + i] = G[i];
    }
  }
  PetscCall(VecRestoreArray(metric, &array));
  /* The auxiliary DM shares this particular level's point numbering/topology.
     PETSc evaluates its current cell's P0 tensor before invoking callbacks. */
  PetscCall(DMSetAuxiliaryVec(dm, NULL, 0, 0, metric));
  PetscCall(PetscObjectCompose((PetscObject)dm, "ns_exo_stab_metric_aux", (PetscObject)metric));
  PetscCall(VecDestroy(&metric));
  PetscCall(PetscFEDestroy(&metricFE));
  PetscCall(DMDestroy(&auxDM));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "Precomputed element metric tensors for %" PetscInt_FMT " cells (cellwise P0 auxiliary, %" PetscInt_FMT " components)\n", cEnd - cStart, components));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static void StabLookupMetric(PetscInt dim, PetscInt NfAux, const PetscInt aOff[], const PetscScalar a[], PetscReal G[])
{
  /* Point callbacks return void. PetscCheckAbort is also active in optimized
     builds; a missing tensor must not silently change the stabilization. */
  PetscCheckAbort(dim > 0 && dim <= 3 && NfAux == 1 && aOff && a, PETSC_COMM_SELF, PETSC_ERR_ARG_WRONGSTATE, "Cellwise stabilization requires its P0 tensor auxiliary field");
  PetscCheckAbort(aOff[0] == 0, PETSC_COMM_SELF, PETSC_ERR_ARG_INCOMP, "Unexpected stabilization auxiliary field offset");
  for (PetscInt i = 0; i < dim * dim; ++i) {
    PetscCheckAbort(!PetscIsInfOrNanScalar(a[aOff[0] + i]), PETSC_COMM_SELF, PETSC_ERR_FP, "Nonfinite stabilization auxiliary tensor");
    G[i] = PetscRealPart(a[aOff[0] + i]);
  }
}

// Stabilization: tau_m parameter (Tezduyar-Sathe / Chen group)
// For steady problems, omits the 4/dt^2 term
static PetscReal ComputeTauM(PetscInt dim, const PetscScalar u[], PetscReal nu, const PetscReal *G, PetscBool transient, PetscReal dt)
{
  PetscReal u_Gu = 0.0, GG = 0.0, tau_m;
  PetscInt  i, j;

  // u^T G u (covariant metric tensor norm)
  for (i = 0; i < dim; ++i) {
    for (j = 0; j < dim; ++j) u_Gu += PetscRealPart(u[i] * u[j]) * G[i * dim + j];
  }
  // tr(G:G) = sum_ij G_ij * G_ij
  for (i = 0; i < dim; ++i) {
    for (j = 0; j < dim; ++j) GG += G[i * dim + j] * G[i * dim + j];
  }
  // tau_m = (4/dt^2 + u^T G u + 36*nu^2 * tr(G:G))^{-1/2}
  tau_m = u_Gu + 36.0 * nu * nu * GG;
  if (transient && dt > 0.0) tau_m += 4.0 / (dt * dt);
  return PetscSqrtReal(1.0 / PetscMax(tau_m, 1e-30));
}

// Stabilization: tau_c parameter (equation from paper)
// tau_c = 1 / (8 * tau_m * tr(G))
static PetscReal ComputeTauC(PetscInt dim, PetscReal tau_m, const PetscReal *G)
{
  PetscReal trG = 0.0;
  PetscInt  i;

  for (i = 0; i < dim; ++i) trG += G[i * dim + i];
  return 1.0 / (8.0 * tau_m * PetscMax(trG, 1e-30));
}

// d tau_m / d u_k = -1/2 tau_m^3 * ((G + G^T) u)_k
// d tau_c / d u_k = -(tau_c / tau_m) * d tau_m / d u_k
static void StabComputeTauDeriv(PetscInt dim, StabState *stab)
{
  PetscReal Gu[3] = {0.0, 0.0, 0.0};
  PetscReal tau3;
  PetscInt  i, j;

  for (i = 0; i < dim; ++i) {
    stab->dtau_m[i] = 0.0;
    stab->dtau_c[i] = 0.0;
    for (j = 0; j < dim; ++j) Gu[i] += (stab->G[i * dim + j] + stab->G[j * dim + i]) * PetscRealPart(stab->vel[j]);
  }
  tau3 = stab->tau_m * stab->tau_m * stab->tau_m;
  for (i = 0; i < dim; ++i) {
    stab->dtau_m[i] = -0.5 * tau3 * Gu[i];
    stab->dtau_c[i] = (stab->tau_m > 0.0) ? -(stab->tau_c / stab->tau_m) * stab->dtau_m[i] : 0.0;
  }
}

static void f0_outlet_traction(PetscInt dim, PetscInt, PetscInt, const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, const PetscReal x[], const PetscReal n[], PetscInt, const PetscScalar[], PetscScalar f0[])
{
  PetscScalar p = 0.0;
  PetscInt    d;

  if (g_app && WkEnabled(g_app) && g_app->wk.allocated) {
    if (!g_app->wk.stencil) {
      const PetscInt k = WkNearestOutlet(g_app, x);
      p = g_app->wk.P[k];
    }
  } else if (g_app && g_app->bc) {
    BcDataSamplePressure(g_app->bc, x, &p);
  }
  // Natural traction (-P n). P is 0, a sampled pressure, or the Windkessel pressure.
  for (d = 0; d < dim; ++d) f0[d] = PetscRealPart(p) * n[d];
}

static void g1_pu(PetscInt dim, PetscInt, PetscInt, const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal, const PetscReal[], PetscInt, const PetscScalar[], PetscScalar g1[])
{
  PetscInt d;
  for (d = 0; d < dim; ++d) g1[d * dim + d] = 1.0;
}

static void g2_up(PetscInt dim, PetscInt, PetscInt, const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal, const PetscReal[], PetscInt, const PetscScalar[], PetscScalar g2[])
{
  PetscInt d;
  for (d = 0; d < dim; ++d) g2[d * dim + d] = -1.0;
}

static void g3_uu(PetscInt dim, PetscInt, PetscInt, const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal, const PetscReal[], PetscInt, const PetscScalar constants[], PetscScalar g3[])
{
  const PetscReal nu = PetscRealPart(constants[0]);
  const PetscInt  Nc = dim;
  PetscInt        c, d;

  for (c = 0; c < Nc; ++c) {
    for (d = 0; d < dim; ++d) g3[((c * Nc + c) * dim + d) * dim + d] = nu;
  }
}

static void StabComputeMomentumResidual(PetscInt dim, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], PetscBool transient, PetscReal R[])
{
  PetscInt c, d;

  for (c = 0; c < dim; ++c) {
    R[c] = PetscRealPart(u_x[uOff_x[1] + c]);
    for (d = 0; d < dim; ++d) R[c] += PetscRealPart(u[uOff[0] + d] * u_x[uOff_x[0] + c * dim + d]);
    if (transient && u_t) R[c] += PetscRealPart(u_t[uOff[0] + c]);
  }
}

static void StabUpdateState(PetscInt dim, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], PetscInt NfAux, const PetscInt aOff[], const PetscScalar a[], PetscInt numConstants, const PetscScalar constants[], StabState *stab)
{
  const PetscReal nu = PetscRealPart(constants[0]);
  const PetscReal dt = (numConstants > 2) ? PetscRealPart(constants[2]) : 0.01;
  PetscInt        c;

  StabLookupMetric(dim, NfAux, aOff, a, stab->G);
  for (c = 0; c < dim; ++c) stab->vel[c] = u[uOff[0] + c];
  stab->transient = (g_app && g_app->physics == PHYS_NS);
  stab->tau_m     = ComputeTauM(dim, stab->vel, nu, stab->G, stab->transient, dt);
  stab->tau_c     = ComputeTauC(dim, stab->tau_m, stab->G);
  StabComputeTauDeriv(dim, stab);
  StabComputeMomentumResidual(dim, uOff, uOff_x, u, u_t, u_x, stab->transient, stab->R);
}

// SUPG: tau_m * R_m · (u·∇v)
static void f1_stab_momentum_u(PetscInt dim, PetscInt, PetscInt NfAux, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt aOff[], const PetscInt[], const PetscScalar a[], const PetscScalar[], const PetscScalar[], PetscReal, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar f1[])
{
  StabState stab;
  PetscInt  c, d;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, NfAux, aOff, a, numConstants, constants, &stab);
  for (c = 0; c < dim; ++c) {
    for (d = 0; d < dim; ++d) f1[c * dim + d] += stab.tau_m * stab.R[c] * PetscRealPart(stab.vel[d]);
  }
}

// PSPG: tau_m * R_m · ∇q
static void f1_stab_continuity_p(PetscInt dim, PetscInt, PetscInt NfAux, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt aOff[], const PetscInt[], const PetscScalar a[], const PetscScalar[], const PetscScalar[], PetscReal, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar f1[])
{
  StabState stab;
  PetscInt  d;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, NfAux, aOff, a, numConstants, constants, &stab);
  for (d = 0; d < dim; ++d) f1[d] += stab.tau_m * stab.R[d];
}

// Grad-div: tau_c * (∇·u) * (∇·v)
static void f1_stab_graddiv_u(PetscInt dim, PetscInt, PetscInt NfAux, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar[], const PetscScalar u_x[], const PetscInt aOff[], const PetscInt[], const PetscScalar a[], const PetscScalar[], const PetscScalar[], PetscReal, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar f1[])
{
  StabState stab;
  PetscReal div_u = 0.0;
  PetscInt  c, d;

  StabUpdateState(dim, uOff, uOff_x, u, NULL, u_x, NfAux, aOff, a, numConstants, constants, &stab);
  for (d = 0; d < dim; ++d) div_u += PetscRealPart(u_x[uOff_x[0] + d * dim + d]);
  for (c = 0; c < dim; ++c) f1[c * dim + c] += stab.tau_c * div_u;
}

// Stabilization residuals live in f1 (∫ ∇v : f1), so their Jacobian is g2=∂f1/∂u and g3=∂f1/∂∇u.
// g2[(fc*NcJ+gc)*dim+df]  ->  ∂v_fc/∂x_df * (·) * δu_gc
// g3[((fc*NcJ+gc)*dim+df)*dim+dg] -> ∂v_fc/∂x_df * (·) * ∂(δu_gc)/∂x_dg
static void g2_stab_uu(PetscInt dim, PetscInt, PetscInt NfAux, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt aOff[], const PetscInt[], const PetscScalar a[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal u_tShift, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar g2[])
{
  StabState stab;
  PetscInt  c, d, g;
  PetscBool freeze = (g_app && g_app->stabFreezeTau) ? PETSC_TRUE : PETSC_FALSE;
  PetscReal div_u  = 0.0;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, NfAux, aOff, a, numConstants, constants, &stab);
  if (!freeze) {
    for (d = 0; d < dim; ++d) div_u += PetscRealPart(u_x[uOff_x[0] + d * dim + d]);
  }
  for (c = 0; c < dim; ++c) {
    for (d = 0; d < dim; ++d) {
      for (g = 0; g < dim; ++g) {
        /* SUPG: ∂(tau_m R_c u_d)/∂u_g */
        g2[(c * dim + g) * dim + d] += stab.tau_m * stab.R[c] * ((g == d) ? 1.0 : 0.0);
        g2[(c * dim + g) * dim + d] += stab.tau_m * PetscRealPart(u_x[uOff_x[0] + c * dim + g]) * PetscRealPart(stab.vel[d]);
        if (c == g) g2[(c * dim + g) * dim + d] += stab.tau_m * u_tShift * PetscRealPart(stab.vel[d]);
        if (!freeze) g2[(c * dim + g) * dim + d] += stab.dtau_m[g] * stab.R[c] * PetscRealPart(stab.vel[d]);
      }
    }
    if (!freeze) {
      for (g = 0; g < dim; ++g) g2[(c * dim + g) * dim + c] += stab.dtau_c[g] * div_u;
    }
  }
}

static void g3_stab_uu(PetscInt dim, PetscInt, PetscInt NfAux, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt aOff[], const PetscInt[], const PetscScalar a[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar g3[])
{
  StabState stab;
  PetscInt  c, d, e, g;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, NfAux, aOff, a, numConstants, constants, &stab);
  /* SUPG: tau_m (u·∇ δu_c) u_d */
  for (c = 0; c < dim; ++c) {
    for (d = 0; d < dim; ++d) {
      for (e = 0; e < dim; ++e) g3[((c * dim + c) * dim + d) * dim + e] += stab.tau_m * PetscRealPart(stab.vel[d]) * PetscRealPart(stab.vel[e]);
    }
  }
  /* Grad-div: tau_c (∇·v)(∇·δu) */
  for (c = 0; c < dim; ++c) {
    for (g = 0; g < dim; ++g) g3[((c * dim + g) * dim + c) * dim + g] += stab.tau_c;
  }
}

/* SUPG: tau_m (∇δp)_c u_d */
static void g3_stab_up(PetscInt dim, PetscInt, PetscInt NfAux, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt aOff[], const PetscInt[], const PetscScalar a[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar g3[])
{
  StabState stab;
  PetscInt  c, d;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, NfAux, aOff, a, numConstants, constants, &stab);
  for (c = 0; c < dim; ++c) {
    for (d = 0; d < dim; ++d) g3[(c * dim + d) * dim + c] += stab.tau_m * PetscRealPart(stab.vel[d]);
  }
}

static void g2_stab_pu(PetscInt dim, PetscInt, PetscInt NfAux, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt aOff[], const PetscInt[], const PetscScalar a[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal u_tShift, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar g2[])
{
  StabState stab;
  PetscInt  d, g;
  PetscBool freeze = (g_app && g_app->stabFreezeTau) ? PETSC_TRUE : PETSC_FALSE;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, NfAux, aOff, a, numConstants, constants, &stab);
  for (d = 0; d < dim; ++d) {
    for (g = 0; g < dim; ++g) {
      g2[g * dim + d] += stab.tau_m * PetscRealPart(u_x[uOff_x[0] + d * dim + g]);
      if (!freeze) g2[g * dim + d] += stab.dtau_m[g] * stab.R[d];
    }
    g2[d * dim + d] += stab.tau_m * u_tShift;
  }
}

/* PSPG: tau_m (u·∇ δu_d) on ∇q */
static void g3_stab_pu(PetscInt dim, PetscInt, PetscInt NfAux, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt aOff[], const PetscInt[], const PetscScalar a[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar g3[])
{
  StabState stab;
  PetscInt  d, e;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, NfAux, aOff, a, numConstants, constants, &stab);
  for (d = 0; d < dim; ++d) {
    for (e = 0; e < dim; ++e) g3[(d * dim + d) * dim + e] += stab.tau_m * PetscRealPart(stab.vel[e]);
  }
}

/* PSPG: tau_m ∇q · ∇δp */
static void g3_stab_pp(PetscInt dim, PetscInt, PetscInt NfAux, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt aOff[], const PetscInt[], const PetscScalar a[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar g3[])
{
  StabState stab;
  PetscInt  d;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, NfAux, aOff, a, numConstants, constants, &stab);
  for (d = 0; d < dim; ++d) g3[d * dim + d] += stab.tau_m;
}

static void g0_steady_ns_uu(PetscInt dim, PetscInt, PetscInt, const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal, const PetscReal[], PetscInt, const PetscScalar[], PetscScalar g0[])
{
  const PetscInt NcI = dim, NcJ = dim;
  PetscInt       fc, gc;

  for (fc = 0; fc < NcI; ++fc) {
    for (gc = 0; gc < NcJ; ++gc) g0[fc * NcJ + gc] += u_x[fc * NcJ + gc];
  }
}

static void g0_ns_uu(PetscInt dim, PetscInt, PetscInt, const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal u_tShift, const PetscReal[], PetscInt, const PetscScalar[], PetscScalar g0[])
{
  const PetscInt NcI = dim, NcJ = dim;
  PetscInt       fc, gc, d;

  for (d = 0; d < dim; ++d) g0[d * dim + d] = u_tShift;
  for (fc = 0; fc < NcI; ++fc) {
    for (gc = 0; gc < NcJ; ++gc) g0[fc * NcJ + gc] += u_x[fc * NcJ + gc];
  }
}

static void g1_ns_uu(PetscInt dim, PetscInt, PetscInt, const PetscInt uOff[], const PetscInt[], const PetscScalar u[], const PetscScalar[], const PetscScalar[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal, const PetscReal[], PetscInt, const PetscScalar[], PetscScalar g1[])
{
  const PetscInt NcI = dim, NcJ = dim;
  PetscInt       fc, gc, dg;

  for (fc = 0; fc < NcI; ++fc) {
    for (gc = 0; gc < NcJ; ++gc) {
      for (dg = 0; dg < dim; ++dg) {
        if (fc == gc) g1[(fc * NcJ + gc) * dim + dg] += u[uOff[0] + dg];
      }
    }
  }
}

static PetscErrorCode ProcessOptions(AppCtx *user)
{
  PetscFunctionBeginUser;
  user->physics             = PHYS_STEADY_NS;
  user->outletBc            = OUTLET_BC_TRACTION;
  user->ts                  = NULL;
  user->wk.pv = 0.0;
  user->wk.pd0 = 0.0;
  user->wk.pd0Set = PETSC_FALSE;
  user->wk.pdFile[0] = '\0';
  user->nu                  = 1.0;
  user->Reynolds            = 100.0;
  user->dt                  = 0.01;
  user->inletScale          = 1.0;
  user->hCell               = 1.0;
  user->stabilization       = PETSC_TRUE;
  user->stabFreezeTau       = PETSC_FALSE;
  user->benchIJacobianStages = PETSC_FALSE;
  user->benchIJacobianStageCalls = 1;
  user->benchIJacobianStageCount = 0;
  user->wkRcPreallocateGraph = PETSC_FALSE;
  user->wkRcGraphCalls = 0;
  user->vtkMonitor          = PETSC_FALSE;
  user->vtkMonitorKspInterval  = 1;
  user->vtkMonitorSnesInterval = 1;
  user->vtkMonitorTsInterval   = 1;
  user->meshCoarsenOnly        = PETSC_FALSE;
  user->meshCoarsenSerialFirst = PETSC_FALSE;
  user->meshInterpProbe        = PETSC_FALSE;
  user->meshRepartBoth         = PETSC_FALSE;
  user->meshCoarseSkipBc       = PETSC_FALSE;
  user->parmmgCoarsenLevels    = 0;
  user->meshFineOverlap        = -1;
  user->meshCoarseOverlap      = -1;
  PetscCall(PetscStrncpy(user->meshCoarseRepart, "none", sizeof(user->meshCoarseRepart)));
  user->meshfile[0]         = '\0';
  user->meshCacheWrite[0]   = '\0';
  user->meshCacheRead[0]    = '\0';
  user->bcSourceMesh[0]     = '\0';
  user->meshCoarseFile[0]   = '\0';
  user->centerlineFile[0]   = '\0';
  user->centerlineSetupOnly = PETSC_FALSE;
  user->centerlinePC        = NULL;
  user->benchCycle          = -1;
  user->benchCyclePC        = NULL;
  PetscCall(PetscStrncpy(user->vtkMonitorDir, "vtk_ksp", sizeof(user->vtkMonitorDir)));
  user->vtkMonitorPrefix[0] = '\0';
  user->meshHierarchyVtkDir[0] = '\0';

  PetscOptionsBegin(PETSC_COMM_WORLD, "", "Exodus NS Options", "DMPLEX");
  PetscCall(PetscOptionsBool("-wk_rc_preallocate_graph", "New cohort only: preallocate the exact active WK outlet graph union on controlled real CPU AIJ matrices (rejects special -mat_* options)", NULL, user->wkRcPreallocateGraph, &user->wkRcPreallocateGraph, NULL));
  PetscCall(PetscOptionsBool("-bench_ijacobian_stages", "Diagnostic/new cohort only: bounded Jacobian stage and assembled matrix summaries (adds synchronization)", NULL, user->benchIJacobianStages, &user->benchIJacobianStages, NULL));
  PetscCall(PetscOptionsInt("-bench_ijacobian_stage_calls", "Number of initial Jacobian callbacks to diagnose (1..16)", NULL, user->benchIJacobianStageCalls, &user->benchIJacobianStageCalls, NULL));
  PetscCheck(user->benchIJacobianStageCalls >= 1 && user->benchIJacobianStageCalls <= 16, PETSC_COMM_WORLD, PETSC_ERR_ARG_OUTOFRANGE, "-bench_ijacobian_stage_calls must be in 1..16");
  {
    const char *phases[] = {"off", "setup", "linear", "transient", "mesh"};
    PetscInt phase = BENCH_OFF;
    PetscCall(PetscOptionsEList("-bench_phase", "Benchmark phase", NULL, phases, 5, phases[phase], &phase, NULL));
    user->benchPhase = (BenchPhase)phase;
  }
  {
    const char *choices[] = {"additive", "multiplicative", "compare"};
    PetscInt composition = user->benchPhase == BENCH_OFF ? BENCH_ADDITIVE : BENCH_MULTIPLICATIVE;
    PetscCall(PetscOptionsEList("-bench_composition", "Coarse correction composition", NULL, choices, 3, choices[composition], &composition, NULL));
    user->benchComposition = (BenchComposition)composition;
    user->benchMultiplicative = (PetscBool)(composition == BENCH_MULTIPLICATIVE);
    PetscCheck(composition != BENCH_COMPARE || user->benchPhase == BENCH_LINEAR, PETSC_COMM_WORLD, PETSC_ERR_ARG_INCOMP, "composition comparison requires -bench_phase linear");
  }
  {
    const char *cycles[]={"ras","ras2","additive","pre-coarse","pre-coarse-post"};
    PetscInt cycle=0;
    PetscBool setCycle,setComposition;
    PetscCall(PetscOptionsEList("-bench_cycle","Explicit fixed-work linear cycle pilot",NULL,cycles,5,cycles[0],&cycle,&setCycle));
    if (setCycle) {
      const BenchComposition expected=cycle==2 ? BENCH_ADDITIVE : BENCH_MULTIPLICATIVE;
      PetscCall(PetscOptionsHasName(NULL,NULL,"-bench_composition",&setComposition));
      PetscCheck(!setComposition || user->benchComposition==expected,PETSC_COMM_WORLD,PETSC_ERR_ARG_INCOMP,"Explicit cycle conflicts with composition; additive requires additive, other cycles require multiplicative");
      user->benchCycle=cycle;
      user->benchComposition=expected;
      user->benchMultiplicative=(PetscBool)(expected==BENCH_MULTIPLICATIVE);
    }
  }
  PetscCall(PetscOptionsString("-mesh", "Fine mesh filename (Exodus or admitted PETSc HDF5 topology)", "ns_exo.cxx", user->meshfile, user->meshfile, sizeof(user->meshfile), NULL));
  PetscCall(PetscOptionsString("-mesh_cache_write", "Dump the distributed fine mesh to this directory", "ns_exo.cxx", user->meshCacheWrite, user->meshCacheWrite, sizeof(user->meshCacheWrite), NULL));
  PetscCall(PetscOptionsString("-mesh_cache_read", "Rebuild the distributed fine mesh from this directory", "ns_exo.cxx", user->meshCacheRead, user->meshCacheRead, sizeof(user->meshCacheRead), NULL));
  PetscCall(PetscOptionsString("-bc_source_mesh", "Exodus nodal-field and side-set source; defaults to -mesh", NULL, user->bcSourceMesh, user->bcSourceMesh, sizeof(user->bcSourceMesh), NULL));
  PetscCall(PetscOptionsString("-bench_snapshot_dir", "Directory for recorded Newton systems", NULL, user->benchSnapshotDir, user->benchSnapshotDir, sizeof(user->benchSnapshotDir), NULL));
  user->benchSnapshotCount = PETSC_STATIC_ARRAY_LENGTH(user->benchSnapshotSteps);
  {
    PetscBool setSteps;

    PetscCall(PetscOptionsIntArray("-bench_snapshot_steps", "Zero-based time-step indices to record or replay", NULL, user->benchSnapshotSteps, &user->benchSnapshotCount, &setSteps));
    if (!setSteps) user->benchSnapshotCount = 0;
  }
  PetscCheck(!user->benchSnapshotCount || user->benchSnapshotDir[0], PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONG, "-bench_snapshot_steps requires -bench_snapshot_dir");
  PetscCall(PetscOptionsBool("-bench_replay", "Replay recorded Newton systems in the linear phase", NULL, user->benchReplay, &user->benchReplay, NULL));
  PetscCall(PetscOptionsString("-checkpoint_dir", "Directory for per-step solution checkpoints", NULL, user->checkpointDir, user->checkpointDir, sizeof(user->checkpointDir), NULL));
  PetscCall(PetscOptionsInt("-checkpoint_every", "Write a checkpoint every N accepted steps", NULL, 1, &user->checkpointEvery, NULL));
  PetscCall(PetscOptionsInt("-checkpoint_keep", "Keep only the most recent N checkpoints (0 = keep all)", NULL, 0, &user->checkpointKeep, NULL));
  PetscCall(PetscOptionsString("-restart_from", "Solution checkpoint to continue from", NULL, user->restartFrom, user->restartFrom, sizeof(user->restartFrom), NULL));
  PetscCall(PetscOptionsString("-vtkhdf_file", "Export all checkpoints in -checkpoint_dir into one VTKHDF time series file", NULL, user->vtkhdfFile, user->vtkhdfFile, sizeof(user->vtkhdfFile), NULL));
  PetscCall(PetscOptionsString("-dump_layout", "Dump the distributed dof layout to per-rank files (input for tools/ckpt2vtkhdf_serial.py)", NULL, user->dumpLayoutDir, user->dumpLayoutDir, sizeof(user->dumpLayoutDir), NULL));
  PetscCall(PetscOptionsString("-dump_ref_vtu", "Validation only: with -dump_layout, load -dump_ref_ckpt and write a reference VTU", NULL, user->dumpRefVtu, user->dumpRefVtu, sizeof(user->dumpRefVtu), NULL));
  PetscCall(PetscOptionsString("-dump_ref_ckpt", "Validation only: checkpoint loaded before the reference VTU is written", NULL, user->dumpRefCkpt, user->dumpRefCkpt, sizeof(user->dumpRefCkpt), NULL));
  PetscCall(PetscOptionsString("-watch_file", "Cookie file; when present a VTU is dumped at the next step", NULL, user->watchFile, user->watchFile, sizeof(user->watchFile), NULL));
  PetscCall(PetscOptionsString("-watch_vtk_dir", "Directory for cookie-triggered VTU output", NULL, user->watchVtkDir, user->watchVtkDir, sizeof(user->watchVtkDir), NULL));
  if (user->checkpointDir[0]) PetscCall(VtkMonitorEnsureDir(user->checkpointDir));
  PetscCall(PetscOptionsString("-bench_error_dir", "Write or read shared reference and RAS vectors", NULL, user->benchErrorDir, user->benchErrorDir, sizeof(user->benchErrorDir), NULL));
  PetscCall(PetscOptionsString("-bench_error_graph", "Graph used for the common error decomposition", NULL, user->benchErrorGraph, user->benchErrorGraph, sizeof(user->benchErrorGraph), NULL));
  PetscCall(PetscOptionsString("-bench_correction_dir", "Export the single coarse correction and its physical DOF coordinates", NULL, user->benchCorrectionDir, user->benchCorrectionDir, sizeof(user->benchCorrectionDir), NULL));
  PetscCheck(!user->benchErrorDir[0] || (user->benchReplay && user->benchErrorGraph[0]), PETSC_COMM_WORLD, PETSC_ERR_USER, "Error decomposition requires snapshot replay and a measurement graph");
  PetscCheck(!user->benchCorrectionDir[0] || user->benchErrorDir[0], PETSC_COMM_WORLD, PETSC_ERR_USER, "A correction export requires a coarse-error replay");
  user->benchLastSnapshot = -1;
  PetscCheck(!user->benchReplay || user->benchSnapshotDir[0], PETSC_COMM_WORLD, PETSC_ERR_USER, "-bench_replay requires a snapshot directory");
  if (user->benchSnapshotDir[0]) {
    PetscCheck(user->benchSnapshotCount > 0, PETSC_COMM_WORLD, PETSC_ERR_USER, "Specify -bench_snapshot_steps");
    PetscCheck(user->benchReplay ? (user->benchPhase == BENCH_LINEAR && user->benchComposition != BENCH_COMPARE) : user->benchPhase == BENCH_TRANSIENT, PETSC_COMM_WORLD, PETSC_ERR_USER, "Snapshots require transient capture or a linear replay with one composition");
    for (PetscInt i = 0; i < user->benchSnapshotCount; ++i) {
      PetscCheck(user->benchSnapshotSteps[i] >= 0 && (!i || user->benchSnapshotSteps[i] > user->benchSnapshotSteps[i - 1]), PETSC_COMM_WORLD, PETSC_ERR_USER, "Snapshot steps must be nonnegative and strictly increasing");
    }
  }
  {
    const char *types[] = {"ns", "steady_ns"};
    PetscInt    type    = (PetscInt)user->physics;
    PetscCall(PetscOptionsEList("-physics", "Physics type", "ns_exo.cxx", types, 2, types[type], &type, NULL));
    user->physics = (PhysicsType)type;
  }
  {
    PetscBool flg_nu = PETSC_FALSE, flg_re = PETSC_FALSE;
    PetscCall(PetscOptionsReal("-nu", "Kinematic viscosity", "ns_exo.cxx", user->nu, &user->nu, &flg_nu));
    PetscCall(PetscOptionsReal("-Re", "Reynolds number (sets nu = 1/Re unless -nu given)", "ns_exo.cxx", user->Reynolds, &user->Reynolds, &flg_re));
    if (flg_re && !flg_nu) user->nu = 1.0 / user->Reynolds;
    else if (!flg_nu && !flg_re) user->nu = 1.0 / user->Reynolds;
  }
  PetscCall(PetscOptionsReal("-dt", "Time step for TS integrator and stabilization (single source of truth)", "ns_exo.cxx", user->dt, &user->dt, NULL));
  PetscCall(PetscOptionsReal("-inlet_scale", "Constant extra multiplier on inlet velocity", "ns_exo.cxx", user->inletScale, &user->inletScale, NULL));
  {
    const char *types[] = {"traction", "dirichlet", "rc", "rcr", "rcrl"};
    PetscInt    type    = (PetscInt)user->outletBc;

    PetscCall(PetscOptionsEList("-outlet_bc", "Outlet BC: constant traction, pressure Dirichlet, or Windkessel rc/rcr/rcrl", "ns_exo.cxx", types, 5, types[type], &type, NULL));
    user->outletBc = (OutletBcType)type;
  }
  PetscCall(PetscOptionsReal("-outlet_wk_pv", "Venous pressure Pv applied to every outlet", "ns_exo.cxx", user->wk.pv, &user->wk.pv, NULL));
  PetscCall(PetscOptionsReal("-outlet_wk_pd0", "Initial Windkessel distal pressure Pd(0); default Pv", "ns_exo.cxx", user->wk.pd0, &user->wk.pd0, &user->wk.pd0Set));
  PetscCall(PetscOptionsString("-outlet_wk_pd_file", "Per-outlet seed for the Windkessel distal pressure: rows index Pd Pd_prev", "ns_exo.cxx", user->wk.pdFile, user->wk.pdFile, sizeof(user->wk.pdFile), NULL));
  PetscCall(PetscOptionsBool("-outlet_wk_consistent_jacobian", "Assemble the Windkessel tangent for transient P1 or P2 velocity (automatic for P1 RCR and RCRL)", NULL, user->wkConsistentJacobian, &user->wkConsistentJacobian, &user->wkConsistentJacobianSet));
  PetscCall(PetscOptionsBool("-check_jacobian_direction", "Check the first assembled Jacobian by a directional finite difference", NULL, user->checkJacobianDirection, &user->checkJacobianDirection, NULL));
  PetscCall(PetscOptionsBool("-ddconf_mms", "Opt-in steady unit-box manufactured-solution E0 check (P2-P1, no stabilization, traction outlet)", NULL, user->ddconfMms, &user->ddconfMms, NULL));
  PetscCall(PetscOptionsReal("-ddconf_mms_pressure_drop", "MMS exact p=drop*(1-x), body force includes -drop", NULL, user->ddconfMmsPressureDrop, &user->ddconfMmsPressureDrop, NULL));
  PetscCall(PetscOptionsBool("-ddconf_transfer_check", "Independent constant/affine reproduction checks with -mesh_interp_probe", NULL, user->ddconfTransferCheck, &user->ddconfTransferCheck, NULL));
  PetscCall(PetscOptionsBool("-ddconf_pressure_nullspace_check", "Diagnose constant pressure in the global Jacobian, pressure block and exact Schur complement (small cases)", NULL, user->ddconfPressureNullspaceCheck, &user->ddconfPressureNullspaceCheck, NULL));
  PetscCall(PetscOptionsBool("-stabilization", "Enable P1-P1 SUPG/PSPG stabilization", "ns_exo.cxx", user->stabilization, &user->stabilization, NULL));
  PetscCall(PetscOptionsBool("-stab_freeze_tau", "Treat tau as constant in the Jacobian (omit d(tau)/du)", "ns_exo.cxx", user->stabFreezeTau, &user->stabFreezeTau, NULL));
  PetscCall(PetscOptionsBool("-vtk_monitor", "Write VTU during TS/SNES/KSP iterations", "ns_exo.cxx", user->vtkMonitor, &user->vtkMonitor, NULL));
  PetscCall(PetscOptionsString("-vtk_monitor_dir", "Directory for VTU output", "ns_exo.cxx", user->vtkMonitorDir, user->vtkMonitorDir, sizeof(user->vtkMonitorDir), NULL));
  PetscCall(PetscOptionsString("-vtk_monitor_prefix", "Filename prefix for VTU output", "ns_exo.cxx", user->vtkMonitorPrefix, user->vtkMonitorPrefix, sizeof(user->vtkMonitorPrefix), NULL));
  PetscCall(PetscOptionsBoundedInt("-vtk_monitor_ts_interval", "Write TS VTU every N time steps (0 = off)", "ns_exo.cxx", user->vtkMonitorTsInterval, &user->vtkMonitorTsInterval, NULL, 0));
  PetscCall(PetscOptionsBoundedInt("-vtk_monitor_ksp_interval", "Write KSP VTU every N KSP iterations (0 = off)", "ns_exo.cxx", user->vtkMonitorKspInterval, &user->vtkMonitorKspInterval, NULL, 0));
  PetscCall(PetscOptionsBoundedInt("-vtk_monitor_snes_interval", "Write SNES accepted-step VTU every N SNES iterations (0 = off)", "ns_exo.cxx", user->vtkMonitorSnesInterval, &user->vtkMonitorSnesInterval, NULL, 0));
  PetscCall(PetscOptionsBoundedInt("-parmmg_coarsen_levels", "MMG/ParMMG uniform coarsening levels before solve", "ns_exo.cxx", user->parmmgCoarsenLevels, &user->parmmgCoarsenLevels, NULL, 0));
  {
    const char *profiles[] = {"standard", "work6"};
    PetscInt    profile = 0;

    PetscCall(PetscOptionsEList("-mesh_coarsen_profile", "Coarse metric bounds and option precedence", NULL, profiles, 2, profiles[profile], &profile, NULL));
    user->work6Coarsening = (PetscBool)(profile == 1);
  }
  PetscCall(PetscOptionsBool("-mesh_coarsen_only", "Stop after mesh coarsening (no solve)", "ns_exo_overlap_test.cxx", user->meshCoarsenOnly, &user->meshCoarsenOnly, NULL));
  PetscCall(PetscOptionsBool("-mesh_coarsen_serial_first", "Coarsen undistributed mesh with MMG, then ParMETIS distribute", "ns_exo_overlap_test.cxx", user->meshCoarsenSerialFirst, &user->meshCoarsenSerialFirst, NULL));
  PetscCall(PetscOptionsBool("-mesh_interp_probe", "After setup, build interpolation and exit (no TS)", "ns_exo_overlap_test.cxx", user->meshInterpProbe, &user->meshInterpProbe, NULL));
  PetscCall(PetscOptionsBool("-mesh_repart_both", "ParMETIS-recut every hierarchy level independently", "ns_exo_overlap_test.cxx", user->meshRepartBoth, &user->meshRepartBoth, NULL));
  PetscCall(PetscOptionsBool("-mesh_coarse_skip_bc", "After DMCopyDisc, drop coarse DS boundaries so wall/inlet stay unconstrained in P/RAP", "ns_exo_overlap_test.cxx", user->meshCoarseSkipBc, &user->meshCoarseSkipBc, NULL));
  PetscCall(PetscOptionsInt("-mesh_fine_overlap", "Fine-level cell overlap (-1: use -dm_distribute_overlap)", "ns_exo_overlap_test.cxx", user->meshFineOverlap, &user->meshFineOverlap, NULL));
  PetscCall(PetscOptionsInt("-mesh_coarse_overlap", "Coarse-level cell overlap (-1: same as fine)", "ns_exo_overlap_test.cxx", user->meshCoarseOverlap, &user->meshCoarseOverlap, NULL));
  PetscCall(PetscOptionsString("-mesh_coarse_repart", "Coarse recut: none|parmetis|wrap", "ns_exo_overlap_test.cxx", user->meshCoarseRepart, user->meshCoarseRepart, sizeof(user->meshCoarseRepart), NULL));
  PetscCall(PetscOptionsString("-mesh_coarse", "Independent coarse Exodus (skip ParMMG); wrap-cut after fine ParMETIS", "ns_exo_overlap_test.cxx", user->meshCoarseFile, user->meshCoarseFile, sizeof(user->meshCoarseFile), NULL));
  PetscCall(PetscOptionsString("-centerline", "1D centerline graph (centerline_graph.txt); additive coarse PC", "ns_exo_overlap_test.cxx", user->centerlineFile, user->centerlineFile, sizeof(user->centerlineFile), NULL));
  PetscCall(PetscOptionsBool("-centerline_setup_only", "Build 1D Stokes + R/E then exit (no TS)", "ns_exo_overlap_test.cxx", user->centerlineSetupOnly, &user->centerlineSetupOnly, NULL));
  PetscCall(PetscOptionsString("-mesh_hierarchy_vtk_dir", "Write each ParMMG coarse-chain mesh as VTU in this directory", "ns_exo_overlap_test.cxx", user->meshHierarchyVtkDir, user->meshHierarchyVtkDir, sizeof(user->meshHierarchyVtkDir), NULL));
  PetscOptionsEnd();
  if (user->benchCycle>=0) {
    PetscCheck(user->benchPhase==BENCH_LINEAR && user->physics==PHYS_NS && !user->benchReplay && !user->benchSnapshotDir[0],PETSC_COMM_WORLD,PETSC_ERR_SUP,"Explicit-cycle pilot supports only initial frozen NS linear systems, not steady/TS/replay");
    PetscBool postOption;
    PetscCall(PetscOptionsHasName(NULL,NULL,"-bench_post_ilu_levels",&postOption));
    PetscCheck(!postOption,PETSC_COMM_WORLD,PETSC_ERR_SUP,"Explicit-cycle pilot requires shared post factors and forbids independent post parameters");
    if (user->benchCycle<=1) {
      PetscCheck(!user->meshCoarseFile[0] && !user->centerlineFile[0] && !user->parmmgCoarsenLevels && !user->meshCoarsenSerialFirst && !user->meshRepartBoth && !user->meshInterpProbe,PETSC_COMM_WORLD,PETSC_ERR_ARG_INCOMP,"Local-only cycles cannot load/generate a coarse hierarchy or graph");
      const char *forbidden[]={"-dm_refine","-dm_refine_hierarchy","-dm_coarsen","-dm_coarsen_hierarchy","-dm_plex_transform_type","-mesh_coarse_repart","-bench_coarse_weight","-centerline_galerkin","-centerline_residual","-centerline_diagnostic","-centerline_full_pressure"};
      for (const char *name:forbidden) {
        PetscBool present;
        PetscCall(PetscOptionsHasName(NULL,NULL,name,&present));
        PetscCheck(!present,PETSC_COMM_WORLD,PETSC_ERR_ARG_INCOMP,"Local-only cycle forbids %s",name);
      }
    }
  }
  {
    PetscInt  defOvl = 0;
    PetscBool none = PETSC_FALSE, parmetis = PETSC_FALSE, wrap = PETSC_FALSE;

    PetscCall(PetscOptionsGetInt(NULL, NULL, "-dm_distribute_overlap", &defOvl, NULL));
    if (user->meshFineOverlap < 0) user->meshFineOverlap = defOvl;
    if (user->meshCoarseOverlap < 0) user->meshCoarseOverlap = user->meshFineOverlap;
    PetscCall(PetscStrcmp(user->meshCoarseRepart, "none", &none));
    PetscCall(PetscStrcmp(user->meshCoarseRepart, "parmetis", &parmetis));
    PetscCall(PetscStrcmp(user->meshCoarseRepart, "wrap", &wrap));
    PetscCheck(none || parmetis || wrap, PETSC_COMM_WORLD, PETSC_ERR_USER, "-mesh_coarse_repart must be none, parmetis, or wrap, got %s", user->meshCoarseRepart);
    if (wrap && !user->meshCoarseFile[0] && !user->meshCoarsenSerialFirst) {
      PetscCheck(PETSC_FALSE, PETSC_COMM_WORLD, PETSC_ERR_USER, "-mesh_coarse_repart wrap needs -mesh_coarse <file> or -mesh_coarsen_serial_first");
    }
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode MeshCountCells(DM dm, PetscInt *globalCells)
{
  PetscInt cStart, cEnd, localCells;

  PetscFunctionBegin;
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  localCells = PetscMax(0, cEnd - cStart);
  PetscCallMPI(MPIU_Allreduce(&localCells, globalCells, 1, MPIU_INT, MPI_SUM, PetscObjectComm((PetscObject)dm)));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode MeshEstimateHCell(DM dm, PetscReal *hCell)
{
  MPI_Comm           comm;
  DM                 cdm;
  PetscSection       cs;
  Vec                coords;
  const PetscScalar *carr;
  PetscInt           dim, vStart, vEnd, v, d, off, globalCells;
  PetscReal          gmin[3], gmax[3], vol = 1.0;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  PetscCall(DMGetDimension(dm, &dim));
  PetscCall(DMGetCoordinateDM(dm, &cdm));
  PetscCall(DMGetCoordinateSection(dm, &cs));
  PetscCall(DMGetCoordinatesLocal(dm, &coords));
  PetscCall(DMPlexGetDepthStratum(dm, 0, &vStart, &vEnd));
  for (d = 0; d < dim; ++d) {
    gmin[d] = PETSC_MAX_REAL;
    gmax[d] = PETSC_MIN_REAL;
  }
  PetscCall(VecGetArrayRead(coords, &carr));
  for (v = vStart; v < vEnd; ++v) {
    PetscCall(PetscSectionGetOffset(cs, v, &off));
    for (d = 0; d < dim; ++d) {
      PetscReal x = PetscRealPart(carr[off + d]);
      gmin[d] = PetscMin(gmin[d], x);
      gmax[d] = PetscMax(gmax[d], x);
    }
  }
  PetscCall(VecRestoreArrayRead(coords, &carr));
  PetscCallMPI(MPIU_Allreduce(MPI_IN_PLACE, gmin, dim, MPIU_REAL, MPI_MIN, comm));
  PetscCallMPI(MPIU_Allreduce(MPI_IN_PLACE, gmax, dim, MPIU_REAL, MPI_MAX, comm));
  PetscCall(MeshCountCells(dm, &globalCells));
  for (d = 0; d < dim; ++d) vol *= PetscMax(gmax[d] - gmin[d], 1e-30);
  *hCell = PetscPowReal(vol / PetscMax(globalCells, 1), 1.0 / dim);
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode MeshOwnedLocalCells(DM dm, PetscInt *nOwned)
{
  PetscSF         sf = NULL;
  PetscInt        pStart, pEnd, cStart, cEnd, c, nleaves = 0, i, n = 0;
  const PetscInt *ilocal = NULL;
  PetscInt       *isLeaf;

  PetscFunctionBegin;
  PetscCall(DMPlexGetChart(dm, &pStart, &pEnd));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  PetscCall(PetscCalloc1(PetscMax(pEnd - pStart, (PetscInt)0), &isLeaf));
  PetscCall(DMGetPointSF(dm, &sf));
  if (sf) PetscCall(PetscSFGetGraph(sf, NULL, &nleaves, &ilocal, NULL));
  if (nleaves < 0) nleaves = 0;
  for (i = 0; i < nleaves; ++i) {
    const PetscInt p = ilocal ? ilocal[i] : i;

    if (p < pStart || p >= pEnd) continue;
    isLeaf[p - pStart] = 1;
  }
  for (c = cStart; c < cEnd; ++c) {
    if (!isLeaf[c - pStart]) ++n;
  }
  PetscCall(PetscFree(isLeaf));
  *nOwned = n;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode CoarsenAutoBounds(DM dm, PetscReal ratio, PetscReal ratioFloor, PetscReal *hMin, PetscReal *hMax, PetscBool *used)
{
  PetscReal hCell, hTarget;
  PetscInt  dim;
  PetscBool autoBounds = PETSC_TRUE;

  PetscFunctionBegin;
  *used = PETSC_FALSE;
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-mesh_coarsen_auto_bounds", &autoBounds, NULL));
  if (!autoBounds) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(DMGetDimension(dm, &dim));
  ratio = PetscMax(ratio, ratioFloor);
  PetscCall(MeshEstimateHCell(dm, &hCell));
  hTarget = hCell * PetscPowReal(1.0 / ratio, 1.0 / dim);
  *hMin   = PetscMax(0.25 * hTarget, 1e-3);
  *hMax   = PetscMax(4.0 * hTarget, hCell * 1.5);
  *used   = PETSC_TRUE;
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "  metric auto bounds: h_cell %g h_target %g (ratio %g) -> h_min %g h_max %g\n", (double)hCell, (double)hTarget, (double)ratio, (double)*hMin, (double)*hMax));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Signed tet |J|; negative means inverted. Also returns FVM volume when available. */
static PetscErrorCode MeshFillDetJ(DM dm, Vec locv, PetscInt *nOwned, PetscInt *nNeg, PetscInt *nTiny, PetscReal *detMin, PetscReal *detMax, PetscReal *detSum, PetscReal *volMin, PetscReal *volMax)
{
  DM              vdm;
  PetscSection    section;
  PetscSF         sf = NULL;
  PetscInt        pStart, pEnd, cStart, cEnd, c, nleaves = 0, i, nown = 0, nneg = 0, ntiny = 0;
  const PetscInt *ilocal = NULL;
  PetscInt       *isLeaf;
  PetscScalar    *a;
  PetscReal       dmin = PETSC_MAX_REAL, dmax = PETSC_MIN_REAL, dsum = 0.0, vmin = PETSC_MAX_REAL, vmax = PETSC_MIN_REAL;
  PetscReal       v0[3], J[9], invJ[9];

  PetscFunctionBegin;
  PetscCall(DMPlexGetChart(dm, &pStart, &pEnd));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  PetscCall(PetscCalloc1(PetscMax(pEnd - pStart, (PetscInt)0), &isLeaf));
  PetscCall(DMGetPointSF(dm, &sf));
  if (sf) PetscCall(PetscSFGetGraph(sf, NULL, &nleaves, &ilocal, NULL));
  if (nleaves < 0) nleaves = 0;
  for (i = 0; i < nleaves; ++i) {
    const PetscInt p = ilocal ? ilocal[i] : i;

    if (p < pStart || p >= pEnd) continue;
    isLeaf[p - pStart] = 1;
  }
  PetscCall(VecGetDM(locv, &vdm));
  PetscCheck(vdm, PetscObjectComm((PetscObject)dm), PETSC_ERR_ARG_WRONGSTATE, "detJ Vec has no DM");
  PetscCall(DMGetLocalSection(vdm, &section));
  PetscCall(VecZeroEntries(locv));
  PetscCall(VecGetArray(locv, &a));
  for (c = cStart; c < cEnd; ++c) {
    PetscReal   detJ = 0.0, vol = 0.0;
    PetscInt    off;
    PetscBool   owned = (PetscBool)!isLeaf[c - pStart];

    PetscCall(DMPlexComputeCellGeometryAffineFEM(dm, c, v0, J, invJ, &detJ));
    vol = PetscAbsReal(detJ) / 6.0;
    PetscCall(PetscSectionGetOffset(section, c, &off));
    if (off >= 0) a[off] = (PetscScalar)detJ;
    if (!owned) continue;
    ++nown;
    dsum += detJ;
    dmin = PetscMin(dmin, detJ);
    dmax = PetscMax(dmax, detJ);
    vmin = PetscMin(vmin, vol);
    vmax = PetscMax(vmax, vol);
    if (detJ <= 0.0) ++nneg;
    if (vol < 1e-18) ++ntiny;
  }
  PetscCall(VecRestoreArray(locv, &a));
  PetscCall(PetscFree(isLeaf));
  if (!nown) {
    /* Keep +/- inf extrema so Allreduce MIN/MAX ignore empty ranks. */
    dsum = 0.0;
  }
  *nOwned = nown;
  *nNeg   = nneg;
  *nTiny  = ntiny;
  *detMin = dmin;
  *detMax = dmax;
  *detSum = dsum;
  *volMin = vmin;
  *volMax = vmax;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode MeshGetLeafMask(DM, PetscInt **, PetscInt *, PetscInt *);

static PetscErrorCode MeshCreateCellScalarVec(DM dm, const char *name, PetscBool includeHalo, DM *cdm, Vec *locv)
{
  PetscSection section;
  PetscInt     cStart, cEnd, c;

  PetscFunctionBegin;
  PetscCall(DMClone(dm, cdm));
  if (includeHalo) {
    PetscCall(DMRemoveLabel(*cdm, "vtk", NULL));
    PetscCall(DMRemoveLabel(*cdm, "ghost", NULL));
  }
  PetscCall(DMPlexGetHeightStratum(*cdm, 0, &cStart, &cEnd));
  PetscCall(PetscSectionCreate(PetscObjectComm((PetscObject)*cdm), &section));
  PetscCall(PetscSectionSetNumFields(section, 1));
  PetscCall(PetscSectionSetFieldName(section, 0, name));
  PetscCall(PetscSectionSetFieldComponents(section, 0, 1));
  PetscCall(PetscSectionSetChart(section, cStart, cEnd));
  for (c = cStart; c < cEnd; ++c) {
    PetscCall(PetscSectionSetDof(section, c, 1));
    PetscCall(PetscSectionSetFieldDof(section, c, 0, 1));
  }
  PetscCall(PetscSectionSetUp(section));
  PetscCall(DMSetLocalSection(*cdm, section));
  PetscCall(PetscSectionDestroy(&section));
  PetscCall(DMCreateLocalVector(*cdm, locv));
  PetscCall(PetscObjectSetName((PetscObject)*locv, name));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode MeshCreateDetJVec(DM dm, DM *cdm, Vec *locv)
{
  PetscFunctionBegin;
  PetscCall(MeshCreateCellScalarVec(dm, "detJ", PETSC_FALSE, cdm, locv));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WriteCellScalarVTK(DM dm, Vec locv, const char *filename)
{
  PetscViewer viewer;
  MPI_Comm    comm;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  PetscCall(PetscViewerVTKOpen(comm, filename, FILE_MODE_WRITE, &viewer));
  PetscCall(PetscViewerPushFormat(viewer, PETSC_VIEWER_VTK_VTU));
  PetscCall(VecView(locv, viewer));
  PetscCall(PetscViewerPopFormat(viewer));
  PetscCall(PetscViewerDestroy(&viewer));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* owned[] / ownerRank[] are length (cEnd-cStart). Halo cells get ownerRank from the Point SF. */
static PetscErrorCode MeshFillOwnedAndOwnerRank(DM dm, PetscScalar owned[], PetscScalar ownerRank[])
{
  PetscSF            sf     = NULL;
  PetscInt          *isLeaf = NULL;
  PetscInt           pStart, pEnd, cStart, cEnd, c, nleaves = 0, i;
  const PetscInt    *ilocal  = NULL;
  const PetscSFNode *iremote = NULL;
  PetscMPIInt        rank;

  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(PetscObjectComm((PetscObject)dm), &rank));
  PetscCall(MeshGetLeafMask(dm, &isLeaf, &pStart, &pEnd));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  PetscCall(DMGetPointSF(dm, &sf));
  if (sf) PetscCall(PetscSFGetGraph(sf, NULL, &nleaves, &ilocal, &iremote));
  if (nleaves < 0) nleaves = 0;
  for (c = cStart; c < cEnd; ++c) {
    PetscBool leaf = (PetscBool)isLeaf[c - pStart];

    if (owned) owned[c - cStart] = leaf ? 0.0 : 1.0;
    if (ownerRank) ownerRank[c - cStart] = (PetscScalar)rank;
  }
  for (i = 0; i < nleaves && iremote; ++i) {
    const PetscInt p = ilocal ? ilocal[i] : i;

    if (p < cStart || p >= cEnd) continue;
    if (ownerRank) ownerRank[p - cStart] = (PetscScalar)iremote[i].rank;
  }
  PetscCall(PetscFree(isLeaf));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode PrintMeshLevelQuality(DM dm, PetscInt level, PetscInt fineOwned)
{
  DM          cdm = NULL;
  Vec         locv = NULL;
  MPI_Comm    comm;
  PetscInt    locOwned, locNeg, locTiny, globOwned, globNeg, globTiny, locSum;
  PetscInt    omin, omax;
  PetscReal   dmin, dmax, dsum, vmin, vmax;
  PetscReal   gdmin, gdmax, gdsum, gvmin, gvmax, oavg;
  PetscMPIInt size;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  PetscCallMPI(MPI_Comm_size(comm, &size));
  PetscCall(MeshCreateDetJVec(dm, &cdm, &locv));
  PetscCall(MeshFillDetJ(dm, locv, &locOwned, &locNeg, &locTiny, &dmin, &dmax, &dsum, &vmin, &vmax));
  locSum = locOwned;
  PetscCallMPI(MPIU_Allreduce(&locSum, &globOwned, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&locNeg, &globNeg, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&locTiny, &globTiny, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&locOwned, &omin, 1, MPIU_INT, MPI_MIN, comm));
  PetscCallMPI(MPIU_Allreduce(&locOwned, &omax, 1, MPIU_INT, MPI_MAX, comm));
  PetscCallMPI(MPIU_Allreduce(&dmin, &gdmin, 1, MPIU_REAL, MPI_MIN, comm));
  PetscCallMPI(MPIU_Allreduce(&dmax, &gdmax, 1, MPIU_REAL, MPI_MAX, comm));
  PetscCallMPI(MPIU_Allreduce(&dsum, &gdsum, 1, MPIU_REAL, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&vmin, &gvmin, 1, MPIU_REAL, MPI_MIN, comm));
  PetscCallMPI(MPIU_Allreduce(&vmax, &gvmax, 1, MPIU_REAL, MPI_MAX, comm));
  oavg = globOwned / (PetscReal)PetscMax(size, 1);
  if (fineOwned > 0 && globOwned > 0) {
    PetscCall(PetscPrintf(comm, "  level %" PetscInt_FMT ": %" PetscInt_FMT " owned cells (L0/L%" PetscInt_FMT " = %.2fx), rank owned min/avg/max %" PetscInt_FMT "/%.0f/%" PetscInt_FMT "\n", level, globOwned, level, (double)((PetscReal)fineOwned / (PetscReal)globOwned), omin, (double)oavg, omax));
  } else {
    PetscCall(PetscPrintf(comm, "  level %" PetscInt_FMT ": %" PetscInt_FMT " owned cells, rank owned min/avg/max %" PetscInt_FMT "/%.0f/%" PetscInt_FMT "\n", level, globOwned, omin, (double)oavg, omax));
  }
  PetscCall(PetscPrintf(comm, "    quality detJ min/mean/max %g/%g/%g  vol min/max %g/%g  inverted %" PetscInt_FMT " tiny_vol %" PetscInt_FMT "\n", (double)gdmin, globOwned ? (double)(gdsum / (PetscReal)globOwned) : 0.0, (double)gdmax, (double)gvmin, (double)gvmax, globNeg, globTiny));
  PetscCall(VecDestroy(&locv));
  PetscCall(DMDestroy(&cdm));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode PrintMeshHierarchy(DM dm)
{
  DM       cdm;
  PetscInt level, fineOwned = 0, locOwned;

  PetscFunctionBegin;
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "Mesh hierarchy (ParMMG / DM coarse chain):\n"));
  PetscCall(MeshOwnedLocalCells(dm, &locOwned));
  PetscCallMPI(MPIU_Allreduce(&locOwned, &fineOwned, 1, MPIU_INT, MPI_SUM, PetscObjectComm((PetscObject)dm)));
  for (level = 0, cdm = dm; cdm; ++level) {
    PetscCall(PrintMeshLevelQuality(cdm, level, fineOwned));
    PetscCall(DMGetCoarseDM(cdm, &cdm));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WriteMeshHierarchyVTK(DM dm, const char *dir)
{
  DM          cdm, qdm;
  Vec         locv;
  PetscInt    level, globOwned, locOwned, locNeg, locTiny;
  PetscReal   dmin, dmax, dsum, vmin, vmax;
  PetscViewer viewer;
  char        filename[PETSC_MAX_PATH_LEN];
  MPI_Comm    comm;

  PetscFunctionBegin;
  if (!dir || !dir[0]) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  PetscCall(VtkMonitorEnsureDir(dir));
  for (level = 0, cdm = dm; cdm; ++level) {
    PetscCall(PetscSNPrintf(filename, sizeof(filename), "%s/level_%" PetscInt_FMT ".vtu", dir, level));
    PetscCall(MeshCreateDetJVec(cdm, &qdm, &locv));
    PetscCall(MeshFillDetJ(cdm, locv, &locOwned, &locNeg, &locTiny, &dmin, &dmax, &dsum, &vmin, &vmax));
    PetscCallMPI(MPIU_Allreduce(&locOwned, &globOwned, 1, MPIU_INT, MPI_SUM, comm));
    PetscCall(PetscViewerVTKOpen(comm, filename, FILE_MODE_WRITE, &viewer));
    PetscCall(PetscViewerPushFormat(viewer, PETSC_VIEWER_VTK_VTU));
    PetscCall(VecView(locv, viewer));
    PetscCall(PetscViewerPopFormat(viewer));
    PetscCall(PetscViewerDestroy(&viewer));
    PetscCall(PetscPrintf(comm, "Wrote %s (%" PetscInt_FMT " owned cells, cell field detJ)\n", filename, globOwned));
    PetscCall(VecDestroy(&locv));
    PetscCall(DMDestroy(&qdm));
    PetscCall(DMGetCoarseDM(cdm, &cdm));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode CoarsenMeshParMMG(DM dm, PetscInt nlevels, PetscBool work6Coarsening)
{
  MPI_Comm    comm;
  DM          cdm, ncdm;
  DMLabel     bdLabel = NULL;
  PetscInt    level, globalCells;
  PetscReal   target, scaling;
  PetscMPIInt size, rank;
  const char *adaptor;
  PetscBool   serialFirst = PETSC_FALSE;

  PetscFunctionBegin;
  if (!nlevels) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  PetscCallMPI(MPI_Comm_size(comm, &size));
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-mesh_coarsen_serial_first", &serialFirst, NULL));

  if (serialFirst && size > 1) {
    DM             serial = NULL, source = NULL, parent = dm;
    PetscErrorCode error = PETSC_SUCCESS;

    /* Complete the rank-local MMG work before the world communicator resumes. */
    if (!rank) {
      error = MeshCopyRoot(dm, PETSC_COMM_SELF, &serial);
      if (!error) error = CoarsenMeshParMMG(serial, nlevels, work6Coarsening);
    }
    PetscCallMPI(MPI_Bcast(&error, 1, MPI_INT, 0, comm));
    PetscCheck(!error, comm, error, "Serial MMG failed on rank zero");
    if (!rank) source = serial;
    for (PetscInt level = 0; level < nlevels; ++level) {
      DM coarse;

      if (!rank) PetscCall(DMGetCoarseDM(source, &source));
      PetscCall(MeshCopyRoot(source, comm, &coarse));
      PetscCall(DMSetCoarseDM(parent, coarse));
      PetscCall(DMDestroy(&coarse));
      PetscCall(DMGetCoarseDM(parent, &parent));
    }
    if (!rank) PetscCall(DMDestroy(&serial));
    PetscCall(PetscPrintf(comm, "Serial MMG completed on rank zero with PETSC_COMM_SELF; published %" PetscInt_FMT " coarse levels on the mesh communicator\n", nlevels));
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  adaptor = (size == 1 || serialFirst) ? "mmg" : "parmmg";
  PetscCall(MeshCountCells(dm, &globalCells));
  PetscCall(PetscOptionsSetValue(NULL, "-dm_adaptor", adaptor));
  /* Freeze partition interfaces during remesh and skip the final ParMMG graph
     rebalance so each coarse level stays on the same ranks as its parent. */
  {
    PetscBool setNobal = PETSC_FALSE, nobal = PETSC_TRUE;

    PetscCall(PetscOptionsHasName(NULL, NULL, "-dm_plex_metric_nobalancing", &setNobal));
    if (!setNobal) PetscCall(PetscOptionsSetValue(NULL, "-dm_plex_metric_nobalancing", "1"));
    PetscCall(PetscOptionsGetBool(NULL, NULL, "-dm_plex_metric_nobalancing", &nobal, NULL));
    PetscCall(PetscPrintf(comm, "%s coarsening: fine mesh %" PetscInt_FMT " cells, %" PetscInt_FMT " level(s), freeze interfaces, nobalancing %s\n", adaptor, globalCells, nlevels, nobal ? "on" : "off"));
  }
  cdm = dm;
  for (level = 0; level < nlevels; ++level) {
    Vec       metric = NULL, metricNorm = NULL, det = NULL;
    PetscReal ratio = 0.5, hsiz = 0.0, autoHMin = 0.0, autoHMax = 0.0;
    PetscBool useHsiz = PETSC_FALSE, useAuto = PETSC_FALSE;

    PetscCall(MeshCountCells(cdm, &globalCells));
    PetscCall(PetscOptionsGetReal(NULL, NULL, "-mesh_coarsen_ratio", &ratio, NULL));
    PetscCall(PetscOptionsGetReal(NULL, NULL, "-mesh_coarsen_hsiz", &hsiz, NULL));
    if (hsiz > 0.0) {
      PetscReal growth = 2.0;

      useHsiz = PETSC_TRUE;
      PetscCall(PetscOptionsGetReal(NULL, NULL, "-mesh_coarsen_hsiz_growth", &growth, NULL));
      if (growth < 1.0) growth = 1.0;
      hsiz *= PetscPowReal(growth, (PetscReal)level);
    }
    if (!useHsiz) {
      target = (PetscReal)globalCells * ratio;
      target = PetscMax(target, work6Coarsening ? 1000.0 : 100.0);
      PetscCall(PetscPrintf(comm, "  %s level %" PetscInt_FMT ": %" PetscInt_FMT " cells, target complexity %g\n", adaptor, level + 1, globalCells, (double)target));
      PetscCall(CoarsenAutoBounds(cdm, ratio, work6Coarsening ? 1.e-3 : 1.e-6, &autoHMin, &autoHMax, &useAuto));
      if (useAuto) {
        PetscCall(DMPlexMetricSetMinimumMagnitude(cdm, autoHMin));
        PetscCall(DMPlexMetricSetMaximumMagnitude(cdm, autoHMax));
        PetscCall(DMPlexMetricSetGradationFactor(cdm, 1.3));
      }
    } else {
      PetscCall(PetscPrintf(comm, "  %s level %" PetscInt_FMT ": %" PetscInt_FMT " cells, hsiz %g (MMG -hsiz mode)\n", adaptor, level + 1, globalCells, (double)hsiz));
    }
    {
      PetscReal hMin = 0.0, hMax = 0.0, hausd = 0.0;

      if (useHsiz) {
        PetscReal hminFrac = 0.8;
        PetscBool noSurf   = PETSC_FALSE;

        PetscCall(PetscOptionsGetReal(NULL, NULL, "-mesh_coarsen_hmin_frac", &hminFrac, NULL));
        if (hminFrac <= 0.0) hminFrac = 0.8;
        if (hminFrac > 1.0) hminFrac = 1.0;
        PetscCall(PetscOptionsGetBool(NULL, NULL, "-dm_plex_metric_no_surf", &noSurf, NULL));
        hMin  = PetscMax(hminFrac * hsiz, work6Coarsening ? 1.e-8 : 1.e-3);
        hMax  = work6Coarsening ? 4.0 * hsiz : PetscMax(4.0 * hsiz, 1.0);
        hausd = work6Coarsening ? hsiz : PetscMax(hsiz, 0.2);
        PetscCall(DMPlexMetricSetMinimumMagnitude(cdm, hMin));
        PetscCall(DMPlexMetricSetMaximumMagnitude(cdm, hMax));
        PetscCall(DMPlexMetricSetHausdorffNumber(cdm, hausd));
        PetscCall(DMPlexMetricSetGradationFactor(cdm, 1.3));
        PetscCall(PetscPrintf(comm, "    hmin_frac %g no_surf %s\n", (double)hminFrac, noSurf ? "on" : "off"));
      }
      PetscCall(DMPlexMetricSetFromOptions(cdm));
      /* CLI metric defaults would freeze every level to the L1 sizes; put per-level bounds back. */
      if (useHsiz) {
        PetscCall(DMPlexMetricSetMinimumMagnitude(cdm, hMin));
        PetscCall(DMPlexMetricSetMaximumMagnitude(cdm, hMax));
        PetscCall(DMPlexMetricSetHausdorffNumber(cdm, hausd));
        PetscCall(PetscPrintf(comm, "    metric bounds h_min %g h_max %g hausd %g\n", (double)hMin, (double)hMax, (double)hausd));
      } else if (useAuto && !work6Coarsening) {
        PetscCall(DMPlexMetricSetMinimumMagnitude(cdm, autoHMin));
        PetscCall(DMPlexMetricSetMaximumMagnitude(cdm, autoHMax));
        PetscCall(PetscPrintf(comm, "    metric bounds restored h_min %g h_max %g (ratio mode)\n", (double)autoHMin, (double)autoHMax));
      }
      PetscCall(DMGetLabel(cdm, "Face Sets", &bdLabel));
      PetscCall(DMPlexMetricSetUniform(cdm, PETSC_TRUE));
      PetscCall(DMPlexMetricSetIsotropic(cdm, PETSC_TRUE));
      if (useHsiz) {
        PetscReal met = 1.0 / (hsiz * hsiz);
        PetscCall(DMPlexMetricCreateUniform(cdm, 0, met, &metric));
        PetscCall(VecDuplicate(metric, &metricNorm));
        PetscCall(VecDuplicate(metric, &det));
        PetscCall(DMPlexMetricEnforceSPD(cdm, metric, PETSC_TRUE, PETSC_TRUE, metricNorm, det));
      } else {
        PetscCall(DMPlexMetricSetTargetComplexity(cdm, target));
        scaling = 1.0;
        PetscCall(DMPlexMetricCreateUniform(cdm, 0, scaling, &metric));
        PetscCall(VecDuplicate(metric, &metricNorm));
        PetscCall(VecDuplicate(metric, &det));
        PetscCall(DMPlexMetricNormalize(cdm, metric, PETSC_TRUE, PETSC_TRUE, metricNorm, det));
      }
      /* ParMMG/MMG call DMLabelGetBounds on bdLabel, which freezes a face-only
         bit-index. DMPlexLabelComplete later adds vertices and then crashes.
         Pass a duplicate so the live Face Sets index stays unset. */
      {
        DMLabel bdCopy = NULL;

        if (bdLabel) PetscCall(DMLabelDuplicate(bdLabel, &bdCopy));
        PetscCall(DMAdaptMetric(cdm, metricNorm, bdCopy, NULL, &ncdm));
        PetscCall(DMLabelDestroy(&bdCopy));
      }
      PetscCall(VecDestroy(&det));
      PetscCall(VecDestroy(&metric));
      PetscCall(VecDestroy(&metricNorm));
      PetscCheck(ncdm, comm, PETSC_ERR_LIB, "%s coarsening failed at level %" PetscInt_FMT, adaptor, level + 1);
      PetscCall(DMSetCoarseDM(cdm, ncdm));
      PetscCall(DMDestroy(&ncdm));
      PetscCall(DMGetCoarseDM(cdm, &cdm));
    }
    PetscCall(MeshCountCells(cdm, &globalCells));
    PetscCall(PetscPrintf(comm, "  %s level %" PetscInt_FMT " result: %" PetscInt_FMT " cells\n", adaptor, level + 1, globalCells));
  }
  /* Drop any face-only index left on hierarchy Face Sets (L1 is used as the
     source label for the next coarsen). DMAddBoundary needs an unset index. */
  for (cdm = dm; cdm;) {
    PetscCall(DMGetLabel(cdm, "Face Sets", &bdLabel));
    if (bdLabel) PetscCall(DMLabelDestroyIndex(bdLabel));
    PetscCall(DMGetCoarseDM(cdm, &cdm));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode MeshGetLeafMask(DM dm, PetscInt **isLeaf, PetscInt *pStartOut, PetscInt *pEndOut)
{
  PetscSF         sf = NULL;
  PetscInt        pStart, pEnd, nleaves = 0, i;
  const PetscInt *ilocal = NULL;

  PetscFunctionBegin;
  PetscCall(DMPlexGetChart(dm, &pStart, &pEnd));
  PetscCall(PetscCalloc1(PetscMax(pEnd - pStart, (PetscInt)0), isLeaf));
  PetscCall(DMGetPointSF(dm, &sf));
  if (sf) PetscCall(PetscSFGetGraph(sf, NULL, &nleaves, &ilocal, NULL));
  if (nleaves < 0) nleaves = 0;
  for (i = 0; i < nleaves; ++i) {
    const PetscInt p = ilocal ? ilocal[i] : i;

    if (p < pStart || p >= pEnd) continue;
    (*isLeaf)[p - pStart] = 1;
  }
  *pStartOut = pStart;
  *pEndOut   = pEnd;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ReportGhostHalo(DM dm, PetscInt level)
{
  DMLabel         ghost = NULL, vtk = NULL;
  MPI_Comm        comm;
  PetscInt       *isLeaf = NULL;
  PetscInt        pStart, pEnd, cStart, cEnd, c, nLocal, nOwned, nHalo, nGhostLab, nVtk, nLeafCell, nMismatch;
  PetscInt        gLocal, gOwned, gHalo, gGhost, gVtk, gLeaf, gMis, oMin, oMax;
  PetscMPIInt     rank;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCall(MeshGetLeafMask(dm, &isLeaf, &pStart, &pEnd));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  PetscCall(DMGetLabel(dm, "ghost", &ghost));
  PetscCall(DMGetLabel(dm, "vtk", &vtk));
  nLocal = cEnd - cStart;
  nOwned = nHalo = nGhostLab = nVtk = nLeafCell = nMismatch = 0;
  for (c = cStart; c < cEnd; ++c) {
    PetscInt gv = -1, vv = -1;
    PetscBool leaf = (PetscBool)isLeaf[c - pStart];

    if (leaf) ++nLeafCell;
    else ++nOwned;
    if (ghost) PetscCall(DMLabelGetValue(ghost, c, &gv));
    if (vtk) PetscCall(DMLabelGetValue(vtk, c, &vv));
    if (gv > 0) ++nGhostLab;
    if (vv > 0) ++nVtk;
    if (leaf) ++nHalo;
    if ((leaf && gv <= 0) || (!leaf && gv > 0) || (leaf && vv > 0) || (!leaf && vv <= 0)) ++nMismatch;
  }
  PetscCall(PetscFree(isLeaf));
  PetscCallMPI(MPIU_Allreduce(&nLocal, &gLocal, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&nOwned, &gOwned, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&nHalo, &gHalo, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&nGhostLab, &gGhost, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&nVtk, &gVtk, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&nLeafCell, &gLeaf, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&nMismatch, &gMis, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&nOwned, &oMin, 1, MPIU_INT, MPI_MIN, comm));
  PetscCallMPI(MPIU_Allreduce(&nOwned, &oMax, 1, MPIU_INT, MPI_MAX, comm));
  PetscCall(PetscSynchronizedPrintf(comm, "  ghost-halo level %" PetscInt_FMT " rank %d local %" PetscInt_FMT " owned %" PetscInt_FMT " halo %" PetscInt_FMT " ghostLabel %" PetscInt_FMT " vtkLabel %" PetscInt_FMT " sfLeafCells %" PetscInt_FMT " mismatch %" PetscInt_FMT "\n", level, (int)rank, nLocal, nOwned, nHalo, nGhostLab, nVtk, nLeafCell, nMismatch));
  PetscCall(PetscSynchronizedFlush(comm, PETSC_STDOUT));
  PetscCall(PetscPrintf(comm, "  ghost-halo level %" PetscInt_FMT " SUM local %" PetscInt_FMT " owned %" PetscInt_FMT " halo %" PetscInt_FMT " ghostLabel %" PetscInt_FMT " vtk %" PetscInt_FMT " sfLeaf %" PetscInt_FMT " mismatch %" PetscInt_FMT " owned min/max %" PetscInt_FMT "/%" PetscInt_FMT " (ghost==halo==sfLeaf, vtk==owned)\n", level, gLocal, gOwned, gHalo, gGhost, gVtk, gLeaf, gMis, oMin, oMax));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Linux per-process resident high-water marks include mesh loading and BC
   replication. Their sum is a sum of individual maxima, not a simultaneous
   node peak, and shared resident pages can be counted on several ranks. */
static PetscErrorCode BenchmarkMemory(MPI_Comm comm, const char *stage)
{
  struct rusage usage;
  const PetscMPIInt available = getrusage(RUSAGE_SELF,&usage) == 0 ? 1 : 0;
  PetscMPIInt allAvailable;
  PetscInt64 bytes = available ? (PetscInt64)usage.ru_maxrss*1024 : 0, minimum, maximum, sum;
  PetscFunctionBegin;
  PetscCallMPI(MPI_Allreduce(&available,&allAvailable,1,MPI_INT,MPI_MIN,comm));
  PetscCallMPI(MPI_Allreduce(&bytes,&minimum,1,MPIU_INT64,MPI_MIN,comm));
  PetscCallMPI(MPI_Allreduce(&bytes,&maximum,1,MPIU_INT64,MPI_MAX,comm));
  PetscCallMPI(MPI_Allreduce(&bytes,&sum,1,MPIU_INT64,MPI_SUM,comm));
  PetscCall(PetscPrintf(comm,"BENCH memory stage=%s available=%d min_rank_hwm_bytes=%" PetscInt64_FMT " max_rank_hwm_bytes=%" PetscInt64_FMT " sum_rank_hwm_bytes=%" PetscInt64_FMT "\n",stage,(int)allAvailable,minimum,maximum,sum));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Observe existing call boundaries without changing mesh/input algorithms.
   Starts are not synchronized: wall_s is the maximum rank-local elapsed time,
   not a globally synchronized makespan. Parent combined stages can contain
   child-stage logging; they must not be added to their children. */
static PetscErrorCode BenchmarkConstructionStage(MPI_Comm comm, const char *stage, const char *scope, PetscLogDouble start, PetscInt level = -1, const char *parent = "none")
{
  PetscLogDouble end, elapsed, minimum, maximum;
  char memoryStage[128];

  PetscFunctionBegin;
  PetscCall(PetscTime(&end));
  elapsed = end - start;
  if (level < 0) PetscCall(PetscSNPrintf(memoryStage, sizeof(memoryStage), "construction_%s", stage));
  else PetscCall(PetscSNPrintf(memoryStage, sizeof(memoryStage), "construction_%s_L%" PetscInt_FMT, stage, level));
  PetscCall(BenchmarkMemory(comm, memoryStage));
  PetscCallMPI(MPI_Allreduce(&elapsed, &minimum, 1, MPI_DOUBLE, MPI_MIN, comm));
  PetscCallMPI(MPI_Allreduce(&elapsed, &maximum, 1, MPI_DOUBLE, MPI_MAX, comm));
  PetscCall(PetscPrintf(comm, "BENCH construction_stage stage=%s scope=%s level=%" PetscInt_FMT " parent=%s wall_s=%.9f min_rank_wall_s=%.9f max_rank_wall_s=%.9f clock=rank_elapsed_no_barrier memory_stage=%s\n", stage, scope, level, parent, (double)maximum, (double)minimum, (double)maximum, memoryStage));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ReportLocateFineOnCoarse(DM fine, DM coarse)
{
  MPI_Comm           comm, sfcomm;
  Vec                pointVec;
  PetscSF            cellSF = NULL;
  PetscSection       cs;
  Vec                coords;
  const PetscScalar *carr, *pV;
  const PetscSFNode *found = NULL;
  PetscInt          *fineLeaf = NULL, *coarseLeaf = NULL;
  PetscInt           fpS, fpE, cpS, cpE, vStart, vEnd, cStart, cEnd, dim, v, npts, i, nLocated = 0;
  PetscInt           nOwned = 0, nGhost = 0;
  PetscInt           oInOwn = 0, oInHalo = 0, oSnap = 0, oMiss = 0;
  PetscInt           gInOwn = 0, gInHalo = 0, gSnap = 0, gMiss = 0;
  PetscInt           remoteHits = 0;
  PetscInt           ownedMoved = 0, ghostMoved = 0, globalOwnedMoved, globalGhostMoved;
  PetscReal          maxOwnedMove = 0, globalMaxOwnedMove;
  PetscInt           goInOwn, goInHalo, goSnap, goMiss, ggInOwn, ggInHalo, ggSnap, ggMiss, gRemote, gOwned, gGhost;
  PetscMPIInt        result = MPI_UNEQUAL, rank;
  PetscReal          gmin[3], gmax[3];

  PetscFunctionBegin;
  if (!coarse) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscObjectGetComm((PetscObject)fine, &comm));
  PetscCall(DMGetCoordinateDim(fine, &dim));
  PetscCall(MeshGetLeafMask(fine, &fineLeaf, &fpS, &fpE));
  PetscCall(MeshGetLeafMask(coarse, &coarseLeaf, &cpS, &cpE));
  PetscCall(DMPlexGetDepthStratum(fine, 0, &vStart, &vEnd));
  PetscCall(DMPlexGetHeightStratum(coarse, 0, &cStart, &cEnd));
  PetscCall(DMGetCoordinateSection(fine, &cs));
  PetscCall(DMGetCoordinatesLocal(fine, &coords));
  PetscCall(DMGetLocalBoundingBox(coarse, gmin, gmax));
  npts = PetscMax(vEnd - vStart, (PetscInt)0);
  PetscCall(VecCreateSeq(PETSC_COMM_SELF, npts * dim, &pointVec));
  PetscCall(VecSetBlockSize(pointVec, dim));
  {
    PetscScalar *w;

    PetscCall(VecGetArray(pointVec, &w));
    PetscCall(VecGetArrayRead(coords, &carr));
    for (v = vStart; v < vEnd; ++v) {
      PetscInt off, d;

      PetscCall(PetscSectionGetOffset(cs, v, &off));
      for (d = 0; d < dim; ++d) w[(v - vStart) * dim + d] = carr[off + d];
    }
    PetscCall(VecRestoreArrayRead(coords, &carr));
    PetscCall(VecRestoreArray(pointVec, &w));
  }
  ((DM_Plex *)coarse->data)->useHashLocation = PETSC_TRUE;
  PetscCall(PetscSFCreate(PETSC_COMM_SELF, &cellSF));
  PetscCall(DMLocatePoints(coarse, pointVec, DM_POINTLOCATION_NEAREST, &cellSF));
  PetscCall(PetscObjectGetComm((PetscObject)cellSF, &sfcomm));
  PetscCallMPI(MPI_Comm_compare(sfcomm, PETSC_COMM_SELF, &result));
  PetscCall(PetscSFGetGraph(cellSF, NULL, &nLocated, NULL, &found));
  PetscCall(VecGetArrayRead(pointVec, &pV));
  PetscCall(VecGetArrayRead(coords, &carr));
  for (i = 0; i < npts; ++i) {
    PetscBool fineGhost = (vStart + i >= fpS && vStart + i < fpE) ? (PetscBool)fineLeaf[vStart + i - fpS] : PETSC_FALSE;
    PetscBool outside = PETSC_FALSE;
    PetscInt  cell = (i < nLocated && found) ? found[i].index : DMLOCATEPOINT_POINT_NOT_FOUND, d, off;
    PetscReal displacement = 0;

    if (fineGhost) ++nGhost;
    else ++nOwned;
    PetscCall(PetscSectionGetOffset(cs,vStart+i,&off));
    for (d = 0; d < dim; ++d) {
      const PetscReal x = PetscRealPart(carr[off+d]);

      if (x < gmin[d] || x > gmax[d]) outside = PETSC_TRUE;
      displacement += PetscSqr(PetscRealPart(pV[i*dim+d])-x);
    }
    if (displacement > 1.e-24) { if (fineGhost) ++ghostMoved; else ++ownedMoved; }
    if (!fineGhost) maxOwnedMove = PetscMax(maxOwnedMove,PetscSqrtReal(displacement));
    if (found && i < nLocated && found[i].rank != 0) ++remoteHits;
    if (cell < 0) {
      if (fineGhost) ++gMiss;
      else ++oMiss;
    } else {
      PetscBool cGhost = (cell >= cStart && cell < cEnd) ? (PetscBool)coarseLeaf[cell - cpS] : PETSC_TRUE;

      if (fineGhost) {
        if (cGhost) ++gInHalo;
        else ++gInOwn;
        if (outside) ++gSnap;
      } else {
        if (cGhost) ++oInHalo;
        else ++oInOwn;
        if (outside) ++oSnap;
      }
    }
  }
  PetscCall(VecRestoreArrayRead(coords, &carr));
  PetscCall(VecRestoreArrayRead(pointVec, &pV));
  PetscCall(PetscSFDestroy(&cellSF));
  PetscCall(VecDestroy(&pointVec));
  PetscCall(PetscFree(fineLeaf));
  PetscCall(PetscFree(coarseLeaf));
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCall(PetscSynchronizedPrintf(comm, "  locate rank %d owned %" PetscInt_FMT " inCoarseOwned %" PetscInt_FMT " inCoarseHalo %" PetscInt_FMT " bboxSnap %" PetscInt_FMT " NOT_FOUND %" PetscInt_FMT " ghost %" PetscInt_FMT " inCoarseOwned %" PetscInt_FMT " inCoarseHalo %" PetscInt_FMT " bboxSnap %" PetscInt_FMT " NOT_FOUND %" PetscInt_FMT " remoteHits %" PetscInt_FMT "\n", (int)rank, nOwned, oInOwn, oInHalo, oSnap, oMiss, nGhost, gInOwn, gInHalo, gSnap, gMiss, remoteHits));
  PetscCall(PetscSynchronizedFlush(comm, PETSC_STDOUT));
  PetscCallMPI(MPIU_Allreduce(&oInOwn, &goInOwn, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&oInHalo, &goInHalo, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&oSnap, &goSnap, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&oMiss, &goMiss, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&gInOwn, &ggInOwn, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&gInHalo, &ggInHalo, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&gSnap, &ggSnap, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&gMiss, &ggMiss, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&remoteHits, &gRemote, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&nOwned, &gOwned, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&nGhost, &gGhost, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&ownedMoved,&globalOwnedMoved,1,MPIU_INT,MPI_SUM,comm));
  PetscCallMPI(MPIU_Allreduce(&ghostMoved,&globalGhostMoved,1,MPIU_INT,MPI_SUM,comm));
  PetscCallMPI(MPIU_Allreduce(&maxOwnedMove,&globalMaxOwnedMove,1,MPIU_REAL,MPI_MAX,comm));
  PetscCall(PetscPrintf(comm, "  Locate comm=%s, remoteHits=%" PetscInt_FMT " (must be 0; interpolator is local NEAREST)\n", (result == MPI_IDENT || result == MPI_CONGRUENT) ? "SELF" : "NOT_SELF", gRemote));
  PetscCall(PetscPrintf(comm, "  locate owned verts %" PetscInt_FMT ": inCoarseOwned %" PetscInt_FMT " inCoarseHalo %" PetscInt_FMT " bboxSnap %" PetscInt_FMT " NOT_FOUND %" PetscInt_FMT "  hitOwnedFrac %g\n", gOwned, goInOwn, goInHalo, goSnap, goMiss, gOwned ? (double)goInOwn / (double)gOwned : 0.0));
  PetscCall(PetscPrintf(comm, "  locate ghost verts %" PetscInt_FMT ": inCoarseOwned %" PetscInt_FMT " inCoarseHalo %" PetscInt_FMT " bboxSnap %" PetscInt_FMT " NOT_FOUND %" PetscInt_FMT "\n", gGhost, ggInOwn, ggInHalo, ggSnap, ggMiss));
  PetscCall(PetscPrintf(comm,"DDCONF_LEGACY_LOCATION owned_moved=%" PetscInt_FMT " ghost_moved=%" PetscInt_FMT " max_owned_displacement=%.17g search=distributed_plex_owned_cells_only\n",globalOwnedMoved,globalGhostMoved,(double)globalMaxOwnedMove));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WriteOverlapMarkVTK(DM dm, const char *dir)
{
  DM           cdm, qdm;
  Vec          locv;
  PetscInt     level, cStart, cEnd;
  PetscScalar *owned = NULL, *orank = NULL, *a;
  char         filename[PETSC_MAX_PATH_LEN];
  MPI_Comm     comm;

  PetscFunctionBegin;
  if (!dir || !dir[0]) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  PetscCall(VtkMonitorEnsureDir(dir));
  for (level = 0, cdm = dm; cdm; ++level) {
    PetscCall(DMPlexGetHeightStratum(cdm, 0, &cStart, &cEnd));
    PetscCall(PetscMalloc2(PetscMax(cEnd - cStart, (PetscInt)0), &owned, PetscMax(cEnd - cStart, (PetscInt)0), &orank));
    PetscCall(MeshFillOwnedAndOwnerRank(cdm, owned, orank));

    PetscCall(PetscSNPrintf(filename, sizeof(filename), "%s/part_level_%" PetscInt_FMT ".vtu", dir, level));
    PetscCall(MeshCreateCellScalarVec(cdm, "rank", PETSC_FALSE, &qdm, &locv));
    PetscCall(VecGetArray(locv, &a));
    PetscCall(PetscArraycpy(a, orank, cEnd - cStart));
    PetscCall(VecRestoreArray(locv, &a));
    PetscCall(WriteCellScalarVTK(qdm, locv, filename));
    PetscCall(PetscPrintf(comm, "Wrote %s (owned cells, cell field rank)\n", filename));
    PetscCall(VecDestroy(&locv));
    PetscCall(DMDestroy(&qdm));

    PetscCall(PetscSNPrintf(filename, sizeof(filename), "%s/overlap_level_%" PetscInt_FMT ".vtu", dir, level));
    PetscCall(MeshCreateCellScalarVec(cdm, "owned", PETSC_TRUE, &qdm, &locv));
    PetscCall(VecGetArray(locv, &a));
    PetscCall(PetscArraycpy(a, owned, cEnd - cStart));
    PetscCall(VecRestoreArray(locv, &a));
    PetscCall(WriteCellScalarVTK(qdm, locv, filename));
    PetscCall(PetscPrintf(comm, "Wrote %s (all local cells including halo; owned=1 halo=0)\n", filename));
    PetscCall(VecDestroy(&locv));
    PetscCall(DMDestroy(&qdm));

    PetscCall(PetscSNPrintf(filename, sizeof(filename), "%s/owner_level_%" PetscInt_FMT ".vtu", dir, level));
    PetscCall(MeshCreateCellScalarVec(cdm, "owner", PETSC_TRUE, &qdm, &locv));
    PetscCall(VecGetArray(locv, &a));
    PetscCall(PetscArraycpy(a, orank, cEnd - cStart));
    PetscCall(VecRestoreArray(locv, &a));
    PetscCall(WriteCellScalarVTK(qdm, locv, filename));
    PetscCall(PetscPrintf(comm, "Wrote %s (all local cells; owner rank, halo painted as neighbor)\n", filename));
    PetscCall(VecDestroy(&locv));
    PetscCall(DMDestroy(&qdm));

    PetscCall(PetscFree2(owned, orank));
    PetscCall(DMGetCoarseDM(cdm, &cdm));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* 0 interior, 1 wall, 2 inlet, 3 outlet, 4 other Face Set id */
static PetscInt BcClassFromId(const BcData *bc, PetscInt id)
{
  PetscInt i;

  if (!bc || id < 0) return 0;
  for (i = 0; i < bc->numInlets; ++i) {
    if (bc->inletIds[i] == id) return 2;
  }
  for (i = 0; i < bc->numOutlets; ++i) {
    if (bc->outletIds[i] == id) return 3;
  }
  for (i = 0; i < bc->numWalls; ++i) {
    if (bc->wallIds[i] == id) return 1;
  }
  return id > 0 ? 4 : 0;
}

static PetscInt BcClassPrefer(PetscInt a, PetscInt b)
{
  const PetscInt rank[5] = {0, 2, 4, 3, 1};

  if (a < 0 || a > 4) a = 0;
  if (b < 0 || b > 4) b = 0;
  return rank[a] >= rank[b] ? a : b;
}

static PetscErrorCode MeshCreateScalarChartVec(DM dm, PetscInt pStart, PetscInt pEnd, const char *name, DM *vdm, Vec *locv)
{
  PetscSection section;
  PetscInt     p;

  PetscFunctionBegin;
  PetscCall(DMClone(dm, vdm));
  PetscCall(PetscSectionCreate(PetscObjectComm((PetscObject)*vdm), &section));
  PetscCall(PetscSectionSetNumFields(section, 1));
  PetscCall(PetscSectionSetFieldName(section, 0, name));
  PetscCall(PetscSectionSetFieldComponents(section, 0, 1));
  PetscCall(PetscSectionSetChart(section, pStart, pEnd));
  for (p = pStart; p < pEnd; ++p) {
    PetscCall(PetscSectionSetDof(section, p, 1));
    PetscCall(PetscSectionSetFieldDof(section, p, 0, 1));
  }
  PetscCall(PetscSectionSetUp(section));
  PetscCall(DMSetLocalSection(*vdm, section));
  PetscCall(PetscSectionDestroy(&section));
  PetscCall(DMCreateLocalVector(*vdm, locv));
  PetscCall(PetscObjectSetName((PetscObject)*locv, name));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode MeshFillBcClass(DM dm, const BcData *bc, PetscInt *vClass, PetscInt *cClass, PetscInt *nFace)
{
  DMLabel         label = NULL;
  PetscInt        vStart, vEnd, fStart, fEnd, cStart, cEnd, v, f, c, i;
  PetscInt        locFace[5] = {0, 0, 0, 0, 0};

  PetscFunctionBegin;
  PetscCall(DMPlexGetDepthStratum(dm, 0, &vStart, &vEnd));
  PetscCall(DMPlexGetHeightStratum(dm, 1, &fStart, &fEnd));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  for (v = vStart; v < vEnd; ++v) vClass[v - vStart] = 0;
  for (c = cStart; c < cEnd; ++c) cClass[c - cStart] = 0;
  PetscCall(DMGetLabel(dm, "Face Sets", &label));
  if (!label) PetscFunctionReturn(PETSC_SUCCESS);
  for (f = fStart; f < fEnd; ++f) {
    PetscInt        id = -1, cls;
    PetscInt       *closure = NULL, closureSize = 0, cl;

    PetscCall(DMLabelGetValue(label, f, &id));
    cls = BcClassFromId(bc, id);
    if (!cls) continue;
    locFace[cls]++;
    PetscCall(DMPlexGetTransitiveClosure(dm, f, PETSC_TRUE, &closureSize, &closure));
    for (cl = 0; cl < closureSize * 2; cl += 2) {
      const PetscInt p = closure[cl];

      if (p < vStart || p >= vEnd) continue;
      vClass[p - vStart] = BcClassPrefer(vClass[p - vStart], cls);
    }
    PetscCall(DMPlexRestoreTransitiveClosure(dm, f, PETSC_TRUE, &closureSize, &closure));
  }
  for (c = cStart; c < cEnd; ++c) {
    PetscInt        ncone = 0, cls = 0;
    const PetscInt *cone = NULL;

    PetscCall(DMPlexGetCone(dm, c, &cone));
    PetscCall(DMPlexGetConeSize(dm, c, &ncone));
    for (i = 0; i < ncone; ++i) {
      PetscInt id = -1, fcls;

      f = cone[i];
      if (f < fStart || f >= fEnd) continue;
      PetscCall(DMLabelGetValue(label, f, &id));
      fcls = BcClassFromId(bc, id);
      cls  = BcClassPrefer(cls, fcls);
    }
    cClass[c - cStart] = cls;
  }
  for (i = 0; i < 5; ++i) nFace[i] = locFace[i];
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode PrintFaceSetHierarchy(DM dm, const BcData *bc)
{
  DM          cdm;
  PetscInt    level;
  MPI_Comm    comm;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  PetscCall(PetscPrintf(comm, "Face Sets by level (faces): class 1=wall 2=inlet 3=outlet 4=other\n"));
  for (level = 0, cdm = dm; cdm; ++level) {
    PetscInt    *vClass, *cClass, nFace[5], gFace[5], vStart, vEnd, cStart, cEnd, i;
    PetscInt     nV[5] = {0, 0, 0, 0, 0}, gV[5];

    PetscCall(DMPlexGetDepthStratum(cdm, 0, &vStart, &vEnd));
    PetscCall(DMPlexGetHeightStratum(cdm, 0, &cStart, &cEnd));
    PetscCall(PetscCalloc2(PetscMax(vEnd - vStart, (PetscInt)0), &vClass, PetscMax(cEnd - cStart, (PetscInt)0), &cClass));
    PetscCall(MeshFillBcClass(cdm, bc, vClass, cClass, nFace));
    for (i = vStart; i < vEnd; ++i) nV[vClass[i - vStart]]++;
    PetscCallMPI(MPIU_Allreduce(nFace, gFace, 5, MPIU_INT, MPI_SUM, comm));
    PetscCallMPI(MPIU_Allreduce(nV, gV, 5, MPIU_INT, MPI_SUM, comm));
    PetscCall(PetscPrintf(comm, "  level %" PetscInt_FMT " faces wall/inlet/outlet/other %" PetscInt_FMT "/%" PetscInt_FMT "/%" PetscInt_FMT "/%" PetscInt_FMT "  verts wall/inlet/outlet %" PetscInt_FMT "/%" PetscInt_FMT "/%" PetscInt_FMT "\n", level, gFace[1], gFace[2], gFace[3], gFace[4], gV[1], gV[2], gV[3]));
    PetscCall(PetscFree2(vClass, cClass));
    PetscCall(DMGetCoarseDM(cdm, &cdm));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WriteFaceSetVTK(DM dm, const char *dir, const BcData *bc)
{
  DM          cdm, qdm;
  Vec         locv;
  PetscInt    level, *vClass, *cClass, nFace[5], vStart, vEnd, cStart, cEnd, i;
  PetscScalar *a;
  PetscViewer viewer;
  char        filename[PETSC_MAX_PATH_LEN];
  MPI_Comm    comm;

  PetscFunctionBegin;
  if (!dir || !dir[0]) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  PetscCall(VtkMonitorEnsureDir(dir));
  PetscCall(PetscPrintf(comm, "bcClass VTK: 0 interior, 1 wall, 2 inlet, 3 outlet, 4 other\n"));
  for (level = 0, cdm = dm; cdm; ++level) {
    PetscCall(DMPlexGetDepthStratum(cdm, 0, &vStart, &vEnd));
    PetscCall(DMPlexGetHeightStratum(cdm, 0, &cStart, &cEnd));
    PetscCall(PetscCalloc2(PetscMax(vEnd - vStart, (PetscInt)0), &vClass, PetscMax(cEnd - cStart, (PetscInt)0), &cClass));
    PetscCall(MeshFillBcClass(cdm, bc, vClass, cClass, nFace));

    PetscCall(PetscSNPrintf(filename, sizeof(filename), "%s/bc_cell_level_%" PetscInt_FMT ".vtu", dir, level));
    PetscCall(MeshCreateScalarChartVec(cdm, cStart, cEnd, "bcClass", &qdm, &locv));
    PetscCall(VecGetArray(locv, &a));
    for (i = cStart; i < cEnd; ++i) a[i - cStart] = (PetscScalar)cClass[i - cStart];
    PetscCall(VecRestoreArray(locv, &a));
    PetscCall(PetscViewerVTKOpen(comm, filename, FILE_MODE_WRITE, &viewer));
    PetscCall(PetscViewerPushFormat(viewer, PETSC_VIEWER_VTK_VTU));
    PetscCall(VecView(locv, viewer));
    PetscCall(PetscViewerPopFormat(viewer));
    PetscCall(PetscViewerDestroy(&viewer));
    PetscCall(PetscPrintf(comm, "Wrote %s (cell bcClass; Threshold>0 for boundary tets)\n", filename));
    PetscCall(VecDestroy(&locv));
    PetscCall(DMDestroy(&qdm));

    PetscCall(PetscSNPrintf(filename, sizeof(filename), "%s/bc_vert_level_%" PetscInt_FMT ".vtu", dir, level));
    PetscCall(MeshCreateScalarChartVec(cdm, vStart, vEnd, "bcClass", &qdm, &locv));
    PetscCall(VecGetArray(locv, &a));
    for (i = vStart; i < vEnd; ++i) a[i - vStart] = (PetscScalar)vClass[i - vStart];
    PetscCall(VecRestoreArray(locv, &a));
    PetscCall(PetscViewerVTKOpen(comm, filename, FILE_MODE_WRITE, &viewer));
    PetscCall(PetscViewerPushFormat(viewer, PETSC_VIEWER_VTK_VTU));
    PetscCall(VecView(locv, viewer));
    PetscCall(PetscViewerPopFormat(viewer));
    PetscCall(PetscViewerDestroy(&viewer));
    PetscCall(PetscPrintf(comm, "Wrote %s (vertex bcClass)\n", filename));
    PetscCall(VecDestroy(&locv));
    PetscCall(DMDestroy(&qdm));
    PetscCall(PetscFree2(vClass, cClass));
    PetscCall(DMGetCoarseDM(cdm, &cdm));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WriteUmagBcVTK(DM dm, Vec locX, const PetscInt *vClass, PetscInt vStart, PetscInt vEnd, const char *filename)
{
  DM           qdm;
  Vec          locv;
  PetscSection        section;
  PetscScalar        *a;
  const PetscScalar  *u;
  PetscInt     dim, v, d, off, dof;
  PetscViewer  viewer;

  PetscFunctionBegin;
  PetscCall(DMGetDimension(dm, &dim));
  PetscCall(DMGetLocalSection(dm, &section));
  PetscCall(MeshCreateScalarChartVec(dm, vStart, vEnd, "umag", &qdm, &locv));
  PetscCall(VecGetArrayRead(locX, &u));
  PetscCall(VecGetArray(locv, &a));
  for (v = vStart; v < vEnd; ++v) {
    PetscReal mag = 0.0;

    PetscCall(PetscSectionGetFieldDof(section, v, 0, &dof));
    PetscCall(PetscSectionGetFieldOffset(section, v, 0, &off));
    for (d = 0; d < PetscMin(dof, dim); ++d) mag += PetscRealPart(u[off + d]) * PetscRealPart(u[off + d]);
    a[v - vStart] = (PetscScalar)PetscSqrtReal(mag);
    (void)vClass;
  }
  PetscCall(VecRestoreArray(locv, &a));
  PetscCall(VecRestoreArrayRead(locX, &u));
  PetscCall(PetscViewerVTKOpen(PetscObjectComm((PetscObject)dm), filename, FILE_MODE_WRITE, &viewer));
  PetscCall(PetscViewerPushFormat(viewer, PETSC_VIEWER_VTK_VTU));
  PetscCall(VecView(locv, viewer));
  PetscCall(PetscViewerPopFormat(viewer));
  PetscCall(PetscViewerDestroy(&viewer));
  PetscCall(VecDestroy(&locv));
  PetscCall(DMDestroy(&qdm));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ReportLocalVelByBcClass(DM dm, Vec locX, const PetscInt *vClass, PetscInt vStart, PetscInt vEnd, const char *tag)
{
  PetscSection     section;
  const PetscScalar *u;
  PetscInt         dim, v, d, off, dof, cls;
  PetscInt         n[5] = {0, 0, 0, 0, 0}, gn[5];
  PetscReal        maxu[5], sumu[5], gmax[5], gsum[5];
  MPI_Comm         comm;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  PetscCall(DMGetDimension(dm, &dim));
  PetscCall(DMGetLocalSection(dm, &section));
  for (cls = 0; cls < 5; ++cls) {
    maxu[cls] = 0.0;
    sumu[cls] = 0.0;
  }
  PetscCall(VecGetArrayRead(locX, &u));
  for (v = vStart; v < vEnd; ++v) {
    PetscReal mag = 0.0;

    cls = vClass[v - vStart];
    if (cls < 0 || cls > 4) cls = 0;
    PetscCall(PetscSectionGetFieldDof(section, v, 0, &dof));
    PetscCall(PetscSectionGetFieldOffset(section, v, 0, &off));
    if (off < 0 || dof <= 0) continue;
    for (d = 0; d < PetscMin(dof, dim); ++d) mag += PetscRealPart(u[off + d]) * PetscRealPart(u[off + d]);
    mag = PetscSqrtReal(mag);
    n[cls]++;
    sumu[cls] += mag;
    maxu[cls] = PetscMax(maxu[cls], mag);
  }
  PetscCall(VecRestoreArrayRead(locX, &u));
  PetscCallMPI(MPIU_Allreduce(n, gn, 5, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(maxu, gmax, 5, MPIU_REAL, MPI_MAX, comm));
  PetscCallMPI(MPIU_Allreduce(sumu, gsum, 5, MPIU_REAL, MPI_SUM, comm));
  PetscCall(PetscPrintf(comm, "  %s |u| wall n=%" PetscInt_FMT " max/mean %g/%g  inlet n=%" PetscInt_FMT " max/mean %g/%g  interior n=%" PetscInt_FMT " max/mean %g/%g  outlet n=%" PetscInt_FMT " max/mean %g/%g\n", tag, gn[1], (double)gmax[1], gn[1] ? (double)(gsum[1] / (PetscReal)gn[1]) : 0.0, gn[2], (double)gmax[2], gn[2] ? (double)(gsum[2] / (PetscReal)gn[2]) : 0.0, gn[0], (double)gmax[0], gn[0] ? (double)(gsum[0] / (PetscReal)gn[0]) : 0.0, gn[3], (double)gmax[3], gn[3] ? (double)(gsum[3] / (PetscReal)gn[3]) : 0.0));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ReportSectionConstraints(DM dm, const char *tag)
{
  PetscSection ls;
  Vec          g = NULL;
  PetscInt     nall = 0, ncon = 0, gall, gcon, n = 0, N = 0, nMin, nMax;
  MPI_Comm     comm;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  PetscCall(DMGetLocalSection(dm, &ls));
  PetscCall(PetscSectionGetStorageSize(ls, &nall));
  PetscCall(PetscSectionGetConstrainedStorageSize(ls, &ncon));
  PetscCallMPI(MPIU_Allreduce(&nall, &gall, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&ncon, &gcon, 1, MPIU_INT, MPI_SUM, comm));
  PetscCall(DMCreateGlobalVector(dm, &g));
  PetscCall(VecGetSize(g, &N));
  PetscCall(VecGetLocalSize(g, &n));
  PetscCall(VecDestroy(&g));
  PetscCallMPI(MPIU_Allreduce(&n, &nMin, 1, MPIU_INT, MPI_MIN, comm));
  PetscCallMPI(MPIU_Allreduce(&n, &nMax, 1, MPIU_INT, MPI_MAX, comm));
  PetscCall(PetscPrintf(comm, "  %s global unconstrained dofs %" PetscInt_FMT " (local min/max %" PetscInt_FMT "/%" PetscInt_FMT "); local-section storage sum %" PetscInt_FMT " unconstrained-sum %" PetscInt_FMT "  essential-constrained ~%" PetscInt_FMT " (wall/inlet velocity omitted from P and the MG Vec)\n", tag, N, nMin, nMax, gall, gcon, gall > gcon ? gall - gcon : (PetscInt)0));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode DdconfTransferPressure(PetscInt, PetscReal, const PetscReal x[], PetscInt, PetscScalar value[], void *ctx)
{
  const PetscInt mode = *static_cast<PetscInt *>(ctx);
  PetscFunctionBeginUser;
  value[0] = mode == 0 ? 1.0 : mode == 1 ? 1.0 + x[0] + 2.0*x[1] - x[2] : mode == 3 ? PetscSinReal(PETSC_PI*x[0])*PetscCosReal(PETSC_PI*x[1]) + x[2]*x[2] : 0.0;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode DdconfTransferVelocity(PetscInt, PetscReal, const PetscReal x[], PetscInt Nc, PetscScalar value[], void *ctx)
{
  const PetscInt mode = *static_cast<PetscInt *>(ctx);
  PetscFunctionBeginUser;
  for (PetscInt c = 0; c < Nc; ++c) value[c] = mode == 2 ? 1.0 + c + x[c] : 0.0;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode DdconfDofCoordinate(PetscInt, PetscReal, const PetscReal[], PetscInt, PetscScalar[], void *);

/* Same five-file coordinate/component contract as the MMS export. The
   non-affine sample is a fixed coarse FE function, not an exact analytic
   fine-space function: only compare it across MPI partitions of the same mesh. */
static PetscErrorCode DdconfTransferExportDofs(DM dm, Vec value, const char *prefix)
{
  PetscViewer viewer;
  Vec coordinate;
  char path[PETSC_MAX_PATH_LEN];
  PetscErrorCode (*functions[2])(PetscInt, PetscReal, const PetscReal[], PetscInt, PetscScalar[], void *) = {DdconfDofCoordinate,DdconfDofCoordinate};
  PetscFunctionBegin;
  PetscCall(PetscSNPrintf(path,sizeof(path),"%s-solution.bin",prefix));
  PetscCall(PetscViewerBinaryOpen(PetscObjectComm((PetscObject)dm),path,FILE_MODE_WRITE,&viewer));
  PetscCall(VecView(value,viewer));
  PetscCall(PetscViewerDestroy(&viewer));
  PetscCall(VecDuplicate(value,&coordinate));
  for (PetscInt axis=0;axis<4;++axis) {
    void *contexts[2] = {&axis,&axis};
    PetscCall(DMProjectFunction(dm,0.0,functions,contexts,INSERT_VALUES,coordinate));
    PetscCall(PetscSNPrintf(path,sizeof(path),"%s-%s.bin",prefix,axis == 0 ? "x" : axis == 1 ? "y" : axis == 2 ? "z" : "component"));
    PetscCall(PetscViewerBinaryOpen(PetscObjectComm((PetscObject)dm),path,FILE_MODE_WRITE,&viewer));
    PetscCall(VecView(coordinate,viewer));
    PetscCall(PetscViewerDestroy(&viewer));
  }
  PetscCall(VecDestroy(&coordinate));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Pressure has no essential constraints for traction/RC cases. Thus constant and
   affine pressure with zero velocity are admissible global P1 coarse functions.
   Nonzero affine velocity is tested only in the explicit coarse-skip-BC
   diagnostic, never mistaken for a homogeneous-wall coarse function. */
static PetscErrorCode DdconfTransferCheck(DM fine, DM coarse, Mat interpolation, AppCtx *user)
{
  MPI_Comm comm = PetscObjectComm((PetscObject)fine);
  Vec coarseValue, fineValue, expected;
  PetscErrorCode (*functions[2])(PetscInt, PetscReal, const PetscReal[], PetscInt, PetscScalar[], void *) = {DdconfTransferVelocity, DdconfTransferPressure};
  PetscInt rows, columns;
  IS empty = NULL;
  PetscInt emptyRows = 0;
  char exportPrefix[PETSC_MAX_PATH_LEN] = "";
  PetscViewer viewer;
  PetscFunctionBegin;
  PetscCheck(user->outletBc != OUTLET_BC_DIRICHLET, comm, PETSC_ERR_ARG_INCOMP, "DDCONF pressure reproduction requires unconstrained pressure (traction/RC outlet)");
  PetscCall(MatGetSize(interpolation, &rows, &columns));
  PetscCall(MatFindZeroRows(interpolation, &empty));
  if (empty) PetscCall(ISGetSize(empty, &emptyRows));
  PetscCall(ISDestroy(&empty));
  PetscCall(DMCreateGlobalVector(coarse, &coarseValue));
  PetscCall(DMCreateGlobalVector(fine, &fineValue));
  PetscCall(VecDuplicate(fineValue, &expected));
  PetscCall(PetscOptionsGetString(NULL,NULL,"-ddconf_transfer_export_prefix",exportPrefix,sizeof(exportPrefix),NULL));
  if (exportPrefix[0]) {
    char path[PETSC_MAX_PATH_LEN];
    PetscCall(PetscSNPrintf(path,sizeof(path),"%s-P.bin",exportPrefix));
    PetscCall(PetscViewerBinaryOpen(comm,path,FILE_MODE_WRITE,&viewer));
    PetscCall(MatView(interpolation,viewer));
    PetscCall(PetscViewerDestroy(&viewer));
    DM levels[2] = {coarse,fine};
    for (PetscInt level=0;level<2;++level) {
      PetscInt count;
      char **names = NULL;
      IS *index = NULL;
      PetscCall(DMCreateFieldIS(levels[level],&count,&names,&index));
      for (PetscInt field=0;field<count;++field) {
        PetscCall(PetscSNPrintf(path,sizeof(path),"%s-%s-field%" PetscInt_FMT ".bin",exportPrefix,level ? "fine":"coarse",field));
        PetscCall(PetscViewerBinaryOpen(comm,path,FILE_MODE_WRITE,&viewer));
        PetscCall(ISView(index[field],viewer));
        PetscCall(PetscViewerDestroy(&viewer));
        PetscCall(ISDestroy(&index[field]));
        PetscCall(PetscFree(names[field]));
      }
      PetscCall(PetscFree(index));
      PetscCall(PetscFree(names));
    }
  }
  for (PetscInt mode = 0; mode < (user->meshCoarseSkipBc ? 3 : 2); ++mode) {
    void *contexts[2] = {&mode, &mode};
    PetscReal error, reference;
    PetscCall(VecZeroEntries(coarseValue));
    PetscCall(VecZeroEntries(expected));
    PetscCall(DMProjectFunction(coarse, 0.0, functions, contexts, INSERT_VALUES, coarseValue));
    PetscCall(DMProjectFunction(fine, 0.0, functions, contexts, INSERT_VALUES, expected));
    PetscCall(MatMult(interpolation, coarseValue, fineValue));
    if (exportPrefix[0]) {
      Vec vectors[3] = {coarseValue,expected,fineValue};
      const char *labels[3] = {"coarse","expected","actual"};
      for (PetscInt i=0;i<3;++i) {
        char path[PETSC_MAX_PATH_LEN];
        PetscCall(PetscSNPrintf(path,sizeof(path),"%s-mode%" PetscInt_FMT "-%s.bin",exportPrefix,mode,labels[i]));
        PetscCall(PetscViewerBinaryOpen(comm,path,FILE_MODE_WRITE,&viewer));
        PetscCall(VecView(vectors[i],viewer));
        PetscCall(PetscViewerDestroy(&viewer));
      }
    }
    PetscCall(VecNorm(expected, NORM_INFINITY, &reference));
    PetscCall(VecAXPY(fineValue, -1.0, expected));
    PetscCall(VecNorm(fineValue, NORM_INFINITY, &error));
    const PetscBool passed = (PetscBool)(!PetscIsInfOrNanReal(error) && error <= 1.e-10 * PetscMax(1.0, reference));
    const char *name = mode == 0 ? "pressure_constant" : mode == 1 ? "pressure_affine" : "velocity_affine_coarse_unconstrained";
    PetscCall(PetscPrintf(comm, "DDCONF_E2 check=%s passed=%d fine_dofs=%" PetscInt_FMT " coarse_dofs=%" PetscInt_FMT " zero_rows=%" PetscInt_FMT " max_error=%.17g reference_max=%.17g coarse_skip_bc=%d\n", name, (int)passed, rows, columns, emptyRows, (double)error, (double)reference, (int)user->meshCoarseSkipBc));
    if (!passed) user->benchFailed = PETSC_TRUE;
  }
  if (exportPrefix[0]) {
    PetscInt mode = 3;
    PetscReal norm;
    char path[PETSC_MAX_PATH_LEN];
    void *contexts[2] = {&mode,&mode};
    PetscCall(DMProjectFunction(coarse,0.0,functions,contexts,INSERT_VALUES,coarseValue));
    PetscCall(MatMult(interpolation,coarseValue,fineValue));
    PetscCall(PetscSNPrintf(path,sizeof(path),"%s-coarse-sample",exportPrefix));
    PetscCall(DdconfTransferExportDofs(coarse,coarseValue,path));
    PetscCall(PetscSNPrintf(path,sizeof(path),"%s-nonaffine",exportPrefix));
    PetscCall(DdconfTransferExportDofs(fine,fineValue,path));
    PetscCall(VecNorm(fineValue,NORM_INFINITY,&norm));
    PetscCall(PetscPrintf(comm,"DDCONF_E2_SAMPLE mode=coarse_nodal_nonaffine fine_max=%.17g comparison=across_partitions_only\n",(double)norm));
  }
  PetscCall(VecDestroy(&coarseValue));
  PetscCall(VecDestroy(&fineValue));
  PetscCall(VecDestroy(&expected));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode DdconfPressureNullspaceReport(DM dm, Mat J)
{
  MPI_Comm comm = PetscObjectComm((PetscObject)dm);
  PetscObject pressure;
  MatNullSpace fieldSpace = NULL, globalSpace = NULL, constant = NULL;
  Vec vector, image;
  PetscInt mode = 0, fields;
  PetscErrorCode (*functions[2])(PetscInt, PetscReal, const PetscReal[], PetscInt, PetscScalar[], void *) = {DdconfTransferVelocity,DdconfTransferPressure};
  void *contexts[2] = {&mode,&mode};
  PetscReal vectorNorm, imageNorm, matrixNorm;
  PetscBool globalHintValid = PETSC_FALSE, blockNull = PETSC_FALSE, schurNull = PETSC_FALSE;
  char **names = NULL;
  IS *index = NULL;
  Mat blocks[4], schur;
  KSP inverse;
  PC pc;
  PetscFunctionBegin;
  PetscCall(DMGetField(dm,1,NULL,&pressure));
  PetscCall(PetscObjectQuery(pressure,"nullspace",(PetscObject *)&fieldSpace));
  PetscCall(MatGetNullSpace(J,&globalSpace));
  if (globalSpace) PetscCall(MatNullSpaceTest(globalSpace,J,&globalHintValid));
  PetscCall(DMCreateGlobalVector(dm,&vector));
  PetscCall(VecDuplicate(vector,&image));
  PetscCall(DMProjectFunction(dm,0.0,functions,contexts,INSERT_VALUES,vector));
  PetscCall(MatMult(J,vector,image));
  PetscCall(VecNorm(vector,NORM_2,&vectorNorm));
  PetscCall(VecNorm(image,NORM_2,&imageNorm));
  PetscCall(MatNorm(J,NORM_INFINITY,&matrixNorm));
  PetscCall(DMCreateFieldIS(dm,&fields,&names,&index));
  PetscCheck(fields == 2,comm,PETSC_ERR_SUP,"DDCONF nullspace diagnostic requires velocity/pressure fields");
  PetscCall(MatCreateSubMatrix(J,index[0],index[0],MAT_INITIAL_MATRIX,&blocks[0]));
  PetscCall(MatCreateSubMatrix(J,index[0],index[1],MAT_INITIAL_MATRIX,&blocks[1]));
  PetscCall(MatCreateSubMatrix(J,index[1],index[0],MAT_INITIAL_MATRIX,&blocks[2]));
  PetscCall(MatCreateSubMatrix(J,index[1],index[1],MAT_INITIAL_MATRIX,&blocks[3]));
  PetscCall(MatNullSpaceCreate(comm,PETSC_TRUE,0,NULL,&constant));
  PetscCall(MatNullSpaceTest(constant,blocks[3],&blockNull));
  PetscCall(MatCreateSchurComplement(blocks[0],blocks[0],blocks[1],blocks[2],blocks[3],&schur));
  PetscCall(MatSchurComplementGetKSP(schur,&inverse));
  PetscCall(KSPSetType(inverse,KSPPREONLY));
  PetscCall(KSPGetPC(inverse,&pc));
  PetscCall(PCSetType(pc,PCLU));
  PetscCall(PCFactorSetMatSolverType(pc,MATSOLVERMUMPS));
  PetscCall(MatNullSpaceTest(constant,schur,&schurNull));
  PetscCall(PetscPrintf(comm,"DDCONF_PRESSURE_NULLSPACE field_hint=%d global_hint=%d global_hint_valid=%d constant_J_norm=%.17g constant_relative=%.17g pressure_block_is_null=%d schur_is_null=%d\n",(int)(fieldSpace!=NULL),(int)(globalSpace!=NULL),(int)globalHintValid,(double)imageNorm,(double)(imageNorm/PetscMax(matrixNorm*vectorNorm,PETSC_SMALL)),(int)blockNull,(int)schurNull));
  PetscCall(MatDestroy(&schur));
  for (PetscInt i=0;i<4;++i) PetscCall(MatDestroy(&blocks[i]));
  for (PetscInt i=0;i<fields;++i) { PetscCall(ISDestroy(&index[i])); PetscCall(PetscFree(names[i])); }
  PetscCall(PetscFree(index));
  PetscCall(PetscFree(names));
  PetscCall(MatNullSpaceDestroy(&constant));
  PetscCall(VecDestroy(&vector));
  PetscCall(VecDestroy(&image));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode InterpProbeTransfer(DM fine, DM coarse, Mat I, AppCtx *user)
{
  Vec         Xf = NULL, Xc = NULL, lf = NULL, lc = NULL, rscale = NULL;
  PetscInt   *vClassF, *cClassF, *vClassC, *cClassC, nFace[5];
  PetscInt    vStartF, vEndF, cStartF, cEndF, vStartC, vEndC, cStartC, cEndC;
  char        filename[PETSC_MAX_PATH_LEN];
  const char *dir = user->meshHierarchyVtkDir;
  MPI_Comm    comm;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)fine, &comm));
  PetscCall(PetscPrintf(comm, "interp_probe transfer: P = non-nested FEM interpolator (locate fine dual pts in coarse cells, eval coarse basis). Restrict = P^T then rscale. Same P for velocity and pressure. Fine essential wall/inlet omitted from P rows%s.\n", user->meshCoarseSkipBc ? "; coarse_skip_bc: coarse wall/inlet ARE columns of P" : "; coarse essential wall/inlet omitted from P columns"));
  PetscCall(ReportSectionConstraints(fine, "fine"));
  PetscCall(ReportSectionConstraints(coarse, "coarse"));

  PetscCall(DMPlexGetDepthStratum(fine, 0, &vStartF, &vEndF));
  PetscCall(DMPlexGetHeightStratum(fine, 0, &cStartF, &cEndF));
  PetscCall(DMPlexGetDepthStratum(coarse, 0, &vStartC, &vEndC));
  PetscCall(DMPlexGetHeightStratum(coarse, 0, &cStartC, &cEndC));
  PetscCall(PetscCalloc2(PetscMax(vEndF - vStartF, (PetscInt)0), &vClassF, PetscMax(cEndF - cStartF, (PetscInt)0), &cClassF));
  PetscCall(PetscCalloc2(PetscMax(vEndC - vStartC, (PetscInt)0), &vClassC, PetscMax(cEndC - cStartC, (PetscInt)0), &cClassC));
  PetscCall(MeshFillBcClass(fine, user->bc, vClassF, cClassF, nFace));
  PetscCall(MeshFillBcClass(coarse, user->bc, vClassC, cClassC, nFace));

  PetscCall(DMCreateInterpolationScale(coarse, fine, I, &rscale));
  PetscCall(DMCreateGlobalVector(fine, &Xf));
  PetscCall(DMCreateGlobalVector(coarse, &Xc));
  PetscCall(DMCreateLocalVector(fine, &lf));
  PetscCall(DMCreateLocalVector(coarse, &lc));

  PetscCall(VecSet(Xf, 1.0));
  PetscCall(VecZeroEntries(lf));
  PetscCall(DMGlobalToLocal(fine, Xf, INSERT_VALUES, lf));
  PetscCall(DMPlexInsertBoundaryValues(fine, PETSC_TRUE, lf, 0.0, NULL, NULL, NULL));
  PetscCall(ReportLocalVelByBcClass(fine, lf, vClassF, vStartF, vEndF, "fine ones+InsertBC"));
  if (dir && dir[0]) {
    PetscCall(PetscSNPrintf(filename, sizeof(filename), "%s/xfer_fine_ones_bc.vtu", dir));
    PetscCall(WriteUmagBcVTK(fine, lf, vClassF, vStartF, vEndF, filename));
    PetscCall(PetscPrintf(comm, "Wrote %s (vertex |u|; wall should be 0, interior ~1, inlet = profile)\n", filename));
  }

  PetscCall(MatRestrict(I, Xf, Xc));
  PetscCall(VecPointwiseMult(Xc, Xc, rscale));
  PetscCall(VecZeroEntries(lc));
  PetscCall(DMGlobalToLocal(coarse, Xc, INSERT_VALUES, lc));
  PetscCall(ReportLocalVelByBcClass(coarse, lc, vClassC, vStartC, vEndC, "coarse P^T rscale ones, no InsertBC"));
  if (dir && dir[0]) {
    PetscCall(PetscSNPrintf(filename, sizeof(filename), "%s/xfer_coarse_restrict_nobc.vtu", dir));
    PetscCall(WriteUmagBcVTK(coarse, lc, vClassC, vStartC, vEndC, filename));
    PetscCall(PetscPrintf(comm, "Wrote %s (restricted interior; wall verts are constrained so stay 0 in local)\n", filename));
  }
  PetscCall(DMPlexInsertBoundaryValues(coarse, PETSC_TRUE, lc, 0.0, NULL, NULL, NULL));
  PetscCall(ReportLocalVelByBcClass(coarse, lc, vClassC, vStartC, vEndC, "coarse restrict+InsertBC"));
  if (dir && dir[0]) {
    PetscCall(PetscSNPrintf(filename, sizeof(filename), "%s/xfer_coarse_restrict_bc.vtu", dir));
    PetscCall(WriteUmagBcVTK(coarse, lc, vClassC, vStartC, vEndC, filename));
    PetscCall(PetscPrintf(comm, "Wrote %s (same restrict, then coarse Face Sets write wall=0 / inlet profile)\n", filename));
  }

  PetscCall(VecSet(Xc, 1.0));
  PetscCall(MatInterpolate(I, Xc, Xf));
  PetscCall(VecZeroEntries(lf));
  PetscCall(DMGlobalToLocal(fine, Xf, INSERT_VALUES, lf));
  PetscCall(ReportLocalVelByBcClass(fine, lf, vClassF, vStartF, vEndF, "fine P*ones_coarse, no InsertBC"));
  PetscCall(DMPlexInsertBoundaryValues(fine, PETSC_TRUE, lf, 0.0, NULL, NULL, NULL));
  PetscCall(ReportLocalVelByBcClass(fine, lf, vClassF, vStartF, vEndF, "fine prolong+InsertBC"));
  if (dir && dir[0]) {
    PetscCall(PetscSNPrintf(filename, sizeof(filename), "%s/xfer_fine_prolong_ones_bc.vtu", dir));
    PetscCall(WriteUmagBcVTK(fine, lf, vClassF, vStartF, vEndF, filename));
    PetscCall(PetscPrintf(comm, "Wrote %s (P * coarse_ones, then fine InsertBC)\n", filename));
  }

  PetscCall(VecDestroy(&rscale));
  PetscCall(VecDestroy(&Xf));
  PetscCall(VecDestroy(&Xc));
  PetscCall(VecDestroy(&lf));
  PetscCall(VecDestroy(&lc));
  PetscCall(PetscFree2(vClassF, cClassF));
  PetscCall(PetscFree2(vClassC, cClassC));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode HierarchyCollect(DM dm, DM levels[], PetscInt *n)
{
  PetscInt i;

  PetscFunctionBegin;
  levels[0] = dm;
  for (i = 1; i < 8; ++i) {
    PetscCall(DMGetCoarseDM(levels[i - 1], &levels[i]));
    if (!levels[i]) break;
  }
  *n = i;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode HierarchyRelink(DM *dm, DM levels[], PetscInt n)
{
  PetscInt l;

  PetscFunctionBegin;
  *dm = levels[0];
  for (l = 0; l < n - 1; ++l) PetscCall(DMSetCoarseDM(levels[l], levels[l + 1]));
  if (n) PetscCall(DMSetCoarseDM(levels[n - 1], NULL));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ApplyOverlapToLevel(DM *lev, PetscInt overlap, PetscBool isFine, DM *root)
{
  DM       ndm = NULL;
  PetscInt curOvl = 0;

  PetscFunctionBegin;
  if (overlap <= 0) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(DMPlexGetOverlap(*lev, &curOvl));
  if (curOvl >= overlap) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(DMPlexDistributeOverlap(*lev, overlap, NULL, &ndm));
  if (ndm) {
    PetscCall(DMSetCoarseDM(ndm, NULL));
    if (isFine) {
      PetscCall(DMDestroy(root));
      *root = ndm;
    } else PetscCall(DMDestroy(lev));
    *lev = ndm;
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Keep ParMMG partitions. Fine and coarse overlap can differ. */
static PetscErrorCode DistributeHierarchyOverlap(DM *dm, AppCtx *user)
{
  DM          levels[8];
  DMLabel     bdLabel = NULL;
  PetscBool   hash    = PETSC_FALSE;
  PetscInt    n = 0, l, cStart, cEnd, target;
  PetscMPIInt size, rank;
  MPI_Comm    comm;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)*dm, &comm));
  PetscCallMPI(MPI_Comm_size(comm, &size));
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-dm_plex_hash_location", &hash, NULL));
  PetscCall(HierarchyCollect(*dm, levels, &n));
  PetscCall(PetscPrintf(comm, "Apply level overlap (%" PetscInt_FMT " levels), fine overlap %" PetscInt_FMT " coarse overlap %" PetscInt_FMT " (no further recut), hash_location %s\n", n, user->meshFineOverlap, user->meshCoarseOverlap, hash ? "on" : "off"));
  if (size > 1) {
    /* Replacing the fine DM releases its references to the old hierarchy. */
    for (l = 1; l < n; ++l) PetscCall(PetscObjectReference((PetscObject)levels[l]));
    for (l = 0; l < n; ++l) {
      PetscLogDouble constructionStart = 0.0;
      target = (l == 0) ? user->meshFineOverlap : user->meshCoarseOverlap;
      if (user->benchPhase != BENCH_OFF) PetscCall(PetscTime(&constructionStart));
      PetscCall(ApplyOverlapToLevel(&levels[l], target, (PetscBool)(l == 0), dm));
      if (user->benchPhase != BENCH_OFF) PetscCall(BenchmarkConstructionStage(comm, l == 0 ? "fine_overlap_request" : "coarse_overlap_request", "overlap_call_dm_replacement", constructionStart, l, "hierarchy_partition_overlap_combined"));
    }
    PetscCall(HierarchyRelink(dm, levels, n));
    for (l = 1; l < n; ++l) PetscCall(DMDestroy(&levels[l]));
  }
  PetscCall(DMSetUp(*dm));
  PetscCall(DMGetCoordinatesLocalSetUp(*dm));
  PetscCall(HierarchyCollect(*dm, levels, &n));
  for (l = 0; l < n; ++l) {
    ((DM_Plex *)levels[l]->data)->useHashLocation = hash;
    PetscCall(DMGetLabel(levels[l], "Face Sets", &bdLabel));
    if (bdLabel) PetscCall(DMLabelDestroyIndex(bdLabel));
    PetscCall(DMPlexGetHeightStratum(levels[l], 0, &cStart, &cEnd));
    PetscCall(PetscSynchronizedPrintf(comm, "  overlap-part level %" PetscInt_FMT " rank %d local cells %" PetscInt_FMT "\n", l, (int)rank, cEnd - cStart));
    PetscCall(PetscSynchronizedFlush(comm, PETSC_STDOUT));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode RepartLevelsParmetis(DM *dm, PetscInt l0, PetscInt l1, PetscInt overlap)
{
  DM               levels[8];
  PetscPartitioner part;
  PetscInt         n = 0, l;
  MPI_Comm         comm;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)*dm, &comm));
  PetscCall(HierarchyCollect(*dm, levels, &n));
  PetscCall(PetscPrintf(comm, "ParMETIS recut levels [%" PetscInt_FMT ",%" PetscInt_FMT ") of %" PetscInt_FMT " overlap %" PetscInt_FMT "\n", l0, l1, n, overlap));
  for (l = 1; l < n; ++l) PetscCall(PetscObjectReference((PetscObject)levels[l]));
  for (l = 0; l < n; ++l) {
    DM ndm = NULL;

    if (l < l0 || l >= l1) continue;
    PetscCall(DMPlexGetPartitioner(levels[l], &part));
    PetscCall(PetscPartitionerSetType(part, PETSCPARTITIONERPARMETIS));
    PetscCall(DMPlexDistribute(levels[l], overlap, NULL, &ndm));
    if (ndm) {
      PetscCall(DMSetCoarseDM(ndm, NULL));
      if (l == 0) {
        PetscCall(DMDestroy(dm));
        *dm = ndm;
      } else PetscCall(DMDestroy(&levels[l]));
      levels[l] = ndm;
    }
  }
  PetscCall(HierarchyRelink(dm, levels, n));
  for (l = 1; l < n; ++l) PetscCall(DMDestroy(&levels[l]));
  PetscCall(DMSetUp(*dm));
  PetscCall(DMGetCoordinatesLocalSetUp(*dm));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode HierarchyEnsureCoarseLevels(DM dm)
{
  DM          dummy = NULL, coarse = NULL;
  MPI_Comm    comm;
  PetscInt n = 0, nmax = 0, dim = 3;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  {
    DM levels[8];

    PetscCall(HierarchyCollect(dm, levels, &n));
  }
  PetscCallMPI(MPIU_Allreduce(&n, &nmax, 1, MPIU_INT, MPI_MAX, comm));
  if (n >= nmax) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(DMGetDimension(dm, &dim));
  PetscCall(DMCreate(comm, &dummy));
  PetscCall(DMSetType(dummy, DMPLEX));
  PetscCall(DMSetDimension(dummy, dim));
  PetscCall(DMGetCoarseDM(dm, &coarse));
  if (!coarse) PetscCall(DMSetCoarseDM(dm, dummy));
  PetscCall(DMDestroy(&dummy));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode LoadCoarseMeshFile(MPI_Comm comm, const char *filename, DM fine)
{
  DM cdm = NULL;

  PetscFunctionBegin;
  PetscCall(DMPlexCreateFromFile(comm, filename, "coarse", PETSC_TRUE, &cdm));
  PetscCall(DMPlexDistributeSetDefault(cdm, PETSC_FALSE));
  PetscCall(DMSetUp(cdm));
  PetscCall(DMGetCoordinatesLocalSetUp(cdm));
  PetscCall(DMSetCoarseDM(fine, cdm));
  PetscCall(DMDestroy(&cdm));
  PetscCall(PetscPrintf(comm, "Loaded independent coarse mesh %s (sequential, wrap-cut later)\n", filename));
  PetscCall(PetscViewerFlush(PETSC_VIEWER_STDOUT_WORLD));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WrapMarkHash(DM dm)
{
  PetscFunctionBegin;
  /* Always on for wrap locate. Do not overwrite a DM that already has hashing
     with a failed options lookup (bare -dm_plex_hash_location can miss). */
  if (dm) ((DM_Plex *)dm->data)->useHashLocation = PETSC_TRUE;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WrapBBoxCandidates(DM fine, const PetscReal centroids[], PetscInt ncells, PetscInt dim, PetscInt **cand, PetscInt *nCand)
{
  PetscReal gmin[3], gmax[3], pad[3];
  PetscInt  c, d, n = 0;

  PetscFunctionBegin;
  PetscCall(DMGetLocalBoundingBox(fine, gmin, gmax));
  for (d = 0; d < dim; ++d) {
    pad[d] = 1.0e-4 * (gmax[d] - gmin[d] + 1.0);
    gmin[d] -= pad[d];
    gmax[d] += pad[d];
  }
  PetscCall(PetscMalloc1(ncells, cand));
  for (c = 0; c < ncells; ++c) {
    PetscBool in = PETSC_TRUE;

    for (d = 0; d < dim; ++d) {
      if (centroids[c * dim + d] < gmin[d] || centroids[c * dim + d] > gmax[d]) {
        in = PETSC_FALSE;
        break;
      }
    }
    if (in) (*cand)[n++] = c;
  }
  *nCand = n;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WrapLocateOnFine(DM fine, const PetscReal centroids[], PetscInt ncells, PetscInt dim, const PetscInt *cand, PetscInt nCand, DMPointLocationType ltype, const PetscInt *isLeaf, PetscInt pStart, PetscInt cStart, PetscInt cEnd, PetscInt sentinel, PetscInt *localOwner)
{
  Vec                pointVec;
  PetscSF            cellSF = NULL;
  const PetscSFNode *found  = NULL;
  const PetscInt    *ilocal = NULL;
  PetscScalar       *w;
  PetscInt           nLocated = 0, i, p, cell, k;
  PetscMPIInt        rank;

  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(PetscObjectComm((PetscObject)fine), &rank));
  for (k = 0; k < ncells; ++k) localOwner[k] = sentinel;
  if (nCand <= 0) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(VecCreateSeq(PETSC_COMM_SELF, nCand * dim, &pointVec));
  PetscCall(VecSetBlockSize(pointVec, dim));
  PetscCall(VecGetArray(pointVec, &w));
  for (i = 0; i < nCand; ++i) {
    PetscInt d, c = cand[i];

    for (d = 0; d < dim; ++d) w[i * dim + d] = centroids[c * dim + d];
  }
  PetscCall(VecRestoreArray(pointVec, &w));
  PetscCall(PetscSFCreate(PETSC_COMM_SELF, &cellSF));
  PetscCall(DMLocatePoints(fine, pointVec, ltype, &cellSF));
  PetscCall(PetscSFGetGraph(cellSF, NULL, &nLocated, &ilocal, &found));
  for (i = 0; i < nLocated && found; ++i) {
    p    = ilocal ? ilocal[i] : i;
    cell = found[i].index;
    if (p < 0 || p >= nCand) continue;
    if (cell < cStart || cell >= cEnd) continue;
    if (isLeaf[cell - pStart]) continue;
    localOwner[cand[p]] = (PetscInt)rank;
  }
  PetscCall(PetscSFDestroy(&cellSF));
  PetscCall(VecDestroy(&pointVec));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Locate each coarse centroid on the local fine mesh (COMM_SELF only). */
static PetscErrorCode WrapCentroidOwners(DM fine, const PetscReal centroids[], PetscInt ncells, PetscInt dim, PetscInt *owner)
{
  MPI_Comm        comm;
  PetscInt       *isLeaf = NULL, *localOwner, *cand = NULL, *miss = NULL;
  PetscInt        pStart, pEnd, cStart, cEnd, sentinel, nCand = 0, nMiss = 0, c, nHit = 0;
  PetscMPIInt     rank, size;
  PetscLogDouble  t0, t1;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)fine, &comm));
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCallMPI(MPI_Comm_size(comm, &size));
  sentinel = (PetscInt)size;
  PetscCall(PetscMalloc1(ncells, &localOwner));
  PetscCall(WrapMarkHash(fine));
  PetscCall(MeshGetLeafMask(fine, &isLeaf, &pStart, &pEnd));
  PetscCall(DMPlexGetHeightStratum(fine, 0, &cStart, &cEnd));
  PetscCall(WrapBBoxCandidates(fine, centroids, ncells, dim, &cand, &nCand));
  PetscCall(PetscTime(&t0));
  /* Exact containment with explicit query indices for partial hits. The pinned
     NONE backend reports numFound without compacting cells, losing late hits.
     REMOVE preserves the input coordinates and returns the compact SF/ilocal. */
  PetscCall(WrapLocateOnFine(fine, centroids, ncells, dim, cand, nCand, DM_POINTLOCATION_REMOVE, isLeaf, pStart, cStart, cEnd, sentinel, localOwner));
  PetscCall(PetscTime(&t1));
  PetscCall(PetscSynchronizedPrintf(comm, "  wrap centroid EXACT_REMOVE rank %d bboxCand %" PetscInt_FMT "/%" PetscInt_FMT " locate %.1fs\n", (int)rank, nCand, ncells, (double)(t1 - t0)));
  PetscCall(PetscSynchronizedFlush(comm, PETSC_STDOUT));
  PetscCallMPI(MPIU_Allreduce(localOwner, owner, ncells, MPIU_INT, MPI_MIN, comm));
  PetscCall(PetscMalloc1(ncells, &miss));
  nMiss = 0;
  for (c = 0; c < ncells; ++c) {
    if (owner[c] < sentinel) ++nHit;
    else miss[nMiss++] = c;
  }
  PetscCall(PetscPrintf(comm, "wrap centroid: exact hits %" PetscInt_FMT " / %" PetscInt_FMT " remaining %" PetscInt_FMT "\n", nHit, ncells, nMiss));
  if (nMiss > 0) {
    PetscInt *nearCand = NULL, nNear = 0, i;
    PetscBool *want;

    PetscCall(PetscCalloc1(ncells, &want));
    for (i = 0; i < nMiss; ++i) want[miss[i]] = PETSC_TRUE;
    PetscCall(PetscMalloc1(nCand, &nearCand));
    for (i = 0; i < nCand; ++i) {
      if (want[cand[i]]) nearCand[nNear++] = cand[i];
    }
    PetscCall(PetscTime(&t0));
    PetscCall(WrapLocateOnFine(fine, centroids, ncells, dim, nearCand, nNear, DM_POINTLOCATION_NEAREST, isLeaf, pStart, cStart, cEnd, sentinel, localOwner));
    PetscCall(PetscTime(&t1));
    PetscCall(PetscSynchronizedPrintf(comm, "  wrap centroid NEAREST rank %d cand %" PetscInt_FMT " locate %.1fs\n", (int)rank, nNear, (double)(t1 - t0)));
    PetscCall(PetscSynchronizedFlush(comm, PETSC_STDOUT));
    {
      PetscInt *fb;

      PetscCall(PetscMalloc1(ncells, &fb));
      PetscCallMPI(MPIU_Allreduce(localOwner, fb, ncells, MPIU_INT, MPI_MIN, comm));
      for (c = 0; c < ncells; ++c) {
        if (owner[c] >= sentinel) owner[c] = (fb[c] < sentinel) ? fb[c] : sentinel;
      }
      PetscCall(PetscFree(fb));
    }
    PetscCall(PetscFree(nearCand));
    PetscCall(PetscFree(want));
  }
  nMiss = 0;
  for (c = 0; c < ncells; ++c) {
    if (owner[c] >= sentinel) ++nMiss;
  }
  PetscCall(PetscPrintf(comm, "wrap centroid: after NEAREST still-unassigned %" PetscInt_FMT "\n", nMiss));
  PetscCall(PetscFree(miss));
  PetscCall(PetscFree(cand));
  PetscCall(PetscFree(isLeaf));
  PetscCall(PetscFree(localOwner));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Fine interface vertices (overlap 0): ghosts or Point-SF roots with degree > 0,
   but only those in the closure of an owned cell. Each rank votes with its unique set. */
static PetscErrorCode WrapCollectIfaceCoords(DM fine, PetscReal **coords, PetscInt *nlocal)
{
  PetscSF            sf     = NULL;
  PetscInt          *isLeaf = NULL, *marked = NULL;
  PetscInt           pStart, pEnd, vStart, vEnd, cStart, cEnd, nroots = -1, nleaves = 0, n = 0, c, v;
  const PetscInt    *degree = NULL;
  PetscSection       cs;
  Vec                loccoords;
  const PetscScalar *carr;
  PetscInt           dim;

  PetscFunctionBegin;
  *coords = NULL;
  *nlocal = 0;
  PetscCall(DMGetCoordinateDim(fine, &dim));
  PetscCall(MeshGetLeafMask(fine, &isLeaf, &pStart, &pEnd));
  PetscCall(DMPlexGetDepthStratum(fine, 0, &vStart, &vEnd));
  PetscCall(DMPlexGetHeightStratum(fine, 0, &cStart, &cEnd));
  PetscCall(DMGetPointSF(fine, &sf));
  if (sf) PetscCall(PetscSFGetGraph(sf, &nroots, &nleaves, NULL, NULL));
  if (nroots >= 0) {
    PetscCall(PetscSFComputeDegreeBegin(sf, &degree));
    PetscCall(PetscSFComputeDegreeEnd(sf, &degree));
  }
  if (nleaves < 0) nleaves = 0;
  PetscCall(PetscCalloc1(PetscMax(vEnd - vStart, (PetscInt)0), &marked));
  for (c = cStart; c < cEnd; ++c) {
    PetscInt *closure = NULL, clSize = 0, i;

    if (c >= pStart && c < pEnd && isLeaf[c - pStart]) continue;
    PetscCall(DMPlexGetTransitiveClosure(fine, c, PETSC_TRUE, &clSize, &closure));
    for (i = 0; i < clSize; ++i) {
      PetscInt  p = closure[2 * i];
      PetscBool iface;

      if (p < vStart || p >= vEnd) continue;
      iface = (p >= pStart && p < pEnd) ? (PetscBool)isLeaf[p - pStart] : PETSC_FALSE;
      if (!iface && degree && nroots == pEnd - pStart && p >= pStart && p < pEnd) iface = (PetscBool)(degree[p - pStart] > 0);
      if (iface) marked[p - vStart] = 1;
    }
    PetscCall(DMPlexRestoreTransitiveClosure(fine, c, PETSC_TRUE, &clSize, &closure));
  }
  for (v = 0; v < vEnd - vStart; ++v) {
    if (marked[v]) ++n;
  }
  PetscCall(PetscMalloc1(PetscMax(n * dim, (PetscInt)1), coords));
  PetscCall(DMGetCoordinateSection(fine, &cs));
  PetscCall(DMGetCoordinatesLocal(fine, &loccoords));
  PetscCall(VecGetArrayRead(loccoords, &carr));
  n = 0;
  for (v = vStart; v < vEnd; ++v) {
    PetscInt off, d;

    if (!marked[v - vStart]) continue;
    PetscCall(PetscSectionGetOffset(cs, v, &off));
    for (d = 0; d < dim; ++d) (*coords)[n * dim + d] = PetscRealPart(carr[off + d]);
    ++n;
  }
  PetscCall(VecRestoreArrayRead(loccoords, &carr));
  PetscCall(PetscFree(marked));
  PetscCall(PetscFree(isLeaf));
  *nlocal = n;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WrapGatherReals(MPI_Comm comm, const PetscReal *local, PetscInt nlocal, PetscInt dim, PetscReal **all, PetscInt **recvcounts, PetscInt **displs, PetscInt *ntot)
{
  PetscMPIInt rank, size, *rc, *ds, nl;
  PetscInt    i, total = 0;

  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCallMPI(MPI_Comm_size(comm, &size));
  nl = (PetscMPIInt)(nlocal * dim);
  PetscCall(PetscMalloc1(size, recvcounts));
  PetscCall(PetscMalloc1(size, displs));
  PetscCall(PetscMalloc1(size, &rc));
  PetscCall(PetscMalloc1(size, &ds));
  PetscCallMPI(MPI_Gather(&nl, 1, MPI_INT, rc, 1, MPI_INT, 0, comm));
  if (!rank) {
    ds[0] = 0;
    for (i = 0; i < size; ++i) {
      (*recvcounts)[i] = rc[i] / dim;
      (*displs)[i]     = ds[i] / dim;
      if (i + 1 < size) ds[i + 1] = ds[i] + rc[i];
      total += rc[i] / dim;
    }
    PetscCall(PetscMalloc1(PetscMax(total * dim, (PetscInt)1), all));
  } else {
    for (i = 0; i < size; ++i) {
      (*recvcounts)[i] = 0;
      (*displs)[i]     = 0;
    }
    *all = NULL;
  }
  PetscCallMPI(MPI_Gatherv(local, nl, MPIU_REAL, rank ? NULL : *all, rc, ds, MPIU_REAL, 0, comm));
  PetscCall(PetscFree(rc));
  PetscCall(PetscFree(ds));
  *ntot = rank ? 0 : total;
  PetscFunctionReturn(PETSC_SUCCESS);
}


/* Nearest coarse cell for every gathered interface point, using a uniform-grid
 * bucket index over the coarse cell centroids.
 *
 * The previous code called DMLocatePoints(coarse, ..., DM_POINTLOCATION_NEAREST) on
 * the serial copy of the coarse mesh.  With 1.86M coarse cells and 2.77M points
 * (16k ranks) each lookup degenerates into an almost global search and the phase
 * ran for over an hour.  The grid makes a lookup O(1) and returns the cell with the
 * nearest centroid, which is what NEAREST settles on for points that are not
 * strictly inside a cell (interface points sit on subdomain boundaries). */
static PetscErrorCode WrapCoarseNearestCells(DM coarse, const PetscReal *pts, PetscInt npts, PetscInt dim, PetscInt *cellOf)
{
  PetscInt   cStart, cEnd, ncells, c, d, pnt, b, slot, ring, maxring, gtot;
  PetscInt   gn[3] = {1, 1, 1}, *cnt = NULL, *off = NULL, *items = NULL, *fill = NULL;
  PetscReal  gmin[3] = {0, 0, 0}, gmax[3] = {0, 0, 0}, span[3] = {1, 1, 1}, dxmin = PETSC_MAX_REAL;
  PetscReal *cent = NULL;

  PetscFunctionBegin;
  PetscCall(DMPlexGetHeightStratum(coarse, 0, &cStart, &cEnd));
  ncells = cEnd - cStart;
  if (ncells <= 0 || npts <= 0) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscMalloc1(ncells * dim, &cent));
  for (c = 0; c < ncells; ++c) {
    PetscReal vol = 0, centroid[3] = {0, 0, 0};

    PetscCall(DMPlexComputeCellGeometryFVM(coarse, cStart + c, &vol, centroid, NULL));
    for (d = 0; d < dim; ++d) cent[c * dim + d] = centroid[d];
  }
  for (d = 0; d < dim; ++d) {
    gmin[d] = PETSC_MAX_REAL;
    gmax[d] = -PETSC_MAX_REAL;
  }
  for (c = 0; c < ncells; ++c) {
    for (d = 0; d < dim; ++d) {
      gmin[d] = PetscMin(gmin[d], cent[c * dim + d]);
      gmax[d] = PetscMax(gmax[d], cent[c * dim + d]);
    }
  }
  for (d = 0; d < dim; ++d) {
    span[d] = gmax[d] - gmin[d];
    if (span[d] <= 0.0) span[d] = 1.0;
  }
  {
    PetscInt n = (PetscInt)PetscPowReal((PetscReal)ncells, 1.0 / (PetscReal)dim);

    if (n < 1) n = 1;
    if (n > 200) n = 200;
    for (d = 0; d < dim; ++d) gn[d] = n;
  }
  for (d = 0; d < dim; ++d) dxmin = PetscMin(dxmin, span[d] / (PetscReal)gn[d]);
  if (dxmin <= 0.0) dxmin = 1.0;
  gtot = gn[0] * (dim > 1 ? gn[1] : 1) * (dim > 2 ? gn[2] : 1);
  PetscCall(PetscCalloc1(gtot, &cnt));
  for (c = 0; c < ncells; ++c) {
    PetscInt b3[3] = {0, 0, 0};

    for (d = 0; d < dim; ++d) {
      const PetscReal t  = (cent[c * dim + d] - gmin[d]) / span[d];
      PetscInt        bi = (PetscInt)(t * (PetscReal)gn[d]);

      if (bi < 0) bi = 0;
      if (bi > gn[d] - 1) bi = gn[d] - 1;
      b3[d] = bi;
    }
    b = (dim > 2 ? (b3[2] * gn[1] + b3[1]) * gn[0] : (dim > 1 ? b3[1] * gn[0] : 0)) + b3[0];
    ++cnt[b];
  }
  PetscCall(PetscMalloc1(gtot + 1, &off));
  off[0] = 0;
  for (b = 0; b < gtot; ++b) off[b + 1] = off[b] + cnt[b];
  PetscCall(PetscMalloc1(off[gtot] > 0 ? off[gtot] : 1, &items));
  PetscCall(PetscMalloc1(gtot, &fill));
  for (b = 0; b < gtot; ++b) fill[b] = off[b];
  for (c = 0; c < ncells; ++c) {
    PetscInt b3[3] = {0, 0, 0};

    for (d = 0; d < dim; ++d) {
      const PetscReal t  = (cent[c * dim + d] - gmin[d]) / span[d];
      PetscInt        bi = (PetscInt)(t * (PetscReal)gn[d]);

      if (bi < 0) bi = 0;
      if (bi > gn[d] - 1) bi = gn[d] - 1;
      b3[d] = bi;
    }
    b = (dim > 2 ? (b3[2] * gn[1] + b3[1]) * gn[0] : (dim > 1 ? b3[1] * gn[0] : 0)) + b3[0];
    items[fill[b]++] = c;
  }
  maxring = PetscMax(gn[0], PetscMax(dim > 1 ? gn[1] : 1, dim > 2 ? gn[2] : 1));
  for (pnt = 0; pnt < npts; ++pnt) {
    PetscInt  b3[3] = {0, 0, 0}, best = -1;
    PetscReal bestd = PETSC_MAX_REAL;

    cellOf[pnt] = -1;
    for (d = 0; d < dim; ++d) {
      const PetscReal t  = (pts[pnt * dim + d] - gmin[d]) / span[d];
      PetscInt        bi = (PetscInt)(t * (PetscReal)gn[d]);

      if (bi < 0) bi = 0;
      if (bi > gn[d] - 1) bi = gn[d] - 1;
      b3[d] = bi;
    }
    for (ring = 0; ring <= maxring; ++ring) {
      if (best >= 0 && ring > 0) {
        const PetscReal lb = (PetscReal)(ring - 1) * dxmin;

        if (lb * lb > bestd) break;
      }
      const PetscInt i0 = PetscMax(0, b3[0] - ring), i1 = PetscMin(gn[0] - 1, b3[0] + ring);
      const PetscInt j0 = dim > 1 ? PetscMax(0, b3[1] - ring) : 0, j1 = dim > 1 ? PetscMin(gn[1] - 1, b3[1] + ring) : 0;
      const PetscInt k0 = dim > 2 ? PetscMax(0, b3[2] - ring) : 0, k1 = dim > 2 ? PetscMin(gn[2] - 1, b3[2] + ring) : 0;
      PetscInt       i, j, k;

      for (k = k0; k <= k1; ++k) {
        for (j = j0; j <= j1; ++j) {
          for (i = i0; i <= i1; ++i) {
            PetscInt bb;

            if (ring > 0 && i != i0 && i != i1 && j != j0 && j != j1 && k != k0 && k != k1) continue;
            bb = (dim > 2 ? (k * gn[1] + j) * gn[0] : (dim > 1 ? j * gn[0] : 0)) + i;
            for (slot = off[bb]; slot < off[bb + 1]; ++slot) {
              const PetscInt cc = items[slot];
              PetscReal      dist = 0.0;

              for (d = 0; d < dim; ++d) {
                const PetscReal delta = pts[pnt * dim + d] - cent[cc * dim + d];
                dist += delta * delta;
              }
              if (dist < bestd) {
                bestd = dist;
                best  = cc;
              }
            }
          }
        }
      }
    }
    if (best >= 0) cellOf[pnt] = cStart + best;
  }
  PetscCall(PetscFree(cnt));
  PetscCall(PetscFree(off));
  PetscCall(PetscFree(items));
  PetscCall(PetscFree(fill));
  PetscCall(PetscFree(cent));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WrapMajorityOwnersGrid(DM coarse, const PetscReal *allCoords, const PetscInt *recvcounts, PetscInt ntot, PetscInt dim, PetscMPIInt size, const PetscInt *centOwner, PetscInt *owner, PetscInt *nW, PetscInt *nRe, PetscInt *nMulti, PetscInt *nMiss)
{
  PetscInt    *bestv = NULL, *best = NULL, *nz = NULL, *cellOf = NULL;
  PetscInt64  *hkey = NULL;
  PetscInt    *hval = NULL;
  PetscInt     hcap = 0, hmask = 0, slot;
  PetscInt     cStart, cEnd, ncells, c, p, r, w = 0, re = 0, multi = 0, miss = 0;
  PetscLogDouble tStart = 0.0, tMark = 0.0;

  PetscFunctionBegin;
  PetscCall(DMPlexGetHeightStratum(coarse, 0, &cStart, &cEnd));
  ncells = cEnd - cStart;
  PetscCall(PetscTime(&tStart));
  /* Votes are kept sparsely: only the (coarse cell, rank) pairs that actually
     receive a vote exist, so the storage is O(located interface points) instead
     of O(ncells*size).  The dense form needs ~244 GB on rank 0 at 16k ranks and
     ~488 GB at 32k ranks, which made the 16k run die with a SEGV.  The per-cell
     aggregates stay dense: max vote, its rank, and the voter count. */
  PetscCall(PetscCalloc3(ncells, &bestv, ncells, &best, ncells, &nz));
  for (c = 0; c < ncells; ++c) best[c] = (PetscInt)size; /* sentinel: no voter yet */
  PetscCall(WrapMarkHash(coarse));
  if (ntot > 0) {
    PetscInt i, *pref;

    for (hcap = 16; hcap < 2 * ntot; hcap <<= 1);
    hmask = hcap - 1;
    PetscCall(PetscCalloc1(hcap, &hkey));
    PetscCall(PetscCalloc1(hcap, &hval));
    PetscCall(PetscMalloc1(ntot, &cellOf));
    PetscCall(PetscMalloc1((PetscInt)size + 1, &pref));
    pref[0] = 0;
    for (r = 0; r < size; ++r) pref[r + 1] = pref[r] + recvcounts[r];
    PetscCall(PetscTime(&tMark));
    PetscCall(WrapCoarseNearestCells(coarse, allCoords, ntot, dim, cellOf));
    {
      PetscLogDouble tNow;

      PetscCall(PetscTime(&tNow));
      PetscCall(PetscPrintf(PETSC_COMM_SELF, "  wrap-vote: grid-located %" PetscInt_FMT " points in %.1fs\n", ntot, (double)(tNow - tMark)));
    }
    for (i = 0; i < ntot; ++i) {
      PetscInt   cell, voter = -1;
      PetscInt64 key;

      cell = cellOf[i];
      if (cell < cStart || cell >= cEnd) {
        ++miss;
        continue;
      }
      {
        /* smallest r with pref[r+1] > pt == the rank that contributed point i */
        PetscInt lo = 0, hi = (PetscInt)size - 1;
        while (lo < hi) {
          const PetscInt mid = lo + (hi - lo) / 2;
          if (i < pref[mid + 1]) hi = mid;
          else lo = mid + 1;
        }
        if (i < pref[lo + 1]) voter = lo;
      }
      if (voter < 0) {
        ++miss;
        continue;
      }
      key  = ((PetscInt64)(cell - cStart)) * (PetscInt64)size + (PetscInt64)voter;
      {
        /* murmur3 finaliser: key & mask alone keeps only the low 22 bits (the voter),
           which puts every cell of one voter into a single linear-probe cluster. */
        unsigned long long hh = (unsigned long long)(key + 1);

        hh ^= hh >> 33;
        hh *= 0xff51afd7ed558ccdULL;
        hh ^= hh >> 33;
        hh *= 0xc4ceb9fe1a85ec53ULL;
        hh ^= hh >> 33;
        slot = (PetscInt)(hh & (unsigned long long)hmask);
      }
      while (hkey[slot] && hkey[slot] != key + 1) slot = (PetscInt)((slot + 1) & (PetscInt64)hmask);
      if (!hkey[slot]) {
        hkey[slot] = key + 1;
        hval[slot] = 1;
      } else ++hval[slot];
    }
    for (slot = 0; slot < hcap; ++slot) {
      PetscInt64 key;
      PetscInt   cell, voter, v;

      if (!hkey[slot]) continue;
      key   = hkey[slot] - 1;
      cell  = (PetscInt)(key / (PetscInt64)size);
      voter = (PetscInt)(key % (PetscInt64)size);
      v     = hval[slot];
      ++nz[cell];
      if (v > bestv[cell] || (v == bestv[cell] && v > 0 && voter < best[cell])) {
        bestv[cell] = v;
        best[cell]  = voter;
      }
    }
    PetscCall(PetscFree(cellOf));
    PetscCall(PetscFree(hkey));
    PetscCall(PetscFree(hval));
    PetscCall(PetscFree(pref));
  }
  for (c = 0; c < ncells; ++c) {
    if (bestv[c] > 0) {
      ++w;
      if (nz[c] > 1) ++multi;
      if (best[c] != centOwner[c]) ++re;
      owner[c] = best[c];
    } else owner[c] = centOwner[c];
  }
  PetscCall(PetscFree3(bestv, best, nz));
  {
    PetscLogDouble tNow;

    PetscCall(PetscTime(&tNow));
    PetscCall(PetscPrintf(PETSC_COMM_SELF, "  wrap-vote: total %.1fs for %" PetscInt_FMT " coarse cells\n", (double)(tNow - tStart), ncells));
  }
  *nW     = w;
  *nRe    = re;
  *nMulti = multi;
  *nMiss  = miss;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WrapMajorityOwnersDM(DM coarse, const PetscReal *allCoords, const PetscInt *recvcounts, PetscInt ntot, PetscInt dim, PetscMPIInt size, const PetscInt *centOwner, PetscInt *owner, PetscInt *nW, PetscInt *nRe, PetscInt *nMulti, PetscInt *nMiss)
{
  Vec                pointVec = NULL;
  PetscSF            cellSF   = NULL;
  const PetscSFNode *found    = NULL;
  PetscInt          *bestv = NULL, *best = NULL, *nz = NULL;
  PetscInt64        *hkey  = NULL;
  PetscInt          *hval  = NULL;
  PetscInt          hcap = 0, hmask = 0, slot;
  PetscInt          nLocated = 0, cStart, cEnd, ncells, c, p, r, w = 0, re = 0, multi = 0, miss = 0;
  PetscScalar       *buf = NULL;

  PetscFunctionBegin;
  PetscCall(DMPlexGetHeightStratum(coarse, 0, &cStart, &cEnd));
  ncells = cEnd - cStart;
  /* Votes are kept sparsely: only the (coarse cell, rank) pairs that actually
     receive a vote exist, so the storage is O(located interface points) instead
     of O(ncells*size).  The dense form needs ~244 GB on rank 0 at 16k ranks and
     ~488 GB at 32k ranks, which is what made the 16k run die with a SEGV.
     The per-cell aggregates stay dense: max vote, its rank, and the voter count. */
  PetscCall(PetscCalloc3(ncells, &bestv, ncells, &best, ncells, &nz));
  for (c = 0; c < ncells; ++c) best[c] = (PetscInt)size; /* sentinel: no voter yet */
  PetscCall(WrapMarkHash(coarse));
  if (ntot > 0) {
    const PetscInt *ilocal = NULL;
    PetscInt        i, *pref;

    for (hcap = 16; hcap < 2 * ntot; hcap <<= 1);
    hmask = hcap - 1;
    PetscCall(PetscCalloc1(hcap, &hkey));
    PetscCall(PetscCalloc1(hcap, &hval));
    PetscCall(VecCreateSeq(PETSC_COMM_SELF, ntot * dim, &pointVec));
    PetscCall(VecSetBlockSize(pointVec, dim));
    PetscCall(VecGetArray(pointVec, &buf));
    for (p = 0; p < ntot * dim; ++p) buf[p] = allCoords[p];
    PetscCall(VecRestoreArray(pointVec, &buf));
    PetscCall(PetscSFCreate(PETSC_COMM_SELF, &cellSF));
    PetscCall(DMLocatePoints(coarse, pointVec, DM_POINTLOCATION_NEAREST, &cellSF));
    PetscCall(PetscSFGetGraph(cellSF, NULL, &nLocated, &ilocal, &found));
    PetscCall(PetscMalloc1((PetscInt)size + 1, &pref));
    pref[0] = 0;
    for (r = 0; r < size; ++r) pref[r + 1] = pref[r] + recvcounts[r];
    for (i = 0; i < nLocated && found; ++i) {
      PetscInt   cell, voter = -1;
      PetscInt   pt = ilocal ? ilocal[i] : i;
      PetscInt64 key;

      cell = found[i].index;
      if (pt < 0 || pt >= ntot || cell < cStart || cell >= cEnd) {
        ++miss;
        continue;
      }
      {
        /* smallest r with pref[r+1] > pt == the rank that contributed point pt */
        PetscInt lo = 0, hi = (PetscInt)size - 1;
        while (lo < hi) {
          const PetscInt mid = lo + (hi - lo) / 2;
          if (pt < pref[mid + 1]) hi = mid;
          else lo = mid + 1;
        }
        if (pt < pref[lo + 1]) voter = lo;
      }
      if (voter < 0) {
        ++miss;
        continue;
      }
      key  = ((PetscInt64)(cell - cStart)) * (PetscInt64)size + (PetscInt64)voter;
      {
        /* murmur3 finaliser: key & mask alone keeps only the low 22 bits (the voter),
           which puts every cell of one voter into a single linear-probe cluster. */
        unsigned long long hh = (unsigned long long)(key + 1);

        hh ^= hh >> 33;
        hh *= 0xff51afd7ed558ccdULL;
        hh ^= hh >> 33;
        hh *= 0xc4ceb9fe1a85ec53ULL;
        hh ^= hh >> 33;
        slot = (PetscInt)(hh & (unsigned long long)hmask);
      }
      while (hkey[slot] && hkey[slot] != key + 1) slot = (PetscInt)((slot + 1) & (PetscInt64)hmask);
      if (!hkey[slot]) {
        hkey[slot] = key + 1;
        hval[slot] = 1;
      } else ++hval[slot];
    }
    for (slot = 0; slot < hcap; ++slot) {
      PetscInt64 key;
      PetscInt   cell, voter, v;

      if (!hkey[slot]) continue;
      key   = hkey[slot] - 1;
      cell  = (PetscInt)(key / (PetscInt64)size);
      voter = (PetscInt)(key % (PetscInt64)size);
      v     = hval[slot];
      ++nz[cell];
      if (v > bestv[cell] || (v == bestv[cell] && v > 0 && voter < best[cell])) {
        bestv[cell] = v;
        best[cell]  = voter;
      }
    }
    PetscCall(PetscFree(hkey));
    PetscCall(PetscFree(hval));
    PetscCall(PetscFree(pref));
    PetscCall(PetscSFDestroy(&cellSF));
    PetscCall(VecDestroy(&pointVec));
  }
  for (c = 0; c < ncells; ++c) {
    if (bestv[c] > 0) {
      ++w;
      if (nz[c] > 1) ++multi;
      if (best[c] != centOwner[c]) ++re;
      owner[c] = best[c];
    } else owner[c] = centOwner[c];
  }
  PetscCall(PetscFree3(bestv, best, nz));
  *nW     = w;
  *nRe    = re;
  *nMulti = multi;
  *nMiss  = miss;
  PetscFunctionReturn(PETSC_SUCCESS);
}


/* ------------------------------------------------------------------ */
/* Parallel coarse-wrap locate (option -wrap_parallel_locate).         */
/* The serial path copies the 1.86M-cell coarse mesh onto rank 0 and    */
/* locates every gathered interface point there with DMLocatePoints,    */
/* which degenerates into an almost global search per point.  Here the  */
/* cell geometry is broadcast once and every rank searches its own      */
/* slice with a uniform centroid grid plus an exact point-in-tet test.  */
/* ------------------------------------------------------------------ */

typedef struct {
  PetscInt   ncells, cStart, nverts, dim;
  PetscInt  *cellVerts;
  PetscReal *vertXYZ;
  PetscReal *cent;
  PetscInt   gn[3];
  PetscReal  gmin[3], span[3], dxmin, maxRadius;
  PetscInt  *cnt, *off, *items;
} WrapCoarseGeom;

static PetscErrorCode WrapCoarseGeomDestroy(WrapCoarseGeom *g)
{
  PetscFunctionBegin;
  PetscCall(PetscFree(g->cellVerts));
  PetscCall(PetscFree(g->vertXYZ));
  PetscCall(PetscFree(g->cent));
  PetscCall(PetscFree(g->cnt));
  PetscCall(PetscFree(g->off));
  PetscCall(PetscFree(g->items));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static inline PetscBool WrapTetTest(const PetscReal *a, const PetscReal *b, const PetscReal *c, const PetscReal *d, const PetscReal *p, PetscReal *dist)
{
  PetscReal v0[3], v1[3], v2[3], r[3], det, l[4], m[3], q[3], dd = 0, tol = 1.0e-10, sum = 0;
  PetscInt  k, inside;

  for (k = 0; k < 3; ++k) {
    v0[k] = b[k] - a[k];
    v1[k] = c[k] - a[k];
    v2[k] = d[k] - a[k];
    r[k]  = p[k] - a[k];
  }
  det = v0[0] * (v1[1] * v2[2] - v1[2] * v2[1]) - v0[1] * (v1[0] * v2[2] - v1[2] * v2[0]) + v0[2] * (v1[0] * v2[1] - v1[1] * v2[0]);
  if (PetscAbsReal(det) < 1.0e-300) { *dist = PETSC_MAX_REAL; return PETSC_FALSE; }
  m[0] = v1[1] * v2[2] - v1[2] * v2[1];
  m[1] = v1[2] * v2[0] - v1[0] * v2[2];
  m[2] = v1[0] * v2[1] - v1[1] * v2[0];
  l[1] = (r[0] * m[0] + r[1] * m[1] + r[2] * m[2]) / det;
  m[0] = r[1] * v2[2] - r[2] * v2[1];
  m[1] = r[2] * v2[0] - r[0] * v2[2];
  m[2] = r[0] * v2[1] - r[1] * v2[0];
  l[2] = (v0[0] * m[0] + v0[1] * m[1] + v0[2] * m[2]) / det;
  m[0] = v1[1] * r[2] - v1[2] * r[1];
  m[1] = v1[2] * r[0] - v1[0] * r[2];
  m[2] = v1[0] * r[1] - v1[1] * r[0];
  l[3] = (v0[0] * m[0] + v0[1] * m[1] + v0[2] * m[2]) / det;
  l[0] = 1.0 - l[1] - l[2] - l[3];
  inside = (l[0] >= -tol && l[1] >= -tol && l[2] >= -tol && l[3] >= -tol);
  if (inside) {
    *dist = 0.0;
    return PETSC_TRUE;
  }
  /* closest point of the (clamped) simplex: clamp the barycentrics, renormalise
     and evaluate; this is the distance DMLocatePoints NEAREST uses to pick the
     cell it snaps the point onto. */
  for (k = 0; k < 4; ++k) {
    l[k] = PetscMax(l[k], 0.0);
    sum += l[k];
  }
  if (sum <= 0.0) { *dist = PETSC_MAX_REAL; return PETSC_FALSE; }
  for (k = 0; k < 3; ++k) q[k] = (l[0] * a[k] + l[1] * b[k] + l[2] * c[k] + l[3] * d[k]) / sum;
  for (k = 0; k < 3; ++k) {
    const PetscReal t = p[k] - q[k];

    dd += t * t;
  }
  *dist = PetscSqrtReal(dd);
  return PETSC_FALSE;
}


static PetscErrorCode WrapCoarseGeomSetUp(DM coarse, PetscMPIInt rank, PetscMPIInt size, WrapCoarseGeom *g)
{
  MPI_Comm       comm;
  PetscInt       c, i, k, d, pStart, pEnd, vStart, vEnd, cStart, cEnd, b, gtot;
  PetscInt      *vmap = NULL;
  PetscLogDouble t0, t1;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)coarse, &comm));
  PetscCall(PetscTime(&t0));
  PetscCall(DMGetCoordinateDim(coarse, &g->dim));
  PetscCall(DMPlexGetDepthStratum(coarse, 0, &vStart, &vEnd));
  PetscCall(DMPlexGetHeightStratum(coarse, 0, &cStart, &cEnd));
  g->ncells = cEnd - cStart;
  g->cStart = cStart;
  g->nverts = 0;
  if (!rank) {
    Vec                cvec;
    const PetscScalar *carr = NULL;

    PetscCall(DMGetCoordinatesLocal(coarse, &cvec));
    PetscCall(VecGetArrayRead(cvec, &carr));
    PetscCall(DMPlexGetChart(coarse, &pStart, &pEnd));
    PetscCall(PetscMalloc1(PetscMax(pEnd - pStart, 1), &vmap));
    for (i = 0; i < pEnd - pStart; ++i) vmap[i] = -1;
    PetscCall(PetscMalloc1(PetscMax(g->ncells * 4, 1), &g->cellVerts));
    for (c = 0; c < g->ncells; ++c) {
      PetscInt  clSize = 0;
      PetscInt *closure = NULL;

      PetscCall(DMPlexGetTransitiveClosure(coarse, cStart + c, PETSC_TRUE, &clSize, &closure));
      k = 0;
      for (i = 0; i < clSize && k < 4; ++i) {
        const PetscInt pnt = closure[2 * i];

        if (pnt >= vStart && pnt < vEnd) {
          if (vmap[pnt - pStart] < 0) vmap[pnt - pStart] = g->nverts++;
          g->cellVerts[c * 4 + k++] = vmap[pnt - pStart];
        }
      }
      PetscCall(DMPlexRestoreTransitiveClosure(coarse, cStart + c, PETSC_TRUE, &clSize, &closure));
      PetscCheck(k == 4, PETSC_COMM_SELF, PETSC_ERR_ARG_WRONGSTATE, "coarse cell %" PetscInt_FMT " has %" PetscInt_FMT " vertices (non-tet mesh?)", c, k);
    }
    PetscCall(PetscMalloc1(PetscMax(g->nverts * g->dim, 1), &g->vertXYZ));
    {
      PetscSection cs;

      PetscCall(DMGetCoordinateSection(coarse, &cs));
      for (i = 0; i < pEnd - pStart; ++i) {
        PetscScalar *xv = NULL;
        PetscInt     nv = 0;

        if (vmap[i] < 0) continue;
        PetscCall(DMPlexVecGetClosure(coarse, cs, cvec, pStart + i, &nv, &xv));
        for (d = 0; d < g->dim && d < nv; ++d) g->vertXYZ[vmap[i] * g->dim + d] = PetscRealPart(xv[d]);
        PetscCall(DMPlexVecRestoreClosure(coarse, cs, cvec, pStart + i, &nv, &xv));
      }
    }
    PetscCall(VecRestoreArrayRead(cvec, &carr));
    PetscCall(PetscFree(vmap));
  }
  PetscCallMPI(MPI_Bcast(&g->ncells, 1, MPIU_INT, 0, comm));
  PetscCallMPI(MPI_Bcast(&g->cStart, 1, MPIU_INT, 0, comm));
  PetscCallMPI(MPI_Bcast(&g->nverts, 1, MPIU_INT, 0, comm));
  if (rank) {
    PetscCall(PetscMalloc1(PetscMax(g->ncells * 4, 1), &g->cellVerts));
    PetscCall(PetscMalloc1(PetscMax(g->nverts * g->dim, 1), &g->vertXYZ));
  }
  PetscCallMPI(MPI_Bcast(g->cellVerts, (PetscMPIInt)(g->ncells * 4), MPIU_INT, 0, comm));
  PetscCallMPI(MPI_Bcast(g->vertXYZ, (PetscMPIInt)(g->nverts * g->dim), MPIU_REAL, 0, comm));
  PetscCall(PetscMalloc1(PetscMax(g->ncells * g->dim, 1), &g->cent));
  for (c = 0; c < g->ncells; ++c) {
    for (d = 0; d < g->dim; ++d) {
      PetscReal s = 0;

      for (k = 0; k < 4; ++k) s += g->vertXYZ[g->cellVerts[c * 4 + k] * g->dim + d];
      g->cent[c * g->dim + d] = s / 4.0;
    }
  }
  for (d = 0; d < 3; ++d) {
    PetscReal mx = -PETSC_MAX_REAL;

    g->gmin[d] = (d < g->dim) ? PETSC_MAX_REAL : 0.0;
    for (c = 0; c < g->ncells; ++c) {
      if (d >= g->dim) break;
      g->gmin[d] = PetscMin(g->gmin[d], g->cent[c * g->dim + d]);
      mx         = PetscMax(mx, g->cent[c * g->dim + d]);
    }
    g->span[d] = (d < g->dim) ? PetscMax(mx - g->gmin[d], 1.0e-12) : 1.0;
  }
  {
    PetscInt n = (PetscInt)PetscPowReal((PetscReal)PetscMax(g->ncells, 1), 1.0 / (PetscReal)g->dim);

    if (n < 1) n = 1;
    if (n > 200) n = 200;
    g->gn[0] = n;
    g->gn[1] = (g->dim > 1) ? n : 1;
    g->gn[2] = (g->dim > 2) ? n : 1;
  }
  gtot = g->gn[0] * g->gn[1] * g->gn[2];
  PetscCall(PetscCalloc1(gtot, &g->cnt));
  for (c = 0; c < g->ncells; ++c) {
    PetscInt b3[3] = {0, 0, 0}, bid;

    for (d = 0; d < g->dim; ++d) {
      b = (PetscInt)((g->cent[c * g->dim + d] - g->gmin[d]) / g->span[d] * (PetscReal)g->gn[d]);

      if (b < 0) b = 0;
      if (b >= g->gn[d]) b = g->gn[d] - 1;
      b3[d] = b;
    }
    bid = b3[0] + g->gn[0] * (b3[1] + g->gn[1] * b3[2]);
    g->cnt[bid]++;
  }
  PetscCall(PetscMalloc1(gtot + 1, &g->off));
  g->off[0] = 0;
  for (b = 0; b < gtot; ++b) g->off[b + 1] = g->off[b] + g->cnt[b];
  PetscCall(PetscMalloc1(PetscMax(g->off[gtot], 1), &g->items));
  for (b = 0; b < gtot; ++b) g->cnt[b] = g->off[b];
  for (c = 0; c < g->ncells; ++c) {
    PetscInt b3[3] = {0, 0, 0}, bid;

    for (d = 0; d < g->dim; ++d) {
      b = (PetscInt)((g->cent[c * g->dim + d] - g->gmin[d]) / g->span[d] * (PetscReal)g->gn[d]);

      if (b < 0) b = 0;
      if (b >= g->gn[d]) b = g->gn[d] - 1;
      b3[d] = b;
    }
    bid = b3[0] + g->gn[0] * (b3[1] + g->gn[1] * b3[2]);
    g->items[g->cnt[bid]++] = c;
  }
  g->dxmin = PETSC_MAX_REAL;
  for (d = 0; d < g->dim; ++d) g->dxmin = PetscMin(g->dxmin, g->span[d] / (PetscReal)g->gn[d]);
  if (g->dxmin <= 0.0) g->dxmin = 1.0e-12;
  g->maxRadius = 0.0;
  for (c = 0; c < g->ncells; ++c) {
    PetscReal rad = 0;

    for (k = 0; k < 4; ++k) {
      PetscReal dd = 0;

      for (d = 0; d < g->dim; ++d) {
        const PetscReal t = g->vertXYZ[g->cellVerts[c * 4 + k] * g->dim + d] - g->cent[c * g->dim + d];

        dd += t * t;
      }
      rad = PetscMax(rad, dd);
    }
    g->maxRadius = PetscMax(g->maxRadius, PetscSqrtReal(rad));
  }
  PetscCall(PetscTime(&t1));
  if (!rank) PetscCall(PetscPrintf(comm, "  wrap-par: geom %" PetscInt_FMT " cells %" PetscInt_FMT " verts grid %" PetscInt_FMT "x%" PetscInt_FMT "x%" PetscInt_FMT " %.1fs\n", g->ncells, g->nverts, g->gn[0], g->gn[1], g->gn[2], (double)(t1 - t0)));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WrapCoarseFindCells(WrapCoarseGeom *g, const PetscReal *pts, PetscInt npts, PetscInt *cellOf, PetscInt *nFallback, PetscInt *nHit)
{
  PetscInt p, d, ring, maxring;

  PetscFunctionBegin;
  *nFallback = 0;
  *nHit      = 0;
  maxring    = 12; /* bounded scan: a handful of rings already covers ~1e5 cells */
  for (p = 0; p < npts; ++p) {
    const PetscReal *pt = pts + (size_t)p * g->dim;
    PetscInt         b3[3] = {0, 0, 0}, found = -1, bestc = -1;
    PetscReal        bestd = PETSC_MAX_REAL;

    for (d = 0; d < g->dim; ++d) {
      PetscInt b = (PetscInt)((pt[d] - g->gmin[d]) / g->span[d] * (PetscReal)g->gn[d]);

      if (b < 0) b = 0;
      if (b >= g->gn[d]) b = g->gn[d] - 1;
      b3[d] = b;
    }
    for (ring = 0; ring <= maxring && found < 0; ++ring) {
      PetscInt i0[3], i1[3], ix, iy, iz;

      for (d = 0; d < 3; ++d) {
        PetscInt lo = b3[d] - ring, hi = b3[d] + ring;

        if (lo < 0) lo = 0;
        if (hi >= g->gn[d]) hi = g->gn[d] - 1;
        i0[d] = lo;
        i1[d] = hi;
      }
      for (iz = i0[2]; iz <= i1[2] && found < 0; ++iz) {
        for (iy = i0[1]; iy <= i1[1] && found < 0; ++iy) {
          for (ix = i0[0]; ix <= i1[0] && found < 0; ++ix) {
            const PetscInt bid = ix + g->gn[0] * (iy + g->gn[1] * iz);
            PetscInt       q;

            for (q = g->off[bid]; q < g->off[bid + 1]; ++q) {
              const PetscInt   c = g->items[q];
              const PetscReal *a = g->vertXYZ + g->cellVerts[c * 4 + 0] * g->dim;
              const PetscReal *b2 = g->vertXYZ + g->cellVerts[c * 4 + 1] * g->dim;
              const PetscReal *c2 = g->vertXYZ + g->cellVerts[c * 4 + 2] * g->dim;
              const PetscReal *e = g->vertXYZ + g->cellVerts[c * 4 + 3] * g->dim;
              PetscReal        td = PETSC_MAX_REAL;

              if (WrapTetTest(a, b2, c2, e, pt, &td)) { found = c; break; }
              if (td < bestd) { bestd = td; bestc = c; }
            }
          }
        }
      }
      /* unvisited cells have their centroid at least ring*dxmin away, so no cell
         beyond ring*dxmin + maxRadius can be closer than the best found so far */
      if (found < 0 && bestc >= 0 && (PetscReal)ring * g->dxmin > bestd + g->maxRadius) break;
    }
    if (found >= 0) {
      cellOf[p] = g->cStart + found;
      ++(*nHit);
    } else if (bestc >= 0) {
      cellOf[p] = g->cStart + bestc;
      ++(*nFallback);
    } else {
      cellOf[p] = -1;
    }
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}


/* Deliver each rank the slice of the gathered interface points it will locate.
   Broadcasting the whole set costs ntot*dim*size bytes (311 GB at 8192 ranks);
   an Alltoallv of the slices costs ntot*dim. */
static PetscErrorCode WrapScatterPointSlices(MPI_Comm comm, PetscMPIInt rank, PetscMPIInt size, const PetscReal *allXY, const PetscInt *recvcounts, PetscInt ntot, PetscInt dim, PetscReal **slice, PetscInt *i0, PetscInt *nloc)
{
  PetscInt  *cnt = NULL, *disp = NULL, *rcnt = NULL, *rdisp = NULL, *pref = NULL;
  char      *sbuf = NULL, *rbuf = NULL;
  PetscInt   p, tot = 0, js;
  PetscInt   pstart = 0, pend = 0;

  PetscFunctionBegin;
  *i0   = (PetscInt)(((PetscInt64)ntot * rank) / size);
  *nloc = (PetscInt)(((PetscInt64)ntot * (rank + 1)) / size) - *i0;
  PetscCall(PetscMalloc1(PetscMax(*nloc * dim, 1), slice));
  PetscCall(PetscCalloc2(size, &cnt, size, &disp));
  PetscCall(PetscMalloc1((PetscInt)size + 1, &pref));
  pref[0] = 0;
  for (PetscInt r = 0; r < size; ++r) pref[r + 1] = pref[r] + recvcounts[r];
  /* this rank contributed global points [pstart,pend): work out where each goes */
  for (PetscInt r = 0; r < size; ++r) {
    if (r == (PetscInt)rank) {
      pstart = pref[r];
      pend   = pref[r + 1];
      break;
    }
  }
  for (p = pstart; p < pend; ++p) {
    const PetscInt dst = (PetscInt)(((PetscInt64)p * size) / PetscMax(ntot, 1));

    cnt[dst] += (PetscInt)(3 * sizeof(double) + sizeof(PetscInt));
  }
  for (js = 1; js < size; ++js) disp[js] = disp[js - 1] + cnt[js - 1];
  PetscCall(PetscMalloc1(PetscMax(disp[size - 1] + cnt[size - 1], 1), &sbuf));
  {
    PetscInt *fill = NULL;

    PetscCall(PetscCalloc1(size, &fill));
    for (p = pstart; p < pend; ++p) {
      const PetscInt dst = (PetscInt)(((PetscInt64)p * size) / PetscMax(ntot, 1));
      char          *q = sbuf + disp[dst] + fill[dst];
      PetscInt       idx = p;
      double         v[3];
      PetscInt       d;

      for (d = 0; d < 3; ++d) v[d] = (double)allXY[p * dim + d];
      memcpy(q, &idx, sizeof(PetscInt));
      memcpy(q + sizeof(PetscInt), v, 3 * sizeof(double));
      fill[dst] += (PetscInt)(3 * sizeof(double) + sizeof(PetscInt));
    }
    PetscCall(PetscFree(fill));
    (void)js;
  }
  PetscCall(PetscCalloc2(size, &rcnt, size, &rdisp));
  PetscCallMPI(MPI_Alltoall(cnt, 1, MPIU_INT, rcnt, 1, MPIU_INT, comm));
  for (js = 1; js < size; ++js) rdisp[js] = rdisp[js - 1] + rcnt[js - 1];
  PetscCall(PetscMalloc1(PetscMax(rdisp[size - 1] + rcnt[size - 1], 1), &rbuf));
  PetscCallMPI(MPI_Alltoallv(sbuf, cnt, disp, MPI_BYTE, rbuf, rcnt, rdisp, MPI_BYTE, comm));
  for (js = 0; js < size; ++js) {
    char *q = rbuf + rdisp[js];
    char *endq = q + rcnt[js];

    while (q < endq) {
      PetscInt idx;
      double   v[3];
      PetscInt d;

      memcpy(&idx, q, sizeof(PetscInt));
      memcpy(v, q + sizeof(PetscInt), 3 * sizeof(double));
      if (idx >= *i0 && idx < *i0 + *nloc) {
        for (d = 0; d < dim; ++d) (*slice)[(idx - *i0) * dim + d] = (PetscReal)v[d];
      }
      q += 3 * sizeof(double) + sizeof(PetscInt);
    }
  }
  tot = rdisp[size - 1] + rcnt[size - 1];
  (void)tot;
  PetscCall(PetscFree(sbuf));
  PetscCall(PetscFree(rbuf));
  PetscCall(PetscFree(cnt));
  PetscCall(PetscFree(disp));
  PetscCall(PetscFree(rcnt));
  PetscCall(PetscFree(rdisp));
  PetscCall(PetscFree(pref));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WrapMajorityOwnersPar(DM coarse, const PetscReal *xyLoc, PetscInt locI0, PetscInt locN, const PetscInt *recvcounts, PetscInt ntot, PetscInt dim, PetscMPIInt size, const PetscInt *centOwner, PetscInt *owner, PetscInt *nW, PetscInt *nRe, PetscInt *nMulti, PetscInt *nMiss)
{
  MPI_Comm        comm;
  PetscMPIInt     rank;
  WrapCoarseGeom  g;
  PetscLogDouble  tg0 = 0.0;
  PetscInt        i0, i1, nloc, nfb = 0, nhit = 0, nsend = 0, *cellOf = NULL, *sbuf = NULL, *rbuf = NULL, *rcnt = NULL, *rdisp = NULL, *rc2 = NULL;
  PetscLogDouble  t0, t1;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)coarse, &comm));
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCall(PetscMemzero(&g, sizeof(g)));
  PetscCall(PetscTime(&t0));
  PetscCall(WrapCoarseGeomSetUp(coarse, rank, size, &g));
  i0   = locI0;
  i1   = locI0 + locN;
  nloc = locN;
  PetscCall(PetscMalloc1(PetscMax(nloc, 1), &cellOf));
  PetscCall(WrapCoarseFindCells(&g, xyLoc, nloc, cellOf, &nfb, &nhit));
  PetscCall(PetscTime(&t1));
  {
    PetscReal    tl = (PetscReal)(t1 - t0), tmax = 0, tsum = 0, tmin = PETSC_MAX_REAL;

    PetscCallMPI(MPIU_Allreduce(&tl, &tmax, 1, MPIU_REAL, MPI_MAX, comm));
    PetscCallMPI(MPIU_Allreduce(&tl, &tsum, 1, MPIU_REAL, MPI_SUM, comm));
    PetscCallMPI(MPIU_Allreduce(&tl, &tmin, 1, MPIU_REAL, MPI_MIN, comm));
    PetscCall(PetscPrintf(comm, "  wrap-par: locate rank-min/avg/max %.1f/%.1f/%.1fs (hit %" PetscInt_FMT " fallback %" PetscInt_FMT " on rank 0)\n", (double)tmin, (double)(tsum / size), (double)tmax, nhit, nfb));
    PetscCall(PetscTime(&tg0));
  }
  PetscCall(PetscMalloc1(PetscMax(2 * nloc, 2), &sbuf));
  for (PetscInt p = 0; p < nloc; ++p) {
    if (cellOf[p] < 0) continue;
    sbuf[2 * nsend]     = i0 + p;
    sbuf[2 * nsend + 1] = cellOf[p];
    ++nsend;
  }
  PetscCall(PetscMalloc3(size, &rcnt, size, &rdisp, size, &rc2));
  PetscCallMPI(MPI_Gather(&nsend, 1, MPIU_INT, rcnt, 1, MPIU_INT, 0, comm));
  if (!rank) {
    PetscInt tot = 0;

    rdisp[0] = 0;
    for (PetscMPIInt r = 0; r < size; ++r) {
      rc2[r] = 2 * rcnt[r];
      if (r + 1 < size) rdisp[r + 1] = rdisp[r] + rc2[r];
      tot += rc2[r];
    }
    PetscCall(PetscMalloc1(PetscMax(tot, 2), &rbuf));
    PetscCallMPI(MPI_Gatherv(sbuf, 2 * nsend, MPIU_INT, rbuf, rc2, rdisp, MPIU_INT, 0, comm));
    { PetscLogDouble tg; PetscCall(PetscTime(&tg)); PetscCall(PetscPrintf(comm, "  wrap-par: gather %.1fs pairs=%" PetscInt_FMT "\n", (double)(tg - tg0), (PetscInt)(tot / 2))); }
    {
      PetscInt   *bestv = NULL, *best = NULL, *nz = NULL, *pref = NULL;
      PetscInt64 *hkey = NULL;
      PetscInt   *hval = NULL, hcap = 0, hmask = 0, slot, c, w = 0, re = 0, multi = 0, miss = 0;

      PetscCall(PetscCalloc3(g.ncells, &bestv, g.ncells, &best, g.ncells, &nz));
      for (c = 0; c < g.ncells; ++c) best[c] = (PetscInt)size;
      for (hcap = 16; hcap < 2 * PetscMax(ntot, 1); hcap <<= 1);
      hmask = hcap - 1;
      PetscCall(PetscCalloc1(hcap, &hkey));
      PetscCall(PetscMalloc1(hcap, &hval));
      for (slot = 0; slot < hcap; ++slot) hval[slot] = -1;
      PetscCall(PetscMalloc1((PetscInt)size + 1, &pref));
      pref[0] = 0;
      for (PetscMPIInt r = 0; r < size; ++r) pref[r + 1] = pref[r] + recvcounts[r];
      for (PetscInt q = 0; q < tot; q += 2) {
        const PetscInt pt = rbuf[q], cell = rbuf[q + 1];
        PetscInt       lo = 0, hi = (PetscInt)size - 1, voter;
        const PetscInt ci = cell - g.cStart;

        if (ci < 0 || ci >= g.ncells) { ++miss; continue; }
        while (lo < hi) {
          const PetscInt mid = (lo + hi) / 2;

          if (pref[mid + 1] > pt) hi = mid;
          else lo = mid + 1;
        }
        voter = lo;
        if (voter < 0 || voter >= (PetscInt)size) { ++miss; continue; }
        {
          const PetscInt64 key = ((PetscInt64)ci << 32) | (PetscInt64)voter;

          {
            unsigned long long hh = (unsigned long long)key;

            hh ^= hh >> 33;
            hh *= 0xff51afd7ed558ccdULL;
            hh ^= hh >> 33;
            hh *= 0xc4ceb9fe1a85ec53ULL;
            hh ^= hh >> 33;
            slot = (PetscInt)(hh & (unsigned long long)hmask);
          }
          while (hval[slot] >= 0 && hkey[slot] != key) slot = (slot + 1) & hmask;
          if (hval[slot] < 0) {
            hkey[slot] = key;
            hval[slot] = 0;
          }
          ++hval[slot];
          ++nz[ci];
          if (hval[slot] > bestv[ci]) {
            bestv[ci] = hval[slot];
            best[ci]  = voter;
          }
        }
      }
      for (c = 0; c < g.ncells; ++c) {
        if (best[c] >= (PetscInt)size) {
          owner[c] = centOwner[c];
        } else {
          owner[c] = best[c];
          ++w;
          if (nz[c] > bestv[c]) ++multi;
          if (best[c] != centOwner[c]) ++re;
        }
      }
      { PetscLogDouble tt; PetscCall(PetscTime(&tt)); PetscCall(PetscPrintf(comm, "  wrap-par: tally %.1fs\n", (double)(tt - tg0))); }
      *nW     = w;
      *nRe    = re;
      *nMulti = multi;
      *nMiss  = miss;
      PetscCall(PetscFree3(bestv, best, nz));
      PetscCall(PetscFree(hkey));
      PetscCall(PetscFree(hval));
      PetscCall(PetscFree(pref));
    }
    PetscCall(PetscFree(rbuf));
  } else {
    PetscCallMPI(MPI_Gatherv(sbuf, 2 * nsend, MPIU_INT, NULL, NULL, NULL, MPIU_INT, 0, comm));
  }
  PetscCall(PetscFree(cellOf));
  PetscCall(PetscFree(sbuf));
  PetscCall(PetscFree3(rcnt, rdisp, rc2));
  PetscCall(WrapCoarseGeomDestroy(&g));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WrapMajorityOwners(DM coarse, const PetscReal *allCoords, const PetscInt *recvcounts, PetscInt ntot, PetscInt dim, PetscMPIInt size, const PetscInt *centOwner, PetscInt *owner, PetscInt *nW, PetscInt *nRe, PetscInt *nMulti, PetscInt *nMiss)
{
  PetscBool grid = PETSC_FALSE;

  PetscFunctionBegin;
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-wrap_grid_locator", &grid, NULL));
  if (grid) {
    PetscCall(WrapMajorityOwnersGrid(coarse, allCoords, recvcounts, ntot, dim, size, centOwner, owner, nW, nRe, nMulti, nMiss));
  } else {
    PetscCall(WrapMajorityOwnersDM(coarse, allCoords, recvcounts, ntot, dim, size, centOwner, owner, nW, nRe, nMulti, nMiss));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WrapDistributeCoarse(DM *dm)
{
  DM               levels[8], coarse, ndm = NULL;
  PetscPartitioner part;
  MPI_Comm         comm;
  PetscReal       *cent = NULL, *localXY = NULL, *allXY = NULL;
  PetscInt        *centOwner = NULL, *owner = NULL, *sizes = NULL, *points = NULL, *recvcounts = NULL, *displs = NULL;
  PetscInt         n = 0, dim, ncells = 0, cStart = 0, cEnd = 0, nlocal = 0, ntot = 0, nW = 0, nRe = 0, nMulti = 0, nMiss = 0, nCentMiss = 0, c, oMin, oMax;
  PetscMPIInt      rank, size;
  PetscInt         nlIface;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)*dm, &comm));
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCallMPI(MPI_Comm_size(comm, &size));
  PetscCall(HierarchyCollect(*dm, levels, &n));
  PetscCheck(n >= 2, comm, PETSC_ERR_ARG_WRONGSTATE, "wrap cut needs a coarse DM");
  coarse = levels[1];
  PetscCall(WrapMarkHash(levels[0]));
  PetscCall(DMGetCoordinateDim(levels[0], &dim));
  PetscCall(DMPlexGetHeightStratum(coarse, 0, &cStart, &cEnd));
  ncells = cEnd - cStart;
  PetscCallMPI(MPI_Bcast(&ncells, 1, MPIU_INT, 0, comm));
  PetscCallMPI(MPI_Bcast(&cStart, 1, MPIU_INT, 0, comm));
  PetscCheck(ncells > 0, comm, PETSC_ERR_ARG_WRONGSTATE, "wrap cut: rank 0 coarse mesh has 0 cells");
  PetscCall(PetscMalloc1(ncells * dim, &cent));
  if (!rank) {
    for (c = 0; c < ncells; ++c) {
      PetscReal vol = 0, centroid[3] = {0, 0, 0};
      PetscInt  d;

      PetscCall(DMPlexComputeCellGeometryFVM(coarse, cStart + c, &vol, centroid, NULL));
      for (d = 0; d < dim; ++d) cent[c * dim + d] = centroid[d];
    }
  }
  PetscCallMPI(MPI_Bcast(cent, (PetscMPIInt)(ncells * dim), MPIU_REAL, 0, comm));
  PetscCall(PetscMalloc1(ncells, &centOwner));
  PetscCall(PetscMalloc1(ncells, &owner));
  PetscCall(PetscPrintf(comm, "wrap: locating %" PetscInt_FMT " coarse centroids on fine partitions (hash + bbox filter)...\n", ncells));
  PetscCall(PetscViewerFlush(PETSC_VIEWER_STDOUT_WORLD));
  PetscCall(WrapCentroidOwners(levels[0], cent, ncells, dim, centOwner));
  for (c = 0; c < ncells; ++c) {
    if (centOwner[c] < 0 || centOwner[c] >= (PetscInt)size) {
      centOwner[c] = 0;
      ++nCentMiss;
    }
  }
  {
    PetscLogDouble tw0, tw1;
    PetscCall(PetscTime(&tw0));
    PetscCall(WrapCollectIfaceCoords(levels[0], &localXY, &nlocal));
    nlIface = nlocal;
    PetscCall(PetscTime(&tw1));
    PetscCall(PetscPrintf(comm, "  wrap-phase: iface coords %.1fs (local %" PetscInt_FMT ")\n", (double)(tw1 - tw0), nlocal));
    PetscCall(PetscTime(&tw0));
    PetscCall(WrapGatherReals(comm, localXY, nlocal, dim, &allXY, &recvcounts, &displs, &ntot));
    PetscCall(PetscTime(&tw1));
    PetscCall(PetscPrintf(comm, "  wrap-phase: gather %.1fs (ntot %" PetscInt_FMT ")\n", (double)(tw1 - tw0), ntot));
    PetscCall(PetscTime(&tw0));
    {
      PetscBool parLocate = PETSC_FALSE;

      PetscCall(PetscOptionsGetBool(NULL, NULL, "-wrap_parallel_locate", &parLocate, NULL));
      if (parLocate) {
        PetscReal *xyAll = NULL;
        PetscInt  *rcAll = NULL, locI0, locN;

        PetscCall(PetscMalloc1(size, &rcAll));
        if (!rank) {
          for (PetscMPIInt r = 0; r < size; ++r) rcAll[r] = recvcounts[r];
        }
        PetscCallMPI(MPI_Bcast(&ntot, 1, MPIU_INT, 0, comm));
        PetscCallMPI(MPI_Bcast(rcAll, size, MPIU_INT, 0, comm));
        PetscCall(PetscMalloc1(PetscMax(ntot * dim, 1), &xyAll));
        if (!rank) {
          for (PetscInt q = 0; q < ntot * dim; ++q) xyAll[q] = allXY[q];
        }
        PetscCallMPI(MPI_Bcast(xyAll, (PetscMPIInt)(ntot * dim), MPIU_REAL, 0, comm));
        locI0 = (PetscInt)(((PetscInt64)ntot * rank) / size);
        locN  = (PetscInt)(((PetscInt64)ntot * (rank + 1)) / size) - locI0;
        /* Mirror the serial path: it copies the whole coarse mesh to a sequential DM
           and destroys it before the wrap vote.  Keep that here so the rank-0 heap and
           DM state going into DMPlexDistribute match the path that is known to work. */
        if (!rank) {
          DM warm = NULL;

          PetscCall(MeshCopyRoot(coarse, PETSC_COMM_SELF, &warm));
          PetscCall(DMDestroy(&warm));
        }
        PetscCall(WrapMajorityOwnersPar(coarse, xyAll + (size_t)locI0 * dim, locI0, locN, rcAll, ntot, dim, size, centOwner, owner, &nW, &nRe, &nMulti, &nMiss));
        PetscCall(PetscFree(rcAll));
        PetscCall(PetscFree(xyAll));
      } else if (!rank) {
        DM localCoarse;

        PetscCall(MeshCopyRoot(coarse, PETSC_COMM_SELF, &localCoarse));
        PetscCall(WrapMajorityOwners(localCoarse, allXY, recvcounts, ntot, dim, size, centOwner, owner, &nW, &nRe, &nMulti, &nMiss));
        PetscCall(DMDestroy(&localCoarse));
      }
    }
    PetscCall(PetscTime(&tw1));
    PetscCall(PetscPrintf(comm, "  wrap-phase: majority owners %.1fs\n", (double)(tw1 - tw0)));
  }
  PetscCallMPI(MPI_Bcast(owner, (PetscMPIInt)ncells, MPIU_INT, 0, comm));
  {
    char      dpath[PETSC_MAX_PATH_LEN] = {0};
    PetscBool dump = PETSC_FALSE;

    PetscCall(PetscOptionsGetBool(NULL, NULL, "-wrap_dump_owner", &dump, NULL));
    if (dump) {
      PetscCall(PetscOptionsGetString(NULL, NULL, "-wrap_dump_owner_file", dpath, sizeof(dpath), NULL));
      if (!rank && dpath[0]) {
        FILE *fp = fopen(dpath, "wb");

        if (fp) {
          fwrite(owner, sizeof(PetscInt), (size_t)ncells, fp);
          fclose(fp);
        }
      }
    }
  }
  PetscCallMPI(MPI_Bcast(&nW, 1, MPIU_INT, 0, comm));
  PetscCallMPI(MPI_Bcast(&nRe, 1, MPIU_INT, 0, comm));
  PetscCallMPI(MPI_Bcast(&nMulti, 1, MPIU_INT, 0, comm));
  PetscCallMPI(MPI_Bcast(&nMiss, 1, MPIU_INT, 0, comm));
  PetscCall(PetscPrintf(comm, "wrap owners: voted %" PetscInt_FMT " (multi-voter %" PetscInt_FMT ", revised-vs-centroid %" PetscInt_FMT "), centroid-only %" PetscInt_FMT ", unlocated points %" PetscInt_FMT "\n", nW, nMulti, nRe, ncells - nW, nMiss));
  {
    PetscInt gIface = 0, gCentMiss = 0;

    PetscCallMPI(MPIU_Allreduce(&nlIface, &gIface, 1, MPIU_INT, MPI_SUM, comm));
    gCentMiss = nCentMiss;
    PetscCall(PetscMalloc1(size, &sizes));
    PetscCall(PetscCalloc1(ncells, &points));
    if (!rank) {
      PetscInt *off, r;

      PetscCall(PetscCalloc1(size, &off));
      for (r = 0; r < size; ++r) sizes[r] = 0;
      for (c = 0; c < ncells; ++c) {
        PetscInt rnk = owner[c];

        if (rnk < 0 || rnk >= (PetscInt)size) rnk = 0;
        sizes[rnk]++;
      }
      {
        PetscInt nz = 0;

        for (r = 0; r < size; ++r) {
          if (!sizes[r]) ++nz;
        }
        /* DMPlexDistribute stalls when some rank is given no cells at all: hand every
           empty rank one cell taken from the currently largest one. */
        for (r = 0; r < size && nz; ++r) {
          if (sizes[r]) continue;
          {
            PetscInt b = 0, q, c2;

            for (q = 1; q < size; ++q) {
              if (sizes[q] > sizes[b]) b = q;
            }
            for (c2 = 0; c2 < ncells; ++c2) {
              if (owner[c2] == b) {
                owner[c2] = r;
                sizes[b]--;
                sizes[r]++;
                --nz;
                break;
              }
            }
          }
        }
      }
      off[0] = 0;
      for (r = 1; r < size; ++r) off[r] = off[r - 1] + sizes[r - 1];
      for (c = 0; c < ncells; ++c) {
        PetscInt rnk = owner[c];

        if (rnk < 0 || rnk >= (PetscInt)size) rnk = 0;
        points[off[rnk]++] = cStart + c;
      }
      PetscCall(PetscFree(off));
    }
    PetscCall(DMPlexGetPartitioner(coarse, &part));
    PetscCall(PetscPartitionerSetType(part, PETSCPARTITIONERSHELL));
    PetscCall(PetscPartitionerShellSetPartition(part, size, rank ? NULL : sizes, rank ? NULL : points));
    PetscCall(DMPlexDistribute(coarse, 0, NULL, &ndm));
    if (ndm) {
      PetscCall(DMSetCoarseDM(ndm, n > 2 ? levels[2] : NULL));
      PetscCall(DMSetCoarseDM(*dm, ndm));
      PetscCall(DMDestroy(&ndm));
    }
    PetscCall(DMSetUp(*dm));
    PetscCall(DMGetCoordinatesLocalSetUp(*dm));
    PetscCall(HierarchyCollect(*dm, levels, &n));
    PetscCall(DMPlexGetHeightStratum(levels[1], 0, &cStart, &cEnd));
    {
      PetscInt nOwned = cEnd - cStart;

      PetscCallMPI(MPIU_Allreduce(&nOwned, &oMin, 1, MPIU_INT, MPI_MIN, comm));
      PetscCallMPI(MPIU_Allreduce(&nOwned, &oMax, 1, MPIU_INT, MPI_MAX, comm));
    }
    PetscCall(PetscPrintf(comm, "wrap: |W|=%" PetscInt_FMT " reassigned=%" PetscInt_FMT " multiVote=%" PetscInt_FMT " ifaceVerts=%" PetscInt_FMT " ifaceMiss=%" PetscInt_FMT " centroidMiss=%" PetscInt_FMT " coarse owned min/max %" PetscInt_FMT "/%" PetscInt_FMT "\n", nW, nRe, nMulti, gIface, nMiss, gCentMiss, oMin, oMax));
  }
  PetscCall(PetscFree(cent));
  PetscCall(PetscFree(centOwner));
  PetscCall(PetscFree(owner));
  PetscCall(PetscFree(sizes));
  PetscCall(PetscFree(points));
  PetscCall(PetscFree(localXY));
  PetscCall(PetscFree(allXY));
  PetscCall(PetscFree(recvcounts));
  PetscCall(PetscFree(displs));
  PetscFunctionReturn(PETSC_SUCCESS);
}


/* The cache format and the rebuild logic live in src/fem/mesh_cache.cxx, so that
   tools/cache_probe.cxx exercises exactly the code the solver runs. */
static PetscErrorCode WriteMeshCache(DM dm, const char *dir)
{
  PetscFunctionBeginUser;
  PetscCall(MeshCacheWrite(dm, dir));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Rebuild the distributed fine mesh from a per-rank cache directory written by
   WriteMeshCache. */
static PetscErrorCode LoadMeshCache(MPI_Comm comm, const char *dir, DM *dm)
{
  PetscFunctionBeginUser;
  PetscCall(MeshCacheRead(comm, dir, dm));
  PetscFunctionReturn(PETSC_SUCCESS);
}


/* Distribute the loaded mesh with an explicitly chosen partitioner.
 *
 * Since PETSc 3.15, DMPlexDistribute() no longer calls
 * PetscPartitionerSetFromOptions() itself (see PETSc commit a0058e54,
 * "partitioner must be set from options explicitly"), so options such as
 * -petscpartitioner_type never reach the PetscPartitioner unless we apply them
 * here.  typeOverride forces a concrete type (used for the cheap first stage of
 * a two-stage distribution); when it is NULL the type comes from the options
 * database, e.g. -petscpartitioner_type multistage. */
static PetscErrorCode DistributeMeshExplicit(DM *dm, PetscInt overlap, const char *typeOverride)
{
  DM               dmd = NULL;
  PetscPartitioner part = NULL;
  const char      *name = NULL, *ptype = NULL;

  PetscFunctionBeginUser;
  PetscCall(DMPlexGetPartitioner(*dm, &part));
  if (typeOverride) {
    PetscCall(PetscPartitionerSetType(part, typeOverride));
  } else {
    /* Default the final distribution to ParMETIS, but let
     * -petscpartitioner_type (e.g. multistage) override it.  The DM produced by a
     * previous DMPlexDistribute inherits that distribution's partitioner type,
     * so without this reset a two-stage run would distribute with "simple" twice. */
    PetscCall(PetscPartitionerSetType(part, PETSCPARTITIONERPARMETIS));
    PetscCall(PetscPartitionerSetFromOptions(part));
  }
  PetscCall(PetscObjectGetType((PetscObject)part, &ptype));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)*dm), "  distribute: partitioner=%s overlap=%" PetscInt_FMT "\n", ptype ? ptype : "?", overlap));
  PetscCall(PetscObjectGetName((PetscObject)*dm, &name));
  PetscCall(DMPlexDistribute(*dm, overlap, NULL, &dmd));
  if (dmd) {
    if (name && name[0]) PetscCall(PetscObjectSetName((PetscObject)dmd, name));
    PetscCall(DMDestroy(dm));
    *dm = dmd;
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode CreateMesh(MPI_Comm comm, AppCtx *user, DM *dm)
{
  char      ovl[16];
  PetscBool coarseParmetis = PETSC_FALSE, wrap = PETSC_FALSE, haveCoarseFile = PETSC_FALSE;
  PetscInt  initOvl;
  PetscLogDouble start, fineReady, coarseReady, overlapReady, constructionStart = 0.0;

  PetscFunctionBeginUser;
  PetscCall(PetscStrcmp(user->meshCoarseRepart, "parmetis", &coarseParmetis));
  PetscCall(PetscStrcmp(user->meshCoarseRepart, "wrap", &wrap));
  haveCoarseFile = (PetscBool)(user->meshCoarseFile[0] != '\0');
  initOvl        = (wrap || user->benchPhase != BENCH_OFF) ? 0 : user->meshFineOverlap;
  PetscCall(PetscSNPrintf(ovl, sizeof(ovl), "%" PetscInt_FMT, initOvl));
  PetscCall(PetscOptionsClearValue(NULL, "-dm_distribute_overlap"));
  PetscCall(PetscOptionsSetValue(NULL, "-dm_distribute_overlap", ovl));
  PetscCall(PetscPrintf(comm, "CreateMesh: fine overlap %" PetscInt_FMT " coarse overlap %" PetscInt_FMT " coarse_repart %s repart_both %s skip_bc %s interp_probe %s coarse_file %s\n", user->meshFineOverlap, user->meshCoarseOverlap, user->meshCoarseRepart, user->meshRepartBoth ? "yes" : "no", user->meshCoarseSkipBc ? "yes" : "no", user->meshInterpProbe ? "yes" : "no", haveCoarseFile ? user->meshCoarseFile : "(none)"));
  if (user->meshCoarsenSerialFirst) {
    PetscCall(PetscOptionsSetValue(NULL, "-dm_distribute", "0"));
    PetscCall(PetscOptionsSetValue(NULL, "-petscpartitioner_type", "simple"));
  }
  PetscCall(PetscTime(&start));
  if (user->meshCacheRead[0]) {
    PetscCall(LoadMeshCache(comm, user->meshCacheRead, dm));
    {
      PetscInt  cachedRanks = 0, commSize = 0;
      PetscBool cacheRanksSet = PETSC_FALSE;

      PetscCallMPI(MPI_Comm_size(comm, &commSize));
      PetscCall(PetscOptionsGetInt(NULL, NULL, "-mesh_cache_read_ranks", &cachedRanks, &cacheRanksSet));
      if (cacheRanksSet && cachedRanks > 0 && cachedRanks < commSize) {
        PetscInt ovlp = 0;

        PetscCall(PetscOptionsGetInt(NULL, NULL, "-dm_distribute_overlap", &ovlp, NULL));
        PetscCall(PetscPrintf(comm, "  redistribute cache: %" PetscInt_FMT " -> %" PetscInt_FMT " ranks with ParMETIS\n", cachedRanks, commSize));
        PetscCall(DistributeMeshExplicit(dm, ovlp, PETSCPARTITIONERPARMETIS));
      }
    }
  } else {
  PetscCall(DMCreate(comm, dm));
  PetscCall(DMSetType(*dm, DMPLEX));
  if (user->meshCoarsenSerialFirst) PetscCall(DMPlexDistributeSetDefault(*dm, PETSC_FALSE));
  if (user->meshfile[0]) PetscCall(PetscOptionsSetValue(NULL, "-dm_plex_filename", user->meshfile));
  {
    PetscBool       twoStage = PETSC_FALSE;
    PetscPartitioner part = NULL;
    char            finalType[64] = "";

    PetscCall(PetscOptionsGetBool(NULL, NULL, "-mesh_two_stage", &twoStage, NULL));
    PetscCall(PetscOptionsGetString(NULL, NULL, "-mesh_final_partitioner", finalType, sizeof(finalType), NULL));
    if (twoStage) PetscCall(PetscOptionsSetValue(NULL, "-petscpartitioner_type", "simple"));
    /* Apply the partitioner options to the DM partitioner *before* the mesh is
     * loaded.  Since PETSc 3.15 DMPlexDistribute() no longer calls
     * PetscPartitionerSetFromOptions(), so without this -petscpartitioner_type
     * (e.g. multistage) never reaches the partitioner actually used. */
    PetscCall(DMPlexGetPartitioner(*dm, &part));
    if (part) PetscCall(PetscPartitionerSetFromOptions(part));
    PetscCall(DMSetFromOptions(*dm));
    if (twoStage) {
      PetscInt distributeOverlap = 0;

      PetscCall(PetscOptionsGetInt(NULL, NULL, "-dm_distribute_overlap", &distributeOverlap, NULL));
      PetscCall(DistributeMeshExplicit(dm, distributeOverlap, finalType[0] ? finalType : PETSCPARTITIONERPARMETIS));
    }
  }
  PetscCall(DMSetUp(*dm));
  PetscCall(DMGetCoordinatesLocalSetUp(*dm));
  }
  if (user->meshCacheWrite[0]) PetscCall(WriteMeshCache(*dm, user->meshCacheWrite));
  PetscCall(PetscTime(&fineReady));
  if (user->benchPhase != BENCH_OFF) {
    PetscCall(BenchmarkConstructionStage(comm, "fine_load_build_partition_combined", "petsc_options_load_build_partition", start));
    PetscCall(PetscTime(&constructionStart));
  }
  if (user->parmmgCoarsenLevels && !haveCoarseFile) PetscCall(CoarsenMeshParMMG(*dm, user->parmmgCoarsenLevels, user->work6Coarsening));
  if (haveCoarseFile) PetscCall(LoadCoarseMeshFile(comm, user->meshCoarseFile, *dm));
  PetscCall(PetscTime(&coarseReady));
  if (user->benchPhase != BENCH_OFF) {
    PetscCall(BenchmarkConstructionStage(comm, "coarse_generate_load_combined", "optional_generate_or_load", constructionStart));
    PetscCall(PetscTime(&constructionStart));
  }
  if (wrap) {
    PetscCall(HierarchyEnsureCoarseLevels(*dm));
    if (user->meshCoarsenSerialFirst) PetscCall(RepartLevelsParmetis(dm, 0, 1, 0));
    PetscCall(WrapDistributeCoarse(dm));
    PetscCall(DistributeHierarchyOverlap(dm, user));
  } else if (user->meshCoarsenSerialFirst || user->meshRepartBoth) {
    PetscCall(RepartLevelsParmetis(dm, 0, 8, 0));
    PetscCall(DistributeHierarchyOverlap(dm, user));
  } else if (coarseParmetis) {
    PetscCall(RepartLevelsParmetis(dm, 1, 8, 0));
    PetscCall(DistributeHierarchyOverlap(dm, user));
  } else if (user->parmmgCoarsenLevels || user->benchPhase != BENCH_OFF) PetscCall(DistributeHierarchyOverlap(dm, user));
  PetscCall(PetscTime(&overlapReady));
  if (user->benchPhase != BENCH_OFF) {
    PetscCall(PetscPrintf(comm, "BENCH mesh_time fine_load_partition_s=%.9f coarse_generate_load_s=%.9f overlap_wrap_s=%.9f\n", (double)(fineReady - start), (double)(coarseReady - fineReady), (double)(overlapReady - coarseReady)));
    PetscCall(BenchmarkConstructionStage(comm, "hierarchy_partition_overlap_combined", "partition_wrap_overlap_nested", constructionStart));
    PetscCall(PetscTime(&constructionStart));
  }
  PetscCall(PrintMeshHierarchy(*dm));
  {
    DM cdm;

    for (cdm = *dm; cdm; ) {
      PetscCall(DMPlexMarkOwnedCellsForVTK(cdm));
      PetscCall(DMGetCoarseDM(cdm, &cdm));
    }
  }
  PetscCall(PetscPrintf(comm, "Overlap/ghost/locate diagnostics:\n"));
  {
    DM cdm;
    PetscInt level;

    for (level = 0, cdm = *dm; cdm; ++level) {
      PetscCall(ReportGhostHalo(cdm, level));
      PetscCall(DMGetCoarseDM(cdm, &cdm));
    }
  }
  {
    DM coarse = NULL;

    PetscCall(DMGetCoarseDM(*dm, &coarse));
    if (user->benchPhase == BENCH_OFF) PetscCall(ReportLocateFineOnCoarse(*dm, coarse));
  }
  if (user->meshHierarchyVtkDir[0]) {
    PetscCall(WriteMeshHierarchyVTK(*dm, user->meshHierarchyVtkDir));
    PetscCall(WriteOverlapMarkVTK(*dm, user->meshHierarchyVtkDir));
    PetscCall(WriteFaceSetVTK(*dm, user->meshHierarchyVtkDir, user->bc));
  }
  PetscCall(PrintFaceSetHierarchy(*dm, user->bc));
  PetscCall(DMViewFromOptions(*dm, NULL, "-dm_view"));
  if (!user->meshCoarsenOnly && !user->meshInterpProbe) PetscCall(BcDataVerifyMeshCoords(comm, *dm, user->bc));
  if (user->benchPhase != BENCH_OFF) PetscCall(BenchmarkConstructionStage(comm, "mesh_diagnostics_bc_verify_combined", "quality_labels_views_bc_verify", constructionStart));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode SetupBoundaries(DM dm, AppCtx *user)
{
  PetscDS       ds;
  PetscWeakForm wf;
  DMLabel       label;
  PetscInt      bd, i;
  PetscScalar   constants[5];
  BcData       *bc = user->bc;

  PetscFunctionBeginUser;
  PetscCall(DMGetDS(dm, &ds));
  PetscCall(DMGetLabel(dm, "Face Sets", &label));
  PetscCheck(label, PetscObjectComm((PetscObject)dm), PETSC_ERR_ARG_WRONG, "Mesh has no Face Sets label");

  // Estimate characteristic cell size for stabilization
  PetscCall(MeshEstimateHCell(dm, &user->hCell));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "Characteristic cell size h = %g\n", (double)user->hCell));

  // Pack constants: [0] = nu, [1] = hCell, [2] = dt
  constants[0] = user->nu;
  constants[1] = user->hCell;
  constants[2] = user->dt;
  constants[3] = user->ddconfMms ? 1.0 : 0.0;
  constants[4] = user->ddconfMmsPressureDrop;
  PetscCall(PetscDSSetConstants(ds, user->ddconfMms ? 5 : 3, constants));

  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "Face Sets: num_inlets=%" PetscInt_FMT " num_walls=%" PetscInt_FMT " num_outlets=%" PetscInt_FMT "\n", bc->numInlets, bc->numWalls, bc->numOutlets));
  for (i = 0; i < bc->numInlets; ++i) {
    char bname[64];
    PetscCall(PetscSNPrintf(bname, sizeof(bname), "inlet%" PetscInt_FMT, bc->inletNumbers[i]));
    PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "  %s Face Set %" PetscInt_FMT "\n", bname, bc->inletIds[i]));
    PetscCall(DMAddBoundary(dm, DM_BC_ESSENTIAL, bname, label, 1, &bc->inletIds[i], 0, 0, NULL, user->ddconfMms ? (PetscVoidFn *)DdconfExactVelocity : (PetscVoidFn *)inlet_velocity, NULL, &bc->inletCtx[i], NULL));
  }
  PetscCall(DMAddBoundary(dm, DM_BC_ESSENTIAL, "wall", label, bc->numWalls, bc->wallIds, 0, 0, NULL, (PetscVoidFn *)zero_velocity, NULL, NULL, NULL));

  if (user->outletBc == OUTLET_BC_DIRICHLET) {
    PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "Outlet BC: Dirichlet on pressure field\n"));
    PetscCall(DMAddBoundary(dm, DM_BC_ESSENTIAL, "outlet_pressure", label, bc->numOutlets, bc->outletIds, 1, 0, NULL, (PetscVoidFn *)outlet_pressure, NULL, bc, NULL));
  } else {
    if (WkEnabled(user)) PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "Outlet BC: Windkessel %s (P from 0D; traction -P n)\n", WkTypeName(user->outletBc)));
    else PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "Outlet pressure BC: traction (-p n) on velocity field\n"));
    PetscCall(DMAddBoundary(dm, DM_BC_NATURAL, "outlet", label, bc->numOutlets, bc->outletIds, 0, 0, NULL, NULL, NULL, user, &bd));
    PetscCall(PetscDSGetBoundary(ds, bd, &wf, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL));
    for (i = 0; i < bc->numOutlets; ++i) PetscCall(PetscWeakFormSetIndexBdResidual(wf, label, bc->outletIds[i], 0, 0, 0, f0_outlet_traction, 0, NULL));
  }
  PetscCall(WkSetup(dm, user));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode SetupProblem(DM dm, AppCtx *user)
{
  PetscDS      ds;
  PetscWeakForm wf;

  PetscFunctionBeginUser;
  PetscCall(DMGetDS(dm, &ds));
  PetscCall(PetscDSGetWeakForm(ds, &wf));
  if (user->physics == PHYS_STEADY_NS) {
    PetscCall(PetscDSSetResidual(ds, 0, f0_steady_ns_u, f1_ns_u));
    PetscCall(PetscDSSetJacobian(ds, 0, 0, g0_steady_ns_uu, g1_ns_uu, NULL, g3_uu));
  } else {
    PetscCall(PetscDSSetResidual(ds, 0, f0_ns_u, f1_ns_u));
    PetscCall(PetscDSSetJacobian(ds, 0, 0, g0_ns_uu, g1_ns_uu, NULL, g3_uu));
  }
  PetscCall(PetscDSSetResidual(ds, 1, f0_p, NULL));
  PetscCall(PetscDSSetJacobian(ds, 0, 1, NULL, NULL, g2_up, NULL));
  PetscCall(PetscDSSetJacobian(ds, 1, 0, NULL, g1_pu, NULL, NULL));

  if (user->stabilization) {
    PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "P1-P1 stabilization enabled (SUPG/PSPG/Grad-div), Jacobian g2/g3 consistent with residual, tau %s\n", user->stabFreezeTau ? "frozen" : "unfrozen"));
    PetscCall(PetscWeakFormAddResidual(wf, NULL, 0, 0, 0, NULL, f1_stab_momentum_u));
    PetscCall(PetscWeakFormAddResidual(wf, NULL, 0, 1, 0, NULL, f1_stab_continuity_p));
    PetscCall(PetscWeakFormAddResidual(wf, NULL, 0, 0, 0, NULL, f1_stab_graddiv_u));
    PetscCall(PetscWeakFormAddJacobian(wf, NULL, 0, 0, 0, 0, NULL, NULL, g2_stab_uu, g3_stab_uu));
    PetscCall(PetscWeakFormAddJacobian(wf, NULL, 0, 0, 1, 0, NULL, NULL, NULL, g3_stab_up));
    PetscCall(PetscWeakFormAddJacobian(wf, NULL, 0, 1, 0, 0, NULL, NULL, g2_stab_pu, g3_stab_pu));
    PetscCall(PetscWeakFormAddJacobian(wf, NULL, 0, 1, 1, 0, NULL, NULL, NULL, g3_stab_pp));
  }

  if (user->stabilization) PetscCall(StabPrecomputeMetrics(dm));

  PetscCall(SetupBoundaries(dm, user));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode CoarseCopyDiscNoBoundary(DM fine, DM coarse)
{
  PetscDS  dsF, dsC;
  PetscInt Nf, f, d, cdim, nbd = -1;
  PetscBool isCohesive;
  void    *ctx;

  PetscFunctionBegin;
  PetscCall(DMCopyFields(fine, PETSC_DETERMINE, PETSC_DETERMINE, coarse));
  PetscCall(DMCreateDS(coarse));
  PetscCall(DMGetDS(fine, &dsF));
  PetscCall(DMGetDS(coarse, &dsC));
  PetscCall(PetscDSCopyConstants(dsF, dsC));
  PetscCall(PetscDSCopyExactSolutions(dsF, dsC));
  PetscCall(PetscDSCopyBounds(dsF, dsC));
  PetscCall(PetscDSCopyEquations(dsF, dsC));
  PetscCall(PetscDSGetNumFields(dsF, &Nf));
  for (f = 0; f < Nf; ++f) {
    PetscCall(PetscDSGetContext(dsF, f, &ctx));
    PetscCall(PetscDSSetContext(dsC, f, ctx));
    PetscCall(PetscDSGetCohesive(dsF, f, &isCohesive));
    PetscCall(PetscDSSetCohesive(dsC, f, isCohesive));
    PetscCall(PetscDSGetJetDegree(dsF, f, &d));
    PetscCall(PetscDSSetJetDegree(dsC, f, d));
  }
  if (Nf) {
    PetscCall(PetscDSGetCoordinateDimension(dsF, &cdim));
    PetscCall(PetscDSSetCoordinateDimension(dsC, cdim));
  }
  PetscCall(PetscDSGetNumBoundary(dsC, &nbd));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)coarse), "coarse_skip_bc: copied fields/equations only (coarse DS boundaries %" PetscInt_FMT "); wall/inlet stay unconstrained in P and RAP\n", nbd));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode SetupDiscretization(DM dm, AppCtx *user)
{
  MPI_Comm  comm;
  DM        cdm = dm;
  PetscFE    fe[2];
  PetscSpace velocitySpace, pressureSpace;
  PetscBool  simplex, interpolate;
  PetscInt   dim, velocityDegree, pressureDegree;
  const char *sampling[] = {"auto", "node", "idw2"};

  PetscFunctionBeginUser;
  user->dm = dm;
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  PetscCall(DMGetDimension(dm, &dim));
  PetscCall(MeshIsSimplexCollective(dm, &simplex));
  PetscCall(PetscFECreateDefault(comm, dim, dim, simplex, "vel_", PETSC_DEFAULT, &fe[0]));
  PetscCall(PetscObjectSetName((PetscObject)fe[0], "velocity"));
  PetscCall(PetscFEGetBasisSpace(fe[0], &velocitySpace));
  PetscCall(PetscSpaceGetDegree(velocitySpace, &velocityDegree, NULL));
  PetscCall(PetscFECreateDefault(comm, dim, 1, simplex, "pres_", PETSC_DEFAULT, &fe[1]));
  PetscCall(PetscFEGetBasisSpace(fe[1], &pressureSpace));
  PetscCall(PetscSpaceGetDegree(pressureSpace, &pressureDegree, NULL));
  if (user->ddconfMms) {
    PetscReal lo[3], hi[3];
    PetscCheck(dim == 3 && user->physics == PHYS_STEADY_NS && user->outletBc == OUTLET_BC_TRACTION && !user->stabilization && velocityDegree == 2 && pressureDegree == 1,
               comm, PETSC_ERR_ARG_INCOMP, "-ddconf_mms requires 3D steady_ns, traction outlet, P2-P1 and -stabilization false");
    PetscCheck(!PetscIsInfOrNanReal(user->ddconfMmsPressureDrop),comm,PETSC_ERR_ARG_OUTOFRANGE,"MMS pressure drop must be finite");
    PetscCall(DMGetBoundingBox(dm, lo, hi));
    for (PetscInt d = 0; d < 3; ++d) PetscCheck(PetscAbsReal(lo[d]) < 1.e-12 && PetscAbsReal(hi[d] - 1.0) < 1.e-12, comm, PETSC_ERR_ARG_INCOMP, "DDCONF MMS requires the unit cube");
  }
  interpolate = (PetscBool)(user->bc->fieldSampling == BC_FIELD_SAMPLING_IDW2);
  user->bc->interpolateVelocity = (PetscBool)(interpolate || (user->bc->fieldSampling == BC_FIELD_SAMPLING_AUTO && velocityDegree > 1));
  user->bc->interpolatePressure = (PetscBool)(interpolate || (user->bc->fieldSampling == BC_FIELD_SAMPLING_AUTO && pressureDegree > 1));
  if (user->ddconfMms) PetscCall(PetscPrintf(comm,"Boundary field sampling: manufactured analytic inlet, zero natural outlet traction\n"));
  else {
    if (user->bc->interpolateVelocity && velocityDegree == 2) PetscCall(PetscPrintf(comm, "P2 inlet sampling: inverse-distance interpolation of Exodus nodal velocities\n"));
    PetscCall(PetscPrintf(comm, "Boundary field sampling: policy=%s velocity=%s pressure=%s\n", sampling[user->bc->fieldSampling], user->bc->interpolateVelocity ? "idw2" : "node", user->bc->interpolatePressure ? "idw2" : "node"));
  }
  PetscCall(PetscFECopyQuadrature(fe[0], fe[1]));
  PetscCall(PetscObjectSetName((PetscObject)fe[1], "pressure"));
  PetscCall(DMSetField(dm, 0, NULL, (PetscObject)fe[0]));
  PetscCall(DMSetField(dm, 1, NULL, (PetscObject)fe[1]));
  PetscCall(DMCreateDS(dm));
  PetscCall(SetupProblem(dm, user));
  for (cdm = dm;;) {
    DM ccdm;

    PetscCall(DMGetCoarseDM(cdm, &ccdm));
    if (!ccdm) break;
    if (user->meshCoarseSkipBc) PetscCall(CoarseCopyDiscNoBoundary(cdm, ccdm));
    else PetscCall(DMCopyDisc(cdm, ccdm));
    PetscCall(DMSetApplicationContext(ccdm, user));
    if (user->stabilization) PetscCall(StabPrecomputeMetrics(ccdm));
    cdm = ccdm;
  }
  /* Closure indexes are required by non-nested interpolators on every level. */
  for (cdm = dm; cdm;) {
    PetscCall(DMPlexCreateClosureIndex(cdm, NULL));
    PetscCall(DMGetCoarseDM(cdm, &cdm));
  }
  /* ParMMG levels are not nested, so Plex FEM injection (matching duals) is
     ill-defined. PCMG will restrict with I^T instead. */
  for (cdm = dm; cdm;) {
    cdm->ops->createinjection = NULL;
    PetscCall(DMGetCoarseDM(cdm, &cdm));
  }
  /* Every supported outlet fixes an absolute pressure: prescribed pressure,
     prescribed traction, or Windkessel pressure relative to fixed Pv/Pd0.
     A constant pressure may annihilate J_pp, but not the coupled Jacobian or
     its Schur complement. A field "nullspace" hint propagates through PETSc
     DMCreateSubDM/PCFIELDSPLIT onto the Schur matrix, so do not attach that
     incorrect exact-nullspace hint, including on copied coarse levels. */
  PetscCall(PetscFEDestroy(&fe[0]));
  PetscCall(PetscFEDestroy(&fe[1]));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode DestroyFieldIS(PetscInt nf, char **fieldNames, IS *fieldIS)
{
  PetscInt i;

  PetscFunctionBeginUser;
  if (fieldNames) {
    for (i = 0; i < nf; ++i) PetscCall(PetscFree(fieldNames[i]));
    PetscCall(PetscFree(fieldNames));
  }
  if (fieldIS) {
    for (i = 0; i < nf; ++i) PetscCall(ISDestroy(&fieldIS[i]));
    PetscCall(PetscFree(fieldIS));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode InspectPressureBlock(SNES snes, DM dm)
{
  Mat        J, Jpp, Juu, Jup, Jpu;
  IS        *fieldIS;
  char     **fieldNames;
  MatInfo    info;
  PetscReal  fnorm;
  PetscInt   nf, m, n, mJ, nJ;

  PetscFunctionBeginUser;
  PetscCall(SNESGetJacobian(snes, &J, NULL, NULL, NULL));
  PetscCall(MatGetSize(J, &mJ, &nJ));
  PetscCall(DMCreateFieldIS(dm, &nf, &fieldNames, &fieldIS));
  PetscCheck(nf >= 2, PetscObjectComm((PetscObject)dm), PETSC_ERR_ARG_WRONGSTATE, "Expected at least 2 fields (u,p), got %" PetscInt_FMT, nf);

  // Print global matrix dimensions and field DOF counts
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "\nJacobian matrix structure:\n"));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "  Full matrix J: %" PetscInt_FMT " x %" PetscInt_FMT "\n", mJ, nJ));
  {
    PetscInt i, size;

    for (i = 0; i < nf; ++i) {
      PetscCall(ISGetSize(fieldIS[i], &size));
      PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "  Field %s: %" PetscInt_FMT " DOFs\n", fieldNames[i], size));
    }
  }

  // Extract and inspect the four blocks
  PetscCall(MatCreateSubMatrix(J, fieldIS[0], fieldIS[0], MAT_INITIAL_MATRIX, &Juu));
  PetscCall(MatCreateSubMatrix(J, fieldIS[0], fieldIS[1], MAT_INITIAL_MATRIX, &Jup));
  PetscCall(MatCreateSubMatrix(J, fieldIS[1], fieldIS[0], MAT_INITIAL_MATRIX, &Jpu));
  PetscCall(MatCreateSubMatrix(J, fieldIS[1], fieldIS[1], MAT_INITIAL_MATRIX, &Jpp));

  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "\nBlock norms:\n"));

  PetscCall(MatGetSize(Juu, &m, &n));
  PetscCall(MatGetInfo(Juu, MAT_GLOBAL_SUM, &info));
  PetscCall(MatNorm(Juu, NORM_FROBENIUS, &fnorm));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "  J_uu (vel-vel):   %" PetscInt_FMT " x %" PetscInt_FMT ", nnz=%.0f, ||J_uu||_F = %.6e\n", m, n, (double)info.nz_used, (double)fnorm));

  PetscCall(MatGetSize(Jup, &m, &n));
  PetscCall(MatGetInfo(Jup, MAT_GLOBAL_SUM, &info));
  PetscCall(MatNorm(Jup, NORM_FROBENIUS, &fnorm));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "  J_up (vel-pres):  %" PetscInt_FMT " x %" PetscInt_FMT ", nnz=%.0f, ||J_up||_F = %.6e\n", m, n, (double)info.nz_used, (double)fnorm));

  PetscCall(MatGetSize(Jpu, &m, &n));
  PetscCall(MatGetInfo(Jpu, MAT_GLOBAL_SUM, &info));
  PetscCall(MatNorm(Jpu, NORM_FROBENIUS, &fnorm));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "  J_pu (pres-vel):  %" PetscInt_FMT " x %" PetscInt_FMT ", nnz=%.0f, ||J_pu||_F = %.6e\n", m, n, (double)info.nz_used, (double)fnorm));

  PetscCall(MatGetSize(Jpp, &m, &n));
  PetscCall(MatGetInfo(Jpp, MAT_GLOBAL_SUM, &info));
  PetscCall(MatNorm(Jpp, NORM_FROBENIUS, &fnorm));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "  J_pp (pres-pres): %" PetscInt_FMT " x %" PetscInt_FMT ", nnz=%.0f, ||J_pp||_F = %.6e\n", m, n, (double)info.nz_used, (double)fnorm));

  PetscCall(PetscObjectSetName((PetscObject)Jpp, "Jpp"));
  PetscCall(MatViewFromOptions(Jpp, NULL, "-jpp_mat_view"));

  PetscCall(MatDestroy(&Juu));
  PetscCall(MatDestroy(&Jup));
  PetscCall(MatDestroy(&Jpu));
  PetscCall(MatDestroy(&Jpp));
  PetscCall(DestroyFieldIS(nf, fieldNames, fieldIS));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Optional field-order [u|p], optional graph reordering (rcm/metisnd/nd/...), then export. */
static PetscErrorCode ExportFieldOrderedJacobian(SNES snes, DM dm)
{
  Mat              J, Jbase = NULL, Jout = NULL;
  IS              *fieldIS, perm = NULL, rperm = NULL, cperm = NULL;
  char           **fieldNames;
  PetscViewer      viewer;
  const PetscInt  *idx;
  PetscInt         nf, nu, np, i, n, mJ, nJ;
  PetscBool        exportMat = PETSC_FALSE, exportPerm = PETSC_FALSE, hasGraph = PETSC_FALSE;
  PetscBool        fieldReorder = PETSC_TRUE, ownsJbase = PETSC_FALSE, ownsJout = PETSC_FALSE;
  char             permFile[PETSC_MAX_PATH_LEN] = "";
  char             graphOrd[PETSC_MAX_PATH_LEN] = "";

  PetscFunctionBeginUser;
  PetscCall(PetscOptionsHasName(NULL, NULL, "-jac_ordered_mat_view", &exportMat));
  PetscCall(PetscOptionsGetString(NULL, NULL, "-jac_perm_ascii", permFile, sizeof(permFile), &exportPerm));
  PetscCall(PetscOptionsGetString(NULL, NULL, "-jac_graph_ordering", graphOrd, sizeof(graphOrd), &hasGraph));
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-jac_field_reorder", &fieldReorder, NULL));
  if (!exportMat && !exportPerm) PetscFunctionReturn(PETSC_SUCCESS);

  PetscCall(SNESGetJacobian(snes, &J, NULL, NULL, NULL));
  PetscCall(MatGetSize(J, &mJ, &nJ));
  PetscCall(DMCreateFieldIS(dm, &nf, &fieldNames, &fieldIS));
  PetscCheck(nf >= 2, PetscObjectComm((PetscObject)dm), PETSC_ERR_ARG_WRONGSTATE, "Expected at least 2 fields (u,p), got %" PetscInt_FMT, nf);
  PetscCall(ISGetLocalSize(fieldIS[0], &nu));
  PetscCall(ISGetLocalSize(fieldIS[1], &np));

  if (fieldReorder) {
    PetscCall(ISConcatenate(PetscObjectComm((PetscObject)dm), 2, fieldIS, &perm));
    PetscCall(MatPermute(J, perm, perm, &Jbase));
    ownsJbase = PETSC_TRUE;
    PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm),
                          "Field-ordered Jacobian: nu=%" PetscInt_FMT " np=%" PetscInt_FMT " (split at %" PetscInt_FMT ")\n",
                          nu, np, nu));
  } else {
    Jbase = J;
    PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm),
                          "Natural Jacobian (no u-p field reorder): %" PetscInt_FMT " x %" PetscInt_FMT ", point-major DOFs\n",
                          mJ, nJ));
  }

  Jout = Jbase;
  if (hasGraph) {
    PetscReal bw = 0.0;
    PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "Graph ordering: %s\n", graphOrd));
    PetscCall(MatGetOrdering(Jbase, graphOrd, &rperm, &cperm));
    PetscCall(MatPermute(Jbase, rperm, cperm, &Jout));
    ownsJout = PETSC_TRUE;
    PetscCall(MatGetSize(Jout, &n, NULL));
    for (i = 0; i < n; ++i) {
      PetscInt           ncols, j;
      const PetscInt    *cols;
      const PetscScalar *vals;
      PetscCall(MatGetRow(Jout, i, &ncols, &cols, &vals));
      for (j = 0; j < ncols; ++j) bw = PetscMax(bw, PetscAbsReal((PetscReal)(cols[j] - i)));
      PetscCall(MatRestoreRow(Jout, i, &ncols, &cols, &vals));
    }
    PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "  approximate bandwidth max|i-j| = %g\n", (double)bw));
    PetscCall(ISDestroy(&rperm));
    PetscCall(ISDestroy(&cperm));
  }

  if (exportMat) {
    PetscCall(PetscObjectSetName((PetscObject)Jout, fieldReorder ? "Jacobian_ordered" : "Jacobian_natural"));
    PetscCall(MatViewFromOptions(Jout, NULL, "-jac_ordered_mat_view"));
  }
  if (exportPerm) {
    PetscCheck(fieldReorder, PetscObjectComm((PetscObject)dm), PETSC_ERR_ARG_WRONG, "-jac_perm_ascii requires -jac_field_reorder");
    PetscCall(PetscViewerASCIIOpen(PETSC_COMM_SELF, permFile, &viewer));
    PetscCall(PetscViewerASCIIPrintf(viewer, "%" PetscInt_FMT " %" PetscInt_FMT "\n", nu, np));
    PetscCall(ISGetIndices(fieldIS[0], &idx));
    for (i = 0; i < nu; ++i) PetscCall(PetscViewerASCIIPrintf(viewer, "%" PetscInt_FMT "%c", idx[i], (i + 1 < nu) ? ' ' : '\n'));
    PetscCall(ISRestoreIndices(fieldIS[0], &idx));
    PetscCall(ISGetIndices(fieldIS[1], &idx));
    for (i = 0; i < np; ++i) PetscCall(PetscViewerASCIIPrintf(viewer, "%" PetscInt_FMT "%c", idx[i], (i + 1 < np) ? ' ' : '\n'));
    PetscCall(ISRestoreIndices(fieldIS[1], &idx));
    PetscCall(PetscViewerDestroy(&viewer));
    PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "Wrote field permutation to %s\n", permFile));
  }
  if (ownsJout) PetscCall(MatDestroy(&Jout));
  if (ownsJbase) PetscCall(MatDestroy(&Jbase));
  if (perm) PetscCall(ISDestroy(&perm));
  PetscCall(DestroyFieldIS(nf, fieldNames, fieldIS));
  PetscFunctionReturn(PETSC_SUCCESS);
}

struct DdconfFlux { const PetscScalar *u; PetscReal flux; };

/* DMComputeL2FieldDiff_Plex in the pinned PETSc integrates all local cells,
   including overlap. Integrate only point-SF owners so MPI rank count cannot
   change the physical error norm. The fixture is affine TET4 with P2-P1. */
static PetscErrorCode DdconfOwnedL2(DM dm, Vec u, AppCtx *user, PetscReal errors[2])
{
  PetscDS ds;
  PetscFE fe[2];
  PetscTabulation tab[2];
  PetscQuadrature quadrature;
  const PetscReal *weights;
  PetscInt components[2], basis[2], offset[2], dim, qcomp, count, cStart, cEnd, pStart, pEnd, *leaf;
  PetscInt localCells = 0, globalCells;
  PetscReal localError[2] = {0,0}, globalError[2];
  Vec local;
  PetscFunctionBegin;
  PetscCall(DMGetDimension(dm,&dim));
  PetscCall(DMGetDS(dm,&ds));
  for (PetscInt f=0; f<2; ++f) {
    PetscCall(PetscDSGetDiscretization(ds,f,(PetscObject *)&fe[f]));
    PetscCall(PetscFEGetNumComponents(fe[f],&components[f]));
    PetscCall(PetscFEGetDimension(fe[f],&basis[f]));
    PetscCall(PetscDSGetFieldOffset(ds,f,&offset[f]));
    PetscCall(PetscFEGetCellTabulation(fe[f],0,&tab[f]));
  }
  PetscCall(PetscFEGetQuadrature(fe[0],&quadrature));
  PetscCall(PetscQuadratureGetData(quadrature,NULL,&qcomp,&count,NULL,&weights));
  PetscCheck(qcomp == 1,PetscObjectComm((PetscObject)dm),PETSC_ERR_SUP,"DDCONF owned L2 requires scalar quadrature weights");
  std::vector<PetscReal> coords(dim*count), jac(dim*dim*count), inverse(dim*dim*count), determinant(count);
  PetscCall(MeshGetLeafMask(dm,&leaf,&pStart,&pEnd));
  PetscCall(DMPlexGetHeightStratum(dm,0,&cStart,&cEnd));
  PetscCall(DMGetLocalVector(dm,&local));
  PetscCall(VecZeroEntries(local));
  PetscCall(DMGlobalToLocalBegin(dm,u,INSERT_VALUES,local));
  PetscCall(DMGlobalToLocalEnd(dm,u,INSERT_VALUES,local));
  PetscCall(DMPlexInsertBoundaryValues(dm,PETSC_TRUE,local,0.0,NULL,NULL,NULL));
  for (PetscInt cell=cStart; cell<cEnd; ++cell) {
    PetscScalar *values = NULL;
    if (cell >= pStart && cell < pEnd && leaf[cell-pStart]) continue;
    ++localCells;
    PetscCall(DMPlexComputeCellGeometryFEM(dm,cell,quadrature,coords.data(),jac.data(),inverse.data(),determinant.data()));
    PetscCall(DMPlexVecGetClosure(dm,NULL,local,cell,NULL,&values));
    for (PetscInt q=0;q<count;++q) {
      PetscScalar exact[2][3] = {{0,0,0},{0,0,0}};
      PetscCall(DdconfExactVelocity(dim,0.0,&coords[q*dim],components[0],exact[0],NULL));
      PetscCall(DdconfExactPressure(dim,0.0,&coords[q*dim],components[1],exact[1],&user->ddconfMmsPressureDrop));
      PetscCheck(determinant[q] > 0,PETSC_COMM_SELF,PETSC_ERR_ARG_OUTOFRANGE,"Invalid MMS cell determinant");
      for (PetscInt f=0;f<2;++f) for (PetscInt component=0;component<components[f];++component) {
        PetscScalar value = 0;
        for (PetscInt b=0;b<basis[f];++b) value += values[offset[f]+b]*tab[f]->T[0][(q*basis[f]+b)*components[f]+component];
        localError[f] += PetscSqr(PetscAbsScalar(value-exact[f][component]))*weights[q]*determinant[q];
      }
    }
    PetscCall(DMPlexVecRestoreClosure(dm,NULL,local,cell,NULL,&values));
  }
  PetscCall(PetscFree(leaf));
  PetscCall(DMRestoreLocalVector(dm,&local));
  PetscCallMPI(MPIU_Allreduce(localError,globalError,2,MPIU_REAL,MPI_SUM,PetscObjectComm((PetscObject)dm)));
  PetscCallMPI(MPIU_Allreduce(&localCells,&globalCells,1,MPIU_INT,MPI_SUM,PetscObjectComm((PetscObject)dm)));
  for (PetscInt f=0;f<2;++f) errors[f] = PetscSqrtReal(globalError[f]);
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm),"DDCONF_OWNED_L2 cells=%" PetscInt_FMT " velocity_l2=%.17g pressure_l2=%.17g\n",globalCells,(double)errors[0],(double)errors[1]));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode DdconfDofCoordinate(PetscInt, PetscReal, const PetscReal x[], PetscInt Nc, PetscScalar values[], void *ctx)
{
  const PetscInt axis = *static_cast<PetscInt *>(ctx);
  PetscFunctionBegin;
  for (PetscInt c=0;c<Nc;++c) values[c] = axis < 3 ? x[axis] : Nc == 1 ? 3 : c;
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Export each free DOF's value, coordinates and component tag (0..2 velocity,
   3 pressure). These records can be matched across different MPI numbering. */
static PetscErrorCode DdconfMmsExport(DM dm, Vec u)
{
  char prefix[PETSC_MAX_PATH_LEN] = "", path[PETSC_MAX_PATH_LEN];
  PetscViewer viewer;
  Vec coordinate;
  PetscErrorCode (*functions[2])(PetscInt,PetscReal,const PetscReal[],PetscInt,PetscScalar[],void *) = {DdconfDofCoordinate,DdconfDofCoordinate};
  PetscFunctionBegin;
  PetscCall(PetscOptionsGetString(NULL,NULL,"-ddconf_mms_export_prefix",prefix,sizeof(prefix),NULL));
  if (!prefix[0]) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscSNPrintf(path,sizeof(path),"%s-solution.bin",prefix));
  PetscCall(PetscViewerBinaryOpen(PetscObjectComm((PetscObject)dm),path,FILE_MODE_WRITE,&viewer));
  PetscCall(VecView(u,viewer));
  PetscCall(PetscViewerDestroy(&viewer));
  PetscCall(VecDuplicate(u,&coordinate));
  for (PetscInt axis=0;axis<4;++axis) {
    void *contexts[2] = {&axis,&axis};
    PetscCall(DMProjectFunction(dm,0.0,functions,contexts,INSERT_VALUES,coordinate));
    PetscCall(PetscSNPrintf(path,sizeof(path),"%s-%s.bin",prefix,axis == 0 ? "x" : axis == 1 ? "y" : axis == 2 ? "z" : "component"));
    PetscCall(PetscViewerBinaryOpen(PetscObjectComm((PetscObject)dm),path,FILE_MODE_WRITE,&viewer));
    PetscCall(VecView(coordinate,viewer));
    PetscCall(PetscViewerDestroy(&viewer));
  }
  PetscCall(VecDestroy(&coordinate));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode DdconfFluxFace(DM dm, PetscInt face, PetscInt dim, void *ctx)
{
  auto *acc = static_cast<DdconfFlux *>(ctx);
  PetscReal area = 0.0, normal[3] = {0.0, 0.0, 0.0};
  PetscScalar velocity[3];
  PetscFunctionBegin;
  PetscCall(WkFaceOutward(dm, face, dim, &area, NULL, normal));
  PetscCall(WkFaceAverageVelocity(dm, acc->u, face, dim, velocity));
  for (PetscInt d = 0; d < dim; ++d) acc->flux += area * normal[d] * PetscRealPart(velocity[d]);
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode DdconfMmsReport(DM dm, Vec u, SNES snes, AppCtx *user)
{
  PetscReal errors[2], flux[3] = {0,0,0}, globalFlux[3], unorm, derivativeNorm, derivativeError;
  PetscScalar const *values;
  Vec local, direction, trial, base, difference, image;
  Mat J, Jp;
  PetscRandom random;
  SNESConvergedReason reason;
  PetscInt iterations;
  MPI_Comm comm = PetscObjectComm((PetscObject)dm);
  PetscFunctionBegin;
  PetscCall(DdconfOwnedL2(dm,u,user,errors));
  PetscCall(DdconfMmsExport(dm,u));
  PetscCall(DMGetLocalVector(dm, &local));
  PetscCall(DMGlobalToLocalBegin(dm, u, INSERT_VALUES, local));
  PetscCall(DMGlobalToLocalEnd(dm, u, INSERT_VALUES, local));
  PetscCall(DMPlexInsertBoundaryValues(dm, PETSC_TRUE, local, 0.0, NULL, NULL, NULL));
  PetscCall(VecGetArrayRead(local, &values));
  for (PetscInt kind = 0; kind < 3; ++kind) {
    const PetscInt n = kind == 0 ? user->bc->numInlets : kind == 1 ? user->bc->numOutlets : user->bc->numWalls;
    const PetscInt *ids = kind == 0 ? user->bc->inletIds : kind == 1 ? user->bc->outletIds : user->bc->wallIds;
    DdconfFlux acc = {values, 0.0};
    for (PetscInt k = 0; k < n; ++k) PetscCall(WkForEachOwnedFace(dm, ids[k], DdconfFluxFace, &acc));
    flux[kind] = acc.flux;
  }
  PetscCall(VecRestoreArrayRead(local, &values));
  PetscCall(DMRestoreLocalVector(dm, &local));
  PetscCallMPI(MPIU_Allreduce(flux, globalFlux, 3, MPIU_REAL, MPI_SUM, comm));
  PetscCall(VecDuplicate(u, &direction));
  PetscCall(VecDuplicate(u, &trial));
  PetscCall(VecDuplicate(u, &base));
  PetscCall(VecDuplicate(u, &difference));
  PetscCall(VecDuplicate(u, &image));
  PetscCall(PetscRandomCreate(comm, &random));
  PetscCall(PetscRandomSetSeed(random, 112358));
  PetscCall(PetscRandomSeed(random));
  PetscCall(VecSetRandom(direction, random));
  PetscCall(VecNormalize(direction, NULL));
  PetscCall(VecNorm(u, NORM_2, &unorm));
  const PetscReal epsilon = 1.e-6 * (1.0 + unorm);
  PetscCall(SNESGetJacobian(snes, &J, &Jp, NULL, NULL));
  PetscCall(SNESComputeJacobian(snes, u, J, Jp));
  if (user->ddconfPressureNullspaceCheck) PetscCall(DdconfPressureNullspaceReport(dm,J));
  PetscCall(MatMult(J, direction, image));
  PetscCall(SNESComputeFunction(snes, u, base));
  PetscCall(VecWAXPY(trial, epsilon, direction, u));
  PetscCall(SNESComputeFunction(snes, trial, difference));
  PetscCall(VecAXPY(difference, -1.0, base));
  PetscCall(VecScale(difference, 1.0 / epsilon));
  PetscCall(VecNorm(difference, NORM_2, &derivativeNorm));
  PetscCall(VecAXPY(difference, -1.0, image));
  PetscCall(VecNorm(difference, NORM_2, &derivativeError));
  PetscCall(SNESGetConvergedReason(snes, &reason));
  PetscCall(SNESGetIterationNumber(snes, &iterations));
  const PetscReal jacobianRelative = derivativeError / PetscMax(derivativeNorm, PETSC_SMALL);
  const PetscReal balance = PetscAbsReal(globalFlux[0]+globalFlux[1]+globalFlux[2]) / PetscMax(PetscAbsReal(globalFlux[0]), PETSC_SMALL);
  const PetscReal velocityRelative = 30.0 * errors[0]; /* ||u_exact||_L2([0,1]^3) = 1/30. */
  const PetscBool passed = (PetscBool)(reason > 0 && !PetscIsInfOrNanReal(velocityRelative) && !PetscIsInfOrNanReal(errors[1]) && velocityRelative < 0.5 && jacobianRelative < 1.e-5 && balance < 1.e-5);
  PetscCall(PetscPrintf(comm, "DDCONF_E0 passed=%d snes_reason=%d snes_iterations=%" PetscInt_FMT " velocity_l2=%.17g velocity_relative=%.17g pressure_l2=%.17g inlet_flux=%.17g outlet_flux=%.17g wall_flux=%.17g exact_flux=%.17g flux_balance_relative=%.17g jacobian_relative=%.17g pressure_drop=%.17g\n", (int)passed, (int)reason, iterations, (double)errors[0], (double)velocityRelative, (double)errors[1], (double)globalFlux[0], (double)globalFlux[1], (double)globalFlux[2], 1.0/36.0, (double)balance, (double)jacobianRelative, (double)user->ddconfMmsPressureDrop));
  if (!passed) user->benchFailed = PETSC_TRUE;
  PetscCall(PetscRandomDestroy(&random));
  PetscCall(VecDestroy(&direction));
  PetscCall(VecDestroy(&trial));
  PetscCall(VecDestroy(&base));
  PetscCall(VecDestroy(&difference));
  PetscCall(VecDestroy(&image));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode SolveSteadyFEM(DM dm, AppCtx *user, const char *label)
{
  SNES          snes;
  Vec           u;
  PetscReal     norm;
  PetscBool     inspectPP = PETSC_FALSE;
  VtkMonitorCtx vtkctx;

  PetscFunctionBeginUser;
  PetscCall(SNESCreate(PETSC_COMM_WORLD, &snes));
  PetscCall(SNESSetDM(snes, dm));
  PetscCall(DMSetApplicationContext(dm, user));
  PetscCall(DMPlexSetSNESLocalFEM(dm, PETSC_TRUE, user));
  PetscCall(DMPlexCreateClosureIndex(dm, NULL));
  PetscCall(DMCreateGlobalVector(dm, &u));
  PetscCall(VecSet(u, 0.0));
  PetscCall(SNESSetFromOptions(snes));
  if (user->centerlinePC) {
    KSP ksp;
    PetscCall(SNESGetKSP(snes, &ksp));
    PetscCall(CenterlinePCAttachKSP(user->centerlinePC, ksp));
  }
  if (user->vtkMonitor) {
    KSP ksp;
    PetscCall(VtkMonitorEnsureDir(user->vtkMonitorDir));
    PetscCall(SNESGetKSP(snes, &ksp));
    vtkctx.dm = dm;
    vtkctx.snes = snes;
    PetscCall(PetscStrncpy(vtkctx.outdir, user->vtkMonitorDir, sizeof(vtkctx.outdir)));
    PetscCall(PetscStrncpy(vtkctx.prefix, user->vtkMonitorPrefix, sizeof(vtkctx.prefix)));
    vtkctx.kspInterval  = user->vtkMonitorKspInterval;
    vtkctx.snesInterval = user->vtkMonitorSnesInterval;
    PetscCall(KSPMonitorSet(ksp, KSPMonitorWriteVTK, &vtkctx, NULL));
    PetscCall(SNESMonitorSet(snes, SNESMonitorWriteVTK, &vtkctx, NULL));
    PetscCall(PetscPrintf(PetscObjectComm((PetscObject)snes), "VTU monitor: dir %s prefix \"%s\" (files snes_XXXX_ksp_YYYY.vtu + snes_XXXX_final.vtu), ksp_interval %" PetscInt_FMT " snes_interval %" PetscInt_FMT "\n", vtkctx.outdir, vtkctx.prefix, vtkctx.kspInterval, vtkctx.snesInterval));
  }
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-inspect_pp_block", &inspectPP, NULL));
  PetscCall(SNESSolve(snes, NULL, u));
  if (user->ddconfMms) PetscCall(DdconfMmsReport(dm, u, snes, user));
  if (inspectPP) PetscCall(InspectPressureBlock(snes, dm));
  PetscCall(ExportFieldOrderedJacobian(snes, dm));
  PetscCall(VecNorm(u, NORM_2, &norm));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)u), "%s solution ||u||_2 = %g\n", label, (double)norm));
  PetscCall(PetscObjectSetName((PetscObject)u, "Solution"));
  PetscCall(VecViewFromOptions(u, NULL, "-sol_vec_view"));
  PetscCall(VecDestroy(&u));
  PetscCall(SNESDestroy(&snes));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Nested under PETSc monitors: TS +2, SNES +2 (6), KSP +2 (8). */
static PetscErrorCode TimingNote(MPI_Comm comm, AppCtx *user, PetscInt indent, const char *msg)
{
  PetscLogDouble now, total, delta;
  char           pad[16];
  PetscInt       n, i;

  PetscFunctionBegin;
  PetscCall(PetscTime(&now));
  if (user->tSolve <= 0.0) user->tSolve = now;
  if (user->tLast <= 0.0) user->tLast = user->tSolve;
  total         = now - user->tSolve;
  delta         = now - user->tLast;
  user->tLast   = now;
  n = PetscMin(indent, (PetscInt)(sizeof(pad) - 1));
  for (i = 0; i < n; ++i) pad[i] = ' ';
  pad[n] = '\0';
  PetscCall(PetscPrintf(comm, "%s[timing t=%8.3fs +%7.3fs] %s\n", pad, (double)total, (double)delta, msg));
  PetscCall(PetscViewerFlush(PETSC_VIEWER_STDOUT_WORLD));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscLogDouble interpfe_t0;
static int            interpfe_busy;

static PetscErrorCode InterpFELogBegin(PetscLogEvent event, int unused, PetscObject o1, PetscObject o2, PetscObject o3, PetscObject o4)
{
  const char *ename = NULL;

  PetscFunctionBegin;
  (void)unused;
  (void)o1;
  (void)o2;
  (void)o3;
  (void)o4;
  if (interpfe_busy || !g_app) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscLogEventGetName(event, &ename));
  if (!ename || strcmp(ename, "DMPlexInterpFE")) PetscFunctionReturn(PETSC_SUCCESS);
  interpfe_busy = 1;
  PetscCall(PetscTime(&interpfe_t0));
  interpfe_busy = 0;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode InterpFELogEnd(PetscLogEvent event, int unused, PetscObject o1, PetscObject o2, PetscObject o3, PetscObject o4)
{
  const char    *ename = NULL;
  PetscLogDouble now, dur;

  PetscFunctionBegin;
  (void)unused;
  (void)o1;
  (void)o2;
  (void)o3;
  (void)o4;
  if (interpfe_busy || !g_app) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscLogEventGetName(event, &ename));
  if (!ename || strcmp(ename, "DMPlexInterpFE")) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscTime(&now));
  dur = now - interpfe_t0;
  if (dur >= 1.0) {
    interpfe_busy = 1;
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "        DMPlexInterpFE %.3fs\n", (double)dur));
    PetscCall(PetscViewerFlush(PETSC_VIEWER_STDOUT_WORLD));
    interpfe_busy = 0;
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode InterpFELogAttach(void)
{
  PetscLogHandler handler;

  PetscFunctionBegin;
  PetscCall(PetscLogHandlerCreateLegacy(PETSC_COMM_WORLD, InterpFELogBegin, InterpFELogEnd, NULL, NULL, &handler));
  PetscCall(PetscLogHandlerStart(handler));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode LoggedIFunction(DM dm, PetscReal time, Vec locX, Vec locX_t, Vec locF, void *ctx)
{
  AppCtx        *user = (AppCtx *)ctx;
  MPI_Comm       comm;
  PetscLogDouble t0, t1;
  char           msg[128];

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  PetscCall(TimingNote(comm, user, 6, "IFunction begin"));
  PetscCallMPI(MPI_Barrier(comm));
  PetscCall(PetscTime(&t0));
  PetscCall(WkUpdateFromLocal(dm, locX, locX_t, user));
  PetscCall(DMPlexTSComputeIFunctionFEM(dm, time, locX, locX_t, locF, ctx));
  if (user->wk.stencil) {
    PetscScalar *f;
    PetscCall(VecGetArray(locF, &f));
    for (PetscInt k = 0; k < user->wk.n; ++k) {
      const WkStencil &s = user->wk.stencil[k];
      for (size_t i = 0; i < s.localDofs.size(); ++i) f[s.localDofs[i]] += user->wk.P[k] * s.localWeights[i];
    }
    PetscCall(VecRestoreArray(locF, &f));
  }
  PetscCallMPI(MPI_Barrier(comm));
  PetscCall(PetscTime(&t1));
  PetscCall(PetscSNPrintf(msg, sizeof(msg), "IFunction %.3fs", (double)(t1 - t0)));
  PetscCall(TimingNote(comm, user, 6, msg));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode CheckJacobianDirection(DM dm, PetscReal time, Vec x, Vec xt, PetscReal shift, Mat J, AppCtx *user)
{
  Vec v, Jv, base, difference, localV, trialX, trialXt, localF;
  PetscRandom random;
  PetscReal ref, error, norm;
  const PetscReal h = 1.0e-6;
  MPI_Comm comm = PetscObjectComm((PetscObject)dm);

  PetscFunctionBegin;
  PetscCall(DMGetGlobalVector(dm, &v));
  PetscCall(DMGetGlobalVector(dm, &Jv));
  PetscCall(DMGetGlobalVector(dm, &base));
  PetscCall(DMGetGlobalVector(dm, &difference));
  PetscCall(DMGetLocalVector(dm, &localV));
  PetscCall(DMGetLocalVector(dm, &trialX));
  PetscCall(DMGetLocalVector(dm, &trialXt));
  PetscCall(DMGetLocalVector(dm, &localF));
  PetscCall(PetscRandomCreate(comm, &random));
  PetscCall(VecSetRandom(v, random));
  PetscCall(PetscRandomDestroy(&random));
  PetscCall(VecNorm(v, NORM_2, &norm));
  PetscCall(VecScale(v, 1.0 / norm));
  PetscCall(VecZeroEntries(localV));
  PetscCall(DMGlobalToLocalBegin(dm, v, INSERT_VALUES, localV));
  PetscCall(DMGlobalToLocalEnd(dm, v, INSERT_VALUES, localV));
  PetscCall(VecWAXPY(trialX, h, localV, x));
  PetscCall(VecWAXPY(trialXt, h * shift, localV, xt));
  PetscCall(VecZeroEntries(localF));
  PetscCall(LoggedIFunction(dm, time, x, xt, localF, user));
  PetscCall(VecZeroEntries(base));
  PetscCall(DMLocalToGlobalBegin(dm, localF, ADD_VALUES, base));
  PetscCall(DMLocalToGlobalEnd(dm, localF, ADD_VALUES, base));
  PetscCall(VecZeroEntries(localF));
  PetscCall(LoggedIFunction(dm, time, trialX, trialXt, localF, user));
  PetscCall(VecZeroEntries(difference));
  PetscCall(DMLocalToGlobalBegin(dm, localF, ADD_VALUES, difference));
  PetscCall(DMLocalToGlobalEnd(dm, localF, ADD_VALUES, difference));
  PetscCall(VecAXPY(difference, -1.0, base));
  PetscCall(VecScale(difference, 1.0 / h));
  PetscCall(VecNorm(difference, NORM_2, &ref));
  PetscCall(MatMult(J, v, Jv));
  PetscCall(VecAXPY(difference, -1.0, Jv));
  PetscCall(VecNorm(difference, NORM_2, &error));
  PetscCall(PetscPrintf(comm, "directional Jacobian check: shift=%g ||FD||=%g ||Jv-FD||=%g relative=%g\n", (double)shift, (double)ref, (double)error, (double)(error / PetscMax(ref, PETSC_SMALL))));
  PetscCall(WkUpdateFromLocal(dm, x, xt, user));
  PetscCall(DMRestoreLocalVector(dm, &localF));
  PetscCall(DMRestoreLocalVector(dm, &trialXt));
  PetscCall(DMRestoreLocalVector(dm, &trialX));
  PetscCall(DMRestoreLocalVector(dm, &localV));
  PetscCall(DMRestoreGlobalVector(dm, &difference));
  PetscCall(DMRestoreGlobalVector(dm, &base));
  PetscCall(DMRestoreGlobalVector(dm, &Jv));
  PetscCall(DMRestoreGlobalVector(dm, &v));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode LoggedIJacobian(DM dm, PetscReal time, Vec locX, Vec locX_t, PetscReal X_tShift, Mat Jac, Mat JacP, void *ctx)
{
  AppCtx        *user = (AppCtx *)ctx;
  MPI_Comm       comm;
  PetscLogDouble t0, t1;
  PetscLogDouble stageStart = 0.0;
  BenchIJacobianTrace trace;
  PetscInt       rcGraphCallback = 0;
  char           msg[128];

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  user->benchJacobianTime = time;
  user->benchJacobianShift = X_tShift;
  PetscCall(TimingNote(comm, user, 6, "IJacobian begin"));
  PetscCallMPI(MPI_Barrier(comm));
  PetscCall(PetscTime(&t0));
  if (user->wkRcPreallocateGraph) rcGraphCallback = ++user->wkRcGraphCalls;
  if (user->benchIJacobianStages && user->benchIJacobianStageCount < user->benchIJacobianStageCalls) {
    trace.active = PETSC_TRUE;
    trace.callback = ++user->benchIJacobianStageCount;
    PetscCall(PetscPrintf(comm, "BENCH ijac_callback diagnostic=1 callback=%" PetscInt_FMT " event=begin callback_limit=%" PetscInt_FMT " scope=new_cohort_with_observer_overhead\n", trace.callback, user->benchIJacobianStageCalls));
    PetscCall(BenchIJacobianStageBegin(trace, comm, "wk_update", "none", &stageStart));
  }
  PetscCall(WkUpdateFromLocal(dm, locX, locX_t, user));
  if ((user->centerlinePC || user->wk.stencil) && user->ts) {
    PetscReal dt;

    PetscCall(TSGetTimeStep(user->ts, &dt));
    if (user->wk.stencil) WkUpdateTangents(&user->wk, dt, X_tShift);
    PetscCall(CenterlinePCSetTimeStep(user->centerlinePC, dt, user->wk.tangent));
  }
  if (trace.active) {
    PetscCall(BenchIJacobianStageEnd(trace, comm, "wk_update", "none", stageStart));
    PetscCall(BenchIJacobianStageBegin(trace, comm, "fem", "Jac_JacP", &stageStart));
  }
  PetscCall(DMPlexTSComputeIJacobianFEM(dm, time, locX, locX_t, X_tShift, Jac, JacP, ctx));
  if (trace.active) {
    PetscCall(BenchIJacobianStageEnd(trace, comm, "fem", "Jac_JacP", stageStart));
    PetscCall(BenchIJacobianMatrixInfo(trace, JacP, "after_fem", "JacP"));
    if (Jac != JacP) PetscCall(BenchIJacobianMatrixInfo(trace, Jac, "after_fem", "Jac"));
  }
  if (user->wk.stencil) {
    PetscCall(WkAddOutletJacobian(&user->wk, JacP, trace, "JacP", user->wkRcPreallocateGraph, rcGraphCallback, user));
    if (Jac != JacP) {
      PetscBool assembled;
      PetscCall(MatHasOperation(Jac, MATOP_SET_VALUES, &assembled));
      if (assembled) PetscCall(WkAddOutletJacobian(&user->wk, Jac, trace, "Jac", user->wkRcPreallocateGraph, rcGraphCallback, user));
    }
  }
  if (user->checkJacobianDirection) {
    PetscCall(CheckJacobianDirection(dm, time, locX, locX_t, X_tShift, JacP, user));
    user->checkJacobianDirection = PETSC_FALSE;
  }
  PetscCallMPI(MPI_Barrier(comm));
  PetscCall(PetscTime(&t1));
  PetscCall(PetscSNPrintf(msg, sizeof(msg), "IJacobian %.3fs", (double)(t1 - t0)));
  PetscCall(TimingNote(comm, user, 6, msg));
  if (trace.active) {
    PetscCall(PetscPrintf(comm, "BENCH ijac_callback diagnostic=1 callback=%" PetscInt_FMT " event=end callback_limit=%" PetscInt_FMT "\n", trace.callback, user->benchIJacobianStageCalls));
    if (trace.callback == user->benchIJacobianStageCalls) PetscCall(PetscPrintf(comm, "BENCH ijac_coverage diagnostic=1 traced_callbacks=%" PetscInt_FMT " event=limit_reached subsequent_callbacks=original_numeric_path_without_stage_observer\n", trace.callback));
    PetscCall(PetscViewerFlush(PETSC_VIEWER_STDOUT_(comm)));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode KSPMonitorTimed(KSP ksp, PetscInt it, PetscReal rnorm, void *ctx)
{
  AppCtx *user = (AppCtx *)ctx;
  char    msg[128];

  PetscFunctionBegin;
  if (it > 2 && (it % 10) != 0) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscSNPrintf(msg, sizeof(msg), "KSP it=%4" PetscInt_FMT " rnorm=%g", it, (double)rnorm));
  PetscCall(TimingNote(PetscObjectComm((PetscObject)ksp), user, 8, msg));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode SNESMonitorTimed(SNES snes, PetscInt it, PetscReal fnorm, void *ctx)
{
  AppCtx *user = (AppCtx *)ctx;
  char    msg[128];

  PetscFunctionBegin;
  PetscCall(PetscSNPrintf(msg, sizeof(msg), "SNES it=%3" PetscInt_FMT " fnorm=%g", it, (double)fnorm));
  PetscCall(TimingNote(PetscObjectComm((PetscObject)snes), user, 6, msg));
  PetscFunctionReturn(PETSC_SUCCESS);
}


/* ---- per-step solution checkpoint ------------------------------------- */
static PetscErrorCode EnsureLayoutFingerprint(AppCtx *user, Vec u)
{
  PetscInt           nlocal = 0, nglobal = 0, np = 1, rank = 0;
  unsigned long long h;

  PetscFunctionBegin;
  if (user->benchFineLayout[0]) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCallMPI(MPI_Comm_rank(PETSC_COMM_WORLD, &rank));
  PetscCall(VecGetLocalSize(u, &nlocal));
  PetscCall(VecGetSize(u, &nglobal));
  PetscCallMPI(MPI_Comm_size(PETSC_COMM_WORLD, &np));
  h = (unsigned long long)np * 1315423911ULL ^ (unsigned long long)nglobal * 2654435761ULL ^ (unsigned long long)rank * 40503ULL ^
      (unsigned long long)nlocal;
  h ^= h >> 33;
  h *= 0xff51afd7ed558ccdULL;
  h ^= h >> 33;
  PetscCall(PetscSNPrintf(user->benchFineLayout, sizeof(user->benchFineLayout), "%016llx", h));
  PetscFunctionReturn(PETSC_SUCCESS);
}


/* ---- inlet boundary values sidecar ------------------------------------
 * The checkpoints store the solution vector only, so the Dirichlet inlet
 * profile is not recoverable from them.  Write, for every checkpoint, the
 * values the solver itself inserts at the owned inlet vertices:
 *   int32 nranks | int32 count[nranks] | nranks * count*4 doubles (pid,vx,vy,vz)
 * base64-encoded into ckpt_NNNNNN.json as "inlet".  The serial converter
 * (tools/ckpt2vtkhdf_serial.py) reads it and reproduces the inlet exactly.  */
static PetscBool             g_inletPtsReady = PETSC_FALSE;
static std::vector<PetscInt> g_inletPts;

static void Base64Encode(const unsigned char data[], size_t n, std::string *out)
{
  static const char tbl[] = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  out->clear();
  out->reserve((n + 2) / 3 * 4);
  for (size_t i = 0; i < n; i += 3) {
    unsigned v = (unsigned)data[i] << 16;
    if (i + 1 < n) v |= (unsigned)data[i + 1] << 8;
    if (i + 2 < n) v |= (unsigned)data[i + 2];
    out->push_back(tbl[(v >> 18) & 63]);
    out->push_back(tbl[(v >> 12) & 63]);
    out->push_back(i + 1 < n ? tbl[(v >> 6) & 63] : '=');
    out->push_back(i + 2 < n ? tbl[v & 63] : '=');
  }
}

static PetscErrorCode BuildInletSidecar(AppCtx *user, Vec u, PetscReal ptime, std::string *b64)
{
  DM                 dm = NULL;
  Vec                loc = NULL;
  PetscSection       lsec = NULL;
  PetscMPIInt        rank, size;
  PetscInt           vStart, vEnd, fStart, fEnd;
  DMLabel            label = NULL;
  const PetscScalar *la = NULL;
  std::vector<double> send, recv;
  std::vector<int>    counts, displs;

  PetscFunctionBegin;
  b64->clear();
  if (!user->bc) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(VecGetDM(u, &dm));
  PetscCallMPI(MPI_Comm_rank(PETSC_COMM_WORLD, &rank));
  PetscCallMPI(MPI_Comm_size(PETSC_COMM_WORLD, &size));
  PetscCall(DMPlexGetDepthStratum(dm, 0, &vStart, &vEnd));
  PetscCall(DMPlexGetHeightStratum(dm, 1, &fStart, &fEnd));
  if (!g_inletPtsReady) {
    std::vector<char> mark((size_t)(vEnd - vStart), 0);
    PetscCall(DMGetLabel(dm, "Face Sets", &label));
    if (label) {
      for (PetscInt f = fStart; f < fEnd; ++f) {
        PetscInt  id = -1, *closure = NULL, cs = 0;
        PetscCall(DMLabelGetValue(label, f, &id));
        if (BcClassFromId(user->bc, id) != 2) continue;
        PetscCall(DMPlexGetTransitiveClosure(dm, f, PETSC_TRUE, &cs, &closure));
        for (PetscInt cl = 0; cl < cs * 2; cl += 2) {
          const PetscInt p = closure[cl];
          if (p >= vStart && p < vEnd) mark[(size_t)(p - vStart)] = 1;
        }
        PetscCall(DMPlexRestoreTransitiveClosure(dm, f, PETSC_TRUE, &cs, &closure));
      }
    }
    for (PetscInt v = vStart; v < vEnd; ++v)
      if (mark[(size_t)(v - vStart)]) g_inletPts.push_back(v);
    g_inletPtsReady = PETSC_TRUE;
  }
  PetscCall(DMGetLocalVector(dm, &loc));
  PetscCall(DMGlobalToLocalBegin(dm, u, INSERT_VALUES, loc));
  PetscCall(DMGlobalToLocalEnd(dm, u, INSERT_VALUES, loc));
  PetscCall(DMPlexInsertBoundaryValues(dm, PETSC_TRUE, loc, ptime, NULL, NULL, NULL));
  PetscCall(DMGetLocalSection(dm, &lsec));
  PetscCall(VecGetArrayRead(loc, &la));
  for (size_t k = 0; k < g_inletPts.size(); ++k) {
    const PetscInt p = g_inletPts[k];
    PetscInt       off = 0;
    PetscCall(PetscSectionGetOffset(lsec, p, &off));
    if (off < 0) continue;
    send.push_back((double)p);
    send.push_back((double)PetscRealPart(la[off + 0]));
    send.push_back((double)PetscRealPart(la[off + 1]));
    send.push_back((double)PetscRealPart(la[off + 2]));
  }
  PetscCall(VecRestoreArrayRead(loc, &la));
  PetscCall(DMRestoreLocalVector(dm, &loc));
  {
    const int nsend = (int)send.size();
    counts.assign((size_t)size, 0);
    displs.assign((size_t)size, 0);
    PetscCallMPI(MPI_Gather(&nsend, 1, MPI_INT, counts.data(), 1, MPI_INT, 0, PETSC_COMM_WORLD));
    int total = 0;
    for (int r = 0; r < (int)size; ++r) { displs[(size_t)r] = total; total += counts[(size_t)r]; }
    if (!rank) recv.resize((size_t)total);
    PetscCallMPI(MPI_Gatherv(send.data(), nsend, MPI_DOUBLE, recv.data(), counts.data(), displs.data(), MPI_DOUBLE, 0, PETSC_COMM_WORLD));
    if (!rank && total > 0) {
      std::vector<unsigned char> blob;
      const int32_t nr = (int32_t)size;
      blob.insert(blob.end(), (const unsigned char *)&nr, (const unsigned char *)&nr + sizeof(nr));
      for (int r = 0; r < (int)size; ++r) {
        const int32_t c = (int32_t)(counts[(size_t)r] / 4);
        blob.insert(blob.end(), (const unsigned char *)&c, (const unsigned char *)&c + sizeof(c));
      }
      const unsigned char *raw = (const unsigned char *)recv.data();
      blob.insert(blob.end(), raw, raw + (size_t)total * sizeof(double));
      Base64Encode(blob.data(), blob.size(), b64);
    }
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WriteSolutionCheckpoint(AppCtx *user, Vec u, PetscInt step, PetscReal ptime)
{
  char        path[PETSC_MAX_PATH_LEN], tmp[PETSC_MAX_PATH_LEN], meta[PETSC_MAX_PATH_LEN];
  PetscViewer viewer;
  PetscMPIInt rank;

  PetscFunctionBegin;
  if (!user->checkpointDir[0]) PetscFunctionReturn(PETSC_SUCCESS);
  if (user->checkpointEvery > 1 && (step % user->checkpointEvery) != 0) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCallMPI(MPI_Comm_rank(PETSC_COMM_WORLD, &rank));
  PetscCall(EnsureLayoutFingerprint(user, u));
  PetscCall(PetscSNPrintf(tmp, sizeof(tmp), "%s/ckpt_%06" PetscInt_FMT ".bin.tmp", user->checkpointDir, step));
  PetscCall(PetscSNPrintf(path, sizeof(path), "%s/ckpt_%06" PetscInt_FMT ".bin", user->checkpointDir, step));
  PetscCall(PetscViewerBinaryOpen(PETSC_COMM_WORLD, tmp, FILE_MODE_WRITE, &viewer));
  PetscCall(VecView(u, viewer));
  PetscCall(PetscViewerDestroy(&viewer));
  PetscCallMPI(MPI_Barrier(PETSC_COMM_WORLD));
  {
    std::string inletB64;
    FILE       *fmeta2 = NULL;
    PetscCall(BuildInletSidecar(user, u, ptime, &inletB64));
    if (rank == 0) {
      PetscCall(PetscSNPrintf(meta, sizeof(meta), "%s/ckpt_%06" PetscInt_FMT ".json", user->checkpointDir, step));
      fmeta2 = std::fopen(meta, "w");
      if (fmeta2) {
        std::fprintf(fmeta2, "{\"step\": %" PetscInt_FMT ", \"time\": %.17g, \"fine_layout\": \"%s\", \"inlet\": \"%s\"}\n", step, (double)ptime,
                     user->benchFineLayout, inletB64.c_str());
        std::fclose(fmeta2);
      }
    }
  }
  if (rank == 0) {
    char  tmpInfo[PETSC_MAX_PATH_LEN], pathInfo[PETSC_MAX_PATH_LEN];
    FILE *fmeta;
    PetscCall(PetscSNPrintf(tmpInfo, sizeof(tmpInfo), "%s.info", tmp));
    PetscCall(PetscSNPrintf(pathInfo, sizeof(pathInfo), "%s.info", path));
    (void)std::rename(tmpInfo, pathInfo);
    if (std::rename(tmp, path) != 0) SETERRQ(PETSC_COMM_SELF, PETSC_ERR_FILE_WRITE, "Cannot publish checkpoint");
    if (WkEnabled(user) && user->wk.allocated) {
      char  wpath[PETSC_MAX_PATH_LEN];
      FILE *fwk;
      PetscCall(PetscSNPrintf(wpath, sizeof(wpath), "%s/ckpt_%06" PetscInt_FMT ".wk", user->checkpointDir, step));
      fwk = std::fopen(wpath, "w");
      if (fwk) {
        for (PetscInt kk = 0; kk < user->wk.n; ++kk) std::fprintf(fwk, "%" PetscInt_FMT " %.17g %.17g\n", kk + 1, (double)user->wk.Pd_commit[kk], (double)user->wk.Pd_commit_prev[kk]);
        std::fclose(fwk);
      }
    }
    if (user->checkpointKeep > 0 && step > user->checkpointKeep) {
      char stale[PETSC_MAX_PATH_LEN], staleJson[PETSC_MAX_PATH_LEN], staleInfo[PETSC_MAX_PATH_LEN];
      PetscCall(PetscSNPrintf(stale, sizeof(stale), "%s/ckpt_%06" PetscInt_FMT ".bin", user->checkpointDir, step - user->checkpointKeep));
      PetscCall(PetscSNPrintf(staleJson, sizeof(staleJson), "%s/ckpt_%06" PetscInt_FMT ".json", user->checkpointDir, step - user->checkpointKeep));
      PetscCall(PetscSNPrintf(staleInfo, sizeof(staleInfo), "%s.info", stale));
      (void)std::remove(stale);
      (void)std::remove(staleJson);
      (void)std::remove(staleInfo);
    }
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* ---- cookie-triggered VTU dump (checked once per accepted TS step) ----- */
static PetscErrorCode WatchCookieDump(AppCtx *user, Vec u, PetscInt step, PetscReal ptime)
{
  char        done[PETSC_MAX_PATH_LEN], out[PETSC_MAX_PATH_LEN];
  PetscMPIInt rank;
  PetscInt    flag = 0;

  PetscFunctionBegin;
  if (!user->watchFile[0]) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCallMPI(MPI_Comm_rank(PETSC_COMM_WORLD, &rank));
  if (rank == 0 && access(user->watchFile, F_OK) == 0) {
    PetscCall(PetscSNPrintf(done, sizeof(done), "%s.done.%06" PetscInt_FMT, user->watchFile, step));
    if (std::rename(user->watchFile, done) == 0) flag = 1;
  }
  PetscCallMPI(MPI_Bcast(&flag, 1, MPIU_INT, 0, PETSC_COMM_WORLD));
  if (flag) {
    const char *dir = user->watchVtkDir[0] ? user->watchVtkDir : user->vtkMonitorDir;
    PetscCheck(dir[0], PETSC_COMM_WORLD, PETSC_ERR_USER, "-watch_file requires -watch_vtk_dir");
    PetscCall(VtkMonitorEnsureDir(dir));
    PetscCall(PetscSNPrintf(out, sizeof(out), "%s/watch_%04" PetscInt_FMT ".vtu", dir, step));
    PetscCall(VtkViewSolution(u, out, step, ptime));
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "WATCH dump step=%" PetscInt_FMT " t=%g -> %s\n", step, (double)ptime, out));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode CheckpointPostStep(TS ts)
{
  AppCtx *user = g_app;
  Vec     u;
  PetscInt step;
  PetscReal ptime;

  PetscFunctionBegin;
  if (!user) PetscFunctionReturn(PETSC_SUCCESS);
  if (WkEnabled(user)) PetscCall(WkPostStep(ts));
  if (!user->checkpointDir[0] && !user->watchFile[0]) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(TSGetSolution(ts, &u));
  PetscCall(TSGetStepNumber(ts, &step));
  PetscCall(TSGetTime(ts, &ptime));
  PetscCall(WriteSolutionCheckpoint(user, u, step, ptime));
  PetscCall(WatchCookieDump(user, u, step, ptime));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode TSMonitorTimed(TS ts, PetscInt step, PetscReal ptime, Vec U, void *ctx)
{
  AppCtx *user = (AppCtx *)ctx;
  char    msg[128];

  PetscFunctionBegin;
  (void)U;
  PetscCall(PetscSNPrintf(msg, sizeof(msg), "TS step=%" PetscInt_FMT " t=%g", step, (double)ptime));
  PetscCall(TimingNote(PetscObjectComm((PetscObject)ts), user, 2, msg));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BenchOpenSnapshot(AppCtx *user, PetscInt step, PetscFileMode mode, PetscViewer *viewer)
{
  char path[PETSC_MAX_PATH_LEN];

  PetscFunctionBegin;
  PetscCall(PetscSNPrintf(path, sizeof(path), "%s/step_%" PetscInt_FMT ".bin", user->benchSnapshotDir, step));
  PetscCall(PetscViewerBinaryOpen(PETSC_COMM_WORLD, path, mode, viewer));
  PetscCall(PetscViewerBinarySetSkipInfo(*viewer, PETSC_TRUE));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BenchLinearStart(KSP ksp, Vec b, Vec, void *ctx)
{
  auto *user = static_cast<AppCtx *>(ctx);

  PetscFunctionBegin;
  if (user->benchSnapshotDir[0] && !user->benchReplay) {
    PetscInt step;

    PetscCall(TSGetStepNumber(user->ts, &step));
    if (step != user->benchLastSnapshot && std::binary_search(user->benchSnapshotSteps, user->benchSnapshotSteps + user->benchSnapshotCount, step)) {
      PetscViewer viewer;
      Mat J;
      PetscInt outlets = user->wk.stencil ? user->wk.n : 0;
      PetscReal metadata[3];

      PetscCall(TSGetTimeStep(user->ts, &metadata[0]));
      metadata[1] = user->benchJacobianTime;
      metadata[2] = user->benchJacobianShift;
      PetscCall(KSPGetOperators(ksp, &J, NULL));
      PetscCall(BenchOpenSnapshot(user, step, FILE_MODE_WRITE, &viewer));
      PetscCall(PetscViewerBinaryWrite(viewer, user->benchFineLayout, sizeof(user->benchFineLayout), PETSC_CHAR));
      PetscCall(PetscViewerBinaryWrite(viewer, metadata, 3, PETSC_REAL));
      PetscCall(PetscViewerBinaryWrite(viewer, &outlets, 1, PETSC_INT));
      if (outlets) PetscCall(PetscViewerBinaryWrite(viewer, user->wk.tangent, outlets, PETSC_REAL));
      PetscCall(MatView(J, viewer));
      PetscCall(VecView(b, viewer));
      PetscCall(PetscViewerDestroy(&viewer));
      user->benchLastSnapshot = step;
      PetscCall(PetscPrintf(PETSC_COMM_WORLD, "BENCH snapshot_write step=%" PetscInt_FMT " t=%.17g shift=%.17g\n", step, (double)metadata[1], (double)metadata[2]));
    }
  }
  PetscCall(PetscTime(&user->benchKspStart));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static const char *BenchActiveComposition(const AppCtx *user)
{
  if (!user->centerlinePC) return "none";
  return user->benchMultiplicative ? "multiplicative" : "additive";
}

static PetscErrorCode BenchLinearEnd(KSP ksp, Vec b, Vec x, void *ctx)
{
  auto *user = static_cast<AppCtx *>(ctx);
  Mat J;
  Vec r;
  KSPConvergedReason reason;
  PetscInt its;
  PetscReal rtol, atol, bnorm, rnorm, estimated, relative, target;
  PetscLogDouble end;

  PetscFunctionBegin;
  PetscCall(PetscTime(&end));
  PetscCall(KSPGetIterationNumber(ksp, &its));
  PetscCall(KSPGetConvergedReason(ksp, &reason));
  PetscCall(KSPGetResidualNorm(ksp, &estimated));
  PetscCall(KSPGetTolerances(ksp, &rtol, &atol, NULL, NULL));
  PetscCall(KSPGetOperators(ksp, &J, NULL));
  PetscCall(VecDuplicate(b, &r));
  PetscCall(MatMult(J, x, r));
  PetscCall(VecAYPX(r, -1.0, b));
  PetscCall(VecNorm(b, NORM_2, &bnorm));
  PetscCall(VecNorm(r, NORM_2, &rnorm));
  PetscCall(VecDestroy(&r));
  relative = bnorm > 0.0 ? rnorm / bnorm : rnorm;
  target = PetscMax(atol, rtol * bnorm);
  const bool passed = reason > 0 && rnorm <= (1.0 + 1e-6) * target;
  if (!passed) user->benchFailed = PETSC_TRUE;
  if (!user->benchKspCount && reason != KSP_DIVERGED_PC_FAILED) {
    PC pc;
    PetscCall(KSPGetPC(ksp, &pc));
    if (user->benchCyclePC) PetscCall(BenchmarkCycleReportASM(user->benchCyclePC));
    else PetscCall(BenchmarkReportASM(pc));
  }
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)ksp),
      "BENCH linear composition=%s solve=%" PetscInt_FMT " iterations=%" PetscInt_FMT " reason=%s rhs_norm=%.17g estimated_residual=%.17g true_residual=%.17g true_relative=%.17g target=%.17g passed=%d wall_s=%.9f\n",
      BenchActiveComposition(user), ++user->benchKspCount, its, KSPConvergedReasons[reason], (double)bnorm, (double)estimated, (double)rnorm,
      (double)relative, (double)target, (int)passed, (double)(end - user->benchKspStart)));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Assemble the first BDF2 startup system at the half step from the
   identical initial state, with no Newton updates or time acceptance. */
static PetscErrorCode BenchFrozenSystem(TS ts, KSP ksp, DM dm, Vec initial, PetscReal dt, AppCtx *user)
{
  Vec udot, rhs, step, probe, image;
  Mat J;
  PetscRandom random;
  PetscReal bnorm, imageNorm;
  PetscLogDouble start, ready, end;
  char exportPrefix[PETSC_MAX_PATH_LEN] = "";
  const PetscReal time = 0.5 * dt, shift = 2.0 / dt;
  MPI_Comm comm = PetscObjectComm((PetscObject)ts);

  PetscFunctionBegin;
  PetscCall(PetscOptionsGetString(NULL, NULL, "-bench_frozen_export_prefix", exportPrefix, sizeof(exportPrefix), NULL));
  PetscCall(TSSetSolution(ts, initial));
  PetscCall(TSSetUp(ts));
  PetscCall(VecDuplicate(initial, &udot));
  PetscCall(VecDuplicate(initial, &rhs));
  PetscCall(VecDuplicate(initial, &step));
  PetscCall(VecDuplicate(initial, &probe));
  PetscCall(VecDuplicate(initial, &image));
  PetscCall(VecZeroEntries(udot));
  PetscCall(VecZeroEntries(step));
  PetscCall(DMCreateMatrix(dm, &J));
  PetscCall(PetscTime(&start));
  PetscCall(TSComputeIFunction(ts, time, initial, udot, rhs, PETSC_FALSE));
  PetscCall(VecScale(rhs, -1.0));
  PetscCall(TSComputeIJacobian(ts, time, initial, udot, shift, J, J, PETSC_FALSE));
  if (user->ddconfPressureNullspaceCheck) PetscCall(DdconfPressureNullspaceReport(dm,J));
  PetscCall(PetscTime(&ready));
  PetscCall(PetscRandomCreate(comm, &random));
  PetscCall(VecSetRandom(probe, random));
  PetscCall(PetscRandomDestroy(&random));
  PetscCall(MatMult(J, probe, image));
  PetscCall(VecNorm(rhs, NORM_2, &bnorm));
  PetscCall(VecNorm(image, NORM_2, &imageNorm));
  PetscCall(PetscPrintf(comm, "BENCH system t=%.17g shift=%.17g rhs_norm=%.17g jacobian_probe_norm=%.17g assembly_s=%.9f\n",
      (double)time, (double)shift, (double)bnorm, (double)imageNorm, (double)(ready - start)));
  PetscCall(KSPSetOperators(ksp, J, J));
  const bool compare = user->benchComposition == BENCH_COMPARE;
  Vec solveRhs = rhs;
  if (compare) {
    PetscCall(VecDuplicate(rhs, &solveRhs));
    PetscCall(PetscTime(&start));
    PetscCall(KSPSetUp(ksp));
    PetscCall(PetscTime(&end));
    PetscCall(PetscPrintf(comm, "BENCH shared_pc_setup wall_s=%.9f\n", (double)(end - start)));
  }
  for (PetscInt attempt = 0; attempt < (compare ? 2 : 1); ++attempt) {
    if (compare) {
      user->benchMultiplicative = (PetscBool)(attempt == 1);
      PetscCall(CenterlinePCSetMultiplicative(user->centerlinePC, user->benchMultiplicative));
      PetscCall(VecCopy(rhs, solveRhs));
      PetscCall(VecZeroEntries(step));
      PetscCall(KSPSetInitialGuessNonzero(ksp, PETSC_FALSE));
    }
    const char *composition = BenchActiveComposition(user);
    PetscCall(PetscPrintf(comm, "BENCH solve_start composition=%s\n", composition));
    if (user->benchCyclePC) PetscCall(BenchmarkCycleBegin(user->benchCyclePC));
    PetscCall(PetscTime(&start));
    PetscCall(KSPSolve(ksp, solveRhs, step));
    PetscCall(PetscTime(&end));
    PetscCall(PetscPrintf(comm, "BENCH frozen composition=%s wall_s=%.9f\n", composition, (double)(end - start)));
    if (user->benchCyclePC) PetscCall(BenchmarkCycleReport(user->benchCyclePC,user->benchKspCount));
  }
  if (exportPrefix[0]) {
    PetscViewer viewer;
    char path[PETSC_MAX_PATH_LEN];
    PetscCall(PetscSNPrintf(path, sizeof(path), "%s-jacobian.bin", exportPrefix));
    PetscCall(PetscViewerBinaryOpen(comm, path, FILE_MODE_WRITE, &viewer));
    PetscCall(MatView(J, viewer));
    PetscCall(PetscViewerDestroy(&viewer));
    PetscCall(PetscSNPrintf(path, sizeof(path), "%s-rhs", exportPrefix));
    PetscCall(DdconfTransferExportDofs(dm, rhs, path));
    PetscCall(PetscSNPrintf(path, sizeof(path), "%s-solution", exportPrefix));
    PetscCall(DdconfTransferExportDofs(dm, step, path));
  }
  if (compare) PetscCall(VecDestroy(&solveRhs));
  PetscCall(MatDestroy(&J));
  PetscCall(VecDestroy(&image));
  PetscCall(VecDestroy(&probe));
  PetscCall(VecDestroy(&step));
  PetscCall(VecDestroy(&rhs));
  PetscCall(VecDestroy(&udot));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BenchMeasureCoarse(DM dm, KSP ksp, Mat J, Vec rhs, Vec solution, PetscInt step, AppCtx *user, CenterlineErrorGeometry *geometry)
{
  Vec reference, ras, residual, correction;
  PetscViewer viewer;
  PetscReal before[3], after[3], referenceResidual, rhsNorm, beforeResidual, afterResidual;
  char path[PETSC_MAX_PATH_LEN];
  const bool producer = user->centerlineFile[0] != '\0';

  PetscFunctionBegin;
  PetscCheck(user->centerlinePC, PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONGSTATE, "Error decomposition needs a coarse level");
  PetscCall(VecDuplicate(rhs, &reference));
  PetscCall(VecDuplicate(rhs, &ras));
  PetscCall(VecDuplicate(rhs, &residual));
  PetscCall(VecDuplicate(rhs, &correction));
  PetscCall(PetscSNPrintf(path, sizeof(path), "%s/step_%" PetscInt_FMT ".bin", user->benchErrorDir, step));
  if (producer) {
    PetscCall(KSPSolve(ksp, rhs, reference));
    PetscCheck(!user->benchFailed, PETSC_COMM_WORLD, PETSC_ERR_NOT_CONVERGED, "High-accuracy reference did not pass its true-residual check");
    PetscCall(CenterlinePCApplyRAS(user->centerlinePC, rhs, ras));
    PetscCall(MatMult(J, ras, residual));
    PetscCall(VecAYPX(residual, -1.0, rhs));
    PetscCall(PetscViewerBinaryOpen(PETSC_COMM_WORLD, path, FILE_MODE_WRITE, &viewer));
    PetscCall(PetscViewerBinarySetSkipInfo(viewer, PETSC_TRUE));
    PetscCall(VecView(reference, viewer));
    PetscCall(VecView(ras, viewer));
    PetscCall(VecView(residual, viewer));
  } else {
    PC pc;
    PetscCall(KSPSetUp(ksp));
    PetscCall(KSPGetPC(ksp, &pc));
    PetscCall(BenchmarkReportASM(pc));
    PetscCall(PetscViewerBinaryOpen(PETSC_COMM_WORLD, path, FILE_MODE_READ, &viewer));
    PetscCall(PetscViewerBinarySetSkipInfo(viewer, PETSC_TRUE));
    PetscCall(VecLoad(reference, viewer));
    PetscCall(VecLoad(ras, viewer));
    PetscCall(VecLoad(residual, viewer));
  }
  PetscCall(PetscViewerDestroy(&viewer));
  PetscCall(MatMult(J, reference, solution));
  PetscCall(VecAYPX(solution, -1.0, rhs));
  PetscCall(VecNorm(solution, NORM_2, &referenceResidual));
  PetscCall(VecNorm(rhs, NORM_2, &rhsNorm));
  PetscCall(MatMult(J, ras, solution));
  PetscCall(VecAYPX(solution, -1.0, rhs));
  PetscCall(VecAXPY(solution, -1.0, residual));
  PetscReal residualMismatch;
  PetscCall(VecNorm(solution, NORM_2, &residualMismatch));
  PetscCall(VecNorm(residual, NORM_2, &beforeResidual));
  PetscCheck(residualMismatch <= 1e-10 * PetscMax(rhsNorm, beforeResidual), PETSC_COMM_WORLD, PETSC_ERR_ARG_INCOMP, "Stored RAS residual does not match replayed operator");
  PetscCall(VecWAXPY(solution, -1.0, ras, reference));
  PetscCall(CenterlineErrorMeasure(geometry, solution, before));
  PetscCall(CenterlinePCApplyCoarse(user->centerlinePC, residual, correction));
  if (user->benchCorrectionDir[0]) {
    PetscCall(PetscSNPrintf(path, sizeof(path), "%s/step_%" PetscInt_FMT, user->benchCorrectionDir, step));
    PetscCall(DdconfTransferExportDofs(dm, correction, path));
  }
  PetscCall(VecAXPY(solution, -1.0, correction));
  PetscCall(CenterlineErrorMeasure(geometry, solution, after));
  PetscCall(MatMult(J, correction, solution));
  PetscCall(VecAYPX(solution, -1.0, residual));
  PetscCall(VecNorm(solution, NORM_2, &afterResidual));
  PetscCall(PetscPrintf(PETSC_COMM_WORLD, "BENCH coarse_error step=%" PetscInt_FMT " reference_rel=%.12g axial_before=%.12g axial_after=%.12g transverse_before=%.12g transverse_after=%.12g pressure_before=%.12g pressure_after=%.12g residual_before=%.12g residual_after=%.12g\n",
      step, (double)(rhsNorm ? referenceResidual / rhsNorm : referenceResidual), (double)before[0], (double)after[0], (double)before[1], (double)after[1], (double)before[2], (double)after[2], (double)beforeResidual, (double)afterResidual));
  PetscCall(VecDestroy(&correction));
  PetscCall(VecDestroy(&residual));
  PetscCall(VecDestroy(&ras));
  PetscCall(VecDestroy(&reference));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BenchReplaySystems(KSP ksp, DM dm, Vec solution, AppCtx *user)
{
  Vec rhs;
  PetscInt local, global;
  CenterlineErrorGeometry *geometry = NULL;

  PetscFunctionBegin;
  PetscCall(VecDuplicate(solution, &rhs));
  PetscCall(VecGetLocalSize(rhs, &local));
  PetscCall(VecGetSize(rhs, &global));
  PetscCall(KSPSetInitialGuessNonzero(ksp, PETSC_FALSE));
  if (user->benchErrorDir[0]) PetscCall(CenterlineErrorGeometryCreate(dm, user->benchErrorGraph, &geometry));
  for (PetscInt i = 0; i < user->benchSnapshotCount; ++i) {
    const PetscInt step = user->benchSnapshotSteps[i];
    PetscViewer viewer;
    Mat J;
    char layout[sizeof(user->benchFineLayout)];
    PetscReal metadata[3];
    PetscInt outlets;
    PetscLogDouble start, end;

    PetscCall(BenchOpenSnapshot(user, step, FILE_MODE_READ, &viewer));
    PetscCall(PetscViewerBinaryRead(viewer, layout, sizeof(layout), NULL, PETSC_CHAR));
    PetscCheck(!std::memcmp(layout, user->benchFineLayout, sizeof(layout)), PETSC_COMM_WORLD, PETSC_ERR_ARG_INCOMP, "Snapshot fine layout differs at step %" PetscInt_FMT, step);
    PetscCall(PetscViewerBinaryRead(viewer, metadata, 3, NULL, PETSC_REAL));
    PetscCall(PetscViewerBinaryRead(viewer, &outlets, 1, NULL, PETSC_INT));
    PetscCheck(outlets == (user->wk.stencil ? user->wk.n : 0), PETSC_COMM_WORLD, PETSC_ERR_ARG_INCOMP, "Snapshot Windkessel outlet count differs");
    if (outlets) PetscCall(PetscViewerBinaryRead(viewer, user->wk.tangent, outlets, NULL, PETSC_REAL));
    PetscCall(MatCreate(PETSC_COMM_WORLD, &J));
    PetscCall(MatSetSizes(J, local, local, global, global));
    PetscCall(MatSetType(J, MATAIJ));
    PetscCall(MatLoad(J, viewer));
    PetscCall(VecLoad(rhs, viewer));
    PetscCall(PetscViewerDestroy(&viewer));
    PetscCall(CenterlinePCSetTimeStep(user->centerlinePC, metadata[0], user->wk.tangent));
    PetscCall(KSPSetOperators(ksp, J, J));
    PetscCall(VecZeroEntries(solution));
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "BENCH snapshot_read step=%" PetscInt_FMT " t=%.17g shift=%.17g\n", step, (double)metadata[1], (double)metadata[2]));
    PetscCall(PetscTime(&start));
    if (geometry) PetscCall(BenchMeasureCoarse(dm, ksp, J, rhs, solution, step, user, geometry));
    else PetscCall(KSPSolve(ksp, rhs, solution));
    PetscCall(PetscTime(&end));
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "BENCH snapshot_solve step=%" PetscInt_FMT " wall_s=%.9f\n", step, (double)(end - start)));
    PetscCall(MatDestroy(&J));
  }
  PetscCall(VecDestroy(&rhs));
  PetscCall(CenterlineErrorGeometryDestroy(&geometry));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode SolveNS(DM dm, AppCtx *user)
{
  TS            ts;
  SNES          snes;
  Vec           u;
  VtkMonitorCtx vtkctx;
  PetscReal     dt;

  PetscFunctionBeginUser;
  PetscCall(TSCreate(PETSC_COMM_WORLD, &ts));
  user->ts = ts;
  PetscCall(DMSetApplicationContext(dm, user));
  PetscCall(DMPlexCreateClosureIndex(dm, NULL));
  PetscCall(DMCreateGlobalVector(dm, &u));
  PetscCall(VecSet(u, 0.0));
  if (user->dumpLayoutDir[0]) {
    PetscCall(DumpMeshLayout(dm, u, user->dumpLayoutDir));
    if (user->dumpRefVtu[0] && user->dumpRefCkpt[0]) {
      PetscViewer refview;
      PetscCall(PetscViewerBinaryOpen(PETSC_COMM_WORLD, user->dumpRefCkpt, FILE_MODE_READ, &refview));
      PetscCall(VecLoad(u, refview));
      PetscCall(PetscViewerDestroy(&refview));
      PetscCall(VtkViewSolution(u, user->dumpRefVtu, 1, 0.0));
      PetscCall(PetscPrintf(PETSC_COMM_WORLD, "LAYOUT reference VTU written to %s\n", user->dumpRefVtu));
    }
    PetscFunctionReturn(PETSC_SUCCESS);
  }

  PetscCall(TSSetDM(ts, dm));
  PetscCall(DMTSSetBoundaryLocal(dm, DMPlexTSComputeBoundary, user));
  PetscCall(DMTSSetIFunctionLocal(dm, LoggedIFunction, user));
  PetscCall(DMTSSetIJacobianLocal(dm, LoggedIJacobian, user));
  PetscCall(TSSetExactFinalTime(ts, TS_EXACTFINALTIME_STEPOVER));
  PetscCall(TSSetType(ts, TSBDF));
  PetscCall(TSBDFSetOrder(ts, 2));
  PetscCall(TSSetFromOptions(ts));
  /* -dt is the only application time-step option; apply after TSSetFromOptions so
     it is not overridden by -ts_time_step / deprecated -ts_dt. */
  if (user->dt > 0.0) {
    PetscDS     ds;
    PetscScalar constants[3];

    PetscCall(TSSetTimeStep(ts, user->dt));
    PetscCall(DMGetDS(dm, &ds));
    constants[0] = user->nu;
    constants[1] = user->hCell;
    constants[2] = user->dt;
    PetscCall(PetscDSSetConstants(ds, 3, constants));
  }
  PetscCall(TSGetTimeStep(ts, &dt));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)ts), "Time step dt = %g (TS + stabilization)\n", (double)dt));

  {
    KSP            ksp;
    PetscLogDouble now;

    PetscCall(PetscTime(&now));
    user->tSolve = now;
    user->tLast  = now;
    PetscCall(TSGetSNES(ts, &snes));
    PetscCall(SNESGetKSP(snes, &ksp));
    if (user->benchCycle>=0) PetscCall(BenchmarkCycleAttach(ksp,user->centerlinePC,user->benchCycle,&user->benchCyclePC));
    else if (user->centerlinePC) {
      PetscCall(CenterlinePCSetMultiplicative(user->centerlinePC, user->benchMultiplicative));
      PetscCall(CenterlinePCAttachKSP(user->centerlinePC, ksp));
    }
    PetscCheck(user->benchComposition != BENCH_COMPARE || user->centerlinePC, PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONGSTATE, "composition comparison needs a coarse space");
    if (user->benchPhase != BENCH_OFF) {
      PetscCall(KSPSetPreSolve(ksp, BenchLinearStart, user));
      PetscCall(KSPSetPostSolve(ksp, BenchLinearEnd, user));
    }
    if (user->benchPhase == BENCH_LINEAR) {
      if (user->benchReplay) PetscCall(BenchReplaySystems(ksp, dm, u, user));
      else PetscCall(BenchFrozenSystem(ts, ksp, dm, u, dt, user));
      PetscCall(VecDestroy(&u));
      PetscCall(TSDestroy(&ts));
      user->benchCyclePC=NULL;
      PetscFunctionReturn(PETSC_SUCCESS);
    }
    PetscCall(TSMonitorSet(ts, TSMonitorTimed, user, NULL));
    PetscCall(SNESMonitorSet(snes, SNESMonitorTimed, user, NULL));
    PetscCall(KSPMonitorSet(ksp, KSPMonitorTimed, user, NULL));
    PetscCall(InterpFELogAttach());
  }

  if (user->vtkMonitor) {
    PetscCall(VtkMonitorEnsureDir(user->vtkMonitorDir));
    PetscCall(TSGetSNES(ts, &snes));
    vtkctx.dm   = dm;
    vtkctx.snes = snes;
    PetscCall(PetscStrncpy(vtkctx.outdir, user->vtkMonitorDir, sizeof(vtkctx.outdir)));
    PetscCall(PetscStrncpy(vtkctx.prefix, user->vtkMonitorPrefix, sizeof(vtkctx.prefix)));
    vtkctx.kspInterval  = user->vtkMonitorKspInterval;
    vtkctx.snesInterval = user->vtkMonitorSnesInterval;
    vtkctx.tsInterval   = user->vtkMonitorTsInterval;
    PetscCall(TSMonitorSet(ts, TSMonitorWriteVTK, &vtkctx, NULL));
    if (vtkctx.snesInterval > 0) PetscCall(SNESMonitorSet(snes, SNESMonitorWriteVTK, &vtkctx, NULL));
    PetscCall(PetscPrintf(PetscObjectComm((PetscObject)ts), "VTU monitor: dir %s prefix \"%s\" (ts_XXXX.vtu + snes_XXXX_final.vtu), ts_interval %" PetscInt_FMT " snes_interval %" PetscInt_FMT "\n", vtkctx.outdir, vtkctx.prefix, vtkctx.tsInterval, vtkctx.snesInterval));
  }
  if (user->restartFrom[0]) {
    PetscViewer rv;
    PetscInt    rstep = 0, maxSteps = 0;
    PetscReal   rtime = 0.0;
    char        meta[PETSC_MAX_PATH_LEN];
    FILE       *fmeta;
    PetscBool   setMax = PETSC_FALSE;

    PetscCall(PetscViewerBinaryOpen(PETSC_COMM_WORLD, user->restartFrom, FILE_MODE_READ, &rv));
    PetscCall(VecLoad(u, rv));
    PetscCall(PetscViewerDestroy(&rv));
    PetscCall(EnsureLayoutFingerprint(user, u));
    PetscCall(PetscStrncpy(meta, user->restartFrom, sizeof(meta)));
    {
      char *p = std::strstr(meta, ".bin");
      if (p) PetscCall(PetscStrncpy(p, ".json", sizeof(meta) - (size_t)(p - meta)));
    }
    fmeta = std::fopen(meta, "r");
    if (fmeta) {
      char line[256] = "";
      if (std::fgets(line, sizeof(line), fmeta)) {
        int    js = 0;
        double jt = 0.0;
        if (std::sscanf(line, "{\"step\": %d, \"time\": %lf}", &js, &jt) == 2) {
          rstep = (PetscInt)js;
          rtime = (PetscReal)jt;
        }
        {
          const char *p = std::strstr(line, "\"fine_layout\": \"");
          if (p) {
            char   jl[17] = "";
            size_t n      = 0;
            p += std::strlen("\"fine_layout\": \"");
            while (p[n] && p[n] != '\"' && n < 16) n++;
            if (n == 16) {
              std::memcpy(jl, p, 16);
              PetscCheck(!jl[0] || !user->benchFineLayout[0] || !std::strcmp(jl, user->benchFineLayout), PETSC_COMM_WORLD,
                         PETSC_ERR_ARG_INCOMP,
                         "Checkpoint fine layout %s differs from this run's %s: restart requires the same rank count and mesh input", jl,
                         user->benchFineLayout);
            }
          }
        }
      }
      std::fclose(fmeta);
    }
    if (user->watchVtkDir[0]) {
      char dump[PETSC_MAX_PATH_LEN];
      PetscCall(VtkMonitorEnsureDir(user->watchVtkDir));
      PetscCall(PetscSNPrintf(dump, sizeof(dump), "%s/restart_%04" PetscInt_FMT ".vtu", user->watchVtkDir, rstep));
      PetscCall(VtkViewSolution(u, dump, rstep, rtime));
      PetscCall(PetscPrintf(PETSC_COMM_WORLD, "RESTART dump step=%" PetscInt_FMT " t=%g -> %s\n", rstep, (double)rtime, dump));
    }
    PetscCall(TSSetTime(ts, rtime));
    PetscCall(TSSetStepNumber(ts, rstep));
    PetscCall(PetscOptionsGetInt(NULL, NULL, "-ts_max_steps", &maxSteps, &setMax));
    if (setMax && maxSteps > rstep) PetscCall(TSSetMaxSteps(ts, maxSteps));
    PetscCall(PetscPrintf(PETSC_COMM_WORLD,
                          "RESTART %s step=%" PetscInt_FMT " t=%g (BDF history is not restored: the first step runs at order 1)\n",
                          user->restartFrom, rstep, (double)rtime));
  }
  if (user->vtkhdfFile[0]) {
    PetscCheck(user->checkpointDir[0], PETSC_COMM_WORLD, PETSC_ERR_USER, "-vtkhdf_file requires -checkpoint_dir");
    /* DMPlexInsertBoundaryValues inside the exporter needs the boundary-local hook. */
    PetscCall(DMTSSetBoundaryLocal(dm, DMPlexTSComputeBoundary, user));
    PetscCall(VtkhdfExportCheckpoints(dm, u, user->checkpointDir, user->vtkhdfFile));
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  if (WkEnabled(user) || user->checkpointDir[0] || user->watchFile[0]) PetscCall(TSSetPostStep(ts, CheckpointPostStep));
  if (user->benchPhase == BENCH_TRANSIENT) {
    TSConvergedReason reason;
    PetscInt steps, rejected, newton, linear;
    PetscReal t, solutionNorm;
    PetscLogDouble start, end;

    PetscCall(TSSetErrorIfStepFails(ts, PETSC_FALSE));
    PetscCall(PetscTime(&start));
    PetscCall(TSSolve(ts, u));
    PetscCall(PetscTime(&end));
    PetscCall(TSGetConvergedReason(ts, &reason));
    PetscCall(TSGetStepNumber(ts, &steps));
    PetscCall(TSGetStepRejections(ts, &rejected));
    PetscCall(TSGetSNESIterations(ts, &newton));
    PetscCall(TSGetKSPIterations(ts, &linear));
    PetscCall(TSGetTime(ts, &t));
    PetscCall(VecNorm(u, NORM_2, &solutionNorm));
    if (reason <= 0) user->benchFailed = PETSC_TRUE;
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "BENCH transient reason=%s accepted=%" PetscInt_FMT " rejected=%" PetscInt_FMT " newton_iterations=%" PetscInt_FMT " linear_iterations=%" PetscInt_FMT " time=%.17g solution_norm=%.17g wall_s=%.9f\n",
        TSConvergedReasons[reason], steps, rejected, newton, linear, (double)t, (double)solutionNorm, (double)(end - start)));
  } else PetscCall(TSSolve(ts, u));
  PetscCall(PetscObjectSetName((PetscObject)u, "Solution"));
  PetscCall(VecViewFromOptions(u, NULL, "-sol_vec_view"));
  PetscCall(VecDestroy(&u));
  PetscCall(TSDestroy(&ts));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BenchCountOwnedCells(DM dm, PetscInt *count)
{
  IS cells;
  const PetscInt *numbers;
  PetscInt local = 0, size;
  PetscFunctionBegin;
  PetscCall(DMPlexGetCellNumbering(dm, &cells));
  PetscCall(ISGetLocalSize(cells, &size));
  PetscCall(ISGetIndices(cells, &numbers));
  for (PetscInt i = 0; i < size; ++i) local += numbers[i] >= 0;
  PetscCall(ISRestoreIndices(cells, &numbers));
  PetscCallMPI(MPIU_Allreduce(&local, count, 1, MPIU_INT, MPI_SUM, PetscObjectComm((PetscObject)dm)));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BenchMeshSignature(DM fine, DM coarse, AppCtx *user)
{
  MPI_Comm comm = PetscObjectComm((PetscObject)fine);
  PetscMPIInt rank;
  PetscInt fineCells, coarseCells = 0, coarseDofs = 0, dofs, ncoord, cStart, cEnd;
  Vec global, coordinates;
  const PetscScalar *xyz;
  unsigned long long hash = 14695981039346656037ULL, combined;
  const auto update = [&hash](const void *data, size_t bytes) {
    const auto *p = static_cast<const unsigned char *>(data);
    for (size_t i = 0; i < bytes; ++i) hash = (hash ^ p[i]) * 1099511628211ULL;
  };

  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  update(&rank, sizeof(rank));
  PetscCall(BenchCountOwnedCells(fine, &fineCells));
  if (coarse) {
    PetscCall(BenchCountOwnedCells(coarse, &coarseCells));
    PetscCheck(coarseCells > 0 && coarseCells < fineCells, comm, PETSC_ERR_ARG_SIZ, "invalid coarse cell count %" PetscInt_FMT " for fine mesh with %" PetscInt_FMT " cells", coarseCells, fineCells);
    PetscCall(DMGetGlobalVector(coarse, &global));
    PetscCall(VecGetSize(global, &coarseDofs));
    PetscCall(DMRestoreGlobalVector(coarse, &global));
  }
  PetscCall(DMGetGlobalVector(fine, &global));
  PetscCall(VecGetSize(global, &dofs));
  PetscCall(DMRestoreGlobalVector(fine, &global));
  PetscCall(DMGetCoordinatesLocal(fine, &coordinates));
  PetscCall(VecGetLocalSize(coordinates, &ncoord));
  PetscCall(VecGetArrayRead(coordinates, &xyz));
  update(xyz, ncoord * sizeof(*xyz));
  PetscCall(VecRestoreArrayRead(coordinates, &xyz));
  PetscCall(DMPlexGetHeightStratum(fine, 0, &cStart, &cEnd));
  for (PetscInt c = cStart; c < cEnd; ++c) {
    PetscInt size;
    const PetscInt *cone;
    PetscCall(DMPlexGetConeSize(fine, c, &size));
    PetscCall(DMPlexGetCone(fine, c, &cone));
    update(&size, sizeof(size));
    update(cone, size * sizeof(*cone));
  }
  PetscCallMPI(MPI_Allreduce(&hash, &combined, 1, MPI_UNSIGNED_LONG_LONG, MPI_BXOR, comm));
  PetscCall(PetscSNPrintf(user->benchFineLayout, sizeof(user->benchFineLayout), "%016llx", combined));
  PetscCall(PetscPrintf(comm, "BENCH mesh fine_cells=%" PetscInt_FMT " fine_dofs=%" PetscInt_FMT " coarse_cells=%" PetscInt_FMT " coarse_dofs=%" PetscInt_FMT " fine_layout=%016llx\n", fineCells, dofs, coarseCells, coarseDofs, combined));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode Run(int *status)
{
  AppCtx user;
  DM     dm;
  PetscLogDouble start, ready, constructionStart = 0.0;
  BcConfig       boundary;
  const char    *bcSourceMesh;
  PetscBool      audit = PETSC_FALSE;

  PetscFunctionBegin;
  PetscCall(PetscMemzero(&user, sizeof(user)));
  PetscCall(BcConfigFromOptions(PETSC_COMM_WORLD, PETSC_TRUE, &boundary, &user.boundary, &audit));
  PetscCall(ProcessOptions(&user));
  PetscCall(PetscTime(&start));
  PetscCheck(user.meshfile[0], PETSC_COMM_WORLD, PETSC_ERR_USER, "Must provide -mesh <mesh file>");
  bcSourceMesh = user.bcSourceMesh[0] ? user.bcSourceMesh : user.meshfile;
  if (user.bcSourceMesh[0] || user.benchPhase != BENCH_OFF) PetscCall(PetscPrintf(PETSC_COMM_WORLD, "Mesh inputs: topology=%s bc_source=%s bc_source_default=%d\n", user.meshfile, bcSourceMesh, (int)!user.bcSourceMesh[0]));

  PetscCall(BcDataCreate(PETSC_COMM_WORLD, &user.bc));
  if (user.benchPhase != BENCH_OFF) PetscCall(PetscTime(&constructionStart));
  PetscCall(BcDataReadExodus(PETSC_COMM_WORLD, bcSourceMesh, user.bc, user.boundary));
  if (user.benchPhase != BENCH_OFF) {
    PetscCall(BenchmarkConstructionStage(PETSC_COMM_WORLD, "bc_exodus_read_broadcast_index_combined", "root_read_allocation_broadcast_local_index", constructionStart));
    PetscCall(PetscTime(&constructionStart));
  }
  user.bc->inletScale  = user.inletScale;
  PetscCall(BcDataLoadTimeTables(PETSC_COMM_WORLD, user.bc, user.boundary, (PetscBool)(user.physics == PHYS_STEADY_NS)));
  if (user.benchPhase != BENCH_OFF) PetscCall(BenchmarkConstructionStage(PETSC_COMM_WORLD, "bc_time_tables_combined", "load_broadcast_tables", constructionStart));
  if (audit) {
    PetscCall(BcDataAudit(PETSC_COMM_WORLD, bcSourceMesh, user.bc));
    PetscCall(WkAudit(PETSC_COMM_WORLD, &user));
    PetscCall(BcDataDestroy(&user.bc));
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  g_app = &user;

  PetscCall(CreateMesh(PETSC_COMM_WORLD, &user, &dm));
  PetscCall(DMSetApplicationContext(dm, &user));
  if (user.meshCoarsenOnly) {
    PetscCall(DMDestroy(&dm));
    PetscCall(BcDataDestroy(&user.bc));
    g_app = NULL;
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  if (user.benchPhase != BENCH_OFF) PetscCall(PetscTime(&constructionStart));
  PetscCall(SetupDiscretization(dm, &user));
  if (user.benchPhase != BENCH_OFF) PetscCall(BenchmarkConstructionStage(PETSC_COMM_WORLD, "discretization_boundaries_combined", "fe_ds_boundary_setup", constructionStart));
  if (user.meshInterpProbe) {
    DM  coarse = NULL;
    Mat I = NULL;

    PetscCall(DMGetCoarseDM(dm, &coarse));
    PetscCheck(coarse, PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONGSTATE, "-mesh_interp_probe needs a coarse DM");
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "interp_probe: MeshCreateInterpolation ...\n"));
    PetscCall(MeshCreateInterpolation(coarse, dm, &I, NULL));
    {
      PetscInt m, n, M, N;

      PetscCall(MatGetSize(I, &M, &N));
      PetscCall(MatGetLocalSize(I, &m, &n));
      PetscCall(PetscPrintf(PETSC_COMM_WORLD, "interp_probe: interpolation OK  P is fine x coarse = %" PetscInt_FMT " x %" PetscInt_FMT " (global unconstrained dofs; wall/inlet velocity omitted)  local %" PetscInt_FMT " x %" PetscInt_FMT "\n", M, N, m, n));
    }
    PetscCall(InterpProbeTransfer(dm, coarse, I, &user));
    if (user.ddconfTransferCheck) PetscCall(DdconfTransferCheck(dm, coarse, I, &user));
    PetscCall(PetscViewerFlush(PETSC_VIEWER_STDOUT_WORLD));
    PetscCall(MatDestroy(&I));
    PetscCall(WkDestroy(&user.wk));
    PetscCall(DMDestroy(&dm));
    PetscCall(BcDataDestroy(&user.bc));
    g_app = NULL;
    *status = user.benchFailed ? 2 : 0;
    PetscFunctionReturn(PETSC_SUCCESS);
  }

  if (user.benchPhase != BENCH_MESH) PetscCall(WkBuildStencils(dm, &user));
  if (user.benchPhase != BENCH_OFF) {
    DM coarse;
    PetscCall(DMGetCoarseDM(dm, &coarse));
    PetscCall(BenchMeshSignature(dm, coarse, &user));
    PetscCheck(!coarse || user.benchCycle<0 || user.benchCycle>1,PETSC_COMM_WORLD,PETSC_ERR_ARG_INCOMP,"Local-only cycle found an unexpected coarse DM");
    if (coarse && user.benchPhase != BENCH_MESH) PetscCall(CoarseMeshPCCreate(dm, coarse, &user.centerlinePC));
  }
  if (user.centerlineFile[0] && user.benchPhase != BENCH_MESH) {
    PetscCheck(!user.centerlinePC, PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONG, "cannot combine a 3D coarse mesh and centerline coarse operator");
    if (user.wk.stencil) WkUpdateTangents(&user.wk, user.dt, 1.0 / user.dt);
    /* Match the fine Jacobian: use the RC tangent for consistent traction,
       or zero for the legacy frozen-traction linearization. */
    PetscCall(CenterlinePCCreate(PETSC_COMM_WORLD, user.centerlineFile, user.nu, user.dt, user.wk.stencil ? user.wk.n : 0, user.wk.tangent, &user.centerlinePC));
    PetscCall(CenterlinePCSetupTransfer(user.centerlinePC, dm));
    if (user.centerlineSetupOnly) {
      PetscCall(CenterlinePCDestroy(&user.centerlinePC));
      PetscCall(WkDestroy(&user.wk));
      PetscCall(DMDestroy(&dm));
      PetscCall(BcDataDestroy(&user.bc));
      g_app = NULL;
      PetscFunctionReturn(PETSC_SUCCESS);
    }
  }

  if (user.benchPhase != BENCH_OFF) {
    PetscCall(PetscTime(&ready));
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "BENCH ready setup_s=%.9f\n", (double)(ready - start)));
    PetscCall(BenchmarkMemory(PETSC_COMM_WORLD,"ready"));
  }
  if (user.benchPhase != BENCH_SETUP && user.benchPhase != BENCH_MESH) {
    if (user.physics == PHYS_NS) PetscCall(SolveNS(dm, &user));
    else PetscCall(SolveSteadyFEM(dm, &user, "Steady NS"));
  }

  if (user.benchPhase != BENCH_OFF) PetscCall(BenchmarkMemory(PETSC_COMM_WORLD,"complete"));
  PetscCall(CenterlinePCDestroy(&user.centerlinePC));
  PetscCall(WkDestroy(&user.wk));
  PetscCall(DMDestroy(&dm));
  PetscCall(BcDataDestroy(&user.bc));
  g_app = NULL;
  *status = user.benchFailed ? 2 : 0;
  PetscFunctionReturn(PETSC_SUCCESS);
}

int main(int argc, char **argv)
{
  int status = 0;

  PetscFunctionBeginUser;
  PetscCall(PetscInitialize(&argc, &argv, NULL, help));
  PetscCall(CheckRetiredOptions(PETSC_COMM_WORLD, PETSC_TRUE));
  PetscCall(ConfigureOptionsFile(PETSC_COMM_WORLD));
  PetscCall(Run(&status));
  PetscCall(PetscFinalize());
  return status;
}
