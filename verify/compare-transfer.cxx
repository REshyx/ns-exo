#include <petscmat.h>

static PetscErrorCode Compare(const char first[], const char second[])
{
  Mat         matrices[2];
  PetscViewer viewer;
  PetscInt    rows[2], columns[2];
  PetscReal   norm, difference;
  const char *files[] = {first, second};

  PetscFunctionBeginUser;
  for (PetscInt i = 0; i < 2; ++i) {
    PetscCall(PetscViewerBinaryOpen(PETSC_COMM_WORLD, files[i], FILE_MODE_READ, &viewer));
    PetscCall(MatCreate(PETSC_COMM_WORLD, &matrices[i]));
    PetscCall(MatSetType(matrices[i], MATAIJ));
    PetscCall(MatLoad(matrices[i], viewer));
    PetscCall(PetscViewerDestroy(&viewer));
    PetscCall(MatGetSize(matrices[i], &rows[i], &columns[i]));
  }
  PetscCheck(rows[0] == rows[1] && columns[0] == columns[1], PETSC_COMM_WORLD, PETSC_ERR_ARG_SIZ, "Transfer dimensions differ");
  PetscCall(MatNorm(matrices[0], NORM_FROBENIUS, &norm));
  PetscCall(MatAXPY(matrices[0], -1.0, matrices[1], DIFFERENT_NONZERO_PATTERN));
  PetscCall(MatNorm(matrices[0], NORM_FROBENIUS, &difference));
  PetscCheck(norm > 0.0 && !PetscIsInfOrNanReal(difference) && difference <= 1.e-13 * norm, PETSC_COMM_WORLD, PETSC_ERR_PLIB, "Transfer difference %g with reference norm %g", (double)difference, (double)norm);
  PetscCall(PetscPrintf(PETSC_COMM_WORLD, "PASS transfer %" PetscInt_FMT " x %" PetscInt_FMT " reference_norm=%.17g difference=%.17g relative=%.17g\n", rows[0], columns[0], (double)norm, (double)difference, (double)(difference / norm)));
  PetscCall(MatDestroy(&matrices[0]));
  PetscCall(MatDestroy(&matrices[1]));
  PetscFunctionReturn(PETSC_SUCCESS);
}

int main(int argc, char **argv)
{
  PetscFunctionBeginUser;
  PetscCall(PetscInitialize(&argc, &argv, NULL, NULL));
  PetscCheck(argc == 3, PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONG, "Supply two transfer matrix files");
  PetscCall(Compare(argv[1], argv[2]));
  PetscCall(PetscFinalize());
  return 0;
}
