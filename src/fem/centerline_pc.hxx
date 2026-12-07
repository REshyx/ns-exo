#pragma once

#include <petsc.h>
#include <petscdm.h>
#include <petscksp.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct CenterlinePC_t CenterlinePC;
typedef struct BenchmarkCyclePC_t BenchmarkCyclePC;

PetscErrorCode CoarseMeshPCCreate(DM fine, DM coarse, CenterlinePC **pc);
PetscErrorCode BenchmarkReportASM(PC pc);
/* outletRo: one kinematic resistance per outlet, graph order side5..side60. NULL keeps Ro = 0. */
PetscErrorCode CenterlinePCCreate(MPI_Comm comm, const char *graphfile, PetscReal nu, PetscReal dt, PetscInt nRo, const PetscReal outletRo[], CenterlinePC **cl);
/* Rebuild A_cl when the TS step changes. (3.13) uses the current Δt; β=0 stays frozen only while Δt is fixed. */
PetscErrorCode CenterlinePCSetTimeStep(CenterlinePC *cl, PetscReal dt, const PetscReal outletRo[]);
PetscErrorCode CenterlinePCSetupTransfer(CenterlinePC *cl, DM dm);
PetscErrorCode CenterlinePCSetMultiplicative(CenterlinePC *cl, PetscBool multiplicative);
PetscErrorCode CenterlinePCAttachKSP(CenterlinePC *cl, KSP ksp);
/* Explicit fixed linear-cycle pilot. kind: ras,ras2,additive,pre-coarse,
   pre-coarse-post in that order. Legacy Attach and defaults are unchanged.
   The returned context is borrowed until its KSP/PC is destroyed. */
PetscErrorCode BenchmarkCycleAttach(KSP, CenterlinePC *, PetscInt, BenchmarkCyclePC **);
/* Borrow the registered ASM owner for synchronous fine-pattern notification.
   A null result means the cycle and the supplied coarse registry disagree. */
PetscErrorCode BenchmarkCycleGetFinePatternLocal(BenchmarkCyclePC *, CenterlinePC *, PC *);
PetscErrorCode BenchmarkCycleBegin(BenchmarkCyclePC *);
PetscErrorCode BenchmarkCycleReport(BenchmarkCyclePC *, PetscInt);
PetscErrorCode BenchmarkCycleReportASM(BenchmarkCyclePC *);
PetscErrorCode CenterlinePCApplyRAS(CenterlinePC *, Vec, Vec);
PetscErrorCode CenterlinePCApplyCoarse(CenterlinePC *, Vec, Vec);

/* Synchronous, explicit notification for an in-place fine-matrix graph change.
   Prepare must precede the graph replacement; Commit must follow it before any
   setup/apply. The caller must also notify the associated outer shell through
   the shared PC protocol; this API handles only cl's inner/post/coarse objects.
   cl and its PC/KSP/Mat owners must outlive Destroy. The plan borrows
   these objects and must never be composed onto a Mat or retained across calls.
   Prepare only validates. Destroy without Commit is an unchanged cancellation.
   A warm 3D PtAP must use changed as its existing fine operand; an unassociated
   fresh Mat (including separate Jac vs P) is rejected without a future-fine-P
   contract. This notification does not cover arbitrary operator changes that
   bypass it. A distinct post PC is unsupported without per-owner SINGLEIS
   setup notification; NULL/shared/alias post is supported. Counters describe
   this rank's known PC registry, not MPI sums. */
typedef struct CenterlineFinePatternPlan_t CenterlineFinePatternPlan;
typedef struct {
  PetscInt  pcs_seen, unique_pcs, operators_unset, unassociated;
  PetscInt  matched, invalidated, asm_domains_verified;
  PetscBool singleis_reapplied;
  PetscBool galerkin_product_present, galerkin_product_matched, galerkin_product_dropped, galerkin_rebuild_pending;
  PetscBool coarse_ksp_preserved, coarse_vectors_preserved, physical_coarse_retained;
} CenterlineFinePatternSummary;
PetscErrorCode CenterlinePCPrepareFinePatternChange(CenterlinePC *, Mat changed, CenterlineFinePatternPlan **);
PetscErrorCode CenterlinePCCommitFinePatternChange(CenterlineFinePatternPlan *, CenterlineFinePatternSummary *);
PetscErrorCode CenterlinePCDestroyFinePatternPlan(CenterlineFinePatternPlan **);

typedef struct CenterlineErrorGeometry_t CenterlineErrorGeometry;
PetscErrorCode CenterlineErrorGeometryCreate(DM, const char *, CenterlineErrorGeometry **);
PetscErrorCode CenterlineErrorMeasure(CenterlineErrorGeometry *, Vec, PetscReal[3]);
PetscErrorCode CenterlineErrorGeometryDestroy(CenterlineErrorGeometry **);
PetscErrorCode CenterlinePCDestroy(CenterlinePC **cl);

#ifdef __cplusplus
}
#endif
