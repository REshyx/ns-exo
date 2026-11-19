#pragma once

#include <petscdmplex.h>

PetscErrorCode MeshCopyRoot(DM, MPI_Comm, DM *);
