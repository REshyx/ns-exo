/* Actual PETSc cell-callback regression. The included application supplies the
   production precompute/lookup, not a test reimplementation of either.
   Build a second binary against the immutable 551559f source with LEGACY=1. */
#ifndef NS_EXO_PROBE_APP_SOURCE
#define NS_EXO_PROBE_APP_SOURCE "../src/fem/ns_exo_overlap_test.cxx"
#endif
#ifndef NS_EXO_PROBE_LEGACY
#define NS_EXO_PROBE_LEGACY 0
#endif
#define main NsExoApplicationMainNotCalledByMetricProbe
#include NS_EXO_PROBE_APP_SOURCE
#undef main

#include <array>
#include <limits>

struct MetricProbeContext {
  DM dm;
  PetscBool cube;
  PetscInt variant;
  PetscInt callbacks = 0, seen[6] = {0, 0, 0, 0, 0, 0};
  PetscReal maxError = 0.0;
};
static MetricProbeContext *metricProbe = NULL;

static void MetricProbePoint(PetscInt dim, PetscInt, PetscInt NfAux, const PetscInt[], const PetscInt[], const PetscScalar[], const PetscScalar[], const PetscScalar[], const PetscInt aOff[], const PetscInt[], const PetscScalar a[], const PetscScalar[], const PetscScalar[], PetscReal, const PetscReal x[], PetscInt numConstants, const PetscScalar constants[], PetscScalar f0[])
{
  PetscReal actual[9], expected[9] = {0.0};
  PetscInt id = 0;
#if NS_EXO_PROBE_LEGACY
  StabLookupMetric(dim, numConstants, constants, metricProbe->dm, actual);
#else
  StabLookupMetric(dim, NfAux, aOff, a, actual);
#endif
  if (!metricProbe->cube) {
    id = x[0] > 3.0 ? 1 : 0;
    const PetscReal reference[2][9] = {{2, 1, 1, 1, 2, 1, 1, 1, 2}, {.5, 1, .5, 1, 8, 2, .5, 2, 2}};
    for (PetscInt i = 0; i < 9; ++i) expected[i] = reference[(id + metricProbe->variant) % 2][i];
  } else {
    /* Independent barycentric formula for a Freudenthal simplex: gradients
       -e_p0, e_p0-e_p1, e_p1-e_p2, e_p2, with physical axis scaling. */
    const PetscReal scale[3] = {metricProbe->variant ? 2. : 1., metricProbe->variant ? .5 : 1., 1.};
    PetscInt order[3] = {0, 1, 2};
    const PetscReal reference[3] = {x[0] / scale[0], x[1] / scale[1], x[2] / scale[2]};
    std::sort(order, order + 3, [&](PetscInt i, PetscInt j) { return reference[i] > reference[j]; });
    const PetscInt permutations[6][3] = {{0, 1, 2}, {0, 2, 1}, {1, 0, 2}, {1, 2, 0}, {2, 0, 1}, {2, 1, 0}};
    for (PetscInt p = 0; p < 6; ++p) if (std::equal(order, order + 3, permutations[p])) id = p;
    for (PetscInt d = 0; d < 3; ++d) expected[3 * d + d] = 2. / (scale[d] * scale[d]);
    for (PetscInt k = 0; k < 2; ++k) {
      const PetscInt i = order[k], j = order[k + 1];
      expected[3 * i + j] = expected[3 * j + i] = -1. / (scale[i] * scale[j]);
    }
  }
  ++metricProbe->callbacks;
  ++metricProbe->seen[id];
  for (PetscInt i = 0; i < 9; ++i) metricProbe->maxError = PetscMax(metricProbe->maxError, PetscAbsReal(actual[i] - expected[i]));
  for (PetscInt d = 0; d < dim; ++d) f0[d] = 0.0;
}

static PetscReal MetricProbeDeterminant(const std::vector<PetscReal> &xyz, const PetscInt cell[])
{
  PetscReal a[3], b[3], c[3];
  for (PetscInt d = 0; d < 3; ++d) {
    a[d] = xyz[3 * cell[1] + d] - xyz[3 * cell[0] + d];
    b[d] = xyz[3 * cell[2] + d] - xyz[3 * cell[0] + d];
    c[d] = xyz[3 * cell[3] + d] - xyz[3 * cell[0] + d];
  }
  return a[0] * (b[1] * c[2] - b[2] * c[1]) - a[1] * (b[0] * c[2] - b[2] * c[0]) + a[2] * (b[0] * c[1] - b[1] * c[0]);
}

