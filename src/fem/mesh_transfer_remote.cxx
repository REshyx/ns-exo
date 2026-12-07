#include "mesh_transfer_remote.hxx"

#include <petscdmplex.h>
#include <petscsf.h>
#include <algorithm>
#include <limits>
#include <numeric>
#include <unordered_map>

namespace {

PetscReal Triple(const PetscReal a[], const PetscReal b[], const PetscReal c[])
{
  return a[0]*(b[1]*c[2]-b[2]*c[1]) + a[1]*(b[2]*c[0]-b[0]*c[2]) + a[2]*(b[0]*c[1]-b[1]*c[0]);
}

PetscErrorCode VertexComponent(DM dm, PetscSection section, PetscInt vertex, PetscInt field, PetscInt component, PetscInt *index)
{
  const PetscInt *constraints = NULL;
  PetscInt count, before = 0, offset, dof;
  PetscFunctionBegin;
  *index = -1;
  PetscCall(PetscSectionGetFieldDof(section,vertex,field,&dof));
  PetscCheck(component >= 0 && component < dof,PETSC_COMM_SELF,PETSC_ERR_ARG_INCOMP,"Invalid coarse P1 component");
  PetscCall(PetscSectionGetFieldConstraintDof(section,vertex,field,&count));
  if (count) PetscCall(PetscSectionGetFieldConstraintIndices(section,vertex,field,&constraints));
  for (PetscInt j=0;j<count;++j) {
    if (constraints[j] == component) PetscFunctionReturn(PETSC_SUCCESS);
    if (constraints[j] < component) ++before;
  }
  PetscCall(DMPlexGetPointGlobalField(dm,vertex,field,&offset,NULL));
  if (offset < 0) offset = -(offset+1);
  *index = offset + component - before;
  PetscFunctionReturn(PETSC_SUCCESS);
}

struct CellSupport {
  PetscReal xyz[4][3];
  std::vector<PetscInt> columns;
};

PetscErrorCode ReadCell(DM coarse, DM coordinateDM, PetscSection section, const PetscScalar coordinateArray[],
                       PetscInt cell, PetscInt vStart, PetscInt vEnd,
                       const std::vector<PetscInt>& components, CellSupport& result)
{
  PetscInt size, *closure = NULL, count = 0;
  const PetscInt width = std::accumulate(components.begin(),components.end(),PetscInt(0));
  PetscFunctionBegin;
  result.columns.resize(4*width);
  PetscCall(DMPlexGetTransitiveClosure(coarse,cell,PETSC_TRUE,&size,&closure));
  for (PetscInt j=0;j<2*size;j+=2) if (closure[j] >= vStart && closure[j] < vEnd) {
    const PetscScalar *x;
    PetscCheck(count < 4,PETSC_COMM_SELF,PETSC_ERR_SUP,"Remote P1 support requires TET4");
    PetscCall(DMPlexPointLocalRead(coordinateDM,closure[j],coordinateArray,&x));
    PetscCheck(x,PETSC_COMM_SELF,PETSC_ERR_ARG_WRONGSTATE,"Missing coarse vertex coordinates");
    for (PetscInt d=0;d<3;++d) result.xyz[count][d] = PetscRealPart(x[d]);
    PetscInt offset = 0;
    for (PetscInt f=0;f<(PetscInt)components.size();++f) for (PetscInt c=0;c<components[f];++c) {
      PetscCall(VertexComponent(coarse,section,closure[j],f,c,&result.columns[count*width+offset]));
      ++offset;
    }
    ++count;
  }
  PetscCall(DMPlexRestoreTransitiveClosure(coarse,cell,PETSC_TRUE,&size,&closure));
  PetscCheck(count == 4,PETSC_COMM_SELF,PETSC_ERR_SUP,"Remote P1 support cell has %" PetscInt_FMT " vertices",count);
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode Barycentric(const CellSupport& cell, const PetscReal point[], PetscReal tolerance, PetscReal weights[], PetscBool *exact)
{
  PetscReal edge[3][3], relative[3], longest = 0;
  PetscFunctionBegin;
  for (PetscInt j=0;j<3;++j) for (PetscInt d=0;d<3;++d) edge[j][d] = cell.xyz[j+1][d]-cell.xyz[0][d];
  for (PetscInt d=0;d<3;++d) relative[d] = point[d]-cell.xyz[0][d];
  for (PetscInt a=0;a<4;++a) for (PetscInt b=a+1;b<4;++b) {
    PetscReal distance = 0;
    for (PetscInt d=0;d<3;++d) distance += PetscSqr(cell.xyz[a][d]-cell.xyz[b][d]);
    longest = PetscMax(longest,PetscSqrtReal(distance));
  }
  const PetscReal det = Triple(edge[0],edge[1],edge[2]);
  *exact = PETSC_FALSE;
  if (PetscAbsReal(det) <= 100*PETSC_MACHINE_EPSILON*longest*longest*longest) PetscFunctionReturn(PETSC_SUCCESS);
  weights[1] = Triple(relative,edge[1],edge[2])/det;
  weights[2] = Triple(edge[0],relative,edge[2])/det;
  weights[3] = Triple(edge[0],edge[1],relative)/det;
  weights[0] = 1-weights[1]-weights[2]-weights[3];
  const PetscReal slack = 128*PETSC_MACHINE_EPSILON + tolerance/PetscMax(longest,PETSC_SMALL);
  for (PetscInt j=0;j<4;++j) if (PetscIsInfOrNanReal(weights[j]) || weights[j] < -slack || weights[j] > 1+slack) PetscFunctionReturn(PETSC_SUCCESS);
  *exact = PETSC_TRUE;
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode Counts(const std::vector<PetscMPIInt>& base, PetscInt width, std::vector<PetscMPIInt>& counts,
                      std::vector<PetscMPIInt>& offsets, PetscMPIInt *total)
{
  PetscInt64 sum = 0;
  PetscFunctionBegin;
  counts.resize(base.size()); offsets.resize(base.size());
  for (size_t r=0;r<base.size();++r) {
    PetscCall(PetscMPIIntCast(sum,&offsets[r]));
    PetscCall(PetscMPIIntCast((PetscInt64)base[r]*width,&counts[r]));
    sum += counts[r];
  }
  PetscCall(PetscMPIIntCast(sum,total));
  PetscFunctionReturn(PETSC_SUCCESS);
}

} // namespace

PetscErrorCode MeshResolveRemoteSupports(DM coarse, DM search, PetscInt originalStart, PetscInt searchStart,
                                        const std::vector<PetscReal>& originalXYZ,
                                        const std::vector<PetscInt>& components, PetscReal tolerance,
                                        std::vector<MeshP1Support>& supports, MeshP1SearchDiagnostics *diagnostics)
{
  MPI_Comm comm = PetscObjectComm((PetscObject)coarse);
  PetscMPIInt rank, size;
  PetscInt cStart, cEnd, vStart, vEnd, numFields;
  const PetscInt width = std::accumulate(components.begin(),components.end(),PetscInt(0));
  const PetscInt intWidth = 3+4*width; // original point, success, original coarse cell, columns
  PetscReal box[6];
  PetscInt64 localStats[6] = {0,0,0,0,0,0}, globalStats[6];
  PetscLogDouble started, before, after, communication = 0;
  PetscFunctionBegin;
  PetscCall(PetscTime(&started));
  PetscCallMPI(MPI_Comm_rank(comm,&rank));
  PetscCallMPI(MPI_Comm_size(comm,&size));
  PetscCheck(originalXYZ.size() == 3*supports.size(),comm,PETSC_ERR_ARG_SIZ,"Remote P1 coordinates/support count differ");
  PetscCheck(tolerance >= 0 && width > 0,comm,PETSC_ERR_ARG_OUTOFRANGE,"Invalid remote P1 tolerance/components");
  if (diagnostics) {
    diagnostics->queries.assign(supports.size(),0);
    diagnostics->moved.assign(supports.size(),0);
    diagnostics->repaired.assign(supports.size(),0);
  }
  PetscCall(DMGetNumFields(coarse,&numFields));
  PetscCheck(numFields == (PetscInt)components.size(),comm,PETSC_ERR_ARG_SIZ,"Remote P1 coarse field count differs");
  // Materialize the collective global section before conditional responder work.
  PetscSection globalSection;
  PetscCall(DMGetGlobalSection(coarse,&globalSection));
  PetscCall(DMPlexGetHeightStratum(search,0,&cStart,&cEnd));
  if (cEnd > cStart) PetscCall(DMGetLocalBoundingBox(search,box,box+3));
  else for (PetscInt d=0;d<3;++d) {box[d] = PETSC_MAX_REAL; box[d+3] = -PETSC_MAX_REAL;}
  std::vector<PetscReal> boxes(6*size);
  PetscCall(PetscTime(&before));
  PetscCallMPI(MPI_Allgather(box,6,MPIU_REAL,boxes.data(),6,MPIU_REAL,comm));
  PetscCall(PetscTime(&after)); communication += after-before;

  std::vector<std::vector<PetscInt>> targets(size);
  std::vector<PetscMPIInt> sendCounts(size), recvCounts(size), sendOffsets, recvOffsets;
  for (PetscInt i=0;i<(PetscInt)supports.size();++i) if (supports[i].displacement > tolerance) {
    ++localStats[0];
    if (diagnostics) diagnostics->moved[i] = 1;
    for (PetscMPIInt r=0;r<size;++r) {
      if (r == rank) continue;
      PetscBool candidate = PETSC_TRUE;
      for (PetscInt d=0;d<3;++d) if (originalXYZ[3*i+d] < boxes[6*r+d]-tolerance || originalXYZ[3*i+d] > boxes[6*r+3+d]+tolerance) candidate = PETSC_FALSE;
      if (candidate) { targets[r].push_back(i); if (diagnostics) ++diagnostics->queries[i]; }
    }
  }
  for (PetscMPIInt r=0;r<size;++r) PetscCall(PetscMPIIntCast(targets[r].size(),&sendCounts[r]));
  PetscCall(PetscTime(&before));
  PetscCallMPI(MPI_Alltoall(sendCounts.data(),1,MPI_INT,recvCounts.data(),1,MPI_INT,comm));
  PetscCall(PetscTime(&after)); communication += after-before;
  std::vector<PetscMPIInt> sc, rc;
  PetscMPIInt nsend, nrecv;
  PetscCall(Counts(sendCounts,1,sc,sendOffsets,&nsend));
  PetscCall(Counts(recvCounts,1,rc,recvOffsets,&nrecv));
  std::vector<PetscInt> sendIDs(nsend), recvIDs(nrecv);
  std::vector<PetscReal> sendXYZ(3*(size_t)nsend), recvXYZ(3*(size_t)nrecv);
  for (PetscMPIInt r=0;r<size;++r) for (PetscInt j=0;j<(PetscInt)targets[r].size();++j) {
    const PetscInt q = sendOffsets[r]+j, point = targets[r][j];
    sendIDs[q] = point;
    for (PetscInt d=0;d<3;++d) sendXYZ[3*q+d] = originalXYZ[3*point+d];
  }
  PetscCall(PetscTime(&before));
  PetscCallMPI(MPI_Alltoallv(sendIDs.data(),sc.data(),sendOffsets.data(),MPIU_INT,recvIDs.data(),rc.data(),recvOffsets.data(),MPIU_INT,comm));
  PetscCall(PetscTime(&after)); communication += after-before;
  std::vector<PetscMPIInt> sx, rx, sxo, rxo;
  PetscMPIInt total;
  PetscCall(Counts(sendCounts,3,sx,sxo,&total));
  PetscCall(Counts(recvCounts,3,rx,rxo,&total));
  PetscCall(PetscTime(&before));
  PetscCallMPI(MPI_Alltoallv(sendXYZ.data(),sx.data(),sxo.data(),MPIU_REAL,recvXYZ.data(),rx.data(),rxo.data(),MPIU_REAL,comm));
  PetscCall(PetscTime(&after)); communication += after-before;

  std::vector<PetscInt> replies((size_t)nrecv*intWidth,-1);
  std::vector<PetscReal> replyWeights((size_t)nrecv*4,0);
  for (PetscInt i=0;i<nrecv;++i) {replies[(size_t)i*intWidth] = recvIDs[i]; replies[(size_t)i*intWidth+1] = 0;}
  if (nrecv && cEnd > cStart) {
    Vec points;
    PetscScalar *array;
    PetscSF foundSF = NULL;
    PetscInt located;
    const PetscInt *leaves;
    const PetscSFNode *cells;
    PetscCall(VecCreateSeq(PETSC_COMM_SELF,3*nrecv,&points));
    PetscCall(VecSetBlockSize(points,3));
    PetscCall(VecGetArray(points,&array));
    for (PetscInt j=0;j<3*nrecv;++j) array[j] = recvXYZ[j];
    PetscCall(VecRestoreArray(points,&array));
    /* REMOVE performs exact containment like NONE, with a compact cell SF and
       explicit ilocal indices for partial hits. The pinned NONE backend leaves
       cells uncompressed while reporting numFound, which loses later hits. */
    PetscCall(DMLocatePoints(search,points,DM_POINTLOCATION_REMOVE,&foundSF));
    PetscCall(PetscSFGetGraph(foundSF,NULL,&located,&leaves,&cells));
    DM coordinateDM;
    Vec coordinates;
    PetscSection section;
    const PetscScalar *coordinateArray;
    PetscCall(DMGetCoordinateDM(coarse,&coordinateDM));
    PetscCall(DMGetCoordinatesLocal(coarse,&coordinates));
    PetscCall(DMGetLocalSection(coarse,&section));
    PetscCall(DMPlexGetDepthStratum(coarse,0,&vStart,&vEnd));
    PetscCall(VecGetArrayRead(coordinates,&coordinateArray));
    std::unordered_map<PetscInt,CellSupport> cache;
    for (PetscInt j=0;j<located;++j) {
      const PetscInt i = leaves ? leaves[j] : j;
      PetscCheck(i >= 0 && i < nrecv,PETSC_COMM_SELF,PETSC_ERR_PLIB,"Invalid remote point-location leaf");
      if (cells[j].index < 0) continue;
      const PetscInt cell = originalStart+cells[j].index-searchStart;
      if (!cache.count(cell)) PetscCall(ReadCell(coarse,coordinateDM,section,coordinateArray,cell,vStart,vEnd,components,cache[cell]));
      PetscBool exact;
      PetscCall(Barycentric(cache[cell],&recvXYZ[3*i],tolerance,&replyWeights[4*i],&exact));
      if (!exact) continue;
      replies[(size_t)i*intWidth+1] = 1;
      replies[(size_t)i*intWidth+2] = cell;
      std::copy(cache[cell].columns.begin(),cache[cell].columns.end(),replies.begin()+(size_t)i*intWidth+3);
    }
    PetscCall(VecRestoreArrayRead(coordinates,&coordinateArray));
    PetscCall(PetscSFDestroy(&foundSF));
    PetscCall(VecDestroy(&points));
  }
  std::vector<PetscInt> responses((size_t)nsend*intWidth);
  std::vector<PetscReal> responseWeights((size_t)nsend*4);
  std::vector<PetscMPIInt> si, ri, sio, rio, sw, rw, swo, rwo;
  PetscCall(Counts(recvCounts,intWidth,si,sio,&total));
  PetscCall(Counts(sendCounts,intWidth,ri,rio,&total));
  PetscCall(PetscTime(&before));
  PetscCallMPI(MPI_Alltoallv(replies.data(),si.data(),sio.data(),MPIU_INT,responses.data(),ri.data(),rio.data(),MPIU_INT,comm));
  PetscCall(PetscTime(&after)); communication += after-before;
  PetscCall(Counts(recvCounts,4,sw,swo,&total));
  PetscCall(Counts(sendCounts,4,rw,rwo,&total));
  PetscCall(PetscTime(&before));
  PetscCallMPI(MPI_Alltoallv(replyWeights.data(),sw.data(),swo.data(),MPIU_REAL,responseWeights.data(),rw.data(),rwo.data(),MPIU_REAL,comm));
  PetscCall(PetscTime(&after)); communication += after-before;
  // Receive buffers are ordered by responder rank. Keep the first exact reply.
  for (PetscMPIInt r=0;r<size;++r) for (PetscInt j=0;j<sendCounts[r];++j) {
    const PetscInt q = sendOffsets[r]+j;
    const PetscInt *reply = &responses[(size_t)q*intWidth];
    const PetscInt i = reply[0];
    PetscCheck(i >= 0 && i < (PetscInt)supports.size(),comm,PETSC_ERR_PLIB,"Invalid returned remote point index");
    if (!reply[1] || supports[i].displacement <= tolerance) continue;
    for (PetscInt k=0;k<4;++k) supports[i].weights[k] = responseWeights[4*q+k];
    supports[i].columns.assign(reply+3,reply+intWidth);
    supports[i].displacement = 0;
    supports[i].sourceRank = r;
    supports[i].sourceCell = reply[2];
    ++localStats[2];
    if (diagnostics) diagnostics->repaired[i] = 1;
  }
  localStats[1] = nsend;
  localStats[3] = localStats[0]-localStats[2];
  localStats[4] = (PetscInt64)nsend*(3*sizeof(PetscReal)+sizeof(PetscInt));
  localStats[5] = (PetscInt64)nrecv*(4*sizeof(PetscReal)+intWidth*sizeof(PetscInt));
  PetscCall(PetscTime(&after));
  PetscReal times[2] = {(PetscReal)communication,(PetscReal)(after-started)}, maximum[2];
  PetscCallMPI(MPI_Allreduce(localStats,globalStats,6,MPIU_INT64,MPI_SUM,comm));
  PetscCallMPI(MPI_Allreduce(times,maximum,2,MPIU_REAL,MPI_MAX,comm));
  // Logical allgather/count payload excludes self-copies and MPI algorithms.
  // Timed communication excludes the two statistics-reduction collectives.
  const PetscInt64 bboxBytes = (PetscInt64)size*(size-1)*6*sizeof(PetscReal);
  const PetscInt64 countBytes = (PetscInt64)size*(size-1)*sizeof(PetscMPIInt);
  PetscCall(PetscPrintf(comm,"BENCH transfer_remote moved_vertices=%" PetscInt64_FMT " queries=%" PetscInt64_FMT " repaired=%" PetscInt64_FMT " unresolved=%" PetscInt64_FMT " request_bytes=%" PetscInt64_FMT " response_bytes=%" PetscInt64_FMT " bytes=%" PetscInt64_FMT " bbox_logical_bytes=%" PetscInt64_FMT " counts_logical_bytes=%" PetscInt64_FMT " comm_max_seconds=%.9g total_max_seconds=%.9g bbox_ranks=%d\n",globalStats[0],globalStats[1],globalStats[2],globalStats[3],globalStats[4],globalStats[5],globalStats[4]+globalStats[5],bboxBytes,countBytes,(double)maximum[0],(double)maximum[1],(int)size));
  PetscFunctionReturn(PETSC_SUCCESS);
}
