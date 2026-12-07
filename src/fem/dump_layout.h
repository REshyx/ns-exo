/* dump_layout.h -- dump the distributed mesh layout and per-step vertex values.
 *
 * Produced once by the solver (same MPI layout as the checkpoints), consumed
 * by the standalone serial converter tools/ckpt2vtkhdf_serial.py, which turns the
 * per-step data into ONE VTKHDF time series file (mesh written once).  The
 * solver-side VTKHDF export (-vtkhdf_file) is the primary path; this layout
 * dump exists only for that serial fallback.
 *
 * Two independent dumps, both written per rank:
 *
 *   DumpMeshLayout  -> meta.txt + rank_XXXX.vert.bin + rank_XXXX.cell.bin
 *     meta.txt
 *       VTKHDFLAYOUT 2
 *       RANKS <nranks>
 *       NV <total owned vertices>
 *       NC <total owned cells>
 *       DOFS <global size of the solution vector>
 *       FIELDS <nfields> <nv_dof_field0> <nv_dof_field1>
 *       <nv_rank0> <nc_rank0>
 *       ...
 *     rank_%04d.vert.bin
 *       int64 nv
 *       per vertex: int64 pid; double xyz[3];
 *                   int32 nvcomp; int32 npcomp; int64 stepbytes
 *     rank_%04d.cell.bin
 *       int64 nc
 *       per cell: 4 x int64 packed = ((uint32)ownerRank << 32) | (uint32)ownerPoint
 */
#ifndef NS_EXO_DUMP_LAYOUT_H
#define NS_EXO_DUMP_LAYOUT_H
#include <cstdio>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <vector>
#include <string>
#include <algorithm>
#include <unordered_map>
#include <dirent.h>
#include <sys/stat.h>
#include <sys/types.h>

static void DumpEnsureDir(const char *dir)
{
  struct stat st;
  if (stat(dir, &st) != 0) (void)mkdir(dir, 0777);
}

