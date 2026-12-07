/* Tiny collective regression probe: rank zero owns one TET4 and has no
   queries; rank one has no cells and requests one exact and one outside point.
   Compile with mesh_transfer_remote.cxx and run with exactly two MPI ranks in
   a scheduler allocation. No input files or external mesh generators needed. */
#include "../src/fem/mesh_transfer_remote.hxx"
#include <petscdmplex.h>
#include <algorithm>
#include <vector>

static PetscErrorCode Probe()
{
  MPI_Comm comm = PETSC_COMM_WORLD;
  PetscMPIInt rank, ranks;
  DM coarse, search;
  PetscSection section;
  PetscInt pStart,pEnd,vStart,vEnd,cStart,cEnd,searchStart,searchEnd;
  const PetscInt cell[4] = {0,1,2,3};
  const PetscReal xyz[12] = {0,0,0, 1,0,0, 0,1,0, 0,0,1};
  const PetscInt constraint[1] = {0};
  PetscOptions options;
  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(comm,&rank));
  PetscCallMPI(MPI_Comm_size(comm,&ranks));
  PetscCheck(ranks == 2,comm,PETSC_ERR_ARG_SIZ,"Run the remote-support probe with exactly two ranks");
  PetscCall(DMPlexCreateFromCellListPetsc(comm,3,1,4,4,PETSC_FALSE,cell,3,xyz,&coarse));
  PetscCall(DMPlexGetChart(coarse,&pStart,&pEnd));
  PetscCall(DMPlexGetDepthStratum(coarse,0,&vStart,&vEnd));
  PetscCall(DMPlexGetHeightStratum(coarse,0,&cStart,&cEnd));
  PetscCall(DMSetNumFields(coarse,2));
  PetscCall(PetscSectionCreate(comm,&section));
  PetscCall(PetscSectionSetNumFields(section,2));
  PetscCall(PetscSectionSetFieldComponents(section,0,3));
  PetscCall(PetscSectionSetFieldComponents(section,1,1));
  PetscCall(PetscSectionSetChart(section,pStart,pEnd));
  for (PetscInt v=vStart;v<vEnd;++v) {
    PetscCall(PetscSectionSetDof(section,v,4));
    PetscCall(PetscSectionSetFieldDof(section,v,0,3));
    PetscCall(PetscSectionSetFieldDof(section,v,1,1));
  }
  if (!rank) {
    PetscCall(PetscSectionSetConstraintDof(section,vStart,1));
    PetscCall(PetscSectionSetFieldConstraintDof(section,vStart,0,1));
  }
  PetscCall(PetscSectionSetUp(section));
  if (!rank) {
    PetscCall(PetscSectionSetConstraintIndices(section,vStart,constraint));
    PetscCall(PetscSectionSetFieldConstraintIndices(section,vStart,0,constraint));
  }
  PetscCall(DMSetLocalSection(coarse,section));
  PetscCall(PetscSectionDestroy(&section));
  PetscCall(DMPlexCreateFromCellListPetsc(PETSC_COMM_SELF,3,rank ? 0:1,rank ? 0:4,4,PETSC_FALSE,cell,3,xyz,&search));
  PetscCall(PetscOptionsCreate(&options));
  PetscCall(PetscOptionsSetValue(options,"-dm_plex_hash_location","true"));
  PetscCall(PetscObjectSetOptions((PetscObject)search,options));
  PetscCall(DMSetFromOptions(search));
  PetscCall(PetscObjectSetOptions((PetscObject)search,NULL));
  PetscCall(PetscOptionsDestroy(&options));
  PetscCall(DMPlexGetHeightStratum(search,0,&searchStart,&searchEnd));
  std::vector<MeshP1Support> support(rank ? 2:0);
  std::vector<PetscReal> original;
  if (rank) {
    original = {.25,.125,.125, 2,2,2};
    for (auto& s:support) {
      s.weights[0]=.7; s.weights[1]=.1; s.weights[2]=.1; s.weights[3]=.1;
      s.columns.assign(16,777); s.displacement=8; s.sourceRank=1; s.sourceCell=-7;
    }
  }
  const std::vector<PetscInt> components = {3,1};
  PetscCall(MeshResolveRemoteSupports(coarse,search,cStart,searchStart,original,components,1.e-12,support));
  if (rank) {
    const PetscReal expected[4] = {.5,.25,.125,.125};
    PetscCheck(support[0].sourceRank == 0 && support[0].sourceCell == 0 && support[0].displacement == 0,comm,PETSC_ERR_PLIB,"Exact support was not returned from the other rank");
    PetscCheck(support[0].columns.size() == 16,comm,PETSC_ERR_PLIB,"Wrong column count");
    for (PetscInt k=0;k<4;++k) PetscCheck(PetscAbsReal(support[0].weights[k]-expected[k]) < 1.e-13,comm,PETSC_ERR_PLIB,"Wrong physical TET4 weight");
    PetscCheck(support[0].columns[0] == -1,comm,PETSC_ERR_PLIB,"Essential velocity component must have column -1");
    for (PetscInt j=1;j<16;++j) PetscCheck(support[0].columns[j] == j-1,comm,PETSC_ERR_PLIB,"Wrong nonlocal global column after the constrained component");
    PetscCheck(support[1].sourceRank == 1 && support[1].sourceCell == -7 && support[1].displacement == 8,comm,PETSC_ERR_PLIB,"Outside candidate was overwritten");
    for (PetscInt j=0;j<16;++j) PetscCheck(support[1].columns[j] == 777,comm,PETSC_ERR_PLIB,"Outside columns changed");
    PetscCheck(support[1].weights[0] == .7 && support[1].weights[1] == .1 && support[1].weights[2] == .1 && support[1].weights[3] == .1,comm,PETSC_ERR_PLIB,"Outside weights changed");
  }
  // A second fully empty collective must also complete without MPI hangs.
  support.clear(); original.clear();
  PetscCall(MeshResolveRemoteSupports(coarse,search,cStart,searchStart,original,components,1.e-12,support));
  PetscCall(PetscPrintf(comm,"DDCONF_REMOTE_PROBE passed=1 ranks=2 empty_source_queries=1 empty_target_mesh=1 constrained_column=1 nonlocal_columns=1 outside_preserved=1 empty_collective=1\n"));
  PetscCall(DMDestroy(&search));
  PetscCall(DMDestroy(&coarse));
  PetscFunctionReturn(PETSC_SUCCESS);
}

int main(int argc,char **argv)
{
  PetscCall(PetscInitialize(&argc,&argv,NULL,NULL));
  PetscCall(Probe());
  PetscCall(PetscFinalize());
  return 0;
}
