#include "centerline_pc.hxx"
#include "fine_pattern_pc.hxx"
#include "mesh_transfer.hxx"
#include "bench_cycle_core.hxx"

#include <petscdmplex.h>
#include <petscpc.h>
#include <petscksp.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <memory>
#include <numeric>
#include <cstdio>
#include <cstring>
#include <vector>

/* Paper leaves γ_cl > 0 free. h_cl is the 1D element length. */
#define CL_GAMMA 1.0
#define CL_NBIN 24

struct ClBounds {
  PetscReal lo[3], hi[3];
  PetscInt begin, end, left, right;
};

struct CenterlinePC_t {
  MPI_Comm    comm;
  PetscMPIInt rank;
  PetscInt    n, nseg, nterm, n_u, ncl;
  PetscReal  *xyz, *r;
  PetscInt   *seg, *eu0, *eu1, *term_pt, *term_inlet;
  char       *term_name;
  PetscInt   *inlet_u, *outlet_u, *outlet_node;
  PetscReal  *outlet_As, *outlet_Ro;
  PetscReal  *tangent;
  PetscInt    n_inlet, n_outlet;
  PetscReal   nu, dt;
  PetscReal   gamma, weight;
  PetscBool   galerkin, residual, diagnostic, fullPressure, multiplicative;
  PetscReal   pressureRadius;   /* >0: pressure support restricted to dist <= pressureRadius*r0; <=0: keep -centerline_full_pressure */
  PetscInt    applications;
  Mat         A, Rt, E;
  Vec         ycl, zcl, ywork, fineResidual, fineImage;
  PetscInt     coarseSubcommSize;
  PetscInt     subRank;
  PetscInt     subRows;
  MPI_Comm     subComm;
  Mat          subA;
  KSP          subKSP;
  Vec          subY, subZ, subYFull, subZFull;
  PetscInt     subM;
  PetscBool    subBuilt;
  PetscInt     dbgRank;
  PetscInt    *subCounts;
  KSP         ksp;
  PC          inner, post;
  PetscInt    postLevels;
  PetscInt    searchMode, velocityBasis;
  PetscInt   *bin_off, *bin_seg;
  PetscReal   xmin[3], hbin[3];
  ClBounds   *bounds;
  PetscInt   *searchEdges, nBounds;
};

/* This short-lived plan deliberately owns no PC/KSP/Mat. In particular, do not
   put it in a Mat's composed data: the associated PC already owns that Mat.
   The shared local-PC plan holds only short-lived IS witnesses; its A/P strong
   references are limited to Commit's NULL -> restore roundtrip. */
struct CenterlineFinePatternPlan_t {
  CenterlinePC *cl = nullptr;
  Mat changed = nullptr, transfer = nullptr, coarse = nullptr;
  KSP coarseKSP = nullptr;
  PC coarsePC = nullptr, inner = nullptr, post = nullptr;
  Vec rhs = nullptr, solution = nullptr;
  PetscBool galerkin = PETSC_FALSE, productMatched = PETSC_FALSE, coarsePending = PETSC_FALSE, committed = PETSC_FALSE;
  PetscObjectState transferState = 0, coarseState = 0;
  std::array<PetscInt, 10> transferLayout = {}, coarseLayout = {};
  fine_pattern_pc::Plan *local = nullptr;
  ~CenterlineFinePatternPlan_t() { (void)fine_pattern_pc::Destroy(&local); }
};

