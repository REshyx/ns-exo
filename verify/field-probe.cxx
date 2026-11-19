#include "bc_data.hxx"

static PetscErrorCode Probe(void)
{
  BcData         *bc;
  const PetscReal coordinates[12] = {0, 0, 0, 2, 0, 0, 100, 100, 100, 200, 200, 200};
  const PetscReal points[][3] = {{0, 0, 0}, {1, 0, 0}, {0.5, 0, 0}, {0.01, 0, 0}, {1, 1, 0}, {0, 0, 2}, {20, 30, 40}};
  PetscScalar     velocity[3], pressure;
  PetscBool       single = PETSC_FALSE;

  PetscFunctionBeginUser;
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-probe_single", &single, NULL));
  PetscCall(BcDataCreate(PETSC_COMM_WORLD, &bc));
  bc->dim = 3;
  bc->numNodes = single ? 1 : 4;
  bc->tol = 1.0e-8;
  PetscCall(PetscCalloc4(12, &bc->coords, 12, &bc->normal, 4, &bc->speed, 4, &bc->pressure));
  PetscCall(PetscArraycpy(bc->coords, coordinates, 12));
  for (PetscInt node = 0; node < 4; ++node) {
    bc->pressure[node] = 2.0 + 4.0 * node;
    for (PetscInt component = 0; component < 3; ++component) bc->normal[3 * node + component] = 1.0 + 3.0 * node + component;
  }
  PetscCall(BcDataBuildGrid(bc));
  for (PetscInt point = 0; point < (PetscInt)(sizeof(points) / sizeof(points[0])); ++point) {
    PetscCall(BcDataSampleVelocity(bc, points[point], 3, velocity));
    PetscCall(BcDataSamplePressure(bc, points[point], &pressure));
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "sample %" PetscInt_FMT " %.17g %.17g %.17g %.17g\n", point,
      (double)PetscRealPart(velocity[0]), (double)PetscRealPart(velocity[1]), (double)PetscRealPart(velocity[2]), (double)PetscRealPart(pressure)));
  }
#if defined(BC_PROBE_CANDIDATE)
  bc->useNodalSpeed = PETSC_TRUE;
  for (PetscInt node = 0; node < 4; ++node) bc->speed[node] = 2.0 + node;
  PetscCall(BcDataSampleVelocity(bc, points[1], 3, velocity));
  bc->useConstantPressure = PETSC_TRUE;
  bc->constantPressure = 12.5;
  PetscCall(BcDataSamplePressure(bc, points[1], &pressure));
  PetscCall(PetscPrintf(PETSC_COMM_WORLD, "profile %.17g %.17g %.17g %.17g\n",
    (double)PetscRealPart(velocity[0]), (double)PetscRealPart(velocity[1]), (double)PetscRealPart(velocity[2]), (double)PetscRealPart(pressure)));
#endif
  PetscCall(BcDataDestroy(&bc));
  PetscFunctionReturn(PETSC_SUCCESS);
}

int main(int argc, char **argv)
{
  PetscFunctionBeginUser;
  PetscCall(PetscInitialize(&argc, &argv, NULL, NULL));
  PetscCall(Probe());
  PetscCall(PetscFinalize());
  return 0;
}
