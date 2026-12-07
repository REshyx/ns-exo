/* vtkhdf_export.h -- export solution checkpoints into ONE VTKHDF file:
 * static mesh written once, each checkpoint becomes one time step of PointData. */
#ifndef NS_EXO_VTKHDF_EXPORT_H
#define NS_EXO_VTKHDF_EXPORT_H

#include <hdf5.h>
#include <dirent.h>
#include <vector>
#include <string>
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <unordered_map>

static PetscErrorCode VtkhdfListCkpts(const char *dir, std::vector<std::string> &out)
{
  DIR           *d;
  struct dirent *e;
  PetscFunctionBegin;
  d = opendir(dir);
  PetscCheck(d, PETSC_COMM_SELF, PETSC_ERR_FILE_OPEN, "Cannot open checkpoint dir %s", dir);
  while ((e = readdir(d))) {
    std::string n(e->d_name);
    if (n.size() > 10 && n.compare(0, 5, "ckpt_") == 0 && n.compare(n.size() - 4, 4, ".bin") == 0) out.push_back(std::string(dir) + "/" + n);
  }
  closedir(d);
  std::sort(out.begin(), out.end());
  PetscFunctionReturn(PETSC_SUCCESS);
}

static void VtkhdfReadMeta(const std::string &bin, int *step, double *time)
{
  std::string js = bin.substr(0, bin.size() - 4) + ".json";
  FILE *f = fopen(js.c_str(), "r");
  *step = -1; *time = 0.0;
  if (!f) return;
  char line[256] = "";
  if (fgets(line, sizeof(line), f)) sscanf(line, "{\"step\": %d, \"time\": %lf}", step, time);
  fclose(f);
}

struct VtkhdfOut { hid_t file, dv, dp; PetscInt nv, nsteps; };