static PetscErrorCode ClPatternSupported(MPI_Comm comm, PetscInt bad, const char *message)
{
  PetscInt any;

  PetscFunctionBegin;
  PetscCallMPI(MPI_Allreduce(&bad, &any, 1, MPIU_INT, MPI_MAX, comm));
  PetscCheck(!any, comm, PETSC_ERR_SUP, "RC_PATTERN_CENTERLINE_UNSUPPORTED: %s", message);
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ClPatternLayout(Mat matrix, std::array<PetscInt, 10> *layout)
{
  PetscFunctionBegin;
  PetscCall(MatGetSize(matrix, &(*layout)[0], &(*layout)[1]));
  PetscCall(MatGetLocalSize(matrix, &(*layout)[2], &(*layout)[3]));
  PetscCall(MatGetOwnershipRange(matrix, &(*layout)[4], &(*layout)[5]));
  PetscCall(MatGetOwnershipRangeColumn(matrix, &(*layout)[6], &(*layout)[7]));
  PetscCall(MatGetBlockSizes(matrix, &(*layout)[8], &(*layout)[9]));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Check a coarse Vec against an already materialized PtAP layout. No vectors
   are created by the notification, and no unassociated coarse object is reset. */
static PetscErrorCode ClPatternVectorLayout(Vec vector, const std::array<PetscInt, 10> &matrix, PetscBool right, PetscInt *bad)
{
  PetscInt size, localSize, begin, end;

  PetscFunctionBegin;
  PetscCall(VecGetSize(vector, &size));
  PetscCall(VecGetLocalSize(vector, &localSize));
  PetscCall(VecGetOwnershipRange(vector, &begin, &end));
  if (size != matrix[right ? 1 : 0] || localSize != matrix[right ? 3 : 2] || begin != matrix[right ? 6 : 4] || end != matrix[right ? 7 : 5]) *bad = 1;
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Only the project's existing PtAP -> PREONLY/LU chain is supported. Keeping
   that KSP object preserves its configured prefix, solver package and factor
   settings. A graph notification must not silently replace unknown solvers. */
static PetscErrorCode ClPatternCoarseBinding(CenterlineFinePatternPlan *plan, PetscInt *bad)
{
  CenterlinePC *cl = plan->cl;
  PetscBool preonly, lu, reuse, inplace, hasA, hasP;
  PC pc;
  Mat a, p;

  PetscFunctionBegin;
  if (!plan->productMatched && !plan->coarsePending) PetscFunctionReturn(PETSC_SUCCESS);
  if (!cl->ksp || !cl->ycl || !cl->zcl) { *bad = 1; PetscFunctionReturn(PETSC_SUCCESS); }
  PetscCall(PetscObjectTypeCompare((PetscObject)cl->ksp, KSPPREONLY, &preonly));
  /* ClSetCoarseSolver creates this PC together with cl->ksp; it is not a
     caller-provided unset KSP, so this getter does not manufacture a PC. */
  PetscCall(KSPGetPC(cl->ksp, &pc));
  if (plan->coarsePC && pc != plan->coarsePC) *bad = 1;
  plan->coarsePC = pc;
  PetscCall(PetscObjectTypeCompare((PetscObject)pc, PCLU, &lu));
  PetscCall(PCGetReusePreconditioner(pc, &reuse));
  PetscCall(PCGetOperatorsSet(pc, &hasA, &hasP));
  if (!preonly || !lu || reuse) *bad = 1;
  if (lu) {
    PetscCall(PCFactorGetUseInPlace(pc, &inplace));
    if (inplace) *bad = 1;
  }
  if (plan->coarsePending) {
    /* A second graph notification can precede the next coarse setup. It must
       recognize our detached state without manufacturing placeholder Mats. */
    if (hasA || hasP) *bad = 1;
  } else if (!hasA || !hasP) *bad = 1;
  else {
    PetscCall(PCGetOperators(pc, &a, &p));
    if (a != plan->coarse || p != plan->coarse) *bad = 1;
  }
  PetscCall(ClPatternVectorLayout(cl->ycl, plan->coarseLayout, PETSC_FALSE, bad));
  PetscCall(ClPatternVectorLayout(cl->zcl, plan->coarseLayout, PETSC_TRUE, bad));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ClPatternInspectProduct(CenterlineFinePatternPlan *plan, PetscInt *bad)
{
  Mat a = nullptr, b = nullptr, c = nullptr;
  MatProductType product;
  const auto &e = plan->transferLayout;
  const auto &q = plan->coarseLayout;

  PetscFunctionBegin;
  if (!plan->galerkin || !plan->coarse) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(MatProductGetType(plan->coarse, &product));
  PetscCall(MatProductGetMats(plan->coarse, &a, &b, &c));
  /* MatGalerkin(E,P,E) calls MatPtAP(P,E), whose public product operands are
     exactly (P,E,NULL). Cleared product metadata is unsupported, not guessed. */
  if (product != MATPRODUCT_PtAP || !a || b != plan->transfer || c) *bad = 1;
  plan->productMatched = (PetscBool)(a == plan->changed);
  if (q[0] != e[1] || q[1] != e[1] || q[2] != e[3] || q[3] != e[3] || q[4] != e[6] || q[5] != e[7] || q[6] != e[6] || q[7] != e[7]) *bad = 1;
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CenterlinePCPrepareFinePatternChange(CenterlinePC *cl, Mat changed, CenterlineFinePatternPlan **output)
{
  std::unique_ptr<CenterlineFinePatternPlan> plan(new CenterlineFinePatternPlan);
  PetscInt bad = 0, modes[8], low[8], high[8];
  int comparison;

  PetscFunctionBegin;
  PetscCheck(cl && changed, PETSC_COMM_SELF, PETSC_ERR_ARG_NULL, "Fine-pattern notification needs cl and changed Mat");
  PetscCheck(output && !*output, cl->comm, PETSC_ERR_ARG_WRONGSTATE, "Fine-pattern plan output must be empty");
  PetscCallMPI(MPI_Comm_compare(cl->comm, PetscObjectComm((PetscObject)changed), &comparison));
  modes[0] = cl->galerkin; modes[1] = !!cl->A; modes[2] = !!cl->ksp;
  modes[3] = !!cl->ycl; modes[4] = !!cl->zcl; modes[5] = !!cl->E;
  modes[6] = !!cl->inner; modes[7] = !!cl->post;
  PetscCallMPI(MPI_Allreduce(modes, low, 8, MPIU_INT, MPI_MIN, cl->comm));
  PetscCallMPI(MPI_Allreduce(modes, high, 8, MPIU_INT, MPI_MAX, cl->comm));
  if (comparison != MPI_IDENT && comparison != MPI_CONGRUENT) bad = 1;
  if (!std::equal(low, low + 8, high) || !cl->E || changed == cl->E || changed == cl->Rt || changed == cl->A) bad = 1;
  PetscCall(ClPatternSupported(cl->comm, bad, "mode/object registry, communicator or fine-only matrix contract"));
  PetscCall(ClPatternSupported(cl->comm, cl->post && cl->post != cl->inner,
    "RC_PATTERN_CENTERLINE_DISTINCT_POST_UNSUPPORTED: a consumable SINGLEIS hint needs an audited per-owner setup protocol; only shared/alias post is supported"));
  plan->cl = cl; plan->changed = changed; plan->transfer = cl->E; plan->coarse = cl->A;
  plan->coarseKSP = cl->ksp; plan->inner = cl->inner; plan->post = cl->post;
  plan->rhs = cl->ycl; plan->solution = cl->zcl; plan->galerkin = cl->galerkin;
  PetscCall(ClPatternLayout(cl->E, &plan->transferLayout));
  PetscCall(PetscObjectStateGet((PetscObject)cl->E, &plan->transferState));
  if (cl->galerkin) {
    plan->coarsePending = (PetscBool)(!cl->A && cl->ksp);
    if (!cl->A && !cl->ksp && (cl->ycl || cl->zcl)) bad = 1;
    if (plan->coarsePending) {
      const auto &e = plan->transferLayout;
      plan->coarseLayout = {e[1], e[1], e[3], e[3], e[6], e[7], e[6], e[7], e[9], e[9]};
      PetscCall(ClPatternCoarseBinding(plan.get(), &bad));
    }
    if (cl->A) {
      if (!cl->ksp || !cl->ycl || !cl->zcl) bad = 1;
      PetscCall(ClPatternLayout(cl->A, &plan->coarseLayout));
      PetscCall(PetscObjectStateGet((PetscObject)cl->A, &plan->coarseState));
      PetscCall(ClPatternInspectProduct(plan.get(), &bad));
      PetscCall(ClPatternCoarseBinding(plan.get(), &bad));
    }
  }
  PetscInt matched = plan->productMatched, matchMin, matchMax;
  PetscCallMPI(MPI_Allreduce(&matched, &matchMin, 1, MPIU_INT, MPI_MIN, cl->comm));
  PetscCallMPI(MPI_Allreduce(&matched, &matchMax, 1, MPIU_INT, MPI_MAX, cl->comm));
  PetscCall(ClPatternSupported(cl->comm, bad || matchMin != matchMax, "PtAP operands/layout or PREONLY/LU coarse binding"));
  /* A fresh, currently unassociated J may be bound to this shell after the
     callback. Without an explicit future-fine-P contract, preserving a warm
     old product here would permit its next MAT_REUSE_MATRIX on a different
     graph. Refuse before replacing the fine graph, rather than guessing that
     the new J is unrelated forever or destroying an unrelated old operator. */
  PetscCall(ClPatternSupported(cl->comm, plan->galerkin && plan->coarse && !plan->productMatched,
    "RC_PATTERN_CENTERLINE_FUTURE_FINE_P_REQUIRED: warm PtAP fine operand differs from changed Mat; separate Jac and warm fresh-Mat transitions are unsupported"));
  fine_pattern_pc::Policy policy; // nested or unknown shells are not allowed here
  PetscCall(fine_pattern_pc::Prepare({cl->inner, cl->post}, changed, policy, &plan->local));
  *output = plan.release();
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CenterlinePCCommitFinePatternChange(CenterlineFinePatternPlan *plan, CenterlineFinePatternSummary *summary)
{
  CenterlinePC *cl;
  PetscInt bad = 0;
  PetscObjectState state;
  std::array<PetscInt, 10> layout;
  fine_pattern_pc::Summary local;

  PetscFunctionBegin;
  PetscCheck(plan && summary, PETSC_COMM_SELF, PETSC_ERR_ARG_NULL, "Fine-pattern commit needs plan and summary");
  cl = plan->cl;
  PetscCall(PetscMemzero(summary, sizeof(*summary)));
  if (plan->committed || cl->galerkin != plan->galerkin || cl->E != plan->transfer || cl->A != plan->coarse || cl->ksp != plan->coarseKSP || cl->inner != plan->inner || cl->post != plan->post || cl->ycl != plan->rhs || cl->zcl != plan->solution) bad = 1;
  PetscCall(ClPatternSupported(cl->comm, bad, "plan already committed or owner registry changed after Prepare"));
  PetscCall(ClPatternLayout(cl->E, &layout));
  PetscCall(PetscObjectStateGet((PetscObject)cl->E, &state));
  if (layout != plan->transferLayout || state != plan->transferState) bad = 1;
  if (plan->galerkin && plan->coarse) {
    PetscCall(ClPatternLayout(cl->A, &layout));
    PetscCall(PetscObjectStateGet((PetscObject)cl->A, &state));
    if (layout != plan->coarseLayout || state != plan->coarseState) bad = 1;
    const PetscBool matched = plan->productMatched;
    PetscCall(ClPatternInspectProduct(plan, &bad));
    if (matched != plan->productMatched) bad = 1;
    PetscCall(ClPatternCoarseBinding(plan, &bad));
  } else if (plan->coarsePending) PetscCall(ClPatternCoarseBinding(plan, &bad));
  PetscCall(ClPatternSupported(cl->comm, bad, "transfer/coarse snapshot, product association or coarse solver changed"));
  PetscCall(fine_pattern_pc::Commit(plan->local, &local));
  summary->pcs_seen = local.pcs_seen; summary->unique_pcs = local.unique_pcs;
  summary->operators_unset = local.operators_unset; summary->unassociated = local.unassociated;
  summary->matched = local.matched; summary->invalidated = local.invalidated;
  summary->asm_domains_verified = local.asm_domains_verified; summary->singleis_reapplied = local.singleis_reapplied;
  summary->galerkin_product_present = (PetscBool)(plan->galerkin && plan->coarse);
  summary->galerkin_product_matched = plan->productMatched;
  summary->physical_coarse_retained = (PetscBool)!plan->galerkin;
  if (plan->productMatched) {
    /* Public NULL -> new-operator identity transition resets PC's cached matrix
       states without deleting configured KSP/PC settings or coarse work Vecs.
       The unchanged E/layout defines the same coarse Vec distribution. The
       next original SetUp sees A == NULL and uses MAT_INITIAL_MATRIX; its new
       KSPSetOperators + KSPSetUp rebuilds the LU symbolic and numeric phases. */
    PetscCall(KSPSetOperators(cl->ksp, NULL, NULL));
    PetscCall(MatDestroy(&cl->A));
    summary->galerkin_product_dropped = PETSC_TRUE;
    summary->coarse_ksp_preserved = PETSC_TRUE;
    summary->coarse_vectors_preserved = PETSC_TRUE;
  }
  summary->galerkin_rebuild_pending = (PetscBool)(plan->galerkin && !cl->A && cl->ksp);
  plan->committed = PETSC_TRUE;
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CenterlinePCDestroyFinePatternPlan(CenterlineFinePatternPlan **plan)
{
  PetscFunctionBegin;
  if (plan && *plan) {
    PetscCall(fine_pattern_pc::Destroy(&(*plan)->local));
    delete *plan;
    *plan = nullptr;
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ClSkipLine(FILE *fp, char *buf, size_t n)
{
  PetscFunctionBegin;
  while (fgets(buf, (int)n, fp)) {
    char *p = buf;
    while (*p == ' ' || *p == '\t' || *p == '\r') ++p;
    if (*p == '#' || *p == '\n' || *p == '\0') continue;
    if (p != buf) memmove(buf, p, strlen(p) + 1);
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  SETERRQ(PETSC_COMM_SELF, PETSC_ERR_FILE_READ, "unexpected EOF in centerline graph");
}

static PetscErrorCode ClLoadGraph(CenterlinePC *cl, const char *path)
{
  FILE     *fp = NULL;
  char      buf[512];
  PetscInt  i, a, b, pid, ini;

  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(cl->comm, &cl->rank));
  if (cl->rank == 0) {
    fp = fopen(path, "r");
    PetscCheck(fp, PETSC_COMM_SELF, PETSC_ERR_FILE_OPEN, "cannot open centerline graph %s", path);
    PetscCall(ClSkipLine(fp, buf, sizeof(buf)));
    PetscCheck(sscanf(buf, "%" PetscInt_FMT " %" PetscInt_FMT " %" PetscInt_FMT, &cl->n, &cl->nseg, &cl->nterm) == 3, PETSC_COMM_SELF, PETSC_ERR_FILE_UNEXPECTED, "bad header in %s: %s", path, buf);
  }
  {
    PetscInt hdr[3];
    hdr[0] = cl->n;
    hdr[1] = cl->nseg;
    hdr[2] = cl->nterm;
    PetscCallMPI(MPI_Bcast(hdr, 3, MPIU_INT, 0, cl->comm));
    cl->n     = hdr[0];
    cl->nseg  = hdr[1];
    cl->nterm = hdr[2];
  }
  PetscCheck(cl->n > 1 && cl->nseg > 0 && cl->nterm > 0, cl->comm, PETSC_ERR_ARG_WRONG, "empty centerline graph");
  PetscCall(PetscMalloc2(3 * cl->n, &cl->xyz, cl->n, &cl->r));
  PetscCall(PetscMalloc3(2 * cl->nseg, &cl->seg, cl->nterm, &cl->term_pt, cl->nterm, &cl->term_inlet));
  PetscCall(PetscCalloc1(cl->nterm * 64, &cl->term_name));
  if (cl->rank == 0) {
    for (i = 0; i < cl->n; ++i) {
      PetscCall(ClSkipLine(fp, buf, sizeof(buf)));
      PetscCheck(sscanf(buf, "%lf %lf %lf %lf", &cl->xyz[3 * i], &cl->xyz[3 * i + 1], &cl->xyz[3 * i + 2], &cl->r[i]) == 4, PETSC_COMM_SELF, PETSC_ERR_FILE_UNEXPECTED, "bad point %" PetscInt_FMT, i);
    }
    for (i = 0; i < cl->nseg; ++i) {
      PetscCall(ClSkipLine(fp, buf, sizeof(buf)));
      PetscCheck(sscanf(buf, "%" PetscInt_FMT " %" PetscInt_FMT, &a, &b) == 2, PETSC_COMM_SELF, PETSC_ERR_FILE_UNEXPECTED, "bad seg %" PetscInt_FMT, i);
      cl->seg[2 * i]     = a;
      cl->seg[2 * i + 1] = b;
    }
    cl->n_inlet = 0;
    for (i = 0; i < cl->nterm; ++i) {
      char name[64];
      PetscCall(ClSkipLine(fp, buf, sizeof(buf)));
      PetscCheck(sscanf(buf, "%" PetscInt_FMT " %63s %" PetscInt_FMT, &pid, name, &ini) == 3, PETSC_COMM_SELF, PETSC_ERR_FILE_UNEXPECTED, "bad terminal %" PetscInt_FMT, i);
      cl->term_pt[i]    = pid;
      cl->term_inlet[i] = ini;
      PetscCall(PetscStrncpy(cl->term_name + 64 * i, name, 64));
      if (ini) cl->n_inlet++;
      PetscCall(PetscPrintf(cl->comm, "  terminal %s point %" PetscInt_FMT " %s d-match in graph file\n", name, pid, ini ? "inlet" : "outlet"));
    }
    fclose(fp);
  } else cl->n_inlet = 0;
  PetscCallMPI(MPI_Bcast(cl->xyz, 3 * cl->n, MPIU_REAL, 0, cl->comm));
  PetscCallMPI(MPI_Bcast(cl->r, cl->n, MPIU_REAL, 0, cl->comm));
  PetscCallMPI(MPI_Bcast(cl->seg, 2 * cl->nseg, MPIU_INT, 0, cl->comm));
  PetscCallMPI(MPI_Bcast(cl->term_pt, cl->nterm, MPIU_INT, 0, cl->comm));
  PetscCallMPI(MPI_Bcast(cl->term_inlet, cl->nterm, MPIU_INT, 0, cl->comm));
  PetscCallMPI(MPI_Bcast(cl->term_name, cl->nterm * 64, MPI_CHAR, 0, cl->comm));
  PetscCallMPI(MPI_Bcast(&cl->n_inlet, 1, MPIU_INT, 0, cl->comm));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Orient edges downstream from the inlets and give each junction leg its own velocity dof (3.14). */
static PetscErrorCode ClBuildDofs(CenterlinePC *cl)
{
  PetscInt *deg, *off, *adj, *cursor, *parent, *dist, *src, *queue, *node_u, *nin, *nout;
  PetscInt  i, e, a, b, qh, qt, next, nbridge = 0;

  PetscFunctionBegin;
  PetscCall(PetscCalloc1(cl->n, &deg));
  for (e = 0; e < cl->nseg; ++e) {
    deg[cl->seg[2 * e]]++;
    deg[cl->seg[2 * e + 1]]++;
  }
  PetscCall(PetscMalloc1(cl->n + 1, &off));
  off[0] = 0;
  for (i = 0; i < cl->n; ++i) off[i + 1] = off[i] + deg[i];
  PetscCall(PetscMalloc1(off[cl->n], &adj));
  PetscCall(PetscMalloc1(cl->n, &cursor));
  PetscCall(PetscArraycpy(cursor, off, cl->n));
  for (e = 0; e < cl->nseg; ++e) {
    a = cl->seg[2 * e];
    b = cl->seg[2 * e + 1];
    adj[cursor[a]++] = b;
    adj[cursor[b]++] = a;
  }
  PetscCall(PetscMalloc3(cl->n, &parent, cl->n, &dist, cl->n, &src));
  PetscCall(PetscMalloc1(cl->n, &queue));
  for (i = 0; i < cl->n; ++i) {
    parent[i] = -1;
    dist[i]   = -1;
    src[i]    = -1;
  }
  qt = 0;
  for (i = 0; i < cl->nterm; ++i) {
    if (!cl->term_inlet[i]) continue;
    a = cl->term_pt[i];
    dist[a]    = 0;
    parent[a]  = -2;
    src[a]     = a;
    queue[qt++] = a;
  }
  for (qh = 0; qh < qt; ++qh) {
    a = queue[qh];
    for (i = off[a]; i < off[a + 1]; ++i) {
      b = adj[i];
      if (dist[b] >= 0) continue;
      dist[b]     = dist[a] + 1;
      parent[b]   = a;
      src[b]      = src[a];
      queue[qt++] = b;
    }
  }
  PetscCheck(qt == cl->n, cl->comm, PETSC_ERR_ARG_WRONG, "centerline is not connected from the inlets (reached %" PetscInt_FMT " / %" PetscInt_FMT ")", qt, cl->n);
  /* Parent edges point downstream. The remaining edges join two inlet basins (this centerline has 3); point them from the smaller inlet id toward the other. */
  for (e = 0; e < cl->nseg; ++e) {
    a = cl->seg[2 * e];
    b = cl->seg[2 * e + 1];
    if (parent[b] == a) continue;
    if (parent[a] == b) {
      cl->seg[2 * e]     = b;
      cl->seg[2 * e + 1] = a;
    } else {
      if (src[a] > src[b]) {
        cl->seg[2 * e]     = b;
        cl->seg[2 * e + 1] = a;
      }
      nbridge++;
      PetscCall(PetscPrintf(cl->comm, "  basin bridge %" PetscInt_FMT "-%" PetscInt_FMT " oriented %" PetscInt_FMT " -> %" PetscInt_FMT " (inlets %" PetscInt_FMT ", %" PetscInt_FMT ")\n", a, b, cl->seg[2 * e], cl->seg[2 * e + 1], src[cl->seg[2 * e]], src[cl->seg[2 * e + 1]]));
    }
  }

  /* One velocity where the node is a through-pipe (one edge in, one out) or a terminal. Junctions, and nodes where both edges point the same way, get one velocity per incident edge (3.14). */
  PetscCall(PetscCalloc2(cl->n, &nin, cl->n, &nout));
  for (e = 0; e < cl->nseg; ++e) {
    nout[cl->seg[2 * e]]++;
    nin[cl->seg[2 * e + 1]]++;
  }
  PetscCall(PetscMalloc1(cl->n, &node_u));
  next = 0;
  for (i = 0; i < cl->n; ++i) {
    const PetscBool through = (PetscBool)((deg[i] == 1) || (deg[i] == 2 && nin[i] == 1 && nout[i] == 1));
    node_u[i] = through ? next++ : -1;
  }
  PetscCall(PetscMalloc2(cl->nseg, &cl->eu0, cl->nseg, &cl->eu1));
  for (e = 0; e < cl->nseg; ++e) {
    a = cl->seg[2 * e];
    b = cl->seg[2 * e + 1];
    cl->eu0[e] = (node_u[a] < 0) ? next++ : node_u[a];
    cl->eu1[e] = (node_u[b] < 0) ? next++ : node_u[b];
  }
  PetscCall(PetscFree2(nin, nout));
  cl->n_u = next;
  cl->ncl = cl->n_u + cl->n;
  PetscCall(PetscCalloc1(3 * cl->n_u, &cl->tangent));
  for (e = 0; e < cl->nseg; ++e) {
    PetscReal delta[3], length = 0.0;
    PetscInt  d;

    a = cl->seg[2 * e];
    b = cl->seg[2 * e + 1];
    for (d = 0; d < 3; ++d) {
      delta[d] = cl->xyz[3 * b + d] - cl->xyz[3 * a + d];
      length += delta[d] * delta[d];
    }
    length = PetscSqrtReal(length);
    if (length <= PETSC_SMALL) continue;
    for (d = 0; d < 3; ++d) {
      cl->tangent[3 * cl->eu0[e] + d] += delta[d] / length;
      cl->tangent[3 * cl->eu1[e] + d] += delta[d] / length;
    }
  }
  for (i = 0; i < cl->n_u; ++i) {
    PetscReal *tau = &cl->tangent[3 * i];
    PetscReal norm = PetscSqrtReal(tau[0] * tau[0] + tau[1] * tau[1] + tau[2] * tau[2]);
    PetscCheck(norm > PETSC_SMALL, cl->comm, PETSC_ERR_ARG_WRONG, "undefined centerline tangent for velocity DOF %" PetscInt_FMT, i);
    for (PetscInt d = 0; d < 3; ++d) tau[d] /= norm;
  }
  cl->n_outlet = cl->nterm - cl->n_inlet;
  PetscCall(PetscMalloc2(cl->n_inlet, &cl->inlet_u, cl->n_outlet, &cl->outlet_u));
  PetscCall(PetscMalloc1(cl->n_outlet, &cl->outlet_node));
  PetscCall(PetscMalloc1(cl->n_outlet, &cl->outlet_As));
  PetscCall(PetscCalloc1(cl->n_outlet, &cl->outlet_Ro));
  qh = qt = 0;
  for (i = 0; i < cl->nterm; ++i) {
    a = cl->term_pt[i];
    PetscCheck(deg[a] == 1 && node_u[a] >= 0, cl->comm, PETSC_ERR_ARG_WRONG, "terminal %" PetscInt_FMT " is not a degree-1 node", a);
    if (cl->term_inlet[i]) cl->inlet_u[qh++] = node_u[a];
    else {
      cl->outlet_u[qt]    = node_u[a];
      cl->outlet_node[qt] = a;
      cl->outlet_As[qt]   = PETSC_PI * cl->r[a] * cl->r[a];
      qt++;
    }
  }
  PetscCall(PetscFree(node_u));
  PetscCall(PetscFree(queue));
  PetscCall(PetscFree3(parent, dist, src));
  PetscCall(PetscFree(cursor));
  PetscCall(PetscFree(adj));
  PetscCall(PetscFree(off));
  PetscCall(PetscFree(deg));
  PetscCall(PetscPrintf(cl->comm, "centerline dofs: velocity %" PetscInt_FMT " (junction legs split) pressure %" PetscInt_FMT " downstream from %" PetscInt_FMT " inlets, basin bridges %" PetscInt_FMT "\n", cl->n_u, cl->n, cl->n_inlet, nbridge));
  PetscFunctionReturn(PETSC_SUCCESS);
}


/* ---------------------------------------------------------------------------
   Coarse solve on a subcommunicator.

   The coarse operator lives on the full communicator, but MUMPS is created on
   the first `-coarse_subcomm N` ranks only: the distributed symbolic phase of
   MUMPS costs O(messages) and collapses when every rank owns only a handful of
   coarse rows.  The matrix is gathered onto those N ranks once per setup and
   the coarse correction is bridged by two VecScatters on the full communicator
   (the subcommunicator vector layout has zero rows on the other ranks, so only
   the local arrays have to be copied between the two views).
   --------------------------------------------------------------------------- */
static PetscErrorCode ClCoarseSubcommDestroy(CenterlinePC *cl)
{
  PetscFunctionBeginUser;
  PetscCall(VecDestroy(&cl->subYFull));
  PetscCall(VecDestroy(&cl->subZFull));
  PetscCall(VecDestroy(&cl->subY));
  PetscCall(VecDestroy(&cl->subZ));
  PetscCall(KSPDestroy(&cl->subKSP));
  PetscCall(MatDestroy(&cl->subA));
  if (cl->subComm != MPI_COMM_NULL) PetscCallMPI(MPI_Comm_free(&cl->subComm));
  cl->subComm = MPI_COMM_NULL;
  cl->subRank = -1;
  cl->subRows = 0;
  cl->subBuilt = PETSC_FALSE;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscInt ClCoarseRowOwner(PetscInt row, PetscInt M, PetscInt nsub)
{
  for (PetscInt j = 0; j < nsub; ++j) {
    const PetscInt s = (PetscInt)(((PetscInt64)M * j) / nsub);
    const PetscInt e = (PetscInt)(((PetscInt64)M * (j + 1)) / nsub);
    if (row >= s && row < e) return j;
  }
  return nsub - 1;
}

/* Gather the coarse matrix onto the first `-coarse_subcomm` ranks and factor it there. */
static PetscErrorCode ClCoarseSubcommSetUp(CenterlinePC *cl)
{
  MPI_Comm     comm = cl->comm;
  PetscMPIInt  rank, size;
  PetscInt     M = 0, N = 0, astart = 0, aend = 0, nsub, rstart = 0, rend = 0;
  PetscInt    *counts = NULL, *sendcounts = NULL, *recvcounts = NULL, *sdispls = NULL, *rdispls = NULL, *fill = NULL;
  PetscInt    *rowOff = NULL, *rowNnz = NULL, *iptr = NULL, *jptr = NULL;
  PetscScalar *vptr = NULL;
  char        *sendbuf = NULL, *recvbuf = NULL;
  PetscLogDouble t0, t1;

  PetscFunctionBeginUser;
  nsub = cl->coarseSubcommSize;
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCallMPI(MPI_Comm_size(comm, &size));
  cl->dbgRank = (PetscInt)rank;
  if (nsub <= 0 || nsub >= size) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscTime(&t0));
  if (!cl->subBuilt) {
    PetscCall(ClCoarseSubcommDestroy(cl));
    PetscCallMPI(MPI_Comm_split(comm, (rank < nsub) ? 0 : MPI_UNDEFINED, rank, &cl->subComm));
  }
  cl->subRank = (rank < nsub) ? (PetscInt)rank : -1;
  PetscCall(MatGetSize(cl->A, &M, &N));
  PetscCall(MatGetOwnershipRange(cl->A, &astart, &aend));
  cl->subM = M;
  if (cl->subRank >= 0) {
    rstart = (PetscInt)(((PetscInt64)M * cl->subRank) / nsub);
    rend   = (PetscInt)(((PetscInt64)M * (cl->subRank + 1)) / nsub);
  }
  cl->subRows = rend - rstart;
  PetscCall(PetscCalloc1(4 * (PetscInt)size + 4, &counts));
  sendcounts = counts;
  recvcounts = counts + size;
  sdispls    = counts + 2 * size;
  rdispls    = counts + 3 * size;
  for (PetscInt r = astart; r < aend; ++r) {
    PetscInt           ncols;
    const PetscInt    *cols;
    const PetscScalar *vals;
    const PetscInt     tgt = ClCoarseRowOwner(r, M, nsub);

    PetscCall(MatGetRow(cl->A, r, &ncols, &cols, &vals));
    sendcounts[tgt] += (PetscInt)(2 * sizeof(PetscInt) + (size_t)ncols * (sizeof(PetscInt) + sizeof(PetscScalar)));
    PetscCall(MatRestoreRow(cl->A, r, &ncols, &cols, &vals));
  }
  for (PetscInt j = 1; j < size; ++j) sdispls[j] = sdispls[j - 1] + sendcounts[j - 1];
  PetscCall(PetscMalloc2(PetscMax(sdispls[size - 1] + sendcounts[size - 1], 1), &sendbuf, 1, &fill));
  fill[0] = 0;
  {
    PetscInt          *ff = NULL;
    const PetscScalar *fa = NULL;

    PetscCall(PetscCalloc1(size, &ff));
    (void)fa;
    for (PetscInt r = astart; r < aend; ++r) {
      PetscInt           ncols;
      const PetscInt    *cols;
      const PetscScalar *vals;
      const PetscInt     tgt = ClCoarseRowOwner(r, M, nsub);
      char              *q = sendbuf + sdispls[tgt] + ff[tgt];

      PetscCall(MatGetRow(cl->A, r, &ncols, &cols, &vals));
      memcpy(q, &r, sizeof(PetscInt));
      memcpy(q + sizeof(PetscInt), &ncols, sizeof(PetscInt));
      memcpy(q + 2 * sizeof(PetscInt), cols, (size_t)ncols * sizeof(PetscInt));
      memcpy(q + 2 * sizeof(PetscInt) + (size_t)ncols * sizeof(PetscInt), vals, (size_t)ncols * sizeof(PetscScalar));
      ff[tgt] += (PetscInt)(2 * sizeof(PetscInt) + (size_t)ncols * (sizeof(PetscInt) + sizeof(PetscScalar)));
      PetscCall(MatRestoreRow(cl->A, r, &ncols, &cols, &vals));
    }
    PetscCall(PetscFree(ff));
  }
  PetscCallMPI(MPI_Alltoall(sendcounts, 1, MPIU_INT, recvcounts, 1, MPIU_INT, comm));
  for (PetscInt j = 1; j < size; ++j) rdispls[j] = rdispls[j - 1] + recvcounts[j - 1];
  PetscCall(PetscMalloc1(PetscMax(rdispls[size - 1] + recvcounts[size - 1], 1), &recvbuf));
  PetscCallMPI(MPI_Alltoallv(sendbuf, sendcounts, sdispls, MPI_BYTE, recvbuf, recvcounts, rdispls, MPI_BYTE, comm));
  PetscCall(PetscFree(sendbuf));
  if (cl->subRank >= 0) {
    const PetscInt         nrows = cl->subRows;
    PetscInt               nnz = 0, k = 0;
    std::vector<PetscInt>  rowOff(nrows, 0), rowNnz(nrows, 0);

    for (PetscInt j = 0; j < size; ++j) {
      char *q = recvbuf + rdispls[j];
      char *endq = q + recvcounts[j];

      while (q < endq) {
        PetscInt row, ncols;

        memcpy(&row, q, sizeof(PetscInt));
        memcpy(&ncols, q + sizeof(PetscInt), sizeof(PetscInt));
        PetscCheck(row >= rstart && row < rend, cl->subComm, PETSC_ERR_ARG_OUTOFRANGE, "coarse row %" PetscInt_FMT " outside [%" PetscInt_FMT ",%" PetscInt_FMT ")", row, rstart, rend);
        rowOff[row - rstart] = (PetscInt)(q - recvbuf) + 2 * (PetscInt)sizeof(PetscInt);
        rowNnz[row - rstart] = ncols;
        nnz += ncols;
        q += 2 * sizeof(PetscInt) + (size_t)ncols * (sizeof(PetscInt) + sizeof(PetscScalar));
      }
    }
    {
      std::vector<PetscInt>    iptr(nrows + 1, 0), jptr(nnz, 0);
      std::vector<PetscScalar> vptr(nnz, 0);

      for (PetscInt r = 0; r < nrows; ++r) {
        const char    *q = recvbuf + rowOff[r];
        const PetscInt ncols = rowNnz[r];

        memcpy(jptr.data() + k, q, (size_t)ncols * sizeof(PetscInt));
        memcpy(vptr.data() + k, q + (size_t)ncols * sizeof(PetscInt), (size_t)ncols * sizeof(PetscScalar));
        k += ncols;
        iptr[r + 1] = k;
      }
      if (!cl->subBuilt) {
        PetscCall(MatCreate(cl->subComm, &cl->subA));
        PetscCall(MatSetSizes(cl->subA, nrows, nrows, M, N));
        PetscCall(MatSetType(cl->subA, MATAIJ));
        PetscCall(MatMPIAIJSetPreallocationCSR(cl->subA, iptr.data(), jptr.data(), vptr.data()));
      } else {
        PetscCall(MatZeroEntries(cl->subA));
        for (PetscInt r = 0; r < nrows; ++r) {
          PetscInt row = rstart + r;

          PetscCall(MatSetValues(cl->subA, 1, &row, rowNnz[r], jptr.data() + iptr[r], vptr.data() + iptr[r], INSERT_VALUES));
        }
        PetscCall(MatAssemblyBegin(cl->subA, MAT_FINAL_ASSEMBLY));
        PetscCall(MatAssemblyEnd(cl->subA, MAT_FINAL_ASSEMBLY));
      }
    }
    if (!cl->subBuilt) {
      PetscCall(KSPCreate(cl->subComm, &cl->subKSP));
      PetscCall(KSPSetType(cl->subKSP, KSPPREONLY));
      PetscCall(KSPSetOptionsPrefix(cl->subKSP, "coarse_"));
      {
        PC pc;

        PetscCall(KSPGetPC(cl->subKSP, &pc));
        PetscCall(PCSetType(pc, PCLU));
        PetscCall(PCFactorSetMatSolverType(pc, MATSOLVERMUMPS));
      }
      PetscCall(KSPSetFromOptions(cl->subKSP));
      PetscCall(KSPSetOperators(cl->subKSP, cl->subA, cl->subA));
      PetscCall(MatCreateVecs(cl->subA, &cl->subZ, &cl->subY));
    }
    PetscCall(KSPSetUp(cl->subKSP));
  }
  PetscCall(PetscFree(recvbuf));
  PetscCall(PetscFree(counts));
  if (!cl->subBuilt) {
    PetscCall(VecCreateMPI(comm, cl->subRows, M, &cl->subYFull));
    PetscCall(VecCreateMPI(comm, cl->subRows, M, &cl->subZFull));
    cl->subBuilt = PETSC_TRUE;
  }
  PetscCall(PetscTime(&t1));
  PetscCall(PetscPrintf(comm, "BENCH coarse_subcomm ranks=%" PetscInt_FMT " rows_per_rank=%" PetscInt_FMT " wall_s=%.9f\n", nsub, (PetscInt)(M / nsub), (double)(t1 - t0)));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Move a coarse vector between the full-communicator and subcommunicator layouts. */
static PetscErrorCode ClVecToSub(CenterlinePC *cl, Vec from, Vec to)
{
  MPI_Comm           comm = cl->comm;
  PetscMPIInt        rank, size;
  PetscInt           fs, fe, ts, te, j;
  std::vector<PetscInt>    lo, hi, counts, displs, fill, rcounts, rdispls, all;
  std::vector<char>        sbuf, rbuf;
  std::vector<PetscScalar> taStore;
  const PetscScalar *fa = NULL;

  PetscFunctionBeginUser;
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCallMPI(MPI_Comm_size(comm, &size));
  PetscCall(VecGetOwnershipRange(from, &fs, &fe));
  PetscCall(VecGetOwnershipRange(to, &ts, &te));
  all.assign(2 * (size_t)size, 0);
  {
    PetscInt pair[2];

    pair[0] = ts;
    pair[1] = te;
    PetscCallMPI(MPI_Allgather(pair, 2, MPIU_INT, all.data(), 2, MPIU_INT, comm));
  }
  lo.assign(size, 0);
  hi.assign(size, 0);
  for (j = 0; j < size; ++j) {
    lo[j] = all[2 * j];
    hi[j] = all[2 * j + 1];
  }
  counts.assign(size, 0);
  displs.assign(size, 0);
  for (PetscInt i = fs; i < fe; ++i) {
    PetscInt tgt = size - 1;

    for (j = 0; j < size; ++j) {
      if (i >= lo[j] && i < hi[j]) { tgt = j; break; }
    }
    counts[tgt] += (PetscInt)(sizeof(PetscInt) + sizeof(double));
  }
  for (j = 1; j < size; ++j) displs[j] = displs[j - 1] + counts[j - 1];
  sbuf.assign((size_t)PetscMax(displs[size - 1] + counts[size - 1], 1), 0);
  fill.assign(size, 0);
  PetscCall(VecGetArrayRead(from, &fa));
  for (PetscInt i = fs; i < fe; ++i) {
    PetscInt tgt = size - 1;
    char    *q;
    PetscInt g;
    double   v;

    for (j = 0; j < size; ++j) {
      if (i >= lo[j] && i < hi[j]) { tgt = j; break; }
    }
    q = sbuf.data() + displs[tgt] + fill[tgt];
    g = i;
    v = (double)PetscRealPart(fa[i - fs]);
    memcpy(q, &g, sizeof(PetscInt));
    memcpy(q + sizeof(PetscInt), &v, sizeof(double));
    fill[tgt] += (PetscInt)(sizeof(PetscInt) + sizeof(double));
  }
  PetscCall(VecRestoreArrayRead(from, &fa));
  rcounts.assign(size, 0);
  rdispls.assign(size, 0);
  PetscCallMPI(MPI_Alltoall(counts.data(), 1, MPIU_INT, rcounts.data(), 1, MPIU_INT, comm));
  for (j = 1; j < size; ++j) rdispls[j] = rdispls[j - 1] + rcounts[j - 1];
  rbuf.assign((size_t)PetscMax(rdispls[size - 1] + rcounts[size - 1], 1), 0);
  PetscCallMPI(MPI_Alltoallv(sbuf.data(), counts.data(), displs.data(), MPI_BYTE, rbuf.data(), rcounts.data(), rdispls.data(), MPI_BYTE, comm));
  if (te > ts) {
    PetscScalar *ta = NULL;

    PetscCall(VecGetArray(to, &ta));
    for (j = 0; j < size; ++j) {
      char *q = rbuf.data() + rdispls[j];
      char *endq = q + rcounts[j];

      while (q < endq) {
        PetscInt g;
        double   v;

        memcpy(&g, q, sizeof(PetscInt));
        memcpy(&v, q + sizeof(PetscInt), sizeof(double));
        if (g >= ts && g < te) ta[g - ts] = (PetscScalar)v;
        q += sizeof(PetscInt) + sizeof(double);
      }
    }
    PetscCall(VecRestoreArray(to, &ta));
  }
  PetscCall(VecAssemblyBegin(to));
  PetscCall(VecAssemblyEnd(to));
  (void)taStore;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ClSetCoarseSolver(CenterlinePC *cl)
{
  PetscFunctionBegin;
  if (!cl->ksp) {
    PC          pc;
    const char *factors[] = {"mumps", "petsc_default"};
    PetscInt    factor = 0;

    PetscCall(PetscOptionsGetEList(NULL, NULL, "-coarse_factor_solver", factors, 2, &factor, NULL));
    PetscCall(KSPCreate(cl->comm, &cl->ksp));
    PetscCall(KSPSetType(cl->ksp, KSPPREONLY));
    PetscCall(KSPSetOptionsPrefix(cl->ksp, "coarse_"));
    PetscCall(KSPGetPC(cl->ksp, &pc));
    PetscCall(PCSetType(pc, PCLU));
    if (!factor) PetscCall(PCFactorSetMatSolverType(pc, MATSOLVERMUMPS));
    PetscCall(KSPSetErrorIfNotConverged(cl->ksp, PETSC_TRUE));
    PetscCall(KSPSetFromOptions(cl->ksp));
    if (cl->diagnostic) PetscCall(PetscPrintf(cl->comm, "centerline: coarse solver options prefix coarse_, factor=%s\n", factors[factor]));
    PetscCall(MatCreateVecs(cl->A, &cl->zcl, &cl->ycl));
  }
  PetscCall(KSPSetOperators(cl->ksp, cl->A, cl->A));
  if (cl->coarseSubcommSize > 0) {
    PetscCall(ClCoarseSubcommSetUp(cl));
  } else {
    PetscCall(KSPSetUp(cl->ksp));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CoarseMeshPCCreate(DM fine, DM coarse, CenterlinePC **out)
{
  CenterlinePC *cl;
  PetscInt      nf, nc, emptyCount = 0;
  PetscLogDouble start, end;
  IS             empty = NULL;

  PetscFunctionBegin;
  PetscCall(PetscNew(&cl));
  cl->comm = PetscObjectComm((PetscObject)fine);
  cl->galerkin = PETSC_TRUE;
  cl->weight = 1.0;
  PetscCall(PetscOptionsGetReal(NULL, NULL, "-bench_coarse_weight", &cl->weight, NULL));
  PetscCheck(cl->weight > 0.0, cl->comm, PETSC_ERR_ARG_OUTOFRANGE, "bench_coarse_weight must be positive");
  PetscCall(PetscOptionsGetInt(NULL, NULL, "-coarse_subcomm", &cl->coarseSubcommSize, NULL));
  cl->subComm = MPI_COMM_NULL;
  cl->subRank = -1;
  cl->subRows = 0;
  cl->subBuilt = PETSC_FALSE;
  PetscCall(PetscTime(&start));
  PetscCall(MeshCreateInterpolation(coarse, fine, &cl->E, NULL));
  PetscCall(MatGetSize(cl->E, &nf, &nc));
  PetscCheck(nc > 0 && nc < nf, cl->comm, PETSC_ERR_ARG_SIZ, "coarse mesh has %" PetscInt_FMT " DOFs, fine mesh has %" PetscInt_FMT, nc, nf);
  PetscCall(MatFindZeroRows(cl->E, &empty));
  if (empty) PetscCall(ISGetSize(empty, &emptyCount));
  PetscCall(ISDestroy(&empty));
  PetscCall(PetscTime(&end));
  PetscCall(PetscPrintf(cl->comm, "BENCH transfer coarse_dofs=%" PetscInt_FMT " uncorrected_fine_rows=%" PetscInt_FMT " wall_s=%.9f weight=%.16g\n", nc, emptyCount, (double)(end - start), (double)cl->weight));
  *out = cl;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ClAssembleStokes(CenterlinePC *cl)
{
  PetscInt    i, a, b, lm, nGlsDom = 0;
  PetscReal   nu = cl->nu, dt = cl->dt, Kr;
  PetscMPIInt rank = cl->rank;

  PetscFunctionBegin;
  lm = (rank == 0) ? cl->ncl : 0;
  PetscCall(MatCreate(cl->comm, &cl->A));
  PetscCall(MatSetSizes(cl->A, lm, lm, cl->ncl, cl->ncl));
  PetscCall(MatSetType(cl->A, MATAIJ));
  PetscCall(MatSeqAIJSetPreallocation(cl->A, 16, NULL));
  PetscCall(MatMPIAIJSetPreallocation(cl->A, 16, NULL, 16, NULL));
  PetscCall(MatSetOption(cl->A, MAT_NEW_NONZERO_ALLOCATION_ERR, PETSC_FALSE));
  Kr = 8.0 * PETSC_PI * nu;
  if (rank == 0) {
    for (i = 0; i < cl->nseg; ++i) {
      PetscReal ax, ay, az, bx, by, bz, L, As, ra, rb, coeff, m00, m01, gu, gp;
      PetscInt  ua, ub, pa, pb;

      a  = cl->seg[2 * i];
      b  = cl->seg[2 * i + 1];
      ax = cl->xyz[3 * a];
      ay = cl->xyz[3 * a + 1];
      az = cl->xyz[3 * a + 2];
      bx = cl->xyz[3 * b];
      by = cl->xyz[3 * b + 1];
      bz = cl->xyz[3 * b + 2];
      L  = PetscSqrtReal((bx - ax) * (bx - ax) + (by - ay) * (by - ay) + (bz - az) * (bz - az));
      if (L < 1.0e-18) continue;
      ra = cl->r[a];
      rb = cl->r[b];
      As = PETSC_PI * 0.25 * (ra + rb) * (ra + rb);
      coeff = As / (2.0 * PetscMax(dt, 1.0e-12)) + 0.5 * Kr;
      m00   = coeff * L / 3.0;
      m01   = coeff * L / 6.0;
      ua    = cl->eu0[i];
      ub    = cl->eu1[i];
      pa    = cl->n_u + a;
      pb    = cl->n_u + b;
      /* (ρ As/(2 dt) u + Kr/2 u, v), ρ = 1, β = 0 */
      PetscCall(MatSetValue(cl->A, ua, ua, m00, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, ua, ub, m01, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, ub, ua, m01, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, ub, ub, m00, ADD_VALUES));
      /* (As v, ∂p/∂s), edge oriented downstream */
      PetscCall(MatSetValue(cl->A, ua, pa, -0.5 * As, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, ua, pb, 0.5 * As, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, ub, pa, -0.5 * As, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, ub, pb, 0.5 * As, ADD_VALUES));
      /* (3.12): -(As u, ∂q/∂s) with As constant. Linear hats give ±As/2,
         the negative transpose of (As v, ∂p/∂s). Outlet boundary term is added once below. */
      PetscCall(MatSetValue(cl->A, pa, ua, 0.5 * As, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, pa, ub, 0.5 * As, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, pb, ua, -0.5 * As, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, pb, ub, -0.5 * As, ADD_VALUES));
      /* (3.12)/(3.13): γ_cl h^2 (B_cl, ∂q/∂s), h = L. Use a fixed, positive γ_cl.
         Do not clamp it to 2Δt/L^2: that value gives gu = Δt*coeff = As/2 + Δt*Kr/2,
         which cancels the Galerkin divergence ±As/2 and leaves only -Δt*Kr/2, i.e.
         the pressure-velocity coupling of the coarse problem is removed. */
      gu = 0.5 * cl->gamma * L * L * coeff;
      gp = cl->gamma * L * As;
      if (0.5 * As - gu < 0.0) nGlsDom++;   /* γ h^2/(2Δt) > 1: GLS mass term wins */
      PetscCall(MatSetValue(cl->A, pa, ua, -gu, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, pa, ub, -gu, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, pa, pa, gp, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, pa, pb, -gp, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, pb, ua, gu, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, pb, ub, gu, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, pb, pa, -gp, ADD_VALUES));
      PetscCall(MatSetValue(cl->A, pb, pb, gp, ADD_VALUES));
    }
    /* (3.13) boundary term (As u q) at each outlet. Inlet velocity is homogeneous, so that end is zero.
       No pressure mass: the outlet constraint pins the constant pressure mode. */
    for (i = 0; i < cl->n_outlet; ++i) PetscCall(MatSetValue(cl->A, cl->n_u + cl->outlet_node[i], cl->outlet_u[i], cl->outlet_As[i], ADD_VALUES));
  }
  PetscCall(MatAssemblyBegin(cl->A, MAT_FINAL_ASSEMBLY));
  PetscCall(MatAssemblyEnd(cl->A, MAT_FINAL_ASSEMBLY));
  /* Report how much of the domain is in the γ_cl h^2/(2Δt) > 1 regime, where the GLS
     mass term outweighs the Galerkin divergence and 0.5*As - gu changes sign. */
  {
    PetscInt gsum = 0;

    PetscCallMPI(MPI_Allreduce(&nGlsDom, &gsum, 1, MPIU_INT, MPI_SUM, cl->comm));
    PetscCall(PetscPrintf(cl->comm, "centerline: 0.5*As-gu < 0 on %" PetscInt_FMT "/%" PetscInt_FMT " edges (γ_cl h^2/(2Δt) > 1) at dt=%g\n", gsum, cl->nseg, (double)dt));
  }
  /* Outlet velocity is not tested (M0 vanishes at s_o). Replace that row by p - R_o As u / 2 = 0. */
  PetscCall(MatZeroRows(cl->A, cl->n_outlet, cl->outlet_u, 0.0, NULL, NULL));
  if (rank == 0) {
    for (i = 0; i < cl->n_outlet; ++i) {
      PetscCall(MatSetValue(cl->A, cl->outlet_u[i], cl->n_u + cl->outlet_node[i], 1.0, INSERT_VALUES));
      /* p - (Ro As/2) u = 0, Q = As u/2. Ro = 0 pins p = 0. */
      PetscCall(MatSetValue(cl->A, cl->outlet_u[i], cl->outlet_u[i], -0.5 * cl->outlet_Ro[i] * cl->outlet_As[i], INSERT_VALUES));
    }
  }
  PetscCall(MatAssemblyBegin(cl->A, MAT_FINAL_ASSEMBLY));
  PetscCall(MatAssemblyEnd(cl->A, MAT_FINAL_ASSEMBLY));
  /* Homogeneous inlet velocity for the correction (3D residual already carries the inlet data). */
  PetscCall(MatZeroRowsColumns(cl->A, cl->n_inlet, cl->inlet_u, 1.0, NULL, NULL));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CenterlinePCSetTimeStep(CenterlinePC *cl, PetscReal dt, const PetscReal outletRo[])
{
  PetscBool changed;

  PetscFunctionBegin;
  if (!cl || cl->galerkin) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCheck(dt > 0.0, cl->comm, PETSC_ERR_ARG_OUTOFRANGE, "centerline dt %g is not positive", (double)dt);
  changed = (PetscBool)(PetscAbsReal(dt - cl->dt) > 1.0e-14 * PetscMax(1.0, PetscAbsReal(cl->dt)));
  if (outletRo) {
    for (PetscInt i = 0; i < cl->n_outlet; ++i) {
      if (cl->outlet_Ro[i] != outletRo[i]) changed = PETSC_TRUE;
      cl->outlet_Ro[i] = outletRo[i];
    }
  }
  if (!changed) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscPrintf(cl->comm, "centerline: updating 1D Stokes for dt %g -> %g and outlet tangent\n", (double)cl->dt, (double)dt));
  cl->dt = dt;
  PetscCall(KSPDestroy(&cl->ksp));
  PetscCall(MatDestroy(&cl->A));
  PetscCall(VecDestroy(&cl->ycl));
  PetscCall(VecDestroy(&cl->zcl));
  PetscCall(ClAssembleStokes(cl));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Median-split boxes bound the line segments, so the search can discard a
   branch only when every segment in it is farther than the current match. */
static PetscInt ClBuildBounds(CenterlinePC *cl, PetscInt begin, PetscInt end)
{
  const PetscInt index = cl->nBounds++;
  ClBounds &box = cl->bounds[index];
  PetscInt axis = 0;

  box.begin = begin;
  box.end = end;
  box.left = box.right = -1;
  for (PetscInt d = 0; d < 3; ++d) {
    box.lo[d] = PETSC_MAX_REAL;
    box.hi[d] = -PETSC_MAX_REAL;
    for (PetscInt i = begin; i < end; ++i) {
      const PetscInt e = cl->searchEdges[i];
      const PetscReal a = cl->xyz[3 * cl->seg[2 * e] + d], b = cl->xyz[3 * cl->seg[2 * e + 1] + d];
      box.lo[d] = PetscMin(box.lo[d], PetscMin(a, b));
      box.hi[d] = PetscMax(box.hi[d], PetscMax(a, b));
    }
    if (box.hi[d] - box.lo[d] > box.hi[axis] - box.lo[axis]) axis = d;
  }
  if (end - begin > 8) {
    const PetscInt middle = begin + (end - begin) / 2;
    const auto center = [cl, axis](PetscInt e) {
      return cl->xyz[3 * cl->seg[2 * e] + axis] + cl->xyz[3 * cl->seg[2 * e + 1] + axis];
    };
    std::nth_element(cl->searchEdges + begin, cl->searchEdges + middle, cl->searchEdges + end,
                     [center](PetscInt a, PetscInt b) { return center(a) < center(b); });
    box.left = ClBuildBounds(cl, begin, middle);
    box.right = ClBuildBounds(cl, middle, end);
  }
  return index;
}

static PetscReal ClBoxDistance(const ClBounds &box, const PetscReal p[3])
{
  PetscReal square = 0.0;
  for (PetscInt d = 0; d < 3; ++d) {
    const PetscReal delta = PetscMax(0.0, PetscMax(box.lo[d] - p[d], p[d] - box.hi[d]));
    square += delta * delta;
  }
  return square;
}

static void ClSearchBounds(const CenterlinePC *cl, const PetscReal p[3], PetscInt index, PetscReal lower,
                           PetscInt &best, PetscReal &bestT, PetscReal &bestSquare)
{
  const ClBounds &box = cl->bounds[index];
  if (lower > bestSquare + 1.0e-18) return;
  if (box.left >= 0) {
    const PetscReal left = ClBoxDistance(cl->bounds[box.left], p), right = ClBoxDistance(cl->bounds[box.right], p);
    if (left <= right) {
      ClSearchBounds(cl, p, box.left, left, best, bestT, bestSquare);
      ClSearchBounds(cl, p, box.right, right, best, bestT, bestSquare);
    } else {
      ClSearchBounds(cl, p, box.right, right, best, bestT, bestSquare);
      ClSearchBounds(cl, p, box.left, left, best, bestT, bestSquare);
    }
    return;
  }
  for (PetscInt i = box.begin; i < box.end; ++i) {
    const PetscInt e = cl->searchEdges[i];
    const PetscReal *a = &cl->xyz[3 * cl->seg[2 * e]], *b = &cl->xyz[3 * cl->seg[2 * e + 1]];
    PetscReal delta[3], length = 0.0, dot = 0.0, square = 0.0;
    for (PetscInt d = 0; d < 3; ++d) {
      delta[d] = b[d] - a[d];
      length += delta[d] * delta[d];
      dot += (p[d] - a[d]) * delta[d];
    }
    const PetscReal t = length > 0.0 ? PetscMax(0.0, PetscMin(1.0, dot / length)) : 0.0;
    for (PetscInt d = 0; d < 3; ++d) {
      const PetscReal gap = p[d] - (a[d] + t * delta[d]);
      square += gap * gap;
    }
    if (square < bestSquare - 1.0e-18 || (PetscAbsReal(square - bestSquare) <= 1.0e-18 && e < best)) {
      best = e;
      bestT = t;
      bestSquare = square;
    }
  }
}

static void ClNearestSeg(const CenterlinePC *cl, const PetscReal p[3], PetscInt &e, PetscReal &t, PetscReal &r0, PetscReal &dist)
{
  PetscReal square = PETSC_MAX_REAL;
  e = cl->nseg;
  t = 0.0;
  ClSearchBounds(cl, p, 0, 0.0, e, t, square);
  const PetscInt a = cl->seg[2 * e], b = cl->seg[2 * e + 1];
  r0 = (1.0 - t) * cl->r[a] + t * cl->r[b];
  dist = PetscSqrtReal(square);
}

static void ClSegProject(const PetscReal *xyz, const PetscInt *seg, PetscInt e, const PetscReal p[3], PetscReal *t_out, PetscReal *dist2, PetscReal tau[3], PetscReal *L_out)
{
  const PetscInt  a = seg[2 * e], b = seg[2 * e + 1];
  const PetscReal ax = xyz[3 * a], ay = xyz[3 * a + 1], az = xyz[3 * a + 2];
  const PetscReal bx = xyz[3 * b], by = xyz[3 * b + 1], bz = xyz[3 * b + 2];
  PetscReal       ux = bx - ax, uy = by - ay, uz = bz - az;
  PetscReal       L2 = ux * ux + uy * uy + uz * uz, t, qx, qy, qz, L;

  L = PetscSqrtReal(L2);
  if (L < 1.0e-18) {
    *t_out  = 0;
    *dist2  = (p[0] - ax) * (p[0] - ax) + (p[1] - ay) * (p[1] - ay) + (p[2] - az) * (p[2] - az);
    tau[0]  = 1;
    tau[1]  = 0;
    tau[2]  = 0;
    *L_out  = 0;
    return;
  }
  t = ((p[0] - ax) * ux + (p[1] - ay) * uy + (p[2] - az) * uz) / L2;
  if (t < 0) t = 0;
  if (t > 1) t = 1;
  qx      = ax + t * ux;
  qy      = ay + t * uy;
  qz      = az + t * uz;
  *t_out  = t;
  *dist2  = (p[0] - qx) * (p[0] - qx) + (p[1] - qy) * (p[1] - qy) + (p[2] - qz) * (p[2] - qz);
  tau[0]  = ux / L;
  tau[1]  = uy / L;
  tau[2]  = uz / L;
  *L_out  = L;
}

static PetscErrorCode ClBuildBins(CenterlinePC *cl)
{
  PetscInt  i, d, ncell = CL_NBIN * CL_NBIN * CL_NBIN, *cnt, idx;
  PetscReal mn[3], mx[3], h[3], pad;

  PetscFunctionBegin;
  for (d = 0; d < 3; ++d) {
    mn[d] = cl->xyz[d];
    mx[d] = cl->xyz[d];
  }
  for (i = 1; i < cl->n; ++i) {
    for (d = 0; d < 3; ++d) {
      mn[d] = PetscMin(mn[d], cl->xyz[3 * i + d]);
      mx[d] = PetscMax(mx[d], cl->xyz[3 * i + d]);
    }
  }
  pad = 1.0e-6;
  for (d = 0; d < 3; ++d) {
    mn[d] -= pad;
    mx[d] += pad;
    h[d] = (mx[d] - mn[d]) / CL_NBIN;
    if (h[d] < 1.0e-12) h[d] = 1.0;
  }
  PetscCall(PetscCalloc1(ncell + 1, &cnt));
  for (i = 0; i < cl->nseg; ++i) {
    PetscInt  a = cl->seg[2 * i], b = cl->seg[2 * i + 1], lo[3], hi[3], ix, iy, iz;
    PetscReal ra = cl->r[a], rb = cl->r[b], rad = PetscMax(ra, rb);
    for (d = 0; d < 3; ++d) {
      PetscReal va = cl->xyz[3 * a + d], vb = cl->xyz[3 * b + d], vlo = PetscMin(va, vb) - rad, vhi = PetscMax(va, vb) + rad;
      lo[d] = (PetscInt)PetscFloorReal((vlo - mn[d]) / h[d]);
      hi[d] = (PetscInt)PetscFloorReal((vhi - mn[d]) / h[d]);
      if (lo[d] < 0) lo[d] = 0;
      if (hi[d] < 0) hi[d] = 0;
      if (lo[d] >= CL_NBIN) lo[d] = CL_NBIN - 1;
      if (hi[d] >= CL_NBIN) hi[d] = CL_NBIN - 1;
    }
    for (ix = lo[0]; ix <= hi[0]; ++ix)
      for (iy = lo[1]; iy <= hi[1]; ++iy)
        for (iz = lo[2]; iz <= hi[2]; ++iz) cnt[ix * CL_NBIN * CL_NBIN + iy * CL_NBIN + iz + 1]++;
  }
  for (i = 1; i <= ncell; ++i) cnt[i] += cnt[i - 1];
  PetscCall(PetscMalloc1(ncell + 1, &cl->bin_off));
  PetscCall(PetscArraycpy(cl->bin_off, cnt, ncell + 1));
  PetscCall(PetscMalloc1(cnt[ncell], &cl->bin_seg));
  PetscCall(PetscArrayzero(cnt, ncell + 1));
  PetscCall(PetscArraycpy(cnt, cl->bin_off, ncell + 1));
  for (i = 0; i < cl->nseg; ++i) {
    PetscInt  a = cl->seg[2 * i], b = cl->seg[2 * i + 1], lo[3], hi[3], ix, iy, iz;
    PetscReal ra = cl->r[a], rb = cl->r[b], rad = PetscMax(ra, rb);
    for (d = 0; d < 3; ++d) {
      PetscReal va = cl->xyz[3 * a + d], vb = cl->xyz[3 * b + d], vlo = PetscMin(va, vb) - rad, vhi = PetscMax(va, vb) + rad;
      lo[d] = (PetscInt)PetscFloorReal((vlo - mn[d]) / h[d]);
      hi[d] = (PetscInt)PetscFloorReal((vhi - mn[d]) / h[d]);
      if (lo[d] < 0) lo[d] = 0;
      if (hi[d] < 0) hi[d] = 0;
      if (lo[d] >= CL_NBIN) lo[d] = CL_NBIN - 1;
      if (hi[d] >= CL_NBIN) hi[d] = CL_NBIN - 1;
    }
    for (ix = lo[0]; ix <= hi[0]; ++ix)
      for (iy = lo[1]; iy <= hi[1]; ++iy)
        for (iz = lo[2]; iz <= hi[2]; ++iz) {
          idx                     = ix * CL_NBIN * CL_NBIN + iy * CL_NBIN + iz;
          cl->bin_seg[cnt[idx]++] = i;
        }
  }
  PetscCall(PetscFree(cnt));
  for (d = 0; d < 3; ++d) {
    cl->xmin[d] = mn[d];
    cl->hbin[d] = h[d];
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ClNearestSegBins(CenterlinePC *cl, const PetscReal p[3], PetscInt *e_out, PetscReal *t_out, PetscReal tau[3], PetscReal *r0, PetscReal *dist)
{
  PetscInt  d, ix[3], e, best = 0;
  PetscReal t, d2, L, tau0[3], best_d2 = PETSC_MAX_REAL, best_t = 0, best_tau[3] = {1, 0, 0}, best_L = 1;

  PetscFunctionBegin;
  for (d = 0; d < 3; ++d) {
    ix[d] = (PetscInt)PetscFloorReal((p[d] - cl->xmin[d]) / cl->hbin[d]);
    if (ix[d] < 0) ix[d] = 0;
    if (ix[d] >= CL_NBIN) ix[d] = CL_NBIN - 1;
  }
  if (cl->bin_off) {
    PetscInt ax, ay, az;
    for (ax = PetscMax(ix[0] - 1, (PetscInt)0); ax <= PetscMin(ix[0] + 1, (PetscInt)(CL_NBIN - 1)); ++ax)
      for (ay = PetscMax(ix[1] - 1, (PetscInt)0); ay <= PetscMin(ix[1] + 1, (PetscInt)(CL_NBIN - 1)); ++ay)
        for (az = PetscMax(ix[2] - 1, (PetscInt)0); az <= PetscMin(ix[2] + 1, (PetscInt)(CL_NBIN - 1)); ++az) {
          PetscInt cell = ax * CL_NBIN * CL_NBIN + ay * CL_NBIN + az, s;
          for (s = cl->bin_off[cell]; s < cl->bin_off[cell + 1]; ++s) {
            e = cl->bin_seg[s];
            ClSegProject(cl->xyz, cl->seg, e, p, &t, &d2, tau0, &L);
            if (d2 < best_d2 - 1.0e-18 || (PetscAbsReal(d2 - best_d2) <= 1.0e-18 && e < best)) {
              best     = e;
              best_d2  = d2;
              best_t   = t;
              best_L   = L;
              best_tau[0] = tau0[0];
              best_tau[1] = tau0[1];
              best_tau[2] = tau0[2];
            }
          }
        }
  }
  if (best_d2 >= PETSC_MAX_REAL / 2) {
    for (e = 0; e < cl->nseg; ++e) {
      ClSegProject(cl->xyz, cl->seg, e, p, &t, &d2, tau0, &L);
      if (d2 < best_d2 - 1.0e-18 || (PetscAbsReal(d2 - best_d2) <= 1.0e-18 && e < best)) {
        best        = e;
        best_d2     = d2;
        best_t      = t;
        best_tau[0] = tau0[0];
        best_tau[1] = tau0[1];
        best_tau[2] = tau0[2];
      }
    }
  }
  (void)best_L;
  *e_out   = best;
  *t_out   = best_t;
  tau[0]   = best_tau[0];
  tau[1]   = best_tau[1];
  tau[2]   = best_tau[2];
  *dist    = PetscSqrtReal(best_d2);
  {
    PetscInt  ia = cl->seg[2 * best], ib = cl->seg[2 * best + 1];
    *r0 = (1.0 - best_t) * cl->r[ia] + best_t * cl->r[ib];
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ClBuildSearch(CenterlinePC *cl)
{
  PetscFunctionBegin;
  PetscCall(PetscMalloc1(2 * cl->nseg, &cl->bounds));
  PetscCall(PetscMalloc1(cl->nseg, &cl->searchEdges));
  std::iota(cl->searchEdges, cl->searchEdges + cl->nseg, PetscInt{0});
  ClBuildBounds(cl, 0, cl->nseg);
  if (cl->searchMode == 1) PetscCall(ClBuildBins(cl));
  PetscFunctionReturn(PETSC_SUCCESS);
}

struct CenterlineErrorNode {
  PetscInt velocity, pressure, segment;
  PetscReal volume, tangent[3];
};

struct CenterlineErrorGeometry_t {
  DM dm;
  std::vector<CenterlineErrorNode> nodes;
  std::vector<PetscReal> sectionVolume;
  PetscReal volume;
};

PetscErrorCode CenterlineErrorGeometryCreate(DM dm, const char *path, CenterlineErrorGeometry **out)
{
  CenterlinePC *graph;
  CenterlineErrorGeometry *geometry;
  PetscSection ls, gs, cs;
  PetscInt cStart, cEnd, vStart, vEnd, start;
  IS cells;
  Vec local, weights, coords;
  const PetscInt *number;
  const PetscScalar *x, *w;
  PetscScalar *l;
  MPI_Comm comm = PetscObjectComm((PetscObject)dm);

  PetscFunctionBegin;
  PetscCall(PetscNew(&graph));
  graph->comm = comm;
  PetscCall(ClLoadGraph(graph, path));
  PetscCall(ClBuildSearch(graph));
  geometry = new CenterlineErrorGeometry;
  geometry->dm = dm;
  PetscCall(DMGetLocalSection(dm, &ls));
  PetscCall(DMGetGlobalSection(dm, &gs));
  PetscCall(DMGetCoordinateSection(dm, &cs));
  PetscCall(DMGetCoordinatesLocal(dm, &coords));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  PetscCall(DMPlexGetDepthStratum(dm, 0, &vStart, &vEnd));
  PetscCall(DMPlexGetCellNumbering(dm, &cells));
  PetscCall(ISGetIndices(cells, &number));
  PetscCall(DMGetLocalVector(dm, &local));
  PetscCall(DMGetGlobalVector(dm, &weights));
  PetscCall(VecZeroEntries(local));
  PetscCall(VecZeroEntries(weights));
  PetscCall(VecGetArray(local, &l));
  /* Lumping the tetrahedron volumes at pressure vertices gives a
     common nodal quadrature independent of the preconditioner. */
  for (PetscInt c = cStart; c < cEnd; ++c) {
    PetscInt n = 0, *closure = NULL;
    PetscReal volume;
    if (number[c - cStart] < 0) continue;
    PetscCall(DMPlexComputeCellGeometryFVM(dm, c, &volume, NULL, NULL));
    PetscCall(DMPlexGetTransitiveClosure(dm, c, PETSC_TRUE, &n, &closure));
    for (PetscInt k = 0; k < n; ++k) {
      const PetscInt v = closure[2 * k];
      PetscInt p;
      if (v < vStart || v >= vEnd) continue;
      PetscCall(PetscSectionGetFieldOffset(ls, v, 1, &p));
      l[p] += volume / 4;
    }
    PetscCall(DMPlexRestoreTransitiveClosure(dm, c, PETSC_TRUE, &n, &closure));
  }
  PetscCall(VecRestoreArray(local, &l));
  PetscCall(ISRestoreIndices(cells, &number));
  PetscCall(DMLocalToGlobal(dm, local, ADD_VALUES, weights));
  PetscCall(DMRestoreLocalVector(dm, &local));
  PetscCall(VecGetOwnershipRange(weights, &start, NULL));
  PetscCall(VecGetArrayRead(weights, &w));
  PetscCall(VecGetArrayRead(coords, &x));
  geometry->sectionVolume.resize(graph->nseg);
  std::vector<PetscReal> localVolume(graph->nseg);
  for (PetscInt v = vStart; v < vEnd; ++v) {
    PetscInt p, u, co, constraints;
    PetscReal t, radius, distance, norm = 0.0;
    CenterlineErrorNode node;

    PetscCall(PetscSectionGetFieldOffset(gs, v, 1, &p));
    if (p < start) continue;
    node.volume = PetscRealPart(w[p - start]);
    PetscCheck(node.volume > 0.0, comm, PETSC_ERR_PLIB, "Nonpositive pressure vertex quadrature weight");
    PetscCall(PetscSectionGetFieldOffset(ls, v, 1, &node.pressure));
    PetscCall(PetscSectionGetFieldOffset(ls, v, 0, &u));
    PetscCall(PetscSectionGetFieldConstraintDof(ls, v, 0, &constraints));
    PetscCheck(constraints == 0 || constraints == 3, comm, PETSC_ERR_SUP, "Expected three free or three constrained velocity components");
    node.velocity = constraints ? -1 : u;
    PetscCall(PetscSectionGetOffset(cs, v, &co));
    const PetscReal point[3] = {PetscRealPart(x[co]), PetscRealPart(x[co + 1]), PetscRealPart(x[co + 2])};
    ClNearestSeg(graph, point, node.segment, t, radius, distance);
    const PetscInt a = graph->seg[2 * node.segment], b = graph->seg[2 * node.segment + 1];
    for (PetscInt d = 0; d < 3; ++d) {
      node.tangent[d] = graph->xyz[3 * b + d] - graph->xyz[3 * a + d];
      norm += PetscSqr(node.tangent[d]);
    }
    PetscCheck(norm > 0.0, comm, PETSC_ERR_ARG_WRONG, "Zero length centerline segment");
    for (PetscInt d = 0; d < 3; ++d) node.tangent[d] /= PetscSqrtReal(norm);
    localVolume[node.segment] += node.volume;
    geometry->nodes.push_back(node);
  }
  PetscCall(VecRestoreArrayRead(coords, &x));
  PetscCall(VecRestoreArrayRead(weights, &w));
  PetscCall(DMRestoreGlobalVector(dm, &weights));
  PetscCallMPI(MPIU_Allreduce(localVolume.data(), geometry->sectionVolume.data(), graph->nseg, MPIU_REAL, MPI_SUM, comm));
  geometry->volume = std::accumulate(geometry->sectionVolume.begin(), geometry->sectionVolume.end(), PetscReal{0});
  PetscCheck(geometry->volume > 0, comm, PETSC_ERR_PLIB, "No volume in error quadrature");
  PetscCall(CenterlinePCDestroy(&graph));
  *out = geometry;
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CenterlineErrorMeasure(CenterlineErrorGeometry *geometry, Vec error, PetscReal metrics[3])
{
  Vec local;
  const PetscScalar *values;
  PetscReal localVelocity[2] = {0, 0}, velocity[2], pressure = 0.0;
  const PetscInt n = static_cast<PetscInt>(geometry->sectionVolume.size());
  std::vector<PetscReal> localPressure(n), pressureSum(n);
  MPI_Comm comm = PetscObjectComm((PetscObject)error);

  PetscFunctionBegin;
  PetscCall(DMGetLocalVector(geometry->dm, &local));
  PetscCall(VecZeroEntries(local));
  PetscCall(DMGlobalToLocal(geometry->dm, error, INSERT_VALUES, local));
  PetscCall(VecGetArrayRead(local, &values));
  for (const auto &node : geometry->nodes) {
    if (node.velocity >= 0) {
      PetscReal dot = 0.0, norm = 0.0;
      for (PetscInt d = 0; d < 3; ++d) {
        const PetscReal component = PetscRealPart(values[node.velocity + d]);
        dot += component * node.tangent[d];
        norm += PetscSqr(component);
      }
      localVelocity[0] += node.volume * PetscSqr(dot);
      localVelocity[1] += node.volume * PetscMax(0.0, norm - PetscSqr(dot));
    }
    localPressure[node.segment] += node.volume * PetscRealPart(values[node.pressure]);
  }
  PetscCall(VecRestoreArrayRead(local, &values));
  PetscCall(DMRestoreLocalVector(geometry->dm, &local));
  PetscCallMPI(MPIU_Allreduce(localVelocity, velocity, 2, MPIU_REAL, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(localPressure.data(), pressureSum.data(), n, MPIU_REAL, MPI_SUM, comm));
  for (PetscInt i = 0; i < n; ++i)
    if (geometry->sectionVolume[i] > 0) pressure += PetscSqr(pressureSum[i]) / geometry->sectionVolume[i];
  metrics[0] = PetscSqrtReal(velocity[0] / geometry->volume);
  metrics[1] = PetscSqrtReal(velocity[1] / geometry->volume);
  metrics[2] = PetscSqrtReal(pressure / geometry->volume);
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CenterlineErrorGeometryDestroy(CenterlineErrorGeometry **geometry)
{
  PetscFunctionBegin;
  delete *geometry;
  *geometry = NULL;
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CenterlinePCCreate(MPI_Comm comm, const char *graphfile, PetscReal nu, PetscReal dt, PetscInt nRo, const PetscReal outletRo[], CenterlinePC **cl_out)
{
  CenterlinePC *cl;
  PetscInt      i, k;
  PetscReal     roMin = 0.0, roMax = 0.0;
  const char   *searchModes[] = {"bvh", "bin24"};
  const char   *velocityBases[] = {"nodal", "segment"};

  PetscFunctionBegin;
  PetscCall(PetscNew(&cl));
  cl->comm = comm;
  cl->nu   = nu;
  cl->dt   = dt;
  cl->gamma = CL_GAMMA;
  cl->weight = 1.0;
  PetscCall(PetscOptionsGetReal(NULL, NULL, "-centerline_gamma", &cl->gamma, NULL));
  PetscCall(PetscOptionsGetReal(NULL, NULL, "-bench_coarse_weight", &cl->weight, NULL));
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-centerline_galerkin", &cl->galerkin, NULL));
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-centerline_residual", &cl->residual, NULL));
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-centerline_diagnostic", &cl->diagnostic, NULL));
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-centerline_full_pressure", &cl->fullPressure, NULL));
  cl->pressureRadius = 0.0;
  PetscCall(PetscOptionsGetReal(NULL, NULL, "-centerline_pressure_radius", &cl->pressureRadius, NULL));
  PetscCheck(cl->pressureRadius >= 0.0, comm, PETSC_ERR_ARG_OUTOFRANGE, "centerline_pressure_radius must be nonnegative");
  if (cl->pressureRadius > 0.0) cl->fullPressure = PETSC_FALSE;
  PetscCall(PetscOptionsGetEList(NULL, NULL, "-centerline_search", searchModes, 2, &cl->searchMode, NULL));
  PetscCall(PetscOptionsGetEList(NULL, NULL, "-centerline_velocity_basis", velocityBases, 2, &cl->velocityBasis, NULL));
  PetscCall(PetscPrintf(comm, "centerline modes: search=%s velocity_basis=%s\n", searchModes[cl->searchMode], velocityBases[cl->velocityBasis]));
  PetscCheck(cl->gamma > 0.0, comm, PETSC_ERR_ARG_OUTOFRANGE, "centerline_gamma must be positive");
  PetscCheck(cl->weight >= 0.0, comm, PETSC_ERR_ARG_OUTOFRANGE, "bench_coarse_weight must be nonnegative");
  PetscCheck(!cl->residual || cl->weight <= 2.0, comm, PETSC_ERR_ARG_OUTOFRANGE, "residual-minimizing bench_coarse_weight must be in [0,2]");
  PetscCall(ClLoadGraph(cl, graphfile));
  PetscCall(ClBuildDofs(cl));
  if (nRo) {
    PetscCheck(outletRo, comm, PETSC_ERR_ARG_NULL, "outletRo is NULL");
    PetscCheck(nRo == cl->n_outlet, comm, PETSC_ERR_ARG_SIZ, "outlet Ro count %" PetscInt_FMT " != centerline outlets %" PetscInt_FMT, nRo, cl->n_outlet);
  }
  k = 0;
  for (i = 0; i < cl->nterm; ++i) {
    char expect[32];
    if (cl->term_inlet[i]) continue;
    if (nRo) {
      PetscCall(PetscSNPrintf(expect, sizeof(expect), "side%" PetscInt_FMT, k + 5));
      PetscCheck(!strcmp(cl->term_name + 64 * i, expect), comm, PETSC_ERR_ARG_WRONG, "centerline outlet %" PetscInt_FMT " is %s, expected %s (wk column order)", k, cl->term_name + 64 * i, expect);
      cl->outlet_Ro[k] = outletRo[k];
    }
    if (k == 0) roMin = roMax = cl->outlet_Ro[k];
    else {
      if (cl->outlet_Ro[k] < roMin) roMin = cl->outlet_Ro[k];
      if (cl->outlet_Ro[k] > roMax) roMax = cl->outlet_Ro[k];
    }
    ++k;
  }
  PetscCheck(k == cl->n_outlet, comm, PETSC_ERR_PLIB, "outlet walk %" PetscInt_FMT " != n_outlet %" PetscInt_FMT, k, cl->n_outlet);
  PetscCall(PetscPrintf(comm, "centerline: n=%" PetscInt_FMT " segs=%" PetscInt_FMT " terminals=%" PetscInt_FMT " (inlets %" PetscInt_FMT " outlets %" PetscInt_FMT ")  1D dofs=%" PetscInt_FMT "\n", cl->n, cl->nseg, cl->nterm, cl->n_inlet, cl->n_outlet, cl->ncl));
  PetscCall(PetscPrintf(comm, "centerline: operator=%s composition=%s weight=%g gamma=%g Ro=[%g,%g] nu=%g dt=%g\n", cl->galerkin ? "Galerkin E^T J E" : "1D Stokes beta=0", cl->residual ? "residual-minimizing" : "additive", (double)cl->weight, (double)cl->gamma, (double)roMin, (double)roMax, (double)nu, (double)dt));
  if (!cl->galerkin) PetscCall(ClAssembleStokes(cl));
  PetscCall(ClBuildSearch(cl));
  *cl_out = cl;
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CenterlinePCSetupTransfer(CenterlinePC *cl, DM dm)
{
  PetscSection       gs, cs;
  Vec                coords;
  const PetscScalar *x;
  PetscInt           dim, vStart, vEnd, v, nloc, N, lm;
  PetscInt           coverage[5] = {0, 0, 0, 0, 0}; /* vertices, disk, free velocity, covered velocity, covered pressure */
  PetscReal          zsum = 0, zmin = PETSC_MAX_REAL;
  PetscLogDouble     start, end;

  PetscFunctionBegin;
  PetscCall(PetscTime(&start));
  PetscCall(DMGetDimension(dm, &dim));
  PetscCheck(dim == 3, cl->comm, PETSC_ERR_SUP, "centerline transfer requires a 3D fine mesh");
  PetscCall(DMPlexGetDepthStratum(dm, 0, &vStart, &vEnd));
  PetscCall(DMGetGlobalSection(dm, &gs));
  PetscCall(DMGetCoordinateSection(dm, &cs));
  PetscCall(DMGetCoordinatesLocal(dm, &coords));
  PetscCall(VecGetArrayRead(coords, &x));
  {
    Vec g;
    PetscCall(DMGetGlobalVector(dm, &g));
    PetscCall(VecGetLocalSize(g, &nloc));
    PetscCall(VecGetSize(g, &N));
    PetscCall(DMRestoreGlobalVector(dm, &g));
  }
  lm = (cl->rank == 0) ? cl->ncl : 0;
  /* Store R transposed so both transfers assemble on locally owned fine rows. */
  Mat *transfers[2] = {&cl->E, &cl->Rt};
  for (PetscInt i = 0; i < (cl->galerkin ? 1 : 2); ++i) {
    Mat *transfer = transfers[i];
    PetscCall(MatCreate(cl->comm, transfer));
    PetscCall(MatSetSizes(*transfer, nloc, lm, N, cl->ncl));
    PetscCall(MatSetType(*transfer, MATAIJ));
    PetscCall(MatSeqAIJSetPreallocation(*transfer, 2, NULL));
    PetscCall(MatMPIAIJSetPreallocation(*transfer, 2, NULL, 2, NULL));
    PetscCall(MatSetOption(*transfer, MAT_IGNORE_ZERO_ENTRIES, PETSC_TRUE));
  }
  for (v = vStart; v < vEnd; ++v) {
    PetscInt  goff, gdof, off0, dof0, off1, dof1, coff, e, k, ia, ib;
    PetscReal p[3], edgeTangent[3], edgeLength, square, t, r0, dist, zeta, phi_a, phi_b, wu_a, wu_b;

    PetscCall(PetscSectionGetOffset(gs, v, &goff));
    if (goff < 0) continue;
    PetscCall(PetscSectionGetDof(gs, v, &gdof));
    if (gdof <= 0) continue;
    PetscCall(PetscSectionGetFieldDof(gs, v, 0, &dof0));
    PetscCall(PetscSectionGetFieldDof(gs, v, 1, &dof1));
    PetscCall(PetscSectionGetFieldOffset(gs, v, 0, &off0));
    PetscCall(PetscSectionGetFieldOffset(gs, v, 1, &off1));
    PetscCall(PetscSectionGetOffset(cs, v, &coff));
    PetscCheck(coff >= 0, PETSC_COMM_SELF, PETSC_ERR_ARG_WRONGSTATE, "vertex without coordinates");
    for (k = 0; k < dim; ++k) p[k] = PetscRealPart(x[coff + k]);
    if (cl->searchMode == 1) PetscCall(ClNearestSegBins(cl, p, &e, &t, edgeTangent, &r0, &dist));
    else {
      ClNearestSeg(cl, p, e, t, r0, dist);
      if (cl->velocityBasis == 1) ClSegProject(cl->xyz, cl->seg, e, p, &t, &square, edgeTangent, &edgeLength);
    }
    ia    = cl->seg[2 * e];
    ib    = cl->seg[2 * e + 1];
    phi_a = 1.0 - t;
    phi_b = t;
    r0    = PetscMax(r0, 1.0e-12);
    ++coverage[0];
    /* (3.6): ζ(y)=1-y^2 only for y in [0,1]. Outside the cross-section Cs(s) the weight is 0. */
    zeta  = PetscMax(0.0, 1.0 - (dist / r0) * (dist / r0));
    wu_a  = zeta * phi_a;
    wu_b  = zeta * phi_b;
    if (dist <= r0) {
      zsum += zeta;
      if (zeta < zmin) zmin = zeta;
      ++coverage[1];
    }
    {
      /* Global field offsets of a fully constrained field alias the next free field.
         Wall/inlet velocity is not in the KSP vector; write only unconstrained components. */
      const PetscInt *cind0 = NULL, *cind1 = NULL;
      PetscInt        cdof0 = 0, cdof1 = 0, free_k, kk;
      PetscCall(PetscSectionGetFieldConstraintDof(gs, v, 0, &cdof0));
      PetscCall(PetscSectionGetFieldConstraintDof(gs, v, 1, &cdof1));
      if (cdof0 > 0) PetscCall(PetscSectionGetFieldConstraintIndices(gs, v, 0, &cind0));
      if (cdof1 > 0) PetscCall(PetscSectionGetFieldConstraintIndices(gs, v, 1, &cind1));
      if (off0 >= 0 && dof0 > cdof0) ++coverage[2];
      if (off0 >= 0 && dof0 > cdof0 && zeta > 0.0) {
        const PetscInt ua = cl->eu0[e], ub = cl->eu1[e];
        /* A correction has homogeneous inlet data on both levels. */
        if (!cl->velocityBasis) {
          for (kk = 0; kk < cl->n_inlet; ++kk) {
            if (ua == cl->inlet_u[kk]) wu_a = 0.0;
            if (ub == cl->inlet_u[kk]) wu_b = 0.0;
          }
        }
        if (wu_a > 0.0 || wu_b > 0.0) ++coverage[3];
        free_k = 0;
        for (k = 0; k < dof0 && k < 3; ++k) {
          PetscBool constrained = PETSC_FALSE;
          for (kk = 0; kk < cdof0; ++kk)
            if (cind0[kk] == k) constrained = PETSC_TRUE;
          if (constrained) continue;
          PetscReal wa = (cl->velocityBasis ? edgeTangent[k] : cl->tangent[3 * ua + k]) * wu_a;
          PetscReal wb = (cl->velocityBasis ? edgeTangent[k] : cl->tangent[3 * ub + k]) * wu_b;
          if (cl->Rt) {
            PetscCall(MatSetValue(cl->Rt, off0 + free_k, ua, wa, ADD_VALUES));
            PetscCall(MatSetValue(cl->Rt, off0 + free_k, ub, wb, ADD_VALUES));
          }
          PetscCall(MatSetValue(cl->E, off0 + free_k, ua, wa, ADD_VALUES));
          PetscCall(MatSetValue(cl->E, off0 + free_k, ub, wb, ADD_VALUES));
          ++free_k;
        }
      }
      /* Algorithm 3.2 restricts pressure to D_i cap C_s(s).  The default keeps the historical
         choice: the inscribed disk (dist <= r0), or the whole lumen with -centerline_full_pressure.
         A positive -centerline_pressure_radius kappa replaces both by dist <= kappa*r0. */
      if (off1 >= 0 && dof1 > cdof1 && (cl->pressureRadius > 0.0 ? dist <= cl->pressureRadius * r0 : (dist <= r0 || cl->fullPressure))) {
        ++coverage[4];
        /* Algorithm 3.2: restrict pressure with ψ = 1, extend pressure with ψ = φ. */
        /* The full-lumen variant treats the inscribed disk as a velocity profile,
           while preserving constant pressure over the actual 3D lumen. */
        if (cl->Rt) {
          /* Algorithm 3.2 / (3.18): the extension is the transpose of the restriction,
             so the pressure restriction must carry the same hat weights as E below.
             Counting 1.0 at both endpoints instead made R != E^T and over-drove the
             coarse pressure correction (step 0: 113 -> 69 GMRES iterations). */
          PetscCall(MatSetValue(cl->Rt, off1, cl->n_u + ia, phi_a, ADD_VALUES));
          PetscCall(MatSetValue(cl->Rt, off1, cl->n_u + ib, phi_b, ADD_VALUES));
        }
        PetscCall(MatSetValue(cl->E, off1, cl->n_u + ia, phi_a, ADD_VALUES));
        PetscCall(MatSetValue(cl->E, off1, cl->n_u + ib, phi_b, ADD_VALUES));
      }
    }
  }
  PetscCall(VecRestoreArrayRead(coords, &x));
  for (PetscInt i = 0; i < (cl->galerkin ? 1 : 2); ++i) {
    PetscCall(MatAssemblyBegin(*transfers[i], MAT_FINAL_ASSEMBLY));
    PetscCall(MatAssemblyEnd(*transfers[i], MAT_FINAL_ASSEMBLY));
  }
  {
    PetscInt  totals[5];
    PetscReal zsum_g = 0, zmin_g = 0;
    PetscCallMPI(MPIU_Allreduce(coverage, totals, 5, MPIU_INT, MPI_SUM, cl->comm));
    PetscCallMPI(MPIU_Allreduce(&zsum, &zsum_g, 1, MPIU_REAL, MPI_SUM, cl->comm));
    PetscCallMPI(MPIU_Allreduce(&zmin, &zmin_g, 1, MPIU_REAL, MPI_MIN, cl->comm));
    PetscCall(PetscPrintf(cl->comm, "centerline transfer: coarse=%" PetscInt_FMT " fine=%" PetscInt_FMT " disk vertices=%" PetscInt_FMT "/%" PetscInt_FMT " velocity vertices=%" PetscInt_FMT "/%" PetscInt_FMT " pressure vertices=%" PetscInt_FMT " pressure support=%s mean zeta=%g min zeta=%g\n", cl->ncl, N, totals[1], totals[0], totals[3], totals[2], totals[4], cl->fullPressure ? "lumen" : "inscribed disk", totals[1] ? (double)(zsum_g / totals[1]) : 0.0, totals[1] ? (double)zmin_g : 0.0));
  }
  if (cl->diagnostic) {
    PetscReal *norms;
    PetscInt   zeroVelocity = 0, zeroPressure = 0;

    PetscCall(PetscMalloc1(cl->ncl, &norms));
    PetscCall(MatGetColumnNorms(cl->E, NORM_INFINITY, norms));
    for (PetscInt i = 0; i < cl->n_u; ++i) zeroVelocity += (norms[i] == 0.0);
    for (PetscInt i = cl->n_u; i < cl->ncl; ++i) zeroPressure += (norms[i] == 0.0);
    PetscCall(PetscPrintf(cl->comm, "centerline transfer: empty velocity columns=%" PetscInt_FMT " (including %" PetscInt_FMT " fixed inlet) empty pressure columns=%" PetscInt_FMT "\n", zeroVelocity, cl->n_inlet, zeroPressure));
    PetscCall(PetscFree(norms));
  }
  PetscCall(PetscTime(&end));
  if (cl->pressureRadius > 0.0) PetscCall(PetscPrintf(cl->comm, "centerline pressure radius: pressure support limited to %.6g*r0\n", (double)cl->pressureRadius));
  PetscCall(PetscPrintf(cl->comm, "centerline transfer setup: %.3f s\n", (double)(end - start)));
  PetscCall(PetscPrintf(cl->comm, "BENCH transfer coarse_dofs=%" PetscInt_FMT " wall_s=%.9f weight=%.16g\n", cl->ncl, (double)(end - start), (double)cl->weight));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ClSetUpPostSmoother(CenterlinePC *cl, Mat A, Mat P)
{
  PetscInt preCount, postCount, preMin, preMax, minLevel, maxLevel;
  IS *preOuter, *preInner, *postOuter, *postInner;
  KSP *preKsp, *postKsp;
  PetscMPIInt localMatch = 1, globalMatch;

  PetscFunctionBegin;
  PetscCall(PCSetOperators(cl->post, A, P));
  PetscCall(PCSetUp(cl->post));
  PetscCall(PCASMGetLocalSubdomains(cl->inner, &preCount, &preOuter, &preInner));
  PetscCall(PCASMGetLocalSubdomains(cl->post, &postCount, &postOuter, &postInner));
  if (preCount != postCount || (preInner == NULL) != (postInner == NULL)) localMatch = 0;
  for (PetscInt i = 0; localMatch && i < preCount; ++i) {
    PetscBool equal;
    PetscCall(ISEqual(preOuter[i], postOuter[i], &equal));
    if (!equal) localMatch = 0;
    if (preInner) {
      if ((preInner[i] == NULL) != (postInner[i] == NULL)) localMatch = 0;
      else if (preInner[i]) {
        PetscCall(ISEqual(preInner[i], postInner[i], &equal));
        if (!equal) localMatch = 0;
      }
    }
  }
  PetscCallMPI(MPI_Allreduce(&localMatch, &globalMatch, 1, MPI_INT, MPI_MIN, cl->comm));
  PetscCheck(globalMatch, cl->comm, PETSC_ERR_ARG_INCOMP, "Pre- and post-smoother ASM index sets differ");
  PetscCall(PCASMGetSubKSP(cl->inner, NULL, NULL, &preKsp));
  PetscCall(PCASMGetSubKSP(cl->post, NULL, NULL, &postKsp));
  preMin = PETSC_MAX_INT;
  preMax = 0;
  for (PetscInt i = 0; i < preCount; ++i) {
    PC preFactor, postFactor;
    PetscBool preILU, postILU;
    PetscInt level;
    PetscCall(KSPGetPC(preKsp[i], &preFactor));
    PetscCall(KSPGetPC(postKsp[i], &postFactor));
    PetscCall(PetscObjectTypeCompare((PetscObject)preFactor, PCILU, &preILU));
    PetscCall(PetscObjectTypeCompare((PetscObject)postFactor, PCILU, &postILU));
    PetscCheck(preILU && postILU, PETSC_COMM_SELF, PETSC_ERR_ARG_INCOMP, "Both smoothers require ILU subdomain solvers");
    PetscCall(PCFactorGetLevels(preFactor, &level));
    preMin = PetscMin(preMin, level);
    preMax = PetscMax(preMax, level);
    PetscCall(PCFactorSetLevels(postFactor, cl->postLevels));
    PetscCall(PCFactorGetLevels(postFactor, &level));
    PetscCheck(level == cl->postLevels, PETSC_COMM_SELF, PETSC_ERR_PLIB, "Unexpected post-smoothing ILU level");
  }
  PetscCallMPI(MPIU_Allreduce(&preMin, &minLevel, 1, MPIU_INT, MPI_MIN, cl->comm));
  PetscCallMPI(MPIU_Allreduce(&preMax, &maxLevel, 1, MPIU_INT, MPI_MAX, cl->comm));
  PetscCheck(minLevel == maxLevel, cl->comm, PETSC_ERR_ARG_INCOMP, "Expected one pre-smoothing ILU level across subdomains");
  PetscCall(PetscPrintf(cl->comm, "BENCH smoothers pre_ilu=%" PetscInt_FMT " post_ilu=%" PetscInt_FMT " same_subdomains=1\n", minLevel, cl->postLevels));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* PCCOMPOSITE copies the Jacobian onto ASM only once, so later Newton steps kept a stale ILU.
   This shell forwards the current operators on every setup. */
static PetscErrorCode CenterlinePCSetUp(PC pc)
{
  CenterlinePC *cl;
  Mat           A, P;

  PetscFunctionBegin;
  PetscCall(PCShellGetContext(pc, (void **)&cl));
  PetscCall(PCGetOperators(pc, &A, &P));
  PetscCall(PCSetOperators(cl->inner, A, P));
  PetscCall(PCSetUp(cl->inner));
  if (cl->post) PetscCall(ClSetUpPostSmoother(cl, A, P));
  if (cl->galerkin || !cl->ksp) {
    PetscLogDouble start, end;
    PetscCall(PetscTime(&start));
    if (cl->galerkin) PetscCall(MatGalerkin(cl->E, P, cl->E, cl->A ? MAT_REUSE_MATRIX : MAT_INITIAL_MATRIX, PETSC_DETERMINE, &cl->A));
    PetscCall(ClSetCoarseSolver(cl));
    PetscCall(PetscTime(&end));
    PetscCall(PetscPrintf(cl->comm, "BENCH coarse_factor wall_s=%.9f\n", (double)(end - start)));
  }
  cl->applications = 0;
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CenterlinePCSetMultiplicative(CenterlinePC *cl, PetscBool multiplicative)
{
  PetscFunctionBegin;
  PetscCheck(!multiplicative || !cl->residual, cl->comm, PETSC_ERR_ARG_INCOMP, "V-cycle and residual-minimizing correction cannot be combined");
  cl->multiplicative = multiplicative;
  cl->applications = 0;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ClApplyCoarse(CenterlinePC *cl, Vec r, Vec update, bench_cycle::Counts *counts = NULL)
{
  PetscFunctionBegin;
  if (cl->galerkin) {
    PetscCall(MatMultTranspose(cl->E, r, cl->ycl));
  } else {
    PetscCall(MatMultTranspose(cl->Rt, r, cl->ycl));
    if (cl->rank == 0) {
      for (PetscInt i = 0; i < cl->n_outlet; ++i) PetscCall(VecSetValue(cl->ycl, cl->outlet_u[i], 0.0, INSERT_VALUES));
    }
    PetscCall(VecAssemblyBegin(cl->ycl));
    PetscCall(VecAssemblyEnd(cl->ycl));
  }
  if (counts) ++counts->restriction;
  if (cl->coarseSubcommSize > 0) {
    PetscScalar *a, *b;

    PetscCall(ClVecToSub(cl, cl->ycl, cl->subYFull));
    if (cl->subRank >= 0) {
      PetscCall(VecGetArray(cl->subYFull, &a));
      PetscCall(VecGetArray(cl->subY, &b));
      PetscCall(PetscArraycpy(b, a, cl->subRows));
      PetscCall(VecRestoreArray(cl->subY, &b));
      PetscCall(VecRestoreArray(cl->subYFull, &a));
      PetscCall(KSPSolve(cl->subKSP, cl->subY, cl->subZ));
      PetscCall(VecGetArray(cl->subZFull, &a));
      PetscCall(VecGetArray(cl->subZ, &b));
      PetscCall(PetscArraycpy(a, b, cl->subRows));
      PetscCall(VecRestoreArray(cl->subZ, &b));
      PetscCall(VecRestoreArray(cl->subZFull, &a));
    }
    PetscCall(ClVecToSub(cl, cl->subZFull, cl->zcl));
  } else {
    PetscCall(KSPSolve(cl->ksp, cl->ycl, cl->zcl));
  }
  if (counts) ++counts->coarseSolve;
  PetscCall(MatMult(cl->E, cl->zcl, update));
  if (counts) ++counts->prolongation;
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CenterlinePCApplyRAS(CenterlinePC *cl, Vec rhs, Vec update)
{
  PetscFunctionBegin;
  PetscCall(PCApply(cl->inner, rhs, update));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CenterlinePCApplyCoarse(CenterlinePC *cl, Vec rhs, Vec update)
{
  PetscFunctionBegin;
  PetscCall(ClApplyCoarse(cl, rhs, update));
  PetscCall(VecScale(update, cl->weight));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode CenterlinePCApply(PC pc, Vec x, Vec y)
{
  CenterlinePC *cl;
  Vec           r;
  Mat           J = NULL;
  PetscReal     alpha;
  PetscBool     inspect;

  PetscFunctionBegin;
  PetscCall(PCShellGetContext(pc, (void **)&cl));
  PetscCall(PCApply(cl->inner, x, y));
  if (cl->weight == 0.0 && !cl->multiplicative) PetscFunctionReturn(PETSC_SUCCESS);
  r = x;
  alpha = cl->weight;
  inspect = (PetscBool)(cl->residual || (cl->diagnostic && cl->applications < 2));
  if (cl->multiplicative || inspect) PetscCall(PCGetOperators(pc, &J, NULL));
  if (cl->multiplicative || cl->residual) {
    if (!cl->fineResidual) PetscCall(VecDuplicate(x, &cl->fineResidual));
    PetscCall(MatMult(J, y, cl->fineResidual));
    PetscCall(VecAYPX(cl->fineResidual, -1.0, x));
    r = cl->fineResidual;
  }
  if (!cl->ywork) PetscCall(VecDuplicate(y, &cl->ywork));
  PetscCall(ClApplyCoarse(cl, r, cl->ywork));
  if (inspect) {
    PetscScalar dots[2];
    Vec         vectors[2];

    if (!cl->fineImage) PetscCall(VecDuplicate(x, &cl->fineImage));
    PetscCall(MatMult(J, cl->ywork, cl->fineImage));
    vectors[0] = r;
    vectors[1] = cl->fineImage;
    PetscCall(VecMDot(cl->fineImage, 2, vectors, dots));
    const PetscReal dot = PetscRealPart(dots[0]), square = PetscRealPart(dots[1]);
    const PetscReal optimal = square > PETSC_SMALL * PETSC_SMALL ? dot / square : 0.0;
    if (cl->residual) alpha *= optimal;
    if (cl->diagnostic && cl->applications < 2) {
      PetscReal nr, nc, nlocal;
      PetscCall(VecNorm(r, NORM_2, &nr));
      PetscCall(VecNorm(cl->ywork, NORM_2, &nc));
      PetscCall(VecNorm(y, NORM_2, &nlocal));
      PetscCall(PetscPrintf(cl->comm, "centerline apply %" PetscInt_FMT ": ||r||=%g ||ASM x||=%g ||c||=%g ||Jc||=%g r.Jc=%g alpha_opt=%g alpha=%g\n", cl->applications, (double)nr, (double)nlocal, (double)nc, (double)PetscSqrtReal(square), (double)dot, (double)optimal, (double)alpha));
    }
  }
  PetscCall(VecAXPY(y, alpha, cl->ywork));
  if (cl->multiplicative) {
    /* An independent post-smoother uses the same subdomains. */
    PetscCall(MatMult(J, y, cl->fineResidual));
    PetscCall(VecAYPX(cl->fineResidual, -1.0, x));
    PetscCall(PCApply(cl->post ? cl->post : cl->inner, cl->fineResidual, cl->ywork));
    PetscCall(VecAXPY(y, 1.0, cl->ywork));
  }
  ++cl->applications;
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CenterlinePCAttachKSP(CenterlinePC *cl, KSP ksp)
{
  PC        inner, shell;
  DM        dm;
  PetscBool setPost;

  PetscFunctionBegin;
  PetscCheck(cl->E, cl->comm, PETSC_ERR_ARG_WRONGSTATE, "CenterlinePCSetupTransfer must run before AttachKSP");
  PetscCall(KSPGetPC(ksp, &inner));
  PetscCall(KSPGetDM(ksp, &dm));
  if (dm) PetscCall(PCSetDM(inner, dm));
  PetscCall(PetscObjectReference((PetscObject)inner));
  cl->inner = inner;
  PetscCall(PetscOptionsGetInt(NULL, NULL, "-bench_post_ilu_levels", &cl->postLevels, &setPost));
  if (setPost) {
    const char *prefix;
    PetscBool asmType;

    PetscCall(PetscObjectTypeCompare((PetscObject)inner, PCASM, &asmType));
    PetscCheck(cl->multiplicative && asmType && dm && cl->postLevels >= 0, cl->comm, PETSC_ERR_ARG_INCOMP, "Independent post-smoothing requires a multiplicative cycle, DM-based ASM and nonnegative ILU fill");
    PetscCall(PCGetOptionsPrefix(inner, &prefix));
    PetscCall(PCCreate(cl->comm, &cl->post));
    PetscCall(PCSetType(cl->post, PCASM));
    PetscCall(PCSetDM(cl->post, dm));
    PetscCall(PCSetOptionsPrefix(cl->post, prefix));
    PetscCall(PCSetFromOptions(cl->post));
  }
  PetscCall(PCCreate(cl->comm, &shell));
  PetscCall(PCSetType(shell, PCSHELL));
  PetscCall(PCShellSetContext(shell, cl));
  PetscCall(PCShellSetSetUp(shell, CenterlinePCSetUp));
  PetscCall(PCShellSetApply(shell, CenterlinePCApply));
  PetscCall(PCShellSetName(shell, "centerline1d"));
  PetscCall(KSPSetPC(ksp, shell));
  PetscCall(PCDestroy(&shell));
  PetscCall(PetscPrintf(cl->comm, "centerline: local PC and centerline correction attached\n"));
  PetscFunctionReturn(PETSC_SUCCESS);
}

struct BenchmarkCyclePC_t {
  PC inner;
  CenterlinePC *coarse; // borrowed; existing application owns its lifetime
  Vec residual, work;
  bench_cycle::Kind kind;
  bench_cycle::Counts count, begin;
  PetscInt setupRequests, eagerBlockRequests, coarseSetupRequests;
};

PetscErrorCode BenchmarkCycleGetFinePatternLocal(BenchmarkCyclePC *ctx, CenterlinePC *coarse, PC *local)
{
  PetscBool isASM;

  PetscFunctionBegin;
  *local = nullptr;
  if (!ctx || !ctx->inner || ctx->coarse != coarse) PetscFunctionReturn(PETSC_SUCCESS);
  if (coarse && (coarse->inner != ctx->inner || (coarse->post && coarse->post != ctx->inner))) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscObjectTypeCompare((PetscObject)ctx->inner, PCASM, &isASM));
  if (isASM) *local = ctx->inner;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BenchmarkCycleSetUp(PC pc)
{
  BenchmarkCyclePC *ctx;
  Mat A, P;
  PetscFunctionBegin;
  PetscCall(PCShellGetContext(pc,(void **)&ctx));
  PetscCall(PCGetOperators(pc,&A,&P));
  ++ctx->setupRequests;
  PetscCall(PCSetOperators(ctx->inner,A,P));
  PetscCall(PCSetUp(ctx->inner));
  {
    PCASMType type;
    KSP *sub;
    PetscInt n,minLevel=PETSC_MAX_INT,maxLevel=-1,globalMin,globalMax,total;
    PetscCall(PCASMGetType(ctx->inner,&type));
    PetscCheck(type==PC_ASM_RESTRICT,PetscObjectComm((PetscObject)pc),PETSC_ERR_SUP,"Explicit-cycle pilot requires restricted ASM");
    PetscCall(PCASMGetSubKSP(ctx->inner,&n,NULL,&sub));
    for (PetscInt i=0;i<n;++i) {
      PC factor; PetscBool preonly,ilu; PetscInt level;
      PetscCall(PetscObjectTypeCompare((PetscObject)sub[i],KSPPREONLY,&preonly));
      PetscCall(KSPGetPC(sub[i],&factor));
      PetscCall(PetscObjectTypeCompare((PetscObject)factor,PCILU,&ilu));
      PetscCheck(preonly && ilu,PetscObjectComm((PetscObject)pc),PETSC_ERR_SUP,"Explicit-cycle pilot requires fixed PREONLY/ILU subdomain actions");
      PetscCall(PCFactorGetLevels(factor,&level));
      minLevel=PetscMin(minLevel,level); maxLevel=PetscMax(maxLevel,level);
    }
    PetscCallMPI(MPIU_Allreduce(&minLevel,&globalMin,1,MPIU_INT,MPI_MIN,PetscObjectComm((PetscObject)pc)));
    PetscCallMPI(MPIU_Allreduce(&maxLevel,&globalMax,1,MPIU_INT,MPI_MAX,PetscObjectComm((PetscObject)pc)));
    PetscCallMPI(MPIU_Allreduce(&n,&total,1,MPIU_INT,MPI_SUM,PetscObjectComm((PetscObject)pc)));
    PetscCheck(globalMin>=0 && globalMin==globalMax,PetscObjectComm((PetscObject)pc),PETSC_ERR_SUP,"Explicit-cycle pilot requires uniform nonnegative local ILU fill");
    PetscCall(PetscPrintf(PetscObjectComm((PetscObject)pc),"BENCH cycle_local subdomains=%" PetscInt_FMT " ilu=%" PetscInt_FMT " ksp=preonly pc=ilu asm=restrict post_object=reuse\n",total,globalMin));
  }
  ++ctx->eagerBlockRequests;
  PetscCall(PCSetUpOnBlocks(ctx->inner));
  if (ctx->coarse && (ctx->coarse->galerkin || !ctx->coarse->ksp)) {
    ++ctx->coarseSetupRequests;
    if (ctx->coarse->galerkin) PetscCall(MatGalerkin(ctx->coarse->E,P,ctx->coarse->E,ctx->coarse->A ? MAT_REUSE_MATRIX : MAT_INITIAL_MATRIX,PETSC_DETERMINE,&ctx->coarse->A));
    PetscCall(ClSetCoarseSolver(ctx->coarse));
  }
  if (ctx->coarse) {
    PC factor; PetscBool preonly,lu;
    PetscCall(PetscObjectTypeCompare((PetscObject)ctx->coarse->ksp,KSPPREONLY,&preonly));
    PetscCall(KSPGetPC(ctx->coarse->ksp,&factor));
    PetscCall(PetscObjectTypeCompare((PetscObject)factor,PCLU,&lu));
    PetscCheck(preonly && lu,PetscObjectComm((PetscObject)pc),PETSC_ERR_SUP,"Explicit-cycle pilot requires fixed PREONLY/LU coarse action");
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BenchmarkCycleApply(PC pc, Vec rhs, Vec update)
{
  BenchmarkCyclePC *ctx;
  Mat J;
  PetscFunctionBegin;
  PetscCall(PCShellGetContext(pc,(void **)&ctx));
  PetscCall(PCGetOperators(pc,&J,NULL));
  if (bench_cycle::ResidualNeeded(ctx->kind) && !ctx->residual) PetscCall(VecDuplicate(rhs,&ctx->residual));
  if (ctx->kind != bench_cycle::Kind::Ras && !ctx->work) PetscCall(VecDuplicate(rhs,&ctx->work));
  struct Operations {
    BenchmarkCyclePC *ctx; Mat J;
    PetscErrorCode Pre(Vec x,Vec y) { return PCApply(ctx->inner,x,y); }
    PetscErrorCode Post(Vec x,Vec y) { return PCApply(ctx->inner,x,y); }
    PetscErrorCode FineImage(Vec x,Vec y) { return MatMult(J,x,y); }
    PetscErrorCode FormResidual(Vec rhs,Vec image) { return VecAYPX(image,-1.0,rhs); }
    PetscErrorCode AddInto(Vec target,Vec increment) { return VecAXPY(target,1.0,increment); }
    PetscErrorCode Coarse(Vec x,Vec y) {
      PetscFunctionBegin;
      PetscCheck(ctx->coarse,PetscObjectComm((PetscObject)ctx->inner),PETSC_ERR_PLIB,"Local-only cycle called a coarse operator");
      PetscCall(ClApplyCoarse(ctx->coarse,x,y,&ctx->count));
      PetscCall(VecScale(y,ctx->coarse->weight));
      PetscFunctionReturn(PETSC_SUCCESS);
    }
  } operations{ctx,J};
  PetscCall(bench_cycle::Apply(ctx->kind,operations,rhs,update,ctx->residual,ctx->work,ctx->count));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BenchmarkCycleDestroy(PC pc)
{
  BenchmarkCyclePC *ctx;
  PetscFunctionBegin;
  PetscCall(PCShellGetContext(pc,(void **)&ctx));
  PetscCall(VecDestroy(&ctx->residual));
  PetscCall(VecDestroy(&ctx->work));
  PetscCall(PCDestroy(&ctx->inner));
  PetscCall(PetscFree(ctx));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BenchmarkCycleAttach(KSP ksp, CenterlinePC *coarse, PetscInt kind, BenchmarkCyclePC **out)
{
  BenchmarkCyclePC *ctx;
  PC inner,shell;
  DM dm;
  PetscBool asmType,setPost;
  MPI_Comm comm=PetscObjectComm((PetscObject)ksp);
  PetscFunctionBegin;
  PetscCheck(kind>=0 && kind<=4,comm,PETSC_ERR_ARG_OUTOFRANGE,"Invalid explicit benchmark cycle");
  const auto cycle=static_cast<bench_cycle::Kind>(kind);
  PetscCheck(bench_cycle::LocalOnly(cycle) ? !coarse : coarse && coarse->E,comm,PETSC_ERR_ARG_INCOMP,"Cycle and coarse construction disagree");
  PetscCall(PetscOptionsHasName(NULL,NULL,"-bench_post_ilu_levels",&setPost));
  PetscCheck(!setPost,comm,PETSC_ERR_SUP,"Explicit-cycle pilot requires one shared local factor, no independent post parameters");
  if (coarse) PetscCheck(!coarse->inner && !coarse->post && !coarse->residual && !coarse->diagnostic && coarse->weight>0.0,comm,PETSC_ERR_SUP,"Explicit-cycle pilot requires fixed positive coarse weight and no residual/diagnostic correction");
  PetscCall(KSPGetPC(ksp,&inner));
  PetscCall(PetscObjectTypeCompare((PetscObject)inner,PCASM,&asmType));
  PetscCheck(asmType,comm,PETSC_ERR_SUP,"Explicit-cycle pilot supports the fixed ASM local solver only");
  PetscCall(KSPGetDM(ksp,&dm));
  if (dm) PetscCall(PCSetDM(inner,dm));
  PetscCall(PetscNew(&ctx));
  ctx->kind=cycle; ctx->coarse=coarse;
  PetscCall(PetscObjectReference((PetscObject)inner)); ctx->inner=inner;
  if (coarse) { PetscCall(PetscObjectReference((PetscObject)inner)); coarse->inner=inner; }
  PetscCall(PCCreate(comm,&shell));
  PetscCall(PCSetType(shell,PCSHELL));
  PetscCall(PCShellSetContext(shell,ctx));
  PetscCall(PCShellSetSetUp(shell,BenchmarkCycleSetUp));
  PetscCall(PCShellSetApply(shell,BenchmarkCycleApply));
  PetscCall(PCShellSetDestroy(shell,BenchmarkCycleDestroy));
  PetscCall(PCShellSetName(shell,"ns-exo-explicit-cycle-v1"));
  PetscCall(KSPSetPC(ksp,shell));
  PetscCall(PCDestroy(&shell));
  *out=ctx;
  PetscCall(PetscPrintf(comm,"BENCH cycle_config cycle=%s local_factor_policy=reuse coarse_present=%d eager_blocks=1 setup_requests_are_factor_counts=0\n",bench_cycle::Name(cycle),(int)(coarse!=NULL)));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BenchmarkCycleBegin(BenchmarkCyclePC *ctx)
{
  PetscFunctionBegin;
  ctx->begin=ctx->count;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BenchmarkCyclePrint(BenchmarkCyclePC *ctx,const char *scope,PetscInt solve,bench_cycle::Counts counts)
{
  MPI_Comm comm=PetscObjectComm((PetscObject)ctx->inner);
  PetscMPIInt rank,size,localBad,globalBad;
  unsigned long long local[9] = {counts.started,counts.completed,counts.pre,counts.post,counts.coarse,counts.residualMatMult,counts.restriction,counts.coarseSolve,counts.prolongation};
  unsigned long long low[9],high[9],sum[9];
  const char *names[9]={"started","apply","local_pre","local_post","coarse","fine_residual_matmult","restriction","coarse_solve","prolongation"};
  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(comm,&rank)); PetscCallMPI(MPI_Comm_size(comm,&size));
  localBad=bench_cycle::Valid(ctx->kind,counts) ? 0 : 1;
  PetscCallMPI(MPI_Allreduce(&localBad,&globalBad,1,MPI_INT,MPI_MAX,comm));
  PetscCallMPI(MPI_Allreduce(local,low,9,MPI_UNSIGNED_LONG_LONG,MPI_MIN,comm));
  PetscCallMPI(MPI_Allreduce(local,high,9,MPI_UNSIGNED_LONG_LONG,MPI_MAX,comm));
  PetscCallMPI(MPI_Allreduce(local,sum,9,MPI_UNSIGNED_LONG_LONG,MPI_SUM,comm));
  PetscCall(PetscSynchronizedPrintf(comm,"BENCH cycle_rank scope=%s solve=%" PetscInt_FMT " rank=%d ranks=%d cycle=%s started=%llu apply=%llu local_pre=%llu local_post=%llu coarse=%llu fine_residual_matmult=%llu restriction=%llu coarse_solve=%llu prolongation=%llu passed=%d\n",scope,solve,(int)rank,(int)size,bench_cycle::Name(ctx->kind),local[0],local[1],local[2],local[3],local[4],local[5],local[6],local[7],local[8],(int)!localBad));
  PetscCall(PetscSynchronizedFlush(comm,PETSC_STDOUT));
  PetscCall(PetscPrintf(comm,"BENCH cycle scope=%s solve=%" PetscInt_FMT " cycle=%s ranks=%d passed=%d local_factor_policy=reuse local_setup_requests=%" PetscInt_FMT " eager_block_requests=%" PetscInt_FMT " coarse_setup_requests_in_shell=%" PetscInt_FMT,scope,solve,bench_cycle::Name(ctx->kind),(int)size,(int)!globalBad,ctx->setupRequests,ctx->eagerBlockRequests,ctx->coarseSetupRequests));
  for (PetscInt i=0;i<9;++i) PetscCall(PetscPrintf(comm," %s_min=%llu %s_max=%llu %s_sum=%llu",names[i],low[i],names[i],high[i],names[i],sum[i]));
  PetscCall(PetscPrintf(comm,"\n"));
  PetscCheck(!globalBad,comm,PETSC_ERR_PLIB,"Actual explicit-cycle action counts violate the fixed work contract");
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BenchmarkCycleReport(BenchmarkCyclePC *ctx,PetscInt solve)
{
  PetscFunctionBegin;
  PetscCall(BenchmarkCyclePrint(ctx,"solve",solve,bench_cycle::Difference(ctx->count,ctx->begin)));
  PetscCall(BenchmarkCyclePrint(ctx,"lifetime",solve,ctx->count));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BenchmarkCycleReportASM(BenchmarkCyclePC *ctx)
{
  PetscFunctionBegin;
  PetscCall(BenchmarkReportASM(ctx->inner));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BenchmarkReportASM(PC pc)
{
  PetscBool shell, asmType, geometric;
  PetscInt n, local[3] = {0, 0, 0}, total[3];
  IS *outer, *inner;
  PetscMPIInt rank;
  MPI_Comm comm = PetscObjectComm((PetscObject)pc);
  unsigned long long hash = 14695981039346656037ULL, combined;
  const auto update = [&hash](PetscInt value) { hash = (hash ^ (unsigned long long)value) * 1099511628211ULL; };

  PetscFunctionBegin;
  PetscCall(PetscObjectTypeCompare((PetscObject)pc, PCSHELL, &shell));
  if (shell) {
    CenterlinePC *cl;
    PetscCall(PCShellGetContext(pc, (void **)&cl));
    pc = cl->inner;
  }
  PetscCall(PetscObjectTypeCompare((PetscObject)pc, PCASM, &asmType));
  if (!asmType) {
    /* Algebraic comparisons (PCHPDDM/GenEO, PCMG with a GDSW coarse space)
       have no PCASM local preconditioner to finger-print.  Report the skip
       instead of aborting the whole benchmark run. */
    const char *type;
    PetscCall(PCGetType(pc, &type));
    PetscCall(PetscPrintf(comm, "BENCH asm_report skipped pc_type=%s\n", type));
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  PetscCall(PCASMGetDMSubdomains(pc, &geometric));
  PetscCheck(geometric, comm, PETSC_ERR_ARG_WRONG, "benchmark requires DMPlex geometric subdomains");
  PetscCall(PCASMGetLocalSubdomains(pc, &n, &outer, &inner));
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  update(rank);
  update(n);
  local[0] = n;
  for (PetscInt i = 0; i < n; ++i) {
    const IS sets[2] = {outer[i], inner ? inner[i] : NULL};
    for (PetscInt j = 0; j < 2; ++j) {
      PetscInt size;
      const PetscInt *indices;
      if (!sets[j]) {
        update(-1);
        continue;
      }
      PetscCall(ISGetLocalSize(sets[j], &size));
      PetscCall(ISGetIndices(sets[j], &indices));
      update(size);
      for (PetscInt k = 0; k < size; ++k) update(indices[k]);
      PetscCall(ISRestoreIndices(sets[j], &indices));
      local[j + 1] += size;
    }
  }
  PetscCallMPI(MPI_Allreduce(local, total, 3, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPI_Allreduce(&hash, &combined, 1, MPI_UNSIGNED_LONG_LONG, MPI_BXOR, comm));
  PetscCall(PetscPrintf(comm, "BENCH asm subdomains=%" PetscInt_FMT " outer_dofs=%" PetscInt_FMT " inner_dofs=%" PetscInt_FMT " signature=%016llx\n", total[0], total[1], total[2], combined));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CenterlinePCDestroy(CenterlinePC **cl_out)
{
  CenterlinePC *cl;

  PetscFunctionBegin;
  if (!cl_out || !*cl_out) PetscFunctionReturn(PETSC_SUCCESS);
  cl = *cl_out;
  PetscCall(PCDestroy(&cl->post));
  PetscCall(PCDestroy(&cl->inner));
  PetscCall(KSPDestroy(&cl->ksp));
  PetscCall(MatDestroy(&cl->A));
  PetscCall(MatDestroy(&cl->Rt));
  PetscCall(MatDestroy(&cl->E));
  PetscCall(VecDestroy(&cl->ycl));
  PetscCall(VecDestroy(&cl->zcl));
  PetscCall(VecDestroy(&cl->ywork));
  PetscCall(VecDestroy(&cl->fineResidual));
  PetscCall(VecDestroy(&cl->fineImage));
  PetscCall(PetscFree2(cl->xyz, cl->r));
  PetscCall(PetscFree3(cl->seg, cl->term_pt, cl->term_inlet));
  PetscCall(PetscFree(cl->term_name));
  PetscCall(PetscFree2(cl->eu0, cl->eu1));
  PetscCall(PetscFree2(cl->inlet_u, cl->outlet_u));
  PetscCall(PetscFree(cl->outlet_node));
  PetscCall(PetscFree(cl->outlet_As));
  PetscCall(PetscFree(cl->outlet_Ro));
  PetscCall(PetscFree(cl->tangent));
  PetscCall(PetscFree(cl->bounds));
  PetscCall(PetscFree(cl->bin_off));
  PetscCall(PetscFree(cl->bin_seg));
  PetscCall(PetscFree(cl->searchEdges));
  PetscCall(PetscFree(cl));
  *cl_out = NULL;
  PetscFunctionReturn(PETSC_SUCCESS);
}
