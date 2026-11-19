#include "mesh_serial.hxx"

#include <vector>

/* Copy the root's local DAG into a new communicator without redistributing points.
   The destination has the complete mesh on rank zero and empty meshes elsewhere. */
PetscErrorCode MeshCopyRoot(DM source, MPI_Comm comm, DM *target)
{
  PetscMPIInt              rank;
  PetscInt                 metadata[3] = {0, 0, 0}, labelCount = 0;
  std::vector<PetscInt>     points, coneSizes, cones, orientations;
  std::vector<PetscScalar>  vertices(1, 0.0);

  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  if (!rank) {
    PetscCheck(source, PETSC_COMM_SELF, PETSC_ERR_ARG_NULL, "Root mesh is required");
    PetscCall(DMGetDimension(source, &metadata[0]));
    PetscCall(DMGetCoordinateDim(source, &metadata[1]));
    PetscCall(DMPlexGetDepth(source, &metadata[2]));
  }
  PetscCallMPI(MPI_Bcast(metadata, 3, MPIU_INT, 0, comm));
  points.resize(metadata[2] + 1, 0);
  if (!rank) {
    PetscSection       section;
    Vec                coordinates;
    const PetscScalar *values;
    PetscInt           first, last, vStart, vEnd, offset = 0;

    PetscCall(DMPlexGetChart(source, &first, &last));
    PetscCheck(!first, PETSC_COMM_SELF, PETSC_ERR_SUP, "Serial mesh points must start at zero");
    for (PetscInt depth = 0; depth <= metadata[2]; ++depth) {
      PetscInt start, end;

      PetscCall(DMPlexGetDepthStratum(source, depth, &start, &end));
      points[depth] = end - start;
    }
    coneSizes.resize(last);
    for (PetscInt p = 0; p < last; ++p) {
      PetscCall(DMPlexGetConeSize(source, p, &coneSizes[p]));
      offset += coneSizes[p];
    }
    cones.resize(offset);
    orientations.resize(offset);
    offset = 0;
    for (PetscInt p = 0; p < last; ++p) {
      const PetscInt *cone, *orientation;

      PetscCall(DMPlexGetCone(source, p, &cone));
      PetscCall(DMPlexGetConeOrientation(source, p, &orientation));
      PetscCall(PetscArraycpy(cones.data() + offset, cone, coneSizes[p]));
      PetscCall(PetscArraycpy(orientations.data() + offset, orientation, coneSizes[p]));
      offset += coneSizes[p];
    }
    PetscCall(DMPlexGetDepthStratum(source, 0, &vStart, &vEnd));
    vertices.resize(PetscMax((PetscInt)1, metadata[1] * (vEnd - vStart)));
    PetscCall(DMGetCoordinateSection(source, &section));
    PetscCall(DMGetCoordinatesLocal(source, &coordinates));
    PetscCall(VecGetArrayRead(coordinates, &values));
    for (PetscInt v = vStart; v < vEnd; ++v) {
      PetscInt dof, pointOffset;

      PetscCall(PetscSectionGetDof(section, v, &dof));
      PetscCall(PetscSectionGetOffset(section, v, &pointOffset));
      PetscCheck(dof == metadata[1], PETSC_COMM_SELF, PETSC_ERR_SUP, "Serial MMG requires vertex coordinates");
      PetscCall(PetscArraycpy(vertices.data() + metadata[1] * (v - vStart), values + pointOffset, dof));
    }
    PetscCall(VecRestoreArrayRead(coordinates, &values));
    PetscCall(DMGetNumLabels(source, &labelCount));
  }
  PetscCall(DMPlexCreate(comm, target));
  PetscCall(DMSetDimension(*target, metadata[0]));
  PetscCall(DMSetCoordinateDim(*target, metadata[1]));
  PetscCall(DMPlexCreateFromDAG(*target, metadata[2], points.data(), coneSizes.data(), cones.data(), orientations.data(), vertices.data()));
  PetscCallMPI(MPI_Bcast(&labelCount, 1, MPIU_INT, 0, comm));
  for (PetscInt l = 0; l < labelCount; ++l) {
    const char        *sourceName = NULL;
    std::vector<char>  name;
    DMLabel            sourceLabel = NULL, targetLabel;
    PetscMPIInt        length = 0;
    PetscInt           defaultValue = -1;

    if (!rank) {
      size_t size;

      PetscCall(DMGetLabelName(source, l, &sourceName));
      PetscCall(PetscStrlen(sourceName, &size));
      PetscCall(PetscMPIIntCast(size + 1, &length));
      PetscCall(DMGetLabel(source, sourceName, &sourceLabel));
      PetscCall(DMLabelGetDefaultValue(sourceLabel, &defaultValue));
    }
    PetscCallMPI(MPI_Bcast(&length, 1, MPI_INT, 0, comm));
    name.resize(length);
    if (!rank) PetscCall(PetscArraycpy(name.data(), sourceName, length));
    PetscCallMPI(MPI_Bcast(name.data(), length, MPI_CHAR, 0, comm));
    PetscCall(DMCreateLabel(*target, name.data()));
    PetscCall(DMGetLabel(*target, name.data(), &targetLabel));
    PetscCallMPI(MPI_Bcast(&defaultValue, 1, MPIU_INT, 0, comm));
    PetscCall(DMLabelSetDefaultValue(targetLabel, defaultValue));
    if (!rank) {
      IS              strata;
      const PetscInt *stratumValues;
      PetscInt        count;

      PetscCall(DMLabelGetValueIS(sourceLabel, &strata));
      PetscCall(ISGetLocalSize(strata, &count));
      PetscCall(ISGetIndices(strata, &stratumValues));
      for (PetscInt s = 0; s < count; ++s) {
        IS              stratum;
        const PetscInt *indices;
        PetscInt        numPoints;

        PetscCall(DMLabelGetStratumIS(sourceLabel, stratumValues[s], &stratum));
        PetscCall(ISGetLocalSize(stratum, &numPoints));
        PetscCall(ISGetIndices(stratum, &indices));
        for (PetscInt p = 0; p < numPoints; ++p) PetscCall(DMLabelSetValue(targetLabel, indices[p], stratumValues[s]));
        PetscCall(ISRestoreIndices(stratum, &indices));
        PetscCall(ISDestroy(&stratum));
      }
      PetscCall(ISRestoreIndices(strata, &stratumValues));
      PetscCall(ISDestroy(&strata));
    }
  }
  PetscCall(DMPlexDistributeSetDefault(*target, PETSC_FALSE));
  PetscFunctionReturn(PETSC_SUCCESS);
}