static PetscErrorCode VtkhdfOpen(const char *path, PetscInt nv, PetscInt nc, PetscInt nsteps,
                                 const std::vector<double> &pts, const std::vector<int32_t> &conn,
                                 const std::vector<int64_t> &offs, VtkhdfOut *o)
{
  hid_t grp, sp, at, ty, a, a2, s2, pd;
  hsize_t dims[2];
  PetscFunctionBegin;
  o->nv = nv; o->nsteps = nsteps;
  o->file = H5Fcreate(path, H5F_ACC_TRUNC, H5P_DEFAULT, H5P_DEFAULT);
  PetscCheck(o->file >= 0, PETSC_COMM_SELF, PETSC_ERR_FILE_OPEN, "H5Fcreate failed: %s", path);
  grp = H5Gcreate2(o->file, "/VTKHDF", H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
  { const char *t = "UnstructuredGrid"; int ver[2] = {2, 0};
    at = H5Screate(H5S_SCALAR); ty = H5Tcopy(H5T_C_S1); H5Tset_size(ty, strlen(t) + 1);
    a = H5Acreate2(grp, "Type", ty, at, H5P_DEFAULT, H5P_DEFAULT); H5Awrite(a, ty, t);
    H5Aclose(a); H5Tclose(ty);
    dims[0] = 2; s2 = H5Screate_simple(1, dims, NULL);
    a2 = H5Acreate2(grp, "Version", H5T_NATIVE_INT, s2, H5P_DEFAULT, H5P_DEFAULT);
    H5Awrite(a2, H5T_NATIVE_INT, ver); H5Aclose(a2); H5Sclose(s2); H5Sclose(at); }
  dims[0] = (hsize_t)nv; dims[1] = 3; sp = H5Screate_simple(2, dims, NULL);
  { hid_t d = H5Dcreate2(grp, "Points", H5T_NATIVE_FLOAT, sp, H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
    H5Dwrite(d, H5T_NATIVE_DOUBLE, H5S_ALL, H5S_ALL, H5P_DEFAULT, pts.data()); H5Dclose(d); }
  H5Sclose(sp);
  dims[0] = (hsize_t)((PetscInt)nc * 4); sp = H5Screate_simple(1, dims, NULL);
  { hid_t d = H5Dcreate2(grp, "Connectivity", H5T_NATIVE_INT32, sp, H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
    H5Dwrite(d, H5T_NATIVE_INT32, H5S_ALL, H5S_ALL, H5P_DEFAULT, conn.data()); H5Dclose(d); }
  H5Sclose(sp);
  dims[0] = (hsize_t)(nc + 1); sp = H5Screate_simple(1, dims, NULL);
  { /* VTK requires Connectivity and Offsets to share one integer type; ours is int32. */
    std::vector<int32_t> off32((size_t)(nc + 1));
    for (PetscInt q = 0; q <= nc; ++q) off32[(size_t)q] = (int32_t)offs[(size_t)q];
    hid_t d = H5Dcreate2(grp, "Offsets", H5T_NATIVE_INT32, sp, H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
    H5Dwrite(d, H5T_NATIVE_INT32, H5S_ALL, H5S_ALL, H5P_DEFAULT, off32.data()); H5Dclose(d); }
  H5Sclose(sp);
  { std::vector<unsigned char> ty2((size_t)nc, 10);
    dims[0] = (hsize_t)nc; sp = H5Screate_simple(1, dims, NULL);
    hid_t d = H5Dcreate2(grp, "Types", H5T_NATIVE_UINT8, sp, H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
    H5Dwrite(d, H5T_NATIVE_UINT8, H5S_ALL, H5S_ALL, H5P_DEFAULT, ty2.data()); H5Dclose(d); H5Sclose(sp); }
  { hsize_t dn[1] = {(hsize_t)nsteps}; hid_t s1 = H5Screate_simple(1, dn, NULL);
    std::vector<int64_t> a1((size_t)nsteps, (int64_t)nv), a2v((size_t)nsteps, (int64_t)nc), a3((size_t)nsteps, (int64_t)((int64_t)nc * 4));
    hid_t d1 = H5Dcreate2(grp, "NumberOfPoints", H5T_NATIVE_INT64, s1, H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
    H5Dwrite(d1, H5T_NATIVE_INT64, H5S_ALL, H5S_ALL, H5P_DEFAULT, a1.data()); H5Dclose(d1);
    d1 = H5Dcreate2(grp, "NumberOfCells", H5T_NATIVE_INT64, s1, H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
    H5Dwrite(d1, H5T_NATIVE_INT64, H5S_ALL, H5S_ALL, H5P_DEFAULT, a2v.data()); H5Dclose(d1);
    d1 = H5Dcreate2(grp, "NumberOfConnectivityIds", H5T_NATIVE_INT64, s1, H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
    H5Dwrite(d1, H5T_NATIVE_INT64, H5S_ALL, H5S_ALL, H5P_DEFAULT, a3.data()); H5Dclose(d1);
    H5Sclose(s1); }
  pd = H5Gcreate2(grp, "PointData", H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
  { hsize_t tot = (hsize_t)nsteps * (hsize_t)nv;
    dims[0] = tot; dims[1] = 3; sp = H5Screate_simple(2, dims, NULL);
    o->dv = H5Dcreate2(pd, "velocity", H5T_NATIVE_FLOAT, sp, H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT); H5Sclose(sp);
    dims[1] = 1; sp = H5Screate_simple(1, dims, NULL);
    o->dp = H5Dcreate2(pd, "pressure", H5T_NATIVE_FLOAT, sp, H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT); H5Sclose(sp); }
  H5Gclose(pd); H5Gclose(grp);
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode VtkhdfWriteSlab(VtkhdfOut *o, PetscInt step, const std::vector<double> &vel, const std::vector<double> &pres)
{
  hsize_t start[2], count[2], md[2];
  hid_t fs, ms;
  PetscFunctionBegin;
  start[0] = (hsize_t)step * (hsize_t)o->nv; start[1] = 0;
  count[0] = (hsize_t)o->nv;                 count[1] = 3;
  md[0] = (hsize_t)o->nv; md[1] = 3;
  fs = H5Dget_space(o->dv); H5Sselect_hyperslab(fs, H5S_SELECT_SET, start, NULL, count, NULL);
  ms = H5Screate_simple(2, md, NULL);
  H5Dwrite(o->dv, H5T_NATIVE_DOUBLE, ms, fs, H5P_DEFAULT, vel.data());
  H5Sclose(ms); H5Sclose(fs);
  {
    hsize_t s1[1], c1[1], m1[1];
    s1[0] = (hsize_t)step * (hsize_t)o->nv; c1[0] = (hsize_t)o->nv; m1[0] = (hsize_t)o->nv;
    fs = H5Dget_space(o->dp); H5Sselect_hyperslab(fs, H5S_SELECT_SET, s1, NULL, c1, NULL);
    ms = H5Screate_simple(1, m1, NULL);
    H5Dwrite(o->dp, H5T_NATIVE_DOUBLE, ms, fs, H5P_DEFAULT, pres.data());
    H5Sclose(ms); H5Sclose(fs);
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode VtkhdfClose(VtkhdfOut *o, const std::vector<double> &times)
{
  hid_t grp, sg, og, sp, a, d;
  hsize_t dims[1];
  PetscFunctionBegin;
  H5Dclose(o->dv); H5Dclose(o->dp);
  grp = H5Gopen2(o->file, "/VTKHDF", H5P_DEFAULT);
  sg = H5Gcreate2(grp, "Steps", H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
  { hsize_t d1[1] = {1}; hid_t sc = H5Screate_simple(1, d1, NULL); int64_t ns = (int64_t)o->nsteps;
    a = H5Acreate2(sg, "NSteps", H5T_NATIVE_INT64, sc, H5P_DEFAULT, H5P_DEFAULT);
    H5Awrite(a, H5T_NATIVE_INT64, &ns); H5Aclose(a); H5Sclose(sc); }
  dims[0] = (hsize_t)o->nsteps; sp = H5Screate_simple(1, dims, NULL);
  d = H5Dcreate2(sg, "Values", H5T_NATIVE_DOUBLE, sp, H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
  H5Dwrite(d, H5T_NATIVE_DOUBLE, H5S_ALL, H5S_ALL, H5P_DEFAULT, times.data()); H5Dclose(d);
  og = H5Gcreate2(sg, "PointDataOffsets", H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
  std::vector<int64_t> off((size_t)o->nsteps);
  for (PetscInt i = 0; i < o->nsteps; ++i) off[(size_t)i] = (int64_t)i * (int64_t)o->nv;
  d = H5Dcreate2(og, "velocity", H5T_NATIVE_INT64, sp, H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
  H5Dwrite(d, H5T_NATIVE_INT64, H5S_ALL, H5S_ALL, H5P_DEFAULT, off.data()); H5Dclose(d);
  d = H5Dcreate2(og, "pressure", H5T_NATIVE_INT64, sp, H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
  H5Dwrite(d, H5T_NATIVE_INT64, H5S_ALL, H5S_ALL, H5P_DEFAULT, off.data()); H5Dclose(d);
  { std::vector<int64_t> z((size_t)o->nsteps, 0);
    const char *nm[4] = {"PointOffsets", "CellOffsets", "ConnectivityIdOffsets", "PartOffsets"};
    for (int q = 0; q < 4; ++q) {
      d = H5Dcreate2(sg, nm[q], H5T_NATIVE_INT64, sp, H5P_DEFAULT, H5P_DEFAULT, H5P_DEFAULT);
      H5Dwrite(d, H5T_NATIVE_INT64, H5S_ALL, H5S_ALL, H5P_DEFAULT, z.data()); H5Dclose(d);
    } }
  H5Sclose(sp); H5Gclose(og); H5Gclose(sg); H5Gclose(grp);
  H5Fclose(o->file);
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode VtkhdfExportCheckpoints(DM dm, Vec u, const char *ckptDir, const char *outFile)
{
  MPI_Comm        comm;
  PetscMPIInt     rank, size;
  PetscInt        vStart, vEnd, cStart, cEnd, i, j, nsteps, nf = 0;
  PetscSF         sf = NULL;
  const PetscInt *ilocal = NULL;
  const PetscSFNode *iremote = NULL;
  PetscInt        nroots = 0, nleaves = 0;
  IS              vis = NULL, cis = NULL;
  const PetscInt *vnum = NULL, *cnum = NULL;
  Vec             coords, w;
  PetscSection    csec, gsec;
  const PetscScalar *ca = NULL;
  std::vector<std::string> files;

  PetscFunctionBegin;
  comm = PetscObjectComm((PetscObject)dm);
  MPI_Comm_rank(comm, &rank);
  MPI_Comm_size(comm, &size);
  PetscCall(VtkhdfListCkpts(ckptDir, files));
  PetscCheck(!files.empty(), comm, PETSC_ERR_FILE_OPEN, "No ckpt_*.bin under %s", ckptDir);
  nsteps = (PetscInt)files.size();
  PetscCall(PetscPrintf(comm, "VTKHDF export: %" PetscInt_FMT " checkpoints -> %s\n", nsteps, outFile));

  PetscCall(DMPlexGetDepthStratum(dm, 0, &vStart, &vEnd));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  PetscCall(DMGetNumFields(dm, &nf));
  PetscCall(DMGetPointSF(dm, &sf));
  if (sf) PetscCall(PetscSFGetGraph(sf, &nroots, &nleaves, &ilocal, &iremote));
  PetscCall(DMPlexGetVertexNumbering(dm, &vis));
  PetscCall(DMPlexGetCellNumbering(dm, &cis));
  PetscCall(ISGetIndices(vis, &vnum));
  {
    PetscInt isl = 0, isf = 0, isl2 = 0;
    PetscCall(ISGetLocalSize(vis, &isl));
    PetscCall(ISGetSize(vis, &isf));
    (void)isl2;
    PetscCall(PetscPrintf(PETSC_COMM_SELF, "rank=%d vStratum=[%" PetscInt_FMT ",%" PetscInt_FMT ") ISlocalsize=%" PetscInt_FMT " ISsize=%" PetscInt_FMT "\n", (int)rank, vStart, vEnd, isl, isf));
  }
  PetscCall(ISGetIndices(cis, &cnum));
  PetscCall(PetscPrintf(PETSC_COMM_SELF, "P1 cis ok\n"));
  PetscCall(DMGetCoordinatesLocal(dm, &coords));
  PetscCall(DMGetCoordinateSection(dm, &csec));
  PetscCall(DMGetLocalSection(dm, &gsec)); /* local section offsets index the local array */
  PetscCall(VecGetArrayRead(coords, &ca));
  PetscCall(PetscPrintf(PETSC_COMM_SELF, "P2 coords ok ca=%p\n", (void *)ca));

  PetscInt pStart2 = 0, pEnd2 = 0;
  PetscCall(DMPlexGetChart(dm, &pStart2, &pEnd2));
  std::vector<char> ghost((size_t)(pEnd2 - pStart2), 0);
  for (i = 0; i < nleaves; ++i)
    if (ilocal[i] >= pStart2 && ilocal[i] < pEnd2) ghost[(size_t)(ilocal[i] - pStart2)] = 1;
  std::vector<PetscInt> ov, oc;
  for (i = vStart; i < vEnd; ++i) if (!ghost[(size_t)(i - pStart2)]) ov.push_back(i);
  for (i = cStart; i < cEnd; ++i) if (!ghost[(size_t)(i - pStart2)]) oc.push_back(i);
  PetscInt nvOwn = (PetscInt)ov.size(), ncOwn = (PetscInt)oc.size();
  PetscCall(PetscPrintf(PETSC_COMM_SELF, "P3 ov=%d oc=%d\n", (int)nvOwn, (int)ncOwn));
  PetscCall(PetscPrintf(PETSC_COMM_SELF, "CHART rank=%d pStart=%" PetscInt_FMT " pEnd=%" PetscInt_FMT " nroots=%" PetscInt_FMT " nleaves=%" PetscInt_FMT " chartSize=%" PetscInt_FMT "\n",
                        (int)rank, pStart2, pEnd2, nroots, nleaves, pEnd2 - pStart2));
  std::vector<int64_t> gidAll((size_t)(pEnd2 - pStart2), (int64_t)-1);
  {
    int64_t nv64 = (int64_t)nvOwn, pre = 0;
    MPI_Exscan(&nv64, &pre, 1, MPI_INT64_T, MPI_SUM, comm);
    if (!rank) pre = 0;
    for (i = 0; i < nvOwn; ++i) gidAll[(size_t)(ov[(size_t)i] - pStart2)] = pre + (int64_t)i;
    if (nleaves > 0 && sf) {
      std::vector<int> sendcnt((size_t)size, 0), recvcnt((size_t)size, 0), sdisp((size_t)size, 0), rdisp((size_t)size, 0);
      std::vector<int> dest((size_t)nleaves, 0);
      for (i = 0; i < nleaves; ++i) {
        dest[(size_t)i] = iremote[i].rank;
        sendcnt[(size_t)dest[(size_t)i]] += 2;
      }
      for (i = 1; i < size; ++i) sdisp[(size_t)i] = sdisp[(size_t)i - 1] + sendcnt[(size_t)i - 1];
      std::vector<int> req((size_t)(sdisp[(size_t)size - 1] + sendcnt[(size_t)size - 1]), 0);
      std::vector<int> pos = sdisp;
      for (i = 0; i < nleaves; ++i) {
        int r = dest[(size_t)i];
        req[(size_t)pos[(size_t)r]] = (int)iremote[i].index;
        req[(size_t)pos[(size_t)r] + 1] = (int)ilocal[i];
        pos[(size_t)r] += 2;
      }
      MPI_Alltoall(sendcnt.data(), 1, MPI_INT, recvcnt.data(), 1, MPI_INT, comm);
      for (i = 1; i < size; ++i) rdisp[(size_t)i] = rdisp[(size_t)i - 1] + recvcnt[(size_t)i - 1];
      std::vector<int> in((size_t)(rdisp[(size_t)size - 1] + recvcnt[(size_t)size - 1]), 0);
      MPI_Alltoallv(req.data(), sendcnt.data(), sdisp.data(), MPI_INT, in.data(), recvcnt.data(), rdisp.data(), MPI_INT, comm);
      std::vector<int> ans((size_t)in.size(), 0);
      for (size_t k = 0; k + 1 < in.size(); k += 2) {
        ans[k]     = in[k + 1]; /* echo back the requester's local point */
        ans[k + 1] = (in[k] >= pStart2 && in[k] < pEnd2) ? (int)gidAll[(size_t)(in[k] - pStart2)] : -1;
      }
      MPI_Alltoallv(ans.data(), recvcnt.data(), rdisp.data(), MPI_INT, req.data(), sendcnt.data(), sdisp.data(), MPI_INT, comm);
      for (size_t k = 0; k + 1 < req.size(); k += 2) {
        PetscInt lp = (PetscInt)req[k];
        PetscInt gv = (PetscInt)req[k + 1];
        if (lp >= pStart2 && lp < pEnd2) gidAll[(size_t)(lp - pStart2)] = (int64_t)gv;
      }
    }
  }
  PetscCall(PetscPrintf(PETSC_COMM_SELF, "BCAST done rank=%d\n", (int)rank));
  std::vector<int64_t> lgid((size_t)nvOwn);
  std::vector<double>  lxyz((size_t)3 * (size_t)nvOwn);

  for (i = 0; i < nvOwn; ++i) {
    PetscInt p = ov[(size_t)i], off = 0;
    PetscCall(PetscSectionGetOffset(csec, p, &off));
    lgid[(size_t)i] = (p >= pStart2 && p < pEnd2) ? gidAll[(size_t)(p - pStart2)] : -1;
    lxyz[(size_t)3 * (size_t)i + 0] = (double)PetscRealPart(ca[off + 0]);
    lxyz[(size_t)3 * (size_t)i + 1] = (double)PetscRealPart(ca[off + 1]);
    lxyz[(size_t)3 * (size_t)i + 2] = (double)PetscRealPart(ca[off + 2]);
  }
  PetscCall(PetscPrintf(PETSC_COMM_SELF, "P4 lgid[0]=%lld xyz=%g\n", (long long)(nvOwn ? lgid[0] : -1), nvOwn ? lxyz[0] : 0.0));
  VecRestoreArrayRead(coords, &ca);
  std::vector<int64_t> lconn((size_t)4 * (size_t)ncOwn);
  {
    IS cIS = NULL, vIS = NULL;
    const PetscInt *vv = NULL;
    PetscInt        nvv = 0;
    PetscCall(ISCreateGeneral(comm, ncOwn, oc.data(), PETSC_COPY_VALUES, &cIS));
    PetscCall(DMPlexGetConeRecursiveVertices(dm, cIS, &vIS));
    PetscCall(ISGetLocalSize(vIS, &nvv));
    PetscCheck(ncOwn == 0 || (nvv % ncOwn) == 0, comm, PETSC_ERR_ARG_WRONG, "recursive vertex IS size %" PetscInt_FMT " not divisible by cells %" PetscInt_FMT, nvv, ncOwn);
    const PetscInt stride = ncOwn ? nvv / ncOwn : 0;
    PetscCall(ISGetIndices(vIS, &vv));
    for (i = 0; i < ncOwn; ++i) {
      PetscInt nv = 0, k2;
      for (k2 = 0; k2 < stride && nv < 4; ++k2) {
        PetscInt    p = vv[(size_t)stride * (size_t)i + (size_t)k2];
        PetscInt    g = (p >= pStart2 && p < pEnd2) ? (PetscInt)gidAll[(size_t)(p - pStart2)] : -1;
        PetscBool   dup = PETSC_FALSE;
        PetscInt    q;
        for (q = 0; q < nv; ++q) if (lconn[(size_t)4 * (size_t)i + (size_t)q] == (int64_t)g) dup = PETSC_TRUE;
        if (!dup) {
          if (g < 0 && nv == 0 && i < 400) {
            PetscInt dd = -1;
            PetscCall(DMPlexGetPointDepth(dm, p, &dd));
            PetscCall(PetscPrintf(PETSC_COMM_SELF, "BADV rank=%d cell=%" PetscInt_FMT " p=%" PetscInt_FMT " gid=%" PetscInt_FMT " depth=%" PetscInt_FMT "\n",
                                   (int)rank, oc[(size_t)i], p, g, dd));
          }
          lconn[(size_t)4 * (size_t)i + (size_t)nv++] = (int64_t)g;
        }
      }
      PetscCheck(nv == 4, comm, PETSC_ERR_ARG_WRONG, "cell %" PetscInt_FMT " yielded %" PetscInt_FMT " unique vertices", oc[(size_t)i], nv);
    }
    PetscCall(ISRestoreIndices(vIS, &vv));
    PetscCall(ISDestroy(&vIS));
    PetscCall(ISDestroy(&cIS));
  }
  PetscCall(PetscPrintf(PETSC_COMM_SELF, "P5 conn[0..3]=%lld %lld %lld %lld\n", (long long)lconn[0], (long long)lconn[1], (long long)lconn[2], (long long)lconn[3]));
  int cnt[4] = {(int)nvOwn, (int)(3 * nvOwn), (int)(4 * ncOwn), (int)(4 * nvOwn)};
  std::vector<int> rcnt((size_t)4 * (size_t)size, 0);
  MPI_Gather(cnt, 4, MPI_INT, rcnt.data(), 4, MPI_INT, 0, comm);
  std::vector<int> r0, d0, r1, d1, r2, d2, r3, d3;
  int64_t tnv = 0, tnc = 0;
  if (!rank) {
    r0.resize((size_t)size); d0.resize((size_t)size);
    r1.resize((size_t)size); d1.resize((size_t)size);
    r2.resize((size_t)size); d2.resize((size_t)size);
    r3.resize((size_t)size); d3.resize((size_t)size);
    for (i = 0; i < size; ++i) {
      r0[(size_t)i] = rcnt[(size_t)4 * i + 0]; d0[(size_t)i] = (i ? d0[(size_t)i - 1] + r0[(size_t)i - 1] : 0);
      r1[(size_t)i] = rcnt[(size_t)4 * i + 1]; d1[(size_t)i] = (i ? d1[(size_t)i - 1] + r1[(size_t)i - 1] : 0);
      r2[(size_t)i] = rcnt[(size_t)4 * i + 2]; d2[(size_t)i] = (i ? d2[(size_t)i - 1] + r2[(size_t)i - 1] : 0);
      r3[(size_t)i] = rcnt[(size_t)4 * i + 3]; d3[(size_t)i] = (i ? d3[(size_t)i - 1] + r3[(size_t)i - 1] : 0);
      tnv += r0[(size_t)i];
      tnc += r2[(size_t)i] / 4;
    }
  }
  std::vector<int64_t> ggid(rank ? 1 : (size_t)tnv);
  std::vector<double>  gxyz(rank ? 1 : (size_t)3 * (size_t)tnv);
  std::vector<int64_t> gconn(rank ? 1 : (size_t)4 * (size_t)tnc);
  MPI_Gatherv(lgid.data(), cnt[0], MPI_INT64_T, ggid.data(), r0.data(), d0.data(), MPI_INT64_T, 0, comm);
  MPI_Gatherv(lxyz.data(), cnt[1], MPI_DOUBLE, gxyz.data(), r1.data(), d1.data(), MPI_DOUBLE, 0, comm);
  MPI_Gatherv(lconn.data(), cnt[2], MPI_INT64_T, gconn.data(), r2.data(), d2.data(), MPI_INT64_T, 0, comm);

  VtkhdfOut out;
  out.file = -1; out.dv = -1; out.dp = -1; out.nv = 0; out.nsteps = nsteps;
  std::vector<double> times((size_t)nsteps, 0.0);
  std::vector<std::vector<int64_t> > idxPerRank(rank ? 1 : (size_t)size);
  if (!rank) {
    std::unordered_map<int64_t, int64_t> map;
    map.reserve((size_t)tnv * 2);
    for (int64_t k = 0; k < tnv; ++k) map[ggid[(size_t)k]] = k;
    std::vector<int32_t> conn((size_t)4 * (size_t)tnc);
    for (int64_t k = 0; k < 4 * tnc; ++k) {
      auto it = map.find(gconn[(size_t)k]);
      PetscCheck(it != map.end(), comm, PETSC_ERR_ARG_OUTOFRANGE, "vertex %lld missing", (long long)gconn[(size_t)k]);
      conn[(size_t)k] = (int32_t)it->second;
    }
    std::vector<int64_t> offs((size_t)tnc + 1);
    for (int64_t k = 0; k <= tnc; ++k) offs[(size_t)k] = 4 * k;
    int64_t base = 0;
    for (int r = 0; r < size; ++r) {
      int64_t n = r0[(size_t)r];
      idxPerRank[(size_t)r].resize((size_t)n);
      for (int64_t k = 0; k < n; ++k) idxPerRank[(size_t)r][(size_t)k] = map[ggid[(size_t)(base + k)]];
      base += n;
    }
    PetscCall(VtkhdfOpen(outFile, (PetscInt)tnv, (PetscInt)tnc, nsteps, gxyz, conn, offs, &out));
    PetscCall(PetscPrintf(PETSC_COMM_SELF, "  mesh: %lld vertices, %lld tets\n", (long long)tnv, (long long)tnc));
  }

  PetscCall(VecDuplicate(u, &w));
  for (PetscInt st = 0; st < nsteps; ++st) {
    PetscViewer vw;
    int         stv = 0;
    double      stt = 0.0;
    VtkhdfReadMeta(files[(size_t)st], &stv, &stt);   /* needed before the BC insertion */
    std::vector<double> vals((size_t)cnt[3], 0.0);
    PetscCall(PetscViewerBinaryOpen(comm, files[(size_t)st].c_str(), FILE_MODE_READ, &vw));
    PetscCall(VecLoad(w, vw));
    PetscCall(PetscViewerDestroy(&vw));
    {
      Vec locw;
      const PetscScalar *wa = NULL;
      PetscCall(DMGetLocalVector(dm, &locw));
      PetscCall(DMGlobalToLocalBegin(dm, w, INSERT_VALUES, locw));
      PetscCall(DMGlobalToLocalEnd(dm, w, INSERT_VALUES, locw));
      /* Dirichlet boundary values (inlet profile, wall 0) are not in the checkpoint:
       * insert them into the local vector before the per-vertex values are read. */
      PetscCall(DMPlexInsertBoundaryValues(dm, PETSC_TRUE, locw, (PetscReal)stt, NULL, NULL, NULL));
      PetscCall(VecGetArrayRead(locw, &wa));
      for (i = 0; i < nvOwn; ++i) {
        PetscInt p = ov[(size_t)i], o0 = 0, o1 = 0, d0f = 3, d1f = 1;
        if (nf > 0) {
          PetscCall(PetscSectionGetFieldOffset(gsec, p, 0, &o0));
          PetscCall(PetscSectionGetFieldDof(gsec, p, 0, &d0f));
        } else {
          PetscCall(PetscSectionGetOffset(gsec, p, &o0));
        }
        if (nf > 1) {
          PetscCall(PetscSectionGetFieldOffset(gsec, p, 1, &o1));
          PetscCall(PetscSectionGetFieldDof(gsec, p, 1, &d1f));
        }
        vals[(size_t)4 * (size_t)i + 0] = (double)PetscRealPart(wa[o0 + 0]);
        vals[(size_t)4 * (size_t)i + 1] = (double)PetscRealPart(wa[o0 + 1]);
        vals[(size_t)4 * (size_t)i + 2] = (double)PetscRealPart(wa[o0 + 2]);
        vals[(size_t)4 * (size_t)i + 3] = (nf > 1 && d1f > 0) ? (double)PetscRealPart(wa[o1]) : 0.0;
      }
      VecRestoreArrayRead(locw, &wa);
      PetscCall(DMRestoreLocalVector(dm, &locw));
    }
    {
      std::vector<double> gvals(rank ? 1 : (size_t)4 * (size_t)tnv, 0.0);
      MPI_Gatherv(vals.data(), cnt[3], MPI_DOUBLE, gvals.data(), r3.data(), d3.data(), MPI_DOUBLE, 0, comm);
      if (!rank) {
        std::vector<double> vel((size_t)3 * (size_t)tnv, 0.0), pres((size_t)tnv, 0.0);
        int64_t base = 0;
        for (int r = 0; r < size; ++r) {
          int64_t n = r0[(size_t)r];
          for (int64_t k = 0; k < n; ++k) {
            int64_t ci = idxPerRank[(size_t)r][(size_t)k];
            vel[(size_t)3 * ci + 0] = gvals[(size_t)4 * (size_t)(base + k) + 0];
            vel[(size_t)3 * ci + 1] = gvals[(size_t)4 * (size_t)(base + k) + 1];
            vel[(size_t)3 * ci + 2] = gvals[(size_t)4 * (size_t)(base + k) + 2];
            pres[(size_t)ci] = gvals[(size_t)4 * (size_t)(base + k) + 3];
          }
          base += n;
        }
        times[(size_t)st] = stt;
        PetscCall(VtkhdfWriteSlab(&out, st, vel, pres));
        PetscCall(PetscPrintf(PETSC_COMM_SELF, "  step %d t=%g\n", stv, stt));
      }
    }
  }
  PetscCall(VecDestroy(&w));
  if (!rank) PetscCall(VtkhdfClose(&out, times));
  PetscCall(ISRestoreIndices(vis, &vnum));
  PetscCall(ISRestoreIndices(cis, &cnum));
  PetscCall(ISDestroy(&vis));
  PetscCall(ISDestroy(&cis));
  PetscCall(PetscPrintf(comm, "VTKHDF export done: %s\n", outFile));
  PetscFunctionReturn(PETSC_SUCCESS);
}
#endif /* NS_EXO_VTKHDF_EXPORT_H */
