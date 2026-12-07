#include "mesh_transfer.hxx"
#include "mesh_transfer_remote.hxx"
#include "mesh_transfer_point_export.hxx"

#include <petscdmplex.h>
#include <petscds.h>
#include <petscfe.h>
#include <petscsf.h>
#include <algorithm>
#include <vector>

static PetscErrorCode MeshHasVertexP1(DM dm, PetscBool *supported)
{
  PetscInt dim, fields, start, end, vStart, vEnd;
  PetscSection section;
  PetscBool local = PETSC_TRUE;
  PetscFunctionBegin;
  PetscCall(DMGetDimension(dm,&dim));
  PetscCall(DMGetNumFields(dm,&fields));
  PetscCall(DMGetLocalSection(dm,&section));
  PetscCall(PetscSectionGetChart(section,&start,&end));
  PetscCall(DMPlexGetDepthStratum(dm,0,&vStart,&vEnd));
  local = (PetscBool)(dim == 3 && fields > 0);
  for (PetscInt f=0;f<fields;++f) {
    PetscObject object;
    PetscClassId id;
    PetscSpace space;
    PetscInt degree, components;
    PetscCall(DMGetField(dm,f,NULL,&object));
    PetscCall(PetscObjectGetClassId(object,&id));
    if (id != PETSCFE_CLASSID) { local = PETSC_FALSE; continue; }
    PetscCall(PetscFEGetBasisSpace((PetscFE)object,&space));
    PetscCall(PetscSpaceGetDegree(space,&degree,NULL));
    PetscCall(PetscFEGetNumComponents((PetscFE)object,&components));
    if (degree != 1) local = PETSC_FALSE;
    for (PetscInt p=start;p<end;++p) {
      PetscInt dof;
      PetscCall(PetscSectionGetFieldDof(section,p,f,&dof));
      if (dof != ((p >= vStart && p < vEnd) ? components : 0)) local = PETSC_FALSE;
    }
  }
  PetscInt cStart, cEnd;
  PetscCall(DMPlexGetHeightStratum(dm,0,&cStart,&cEnd));
  for (PetscInt c=cStart;c<cEnd;++c) {
    DMPolytopeType type;
    PetscCall(DMPlexGetCellType(dm,c,&type));
    if (type != DM_POLYTOPE_TETRAHEDRON) local = PETSC_FALSE;
  }
  PetscCallMPI(MPIU_Allreduce(&local,supported,1,MPIU_BOOL,MPI_LAND,PetscObjectComm((PetscObject)dm)));
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Return a free component's global index, including ghost columns. Local
   constraint indices refer to components before essential DOFs are removed. */
static PetscErrorCode MeshVertexComponent(DM dm, PetscSection local, PetscInt vertex, PetscInt field, PetscInt component, PetscInt *index)
{
  PetscInt count, offset, before = 0;
  const PetscInt *constraints = NULL;
  PetscFunctionBegin;
  *index = -1;
  PetscCall(PetscSectionGetFieldConstraintDof(local,vertex,field,&count));
  if (count) PetscCall(PetscSectionGetFieldConstraintIndices(local,vertex,field,&constraints));
  for (PetscInt i=0;i<count;++i) {
    if (constraints[i] == component) PetscFunctionReturn(PETSC_SUCCESS);
    if (constraints[i] < component) ++before;
  }
  PetscCall(DMPlexGetPointGlobalField(dm,vertex,field,&offset,NULL));
  if (offset < 0) offset = -(offset+1);
  *index = offset + component - before;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscReal MeshTriple(const PetscReal a[], const PetscReal b[], const PetscReal c[])
{
  return a[0]*(b[1]*c[2]-b[2]*c[1]) + a[1]*(b[2]*c[0]-b[0]*c[2]) + a[2]*(b[0]*c[1]-b[1]*c[0]);
}

/* PETSc's distributed DMPlex hash intentionally skips point-SF leaf cells.
   Build a geometry-only COMM_SELF search mesh containing all local cells,
   including halo cells. Keep the original DM for DOF numbering and BCs. This
   does not alter either mesh's SF, discretization, partition or global section. */
static PetscErrorCode MeshCreateLocalSearch(DM coarse, DM *search, PetscInt *originalStart, PetscInt *searchStart)
{
  PetscInt cStart, cEnd, vStart, vEnd, searchEnd;
  DM coordinateDM;
  Vec coordinates;
  const PetscScalar *array;
  PetscOptions options;
  PetscFunctionBegin;
  PetscCall(DMPlexGetHeightStratum(coarse,0,&cStart,&cEnd));
  PetscCall(DMPlexGetDepthStratum(coarse,0,&vStart,&vEnd));
  PetscCall(DMGetCoordinateDM(coarse,&coordinateDM));
  PetscCall(DMGetCoordinatesLocal(coarse,&coordinates));
  PetscCall(VecGetArrayRead(coordinates,&array));
  std::vector<PetscInt> cells(4*(cEnd-cStart));
  std::vector<PetscReal> xyz(3*(vEnd-vStart));
  for (PetscInt v=vStart;v<vEnd;++v) {
    const PetscScalar *x;
    PetscCall(DMPlexPointLocalRead(coordinateDM,v,array,&x));
    for (PetscInt d=0;d<3;++d) xyz[3*(v-vStart)+d] = PetscRealPart(x[d]);
  }
  PetscCall(VecRestoreArrayRead(coordinates,&array));
  for (PetscInt c=cStart;c<cEnd;++c) {
    PetscInt size, *closure = NULL, count = 0;
    PetscCall(DMPlexGetTransitiveClosure(coarse,c,PETSC_TRUE,&size,&closure));
    for (PetscInt i=0;i<2*size;i+=2) if (closure[i] >= vStart && closure[i] < vEnd) {
      PetscCheck(count < 4,PETSC_COMM_SELF,PETSC_ERR_SUP,"Local search requires TET4 cells");
      cells[4*(c-cStart)+count++] = closure[i]-vStart;
    }
    PetscCall(DMPlexRestoreTransitiveClosure(coarse,c,PETSC_TRUE,&size,&closure));
    PetscCheck(count == 4,PETSC_COMM_SELF,PETSC_ERR_SUP,"Local search cell is not TET4");
  }
  PetscCall(DMPlexCreateFromCellListPetsc(PETSC_COMM_SELF,3,cEnd-cStart,vEnd-vStart,4,PETSC_FALSE,cells.data(),3,xyz.data(),search));
  PetscCall(PetscOptionsCreate(&options));
  PetscCall(PetscOptionsSetValue(options,"-dm_plex_hash_location","true"));
  PetscCall(PetscObjectSetOptions((PetscObject)*search,options));
  PetscCall(DMSetFromOptions(*search));
  PetscCall(PetscObjectSetOptions((PetscObject)*search,NULL));
  PetscCall(PetscOptionsDestroy(&options));
  PetscCall(DMPlexGetHeightStratum(*search,0,searchStart,&searchEnd));
  PetscCheck(searchEnd-*searchStart == cEnd-cStart,PETSC_COMM_SELF,PETSC_ERR_PLIB,"Local search changed the cell count");
  *originalStart = cStart;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode MeshCreateVertexInterpolation(DM coarse, DM fine, Mat *interpolation, Vec *scaling)
{
  MPI_Comm comm = PetscObjectComm((PetscObject)fine);
  PetscSection coarseSection, fineSection, coarseGlobal, fineGlobal;
  DM coarseCoordsDM, fineCoordsDM, search;
  Vec coarseCoords, fineCoords, points;
  const PetscScalar *coarseArray, *fineArray, *pointArray;
  PetscInt fields, vStart, vEnd, coarseVStart, coarseVEnd, localRows, localCols;
  PetscInt numFound, fineOwned = 0, snapped = 0, totalOwned, totalSnapped;
  PetscInt originalStart, searchStart, localCoarseEnd, dofsPerVertex = 0;
  PetscMPIInt rank;
  PetscReal maxSnap = 0, globalMaxSnap, minWeight = 1, globalMinWeight;
  PetscSF cellSF = NULL;
  const PetscSFNode *cells;
  const PetscInt *leaves;
  std::vector<PetscInt> vertices, located, components;
  std::vector<PetscReal> originalXYZ;
  std::vector<MeshP1Support> supports;
  mesh_transfer_point_export::Config pointExport;
  MeshP1SearchDiagnostics pointSearch;
  PetscFunctionBegin;
  PetscCall(mesh_transfer_point_export::Read(fine,pointExport));
  PetscCall(DMGetNumFields(fine,&fields));
  PetscCallMPI(MPI_Comm_rank(comm,&rank));
  PetscCall(DMGetLocalSection(coarse,&coarseSection));
  PetscCall(DMGetLocalSection(fine,&fineSection));
  PetscCall(DMGetGlobalSection(coarse,&coarseGlobal));
  PetscCall(DMGetGlobalSection(fine,&fineGlobal));
  PetscCall(PetscSectionGetConstrainedStorageSize(fineGlobal,&localRows));
  PetscCall(PetscSectionGetConstrainedStorageSize(coarseGlobal,&localCols));
  PetscCall(DMGetCoordinateDM(coarse,&coarseCoordsDM));
  PetscCall(DMGetCoordinateDM(fine,&fineCoordsDM));
  PetscCall(DMGetCoordinatesLocal(coarse,&coarseCoords));
  PetscCall(DMGetCoordinatesLocal(fine,&fineCoords));
  PetscCall(VecGetArrayRead(coarseCoords,&coarseArray));
  PetscCall(VecGetArrayRead(fineCoords,&fineArray));
  PetscCall(DMPlexGetDepthStratum(fine,0,&vStart,&vEnd));
  PetscCall(DMPlexGetDepthStratum(coarse,0,&coarseVStart,&coarseVEnd));
  components.resize(fields);
  for (PetscInt f=0;f<fields;++f) {
    PetscObject object, coarseObject;
    PetscInt coarseComponents;
    PetscCall(DMGetField(fine,f,NULL,&object));
    PetscCall(DMGetField(coarse,f,NULL,&coarseObject));
    PetscCall(PetscFEGetNumComponents((PetscFE)object,&components[f]));
    PetscCall(PetscFEGetNumComponents((PetscFE)coarseObject,&coarseComponents));
    PetscCheck(coarseComponents == components[f],comm,PETSC_ERR_ARG_INCOMP,"Coarse/fine field component counts differ");
    dofsPerVertex += components[f];
  }
  for (PetscInt v=vStart;v<vEnd;++v) {
    PetscInt start, end;
    PetscCall(DMPlexGetPointGlobal(fine,v,&start,&end));
    if (start >= 0 && end > start) vertices.push_back(v);
  }
  fineOwned = (PetscInt)vertices.size();
  PetscCall(mesh_transfer_point_export::Preflight(fine,pointExport,fineOwned,components));
  supports.resize(fineOwned);
  originalXYZ.resize(3*fineOwned);
  PetscCall(VecCreateSeq(PETSC_COMM_SELF,3*fineOwned,&points));
  PetscCall(VecSetBlockSize(points,3));
  PetscScalar *pointWrite;
  PetscCall(VecGetArray(points,&pointWrite));
  for (PetscInt i=0;i<fineOwned;++i) {
    const PetscScalar *x;
    PetscCall(DMPlexPointLocalRead(fineCoordsDM,vertices[i],fineArray,&x));
    PetscCheck(x,PETSC_COMM_SELF,PETSC_ERR_ARG_WRONGSTATE,"Missing fine vertex coordinates");
    for (PetscInt d=0;d<3;++d) pointWrite[3*i+d] = originalXYZ[3*i+d] = PetscRealPart(x[d]);
    supports[i].columns.assign(4*dofsPerVertex,-1);
    supports[i].displacement = PETSC_MAX_REAL;
    supports[i].sourceRank = -1;
    supports[i].sourceCell = -1;
    for (PetscInt k=0;k<4;++k) supports[i].weights[k] = 0;
  }
  PetscCall(VecRestoreArray(points,&pointWrite));
  PetscCall(MeshCreateLocalSearch(coarse,&search,&originalStart,&searchStart));
  PetscCall(DMPlexGetHeightStratum(coarse,0,NULL,&localCoarseEnd));
  located.assign(fineOwned,-1);
  if (localCoarseEnd > originalStart && fineOwned) {
    PetscCall(DMLocatePoints(search,points,DM_POINTLOCATION_NEAREST,&cellSF));
    PetscCall(PetscSFGetGraph(cellSF,NULL,&numFound,&leaves,&cells));
    PetscCheck(numFound == fineOwned,PETSC_COMM_SELF,PETSC_ERR_ARG_OUTOFRANGE,"P1 transfer located %" PetscInt_FMT " of %" PetscInt_FMT " owned vertices",numFound,fineOwned);
    for (PetscInt i=0;i<numFound;++i) {
      const PetscInt point = leaves ? leaves[i] : i;
      PetscCheck(point >= 0 && point < fineOwned,PETSC_COMM_SELF,PETSC_ERR_PLIB,"Invalid point-location leaf");
      located[point] = cells[i].index < 0 ? -1 : originalStart + cells[i].index-searchStart;
    }
  }
  PetscCall(MatCreate(comm,interpolation));
  PetscCall(MatSetSizes(*interpolation,localRows,localCols,PETSC_DETERMINE,PETSC_DETERMINE));
  PetscCall(MatSetType(*interpolation,MATAIJ));
  PetscCall(MatSeqAIJSetPreallocation(*interpolation,4,NULL));
  PetscCall(MatMPIAIJSetPreallocation(*interpolation,4,NULL,4,NULL));
  PetscCall(MatSetOption(*interpolation,MAT_NO_OFF_PROC_ENTRIES,PETSC_TRUE));
  PetscCall(VecGetArrayRead(points,&pointArray));
  for (PetscInt i=0;i<fineOwned;++i) {
    PetscInt size, *closure = NULL, coarseVertices[4], count = 0;
    const PetscScalar *fineX;
    PetscReal x[4][3], edge[3][3], relative[3], weight[4], longest = 0, displacement = 0;
    if (located[i] < 0) continue; /* The collective exact search can supply a remote cell. */
    PetscCall(DMPlexPointLocalRead(fineCoordsDM,vertices[i],fineArray,&fineX));
    for (PetscInt d=0;d<3;++d) displacement += PetscSqr(PetscRealPart(pointArray[3*i+d]-fineX[d]));
    supports[i].displacement = PetscSqrtReal(displacement);
    supports[i].sourceRank = rank;
    supports[i].sourceCell = located[i];
    PetscCall(DMPlexGetTransitiveClosure(coarse,located[i],PETSC_TRUE,&size,&closure));
    for (PetscInt k=0;k<2*size;k+=2) if (closure[k] >= coarseVStart && closure[k] < coarseVEnd) {
      const PetscScalar *coord;
      PetscCheck(count < 4,PETSC_COMM_SELF,PETSC_ERR_ARG_WRONG,"P1 transfer requires TET4 cells");
      coarseVertices[count] = closure[k];
      PetscCall(DMPlexPointLocalRead(coarseCoordsDM,closure[k],coarseArray,&coord));
      for (PetscInt d=0;d<3;++d) x[count][d] = PetscRealPart(coord[d]);
      ++count;
    }
    PetscCall(DMPlexRestoreTransitiveClosure(coarse,located[i],PETSC_TRUE,&size,&closure));
    PetscCheck(count == 4,PETSC_COMM_SELF,PETSC_ERR_ARG_WRONG,"P1 transfer cell has %" PetscInt_FMT " vertices",count);
    for (PetscInt k=0;k<3;++k) for (PetscInt d=0;d<3;++d) edge[k][d] = x[k+1][d]-x[0][d];
    for (PetscInt d=0;d<3;++d) relative[d] = PetscRealPart(pointArray[3*i+d])-x[0][d];
    for (PetscInt a=0;a<4;++a) for (PetscInt b=a+1;b<4;++b) {
      PetscReal distance = 0;
      for (PetscInt d=0;d<3;++d) distance += PetscSqr(x[a][d]-x[b][d]);
      longest = PetscMax(longest,PetscSqrtReal(distance));
    }
    const PetscReal det = MeshTriple(edge[0],edge[1],edge[2]);
    PetscCheck(PetscAbsReal(det) > 100*PETSC_MACHINE_EPSILON*longest*longest*longest,PETSC_COMM_SELF,PETSC_ERR_ARG_OUTOFRANGE,"Degenerate coarse TET4 in P1 transfer");
    weight[1] = MeshTriple(relative,edge[1],edge[2])/det;
    weight[2] = MeshTriple(edge[0],relative,edge[2])/det;
    weight[3] = MeshTriple(edge[0],edge[1],relative)/det;
    weight[0] = 1-weight[1]-weight[2]-weight[3];
    for (PetscInt k=0;k<4;++k) supports[i].weights[k] = weight[k];
    PetscInt flat = 0;
    for (PetscInt f=0;f<fields;++f) for (PetscInt c=0;c<components[f];++c,++flat) {
      for (PetscInt k=0;k<4;++k) {
        PetscCall(MeshVertexComponent(coarse,coarseSection,coarseVertices[k],f,c,&supports[i].columns[k*dofsPerVertex+flat]));
      }
    }
  }
  PetscCall(VecRestoreArrayRead(points,&pointArray));
  PetscCall(VecRestoreArrayRead(coarseCoords,&coarseArray));
  PetscCall(VecRestoreArrayRead(fineCoords,&fineArray));
  PetscCall(MeshResolveRemoteSupports(coarse,search,originalStart,searchStart,originalXYZ,components,1.e-12,supports,pointExport.enabled ? &pointSearch : NULL));
  for (PetscInt i=0;i<fineOwned;++i) {
    PetscCheck(supports[i].sourceRank >= 0,comm,PETSC_ERR_ARG_OUTOFRANGE,"P1 transfer could not find any coarse support for an owned vertex");
    maxSnap = PetscMax(maxSnap,supports[i].displacement);
    if (supports[i].displacement > 1.e-12) ++snapped;
    for (PetscInt k=0;k<4;++k) minWeight = PetscMin(minWeight,supports[i].weights[k]);
    PetscInt flat = 0;
    for (PetscInt f=0;f<fields;++f) for (PetscInt c=0;c<components[f];++c,++flat) {
      PetscInt row, columns[4];
      PetscScalar values[4];
      PetscCall(MeshVertexComponent(fine,fineSection,vertices[i],f,c,&row));
      if (row < 0) continue;
      for (PetscInt k=0;k<4;++k) {
        columns[k] = supports[i].columns[k*dofsPerVertex+flat];
        values[k] = supports[i].weights[k];
      }
      PetscCall(MatSetValues(*interpolation,1,&row,4,columns,values,INSERT_VALUES));
    }
  }
  PetscCall(PetscSFDestroy(&cellSF));
  PetscCall(VecDestroy(&points));
  PetscCall(DMDestroy(&search));
  PetscCall(MatAssemblyBegin(*interpolation,MAT_FINAL_ASSEMBLY));
  PetscCall(MatAssemblyEnd(*interpolation,MAT_FINAL_ASSEMBLY));
  if (pointExport.enabled) {
    const auto componentIndex = [&](PetscInt vertex,PetscInt field,PetscInt component,PetscInt *row) { return MeshVertexComponent(fine,fineSection,vertex,field,component,row); };
    PetscCall(mesh_transfer_point_export::Write(fine,*interpolation,fineSection,vertices,originalXYZ,supports,pointSearch,pointExport,componentIndex));
  }
  PetscCallMPI(MPIU_Allreduce(&fineOwned,&totalOwned,1,MPIU_INT,MPI_SUM,comm));
  PetscCallMPI(MPIU_Allreduce(&snapped,&totalSnapped,1,MPIU_INT,MPI_SUM,comm));
  PetscCallMPI(MPIU_Allreduce(&maxSnap,&globalMaxSnap,1,MPIU_REAL,MPI_MAX,comm));
  PetscCallMPI(MPIU_Allreduce(&minWeight,&globalMinWeight,1,MPIU_REAL,MPI_MIN,comm));
  PetscCheck(globalMinWeight >= -1.e-6,comm,PETSC_ERR_ARG_OUTOFRANGE,"P1 transfer location outside coarse tetrahedron: min weight=%g",(double)globalMinWeight);
  PetscCall(MatViewFromOptions(*interpolation,NULL,"-interp_mat_view"));
  if (scaling) PetscCall(DMCreateInterpolationScale(coarse,fine,*interpolation,scaling));
  PetscCall(PetscPrintf(comm,"BENCH transfer_assembly owner_rows=1 vertex_p1=1 owned_vertices=%" PetscInt_FMT " snapped_vertices=%" PetscInt_FMT " max_snap=%.17g min_weight=%.17g\n",totalOwned,totalSnapped,(double)globalMaxSnap,(double)globalMinWeight));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode MeshCreateInterpolation(DM coarse, DM fine, Mat *interpolation, Vec *scaling)
{
  PetscSection coarseGlobal, fineGlobal;
  PetscInt     localRows, localCols;
  PetscBool    ownerRows = PETSC_TRUE, regular, vertexP1 = PETSC_TRUE, coarseP1, fineP1;
  DM           parent;
  void        *context;

  PetscFunctionBegin;
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-mesh_transfer_owner_rows", &ownerRows, NULL));
  PetscCall(DMGetCoarseDM(fine, &parent));
  PetscCall(DMPlexGetRegularRefinement(fine, &regular));
  if (!ownerRows || coarse == fine || (regular && parent == coarse)) {
    PetscCall(DMCreateInterpolation(coarse, fine, interpolation, scaling));
    PetscCall(PetscPrintf(PetscObjectComm((PetscObject)fine), "BENCH transfer_assembly owner_rows=0 nested=%d\n", (int)(regular && parent == coarse)));
    PetscFunctionReturn(PETSC_SUCCESS);
  }

  PetscCall(PetscOptionsGetBool(NULL,NULL,"-mesh_transfer_p1_vertices",&vertexP1,NULL));
  PetscCall(MeshHasVertexP1(coarse,&coarseP1));
  PetscCall(MeshHasVertexP1(fine,&fineP1));
  if (vertexP1 && coarseP1 && fineP1) {
    PetscCall(MeshCreateVertexInterpolation(coarse,fine,interpolation,scaling));
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  PetscCheck(!vertexP1,PetscObjectComm((PetscObject)fine),PETSC_ERR_SUP,"Validated nonnested transfer currently requires vertex P1 fields on TET4 meshes; -mesh_transfer_p1_vertices false selects the unvalidated generic diagnostic path");

  PetscCall(DMGetGlobalSection(fine, &fineGlobal));
  PetscCall(DMGetGlobalSection(coarse, &coarseGlobal));
  PetscCall(PetscSectionGetConstrainedStorageSize(fineGlobal, &localRows));
  PetscCall(PetscSectionGetConstrainedStorageSize(coarseGlobal, &localCols));
  PetscCall(MatCreate(PetscObjectComm((PetscObject)fine), interpolation));
  PetscCall(MatSetSizes(*interpolation, localRows, localCols, PETSC_DETERMINE, PETSC_DETERMINE));
  PetscCall(MatSetType(*interpolation, MATAIJ));

  /* The generic interpolator traverses local cells, including halo cells.
     A halo-only vertex can lie outside this rank's coarse halo; its NEAREST
     location can then differ from the location used by the row owner.
     INSERT_VALUES on different coarse supports leaves their union in that row.
     Keep PETSc's FE evaluation and preallocation, but discard these off-rank
     row writes. Off-rank columns in an owned row are still retained. The
     owning rank must contain the coarse support of every owned fine dual point;
     location and reproduction checks remain necessary for that assumption. */
  PetscCall(MatSetOption(*interpolation, MAT_IGNORE_OFF_PROC_ENTRIES, PETSC_TRUE));
  PetscCall(DMGetApplicationContext(fine, &context));
  PetscCall(DMPlexComputeInterpolatorGeneral(coarse, fine, *interpolation, context));
  PetscCall(MatViewFromOptions(*interpolation, NULL, "-interp_mat_view"));
  if (scaling) PetscCall(DMCreateInterpolationScale(coarse, fine, *interpolation, scaling));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)fine), "BENCH transfer_assembly owner_rows=1 nested=0\n"));
  PetscFunctionReturn(PETSC_SUCCESS);
}
