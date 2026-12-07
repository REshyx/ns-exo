// Geometry-only external probe. coarsen-source.inc is extracted byte-for-byte
// from pinned v6 source; unsupported serial-first/complexity branches fail.
#include <petscdmplex.h>
#include <petscfe.h>
#include <petscsf.h>
#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <iomanip>
#include <set>
#include <sstream>
#include <string>
#include <vector>

static PetscErrorCode MeshCopyRoot(DM dm, MPI_Comm, DM *)
{
  SETERRQ(PetscObjectComm((PetscObject)dm), PETSC_ERR_SUP, "Probe forbids serial-first publication");
}
static PetscErrorCode CoarsenAutoBounds(DM dm, PetscReal, PetscReal, PetscReal *, PetscReal *, PetscBool *)
{
  SETERRQ(PetscObjectComm((PetscObject)dm), PETSC_ERR_SUP, "Probe requires explicit hsiz");
}
#include "coarsen-source.inc"

static PetscErrorCode Zero(PetscInt, PetscReal, const PetscReal[], PetscInt n, PetscScalar *u, void *)
{
  for (PetscInt i = 0; i < n; ++i) u[i] = 0;
  return PETSC_SUCCESS;
}

// Separate actual P1(velocity3, pressure1) vector measurement. This is not
// SetupDiscretization or a production PDE/BC test. Essential faces are an
// explicitly declared union, propagated to shared points before DS creation.
static PetscErrorCode MeasureP1(DM source, const std::vector<PetscInt> &ids, PetscInt *dofs)
{
  DM dm = NULL, cdm = NULL;
  Vec coordinates = NULL, global = NULL;
  PetscFE velocity = NULL, pressure = NULL;
  DMLabel faces = NULL, essential = NULL;
  PetscSF sf = NULL;
  PetscInt first, last, fStart, fEnd, one = 1, sfRoots;
  std::vector<PetscInt> local, roots;
  PetscFunctionBegin;
  PetscCall(DMClone(source, &dm));
  PetscCall(DMGetCoordinateDM(source, &cdm));
  PetscCall(DMSetCoordinateDM(dm, cdm));
  PetscCall(DMGetCoordinatesLocal(source, &coordinates));
  PetscCall(DMSetCoordinatesLocal(dm, coordinates));
  PetscCall(DMPlexGetChart(dm, &first, &last));
  PetscCheck(first == 0, PetscObjectComm((PetscObject)dm), PETSC_ERR_SUP, "Nonzero chart start unsupported");
  local.assign(last, 0); roots.assign(last, 0);
  PetscCall(DMGetLabel(source, "Face Sets", &faces));
  PetscCheck(faces, PetscObjectComm((PetscObject)dm), PETSC_ERR_ARG_WRONG, "Missing physical Face Sets");
  PetscCall(DMPlexGetHeightStratum(source, 1, &fStart, &fEnd));
  for (PetscInt f = fStart; f < fEnd; ++f) {
    PetscInt value, size, *closure = NULL;
    PetscCall(DMLabelGetValue(faces, f, &value));
    if (std::find(ids.begin(), ids.end(), value) == ids.end()) continue;
    PetscCall(DMPlexGetTransitiveClosure(source, f, PETSC_TRUE, &size, &closure));
    for (PetscInt i = 0; i < size; ++i) local[closure[2*i]] = 1;
    PetscCall(DMPlexRestoreTransitiveClosure(source, f, PETSC_TRUE, &size, &closure));
  }
  PetscCall(DMGetPointSF(dm, &sf));
  PetscCall(PetscSFGetGraph(sf, &sfRoots, NULL, NULL, NULL));
  if (sfRoots >= 0) {
    PetscCall(PetscSFReduceBegin(sf, MPIU_INT, local.data(), roots.data(), MPI_MAX));
    PetscCall(PetscSFReduceEnd(sf, MPIU_INT, local.data(), roots.data(), MPI_MAX));
  }
  for (PetscInt p = first; p < last; ++p) roots[p] = PetscMax(roots[p], local[p]);
  if (sfRoots >= 0) {
    PetscCall(PetscSFBcastBegin(sf, MPIU_INT, roots.data(), local.data(), MPI_REPLACE));
    PetscCall(PetscSFBcastEnd(sf, MPIU_INT, roots.data(), local.data(), MPI_REPLACE));
  }
  PetscCall(DMCreateLabel(dm, "probe-essential-union"));
  PetscCall(DMGetLabel(dm, "probe-essential-union", &essential));
  for (PetscInt p = first; p < last; ++p)
    if (local[p] || roots[p]) PetscCall(DMLabelSetValue(essential, p, 1));
  PetscCall(PetscFECreateLagrange(PETSC_COMM_SELF, 3, 3, PETSC_TRUE, 1, 4, &velocity));
  PetscCall(PetscFECreateLagrange(PETSC_COMM_SELF, 3, 1, PETSC_TRUE, 1, 4, &pressure));
  PetscCall(PetscFECopyQuadrature(velocity, pressure));
  PetscCall(DMSetField(dm, 0, NULL, (PetscObject)velocity));
  PetscCall(DMSetField(dm, 1, NULL, (PetscObject)pressure));
  PetscCall(DMCreateDS(dm));
  if (!ids.empty()) PetscCall(DMAddBoundary(dm, DM_BC_ESSENTIAL, "probe_velocity", essential,
      1, &one, 0, 0, NULL, (void (*)(void))Zero, NULL, NULL, NULL));
  PetscCall(DMCreateGlobalVector(dm, &global));
  PetscCall(VecGetSize(global, dofs));
  PetscCall(VecDestroy(&global));
  PetscCall(PetscFEDestroy(&velocity));
  PetscCall(PetscFEDestroy(&pressure));
  PetscCall(DMDestroy(&dm));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode Snapshot(DM dm, const char *phase, const std::string &output,
                               const std::vector<PetscInt> &essentialIds)
{
  MPI_Comm comm = PetscObjectComm((PetscObject)dm);
  PetscMPIInt rank, ranks;
  PetscInt pStart, pEnd, vStart, vEnd, cStart, cEnd, fStart, fEnd;
  PetscInt leaves, roots, ownedLocal = 0, ownedGlobal, dofs;
  PetscSF sf = NULL;
  const PetscInt *ilocal = NULL, *numbering = NULL;
  const PetscSFNode *iremote = NULL;
  IS vertexNumbers = NULL;
  DMLabel label = NULL;
  PetscSection section = NULL;
  Vec coordinates = NULL;
  const PetscScalar *xyz = NULL;
  std::vector<PetscInt> owners;
  std::ostringstream out;
  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCallMPI(MPI_Comm_size(comm, &ranks));
  PetscCall(DMPlexGetChart(dm, &pStart, &pEnd));
  PetscCheck(pStart == 0, comm, PETSC_ERR_SUP, "Nonzero chart start unsupported");
  PetscCall(DMPlexGetDepthStratum(dm, 0, &vStart, &vEnd));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  PetscCall(DMPlexGetHeightStratum(dm, 1, &fStart, &fEnd));
  PetscCall(DMGetPointSF(dm, &sf));
  PetscCall(PetscSFGetGraph(sf, &roots, &leaves, &ilocal, &iremote));
  owners.assign(pEnd, rank);
  for (PetscInt i = 0; i < PetscMax(leaves, 0); ++i) owners[ilocal ? ilocal[i] : i] = iremote[i].rank;
  for (PetscInt c = cStart; c < cEnd; ++c) ownedLocal += owners[c] == rank;
  PetscCallMPI(MPIU_Allreduce(&ownedLocal, &ownedGlobal, 1, MPIU_INT, MPI_SUM, comm));
  PetscCheck(ownedGlobal > 0 && ownedGlobal <= 20000 && cEnd-cStart <= 20000,
             comm, PETSC_ERR_SUP, "Small probe cell cap exceeded");
  PetscCheck(vEnd-vStart <= 20000, comm, PETSC_ERR_SUP, "Small probe vertex cap exceeded");
  PetscCall(MeasureP1(dm, essentialIds, &dofs));
  PetscCall(DMPlexGetVertexNumbering(dm, &vertexNumbers));
  PetscCall(ISGetIndices(vertexNumbers, &numbering));
  PetscCall(DMGetCoordinateSection(dm, &section));
  PetscCall(DMGetCoordinatesLocal(dm, &coordinates));
  PetscCall(VecGetArrayRead(coordinates, &xyz));
  out << std::setprecision(17) << "{\"schema_version\":1,\"kind\":\"ns_exo_parmmg_interface_rank_snapshot\","
      << "\"rank\":" << rank << ",\"ranks\":" << ranks << ",\"phase\":\"" << phase << "\","
      << "\"measured_p1_dofs\":" << dofs << ",\"essential_face_ids\":[";
  for (size_t i = 0; i < essentialIds.size(); ++i) out << (i ? "," : "") << essentialIds[i];
  out << "],\"vertices\":[";
  for (PetscInt v = vStart; v < vEnd; ++v) {
    PetscInt offset, ndof, gid = numbering[v-vStart];
    if (gid < 0) gid = -(gid+1);
    PetscCall(PetscSectionGetOffset(section, v, &offset));
    PetscCall(PetscSectionGetDof(section, v, &ndof));
    PetscCheck(ndof == 3, comm, PETSC_ERR_SUP, "Only 3D vertex coordinates supported");
    out << (v == vStart ? "" : ",") << "{\"id\":" << v << ",\"global_id\":" << gid << ",\"xyz\":[";
    for (PetscInt d = 0; d < 3; ++d) {
      const PetscReal value = PetscRealPart(xyz[offset+d]);
      PetscCheck(!PetscIsInfOrNanReal(value), comm, PETSC_ERR_ARG_WRONG, "Nonfinite input coordinate");
      out << (d ? "," : "") << value;
    }
    out << "]}";
  }
  out << "],\"cells\":[";
  auto writeVertices = [&](PetscInt point, PetscInt expected) -> PetscErrorCode {
    PetscInt size, *closure = NULL, count = 0;
    PetscFunctionBegin;
    PetscCall(DMPlexGetTransitiveClosure(dm, point, PETSC_TRUE, &size, &closure));
    out << "[";
    for (PetscInt i = 0; i < size; ++i) {
      const PetscInt v = closure[2*i];
      if (v >= vStart && v < vEnd) out << (count++ ? "," : "") << v;
    }
    out << "]";
    PetscCall(DMPlexRestoreTransitiveClosure(dm, point, PETSC_TRUE, &size, &closure));
    PetscCheck(count == expected, comm, PETSC_ERR_SUP, "Only TET4/TRI3 connectivity supported");
    PetscFunctionReturn(PETSC_SUCCESS);
  };
  for (PetscInt c = cStart; c < cEnd; ++c) {
    out << (c == cStart ? "" : ",") << "{\"owner\":" << owners[c]
        << ",\"owned\":" << (owners[c] == rank ? "true" : "false") << ",\"vertices\":";
    PetscCall(writeVertices(c, 4)); out << "}";
  }
  PetscCall(DMGetLabel(dm, "Face Sets", &label));
  PetscCheck(label, comm, PETSC_ERR_ARG_WRONG, "Missing physical Face Sets");
  out << "],\"face_labels\":[";
  PetscInt written = 0;
  for (PetscInt f = fStart; f < fEnd; ++f) {
    PetscInt value;
    PetscCall(DMLabelGetValue(label, f, &value));
    if (value < 0) continue;
    PetscCheck(value > 0, comm, PETSC_ERR_SUP, "Probe requires positive physical markers");
    out << (written++ ? "," : "") << "{\"value\":" << value << ",\"vertices\":";
    PetscCall(writeVertices(f, 3)); out << "}";
  }
  out << "],\"required_entity_flags\":null}\n";
  PetscCall(VecRestoreArrayRead(coordinates, &xyz));
  PetscCall(ISRestoreIndices(vertexNumbers, &numbering));
  std::string data = out.str();
  PetscCheck(data.size() <= 32*1024*1024, comm, PETSC_ERR_SUP, "Snapshot byte cap exceeded");
  char name[PETSC_MAX_PATH_LEN];
  PetscCall(PetscSNPrintf(name, sizeof(name), "%s/%s-rank-%06d.json", output.c_str(), phase, (int)rank));
  FILE *file = fopen(name, "wx");
  PetscCheck(file, comm, PETSC_ERR_FILE_OPEN, "Fresh output required: %s (errno=%d)", name, errno);
  const size_t n = fwrite(data.data(), 1, data.size(), file);
  const int closeResult = fclose(file);
  PetscCheck(n == data.size() && !closeResult, comm, PETSC_ERR_FILE_WRITE, "Incomplete snapshot write");
  PetscCall(PetscPrintf(comm, "PARMMG_INTERFACE_SNAPSHOT phase=%s owned_cells=%" PetscInt_FMT " actual_probe_p1_dofs=%" PetscInt_FMT "\n", phase, ownedGlobal, dofs));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode Run()
{
  DM dm = NULL, coarse = NULL, overlapped = NULL;
  char output[PETSC_MAX_PATH_LEN] = "", input[PETSC_MAX_PATH_LEN] = "";
  PetscReal hsiz = 0;
  PetscBool supplied = PETSC_FALSE, serialFirst = PETSC_FALSE;
  PetscInt count = 128, ids[128], iterations = 1;
  PetscMPIInt ranks;
  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_size(PETSC_COMM_WORLD, &ranks));
  PetscCheck(ranks == 1 || ranks == 2 || ranks == 4, PETSC_COMM_WORLD, PETSC_ERR_SUP, "Only P1/2/4");
  PetscCall(PetscOptionsGetString(NULL, NULL, "-probe_output", output, sizeof(output), &supplied));
  PetscCheck(supplied && output[0], PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONG, "Missing fresh -probe_output directory");
  PetscCall(PetscOptionsGetString(NULL, NULL, "-dm_plex_filename", input, sizeof(input), &supplied));
  PetscCheck(supplied && input[0], PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONG, "Explicit same input required");
  PetscCall(PetscOptionsGetReal(NULL, NULL, "-mesh_coarsen_hsiz", &hsiz, NULL));
  PetscCheck(!PetscIsInfOrNanReal(hsiz) && hsiz == (PetscReal)0.23, PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONG, "Reviewed small policy hsiz=0.23 required");
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-mesh_coarsen_serial_first", &serialFirst, NULL));
  PetscCheck(!serialFirst, PETSC_COMM_WORLD, PETSC_ERR_SUP, "Serial-first branch unsupported");
  PetscCall(PetscOptionsGetInt(NULL, NULL, "-dm_plex_metric_num_iterations", &iterations, NULL));
  PetscCheck(iterations >= 1 && iterations <= 3, PETSC_COMM_WORLD, PETSC_ERR_SUP, "Only 1..3 adaptation iterations");
  PetscCall(PetscOptionsGetIntArray(NULL, NULL, "-probe_essential_ids", ids, &count, &supplied));
  PetscCheck(supplied && count > 0 && count < 128, PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONG, "Explicit essential face-ID union required");
  std::vector<PetscInt> essentialIds(ids, ids+count);
  std::sort(essentialIds.begin(), essentialIds.end());
  PetscCheck(essentialIds.front() > 0 && std::adjacent_find(essentialIds.begin(), essentialIds.end()) == essentialIds.end(),
             PETSC_COMM_WORLD, PETSC_ERR_ARG_WRONG, "Invalid essential IDs");
  PetscCall(PetscOptionsSetValue(NULL, "-dm_distribute_overlap", "0"));
  PetscCall(DMCreate(PETSC_COMM_WORLD, &dm));
  PetscCall(DMSetType(dm, DMPLEX));
  PetscCall(DMSetFromOptions(dm));
  PetscCall(DMSetUp(dm));
  PetscCall(DMGetCoordinatesLocalSetUp(dm));
  PetscCall(Snapshot(dm, "before", output, essentialIds));
  PetscCall(CoarsenMeshParMMG(dm, 1, PETSC_FALSE));
  PetscCall(DMGetCoarseDM(dm, &coarse));
  PetscCheck(coarse, PETSC_COMM_WORLD, PETSC_ERR_PLIB, "No actual adapted coarse DM");
  PetscCall(Snapshot(coarse, "adapted", output, essentialIds));
  PetscCall(DMPlexDistributeOverlap(coarse, 1, NULL, &overlapped));
  PetscCall(Snapshot(overlapped ? overlapped : coarse, "overlap", output, essentialIds));
  PetscCall(DMDestroy(&overlapped));
  PetscCall(DMDestroy(&dm));
  PetscFunctionReturn(PETSC_SUCCESS);
}

int main(int argc, char **argv)
{
  PetscCall(PetscInitialize(&argc, &argv, NULL, NULL));
  PetscCall(Run());
  PetscCall(PetscFinalize());
  return 0;
}
