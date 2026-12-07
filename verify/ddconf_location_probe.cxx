/* Partial-hit exact-location regression: bbox candidates interleave misses
   with late hits. NONE is diagnostic only; its behavior may change in PETSc. */
#include <petscdmplex.h>
#include <petscsf.h>

struct LocationResult {
  PetscInt reported, usable;
  PetscBool hits[4];
  PetscReal maxCoordinateChange;
};

static PetscErrorCode Locate(DM dm,DMPointLocationType mode,LocationResult *result)
{
  /* All points lie in the tetrahedron's bbox; only query 1 and query 3 lie
     inside the tetrahedron. Thus bbox filtering cannot remove the holes. */
  const PetscReal points[12]={.8,.8,.8, .1,.2,.1, .7,.7,.7, .2,.1,.2};
  Vec queries;
  PetscScalar *array;
  const PetscScalar *read;
  PetscSF sf=NULL;
  const PetscInt *local;
  const PetscSFNode *cells;
  PetscFunctionBegin;
  result->usable=0; result->maxCoordinateChange=0;
  for(PetscInt j=0;j<4;++j)result->hits[j]=PETSC_FALSE;
  PetscCall(VecCreateSeq(PETSC_COMM_SELF,12,&queries));
  PetscCall(VecSetBlockSize(queries,3));
  PetscCall(VecGetArray(queries,&array));
  for(PetscInt i=0;i<12;++i)array[i]=points[i];
  PetscCall(VecRestoreArray(queries,&array));
  PetscCall(DMLocatePoints(dm,queries,mode,&sf));
  PetscCall(PetscSFGetGraph(sf,NULL,&result->reported,&local,&cells));
  PetscCall(PetscPrintf(PETSC_COMM_SELF,"LOCATION_MODE mode=%s reported=%" PetscInt_FMT " ilocal=%s\n",mode==DM_POINTLOCATION_NONE?"NONE":"REMOVE",result->reported,local?"explicit":"NULL"));
  for(PetscInt i=0;i<result->reported;++i){
    const PetscInt query=local?local[i]:i;
    PetscCheck(query>=0&&query<4,PETSC_COMM_SELF,PETSC_ERR_PLIB,"Invalid location query index");
    PetscCall(PetscPrintf(PETSC_COMM_SELF,"LOCATION_EDGE query=%" PetscInt_FMT " cell=%" PetscInt_FMT "\n",query,cells[i].index));
    if(cells[i].index>=0){++result->usable;result->hits[query]=PETSC_TRUE;}
  }
  PetscCall(VecGetArrayRead(queries,&read));
  for(PetscInt i=0;i<12;++i)result->maxCoordinateChange=PetscMax(result->maxCoordinateChange,PetscAbsScalar(read[i]-points[i]));
  PetscCall(VecRestoreArrayRead(queries,&read));
  PetscCall(PetscSFDestroy(&sf));
  PetscCall(VecDestroy(&queries));
  PetscFunctionReturn(PETSC_SUCCESS);
}

int main(int argc,char **argv)
{
  PetscCall(PetscInitialize(&argc,&argv,NULL,NULL));
  const PetscInt cell[4]={0,1,2,3};
  const PetscReal xyz[12]={0,0,0,1,0,0,0,1,0,0,0,1};
  DM dm;
  LocationResult none,remove;
  PetscCall(DMPlexCreateFromCellListPetsc(PETSC_COMM_SELF,3,1,4,4,PETSC_FALSE,cell,3,xyz,&dm));
  PetscCall(DMSetFromOptions(dm));
  PetscCall(Locate(dm,DM_POINTLOCATION_NONE,&none));
  PetscCall(Locate(dm,DM_POINTLOCATION_REMOVE,&remove));
  PetscCheck(remove.usable==2&&!remove.hits[0]&&remove.hits[1]&&!remove.hits[2]&&remove.hits[3],PETSC_COMM_SELF,PETSC_ERR_PLIB,"Exact REMOVE did not preserve the interleaved late hits");
  PetscCheck(remove.maxCoordinateChange==0,PETSC_COMM_SELF,PETSC_ERR_PLIB,"Exact REMOVE changed original query coordinates");
  /* Do not assert that NONE must remain broken on a future PETSc release. */
  PetscCall(PetscPrintf(PETSC_COMM_SELF,"DDCONF_LOCATION_PROBE passed=1 queries=4 exact_true=2 none_usable=%" PetscInt_FMT " remove_usable=%" PetscInt_FMT " remove_late_hit=%d remove_coordinate_change=%.17g\n",none.usable,remove.usable,(int)remove.hits[3],(double)remove.maxCoordinateChange));
  PetscCall(DMDestroy(&dm));
  PetscCall(PetscFinalize());
  return 0;
}
