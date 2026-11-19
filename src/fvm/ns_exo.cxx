static char help[] = "Incompressible NS FVM on an Exodus tet mesh with velocity inlet and pressure outlet.\n\
  -physics steady_ns : steady incompressible Navier-Stokes (no time term)\n\
  -physics ns        : transient incompressible Navier-Stokes (BDF2 default, override with -ts_type)\n\
  -stabilization     : upwind convection + Rhie-Chow face velocity (default true)\n\
  -inlet_scale       : constant extra multiplier on inlet velocity (default 1)\n\
  -bc_config file    : boundary.json with Exodus field names, side sets and inlet time tables\n\n"
"  -bc_field_sampling (auto|node|idw2) : non-node Exodus field sampling\n";

#include "bc_data.hxx"
#include "mesh_serial.hxx"
#include "bc_config.hxx"
#include "solver_options.hxx"

#include <petscdmplex.h>
#include <petsc/private/dmpleximpl.h>
#include <petscpartitioner.h>
#include <petscsnes.h>
#include <petscts.h>
#include <petscds.h>
#include <petscfv.h>
#include <petscviewer.h>
#include <petsclog.h>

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

/* Mark owned cells for VTU output. PETSc uses the "ghost" label to decide
   which faces need FVM geometry, so leave it untouched. */
static PetscErrorCode DMPlexMarkOwnedCellsForVTK(DM dm)
{
  PetscSF         sf = NULL;
  DMLabel         vtk;
  PetscInt        pStart, pEnd, cStart, cEnd, c, nleaves = 0, i;
  const PetscInt *ilocal = NULL;
  PetscInt       *isLeaf;

  PetscFunctionBegin;
  PetscCall(DMRemoveLabel(dm, "vtk", NULL));
  PetscCall(DMCreateLabel(dm, "vtk"));
  PetscCall(DMGetLabel(dm, "vtk", &vtk));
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
  FACE_INTERIOR = 0,
  FACE_INLET    = 1,
  FACE_WALL     = 2,
  FACE_OUTLET   = 3
} FaceKind;

typedef struct {
  BcData             *bc;
  DM                  dm;
  PhysicsType         physics;
  PetscReal           nu;
  PetscReal           Reynolds;
  PetscReal           dt;
  PetscReal           inletScale;
  PetscReal           hCell;
  PetscBool           stabilization;
  PetscBool    vtkMonitor;
  PetscInt     vtkMonitorKspInterval;
  PetscInt     vtkMonitorSnesInterval;
  PetscInt     vtkMonitorTsInterval;
  PetscBool    meshCoarsenOnly;
  PetscBool    meshCoarsenSerialFirst;
  PetscInt     parmmgCoarsenLevels;
  char         meshfile[PETSC_MAX_PATH_LEN];
  char         vtkMonitorDir[PETSC_MAX_PATH_LEN];
  char         vtkMonitorPrefix[PETSC_MAX_PATH_LEN];
  char         meshHierarchyVtkDir[PETSC_MAX_PATH_LEN];
  PetscLogDouble tSolve;
  PetscLogDouble tLast;
} AppCtx;

static AppCtx *g_app = NULL;