static PetscErrorCode DumpMeshLayout(DM dm, Vec u, const char *dir)
{
  MPI_Comm           comm;
  PetscMPIInt        rank, size;
  PetscInt           vStart, vEnd, cStart, cEnd, nf = 0, i;
  PetscInt           nvLoc = 0, ncLoc = 0;
  IS                 vis = NULL, cis = NULL;
  const PetscInt    *vidx = NULL, *cidx = NULL;
  PetscInt           nvidx = 0, ncidx = 0;
  PetscBool          vnumOk, cnumOk;
  PetscSF            sf = NULL;
  const PetscInt    *ilocal = NULL;
  const PetscSFNode *iremote = NULL;
  PetscInt           nroots = 0, nleaves = 0;
  PetscSection       coordSec = NULL, lsec = NULL;
  Vec                coords = NULL;
  const PetscScalar *ca = NULL;
  char               fn[PETSC_MAX_PATH_LEN];
  std::unordered_map<PetscInt, std::pair<int, int64_t> > ghostSrc;

  PetscFunctionBegin;
  comm = PetscObjectComm((PetscObject)dm);
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCallMPI(MPI_Comm_size(comm, &size));
  PetscCall(DMPlexGetDepthStratum(dm, 0, &vStart, &vEnd));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  PetscCall(DMGetNumFields(dm, &nf));
  PetscCall(DMGetPointSF(dm, &sf));
  if (sf) PetscCall(PetscSFGetGraph(sf, &nroots, &nleaves, &ilocal, &iremote));
  PetscCall(DMGetCoordinatesLocal(dm, &coords));
  PetscCall(DMGetCoordinateSection(dm, &coordSec));
  PetscCall(DMGetLocalSection(dm, &lsec));
  for (i = 0; i < nleaves; ++i) ghostSrc[(PetscInt)ilocal[i]] = std::make_pair((int)iremote[i].rank, (int64_t)iremote[i].index);

  PetscCall(DMPlexGetVertexNumbering(dm, &vis));
  PetscCall(ISGetLocalSize(vis, &nvidx));
  vnumOk = (PetscBool)(nvidx == vEnd - vStart);
  PetscCheck(vnumOk, comm, PETSC_ERR_ARG_SIZ, "vertex numbering size %" PetscInt_FMT " != vertex stratum %" PetscInt_FMT, nvidx, vEnd - vStart);
  PetscCall(ISGetIndices(vis, &vidx));
  PetscCall(DMPlexGetCellNumbering(dm, &cis));
  PetscCall(ISGetLocalSize(cis, &ncidx));
  cnumOk = (PetscBool)(ncidx == cEnd - cStart);
  if (cnumOk) PetscCall(ISGetIndices(cis, &cidx));

  {
    PetscInt nvOwn = 0, nvOwnAll = 0, ncOwn = 0, ncOwnAll = 0, gSize = 0, lSize = 0;
    for (i = vStart; i < vEnd; ++i) if (vidx[i - vStart] >= 0) ++nvOwn;
    for (i = cStart; i < cEnd; ++i) {
      if (cnumOk ? (cidx[i - cStart] >= 0) : !ghostSrc.count(i)) ++ncOwn;
    }
    PetscCall(VecGetSize(u, &gSize));
    PetscCall(PetscSectionGetStorageSize(lsec, &lSize));
    PetscCallMPI(MPI_Reduce(&nvOwn, &nvOwnAll, 1, MPIU_INT, MPI_SUM, 0, comm));
    PetscCallMPI(MPI_Reduce(&ncOwn, &ncOwnAll, 1, MPIU_INT, MPI_SUM, 0, comm));
    PetscCall(PetscPrintf(comm, "LAYOUT rank=%d vrange=[%" PetscInt_FMT ",%" PetscInt_FMT ") crange=[%" PetscInt_FMT ",%" PetscInt_FMT ") own verts=%" PetscInt_FMT " cells=%" PetscInt_FMT " sfLeaves=%" PetscInt_FMT " localSection=%" PetscInt_FMT "\n",
                          (int)rank, vStart, vEnd, cStart, cEnd, nvOwn, ncOwn, nleaves, lSize));
    if (!rank) PetscCall(PetscPrintf(PETSC_COMM_SELF, "LAYOUT total: vertices=%" PetscInt_FMT " cells=%" PetscInt_FMT " vecSize=%" PetscInt_FMT "\n", nvOwnAll, ncOwnAll, gSize));
  }

  if (!rank) DumpEnsureDir(dir);
  MPI_Barrier(comm);
  PetscCall(VecGetArrayRead(coords, &ca));
  PetscCall(PetscSNPrintf(fn, sizeof(fn), "%s/rank_%04d.vert.bin", dir, (int)rank));
  {
    FILE *f = fopen(fn, "wb");
    int64_t nv = 0;
    PetscCheck(f, comm, PETSC_ERR_FILE_OPEN, "cannot open %s", fn);
    for (i = vStart; i < vEnd; ++i) if (vidx[i - vStart] >= 0) ++nv;
    nvLoc = (PetscInt)nv;
    fwrite(&nv, sizeof(int64_t), 1, f);
    for (i = vStart; i < vEnd; ++i) {
      if (vidx[i - vStart] < 0) continue;
      {
        PetscInt coff = 0, dof = 0, vd = 0, pd = 0;
        int64_t  pid = (int64_t)i;
        double   xyz[3];
        int32_t  nvcomp = 0, npcomp = 0;
        PetscCall(PetscSectionGetOffset(coordSec, i, &coff));
        xyz[0] = (double)PetscRealPart(ca[coff + 0]);
        xyz[1] = (double)PetscRealPart(ca[coff + 1]);
        xyz[2] = (double)PetscRealPart(ca[coff + 2]);
        PetscCall(PetscSectionGetDof(lsec, i, &dof));
        PetscCall(PetscSectionGetFieldDof(lsec, i, 0, &vd));
        if (nf > 1) PetscCall(PetscSectionGetFieldDof(lsec, i, 1, &pd));
        nvcomp = (int32_t)(dof > 0 ? vd : 0);
        npcomp = (int32_t)(dof > 0 ? pd : 0);
        fwrite(&pid, sizeof(int64_t), 1, f);
        fwrite(xyz, sizeof(double), 3, f);
        fwrite(&nvcomp, sizeof(int32_t), 1, f);
        fwrite(&npcomp, sizeof(int32_t), 1, f);
      }
    }
    fclose(f);
  }

  PetscCall(PetscSNPrintf(fn, sizeof(fn), "%s/rank_%04d.cell.bin", dir, (int)rank));
  {
    FILE *f = fopen(fn, "wb");
    int64_t nc = 0;
    std::vector<PetscInt> owned;
    PetscCheck(f, comm, PETSC_ERR_FILE_OPEN, "cannot open %s", fn);
    owned.reserve((size_t)(cEnd - cStart));
    for (i = cStart; i < cEnd; ++i) {
      PetscBool own = cnumOk ? (PetscBool)(cidx[i - cStart] >= 0) : (PetscBool)(ghostSrc.find(i) == ghostSrc.end());
      if (own) owned.push_back(i);
    }
    nc = (int64_t)owned.size();
    ncLoc = (PetscInt)nc;
    fwrite(&nc, sizeof(int64_t), 1, f);
    {
      IS              cIS = NULL, vIS = NULL;
      const PetscInt *vv = NULL;
      PetscInt        nvv = 0, stride = 0;
      PetscCall(ISCreateGeneral(comm, (PetscInt)owned.size(), owned.data(), PETSC_COPY_VALUES, &cIS));
      PetscCall(DMPlexGetConeRecursiveVertices(dm, cIS, &vIS));
      PetscCall(ISGetLocalSize(vIS, &nvv));
      PetscCheck(owned.empty() || (nvv % (PetscInt)owned.size()) == 0, comm, PETSC_ERR_ARG_WRONG, "recursive vertex IS not divisible by cell count");
      stride = owned.empty() ? 0 : nvv / (PetscInt)owned.size();
      PetscCall(ISGetIndices(vIS, &vv));
      for (size_t ci = 0; ci < owned.size(); ++ci) {
        PetscInt  nvc = 0, k;
        PetscInt  chosen[4] = {-1, -1, -1, -1};
        for (k = 0; k < stride && nvc < 4; ++k) {
          PetscInt  v = vv[(size_t)stride * ci + (size_t)k];
          PetscBool dup = PETSC_FALSE;
          for (PetscInt q = 0; q < nvc; ++q) if (chosen[q] == v) dup = PETSC_TRUE;
          if (!dup) chosen[nvc++] = v;
        }
        PetscCheck(nvc == 4, comm, PETSC_ERR_ARG_WRONG, "cell %" PetscInt_FMT " has %" PetscInt_FMT " vertices", owned[ci], nvc);
        for (PetscInt j = 0; j < 4; ++j) {
          PetscInt  v = chosen[j];
          int32_t   vr = (int32_t)rank;
          int64_t   vp = (int64_t)v, packed;
          if (vidx[v - vStart] < 0) {
            auto it = ghostSrc.find(v);
            PetscCheck(it != ghostSrc.end(), comm, PETSC_ERR_PLIB, "ghost vertex %" PetscInt_FMT " missing from the point SF", v);
            vr = (int32_t)it->second.first;
            vp = (int64_t)it->second.second;
          }
          packed = ((int64_t)(uint32_t)vr << 32) | (int64_t)(uint32_t)vp;
          fwrite(&packed, sizeof(int64_t), 1, f);
        }
      }
      PetscCall(ISRestoreIndices(vIS, &vv));
      PetscCall(ISDestroy(&vIS));
      PetscCall(ISDestroy(&cIS));
    }
    fclose(f);
  }
  PetscCall(VecRestoreArrayRead(coords, &ca));
  PetscCall(ISRestoreIndices(vis, &vidx));
  if (cidx) PetscCall(ISRestoreIndices(cis, &cidx));

  {
    int64_t *all = NULL;
    int64_t  counts[2] = {(int64_t)nvLoc, (int64_t)ncLoc};
    if (!rank) all = (int64_t *)malloc(sizeof(int64_t) * 2 * (size_t)size);
    PetscCallMPI(MPI_Gather(counts, 2, MPI_INT64_T, all, 2, MPI_INT64_T, 0, comm));
    if (!rank) {
      int64_t tv = 0, tc = 0;
      FILE   *m;
      PetscCall(PetscSNPrintf(fn, sizeof(fn), "%s/meta.txt", dir));
      m = fopen(fn, "w");
      PetscCheck(m, comm, PETSC_ERR_FILE_OPEN, "cannot open %s", fn);
      fprintf(m, "VTKHDFLAYOUT 2\n");
      fprintf(m, "RANKS %d\n", (int)size);
      for (i = 0; i < size; ++i) { tv += all[2 * i]; tc += all[2 * i + 1]; }
      fprintf(m, "NV %lld\n", (long long)tv);
      fprintf(m, "NC %lld\n", (long long)tc);
      fprintf(m, "FIELDS %d\n", (int)nf);
      for (i = 0; i < size; ++i) fprintf(m, "%lld %lld\n", (long long)all[2 * i], (long long)all[2 * i + 1]);
      fclose(m);
      free(all);
    }
  }
  PetscCall(PetscPrintf(comm, "LAYOUT dumped to %s (%d ranks, %" PetscInt_FMT " verts, %" PetscInt_FMT " cells on this rank)\n", dir, (int)size, nvLoc, ncLoc));
  PetscFunctionReturn(PETSC_SUCCESS);
}

#endif
