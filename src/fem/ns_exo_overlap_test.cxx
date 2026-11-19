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

#include <algorithm>
#include <cctype>
#include <cstring>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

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
  PetscBool exists = PETSC_FALSE;

  PetscFunctionBegin;
  PetscCall(PetscTestDirectory(dir, 'w', &exists));
  if (!exists) PetscCall(PetscMkdir(dir));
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
  PetscReal  pv;
  PetscReal *Rp, *Rd, *C, *L, *Pv;
  PetscReal *area, *centroid, *navg;
  PetscReal *Q, *dQdt, *P, *Pd;
  PetscReal *Pd_commit, *Pd_commit_prev;
  WkStencil *stencil;
  PetscReal *tangent;
} WkOutlet;

typedef struct {
  PetscInt   ncells;
  PetscInt   cStart;
  PetscReal *volume;
  PetscReal *G;
} StabCellMetrics;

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
  WkOutlet            wk;
  TS                  ts;
  PetscReal           nu;
  PetscReal           Reynolds;
  PetscReal           dt;
  PetscReal           inletScale;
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
  PetscLogDouble benchKspStart;
  PetscInt       benchKspCount;
  PetscBool      benchFailed;
  char           benchSnapshotDir[PETSC_MAX_PATH_LEN], benchFineLayout[17];
  PetscInt       benchSnapshotSteps[16], benchSnapshotCount, benchLastSnapshot;
  PetscReal      benchJacobianTime, benchJacobianShift;
  PetscBool      benchReplay;
  char           benchErrorDir[PETSC_MAX_PATH_LEN], benchErrorGraph[PETSC_MAX_PATH_LEN];
} AppCtx;

static AppCtx *g_app = NULL;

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

