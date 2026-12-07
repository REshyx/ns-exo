#pragma once

#include <petscksp.h>
#include <petscis.h>

#include <algorithm>
#include <array>
#include <memory>
#include <sstream>
#include <string>
#include <vector>

/* Public-API-only, synchronous pattern-change notification. PC/KSP owners
   must outlive Prepare -> Commit -> Destroy. No PC is referenced or owned
   here, and nothing is composed onto a Mat. A/P references exist only during
   the actual NULL -> held operators roundtrip. */
namespace fine_pattern_pc {

struct Policy {
  PetscBool allow_project_shell = PETSC_FALSE;
};

struct Summary {
  PetscInt pcs_seen = 0, unique_pcs = 0, operators_unset = 0, unassociated = 0;
  PetscInt matched = 0, invalidated = 0, asm_domains_verified = 0;
  PetscBool singleis_reapplied = PETSC_FALSE; // setter completed, not getter evidence
};

using Layout = std::array<PetscInt, 10>;

static PetscErrorCode GetLayout(Mat matrix, Layout *layout)
{
  PetscFunctionBegin;
  PetscCall(MatGetSize(matrix, &(*layout)[0], &(*layout)[1]));
  PetscCall(MatGetLocalSize(matrix, &(*layout)[2], &(*layout)[3]));
  PetscCall(MatGetOwnershipRange(matrix, &(*layout)[4], &(*layout)[5]));
  PetscCall(MatGetOwnershipRangeColumn(matrix, &(*layout)[6], &(*layout)[7]));
  PetscCall(MatGetBlockSizes(matrix, &(*layout)[8], &(*layout)[9]));
  PetscFunctionReturn(PETSC_SUCCESS);
}

struct Binding {
  PC pc = nullptr;                 // borrowed
  Mat a = nullptr, p = nullptr;    // borrowed; PC owns them until Commit
  PetscInt state = 0;              // 0 unset, 1 unrelated, 2 factor, 3 ASM, 4 audited shell
  std::string type;
  IS outer = nullptr, inner = nullptr; // independent, short-lived content snapshots
  KSP subKsp = nullptr; PC subPc = nullptr; // borrowed, when already materialized
  ~Binding() { (void)ISDestroy(&outer); (void)ISDestroy(&inner); }
};

struct Plan {
  Mat changed = nullptr; // borrowed through synchronous Ensure
  Layout layout = {};
  Policy policy;
  Summary summary;
  std::vector<std::unique_ptr<Binding>> bindings;
  PetscBool committed = PETSC_FALSE;
};

static PetscErrorCode Destroy(Plan **plan)
{
  PetscFunctionBegin;
  if (plan) { delete *plan; *plan = nullptr; }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode CollectiveSupported(MPI_Comm comm, PetscInt bad, const char *message)
{
  PetscInt any;
  PetscFunctionBegin;
  PetscCallMPI(MPI_Allreduce(&bad, &any, 1, MPIU_INT, MPI_MAX, comm));
  PetscCheck(!any, comm, PETSC_ERR_SUP, "RC_PATTERN_PC_UNSUPPORTED: %s", message);
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* A factor that already exists is inspected through its public getter. Private
   databases and explicit factor-in-place options are outside this experiment. */
static PetscErrorCode CheckFactorOptions(PC pc, PetscInt *bad)
{
  PetscOptions options = nullptr;
  char *all = nullptr;
  PetscFunctionBegin;
  PetscCall(PetscObjectGetOptions((PetscObject)pc, &options));
  if (options) *bad = 1;
  PetscCall(PetscOptionsGetAll(options, &all));
  std::istringstream tokens(all ? all : "");
  std::string token;
  while (tokens >> token) if (!token.empty() && token[0] == '-' && token.find("pc_factor_in_place") != std::string::npos) *bad = 1;
  PetscCall(PetscFree(all));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode CheckFactor(PC pc, PetscInt *bad)
{
  PetscBool ilu, lu, reuse, inplace;
  PetscFunctionBegin;
  PetscCall(PetscObjectTypeCompare((PetscObject)pc, PCILU, &ilu));
  PetscCall(PetscObjectTypeCompare((PetscObject)pc, PCLU, &lu));
  if (!ilu && !lu) { *bad = 1; PetscFunctionReturn(PETSC_SUCCESS); }
  PetscCall(PCGetReusePreconditioner(pc, &reuse));
  PetscCall(PCFactorGetUseInPlace(pc, &inplace));
  if (reuse || inplace) *bad = 1;
  PetscCall(CheckFactorOptions(pc, bad));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode CheckASM(Binding *binding, PetscBool snapshot, PetscInt *bad)
{
  PetscInt n = 0, nKsp = 0;
  IS *outer = nullptr, *inner = nullptr;
  KSP *subKsp = nullptr;
  PCASMType type;
  PetscFunctionBegin;
  PetscCall(PCASMGetType(binding->pc, &type));
  PetscCall(PCASMGetLocalSubdomains(binding->pc, &n, &outer, &inner));
  if (type != PC_ASM_RESTRICT || n != 1 || !outer || !inner || !outer[0] || !inner[0]) { *bad = 1; PetscFunctionReturn(PETSC_SUCCESS); }
  PetscMPIInt outerSize, innerSize;
  PetscCallMPI(MPI_Comm_size(PetscObjectComm((PetscObject)outer[0]), &outerSize));
  PetscCallMPI(MPI_Comm_size(PetscObjectComm((PetscObject)inner[0]), &innerSize));
  if (outerSize != 1 || innerSize != 1) { *bad = 1; PetscFunctionReturn(PETSC_SUCCESS); }
  if (snapshot) {
    PetscCall(ISDuplicate(outer[0], &binding->outer)); PetscCall(ISCopy(outer[0], binding->outer));
    PetscCall(ISDuplicate(inner[0], &binding->inner)); PetscCall(ISCopy(inner[0], binding->inner));
  } else {
    PetscBool equalOuter, equalInner;
    PetscCall(ISEqual(binding->outer, outer[0], &equalOuter));
    PetscCall(ISEqual(binding->inner, inner[0], &equalInner));
    if (!equalOuter || !equalInner) *bad = 1;
  }
  PetscCall(CheckFactorOptions(binding->pc, bad));
  // This pinned getter is noncollective with first_local=NULL. Its exact ORDER
  // error means subsolvers have not been created; no other error is swallowed.
  PetscCall(PetscPushErrorHandler(PetscReturnErrorHandler, nullptr));
  PetscErrorCode ierr = PCASMGetSubKSP(binding->pc, &nKsp, nullptr, &subKsp);
  PetscCall(PetscPopErrorHandler());
  if (ierr == PETSC_ERR_ORDER) {
    *bad = 1; // deliberately strict: associated ASM must already be set up
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  PetscCall(ierr);
  if (nKsp != 1 || !subKsp || !subKsp[0]) { *bad = 1; PetscFunctionReturn(PETSC_SUCCESS); }
  PC factor;
  PetscBool preonly;
  PetscCall(PetscObjectTypeCompare((PetscObject)subKsp[0], KSPPREONLY, &preonly));
  PetscCall(KSPGetPC(subKsp[0], &factor));
  if (!preonly) *bad = 1;
  PetscCall(CheckFactor(factor, bad));
  if (snapshot) { binding->subKsp = subKsp[0]; binding->subPc = factor; }
  else if (binding->subKsp != subKsp[0] || binding->subPc != factor) *bad = 1;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode Prepare(const std::vector<PC> &pcs, Mat changed, const Policy &policy, Plan **output)
{
  const MPI_Comm comm = PetscObjectComm((PetscObject)changed);
  std::unique_ptr<Plan> plan(new Plan);
  PetscInt bad = 0, count, minimum, maximum, uniqueASM = 0;

  PetscFunctionBegin;
  PetscCheck(output && !*output, comm, PETSC_ERR_ARG_WRONGSTATE, "Pattern PC output must be empty");
  PetscCall(CollectiveSupported(comm, pcs.size() > 16, "bounded registry permits at most 16 known PCs"));
  plan->changed = changed; plan->policy = policy;
  PetscCall(GetLayout(changed, &plan->layout));
  plan->summary.pcs_seen = (PetscInt)pcs.size();
  for (PC pc : pcs) {
    if (!pc) continue;
    if (std::any_of(plan->bindings.begin(), plan->bindings.end(), [pc](const std::unique_ptr<Binding> &b) { return b->pc == pc; })) continue;
    std::unique_ptr<Binding> binding(new Binding);
    binding->pc = pc;
    int comparison;
    PetscCallMPI(MPI_Comm_compare(comm, PetscObjectComm((PetscObject)pc), &comparison));
    if (comparison != MPI_IDENT && comparison != MPI_CONGRUENT) { bad = 1; plan->bindings.push_back(std::move(binding)); continue; }
    PetscBool factor, ilu, lu, shell, as;
    const char *type;
    PetscCall(PCGetType(pc, &type)); binding->type = type ? type : "";
    PetscCall(PetscObjectTypeCompare((PetscObject)pc, PCILU, &ilu));
    PetscCall(PetscObjectTypeCompare((PetscObject)pc, PCLU, &lu));
    PetscCall(PetscObjectTypeCompare((PetscObject)pc, PCSHELL, &shell));
    PetscCall(PetscObjectTypeCompare((PetscObject)pc, PCASM, &as));
    if (as) ++uniqueASM; // Deduplicated registry: count even unset/unassociated ASM owners.
    factor = ilu || lu;
    // Unknown types can hide dependencies in their context even when their
    // formal A/P is unset or unrelated. Whitelist the entire known registry.
    if (!factor && !as && !(shell && policy.allow_project_shell)) {
      bad = 1; plan->bindings.push_back(std::move(binding)); continue;
    }
    PetscBool hasA, hasP;
    PetscCall(PCGetOperatorsSet(pc, &hasA, &hasP));
    if (!hasA && !hasP) ++plan->summary.operators_unset;
    else if (!hasA || !hasP) bad = 1; // never use GetOperators to manufacture the missing side
    else {
      PetscCall(PCGetOperators(pc, &binding->a, &binding->p));
      if (binding->a != changed && binding->p != changed) { binding->state = 1; ++plan->summary.unassociated; }
      else {
        PetscBool reuse;
        Layout a, p;
        PetscCall(PCGetReusePreconditioner(pc, &reuse));
        PetscCall(GetLayout(binding->a, &a)); PetscCall(GetLayout(binding->p, &p));
        if (reuse || a != plan->layout || p != plan->layout) bad = 1;
        if (factor) { binding->state = 2; PetscCall(CheckFactor(pc, &bad)); }
        else if (shell && policy.allow_project_shell) binding->state = 4;
        else if (as) {
          binding->state = 3;
          PetscCall(CheckASM(binding.get(), PETSC_TRUE, &bad));
          ++plan->summary.asm_domains_verified;
        } else bad = 1;
        if (binding->state >= 2) ++plan->summary.matched;
      }
    }
    plan->bindings.push_back(std::move(binding));
  }
  PetscCall(CollectiveSupported(comm, uniqueASM > 1, "RC_PATTERN_PC_MULTIPLE_ASM_UNSUPPORTED"));
  count = (PetscInt)plan->bindings.size();
  PetscCallMPI(MPI_Allreduce(&count, &minimum, 1, MPIU_INT, MPI_MIN, comm));
  PetscCallMPI(MPI_Allreduce(&count, &maximum, 1, MPIU_INT, MPI_MAX, comm));
  PetscCall(CollectiveSupported(comm, bad || minimum != maximum, "PC registry, operators, reuse flag, type or fixed one-domain restrict ASM contract"));
  std::vector<PetscInt> states(count), low(count), high(count);
  for (PetscInt i = 0; i < count; ++i) states[i] = plan->bindings[i]->state;
  PetscCallMPI(MPI_Allreduce(states.data(), low.data(), count, MPIU_INT, MPI_MIN, comm));
  PetscCallMPI(MPI_Allreduce(states.data(), high.data(), count, MPIU_INT, MPI_MAX, comm));
  PetscCall(CollectiveSupported(comm, low != high, "rank-wise PC registry/association states differ"));
  plan->summary.unique_pcs = count;
  *output = plan.release();
  PetscFunctionReturn(PETSC_SUCCESS);
}

struct HeldOperators {
  Mat a = nullptr, p = nullptr;
  ~HeldOperators() { (void)MatDestroy(&a); (void)MatDestroy(&p); }
};

static PetscErrorCode Commit(Plan *plan, Summary *summary)
{
  const MPI_Comm comm = PetscObjectComm((PetscObject)plan->changed);
  Layout current;
  PetscInt bad = 0;

  PetscFunctionBegin;
  PetscCheck(!plan->committed, comm, PETSC_ERR_ARG_WRONGSTATE, "Pattern PC plan already committed");
  PetscCall(GetLayout(plan->changed, &current));
  bad = current != plan->layout;
  // Complete all rechecks before the first setter, not halfway through the registry.
  for (const auto &binding : plan->bindings) {
    PetscBool hasA, hasP;
    PetscCall(PCGetOperatorsSet(binding->pc, &hasA, &hasP));
    const char *registryType;
    PetscCall(PCGetType(binding->pc, &registryType));
    if (!registryType || binding->type != registryType) bad = 1;
    if (!binding->state) { if (hasA || hasP) bad = 1; continue; }
    if (!hasA || !hasP) { bad = 1; continue; }
    Mat a, p;
    PetscCall(PCGetOperators(binding->pc, &a, &p));
    if (a != binding->a || p != binding->p) bad = 1;
    if (binding->state >= 2) {
      PetscBool reuse;
      const char *type;
      PetscCall(PCGetReusePreconditioner(binding->pc, &reuse));
      PetscCall(PCGetType(binding->pc, &type));
      if (reuse || !type || binding->type != type) bad = 1;
      if (binding->state == 2) PetscCall(CheckFactor(binding->pc, &bad));
      if (binding->state == 3) PetscCall(CheckASM(binding.get(), PETSC_FALSE, &bad));
    }
  }
  PetscCall(CollectiveSupported(comm, bad, "PC association/configuration or target layout changed after preflight"));
  for (const auto &binding : plan->bindings) {
    if (binding->state < 2) continue;
    HeldOperators held;
    held.a = binding->a; held.p = binding->p;
    PetscCall(PetscObjectReference((PetscObject)held.a));
    PetscCall(PetscObjectReference((PetscObject)held.p));
    PetscCall(PCSetOperators(binding->pc, nullptr, nullptr));
    PetscCall(PCSetOperators(binding->pc, held.a, held.p));
    PetscBool hasA, hasP, reuse;
    Mat restoredA, restoredP;
    const char *restoredType;
    PetscCall(PCGetOperatorsSet(binding->pc, &hasA, &hasP));
    PetscCheck(hasA && hasP, comm, PETSC_ERR_PLIB, "Pattern notification lost operators");
    PetscCall(PCGetOperators(binding->pc, &restoredA, &restoredP));
    PetscCall(PCGetType(binding->pc, &restoredType));
    PetscCall(PCGetReusePreconditioner(binding->pc, &reuse));
    bad = restoredA != held.a || restoredP != held.p || reuse || !restoredType || binding->type != restoredType;
    PetscCall(CollectiveSupported(comm, bad, "NULL roundtrip did not preserve operators/type/reuse=false"));
    ++plan->summary.invalidated;
    if (binding->state == 3) {
      bad = 0;
      PetscCall(CheckASM(binding.get(), PETSC_FALSE, &bad));
      PetscCall(CollectiveSupported(comm, bad, "NULL roundtrip changed fixed ASM domains"));
      // This records the approved setter, never pretends MatGetOption can read it.
      PetscCall(MatSetOption(plan->changed, MAT_SUBMAT_SINGLEIS, PETSC_TRUE));
      plan->summary.singleis_reapplied = PETSC_TRUE;
    }
  }
  plan->committed = PETSC_TRUE;
  if (summary) *summary = plan->summary;
  PetscFunctionReturn(PETSC_SUCCESS);
}

} // namespace fine_pattern_pc
