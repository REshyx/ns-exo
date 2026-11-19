#pragma once

#include <petsc.h>

PetscErrorCode CheckRetiredOptions(MPI_Comm, PetscBool);
PetscErrorCode ConfigureOptionsFile(MPI_Comm);
