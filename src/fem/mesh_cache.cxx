#include "mesh_cache.hxx"

#include <petscdmplex.h>
#include <petscsf.h>

#include <algorithm>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <numeric>
#include <sys/stat.h>
#include <vector>

/* ------------------------------------------------------------------ helpers */

namespace {

struct VertexKey {
  double c[3];
};

struct TripleKey {
  VertexKey v[3];
};

inline bool VertexLess(const VertexKey &a, const VertexKey &b)
{
  return std::memcmp(a.c, b.c, sizeof(a.c)) < 0;
}

inline void CanonicalTriple(TripleKey *t)
{
  std::sort(t->v, t->v + 3, VertexLess);
}

inline int TripleCompare(const TripleKey &a, const TripleKey &b)
{
  for (int i = 0; i < 3; ++i) {
    const int cmp = std::memcmp(a.v[i].c, b.v[i].c, sizeof(a.v[i].c));

    if (cmp) return cmp < 0 ? -1 : 1;
  }
  return 0;
}

/* Vertices of a face, walking the cone layers by hand (a face of an interpolated
 * DMPlex has edges as its cone).  The order is irrelevant here because callers
 * canonicalise the triple. */
PetscErrorCode CollectVertices(DM dm, PetscInt p, PetscInt nwant, PetscInt verts[])
{
  const PetscInt *c1 = NULL;
  PetscInt        n1 = 0, i, j, k, nv = 0;

  PetscFunctionBeginUser;
  PetscCall(DMPlexGetConeSize(dm, p, &n1));
  PetscCall(DMPlexGetCone(dm, p, &c1));
  for (i = 0; i < n1 && nv < nwant; ++i) {
    const PetscInt *c2 = NULL;
    PetscInt        n2 = 0;

    PetscCall(DMPlexGetConeSize(dm, c1[i], &n2));
    PetscCall(DMPlexGetCone(dm, c1[i], &c2));
    if (!n2) { /* c1[i] is itself a vertex */
      PetscInt t, dup = 0;
      for (t = 0; t < nv; ++t)
        if (verts[t] == c1[i]) dup = 1;
      if (!dup) verts[nv++] = c1[i];
      continue;
    }
    for (j = 0; j < n2 && nv < nwant; ++j) {
      const PetscInt *c3 = NULL;
      PetscInt        n3 = 0;

      PetscCall(DMPlexGetConeSize(dm, c2[j], &n3));
      PetscCall(DMPlexGetCone(dm, c2[j], &c3));
      if (!n3) { /* c2[j] is itself a vertex */
        PetscInt t, dup = 0;
        for (t = 0; t < nv; ++t)
          if (verts[t] == c2[j]) dup = 1;
        if (!dup) verts[nv++] = c2[j];
        continue;
      }
      for (k = 0; k < n3 && nv < nwant; ++k) {
        PetscInt t, dup = 0;
        for (t = 0; t < nv; ++t)
          if (verts[t] == c3[k]) dup = 1;
        if (!dup) verts[nv++] = c3[k];
      }
    }
  }
  PetscCheck(nv == nwant, PETSC_COMM_SELF, PETSC_ERR_PLIB, "point %" PetscInt_FMT " yielded %" PetscInt_FMT " vertices, wanted %" PetscInt_FMT, p, nv, nwant);
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* A cell's vertices in the order the finite element assembly sees them: the first
 * `nwant` vertices of the transitive closure, which is the order
 * DMPlexComputeCellGeometryFEM uses to build the Jacobian.  Storing any other
 * order flips an odd permutation and inverts the cell. */
PetscErrorCode CellVerticesInAssemblyOrder(DM dm, PetscInt cell, PetscInt nwant, PetscInt verts[])
{
  PetscInt vS, vE, np = 0, *points = NULL, i, nv = 0;

  PetscFunctionBeginUser;
  PetscCall(DMPlexGetDepthStratum(dm, 0, &vS, &vE));
  PetscCall(DMPlexGetTransitiveClosure(dm, cell, PETSC_TRUE, &np, &points));
  for (i = 0; i < np && nv < nwant; ++i) {
    const PetscInt v = points[2 * i];

    if (v < vS || v >= vE) continue;
    verts[nv++] = v;
  }
  PetscCall(DMPlexRestoreTransitiveClosure(dm, cell, PETSC_TRUE, &np, &points));
  PetscCheck(nv == nwant, PETSC_COMM_SELF, PETSC_ERR_PLIB, "cell %" PetscInt_FMT " yielded %" PetscInt_FMT " vertices, wanted %" PetscInt_FMT, cell, nv, nwant);
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Positive orientation of a tet, from the coordinates in vertex order. */
inline PetscReal TetSignedVolume(const PetscReal x[4][3])
{
  const PetscReal e1[3] = {x[1][0] - x[0][0], x[1][1] - x[0][1], x[1][2] - x[0][2]};
  const PetscReal e2[3] = {x[2][0] - x[0][0], x[2][1] - x[0][1], x[2][2] - x[0][2]};
  const PetscReal e3[3] = {x[3][0] - x[0][0], x[3][1] - x[0][1], x[3][2] - x[0][2]};

  return (e1[0] * (e2[1] * e3[2] - e2[2] * e3[1]) - e1[1] * (e2[0] * e3[2] - e2[2] * e3[0]) + e1[2] * (e2[0] * e3[1] - e2[1] * e3[0])) / 6.0;
}

PetscErrorCode ReadRankFile(MPI_Comm comm, const char *dir, PetscInt rank, PetscInt hdr[6], PetscInt **cells, PetscInt **gid, PetscReal **coords, PetscInt **tri, PetscInt **fval)
{
  char  path[PETSC_MAX_PATH_LEN];
  FILE *f;
  PetscInt dim, ncell, nvert, nface;

  PetscFunctionBeginUser;
  PetscCall(PetscSNPrintf(path, sizeof(path), "%s/rank_%05d.bin", dir, (int)rank));
  f = fopen(path, "rb");
  PetscCheck(f, comm, PETSC_ERR_FILE_OPEN, "no mesh cache file %s", path);
  PetscCheck(fread(hdr, sizeof(PetscInt), 6, f) == 6, comm, PETSC_ERR_FILE_READ, "short header in %s", path);
  dim   = hdr[0];
  ncell = hdr[1];
  nvert = hdr[2];
  nface = hdr[3];
  PetscCheck(dim == 3, comm, PETSC_ERR_SUP, "%s has dim %" PetscInt_FMT ", the cache only handles 3D", path, dim);
  PetscCall(PetscMalloc1(ncell * 4 + 1, cells));
  PetscCall(PetscMalloc1(nvert + 1, gid));
  PetscCall(PetscMalloc1(nvert * 3 + 1, coords));
  PetscCall(PetscMalloc1(nface * 3 + 1, tri));
  PetscCall(PetscMalloc1(nface + 1, fval));
  PetscCheck(fread(*cells, sizeof(PetscInt), (size_t)ncell * 4, f) == (size_t)ncell * 4, comm, PETSC_ERR_FILE_READ, "short cells in %s", path);
  PetscCheck(fread(*gid, sizeof(PetscInt), (size_t)nvert, f) == (size_t)nvert, comm, PETSC_ERR_FILE_READ, "short gid in %s", path);
  PetscCheck(fread(*coords, sizeof(PetscReal), (size_t)nvert * 3, f) == (size_t)nvert * 3, comm, PETSC_ERR_FILE_READ, "short coords in %s", path);
  if (nface) {
    PetscCheck(fread(*tri, sizeof(PetscInt), (size_t)nface * 3, f) == (size_t)nface * 3, comm, PETSC_ERR_FILE_READ, "short tri in %s", path);
    PetscCheck(fread(*fval, sizeof(PetscInt), (size_t)nface, f) == (size_t)nface, comm, PETSC_ERR_FILE_READ, "short fval in %s", path);
  }
  fclose(f);
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Rebuild the "Face Sets" label.  The cache stores each labelled face as its
 * three global vertex ids, but after DMPlexCreateFromCellListParallelPetsc the
 * local point numbers are new, so the faces are matched on their exact
 * coordinate bits: the cache holds the same coordinates we just fed in, so a
 * canonical (sorted) triple of the three vertices' coordinates is a bit-exact
 * key.  Only boundary faces (a single supporting cell) are candidates. */
PetscErrorCode AttachFaceSetsLabel(MPI_Comm comm, DM dm, PetscInt nface, const PetscInt *tri, const PetscInt *fval, PetscInt nvert, const PetscInt *gid, const PetscReal *coords)
{
  PetscMPIInt rank;
  DMLabel     label = NULL;
  PetscInt   *order = NULL, *sgid = NULL, i, j, k, fS, fE, f, matched = 0, seen = 0;
  PetscInt    gl = 0, gm = 0, gs = 0;
  PetscSection csec = NULL;
  Vec          cv = NULL;

  PetscFunctionBeginUser;
  MPI_Comm_rank(comm, &rank);
  PetscCall(DMLabelCreate(comm, "Face Sets", &label));
  if (nface) {
    /* global vertex id -> local slot */
    PetscCall(PetscMalloc2(nvert + 1, &order, nvert + 1, &sgid));
    std::iota(order, order + nvert, 0);
    std::sort(order, order + nvert, [&](PetscInt a, PetscInt b) { return gid[a] < gid[b]; });
    for (i = 0; i < nvert; ++i) sgid[i] = gid[order[i]];

    std::vector<TripleKey> keys((size_t)nface);
    for (i = 0; i < nface; ++i) {
      for (j = 0; j < 3; ++j) {
        const PetscInt *pos = std::lower_bound(sgid, sgid + nvert, tri[i * 3 + j]);

        PetscCheck(pos != sgid + nvert && *pos == tri[i * 3 + j], comm, PETSC_ERR_PLIB, "labelled face uses vertex %" PetscInt_FMT " that this rank does not hold", tri[i * 3 + j]);
        for (k = 0; k < 3; ++k) keys[(size_t)i].v[j].c[k] = (double)coords[order[pos - sgid] * 3 + k];
      }
      CanonicalTriple(&keys[(size_t)i]);
    }
    std::vector<PetscInt> sorted((size_t)nface);
    std::iota(sorted.begin(), sorted.end(), 0);
    std::sort(sorted.begin(), sorted.end(), [&](PetscInt a, PetscInt b) { return TripleCompare(keys[(size_t)a], keys[(size_t)b]) < 0; });

    PetscCall(DMGetCoordinateSection(dm, &csec));
    PetscCall(DMGetCoordinatesLocal(dm, &cv));
    PetscCheck(csec && cv, comm, PETSC_ERR_ARG_WRONGSTATE, "rebuilt mesh has no coordinates");
    PetscCall(DMPlexGetHeightStratum(dm, 1, &fS, &fE));
    for (f = fS; f < fE; ++f) {
      PetscInt  supp = 0, v[3] = {0, 0, 0};
      TripleKey key;
      PetscInt  lo = 0, hi = nface - 1, found = -1;

      PetscCall(DMPlexGetSupportSize(dm, f, &supp));
      if (supp != 1) continue; /* interior face: never labelled */
      ++seen;
      PetscCall(CollectVertices(dm, f, 3, v));
      for (j = 0; j < 3; ++j) {
        PetscScalar *a = NULL;
        PetscInt     n = 0;

        PetscCall(DMPlexVecGetClosure(dm, csec, cv, v[j], &n, &a));
        PetscCheck(n == 3, comm, PETSC_ERR_PLIB, "vertex %" PetscInt_FMT " has %" PetscInt_FMT " coordinates", v[j], n);
        for (k = 0; k < 3; ++k) key.v[j].c[k] = (double)a[k];
        PetscCall(DMPlexVecRestoreClosure(dm, csec, cv, v[j], &n, &a));
      }
      CanonicalTriple(&key);
      while (lo <= hi) {
        const PetscInt mid = lo + (hi - lo) / 2;
        const int      cmp = TripleCompare(key, keys[(size_t)sorted[(size_t)mid]]);

        if (!cmp) { found = sorted[(size_t)mid]; break; }
        if (cmp < 0) hi = mid - 1;
        else lo = mid + 1;
      }
      if (found >= 0) {
        PetscCall(DMLabelSetValue(label, f, fval[found]));
        ++matched;
      }
    }
    PetscCall(PetscFree2(order, sgid));
  }
  PetscCall(DMAddLabel(dm, label));
  PetscCallMPI(MPIU_Allreduce(&seen, &gs, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&matched, &gm, 1, MPIU_INT, MPI_SUM, comm));
  PetscCallMPI(MPIU_Allreduce(&nface, &gl, 1, MPIU_INT, MPI_SUM, comm));
  PetscCall(PetscPrintf(comm, "mesh cache: Face Sets matched %" PetscInt_FMT " of %" PetscInt_FMT " cached face entries; %" PetscInt_FMT " boundary faces were scanned (both counts sum over ranks, so shared faces appear once per rank)\n", gm, gl, gs));
  PetscFunctionReturn(PETSC_SUCCESS);
}

} /* namespace */

/* ------------------------------------------------------------------- writer */

PetscErrorCode MeshCacheWrite(DM dm, const char *dir)
{
  MPI_Comm        comm = PetscObjectComm((PetscObject)dm);
  PetscMPIInt     rank, size;
  PetscInt        dim, depth = 0, cS, cE, vS, vE, fS, fE, i, j, ncell, nvert, nface = 0, nowned = 0;
  PetscInt       *cells = NULL, *vglob = NULL, *ftri = NULL, *fval = NULL;
  PetscReal      *coords = NULL;
  DMLabel         label = NULL;
  IS              vnum = NULL;
  const PetscInt *vn = NULL;
  char            path[PETSC_MAX_PATH_LEN];

  PetscFunctionBeginUser;
  MPI_Comm_rank(comm, &rank);
  MPI_Comm_size(comm, &size);
  PetscCall(DMGetDimension(dm, &dim));
  PetscCheck(dim == 3, comm, PETSC_ERR_SUP, "mesh cache only supports 3D meshes, got dim %" PetscInt_FMT, dim);
  PetscCall(DMPlexGetDepth(dm, &depth));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cS, &cE));
  PetscCall(DMPlexGetDepthStratum(dm, 0, &vS, &vE));
  PetscCall(DMPlexGetHeightStratum(dm, 1, &fS, &fE));
  ncell = cE - cS;
  nvert = vE - vS;

  /* DMPlexGetVertexNumbering gives a numbering blocked by rank: owned vertices
   * are 0..N-1 and contiguous per rank, ghosts are -(owner + 1).  Recovering the
   * owner value yields an id that is identical on every rank holding the vertex,
   * and counting the non-negative entries gives the ownership counts that
   * DMPlexCreateFromCellListParallelPetsc needs on the way back in. */
  PetscCall(DMPlexGetVertexNumbering(dm, &vnum));
  PetscCall(ISGetIndices(vnum, &vn));
  PetscCall(PetscMalloc1(nvert + 1, &vglob));
  for (i = 0; i < nvert; ++i) {
    PetscInt g = vn[i];

    if (g < 0) g = -(g + 1);
    else ++nowned;
    vglob[i] = g;
  }
  PetscCall(ISRestoreIndices(vnum, &vn));

  PetscCall(PetscPrintf(comm, "mesh cache: rank %d writes cells=%" PetscInt_FMT " verts=%" PetscInt_FMT " owned=%" PetscInt_FMT "\n", (int)rank, ncell, nvert, nowned));

  PetscCall(PetscMalloc1(nvert * 3 + 1, &coords));
  {
    PetscSection csec = NULL;
    Vec          c    = NULL;

    PetscCall(DMGetCoordinateSection(dm, &csec));
    PetscCall(DMGetCoordinatesLocal(dm, &c));
    PetscCheck(c && csec, comm, PETSC_ERR_ARG_WRONGSTATE, "no coordinates to cache");
    for (i = 0; i < nvert; ++i) {
      PetscScalar *a = NULL;
      PetscInt     n = 0;

      PetscCall(DMPlexVecGetClosure(dm, csec, c, vS + i, &n, &a));
      PetscCheck(n == 3, comm, PETSC_ERR_PLIB, "vertex %" PetscInt_FMT " has %" PetscInt_FMT " coordinates", vS + i, n);
      for (j = 0; j < 3; ++j) coords[i * 3 + j] = (PetscReal)a[j];
      PetscCall(DMPlexVecRestoreClosure(dm, csec, c, vS + i, &n, &a));
    }
  }

  /* The cell list is written in the vertex order the assembly uses, with the sign
   * PETSc's reference tetrahedron expects: a cell whose Jacobian comes back
   * negative silently flips the sign of its element matrix.  The reader verifies
   * the sign again after the rebuild, so a mismatch stops the run instead of
   * producing wrong physics. */
  PetscCall(PetscMalloc1(ncell * 4 + 1, &cells));
  {
    PetscInt flipped = 0, gflipped = 0, gcell = ncell;

    for (i = 0; i < ncell; ++i) {
      PetscInt  v[4] = {0, 0, 0, 0}, k;
      PetscReal x[4][3];

      PetscCall(CellVerticesInAssemblyOrder(dm, cS + i, 4, v));
      for (j = 0; j < 4; ++j)
        for (k = 0; k < 3; ++k) x[j][k] = coords[(v[j] - vS) * 3 + k];
      if (TetSignedVolume(x) > 0.0) {
        const PetscInt t = v[2];

        v[2] = v[3];
        v[3] = t;
        ++flipped;
      }
      for (j = 0; j < 4; ++j) cells[i * 4 + j] = vglob[v[j] - vS];
    }
    PetscCallMPI(MPIU_Allreduce(MPI_IN_PLACE, &flipped, 1, MPIU_INT, MPI_SUM, comm));
    PetscCallMPI(MPIU_Allreduce(MPI_IN_PLACE, &gcell, 1, MPIU_INT, MPI_SUM, comm));
    PetscCall(PetscPrintf(comm, "mesh cache: %" PetscInt_FMT " of %" PetscInt_FMT " cells needed an orientation fix before writing\n", flipped, gcell));
  }
  PetscCall(DMGetLabel(dm, "Face Sets", &label));
  if (label) {
    PetscCall(PetscMalloc2((fE - fS) * 3 + 1, &ftri, (fE - fS) + 1, &fval));
    for (i = fS; i < fE; ++i) {
      PetscInt val = -1, v[3] = {0, 0, 0};

      PetscCall(DMLabelGetValue(label, i, &val));
      if (val < 0) continue;
      PetscCall(CollectVertices(dm, i, 3, v));
      for (j = 0; j < 3; ++j) ftri[nface * 3 + j] = vglob[v[j] - vS];
      fval[nface++] = val;
    }
  }

  PetscCall(PetscSNPrintf(path, sizeof(path), "%s/rank_%05d.bin", dir, (int)rank));
  {
    FILE    *f = NULL;
    PetscInt hdr[6];

    if (rank == 0) {
      /* The cache directory is created by the writer so that a fresh path just works. */
      if (mkdir(dir, 0775) != 0 && errno != EEXIST) PetscCheck(PETSC_FALSE, comm, PETSC_ERR_FILE_OPEN, "cannot create %s", dir);
    }
    PetscCallMPI(MPI_Barrier(comm));
    f = fopen(path, "wb");
    PetscCheck(f, comm, PETSC_ERR_FILE_OPEN, "cannot write %s", path);
    hdr[0] = dim;
    hdr[1] = ncell;
    hdr[2] = nvert;
    hdr[3] = nface;
    hdr[4] = (PetscInt)size;
    hdr[5] = nowned;
    fwrite(hdr, sizeof(PetscInt), 6, f);
    fwrite(cells, sizeof(PetscInt), (size_t)ncell * 4, f);
    fwrite(vglob, sizeof(PetscInt), (size_t)nvert, f);
    fwrite(coords, sizeof(PetscReal), (size_t)nvert * 3, f);
    if (nface) {
      fwrite(ftri, sizeof(PetscInt), (size_t)nface * 3, f);
      fwrite(fval, sizeof(PetscInt), (size_t)nface, f);
    }
    fclose(f);
  }
  PetscCall(PetscFree(cells));
  PetscCall(PetscFree(vglob));
  PetscCall(PetscFree(coords));
  PetscCall(PetscFree2(ftri, fval));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* ------------------------------------------------------------------- reader */

PetscErrorCode MeshCacheRead(MPI_Comm comm, const char *dir, DM *dm)
{
  PetscMPIInt rank, size;
  PetscInt    hdr[6], dim, ncell, nvert, nface, nowned, i, j, k, N = 0, nOwn = 0;
  PetscInt    cachedRanks;
  PetscInt   *cells = NULL, *gid = NULL, *tri = NULL, *fval = NULL, *cnt = NULL, *offs = NULL;
  PetscInt    cS, cE;
  PetscReal  *coords = NULL, *coordsOwn = NULL;
  PetscSF     sf = NULL;

  PetscFunctionBeginUser;
  MPI_Comm_rank(comm, &rank);
  MPI_Comm_size(comm, &size);
  {
    PetscBool flg = PETSC_FALSE;

    cachedRanks = (PetscInt)size;
    PetscCall(PetscOptionsGetInt(NULL, NULL, "-mesh_cache_read_ranks", &cachedRanks, &flg));
    PetscCheck(cachedRanks >= 1 && cachedRanks <= (PetscInt)size, comm, PETSC_ERR_ARG_OUTOFRANGE,
               "-mesh_cache_read_ranks %" PetscInt_FMT " must be in [1,%d]", cachedRanks, (int)size);
    if ((PetscInt)rank < cachedRanks) {
      PetscCall(ReadRankFile(comm, dir, (PetscInt)rank, hdr, &cells, &gid, &coords, &tri, &fval));
      PetscCheck(hdr[4] == cachedRanks, comm, PETSC_ERR_ARG_WRONG,
                 "cache was written with %" PetscInt_FMT " ranks, -mesh_cache_read_ranks is %" PetscInt_FMT, hdr[4], cachedRanks);
    } else {
      /* Ranks beyond the cached distribution start empty; a later DMPlexDistribute spreads cells here. */
      hdr[0] = 3; hdr[1] = 0; hdr[2] = 0; hdr[3] = 0; hdr[4] = cachedRanks; hdr[5] = 0;
      PetscCall(PetscMalloc1(1, &cells));
      PetscCall(PetscMalloc1(1, &gid));
      PetscCall(PetscMalloc1(4, &coords));
      PetscCall(PetscMalloc1(1, &tri));
      PetscCall(PetscMalloc1(1, &fval));
    }
  }
  dim    = hdr[0];
  ncell  = hdr[1];
  nvert  = hdr[2];
  nface  = hdr[3];
  nowned = hdr[5];
  PetscCheck(nowned > 0 || (PetscInt)rank >= cachedRanks, comm, PETSC_ERR_ARG_WRONG, "cache in %s predates the ownership header (owned=0); regenerate it", dir);

  PetscCall(PetscMalloc1(size + 1, &cnt));
  PetscCall(PetscMalloc1(size + 1, &offs));
  PetscCallMPI(MPI_Allgather(&nowned, 1, MPIU_INT, cnt, 1, MPIU_INT, comm));
  offs[0] = 0;
  for (i = 0; i < size; ++i) offs[i + 1] = offs[i] + cnt[i];
  N = offs[size];

  for (i = 0; i < nvert; ++i) PetscCheck(gid[i] >= 0 && gid[i] < N, comm, PETSC_ERR_PLIB, "cached vertex id %" PetscInt_FMT " outside [0,%" PetscInt_FMT ")", gid[i], N);
  for (i = 0; i < ncell * 4; ++i) PetscCheck(cells[i] >= 0 && cells[i] < N, comm, PETSC_ERR_PLIB, "cached cell corner %" PetscInt_FMT " outside [0,%" PetscInt_FMT ")", cells[i], N);

  PetscCall(PetscMalloc1(nowned * 3 + 1, &coordsOwn));
  for (i = 0; i < nvert; ++i) {
    if (gid[i] < offs[rank] || gid[i] >= offs[rank] + nowned) continue;
    for (j = 0; j < 3; ++j) coordsOwn[(gid[i] - offs[rank]) * 3 + j] = coords[i * 3 + j];
    ++nOwn;
  }
  PetscCheck(nOwn == nowned, comm, PETSC_ERR_PLIB, "rank %d holds %" PetscInt_FMT " of the %" PetscInt_FMT " vertices it is recorded as owning (block [%" PetscInt_FMT ",%" PetscInt_FMT "))", (int)rank, nOwn, nowned, offs[rank], offs[rank] + nowned);

  PetscCall(DMPlexCreateFromCellListParallelPetsc(comm, dim, ncell, nowned, N, 4, PETSC_TRUE, cells, dim, coordsOwn, &sf, NULL, dm));
  PetscCall(PetscSFDestroy(&sf));
  PetscCall(DMPlexGetHeightStratum(*dm, 0, &cS, &cE));
  PetscCheck(cE - cS == ncell, comm, PETSC_ERR_PLIB, "rebuild produced %" PetscInt_FMT " local cells, cached %" PetscInt_FMT, cE - cS, ncell);
  PetscCall(DMPlexGetDepth(*dm, &k));

  /* Guard: an inverted cell rebuilds without any error from PETSc but multiplies
   * its element matrix by -1, so check the sign of every local Jacobian. */
  {
    PetscInt  bad = 0, gbad = 0;
    PetscReal v[12], J[9], invJ[9], detJ = 0.0;

    for (i = cS; i < cE; ++i) {
      PetscCall(DMPlexComputeCellGeometryAffineFEM(*dm, i, v, J, invJ, &detJ));
      if (detJ <= 0.0) ++bad;
    }
    PetscCallMPI(MPIU_Allreduce(MPI_IN_PLACE, &bad, 1, MPIU_INT, MPI_SUM, comm));
    gbad = bad;
    PetscCheck(gbad == 0, comm, PETSC_ERR_PLIB, "rebuild produced %" PetscInt_FMT " cells with a non-positive Jacobian; the cache cell order is wrong", gbad);
  }

  PetscCall(AttachFaceSetsLabel(comm, *dm, nface, tri, fval, nvert, gid, coords));
  PetscCall(PetscPrintf(comm, "mesh cache: read %" PetscInt_FMT " cells, %" PetscInt_FMT " vertices (%" PetscInt_FMT " owned), %" PetscInt_FMT " cached faces per rank from %s\n", ncell, nvert, nowned, nface, dir));

  PetscCall(PetscFree(cnt));
  PetscCall(PetscFree(offs));
  PetscCall(PetscFree(cells));
  PetscCall(PetscFree(gid));
  PetscCall(PetscFree(coords));
  PetscCall(PetscFree(coordsOwn));
  PetscCall(PetscFree(tri));
  PetscCall(PetscFree(fval));
  PetscFunctionReturn(PETSC_SUCCESS);
}
