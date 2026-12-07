/* Standalone harness for the mesh cache: read a mesh, dump it, rebuild it, and
 * verify that the rebuilt mesh is the same mesh.
 *
 *   cache_probe -in mesh.e -dir /tmp/cache            write + read + verify
 *   cache_probe -in mesh.e -dir /tmp/cache -write-only
 *   cache_probe -dir /tmp/cache -read-only
 *
 * Verification compares, against the normally distributed mesh:
 *   - global cell and vertex counts
 *   - the coordinate set of every local cell (cell order is preserved)
 *   - the Face Sets histogram (number of faces per set id)
 */
#include "mesh_cache.hxx"

#include <petscdmplex.h>
#include <petscsf.h>

#include <algorithm>
#include <cstring>
#include <vector>

namespace {

struct CoordTriple {
  double c[3];
};

inline bool TripleLess(const CoordTriple &a, const CoordTriple &b) { return std::memcmp(a.c, b.c, sizeof(a.c)) < 0; }
inline bool TripleSame(const CoordTriple &a, const CoordTriple &b) { return !TripleLess(a, b) && !TripleLess(b, a); }

/* Corner vertices of a cell, walking cone layers by hand (a cell of an
   interpolated DMPlex has faces as its cone). */
PetscErrorCode CellVertices(DM dm, PetscInt cell, std::vector<PetscInt> *verts)
{
  const PetscInt *c1 = NULL;
  PetscInt        n1 = 0;

  PetscFunctionBeginUser;
  verts->clear();
  PetscCall(DMPlexGetConeSize(dm, cell, &n1));
  PetscCall(DMPlexGetCone(dm, cell, &c1));
  for (PetscInt i = 0; i < n1; ++i) {
    const PetscInt *c2 = NULL;
    PetscInt        n2 = 0;

    PetscCall(DMPlexGetConeSize(dm, c1[i], &n2));
    PetscCall(DMPlexGetCone(dm, c1[i], &c2));
    if (!n2) {
      verts->push_back(c1[i]);
      continue;
    }
    for (PetscInt j = 0; j < n2; ++j) {
      const PetscInt *c3 = NULL;
      PetscInt        n3 = 0;

      PetscCall(DMPlexGetConeSize(dm, c2[j], &n3));
      PetscCall(DMPlexGetCone(dm, c2[j], &c3));
      if (!n3) {
        verts->push_back(c2[j]);
        continue;
      }
      for (PetscInt k = 0; k < n3; ++k) verts->push_back(c3[k]);
    }
  }
  std::sort(verts->begin(), verts->end());
  verts->erase(std::unique(verts->begin(), verts->end()), verts->end());
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode CellCoordKey(DM dm, PetscSection csec, Vec cv, PetscInt cell, std::vector<CoordTriple> *key)
{
  std::vector<PetscInt> verts;

  PetscFunctionBeginUser;
  PetscCall(CellVertices(dm, cell, &verts));
  key->clear();
  for (size_t i = 0; i < verts.size(); ++i) {
    PetscScalar *a = NULL;
    PetscInt     n = 0;
    CoordTriple  t;

    PetscCall(DMPlexVecGetClosure(dm, csec, cv, verts[i], &n, &a));
    PetscCheck(n == 3, PETSC_COMM_SELF, PETSC_ERR_PLIB, "vertex %" PetscInt_FMT " has %" PetscInt_FMT " coords", verts[i], n);
    for (PetscInt k = 0; k < 3; ++k) t.c[k] = (double)a[k];
    PetscCall(DMPlexVecRestoreClosure(dm, csec, cv, verts[i], &n, &a));
    key->push_back(t);
  }
  std::sort(key->begin(), key->end(), TripleLess);
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode LabelHistogram(DM dm, std::vector<std::pair<PetscInt, PetscInt>> *hist)
{
  DMLabel  label = NULL;
  PetscInt fS = 0, fE = 0;

  PetscFunctionBeginUser;
  hist->clear();
  PetscCall(DMGetLabel(dm, "Face Sets", &label));
  if (!label) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(DMPlexGetHeightStratum(dm, 1, &fS, &fE));
  for (PetscInt f = fS; f < fE; ++f) {
    PetscInt val = -1;

    PetscCall(DMLabelGetValue(label, f, &val));
    if (val < 0) continue;
    bool found = false;

    for (auto &p : *hist)
      if (p.first == val) {
        ++p.second;
        found = true;
        break;
      }
    if (!found) hist->push_back(std::make_pair(val, (PetscInt)1));
  }
  std::sort(hist->begin(), hist->end());
  PetscFunctionReturn(PETSC_SUCCESS);
}

} /* namespace */

int main(int argc, char **argv)
{
  DM             ref = NULL, dm = NULL, dist = NULL;
  PetscSF        sf = NULL;
  char           in[PETSC_MAX_PATH_LEN] = "", dir[PETSC_MAX_PATH_LEN] = "";
  PetscBool      writeOnly = PETSC_FALSE, readOnly = PETSC_FALSE;
  PetscMPIInt    rank, size;
  PetscLogDouble t0, t1, twrite = 0.0, tread = 0.0, tref = 0.0;

  PetscCall(PetscInitialize(&argc, &argv, NULL, NULL));
  MPI_Comm_rank(PETSC_COMM_WORLD, &rank);
  MPI_Comm_size(PETSC_COMM_WORLD, &size);
  PetscCall(PetscOptionsGetString(NULL, NULL, "-in", in, sizeof(in), NULL));
  PetscCall(PetscOptionsGetString(NULL, NULL, "-dir", dir, sizeof(dir), NULL));
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-write-only", &writeOnly, NULL));
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-read-only", &readOnly, NULL));
  PetscCheck(dir[0], PETSC_COMM_WORLD, PETSC_ERR_USER, "need -dir");

  if (!readOnly) {
    PetscCheck(in[0], PETSC_COMM_WORLD, PETSC_ERR_USER, "need -in for the write phase");
    PetscCall(PetscTime(&t0));
    PetscCall(DMPlexCreateFromFile(PETSC_COMM_WORLD, in, "probe", PETSC_TRUE, &ref));
    if (size > 1) {
      PetscCall(DMPlexDistribute(ref, 0, &sf, &dist));
      if (dist) {
        PetscCall(DMDestroy(&ref));
        ref  = dist;
        dist = NULL;
      }
      PetscCall(PetscSFDestroy(&sf));
    }
    PetscCall(PetscTime(&t1));
    tref = t1 - t0;
    PetscCall(PetscTime(&t0));
    PetscCall(MeshCacheWrite(ref, dir));
    PetscCall(PetscTime(&t1));
    twrite = t1 - t0;
  }

  PetscCall(PetscTime(&t0));
  PetscCall(MeshCacheRead(PETSC_COMM_WORLD, dir, &dm));
  PetscCall(PetscTime(&t1));
  tread = t1 - t0;

  if (!readOnly && !writeOnly) {
    PetscSection csecRef = NULL, csecNew = NULL;
    Vec          cvRef = NULL, cvNew = NULL;
    PetscInt     cS = 0, cE = 0, cStartNew = 0, cEndNew = 0, c;
    PetscInt     ncellRef = 0, ncellNew = 0, gcellRef = 0, gcellNew = 0, gvertRef = 0, gvertNew = 0;
    PetscInt     mismatch = 0, gmismatch = 0, hdiff = 0, ghdiff = 0;
    std::vector<CoordTriple>                    kref, knew;
    std::vector<std::pair<PetscInt, PetscInt>>  href, hnew;

    PetscCall(DMPlexGetHeightStratum(ref, 0, &cS, &cE));
    ncellRef = cE - cS;
    PetscCall(DMPlexGetDepthStratum(ref, 0, &c, &cE));
    PetscCall(DMPlexGetDepthStratumGlobalSize(ref, 0, &gvertRef));
    PetscCall(DMPlexGetHeightStratum(dm, 0, &cStartNew, &cEndNew));
    ncellNew = cEndNew - cStartNew;
    PetscCall(DMPlexGetDepthStratumGlobalSize(dm, 0, &gvertNew));
    PetscCallMPI(MPIU_Allreduce(&ncellRef, &gcellRef, 1, MPIU_INT, MPI_SUM, PETSC_COMM_WORLD));
    PetscCallMPI(MPIU_Allreduce(&ncellNew, &gcellNew, 1, MPIU_INT, MPI_SUM, PETSC_COMM_WORLD));

    PetscCall(DMGetCoordinateSection(ref, &csecRef));
    PetscCall(DMGetCoordinatesLocal(ref, &cvRef));
    PetscCall(DMGetCoordinateSection(dm, &csecNew));
    PetscCall(DMGetCoordinatesLocal(dm, &cvNew));
    /* Signed cell volumes catch a cell whose four vertices survived as a set but
       were reordered (an odd permutation flips the orientation and the Jacobian). */
    PetscReal volRef = 0.0, volNew = 0.0;
    PetscInt  negRef = 0, negNew = 0, gnegRef = 0, gnegNew = 0;
    for (c = 0; c < ncellRef && c < ncellNew; ++c) {
      PetscReal v[12], J[9], invJ[9], detJ = 0.0;

      PetscCall(DMPlexComputeCellGeometryAffineFEM(ref, cS + c, v, J, invJ, &detJ));
      volRef += detJ / 6.0;
      if (detJ <= 0.0) ++negRef;
      PetscCall(DMPlexComputeCellGeometryAffineFEM(dm, cStartNew + c, v, J, invJ, &detJ));
      volNew += detJ / 6.0;
      if (detJ <= 0.0) ++negNew;
    }
    PetscCallMPI(MPIU_Allreduce(&negRef, &gnegRef, 1, MPIU_INT, MPI_SUM, PETSC_COMM_WORLD));
    PetscCallMPI(MPIU_Allreduce(&negNew, &gnegNew, 1, MPIU_INT, MPI_SUM, PETSC_COMM_WORLD));
    for (c = 0; c < ncellRef && c < ncellNew; ++c) {
      bool same = false;

      PetscCall(CellCoordKey(ref, csecRef, cvRef, cS + c, &kref));
      PetscCall(CellCoordKey(dm, csecNew, cvNew, cStartNew + c, &knew));
      if (kref.size() == knew.size()) {
        same = true;
        for (size_t i = 0; i < kref.size(); ++i)
          if (!TripleSame(kref[i], knew[i])) {
            same = false;
            break;
          }
      }
      if (!same) ++mismatch;
    }
    PetscCallMPI(MPIU_Allreduce(&mismatch, &gmismatch, 1, MPIU_INT, MPI_SUM, PETSC_COMM_WORLD));
    PetscCall(LabelHistogram(ref, &href));
    PetscCall(LabelHistogram(dm, &hnew));
    hdiff = (href != hnew) ? 1 : 0;
    PetscCallMPI(MPIU_Allreduce(&hdiff, &ghdiff, 1, MPIU_INT, MPI_SUM, PETSC_COMM_WORLD));

    const PetscBool pass = (PetscBool)(gmismatch == 0 && ghdiff == 0 && gcellRef == gcellNew && gvertRef == gvertNew && gnegNew == 0);

    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "probe: ranks=%d ref(cells=%" PetscInt_FMT " verts=%" PetscInt_FMT ") new(cells=%" PetscInt_FMT " verts=%" PetscInt_FMT ")\n", (int)size, gcellRef, gvertRef, gcellNew, gvertNew));
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "probe: cell coordinate mismatches=%" PetscInt_FMT " ranks_with_label_difference=%" PetscInt_FMT "\n", gmismatch, ghdiff));
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "probe: non-positive cells ref=%" PetscInt_FMT " new=%" PetscInt_FMT " (local volume ref=%.9g new=%.9g)\n", gnegRef, gnegNew, (double)volRef, (double)volNew));
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "probe: timings ref_read=%.3fs cache_write=%.3fs cache_read=%.3fs\n", (double)tref, (double)twrite, (double)tread));
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "probe: %s\n", pass ? "PASS" : "FAIL"));
    if (!pass) PetscCall(PetscPrintf(PETSC_COMM_WORLD, "probe: FAILED\n"));
  } else {
    PetscInt cStartNew = 0, cEndNew = 0;

    PetscCall(DMPlexGetHeightStratum(dm, 0, &cStartNew, &cEndNew));
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "probe: cache_read=%.3fs local_cells=%" PetscInt_FMT "\n", (double)tread, cEndNew - cStartNew));
  }

  PetscCall(DMDestroy(&ref));
  PetscCall(DMDestroy(&dm));
  PetscCall(PetscFinalize());
  return 0;
}
