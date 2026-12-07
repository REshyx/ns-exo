/* Mesh cache: dump a distributed DMPlex per rank and rebuild it later without
 * paying the rank-0 Exodus read plus DMPlexDistribute again.
 *
 * The format is one binary file per rank (little endian, host PetscInt/PetscReal):
 *
 *   header: PetscInt[6] = {dim, ncell, nvert, nface, nranks, nowned}
 *   cells : PetscInt[ncell*4]   4 global vertex ids per cell
 *   gid   : PetscInt[nvert]     global vertex id for every local vertex
 *   coords: PetscReal[nvert*3]  coordinates, in local vertex order
 *   tri   : PetscInt[nface*3]   global vertex ids of every labelled face
 *   fval  : PetscInt[nface]     its "Face Sets" value
 *
 * `nowned` is the number of vertices this rank *owns*.  Rebuilding needs it:
 * DMPlexCreateFromCellListParallelPetsc hands each rank the contiguous global
 * vertex range [sum(nowned of lower ranks), +nowned), so the cached numbering has
 * to be blocked by rank, which is what DMPlexGetVertexNumbering gives us.
 */
#pragma once

#include <petscdm.h>

/* Write the distributed mesh `dm` into `dir`, one file per rank.
   Collective on the communicator of `dm`. */
PETSC_EXTERN PetscErrorCode MeshCacheWrite(DM dm, const char *dir);

/* Rebuild a distributed DMPlex from the files written by MeshCacheWrite.
   Collective on `comm`. */
PETSC_EXTERN PetscErrorCode MeshCacheRead(MPI_Comm comm, const char *dir, DM *dm);