static PetscErrorCode ProcessOptions(AppCtx *user)
{
  PetscFunctionBeginUser;
  user->physics             = PHYS_STEADY_NS;
  user->nu                  = 1.0;
  user->Reynolds            = 100.0;
  user->dt                  = 0.01;
  user->inletScale          = 1.0;
  user->hCell               = 1.0;
  user->stabilization       = PETSC_TRUE;
  user->vtkMonitor          = PETSC_FALSE;
  user->vtkMonitorKspInterval  = 1;
  user->vtkMonitorSnesInterval = 1;
  user->vtkMonitorTsInterval   = 1;
  user->meshCoarsenOnly        = PETSC_FALSE;
  user->meshCoarsenSerialFirst = PETSC_FALSE;
  user->parmmgCoarsenLevels    = 0;
  user->meshfile[0]         = '\0';
  PetscCall(PetscStrncpy(user->vtkMonitorDir, "vtk_ksp", sizeof(user->vtkMonitorDir)));
  user->vtkMonitorPrefix[0] = '\0';
  user->meshHierarchyVtkDir[0] = '\0';

  PetscOptionsBegin(PETSC_COMM_WORLD, "", "Exodus NS FVM Options", "DMPLEX");
  PetscCall(PetscOptionsString("-mesh", "Exodus mesh filename", "ns_exo.cxx", user->meshfile, user->meshfile, sizeof(user->meshfile), NULL));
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
  PetscCall(PetscOptionsReal("-dt", "Time step for TS integrator and Rhie-Chow (single source of truth)", "ns_exo.cxx", user->dt, &user->dt, NULL));
  PetscCall(PetscOptionsReal("-inlet_scale", "Constant extra multiplier on inlet velocity", "ns_exo.cxx", user->inletScale, &user->inletScale, NULL));
  PetscCall(PetscOptionsBool("-stabilization", "Enable upwind convection and Rhie-Chow face velocity", "ns_exo.cxx", user->stabilization, &user->stabilization, NULL));
  PetscCall(PetscOptionsBool("-vtk_monitor", "Write VTU during TS/SNES/KSP iterations", "ns_exo.cxx", user->vtkMonitor, &user->vtkMonitor, NULL));
  PetscCall(PetscOptionsString("-vtk_monitor_dir", "Directory for VTU output", "ns_exo.cxx", user->vtkMonitorDir, user->vtkMonitorDir, sizeof(user->vtkMonitorDir), NULL));
  PetscCall(PetscOptionsString("-vtk_monitor_prefix", "Filename prefix for VTU output", "ns_exo.cxx", user->vtkMonitorPrefix, user->vtkMonitorPrefix, sizeof(user->vtkMonitorPrefix), NULL));
  PetscCall(PetscOptionsBoundedInt("-vtk_monitor_ts_interval", "Write TS VTU every N time steps (0 = off)", "ns_exo.cxx", user->vtkMonitorTsInterval, &user->vtkMonitorTsInterval, NULL, 0));
  PetscCall(PetscOptionsBoundedInt("-vtk_monitor_ksp_interval", "Write KSP VTU every N KSP iterations (0 = off)", "ns_exo.cxx", user->vtkMonitorKspInterval, &user->vtkMonitorKspInterval, NULL, 0));
  PetscCall(PetscOptionsBoundedInt("-vtk_monitor_snes_interval", "Write SNES accepted-step VTU every N SNES iterations (0 = off)", "ns_exo.cxx", user->vtkMonitorSnesInterval, &user->vtkMonitorSnesInterval, NULL, 0));
  PetscCall(PetscOptionsBoundedInt("-parmmg_coarsen_levels", "MMG/ParMMG uniform coarsening levels before solve", "ns_exo.cxx", user->parmmgCoarsenLevels, &user->parmmgCoarsenLevels, NULL, 0));
  PetscCall(PetscOptionsBool("-mesh_coarsen_only", "Stop after mesh coarsening (no solve)", "ns_exo.cxx", user->meshCoarsenOnly, &user->meshCoarsenOnly, NULL));
  PetscCall(PetscOptionsBool("-mesh_coarsen_serial_first", "Coarsen undistributed mesh with MMG, then ParMETIS distribute", "ns_exo.cxx", user->meshCoarsenSerialFirst, &user->meshCoarsenSerialFirst, NULL));
  PetscCall(PetscOptionsString("-mesh_hierarchy_vtk_dir", "Write each ParMMG coarse-chain mesh as VTU in this directory", "ns_exo.cxx", user->meshHierarchyVtkDir, user->meshHierarchyVtkDir, sizeof(user->meshHierarchyVtkDir), NULL));
  PetscOptionsEnd();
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

static PetscErrorCode SetCoarsenMetricDefaults(DM dm, PetscReal ratio)
{
  PetscReal hCell, hTarget, hMin, hMax;
  PetscInt  dim;
  PetscBool autoBounds = PETSC_TRUE;

  PetscFunctionBegin;
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-mesh_coarsen_auto_bounds", &autoBounds, NULL));
  if (!autoBounds) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(DMGetDimension(dm, &dim));
  ratio = PetscMax(ratio, 1e-3);
  PetscCall(MeshEstimateHCell(dm, &hCell));
  hTarget = hCell * PetscPowReal(1.0 / ratio, 1.0 / dim);
  hMin    = PetscMax(0.25 * hTarget, 1e-3);
  hMax    = PetscMax(4.0 * hTarget, hCell * 1.5);
  PetscCall(DMPlexMetricSetMinimumMagnitude(dm, hMin));
  PetscCall(DMPlexMetricSetMaximumMagnitude(dm, hMax));
  PetscCall(DMPlexMetricSetGradationFactor(dm, 1.3));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "  metric auto bounds: h_cell %g h_target %g (ratio %g) -> h_min %g h_max %g\n", (double)hCell, (double)hTarget, (double)ratio, (double)hMin, (double)hMax));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode PrintMeshHierarchy(DM dm)
{
  DM       cdm;
  PetscInt level, globalCells;

  PetscFunctionBegin;
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "Mesh hierarchy (ParMMG / DM coarse chain):\n"));
  for (level = 0, cdm = dm; cdm; ++level) {
    PetscCall(MeshCountCells(cdm, &globalCells));
    PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "  level %" PetscInt_FMT ": %" PetscInt_FMT " cells\n", level, globalCells));
    PetscCall(DMGetCoarseDM(cdm, &cdm));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode WriteMeshHierarchyVTK(DM dm, const char *dir)
{
  DM          cdm;
  PetscInt    level, globalCells;
  PetscViewer viewer;
  char        filename[PETSC_MAX_PATH_LEN];
  MPI_Comm    comm;

  PetscFunctionBegin;
  if (!dir || !dir[0]) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  PetscCall(VtkMonitorEnsureDir(dir));
  for (level = 0, cdm = dm; cdm; ++level) {
    PetscCall(MeshCountCells(cdm, &globalCells));
    PetscCall(PetscSNPrintf(filename, sizeof(filename), "%s/level_%" PetscInt_FMT ".vtu", dir, level));
    PetscCall(PetscViewerVTKOpen(comm, filename, FILE_MODE_WRITE, &viewer));
    PetscCall(PetscViewerPushFormat(viewer, PETSC_VIEWER_VTK_VTU));
    PetscCall(DMView(cdm, viewer));
    PetscCall(PetscViewerPopFormat(viewer));
    PetscCall(PetscViewerDestroy(&viewer));
    PetscCall(PetscPrintf(comm, "Wrote %s (%" PetscInt_FMT " cells)\n", filename, globalCells));
    PetscCall(DMGetCoarseDM(cdm, &cdm));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode CoarsenMeshParMMG(DM dm, PetscInt nlevels)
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
      if (!error) error = CoarsenMeshParMMG(serial, nlevels);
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
    PetscReal ratio = 0.5, hsiz = 0.0;
    PetscBool useHsiz = PETSC_FALSE;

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
      if (target < 1000.0) target = 1000.0;
      PetscCall(PetscPrintf(comm, "  %s level %" PetscInt_FMT ": %" PetscInt_FMT " cells, target complexity %g\n", adaptor, level + 1, globalCells, (double)target));
    } else {
      PetscCall(PetscPrintf(comm, "  %s level %" PetscInt_FMT ": %" PetscInt_FMT " cells, hsiz %g (MMG -hsiz mode)\n", adaptor, level + 1, globalCells, (double)hsiz));
    }
    if (!useHsiz) PetscCall(SetCoarsenMetricDefaults(cdm, ratio));
    {
      PetscReal hMin = 0.0, hMax = 0.0, hausd = 0.0;

      if (useHsiz) {
        PetscReal hminFrac = 0.8;
        PetscBool noSurf   = PETSC_FALSE;

        PetscCall(PetscOptionsGetReal(NULL, NULL, "-mesh_coarsen_hmin_frac", &hminFrac, NULL));
        if (hminFrac <= 0.0) hminFrac = 0.8;
        if (hminFrac > 1.0) hminFrac = 1.0;
        PetscCall(PetscOptionsGetBool(NULL, NULL, "-dm_plex_metric_no_surf", &noSurf, NULL));
        hMin  = PetscMax(hminFrac * hsiz, 1e-3);
        hMax  = PetscMax(4.0 * hsiz, 1.0);
        hausd = PetscMax(hsiz, 0.2);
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

/* Keep ParMMG's frozen-interface partition. Only add halo cells; do not
   ParMETIS/axis-repartition, which would recut fine and coarse independently. */
static PetscErrorCode DistributeHierarchyOverlap(DM *dm)
{
  DM          levels[8];
  DMLabel     bdLabel = NULL;
  PetscBool   hash    = PETSC_FALSE;
  PetscInt    overlap = 0, n = 0, l, cStart, cEnd, curOvl;
  PetscMPIInt size, rank;
  MPI_Comm    comm;

  PetscFunctionBegin;
  PetscCall(PetscObjectGetComm((PetscObject)*dm, &comm));
  PetscCallMPI(MPI_Comm_size(comm, &size));
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-dm_plex_hash_location", &hash, NULL));
  PetscCall(PetscOptionsGetInt(NULL, NULL, "-dm_distribute_overlap", &overlap, NULL));
  levels[0] = *dm;
  for (n = 1; n < (PetscInt)(sizeof(levels) / sizeof(levels[0])); ++n) {
    PetscCall(DMGetCoarseDM(levels[n - 1], &levels[n]));
    if (!levels[n]) break;
  }
  PetscCall(PetscPrintf(comm, "Keep ParMMG partitions (%" PetscInt_FMT " levels), add overlap %" PetscInt_FMT " (no repartition), hash_location %s\n", n, overlap, hash ? "on" : "off"));
  if (size > 1 && overlap > 0) {
    for (l = 1; l < n; ++l) PetscCall(PetscObjectReference((PetscObject)levels[l]));
    for (l = 0; l < n; ++l) {
      DM ndm = NULL;

      PetscCall(DMPlexGetOverlap(levels[l], &curOvl));
      if (curOvl >= overlap) continue;
      PetscCall(DMPlexDistributeOverlap(levels[l], overlap, NULL, &ndm));
      if (ndm) {
        PetscCall(DMSetCoarseDM(ndm, NULL));
        if (l == 0) {
          PetscCall(DMDestroy(dm));
          *dm = ndm;
        } else PetscCall(DMDestroy(&levels[l]));
        levels[l] = ndm;
      }
    }
    for (l = 0; l < n - 1; ++l) PetscCall(DMSetCoarseDM(levels[l], levels[l + 1]));
    for (l = 1; l < n; ++l) PetscCall(DMDestroy(&levels[l]));
    for (l = 1; l < n; ++l) PetscCall(DMGetCoarseDM(levels[l - 1], &levels[l]));
  }
  PetscCall(DMSetUp(*dm));
  PetscCall(DMGetCoordinatesLocalSetUp(*dm));
  for (l = 0; l < n; ++l) {
    ((DM_Plex *)levels[l]->data)->useHashLocation = hash;
    PetscCall(DMGetLabel(levels[l], "Face Sets", &bdLabel));
    if (bdLabel) PetscCall(DMLabelDestroyIndex(bdLabel));
    PetscCall(DMPlexGetHeightStratum(levels[l], 0, &cStart, &cEnd));
    PetscCall(PetscSynchronizedPrintf(comm, "  keep-part level %" PetscInt_FMT " rank %d local cells %" PetscInt_FMT "\n", l, (int)rank, cEnd - cStart));
    PetscCall(PetscSynchronizedFlush(comm, PETSC_STDOUT));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode DistributeMeshHierarchy(MPI_Comm comm, DM *dm)
{
  DM             levels[8];
  PetscPartitioner part;
  PetscInt       overlap = 0, n = 0, l;

  PetscFunctionBegin;
  PetscCall(PetscOptionsGetInt(NULL, NULL, "-dm_distribute_overlap", &overlap, NULL));
  levels[0] = *dm;
  for (n = 1; n < (PetscInt)(sizeof(levels) / sizeof(levels[0])); ++n) {
    PetscCall(DMGetCoarseDM(levels[n - 1], &levels[n]));
    if (!levels[n]) break;
  }
  PetscCall(PetscPrintf(comm, "Distributing mesh hierarchy (%" PetscInt_FMT " levels, overlap %" PetscInt_FMT ") with ParMETIS\n", n, overlap));
  for (l = 1; l < n; ++l) PetscCall(PetscObjectReference((PetscObject)levels[l]));
  for (l = 0; l < n; ++l) {
    DM ndm = NULL;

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
  for (l = 0; l < n - 1; ++l) PetscCall(DMSetCoarseDM(levels[l], levels[l + 1]));
  for (l = 1; l < n; ++l) PetscCall(DMDestroy(&levels[l]));
  PetscCall(DMSetUp(*dm));
  PetscCall(DMGetCoordinatesLocalSetUp(*dm));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode CreateMesh(MPI_Comm comm, AppCtx *user, DM *dm)
{
  PetscFunctionBeginUser;
  if (user->meshCoarsenSerialFirst) {
    PetscCall(PetscOptionsSetValue(NULL, "-dm_distribute", "0"));
    PetscCall(PetscOptionsSetValue(NULL, "-petscpartitioner_type", "simple"));
  }
  PetscCall(DMCreate(comm, dm));
  PetscCall(DMSetType(*dm, DMPLEX));
  if (user->meshCoarsenSerialFirst) PetscCall(DMPlexDistributeSetDefault(*dm, PETSC_FALSE));
  if (user->meshfile[0]) PetscCall(PetscOptionsSetValue(NULL, "-dm_plex_filename", user->meshfile));
  PetscCall(DMSetFromOptions(*dm));
  PetscCall(DMSetUp(*dm));
  PetscCall(DMGetCoordinatesLocalSetUp(*dm));
  if (user->parmmgCoarsenLevels) PetscCall(CoarsenMeshParMMG(*dm, user->parmmgCoarsenLevels));
  if (user->meshCoarsenSerialFirst) PetscCall(DistributeMeshHierarchy(comm, dm));
  else if (user->parmmgCoarsenLevels) PetscCall(DistributeHierarchyOverlap(dm));
  PetscCall(PrintMeshHierarchy(*dm));
  {
    DM cdm;

    for (cdm = *dm; cdm; ) {
      PetscCall(DMPlexMarkOwnedCellsForVTK(cdm));
      PetscCall(DMGetCoarseDM(cdm, &cdm));
    }
  }
  if (user->meshHierarchyVtkDir[0]) PetscCall(WriteMeshHierarchyVTK(*dm, user->meshHierarchyVtkDir));
  PetscCall(DMViewFromOptions(*dm, NULL, "-dm_view"));
  if (!user->meshCoarsenOnly) PetscCall(BcDataVerifyMeshCoords(comm, *dm, user->bc));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode FVMClassifyFace(AppCtx *user, DMLabel fs, PetscInt face, PetscInt nsupp, FaceKind *kind, PetscInt *inletNumber)
{
  PetscInt val = -1, i;
  BcData  *bc  = user->bc;

  PetscFunctionBegin;
  *kind         = FACE_INTERIOR;
  *inletNumber  = 0;
  if (fs) PetscCall(DMLabelGetValue(fs, face, &val));
  if (val >= 0) {
    for (i = 0; i < bc->numInlets; ++i) {
      if (bc->inletIds[i] == val) {
        *kind         = FACE_INLET;
        *inletNumber  = bc->inletNumbers[i];
        PetscFunctionReturn(PETSC_SUCCESS);
      }
    }
    for (i = 0; i < bc->numWalls; ++i) {
      if (bc->wallIds[i] == val) {
        *kind = FACE_WALL;
        PetscFunctionReturn(PETSC_SUCCESS);
      }
    }
    for (i = 0; i < bc->numOutlets; ++i) {
      if (bc->outletIds[i] == val) {
        *kind = FACE_OUTLET;
        PetscFunctionReturn(PETSC_SUCCESS);
      }
    }
  }
  if (nsupp < 2) *kind = FACE_WALL;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode FVMGlobalDofs(PetscSection gs, PetscInt cell, PetscInt totDim, PetscInt idx[], PetscBool *owned)
{
  PetscInt goff, ndof, i;

  PetscFunctionBegin;
  if (owned) *owned = PETSC_FALSE;
  idx[0] = -1;
  PetscCall(PetscSectionGetDof(gs, cell, &ndof));
  if (ndof < 0) ndof = -(ndof + 1);
  if (ndof < totDim) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscSectionGetOffset(gs, cell, &goff));
  if (owned) *owned = (PetscBool)(goff >= 0);
  if (goff < 0) goff = -(goff + 1);
  for (i = 0; i < totDim; ++i) idx[i] = goff + i;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode FVMReadCell(PetscSection ls, const PetscScalar *x, PetscInt cell, PetscInt dim, PetscScalar u[], PetscScalar *p)
{
  PetscInt off, d, ndof;

  PetscFunctionBegin;
  PetscCall(PetscSectionGetDof(ls, cell, &ndof));
  PetscCheck(ndof >= dim + 1, PETSC_COMM_SELF, PETSC_ERR_ARG_OUTOFRANGE, "Cell %" PetscInt_FMT " has %" PetscInt_FMT " dofs, expected >= %" PetscInt_FMT, cell, ndof, dim + 1);
  PetscCall(PetscSectionGetOffset(ls, cell, &off));
  if (off < 0) off = -(off + 1);
  for (d = 0; d < dim; ++d) u[d] = x[off + d];
  *p = x[off + dim];
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode FVMMatAdd(Mat J, PetscInt n, const PetscInt rows[], PetscInt m, const PetscInt cols[], const PetscScalar *v)
{
  PetscFunctionBegin;
  if (!J || n <= 0 || m <= 0) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(MatSetValues(J, n, rows, m, cols, v, ADD_VALUES));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Exodus nodal BC is defined at vertices. Face centroids are O(h) away, so
   BcDataFindNode(centroid) misses (tol ~ extent/6400). Average the closure
   vertices instead — the P1 interpolant at the face. */
static PetscErrorCode FVMSampleFaceAverage(DM dm, PetscSection cs, const PetscScalar *carr, PetscInt vStart, PetscInt vEnd, PetscInt dim, const BcData *bc, PetscInt face, PetscScalar u[], PetscScalar *p, PetscInt *nhit)
{
  PetscInt *closure = NULL, nclosure = 0, i, d, n = 0;
  PetscScalar usum[3] = {0, 0, 0}, psum = 0.0;

  PetscFunctionBegin;
  if (u)
    for (d = 0; d < dim; ++d) u[d] = 0.0;
  if (p) *p = 0.0;
  if (nhit) *nhit = 0;
  PetscCall(DMPlexGetTransitiveClosure(dm, face, PETSC_TRUE, &nclosure, &closure));
  for (i = 0; i < nclosure; ++i) {
    const PetscInt v = closure[2 * i];
    PetscInt       off, node = -1, dd;
    PetscReal      x[3] = {0, 0, 0};

    if (v < vStart || v >= vEnd) continue;
    PetscCall(PetscSectionGetOffset(cs, v, &off));
    if (off < 0) off = -(off + 1);
    for (dd = 0; dd < dim; ++dd) x[dd] = PetscRealPart(carr[off + dd]);
    PetscCall(BcDataFindNode(bc, x, &node));
    if (node < 0) continue;
    ++n;
    if (u) {
      const PetscReal amplitude = bc->useNodalSpeed ? bc->speed[node] : 1.0;
      for (dd = 0; dd < dim; ++dd) usum[dd] += amplitude * bc->normal[node * bc->dim + dd];
    }
    if (p) psum += bc->pressure[node];
  }
  PetscCall(DMPlexRestoreTransitiveClosure(dm, face, PETSC_TRUE, &nclosure, &closure));
  if (n > 0) {
    if (u)
      for (d = 0; d < dim; ++d) u[d] = usum[d] / (PetscScalar)n;
    if (p) *p = psum / (PetscScalar)n;
  }
  if (p && bc->useConstantPressure) *p = bc->constantPressure;
  if (nhit) *nhit = n;
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Collocated cell-centered NS. Loop owned cells, cone faces, accumulate flux. */
static PetscErrorCode FVMAssemble(DM dm, PetscReal time, Vec locX, Vec locX_t, PetscReal shift, Vec locF, Mat Jac, Mat JacP, AppCtx *user, PetscBool residual, PetscBool jacobian)
{
  PetscSection          ls, gs;
  PetscDS               ds;
  DMLabel               fs = NULL, ghost = NULL;
  Vec                   cellGeom = NULL, faceGeom = NULL, coords = NULL;
  DM                    dmCell = NULL, dmFace = NULL;
  PetscSection          cs = NULL;
  const PetscScalar    *x, *xt = NULL, *cga, *fga, *carr = NULL;
  PetscScalar          *f = NULL;
  PetscInt              dim, totDim, cStart, cEnd, c, pidx, vStart = 0, vEnd = 0;
  PetscInt              nInlet = 0, nInletHits = 0, nInletEmpty = 0;
  PetscReal             uInMax = 0.0;
  PetscBool             transient;

  PetscFunctionBegin;
  PetscCall(DMGetDimension(dm, &dim));
  totDim    = dim + 1;
  pidx      = dim;
  transient = (PetscBool)(user->physics == PHYS_NS && locX_t);
  PetscCall(DMGetLocalSection(dm, &ls));
  PetscCall(DMGetGlobalSection(dm, &gs));
  PetscCall(DMGetDS(dm, &ds));
  PetscCall(DMGetLabel(dm, "Face Sets", &fs));
  PetscCall(DMGetLabel(dm, "ghost", &ghost));
  PetscCall(DMPlexGetGeometryFVM(dm, &faceGeom, &cellGeom, NULL));
  PetscCall(VecGetDM(cellGeom, &dmCell));
  PetscCall(VecGetDM(faceGeom, &dmFace));
  PetscCall(VecGetArrayRead(locX, &x));
  if (locX_t) PetscCall(VecGetArrayRead(locX_t, &xt));
  if (residual) {
    PetscCall(VecZeroEntries(locF));
    PetscCall(VecGetArray(locF, &f));
  }
  if (jacobian) {
    if (JacP) {
      PetscCall(MatSetOption(JacP, MAT_NEW_NONZERO_ALLOCATION_ERR, PETSC_FALSE));
      PetscCall(MatZeroEntries(JacP));
    }
    if (Jac && Jac != JacP) {
      PetscCall(MatSetOption(Jac, MAT_NEW_NONZERO_ALLOCATION_ERR, PETSC_FALSE));
      PetscCall(MatZeroEntries(Jac));
    }
  }
  PetscCall(VecGetArrayRead(cellGeom, &cga));
  PetscCall(VecGetArrayRead(faceGeom, &fga));
  PetscCall(DMGetCoordinateSection(dm, &cs));
  PetscCall(DMGetCoordinatesLocal(dm, &coords));
  PetscCall(DMPlexGetDepthStratum(dm, 0, &vStart, &vEnd));
  PetscCall(VecGetArrayRead(coords, &carr));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));

  for (c = cStart; c < cEnd; ++c) {
    PetscFVCellGeom *cgC = NULL;
    PetscScalar      uC[3] = {0, 0, 0}, pC = 0, utC[3] = {0, 0, 0};
    PetscInt         rows[4], coneSize, nF, gC[4];
    PetscBool        owned = PETSC_FALSE;
    PetscInt         ghostVal = -1;
    PetscReal        vol;
    const PetscInt  *cone;

    if (ghost) PetscCall(DMLabelGetValue(ghost, c, &ghostVal));
    if (ghostVal == 1) continue;
    PetscCall(FVMGlobalDofs(gs, c, totDim, gC, &owned));
    if (!owned) continue;
    PetscCall(PetscSectionGetOffset(ls, c, &rows[0]));
    if (rows[0] < 0) continue;
    PetscCall(FVMReadCell(ls, x, c, dim, uC, &pC));
    if (xt) {
      PetscScalar pDummy = 0.0;
      PetscCall(FVMReadCell(ls, xt, c, dim, utC, &pDummy));
    }
    PetscCall(DMPlexPointLocalRead(dmCell, c, cga, &cgC));
    vol = cgC->volume;

    if (residual && transient) {
      PetscInt d;
      for (d = 0; d < dim; ++d) f[rows[0] + d] += vol * utC[d];
    }
    if (jacobian && transient) {
      PetscScalar JC[16];
      PetscInt    d, i;
      for (i = 0; i < totDim * totDim; ++i) JC[i] = 0.0;
      for (d = 0; d < dim; ++d) JC[d * totDim + d] = vol * shift;
      if (JacP) PetscCall(FVMMatAdd(JacP, totDim, gC, totDim, gC, JC));
      if (Jac && Jac != JacP) PetscCall(FVMMatAdd(Jac, totDim, gC, totDim, gC, JC));
    }

    PetscCall(DMPlexGetConeSize(dm, c, &coneSize));
    PetscCall(DMPlexGetCone(dm, c, &cone));
    for (nF = 0; nF < coneSize; ++nF) {
      const PetscInt   face = cone[nF];
      const PetscInt  *supp = NULL;
      PetscInt         nsupp = 0, neigh = -1, inletNo = 0, d;
      PetscFVFaceGeom *fg = NULL;
      PetscFVCellGeom *cgN = NULL;
      FaceKind         kind;
      PetscScalar      uN[3] = {0, 0, 0}, pN = 0, uBc[3] = {0, 0, 0};
      PetscReal        n_out[3], n_hat[3], area = 0.0, dist = 0.0, Df, upC = 0.0, upN = 0.0;
      PetscScalar      uf[3], up[3], phi, pf, visc;
      PetscInt         gN[4];
      PetscScalar      JC[16], JN[16];

      PetscCall(DMPlexGetSupportSize(dm, face, &nsupp));
      PetscCall(DMPlexGetSupport(dm, face, &supp));
      PetscCall(FVMClassifyFace(user, fs, face, nsupp, &kind, &inletNo));
      PetscCall(DMPlexPointLocalRead(dmFace, face, fga, &fg));
      {
        PetscInt sign = 1;
        if (nsupp >= 1 && supp[0] != c) sign = -1;
        for (d = 0; d < dim; ++d) n_out[d] = sign * fg->normal[d];
      }
      for (d = 0; d < dim; ++d) area += n_out[d] * n_out[d];
      area = PetscSqrtReal(area);
      if (area < 1.0e-30) continue;
      for (d = 0; d < dim; ++d) n_hat[d] = n_out[d] / area;

      if (nsupp >= 2 && kind == FACE_INTERIOR) {
        neigh = (supp[0] == c) ? supp[1] : supp[0];
        PetscCall(DMPlexPointLocalRead(dmCell, neigh, cga, &cgN));
        PetscCall(FVMReadCell(ls, x, neigh, dim, uN, &pN));
        PetscCall(FVMGlobalDofs(gs, neigh, totDim, gN, NULL));
        PetscCheck(gN[0] >= 0, PETSC_COMM_SELF, PETSC_ERR_ARG_WRONGSTATE, "Interior face %" PetscInt_FMT " has neighbor cell %" PetscInt_FMT " without global dofs", face, neigh);
        for (d = 0; d < dim; ++d) dist += (cgN->centroid[d] - cgC->centroid[d]) * n_hat[d];
        dist = PetscAbsReal(dist);
      } else {
        for (d = 0; d < dim; ++d) dist += (fg->centroid[d] - cgC->centroid[d]) * n_hat[d];
        dist = PetscAbsReal(dist);
      }
      if (dist < 1.0e-30) dist = 1.0e-30;

      if (kind == FACE_INLET) {
        PetscInt nhit = 0;
        PetscCall(FVMSampleFaceAverage(dm, cs, carr, vStart, vEnd, dim, user->bc, face, uBc, NULL, &nhit));
        {
          PetscReal fscl = 1.0;
          PetscCall(BcDataScaleAtTimeInlet(user->bc, inletNo, time, &fscl));
          for (d = 0; d < dim; ++d) uBc[d] *= (user->bc->inletScale * fscl);
        }
        for (d = 0; d < dim; ++d) uN[d] = uBc[d];
        pN = pC;
        if (residual) {
          ++nInlet;
          nInletHits += nhit;
          if (!nhit) ++nInletEmpty;
          for (d = 0; d < dim; ++d) uInMax = PetscMax(uInMax, PetscAbsReal(PetscRealPart(uBc[d])));
        }
      } else if (kind == FACE_WALL) {
        for (d = 0; d < dim; ++d) uN[d] = 0.0;
        pN = pC;
      } else if (kind == FACE_OUTLET) {
        PetscScalar pOut = 0.0;
        PetscCall(FVMSampleFaceAverage(dm, cs, carr, vStart, vEnd, dim, user->bc, face, NULL, &pOut, NULL));
        for (d = 0; d < dim; ++d) uN[d] = uC[d];
        pN = pOut;
      }

      Df = 0.0;
      if (user->stabilization && kind == FACE_INTERIOR) Df = (user->dt > 0.0) ? user->dt : 1.0e-3;

      if (kind == FACE_WALL) {
        for (d = 0; d < dim; ++d) uf[d] = 0.0;
      } else if (kind == FACE_INLET) {
        for (d = 0; d < dim; ++d) uf[d] = uN[d];
      } else if (kind == FACE_OUTLET) {
        for (d = 0; d < dim; ++d) uf[d] = uC[d];
      } else {
        for (d = 0; d < dim; ++d) uf[d] = 0.5 * (uC[d] + uN[d]) - Df * (pN - pC) / dist * n_hat[d];
      }

      phi = 0.0;
      for (d = 0; d < dim; ++d) phi += uf[d] * n_out[d];
      if (kind == FACE_WALL) phi = 0.0;

      if (kind == FACE_INTERIOR) {
        if (!user->stabilization) upC = upN = 0.5;
        else if (phi > 0.0) upC = 1.0;
        else upN = 1.0;
      } else if (kind == FACE_INLET && (!user->stabilization || phi <= 0.0)) {
        upN = 1.0;
      } else {
        upC = 1.0;
      }
      for (d = 0; d < dim; ++d) up[d] = upC * uC[d] + upN * uN[d];

      if (kind == FACE_INTERIOR) pf = 0.5 * (pC + pN);
      else if (kind == FACE_OUTLET) pf = pN;
      else pf = pC;

      visc = user->nu * area / dist;
      if (residual) {
        for (d = 0; d < dim; ++d) {
          PetscScalar Ru = phi * up[d] + pf * n_out[d];
          if (kind != FACE_OUTLET) Ru += -visc * (uN[d] - uC[d]);
          f[rows[0] + d] += Ru;
        }
        f[rows[0] + pidx] += phi;
      }

      if (jacobian) {
        PetscInt  i, col;
        PetscReal dPhiC[4] = {0}, dPhiN[4] = {0};
        for (i = 0; i < totDim * totDim; ++i) {
          JC[i] = 0.0;
          JN[i] = 0.0;
        }
        /* Convective derivative with the upwind branch held fixed. */
        for (d = 0; d < dim; ++d) {
          JC[d * totDim + d] += phi * upC;
          if (kind == FACE_INTERIOR) JN[d * totDim + d] += phi * upN;
        }
        /* pressure gradient */
        if (kind == FACE_INTERIOR) {
          for (d = 0; d < dim; ++d) {
            JC[d * totDim + pidx] += 0.5 * n_out[d];
            JN[d * totDim + pidx] += 0.5 * n_out[d];
          }
        } else if (kind != FACE_OUTLET) {
          for (d = 0; d < dim; ++d) JC[d * totDim + pidx] += n_out[d];
        }
        /* viscous */
        if (kind != FACE_OUTLET) {
          for (d = 0; d < dim; ++d) {
            JC[d * totDim + d] += visc;
            if (kind == FACE_INTERIOR) JN[d * totDim + d] += -visc;
          }
        }
        /* The same flux derivative enters continuity and momentum. */
        if (kind == FACE_INTERIOR) {
          for (d = 0; d < dim; ++d) dPhiC[d] = dPhiN[d] = 0.5 * n_out[d];
          dPhiC[pidx] = Df * area / dist;
          dPhiN[pidx] = -dPhiC[pidx];
        } else if (kind == FACE_OUTLET) {
          for (d = 0; d < dim; ++d) dPhiC[d] = n_out[d];
        }
        for (col = 0; col < totDim; ++col) {
          JC[pidx * totDim + col] += dPhiC[col];
          JN[pidx * totDim + col] += dPhiN[col];
          for (d = 0; d < dim; ++d) {
            JC[d * totDim + col] += up[d] * dPhiC[col];
            JN[d * totDim + col] += up[d] * dPhiN[col];
          }
        }
        if (JacP) PetscCall(FVMMatAdd(JacP, totDim, gC, totDim, gC, JC));
        if (Jac && Jac != JacP) PetscCall(FVMMatAdd(Jac, totDim, gC, totDim, gC, JC));
        if (kind == FACE_INTERIOR) {
          if (JacP) PetscCall(FVMMatAdd(JacP, totDim, gC, totDim, gN, JN));
          if (Jac && Jac != JacP) PetscCall(FVMMatAdd(Jac, totDim, gC, totDim, gN, JN));
        }
      }
    }
  }

  PetscCall(VecRestoreArrayRead(coords, &carr));
  PetscCall(VecRestoreArrayRead(faceGeom, &fga));
  PetscCall(VecRestoreArrayRead(cellGeom, &cga));
  if (residual) {
    static PetscBool printed = PETSC_FALSE;
    if (!printed) {
      PetscInt  gIn = 0, gHits = 0, gEmpty = 0;
      PetscReal gUmax = 0.0;
      MPI_Comm  comm;

      PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
      PetscCallMPI(MPIU_Allreduce(&nInlet, &gIn, 1, MPIU_INT, MPI_SUM, comm));
      PetscCallMPI(MPIU_Allreduce(&nInletHits, &gHits, 1, MPIU_INT, MPI_SUM, comm));
      PetscCallMPI(MPIU_Allreduce(&nInletEmpty, &gEmpty, 1, MPIU_INT, MPI_SUM, comm));
      PetscCallMPI(MPIU_Allreduce(&uInMax, &gUmax, 1, MPIU_REAL, MPI_MAX, comm));
      PetscCall(PetscPrintf(comm, "FVM inlet sample: faces %" PetscInt_FMT " vertex-hits %" PetscInt_FMT " empty-faces %" PetscInt_FMT " |u|_max %g\n", gIn, gHits, gEmpty, (double)gUmax));
      printed = PETSC_TRUE;
    }
    PetscCall(VecRestoreArray(locF, &f));
  }
  if (locX_t) PetscCall(VecRestoreArrayRead(locX_t, &xt));
  PetscCall(VecRestoreArrayRead(locX, &x));
  if (jacobian) {
    if (JacP) {
      PetscCall(MatAssemblyBegin(JacP, MAT_FINAL_ASSEMBLY));
      PetscCall(MatAssemblyEnd(JacP, MAT_FINAL_ASSEMBLY));
    }
    if (Jac && Jac != JacP) {
      PetscCall(MatAssemblyBegin(Jac, MAT_FINAL_ASSEMBLY));
      PetscCall(MatAssemblyEnd(Jac, MAT_FINAL_ASSEMBLY));
    }
  }
  (void)ds;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode FVMIFunction(DM dm, PetscReal time, Vec locX, Vec locX_t, Vec locF, void *ctx)
{
  PetscFunctionBegin;
  PetscCall(FVMAssemble(dm, time, locX, locX_t, 0.0, locF, NULL, NULL, (AppCtx *)ctx, PETSC_TRUE, PETSC_FALSE));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode FVMIJacobian(DM dm, PetscReal time, Vec locX, Vec locX_t, PetscReal shift, Mat Jac, Mat JacP, void *ctx)
{
  PetscFunctionBegin;
  PetscCall(FVMAssemble(dm, time, locX, locX_t, shift, NULL, Jac, JacP, (AppCtx *)ctx, PETSC_FALSE, PETSC_TRUE));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode FVMSnesFunction(DM dm, Vec locX, Vec locF, void *ctx)
{
  PetscFunctionBegin;
  PetscCall(FVMAssemble(dm, 0.0, locX, NULL, 0.0, locF, NULL, NULL, (AppCtx *)ctx, PETSC_TRUE, PETSC_FALSE));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode FVMSnesJacobian(DM dm, Vec locX, Mat Jac, Mat JacP, void *ctx)
{
  PetscFunctionBegin;
  PetscCall(FVMAssemble(dm, 0.0, locX, NULL, 0.0, NULL, Jac, JacP, (AppCtx *)ctx, PETSC_FALSE, PETSC_TRUE));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Cell-centered FVM interpolation for non-nested ParMMG coarsening.
   PETSc's DMPlexComputeInterpolatorGeneral hardcodes PetscFV fields as
   NcField=1 / identity 1x1, so a 3-component velocity FV aborts
   ("quadrature 3 does not match coarse field 1"). Map each owned fine
   cell's centroid to the nearest coarse cell and copy the totDim=dim+1
   collocated block (u,v,w,p) with a 4x4 identity. PCMG + Galerkin pmat
   then builds the coarse operator as R A_f P. */
static PetscErrorCode FVMCreateInterpolation(DM dmCoarse, DM dmFine, Mat *interpolation, Vec *scaling)
{
  PetscSection          gsf, gsc;
  Vec                   cellGeom = NULL, pointVec = NULL;
  DM                    dmCell   = NULL;
  PetscSF               coarseCellSF = NULL;
  const PetscSFNode    *coarseCells  = NULL;
  const PetscScalar    *cga          = NULL;
  PetscInt             *ownedCells   = NULL;
  PetscInt              dim, totDim, cStart, cEnd, c, nOwned, nLoc, nMiss, m, n, i, d;
  PetscBool             ismatis;
  PetscLogDouble        t0, t1;
  PetscScalar           one = 1.0;

  PetscFunctionBegin;
  PetscCall(PetscTime(&t0));
  PetscCall(DMGetDimension(dmFine, &dim));
  totDim = dim + 1;
  PetscCall(DMGetGlobalSection(dmFine, &gsf));
  PetscCall(PetscSectionGetConstrainedStorageSize(gsf, &m));
  PetscCall(DMGetGlobalSection(dmCoarse, &gsc));
  PetscCall(PetscSectionGetConstrainedStorageSize(gsc, &n));
  PetscCall(PetscStrcmp(dmCoarse->mattype, MATIS, &ismatis));
  PetscCall(MatCreate(PetscObjectComm((PetscObject)dmCoarse), interpolation));
  PetscCall(MatSetSizes(*interpolation, m, n, PETSC_DETERMINE, PETSC_DETERMINE));
  PetscCall(MatSetType(*interpolation, ismatis ? MATAIJ : dmCoarse->mattype));
  PetscCall(MatSeqAIJSetPreallocation(*interpolation, 1, NULL));
  PetscCall(MatMPIAIJSetPreallocation(*interpolation, 1, NULL, 1, NULL));
  PetscCall(MatSetOption(*interpolation, MAT_NEW_NONZERO_ALLOCATION_ERR, PETSC_FALSE));
  PetscCall(MatSetUp(*interpolation));

  PetscCall(DMPlexGetGeometryFVM(dmFine, NULL, &cellGeom, NULL));
  PetscCall(VecGetDM(cellGeom, &dmCell));
  PetscCall(VecGetArrayRead(cellGeom, &cga));
  PetscCall(DMPlexGetHeightStratum(dmFine, 0, &cStart, &cEnd));

  nOwned = 0;
  for (c = cStart; c < cEnd; ++c) {
    PetscInt  gidx[8];
    PetscBool owned = PETSC_FALSE;

    PetscCall(FVMGlobalDofs(gsf, c, totDim, gidx, &owned));
    if (owned) ++nOwned;
  }
  PetscCall(PetscMalloc1(nOwned, &ownedCells));
  nOwned = 0;
  for (c = cStart; c < cEnd; ++c) {
    PetscInt  gidx[8];
    PetscBool owned = PETSC_FALSE;

    PetscCall(FVMGlobalDofs(gsf, c, totDim, gidx, &owned));
    if (owned) ownedCells[nOwned++] = c;
  }

  PetscCall(VecCreateSeq(PETSC_COMM_SELF, nOwned * dim, &pointVec));
  PetscCall(VecSetBlockSize(pointVec, dim));
  {
    PetscScalar *pV;

    PetscCall(VecGetArray(pointVec, &pV));
    for (i = 0; i < nOwned; ++i) {
      PetscFVCellGeom *cg = NULL;

      PetscCall(DMPlexPointLocalRead(dmCell, ownedCells[i], cga, &cg));
      for (d = 0; d < dim; ++d) pV[i * dim + d] = cg->centroid[d];
    }
    PetscCall(VecRestoreArray(pointVec, &pV));
  }
  PetscCall(VecRestoreArrayRead(cellGeom, &cga));

  nMiss = 0;
  nLoc  = 0;
  if (nOwned > 0) {
    PetscCall(DMLocatePoints(dmCoarse, pointVec, DM_POINTLOCATION_NEAREST, &coarseCellSF));
    PetscCall(PetscSFGetGraph(coarseCellSF, NULL, &nLoc, NULL, &coarseCells));
    PetscCheck(nLoc == nOwned, PETSC_COMM_SELF, PETSC_ERR_PLIB, "FVM interpolator: located %" PetscInt_FMT " != owned fine cells %" PetscInt_FMT, nLoc, nOwned);
    for (i = 0; i < nOwned; ++i) {
      PetscInt fidx[8], cidx[8], ccell, k;

      ccell = coarseCells[i].index;
      if (ccell < 0 || ccell == DMLOCATEPOINT_POINT_NOT_FOUND) {
        ++nMiss;
        continue;
      }
      PetscCall(FVMGlobalDofs(gsf, ownedCells[i], totDim, fidx, NULL));
      PetscCall(FVMGlobalDofs(gsc, ccell, totDim, cidx, NULL));
      if (cidx[0] < 0) {
        ++nMiss;
        continue;
      }
      for (k = 0; k < totDim; ++k) PetscCall(MatSetValues(*interpolation, 1, &fidx[k], 1, &cidx[k], &one, INSERT_VALUES));
    }
  }
  PetscCall(PetscSFDestroy(&coarseCellSF));
  PetscCall(VecDestroy(&pointVec));
  PetscCall(PetscFree(ownedCells));

  PetscCall(MatAssemblyBegin(*interpolation, MAT_FINAL_ASSEMBLY));
  PetscCall(MatAssemblyEnd(*interpolation, MAT_FINAL_ASSEMBLY));

  {
    MPI_Comm comm;
    PetscInt gOwned = 0, gMiss = 0;

    PetscCall(PetscObjectGetComm((PetscObject)dmFine, &comm));
    PetscCallMPI(MPIU_Allreduce(&nOwned, &gOwned, 1, MPIU_INT, MPI_SUM, comm));
    PetscCallMPI(MPIU_Allreduce(&nMiss, &gMiss, 1, MPIU_INT, MPI_SUM, comm));
    PetscCall(PetscTime(&t1));
    PetscCall(PetscPrintf(comm, "FVM interpolator: fine cells %" PetscInt_FMT " missing %" PetscInt_FMT " totDim %" PetscInt_FMT " %.3fs\n", gOwned, gMiss, totDim, (double)(t1 - t0)));
    PetscCheck(!gMiss, comm, PETSC_ERR_ARG_OUTOFRANGE, "FVM interpolator failed to locate %" PetscInt_FMT " fine cell centroids on the coarse mesh", gMiss);
  }

  PetscCall(MatViewFromOptions(*interpolation, NULL, "-interp_mat_view"));
  if (scaling) PetscCall(DMCreateInterpolationScale(dmCoarse, dmFine, *interpolation, scaling));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode SetupDiscretization(DM dm, AppCtx *user)
{
  MPI_Comm     comm;
  DM           cdm;
  PetscFV      fv[2];
  PetscInt     dim, d;
  const char  *comp[3] = {"u", "v", "w"};
  BcData      *bc      = user->bc;

  PetscFunctionBeginUser;
  user->dm = dm;
  PetscCall(PetscObjectGetComm((PetscObject)dm, &comm));
  PetscCall(DMGetDimension(dm, &dim));
  PetscCall(PetscFVCreate(comm, &fv[0]));
  PetscCall(PetscObjectSetName((PetscObject)fv[0], "velocity"));
  PetscCall(PetscObjectSetOptionsPrefix((PetscObject)fv[0], "vel_"));
  PetscCall(PetscFVSetNumComponents(fv[0], dim));
  PetscCall(PetscFVSetSpatialDimension(fv[0], dim));
  PetscCall(PetscFVSetType(fv[0], PETSCFVUPWIND));
  for (d = 0; d < dim; ++d) PetscCall(PetscFVSetComponentName(fv[0], d, comp[d]));
  PetscCall(PetscFVSetFromOptions(fv[0]));
  PetscCall(PetscFVSetUp(fv[0]));
  PetscCall(PetscFVCreate(comm, &fv[1]));
  PetscCall(PetscObjectSetName((PetscObject)fv[1], "pressure"));
  PetscCall(PetscObjectSetOptionsPrefix((PetscObject)fv[1], "pres_"));
  PetscCall(PetscFVSetNumComponents(fv[1], 1));
  PetscCall(PetscFVSetSpatialDimension(fv[1], dim));
  PetscCall(PetscFVSetType(fv[1], PETSCFVUPWIND));
  PetscCall(PetscFVSetComponentName(fv[1], 0, "p"));
  PetscCall(PetscFVSetFromOptions(fv[1]));
  PetscCall(PetscFVSetUp(fv[1]));
  PetscCall(DMSetField(dm, 0, NULL, (PetscObject)fv[0]));
  PetscCall(DMSetField(dm, 1, NULL, (PetscObject)fv[1]));
  PetscCall(DMCreateDS(dm));

  PetscCall(MeshEstimateHCell(dm, &user->hCell));
  PetscCall(PetscPrintf(comm, "FVM collocated cell-centered NS, h = %g, %s\n", (double)user->hCell, user->stabilization ? "upwind+Rhie-Chow" : "central (no Rhie-Chow)"));
  PetscCall(PetscPrintf(comm, "Face Sets: num_inlets=%" PetscInt_FMT " num_walls=%" PetscInt_FMT " num_outlets=%" PetscInt_FMT "\n", bc->numInlets, bc->numWalls, bc->numOutlets));
  for (d = 0; d < bc->numInlets; ++d) {
    PetscCall(PetscPrintf(comm, "  inlet%" PetscInt_FMT " Face Set %" PetscInt_FMT "\n", bc->inletNumbers[d], bc->inletIds[d]));
  }
  PetscCall(PetscPrintf(comm, "Outlet BC: prescribed pressure in the face flux\n"));

  for (cdm = dm;;) {
    DM ccdm;
    PetscCall(DMGetCoarseDM(cdm, &ccdm));
    if (!ccdm) break;
    PetscCall(DMCopyDisc(cdm, ccdm));
    cdm = ccdm;
  }
  for (cdm = dm; cdm;) {
    PetscCall(DMPlexCreateClosureIndex(cdm, NULL));
    PetscCall(DMGetCoarseDM(cdm, &cdm));
  }
  for (cdm = dm; cdm;) {
    cdm->ops->createinjection     = NULL;
    cdm->ops->createinterpolation = FVMCreateInterpolation;
    PetscCall(DMGetCoarseDM(cdm, &cdm));
  }
  /* The prescribed outlet pressure fixes the pressure level. A constant
     mode is a nullspace of the stabilization block alone, but not of the
     Schur complement. PCFieldSplit would propagate a field nullspace to it. */
  PetscCall(PetscFVDestroy(&fv[0]));
  PetscCall(PetscFVDestroy(&fv[1]));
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

static PetscErrorCode SolveSteadyNS(DM dm, AppCtx *user, const char *label)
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
  PetscCall(DMSNESSetFunctionLocal(dm, FVMSnesFunction, user));
  PetscCall(DMSNESSetJacobianLocal(dm, FVMSnesJacobian, user));
  PetscCall(DMPlexCreateClosureIndex(dm, NULL));
  PetscCall(DMCreateGlobalVector(dm, &u));
  PetscCall(VecSet(u, 0.0));
  PetscCall(SNESSetFromOptions(snes));
  if (user->vtkMonitor) {
    KSP ksp;
    PetscCall(VtkMonitorEnsureDir(user->vtkMonitorDir));
    PetscCall(SNESGetKSP(snes, &ksp));
    vtkctx.dm   = dm;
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
  PetscCall(FVMIFunction(dm, time, locX, locX_t, locF, ctx));
  PetscCallMPI(MPI_Barrier(comm));
  PetscCall(PetscTime(&t1));
  PetscCall(PetscSNPrintf(msg, sizeof(msg), "IFunction %.3fs", (double)(t1 - t0)));
  PetscCall(TimingNote(comm, user, 6, msg));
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
  PetscCall(TimingNote(comm, user, 6, "IJacobian begin"));
  PetscCallMPI(MPI_Barrier(comm));
  PetscCall(PetscTime(&t0));
  PetscCall(FVMIJacobian(dm, time, locX, locX_t, X_tShift, Jac, JacP, ctx));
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

static PetscErrorCode SolveNS(DM dm, AppCtx *user)
{
  TS            ts;
  SNES          snes;
  Vec           u;
  VtkMonitorCtx vtkctx;
  PetscReal     dt;

  PetscFunctionBeginUser;
  PetscCall(TSCreate(PETSC_COMM_WORLD, &ts));
  PetscCall(DMSetApplicationContext(dm, user));
  PetscCall(DMPlexCreateClosureIndex(dm, NULL));
  PetscCall(DMCreateGlobalVector(dm, &u));
  PetscCall(VecSet(u, 0.0));
  PetscCall(TSSetDM(ts, dm));
  PetscCall(DMTSSetIFunctionLocal(dm, LoggedIFunction, user));
  PetscCall(DMTSSetIJacobianLocal(dm, LoggedIJacobian, user));
  PetscCall(TSSetExactFinalTime(ts, TS_EXACTFINALTIME_STEPOVER));
  PetscCall(TSSetType(ts, TSBDF));
  PetscCall(TSBDFSetOrder(ts, 2));
  PetscCall(TSSetFromOptions(ts));
  if (user->dt > 0.0) PetscCall(TSSetTimeStep(ts, user->dt));
  PetscCall(TSGetTimeStep(ts, &dt));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)ts), "Time step dt = %g (TS + Rhie-Chow)\n", (double)dt));

  {
    KSP            ksp;
    PetscLogDouble now;

    PetscCall(PetscTime(&now));
    user->tSolve = now;
    user->tLast  = now;
    PetscCall(TSGetSNES(ts, &snes));
    PetscCall(SNESGetKSP(snes, &ksp));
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
  PetscCall(TSSolve(ts, u));
  PetscCall(PetscObjectSetName((PetscObject)u, "Solution"));
  PetscCall(VecViewFromOptions(u, NULL, "-sol_vec_view"));
  PetscCall(VecDestroy(&u));
  PetscCall(TSDestroy(&ts));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode Run(void)
{
  AppCtx user;
  DM              dm;
  BcConfig        boundary;
  const BcConfig *config;
  PetscBool       audit = PETSC_FALSE;

  PetscFunctionBegin;
  PetscCall(PetscMemzero(&user, sizeof(user)));
  PetscCall(BcConfigFromOptions(PETSC_COMM_WORLD, PETSC_FALSE, &boundary, &config, &audit));
  PetscCall(ProcessOptions(&user));
  PetscCheck(user.meshfile[0], PETSC_COMM_WORLD, PETSC_ERR_USER, "Must provide -mesh <file.e>");

  PetscCall(BcDataCreate(PETSC_COMM_WORLD, &user.bc));
  PetscCall(BcDataReadExodus(PETSC_COMM_WORLD, user.meshfile, user.bc, config));
  user.bc->inletScale = user.inletScale;
  PetscCall(BcDataLoadTimeTables(PETSC_COMM_WORLD, user.bc, config, (PetscBool)(user.physics == PHYS_STEADY_NS)));
  if (audit) {
    PetscCall(BcDataAudit(PETSC_COMM_WORLD, user.meshfile, user.bc));
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "BC_AUDIT outlet_model=face_pressure\n"));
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

  if (user.physics == PHYS_NS) PetscCall(SolveNS(dm, &user));
  else PetscCall(SolveSteadyNS(dm, &user, "Steady NS FVM"));

  PetscCall(DMDestroy(&dm));
  PetscCall(BcDataDestroy(&user.bc));
  g_app = NULL;
  PetscFunctionReturn(PETSC_SUCCESS);
}

int main(int argc, char **argv)
{
  PetscFunctionBeginUser;
  PetscCall(PetscInitialize(&argc, &argv, NULL, help));
  PetscCall(CheckRetiredOptions(PETSC_COMM_WORLD, PETSC_FALSE));
  PetscCall(ConfigureOptionsFile(PETSC_COMM_WORLD));
  PetscCall(Run());
  PetscCall(PetscFinalize());
  return 0;
}