static PetscErrorCode MetricProbeMesh(MPI_Comm comm, PetscBool cube, PetscInt variant, PetscBool reverse, PetscInt overlap, PetscInt degree, DM *out)
{
  PetscMPIInt rank, ranks;
  std::vector<PetscReal> xyz;
  std::vector<PetscInt> cells;
  PetscInt count, vertices;
  DM dm, distributed = NULL;
  PetscFE primary;
  PetscDS ds;
  PetscScalar constants[3] = {.03, 1., .001};

  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCallMPI(MPI_Comm_size(comm, &ranks));
  if (cube) {
    const PetscReal scale[3] = {variant ? 2. : 1., variant ? .5 : 1., 1.};
    for (PetscInt v = 0; v < 8; ++v) for (PetscInt d = 0; d < 3; ++d) xyz.push_back(((v >> d) & 1) * scale[d]);
    const PetscInt permutations[6][3] = {{0, 1, 2}, {0, 2, 1}, {1, 0, 2}, {1, 2, 0}, {2, 0, 1}, {2, 1, 0}};
    for (PetscInt c = 0; c < 6; ++c) {
      const auto &order = permutations[reverse ? 5 - c : c];
      PetscInt tet[4] = {0, (1 << order[0]), (1 << order[0]) + (1 << order[1]), 7};
      if (MetricProbeDeterminant(xyz, tet) > 0) std::swap(tet[1], tet[2]);
      cells.insert(cells.end(), tet, tet + 4);
    }
  } else {
    for (PetscInt c = 0; c < 2; ++c) {
      const PetscInt shape = (c + variant) % 2;
      const PetscReal origin = 4. * c;
      const PetscReal points[12] = {origin, 0, 0, origin + (shape ? 2. : 1.), 0, 0, origin, shape ? .5 : 1., 0, origin, 0, 1};
      xyz.insert(xyz.end(), points, points + 12);
    }
    for (PetscInt c = 0; c < 2; ++c) {
      const PetscInt v = 4 * (reverse ? 1 - c : c);
      const PetscInt tet[4] = {v, v + 2, v + 1, v + 3};
      cells.insert(cells.end(), tet, tet + 4);
    }
  }
  count = rank ? 0 : (PetscInt)cells.size() / 4;
  vertices = rank ? 0 : (PetscInt)xyz.size() / 3;
  PetscCall(DMPlexCreateFromCellListPetsc(comm, 3, count, vertices, 4, PETSC_TRUE, cells.data(), 3, xyz.data(), &dm));
  if (ranks > 1) {
    PetscPartitioner part;
    PetscCall(DMPlexGetPartitioner(dm, &part));
    PetscCall(PetscPartitionerSetType(part, "simple"));
    PetscCall(DMPlexDistribute(dm, overlap, NULL, &distributed));
    if (distributed) {
      PetscCall(DMDestroy(&dm));
      dm = distributed;
    }
  }
  /* Known TET4 fixture family on all ranks, including genuinely empty ones. */
  PetscCall(PetscFECreateLagrange(PETSC_COMM_SELF, 3, 3, PETSC_TRUE, degree, 2, &primary));
  PetscCall(DMSetField(dm, 0, NULL, (PetscObject)primary));
  PetscCall(PetscFEDestroy(&primary));
  PetscCall(DMCreateDS(dm));
  PetscCall(DMGetDS(dm, &ds));
  PetscCall(PetscDSSetConstants(ds, 3, constants));
  PetscCall(PetscDSSetResidual(ds, 0, MetricProbePoint, NULL));
  *out = dm;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode MetricProbeAuxiliary(DM dm, PetscInt *owned, PetscInt *ghost, PetscInt *empty)
{
  PetscInt cStart, cEnd;
  PetscSF sf;
  PetscInt leaves;
  const PetscInt *local;

  PetscFunctionBegin;
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  *owned = cEnd - cStart; *ghost = 0; *empty = (PetscInt)(cEnd == cStart);
  PetscCall(DMGetPointSF(dm, &sf));
  PetscCall(PetscSFGetGraph(sf, NULL, &leaves, &local, NULL));
  for (PetscInt i = 0; i < leaves; ++i) {
    const PetscInt point = local ? local[i] : i;
    if (point >= cStart && point < cEnd) { --*owned; ++*ghost; }
  }
#if !NS_EXO_PROBE_LEGACY
  Vec aux;
  DM auxDM;
  PetscSF auxSF;
  PetscSection section;
  PetscInt start, end, auxStart, auxEnd, fields;
  PetscCall(DMGetAuxiliaryVec(dm, NULL, 0, 0, &aux));
  PetscCheck(aux, PetscObjectComm((PetscObject)dm), PETSC_ERR_PLIB, "No actual auxiliary metric Vec");
  PetscCall(VecGetDM(aux, &auxDM));
  PetscCall(DMGetNumFields(auxDM, &fields));
  PetscCheck(fields == 1, PetscObjectComm((PetscObject)dm), PETSC_ERR_PLIB, "Expected a single metric field");
  PetscCall(DMGetPointSF(auxDM, &auxSF));
  PetscCheck(auxSF == sf, PetscObjectComm((PetscObject)dm), PETSC_ERR_PLIB, "Auxiliary PointSF differs from its source DM");
  PetscCall(DMPlexGetChart(dm, &start, &end));
  PetscCall(DMPlexGetChart(auxDM, &auxStart, &auxEnd));
  PetscCheck(start == auxStart && end == auxEnd, PetscObjectComm((PetscObject)dm), PETSC_ERR_PLIB, "Auxiliary chart differs from its source DM");
  PetscCall(DMGetLocalSection(auxDM, &section));
  for (PetscInt point = start; point < end; ++point) {
    PetscInt dof;
    PetscCall(PetscSectionGetDof(section, point, &dof));
    PetscCheck(dof == (point >= cStart && point < cEnd ? 9 : 0), PetscObjectComm((PetscObject)dm), PETSC_ERR_PLIB, "P0 metric has incorrect cell/noncell DOFs");
  }
#endif
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode MetricProbeEvaluate(DM dm, PetscBool cube, PetscInt variant, const char phase[], PetscBool skipAux, PetscInt *failures)
{
  MetricProbeContext context;
  Vec x, residual, global;
  PetscReal error;
  PetscInt local[9], total[9], dofsBefore, dofsAfter;

  PetscFunctionBegin;
  context.dm = dm; context.cube = cube; context.variant = variant;
  PetscCall(DMCreateGlobalVector(dm, &global));
  PetscCall(VecGetSize(global, &dofsBefore));
  PetscCall(VecDestroy(&global));
  if (!skipAux) {
    PetscCall(StabPrecomputeMetrics(dm));
    PetscCall(StabPrecomputeMetrics(dm)); /* Same-DM idempotence, not a rebuild. */
    PetscCall(MetricProbeAuxiliary(dm, &local[0], &local[1], &local[2]));
  } else local[0] = local[1] = local[2] = 0;
  PetscCall(DMCreateGlobalVector(dm, &global));
  PetscCall(VecGetSize(global, &dofsAfter));
  PetscCall(VecDestroy(&global));
  PetscCheck(dofsBefore == dofsAfter, PetscObjectComm((PetscObject)dm), PETSC_ERR_PLIB, "Auxiliary setup changed primary free DOFs");
  PetscCall(DMCreateLocalVector(dm, &x));
  PetscCall(DMCreateLocalVector(dm, &residual));
  PetscCall(VecSet(x, 0.));
  PetscCall(VecSet(residual, 0.));
  metricProbe = &context;
  PetscCall(DMPlexSNESComputeResidualFEM(dm, x, residual, NULL));
  metricProbe = NULL;
  for (PetscInt i = 0; i < 6; ++i) local[3 + i] = context.seen[i];
  PetscCallMPI(MPI_Allreduce(local, total, 9, MPIU_INT, MPI_SUM, PetscObjectComm((PetscObject)dm)));
  PetscCallMPI(MPI_Allreduce(&context.maxError, &error, 1, MPIU_REAL, MPI_MAX, PetscObjectComm((PetscObject)dm)));
  PetscInt callbacks = 0;
  for (PetscInt i = 3; i < 9; ++i) callbacks += total[i];
  PetscMPIInt ranks;
  PetscCallMPI(MPI_Comm_size(PetscObjectComm((PetscObject)dm), &ranks));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "STAB_METRIC_PROBE phase=%s legacy=%d ranks=%d owned_cells=%" PetscInt_FMT " ghost_cells=%" PetscInt_FMT " empty_ranks=%" PetscInt_FMT " primary_dofs=%" PetscInt_FMT " callbacks=%" PetscInt_FMT " max_error=%.17g seen=%" PetscInt_FMT ",%" PetscInt_FMT ",%" PetscInt_FMT ",%" PetscInt_FMT ",%" PetscInt_FMT ",%" PetscInt_FMT "\n", phase, NS_EXO_PROBE_LEGACY, ranks, total[0], total[1], total[2], dofsAfter, callbacks, (double)error, total[3], total[4], total[5], total[6], total[7], total[8]));
  if (!callbacks || error > 1.e-12) ++*failures;
  for (PetscInt i = 0; i < (cube ? 6 : 2); ++i) if (!total[3 + i]) ++*failures;
  if (!skipAux) {
    PetscCheck(total[0] == (cube ? 6 : 2), PetscObjectComm((PetscObject)dm), PETSC_ERR_PLIB, "Physical owned cell count changed");
    if (ranks == 4 && !cube) PetscCheck(total[2] >= 2, PetscObjectComm((PetscObject)dm), PETSC_ERR_PLIB, "Two-cell/P4 fixture must include genuinely empty ranks");
    if (ranks > 1 && cube) PetscCheck(total[1] > 0, PetscObjectComm((PetscObject)dm), PETSC_ERR_PLIB, "Connected overlap fixture did not exercise ghost cells");
  }
  PetscCall(VecDestroy(&residual));
  PetscCall(VecDestroy(&x));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode MetricProbeRun(PetscInt *failures)
{
  DM first, second;
  PetscBool skipAux = PETSC_FALSE, badAux = PETSC_FALSE, replaceAux = PETSC_FALSE;
  PetscInt degree = 1;
  PetscMPIInt ranks;
  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_size(PETSC_COMM_WORLD, &ranks));
  PetscCheck(ranks == 1 || ranks == 2 || ranks == 4, PETSC_COMM_WORLD, PETSC_ERR_ARG_SIZ, "Bounded probe supports only P1/P2/P4");
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-metric_probe_skip_aux", &skipAux, NULL));
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-metric_probe_existing_aux", &badAux, NULL));
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-metric_probe_replace_aux", &replaceAux, NULL));
  PetscCall(PetscOptionsGetInt(NULL, NULL, "-metric_probe_degree", &degree, NULL));
  PetscCall(MetricProbeMesh(PETSC_COMM_WORLD, PETSC_FALSE, 0, PETSC_FALSE, 0, degree, &first));
  if (badAux || replaceAux) {
    Vec wrong;
    PetscErrorCode error;
    if (replaceAux) PetscCall(StabPrecomputeMetrics(first));
    PetscCall(DMCreateLocalVector(first, &wrong));
    PetscCall(DMSetAuxiliaryVec(first, NULL, 0, 0, wrong));
    PetscCall(VecDestroy(&wrong));
    error = StabPrecomputeMetrics(first); /* Must explicitly reject. */
    PetscCall(DMSetAuxiliaryVec(first, NULL, 0, 0, NULL));
    PetscCall(DMDestroy(&first));
    PetscCheck(error, PETSC_COMM_WORLD, PETSC_ERR_PLIB, "Invalid auxiliary field was accepted");
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "STAB_METRIC_PROBE api_rejection=%d case=%s\n", (int)error, badAux ? "existing-aux" : "replaced-aux"));
    PetscFunctionReturn(error);
  }
  if (degree != 1) {
    PetscErrorCode error = StabPrecomputeMetrics(first);
    PetscCall(DMDestroy(&first));
    PetscCheck(error, PETSC_COMM_WORLD, PETSC_ERR_PLIB, "Unsupported stabilized degree was accepted");
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "STAB_METRIC_PROBE api_rejection=%d case=unsupported-degree\n", (int)error));
    PetscFunctionReturn(error);
  }
  PetscCall(MetricProbeMesh(PETSC_COMM_WORLD, PETSC_FALSE, 1, PETSC_TRUE, 0, degree, &second));
  PetscCall(MetricProbeEvaluate(first, PETSC_FALSE, 0, "pair-forward", skipAux, failures));
  PetscCall(DMCopyDisc(first, second));
  {
    Vec inherited = NULL;
    PetscCall(DMGetAuxiliaryVec(second, NULL, 0, 0, &inherited));
    PetscCheck(!inherited, PETSC_COMM_WORLD, PETSC_ERR_PLIB, "DMCopyDisc unexpectedly copied a metric from another DM");
  }
  PetscCall(MetricProbeEvaluate(second, PETSC_FALSE, 1, "other-DM-reverse-copy-disc", skipAux, failures));