static PetscErrorCode WkAddOutletJacobian(WkOutlet *wk, Mat J)
{
  std::vector<PetscScalar> values;

  PetscFunctionBegin;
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
  PetscCall(MatAssemblyBegin(J, MAT_FINAL_ASSEMBLY));
  PetscCall(MatAssemblyEnd(J, MAT_FINAL_ASSEMBLY));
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

static void f0_steady_ns_u(PetscInt dim, PetscInt, PetscInt, const PetscInt uOff[], const PetscInt[], const PetscScalar u[], const PetscScalar[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, const PetscReal[], PetscInt, const PetscScalar[], PetscScalar f0[])
{
  const PetscInt Ncomp = dim;
  PetscInt       c, d;

  for (c = 0; c < Ncomp; ++c) {
    for (d = 0; d < dim; ++d) f0[c] += u[uOff[0] + d] * u_x[c * dim + d];
  }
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

static PetscErrorCode StabDestroyMetrics(PetscCtxRt ctx)
{
  auto **context = static_cast<void **>(ctx);
  auto  *m = static_cast<StabCellMetrics *>(*context);

  PetscFunctionBegin;
  if (m) {
    PetscCall(PetscFree2(m->volume, m->G));
    PetscCall(PetscFree(m));
    *context = NULL;
  }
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
  StabCellMetrics *m = NULL;
  PetscContainer   container = NULL;
  PetscInt         cStart, cEnd, c, dim;
  PetscReal        cellScale;

  PetscFunctionBegin;
  PetscCall(PetscObjectQuery((PetscObject)dm, "stab_metrics", (PetscObject *)&container));
  if (container) PetscFunctionReturn(PETSC_SUCCESS);

  PetscCall(DMGetDimension(dm, &dim));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  cellScale = PetscPowReal(2.0, (PetscReal)dim);
  PetscCall(PetscNew(&m));
  m->cStart = cStart;
  m->ncells = PetscMax(0, cEnd - cStart);
  PetscCall(PetscMalloc2(m->ncells, &m->volume, m->ncells * dim * dim, &m->G));
  for (c = cStart; c < cEnd; ++c) {
    PetscReal v0[3], J[9], invJ[9], detJ;
    PetscInt  idx = c - cStart;

    PetscCall(StabComputeMetricCell(dm, c, dim, &m->G[idx * dim * dim]));
    PetscCall(DMPlexComputeCellGeometryAffineFEM(dm, c, v0, J, invJ, &detJ));
    m->volume[idx] = detJ * cellScale;
  }
  PetscCall(PetscContainerCreate(PETSC_COMM_SELF, &container));
  PetscCall(PetscContainerSetPointer(container, m));
  PetscCall(PetscContainerSetCtxDestroy(container, StabDestroyMetrics));
  PetscCall(PetscObjectCompose((PetscObject)dm, "stab_metrics", (PetscObject)container));
  PetscCall(PetscContainerDestroy(&container));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "Precomputed element metric tensors for %" PetscInt_FMT " cells\n", m->ncells));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static void StabIsotropicMetric(PetscInt dim, PetscReal h, PetscReal G[])
{
  PetscInt c;

  for (c = 0; c < dim * dim; ++c) G[c] = 0.0;
  for (c = 0; c < dim; ++c) G[c * dim + c] = 1.0 / (h * h);
}

// PetscDS passes cell volume in constants[numConstants + 2] during integration
static void StabLookupMetric(PetscInt dim, PetscInt numConstants, const PetscScalar constants[], DM dm, PetscReal G[])
{
  static thread_local PetscReal lastVol = -1.0;
  static thread_local PetscReal lastG[9];
  PetscReal                     vol, h, tol;
  PetscInt                      c, i;

  if (dm && numConstants >= 3) {
    PetscContainer   container = NULL;
    StabCellMetrics *m           = NULL;

    vol = PetscRealPart(constants[numConstants + 2]);
    if (vol == lastVol) {
      for (i = 0; i < dim * dim; ++i) G[i] = lastG[i];
      return;
    }
    PetscObjectQuery((PetscObject)dm, "stab_metrics", (PetscObject *)&container);
    if (container) {
      PetscContainerGetPointer(container, (void **)&m);
      if (m) {
        tol = 1.0e-10 * PetscMax(vol, 1.0);
        for (c = 0; c < m->ncells; ++c) {
          if (PetscAbsReal(m->volume[c] - vol) <= tol) {
            for (i = 0; i < dim * dim; ++i) {
              G[i]    = m->G[c * dim * dim + i];
              lastG[i] = G[i];
            }
            lastVol = vol;
            return;
          }
        }
      }
    }
  }
  h = (numConstants > 1) ? PetscRealPart(constants[1]) : 1.0;
  StabIsotropicMetric(dim, h, G);
  lastVol = -1.0;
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

static void StabUpdateState(PetscInt dim, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], PetscInt numConstants, const PetscScalar constants[], StabState *stab)
{
  const PetscReal nu = PetscRealPart(constants[0]);
  const PetscReal dt = (numConstants > 2) ? PetscRealPart(constants[2]) : 0.01;
  PetscInt        c;

  StabLookupMetric(dim, numConstants, constants, g_app ? g_app->dm : NULL, stab->G);
  for (c = 0; c < dim; ++c) stab->vel[c] = u[uOff[0] + c];
  stab->transient = (g_app && g_app->physics == PHYS_NS);
  stab->tau_m     = ComputeTauM(dim, stab->vel, nu, stab->G, stab->transient, dt);
  stab->tau_c     = ComputeTauC(dim, stab->tau_m, stab->G);
  StabComputeTauDeriv(dim, stab);
  StabComputeMomentumResidual(dim, uOff, uOff_x, u, u_t, u_x, stab->transient, stab->R);
}

// SUPG: tau_m * R_m · (u·∇v)
static void f1_stab_momentum_u(PetscInt dim, PetscInt, PetscInt, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar f1[])
{
  StabState stab;
  PetscInt  c, d;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, numConstants, constants, &stab);
  for (c = 0; c < dim; ++c) {
    for (d = 0; d < dim; ++d) f1[c * dim + d] += stab.tau_m * stab.R[c] * PetscRealPart(stab.vel[d]);
  }
}

// PSPG: tau_m * R_m · ∇q
static void f1_stab_continuity_p(PetscInt dim, PetscInt, PetscInt, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar f1[])
{
  StabState stab;
  PetscInt  d;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, numConstants, constants, &stab);
  for (d = 0; d < dim; ++d) f1[d] += stab.tau_m * stab.R[d];
}

