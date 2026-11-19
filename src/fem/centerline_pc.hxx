#pragma once

#include <petsc.h>
#include <petscdm.h>
#include <petscksp.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct CenterlinePC_t CenterlinePC;

PetscErrorCode CoarseMeshPCCreate(DM fine, DM coarse, CenterlinePC **pc);
PetscErrorCode BenchmarkReportASM(PC pc);
/* outletRo: one kinematic resistance per outlet, graph order side5..side60. NULL keeps Ro = 0. */
PetscErrorCode CenterlinePCCreate(MPI_Comm comm, const char *graphfile, PetscReal nu, PetscReal dt, PetscInt nRo, const PetscReal outletRo[], CenterlinePC **cl);
/* Rebuild A_cl when the TS step changes. (3.13) uses the current Δt; β=0 stays frozen only while Δt is fixed. */
PetscErrorCode CenterlinePCSetTimeStep(CenterlinePC *cl, PetscReal dt, const PetscReal outletRo[]);
PetscErrorCode CenterlinePCSetupTransfer(CenterlinePC *cl, DM dm);
PetscErrorCode CenterlinePCSetMultiplicative(CenterlinePC *cl, PetscBool multiplicative);
PetscErrorCode CenterlinePCAttachKSP(CenterlinePC *cl, KSP ksp);
PetscErrorCode CenterlinePCApplyRAS(CenterlinePC *, Vec, Vec);
PetscErrorCode CenterlinePCApplyCoarse(CenterlinePC *, Vec, Vec);
typedef struct CenterlineErrorGeometry_t CenterlineErrorGeometry;
PetscErrorCode CenterlineErrorGeometryCreate(DM, const char *, CenterlineErrorGeometry **);
PetscErrorCode CenterlineErrorMeasure(CenterlineErrorGeometry *, Vec, PetscReal[3]);
PetscErrorCode CenterlineErrorGeometryDestroy(CenterlineErrorGeometry **);
PetscErrorCode CenterlinePCDestroy(CenterlinePC **cl);

#ifdef __cplusplus
}
#endif
