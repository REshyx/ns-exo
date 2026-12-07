#pragma once

#include <petscdm.h>
#include <vector>

/* A P1 row support. Columns are vertex-major: vertex * sum(components)
   + field-component offset. An essential component has column -1. */
struct MeshP1Support {
  PetscReal weights[4];
  std::vector<PetscInt> columns;
  PetscReal displacement;
  PetscMPIInt sourceRank;
  PetscInt sourceCell;
};

/* Optional observation only. No storage or added branch work when null. */
struct MeshP1SearchDiagnostics {
  std::vector<PetscInt> queries;
  std::vector<unsigned char> moved, repaired;
};

/* Collective on coarse's communicator, including ranks with no query points.
   Search is a geometry-only COMM_SELF TET4 DM containing every local coarse
   cell, including halo cells, with the stated cell-index correspondence.
   Replace only moved local candidates for which another rank finds exact
   support. Unresolved candidates remain unchanged and are reported. */
PetscErrorCode MeshResolveRemoteSupports(DM coarse, DM search, PetscInt originalStart, PetscInt searchStart,
                                        const std::vector<PetscReal>& originalXYZ,
                                        const std::vector<PetscInt>& components, PetscReal tolerance,
                                        std::vector<MeshP1Support>& supports, MeshP1SearchDiagnostics *diagnostics = NULL);