// Grad-div: tau_c * (∇·u) * (∇·v)
static void f1_stab_graddiv_u(PetscInt dim, PetscInt, PetscInt, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar f1[])
{
  StabState stab;
  PetscReal div_u = 0.0;
  PetscInt  c, d;

  StabUpdateState(dim, uOff, uOff_x, u, NULL, u_x, numConstants, constants, &stab);
  for (d = 0; d < dim; ++d) div_u += PetscRealPart(u_x[uOff_x[0] + d * dim + d]);
  for (c = 0; c < dim; ++c) f1[c * dim + c] += stab.tau_c * div_u;
}

// Stabilization residuals live in f1 (∫ ∇v : f1), so their Jacobian is g2=∂f1/∂u and g3=∂f1/∂∇u.
// g2[(fc*NcJ+gc)*dim+df]  ->  ∂v_fc/∂x_df * (·) * δu_gc
// g3[((fc*NcJ+gc)*dim+df)*dim+dg] -> ∂v_fc/∂x_df * (·) * ∂(δu_gc)/∂x_dg
static void g2_stab_uu(PetscInt dim, PetscInt, PetscInt, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal u_tShift, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar g2[])
{
  StabState stab;
  PetscInt  c, d, g;
  PetscBool freeze = (g_app && g_app->stabFreezeTau) ? PETSC_TRUE : PETSC_FALSE;
  PetscReal div_u  = 0.0;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, numConstants, constants, &stab);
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

static void g3_stab_uu(PetscInt dim, PetscInt, PetscInt, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar g3[])
{
  StabState stab;
  PetscInt  c, d, e, g;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, numConstants, constants, &stab);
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
static void g3_stab_up(PetscInt dim, PetscInt, PetscInt, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar g3[])
{
  StabState stab;
  PetscInt  c, d;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, numConstants, constants, &stab);
  for (c = 0; c < dim; ++c) {
    for (d = 0; d < dim; ++d) g3[(c * dim + d) * dim + c] += stab.tau_m * PetscRealPart(stab.vel[d]);
  }
}

static void g2_stab_pu(PetscInt dim, PetscInt, PetscInt, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal u_tShift, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar g2[])
{
  StabState stab;
  PetscInt  d, g;
  PetscBool freeze = (g_app && g_app->stabFreezeTau) ? PETSC_TRUE : PETSC_FALSE;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, numConstants, constants, &stab);
  for (d = 0; d < dim; ++d) {
    for (g = 0; g < dim; ++g) {
      g2[g * dim + d] += stab.tau_m * PetscRealPart(u_x[uOff_x[0] + d * dim + g]);
      if (!freeze) g2[g * dim + d] += stab.dtau_m[g] * stab.R[d];
    }
    g2[d * dim + d] += stab.tau_m * u_tShift;
  }
}

/* PSPG: tau_m (u·∇ δu_d) on ∇q */
static void g3_stab_pu(PetscInt dim, PetscInt, PetscInt, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar g3[])
{
  StabState stab;
  PetscInt  d, e;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, numConstants, constants, &stab);
  for (d = 0; d < dim; ++d) {
    for (e = 0; e < dim; ++e) g3[(d * dim + d) * dim + e] += stab.tau_m * PetscRealPart(stab.vel[e]);
  }
}

