#pragma once

#include <petscdm.h>

/* Verified path: non-nested TET4/P1 transfer, owned rows, local owned+halo
   geometry, and exact remote support repair. Regular nested transfer uses
   PETSc. Higher-order generic transfer is an explicit diagnostic only. */
PetscErrorCode MeshCreateInterpolation(DM coarse, DM fine, Mat *interpolation, Vec *scaling);
