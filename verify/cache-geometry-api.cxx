// PETSc API regression. Run inside the coordinated small allocation, not at 37M.
#include <petscdmplex.h>
#include <cmath>
#include <limits>

struct Counts {PetscInt checked=0,positive=0,zero=0,negative=0,nonfinite=0,nullZero=0;};

static PetscErrorCode Check(DM dm,const char name[],Counts *stats)
{
  PetscInt cStart,cEnd;
  PetscFunctionBeginUser;
  PetscCall(DMPlexGetHeightStratum(dm,0,&cStart,&cEnd));
  PetscCheck(cEnd-cStart<=20000,PETSC_COMM_WORLD,PETSC_ERR_ARG_OUTOFRANGE,"API fixture is limited to small meshes");
  for(PetscInt cell=cStart;cell<cEnd;++cell) {
    PetscReal withoutJ=-123.,detJ=std::numeric_limits<PetscReal>::quiet_NaN(),J[9];
    PetscCall(DMPlexComputeCellGeometryFEM(dm,cell,NULL,NULL,NULL,NULL,&withoutJ));
    PetscCall(DMPlexComputeCellGeometryFEM(dm,cell,NULL,NULL,J,NULL,&detJ));
    ++stats->checked;stats->nullZero+=withoutJ==0;
    if(PetscIsInfOrNanReal(detJ))++stats->nonfinite;
    else if(detJ>0)++stats->positive;
    else if(detJ<0)++stats->negative;
    else ++stats->zero;
    if(!PetscIsInfOrNanReal(detJ)) {
      PetscBool isDG;PetscInt count;
      const PetscScalar *array;PetscScalar *coordinates;
      PetscCall(DMPlexGetCellCoordinates(dm,cell,&isDG,&count,&array,&coordinates));
      PetscCheck(count==12,PETSC_COMM_SELF,PETSC_ERR_SUP,"Fixture supports TET4 coordinates only");
      PetscReal a[3],b[3],c[3];
      for(int d=0;d<3;++d) {a[d]=PetscRealPart(coordinates[3+d]-coordinates[d]);b[d]=PetscRealPart(coordinates[6+d]-coordinates[d]);c[d]=PetscRealPart(coordinates[9+d]-coordinates[d]);}
      const PetscReal ordered=a[0]*(b[1]*c[2]-b[2]*c[1])-a[1]*(b[0]*c[2]-b[2]*c[0])+a[2]*(b[0]*c[1]-b[1]*c[0]);
      // PETSc's outward-normal reference swaps coordinate columns 1 and 2.
      const PetscReal expected=-ordered/8.;
      PetscCheck(PetscAbsReal(detJ-expected)<=1.e-12*PetscMax(PetscAbsReal(expected),PETSC_SMALL),PETSC_COMM_SELF,PETSC_ERR_PLIB,"API J determinant disagrees with actual DM ordered coordinates");
      PetscCall(DMPlexRestoreCellCoordinates(dm,cell,&isDG,&count,&array,&coordinates));
    }
  }
  PetscCall(PetscPrintf(PETSC_COMM_WORLD,"CACHE_GEOMETRY_API case=%s checked=%" PetscInt_FMT " positive=%" PetscInt_FMT " zero=%" PetscInt_FMT " negative=%" PetscInt_FMT " nonfinite=%" PetscInt_FMT " null_J_zero=%" PetscInt_FMT "\n",name,stats->checked,stats->positive,stats->zero,stats->negative,stats->nonfinite,stats->nullZero));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode Run()
{
  PetscMPIInt ranks;
  PetscFunctionBeginUser;
  PetscCallMPI(MPI_Comm_size(PETSC_COMM_WORLD,&ranks));
  PetscCheck(ranks==1,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONG,"API fixture uses one rank; reader ownership is separately checked by full stream validation");
  for(int mode=0;mode<4;++mode) {
    PetscInt corners[4]={0,2,1,3};
    PetscReal xyz[12]={0,0,0,1,0,0,0,1,0,0,0,1};
    if(mode==1) {corners[1]=1;corners[2]=2;}
    if(mode==2)xyz[11]=0;
    if(mode==3)xyz[11]=std::numeric_limits<PetscReal>::quiet_NaN();
    DM dm;Counts counts;
    PetscCall(DMPlexCreateFromCellListPetsc(PETSC_COMM_WORLD,3,1,4,4,PETSC_TRUE,corners,3,xyz,&dm));
    const char *name[] = {"positive","inverted","zero","nonfinite"};
    PetscCall(Check(dm,name[mode],&counts));
    PetscCheck(counts.checked==1 && counts.nullZero==1 && (mode==0?counts.positive:mode==1?counts.negative:mode==2?counts.zero:counts.nonfinite)==1,PETSC_COMM_WORLD,PETSC_ERR_PLIB,"Synthetic geometry classification failed");
    PetscCall(DMDestroy(&dm));
  }
  char input[PETSC_MAX_PATH_LEN]="";
  PetscCall(PetscOptionsGetString(NULL,NULL,"-geometry_input",input,sizeof(input),NULL));
  if(input[0]) {
    DM dm;Counts counts;
    PetscCall(DMPlexCreateFromFile(PETSC_COMM_WORLD,input,NULL,PETSC_TRUE,&dm));
    PetscCall(Check(dm,"source_all_cells",&counts));
    PetscCheck(counts.checked>0 && counts.positive==counts.checked && counts.zero==0 && counts.negative==0 && counts.nonfinite==0,PETSC_COMM_WORLD,PETSC_ERR_ARG_WRONG,"Source contains an invalid full-J cell determinant");
    PetscCall(DMDestroy(&dm));
  }
  PetscCall(PetscPrintf(PETSC_COMM_WORLD,"CACHE_GEOMETRY_API passed=1\n"));
  PetscFunctionReturn(PETSC_SUCCESS);
}

int main(int argc,char **argv)
{
  PetscErrorCode error=PetscInitialize(&argc,&argv,NULL,NULL);
  if(error)return int(error);
  error=Run();
  if(error)return int(error);
  return int(PetscFinalize());
}