/* PSPG: tau_m ∇q · ∇δp */
static void g3_stab_pp(PetscInt dim, PetscInt, PetscInt, const PetscInt uOff[], const PetscInt uOff_x[], const PetscScalar u[], const PetscScalar u_t[], const PetscScalar u_x[], const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], PetscReal, PetscReal, const PetscReal[], PetscInt numConstants, const PetscScalar constants[], PetscScalar g3[])
{
  StabState stab;
  PetscInt  d;

  StabUpdateState(dim, uOff, uOff_x, u, u_t, u_x, numConstants, constants, &stab);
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
  user->nu                  = 1.0;
  user->Reynolds            = 100.0;
  user->dt                  = 0.01;
  user->inletScale          = 1.0;
  user->hCell               = 1.0;
  user->stabilization       = PETSC_TRUE;
  user->stabFreezeTau       = PETSC_FALSE;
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
  user->meshCoarseFile[0]   = '\0';
  user->centerlineFile[0]   = '\0';
  user->centerlineSetupOnly = PETSC_FALSE;
  user->centerlinePC        = NULL;
  PetscCall(PetscStrncpy(user->vtkMonitorDir, "vtk_ksp", sizeof(user->vtkMonitorDir)));
  user->vtkMonitorPrefix[0] = '\0';
  user->meshHierarchyVtkDir[0] = '\0';

  PetscOptionsBegin(PETSC_COMM_WORLD, "", "Exodus NS Options", "DMPLEX");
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
  PetscCall(PetscOptionsString("-mesh", "Exodus mesh filename", "ns_exo.cxx", user->meshfile, user->meshfile, sizeof(user->meshfile), NULL));
  PetscCall(PetscOptionsString("-bench_snapshot_dir", "Directory for recorded Newton systems", NULL, user->benchSnapshotDir, user->benchSnapshotDir, sizeof(user->benchSnapshotDir), NULL));
  user->benchSnapshotCount = PETSC_STATIC_ARRAY_LENGTH(user->benchSnapshotSteps);
  {
    PetscBool setSteps;

    PetscCall(PetscOptionsIntArray("-bench_snapshot_steps", "Zero-based time-step indices to record or replay", NULL, user->benchSnapshotSteps, &user->benchSnapshotCount, &setSteps));
    if (!setSteps) user->benchSnapshotCount = 0;
  }
  PetscCheck(!user->benchSnapshotCount || user->benchSnapshotDir[0], PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONG, "-bench_snapshot_steps requires -bench_snapshot_dir");
  PetscCall(PetscOptionsBool("-bench_replay", "Replay recorded Newton systems in the linear phase", NULL, user->benchReplay, &user->benchReplay, NULL));
  PetscCall(PetscOptionsString("-bench_error_dir", "Write or read shared reference and RAS vectors", NULL, user->benchErrorDir, user->benchErrorDir, sizeof(user->benchErrorDir), NULL));
  PetscCall(PetscOptionsString("-bench_error_graph", "Graph used for the common error decomposition", NULL, user->benchErrorGraph, user->benchErrorGraph, sizeof(user->benchErrorGraph), NULL));
  PetscCheck(!user->benchErrorDir[0] || (user->benchReplay && user->benchErrorGraph[0]), PETSC_COMM_WORLD, PETSC_ERR_USER, "Error decomposition requires snapshot replay and a measurement graph");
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
  PetscCall(PetscOptionsBool("-outlet_wk_consistent_jacobian", "Assemble the Windkessel tangent for transient P1 or P2 velocity (automatic for P1 RCR and RCRL)", NULL, user->wkConsistentJacobian, &user->wkConsistentJacobian, &user->wkConsistentJacobianSet));
  PetscCall(PetscOptionsBool("-check_jacobian_direction", "Check the first assembled Jacobian by a directional finite difference", NULL, user->checkJacobianDirection, &user->checkJacobianDirection, NULL));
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
  for (i = 0; i < npts; ++i) {
    PetscBool fineGhost = (vStart + i >= fpS && vStart + i < fpE) ? (PetscBool)fineLeaf[vStart + i - fpS] : PETSC_FALSE;
    PetscBool outside = PETSC_FALSE;
    PetscInt  cell = (i < nLocated && found) ? found[i].index : DMLOCATEPOINT_POINT_NOT_FOUND, d;

    if (fineGhost) ++nGhost;
    else ++nOwned;
    for (d = 0; d < dim; ++d) {
      PetscReal x = PetscRealPart(pV[i * dim + d]);

      if (x < gmin[d] || x > gmax[d]) outside = PETSC_TRUE;
    }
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
  PetscCall(PetscPrintf(comm, "  Locate comm=%s, remoteHits=%" PetscInt_FMT " (must be 0; interpolator is local NEAREST)\n", (result == MPI_IDENT || result == MPI_CONGRUENT) ? "SELF" : "NOT_SELF", gRemote));
  PetscCall(PetscPrintf(comm, "  locate owned verts %" PetscInt_FMT ": inCoarseOwned %" PetscInt_FMT " inCoarseHalo %" PetscInt_FMT " bboxSnap %" PetscInt_FMT " NOT_FOUND %" PetscInt_FMT "  hitOwnedFrac %g\n", gOwned, goInOwn, goInHalo, goSnap, goMiss, gOwned ? (double)goInOwn / (double)gOwned : 0.0));
  PetscCall(PetscPrintf(comm, "  locate ghost verts %" PetscInt_FMT ": inCoarseOwned %" PetscInt_FMT " inCoarseHalo %" PetscInt_FMT " bboxSnap %" PetscInt_FMT " NOT_FOUND %" PetscInt_FMT "\n", gGhost, ggInOwn, ggInHalo, ggSnap, ggMiss));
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
      target = (l == 0) ? user->meshFineOverlap : user->meshCoarseOverlap;
      PetscCall(ApplyOverlapToLevel(&levels[l], target, (PetscBool)(l == 0), dm));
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
  PetscCall(WrapLocateOnFine(fine, centroids, ncells, dim, cand, nCand, DM_POINTLOCATION_NONE, isLeaf, pStart, cStart, cEnd, sentinel, localOwner));
  PetscCall(PetscTime(&t1));
  PetscCall(PetscSynchronizedPrintf(comm, "  wrap centroid NONE rank %d bboxCand %" PetscInt_FMT "/%" PetscInt_FMT " locate %.1fs\n", (int)rank, nCand, ncells, (double)(t1 - t0)));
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

static PetscErrorCode WrapMajorityOwners(DM coarse, const PetscReal *allCoords, const PetscInt *recvcounts, PetscInt ntot, PetscInt dim, PetscMPIInt size, const PetscInt *centOwner, PetscInt *owner, PetscInt *nW, PetscInt *nRe, PetscInt *nMulti, PetscInt *nMiss)
{
  Vec                pointVec = NULL;
  PetscSF            cellSF   = NULL;
  const PetscSFNode *found    = NULL;
  PetscInt          *votes, nLocated = 0, cStart, cEnd, ncells, c, p, r, w = 0, re = 0, multi = 0, miss = 0;
  PetscScalar       *buf = NULL;

  PetscFunctionBegin;
  PetscCall(DMPlexGetHeightStratum(coarse, 0, &cStart, &cEnd));
  ncells = cEnd - cStart;
  PetscCall(PetscCalloc1(ncells * (PetscInt)size, &votes));
  PetscCall(WrapMarkHash(coarse));
  if (ntot > 0) {
    const PetscInt *ilocal = NULL;
    PetscInt        i, *pref;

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
      PetscInt cell, voter = -1;
      PetscInt pt = ilocal ? ilocal[i] : i;

      cell = found[i].index;
      if (pt < 0 || pt >= ntot || cell < cStart || cell >= cEnd) {
        ++miss;
        continue;
      }
      for (r = 0; r < size; ++r) {
        if (pt < pref[r + 1]) {
          voter = r;
          break;
        }
      }
      if (voter < 0) {
        ++miss;
        continue;
      }
      votes[(cell - cStart) * (PetscInt)size + voter] += 1;
    }
    PetscCall(PetscFree(pref));
    PetscCall(PetscSFDestroy(&cellSF));
    PetscCall(VecDestroy(&pointVec));
  }
  for (c = 0; c < ncells; ++c) {
    PetscInt best = centOwner[c], bestv = 0, nz = 0;

    for (r = 0; r < size; ++r) {
      PetscInt v = votes[c * (PetscInt)size + r];

      if (v > 0) ++nz;
      if (v > bestv || (v == bestv && v > 0 && r < best)) {
        bestv = v;
        best  = r;
      }
    }
    if (bestv > 0) {
      ++w;
      if (nz > 1) ++multi;
      if (best != centOwner[c]) ++re;
      owner[c] = best;
    } else owner[c] = centOwner[c];
  }
  PetscCall(PetscFree(votes));
  *nW     = w;
  *nRe    = re;
  *nMulti = multi;
  *nMiss  = miss;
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
  PetscCall(WrapCollectIfaceCoords(levels[0], &localXY, &nlocal));
  nlIface = nlocal;
  PetscCall(WrapGatherReals(comm, localXY, nlocal, dim, &allXY, &recvcounts, &displs, &ntot));
  if (!rank) {
    DM localCoarse;

    PetscCall(MeshCopyRoot(coarse, PETSC_COMM_SELF, &localCoarse));
    PetscCall(WrapMajorityOwners(localCoarse, allXY, recvcounts, ntot, dim, size, centOwner, owner, &nW, &nRe, &nMulti, &nMiss));
    PetscCall(DMDestroy(&localCoarse));
  }
  PetscCallMPI(MPI_Bcast(owner, (PetscMPIInt)ncells, MPIU_INT, 0, comm));
  PetscCallMPI(MPI_Bcast(&nW, 1, MPIU_INT, 0, comm));
  PetscCallMPI(MPI_Bcast(&nRe, 1, MPIU_INT, 0, comm));
  PetscCallMPI(MPI_Bcast(&nMulti, 1, MPIU_INT, 0, comm));
  PetscCallMPI(MPI_Bcast(&nMiss, 1, MPIU_INT, 0, comm));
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

static PetscErrorCode CreateMesh(MPI_Comm comm, AppCtx *user, DM *dm)
{
  char      ovl[16];
  PetscBool coarseParmetis = PETSC_FALSE, wrap = PETSC_FALSE, haveCoarseFile = PETSC_FALSE;
  PetscInt  initOvl;
  PetscLogDouble start, fineReady, coarseReady, overlapReady;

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
  PetscCall(DMCreate(comm, dm));
  PetscCall(DMSetType(*dm, DMPLEX));
  if (user->meshCoarsenSerialFirst) PetscCall(DMPlexDistributeSetDefault(*dm, PETSC_FALSE));
  if (user->meshfile[0]) PetscCall(PetscOptionsSetValue(NULL, "-dm_plex_filename", user->meshfile));
  PetscCall(DMSetFromOptions(*dm));
  PetscCall(DMSetUp(*dm));
  PetscCall(DMGetCoordinatesLocalSetUp(*dm));
  PetscCall(PetscTime(&fineReady));
  if (user->parmmgCoarsenLevels && !haveCoarseFile) PetscCall(CoarsenMeshParMMG(*dm, user->parmmgCoarsenLevels, user->work6Coarsening));
  if (haveCoarseFile) PetscCall(LoadCoarseMeshFile(comm, user->meshCoarseFile, *dm));
  PetscCall(PetscTime(&coarseReady));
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
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode SetupBoundaries(DM dm, AppCtx *user)
{
  PetscDS       ds;
  PetscWeakForm wf;
  DMLabel       label;
  PetscInt      bd, i;
  PetscScalar   constants[3];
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
  PetscCall(PetscDSSetConstants(ds, 3, constants));

  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "Face Sets: num_inlets=%" PetscInt_FMT " num_walls=%" PetscInt_FMT " num_outlets=%" PetscInt_FMT "\n", bc->numInlets, bc->numWalls, bc->numOutlets));
  for (i = 0; i < bc->numInlets; ++i) {
    char bname[64];
    PetscCall(PetscSNPrintf(bname, sizeof(bname), "inlet%" PetscInt_FMT, bc->inletNumbers[i]));
    PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "  %s Face Set %" PetscInt_FMT "\n", bname, bc->inletIds[i]));
    PetscCall(DMAddBoundary(dm, DM_BC_ESSENTIAL, bname, label, 1, &bc->inletIds[i], 0, 0, NULL, (PetscVoidFn *)inlet_velocity, NULL, &bc->inletCtx[i], NULL));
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
  PetscCall(DMPlexIsSimplex(dm, &simplex));
  PetscCall(PetscFECreateDefault(comm, dim, dim, simplex, "vel_", PETSC_DEFAULT, &fe[0]));
  PetscCall(PetscObjectSetName((PetscObject)fe[0], "velocity"));
  PetscCall(PetscFEGetBasisSpace(fe[0], &velocitySpace));
  PetscCall(PetscSpaceGetDegree(velocitySpace, &velocityDegree, NULL));
  PetscCall(PetscFECreateDefault(comm, dim, 1, simplex, "pres_", PETSC_DEFAULT, &fe[1]));
  PetscCall(PetscFEGetBasisSpace(fe[1], &pressureSpace));
  PetscCall(PetscSpaceGetDegree(pressureSpace, &pressureDegree, NULL));
  interpolate = (PetscBool)(user->bc->fieldSampling == BC_FIELD_SAMPLING_IDW2);
  user->bc->interpolateVelocity = (PetscBool)(interpolate || (user->bc->fieldSampling == BC_FIELD_SAMPLING_AUTO && velocityDegree > 1));
  user->bc->interpolatePressure = (PetscBool)(interpolate || (user->bc->fieldSampling == BC_FIELD_SAMPLING_AUTO && pressureDegree > 1));
  if (user->bc->interpolateVelocity && velocityDegree == 2) PetscCall(PetscPrintf(comm, "P2 inlet sampling: inverse-distance interpolation of Exodus nodal velocities\n"));
  PetscCall(PetscPrintf(comm, "Boundary field sampling: policy=%s velocity=%s pressure=%s\n", sampling[user->bc->fieldSampling], user->bc->interpolateVelocity ? "idw2" : "node", user->bc->interpolatePressure ? "idw2" : "node"));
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
  /* Attach the constant-pressure nullspace on both outlet BC branches.
     In the traction branch it removes the true constant mode.
     In the Dirichlet branch it hints KSP about the residual near-null mode
     that P1-P1 leaves in the interior even after boundary pinning. */
  for (cdm = dm; cdm;) {
    PetscObject pressure;
    MatNullSpace nsp;

    PetscCall(DMGetField(cdm, 1, NULL, &pressure));
    PetscCall(MatNullSpaceCreate(PetscObjectComm(pressure), PETSC_TRUE, 0, NULL, &nsp));
    PetscCall(PetscObjectCompose(pressure, "nullspace", (PetscObject)nsp));
    PetscCall(MatNullSpaceDestroy(&nsp));
    PetscCall(DMGetCoarseDM(cdm, &cdm));
  }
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
  char           msg[128];

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  user->benchJacobianTime = time;
  user->benchJacobianShift = X_tShift;
  PetscCall(TimingNote(comm, user, 6, "IJacobian begin"));
  PetscCallMPI(MPI_Barrier(comm));
  PetscCall(PetscTime(&t0));
  PetscCall(WkUpdateFromLocal(dm, locX, locX_t, user));
  if ((user->centerlinePC || user->wk.stencil) && user->ts) {
    PetscReal dt;

    PetscCall(TSGetTimeStep(user->ts, &dt));
    if (user->wk.stencil) WkUpdateTangents(&user->wk, dt, X_tShift);
    PetscCall(CenterlinePCSetTimeStep(user->centerlinePC, dt, user->wk.tangent));
  }
  PetscCall(DMPlexTSComputeIJacobianFEM(dm, time, locX, locX_t, X_tShift, Jac, JacP, ctx));
  if (user->wk.stencil) {
    PetscCall(WkAddOutletJacobian(&user->wk, JacP));
    if (Jac != JacP) {
      PetscBool assembled;
      PetscCall(MatHasOperation(Jac, MATOP_SET_VALUES, &assembled));
      if (assembled) PetscCall(WkAddOutletJacobian(&user->wk, Jac));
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
    PetscCall(BenchmarkReportASM(pc));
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
  const PetscReal time = 0.5 * dt, shift = 2.0 / dt;
  MPI_Comm comm = PetscObjectComm((PetscObject)ts);

  PetscFunctionBegin;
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
    PetscCall(PetscTime(&start));
    PetscCall(KSPSolve(ksp, solveRhs, step));
    PetscCall(PetscTime(&end));
    PetscCall(PetscPrintf(comm, "BENCH frozen composition=%s wall_s=%.9f\n", composition, (double)(end - start)));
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

static PetscErrorCode BenchMeasureCoarse(KSP ksp, Mat J, Vec rhs, Vec solution, PetscInt step, AppCtx *user, CenterlineErrorGeometry *geometry)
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
    if (geometry) PetscCall(BenchMeasureCoarse(ksp, J, rhs, solution, step, user, geometry));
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
    if (user->centerlinePC) {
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
  if (WkEnabled(user)) PetscCall(TSSetPostStep(ts, WkPostStep));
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
  PetscLogDouble start, ready;
  BcConfig       boundary;
  PetscBool      audit = PETSC_FALSE;

  PetscFunctionBegin;
  PetscCall(PetscMemzero(&user, sizeof(user)));
  PetscCall(BcConfigFromOptions(PETSC_COMM_WORLD, PETSC_TRUE, &boundary, &user.boundary, &audit));
  PetscCall(ProcessOptions(&user));
  PetscCall(PetscTime(&start));
  PetscCheck(user.meshfile[0], PETSC_COMM_WORLD, PETSC_ERR_USER, "Must provide -mesh <file.e>");

  PetscCall(BcDataCreate(PETSC_COMM_WORLD, &user.bc));
  PetscCall(BcDataReadExodus(PETSC_COMM_WORLD, user.meshfile, user.bc, user.boundary));
  user.bc->inletScale  = user.inletScale;
  PetscCall(BcDataLoadTimeTables(PETSC_COMM_WORLD, user.bc, user.boundary, (PetscBool)(user.physics == PHYS_STEADY_NS)));
  if (audit) {
    PetscCall(BcDataAudit(PETSC_COMM_WORLD, user.meshfile, user.bc));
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
  PetscCall(SetupDiscretization(dm, &user));
  if (user.meshInterpProbe) {
    DM  coarse = NULL;
    Mat I = NULL;

    PetscCall(DMGetCoarseDM(dm, &coarse));
    PetscCheck(coarse, PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONGSTATE, "-mesh_interp_probe needs a coarse DM");
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "interp_probe: DMCreateInterpolation ...\n"));
    PetscCall(DMCreateInterpolation(coarse, dm, &I, NULL));
    {
      PetscInt m, n, M, N;

      PetscCall(MatGetSize(I, &M, &N));
      PetscCall(MatGetLocalSize(I, &m, &n));
      PetscCall(PetscPrintf(PETSC_COMM_WORLD, "interp_probe: interpolation OK  P is fine x coarse = %" PetscInt_FMT " x %" PetscInt_FMT " (global unconstrained dofs; wall/inlet velocity omitted)  local %" PetscInt_FMT " x %" PetscInt_FMT "\n", M, N, m, n));
    }
    PetscCall(InterpProbeTransfer(dm, coarse, I, &user));
    PetscCall(PetscViewerFlush(PETSC_VIEWER_STDOUT_WORLD));
    PetscCall(MatDestroy(&I));
    PetscCall(WkDestroy(&user.wk));
    PetscCall(DMDestroy(&dm));
    PetscCall(BcDataDestroy(&user.bc));
    g_app = NULL;
    PetscFunctionReturn(PETSC_SUCCESS);
  }

  if (user.benchPhase != BENCH_MESH) PetscCall(WkBuildStencils(dm, &user));
  if (user.benchPhase != BENCH_OFF) {
    DM coarse;
    PetscCall(DMGetCoarseDM(dm, &coarse));
    PetscCall(BenchMeshSignature(dm, coarse, &user));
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
  }
  if (user.benchPhase != BENCH_SETUP && user.benchPhase != BENCH_MESH) {
    if (user.physics == PHYS_NS) PetscCall(SolveNS(dm, &user));
    else PetscCall(SolveSteadyFEM(dm, &user, "Steady NS"));
  }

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