#if !NS_EXO_PROBE_LEGACY
  {
    Vec a, b;
    PetscCall(DMGetAuxiliaryVec(first, NULL, 0, 0, &a));
    PetscCall(DMGetAuxiliaryVec(second, NULL, 0, 0, &b));
    PetscCheck(a && b && a != b, PETSC_COMM_WORLD, PETSC_ERR_PLIB, "Different DMs reused one metric Vec");
  }
#endif
  PetscCall(DMDestroy(&second));
  PetscCall(MetricProbeMesh(PETSC_COMM_WORLD, PETSC_FALSE, 1, PETSC_FALSE, 0, degree, &second));
  PetscCall(CoarseCopyDiscNoBoundary(first, second));
  {
    Vec inherited = NULL;
    PetscCall(DMGetAuxiliaryVec(second, NULL, 0, 0, &inherited));
    PetscCheck(!inherited, PETSC_COMM_WORLD, PETSC_ERR_PLIB, "CoarseCopyDiscNoBoundary unexpectedly copied another metric");
  }
  PetscCall(MetricProbeEvaluate(second, PETSC_FALSE, 1, "other-DM-no-boundary-copy", skipAux, failures));
  PetscCall(DMDestroy(&second));
  PetscCall(MetricProbeEvaluate(first, PETSC_FALSE, 0, "first-DM-after-other-destroy", skipAux, failures));
  PetscCall(DMDestroy(&first));
  PetscCall(MetricProbeMesh(PETSC_COMM_WORLD, PETSC_TRUE, 0, PETSC_FALSE, 1, 1, &first));
  PetscCall(MetricProbeEvaluate(first, PETSC_TRUE, 0, "cube-overlap", skipAux, failures));
  PetscCall(DMDestroy(&first));
  PetscCall(MetricProbeMesh(PETSC_COMM_WORLD, PETSC_TRUE, 1, PETSC_TRUE, 1, 1, &first));
  PetscCall(MetricProbeEvaluate(first, PETSC_TRUE, 1, "stretched-cube-overlap-reverse", skipAux, failures));
  PetscCall(DMDestroy(&first));
  PetscFunctionReturn(PETSC_SUCCESS);
}

int main(int argc, char **argv)
{
  PetscInt failures = 0;
  PetscErrorCode error = PetscInitialize(&argc, &argv, NULL, NULL);
  if (error) return (int)error;
  error = MetricProbeRun(&failures);
  if (!error) PetscCall(PetscPrintf(PETSC_COMM_WORLD, "STAB_METRIC_PROBE passed=%d legacy=%d failures=%" PetscInt_FMT "\n", failures == 0, NS_EXO_PROBE_LEGACY, failures));
  else PetscCall(PetscPrintf(PETSC_COMM_WORLD, "STAB_METRIC_PROBE api_exit=%d legacy=%d\n", (int)error, NS_EXO_PROBE_LEGACY));
  PetscErrorCode finalized = PetscFinalize();
  return error ? (int)error : finalized ? (int)finalized : failures ? 2 : 0;
}
