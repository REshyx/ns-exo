/* Actual SELF ASM action proof. Not FEM, geometric-domain or coarse qualification.
   Link the new centerline/transfer/common objects, never the application main. */
#include "centerline_pc.hxx"
#include <cmath>

static PetscErrorCode Check(PetscInt kind)
{
  Mat J;
  Vec rhs,y;
  KSP ksp;
  PC original,shell;
  IS domain;
  BenchmarkCyclePC *ctx;
  const PetscScalar entries[16]={4,1,0,1,-1,3,1,0,0,-1,3,1,1,0,-1,3};
  PetscScalar B[4][4],expected[4][4],actual[4][4];
  PetscReal maximum=0.0,notTwice=0.0;
  const PetscInt all[4]={0,1,2,3};
  PetscFunctionBegin;
  PetscCall(MatCreateSeqAIJ(PETSC_COMM_SELF,4,4,4,NULL,&J));
  for(PetscInt i=0;i<4;++i)for(PetscInt j=0;j<4;++j)if(entries[4*i+j]!=0)PetscCall(MatSetValue(J,i,j,entries[4*i+j],INSERT_VALUES));
  PetscCall(MatAssemblyBegin(J,MAT_FINAL_ASSEMBLY)); PetscCall(MatAssemblyEnd(J,MAT_FINAL_ASSEMBLY));
  PetscCall(MatCreateVecs(J,&rhs,&y));
  PetscCall(KSPCreate(PETSC_COMM_SELF,&ksp)); PetscCall(KSPSetType(ksp,KSPPREONLY));
  PetscCall(KSPSetOperators(ksp,J,J)); PetscCall(KSPGetPC(ksp,&original));
  PetscCall(PCSetType(original,PCASM)); PetscCall(PCASMSetType(original,PC_ASM_RESTRICT));
  PetscCall(ISCreateGeneral(PETSC_COMM_SELF,4,all,PETSC_COPY_VALUES,&domain));
  PetscCall(PCASMSetLocalSubdomains(original,1,&domain,&domain));
  PetscCall(ISDestroy(&domain)); PetscCall(PCSetUp(original));
  {
    PetscInt n; KSP *sub;
    PetscCall(PCASMGetSubKSP(original,&n,NULL,&sub)); PetscCheck(n==1,PETSC_COMM_SELF,PETSC_ERR_PLIB,"Expected one explicit SELF domain");
    PC factor; PetscCall(KSPSetType(sub[0],KSPPREONLY)); PetscCall(KSPGetPC(sub[0],&factor));
    PetscCall(PCSetType(factor,PCILU)); PetscCall(PCFactorSetLevels(factor,0));
  }
  PetscCall(PCSetUpOnBlocks(original));
  for(PetscInt column=0;column<4;++column){
    const PetscScalar *array;
    PetscCall(VecZeroEntries(rhs)); PetscCall(VecSetValue(rhs,column,1.0,INSERT_VALUES)); PetscCall(VecAssemblyBegin(rhs)); PetscCall(VecAssemblyEnd(rhs));
    PetscCall(PCApply(original,rhs,y)); PetscCall(VecGetArrayRead(y,&array));
    for(PetscInt row=0;row<4;++row)B[row][column]=array[row];
    PetscCall(VecRestoreArrayRead(y,&array));
  }
  for(PetscInt i=0;i<4;++i)for(PetscInt j=0;j<4;++j){
    PetscScalar BJB=0.0;
    for(PetscInt a=0;a<4;++a)for(PetscInt b=0;b<4;++b)BJB+=B[i][a]*entries[4*a+b]*B[b][j];
    expected[i][j]=kind==0 ? B[i][j] : 2.0*B[i][j]-BJB;
    notTwice=PetscMax(notTwice,PetscAbsScalar(expected[i][j]-2.0*B[i][j]));
  }
  PetscCall(BenchmarkCycleAttach(ksp,NULL,kind,&ctx));
  PetscCall(KSPGetPC(ksp,&shell));
  {
    PC local = NULL;
    PetscCall(BenchmarkCycleGetFinePatternLocal(ctx,NULL,&local));
    PetscCheck(local == original && local != shell,PETSC_COMM_SELF,PETSC_ERR_PLIB,"Pattern handler lost the original ASM owner");
    PetscCall(BenchmarkCycleGetFinePatternLocal(NULL,NULL,&local));
    PetscCheck(!local,PETSC_COMM_SELF,PETSC_ERR_PLIB,"Missing cycle returned a pattern owner");
  }
  {
    PetscBool beforeA,beforeP,afterA,afterP;
    Mat currentA,currentP;
    PetscInt m,n;
    PetscObjectId jid,aid,pid;
    PetscCall(PCGetOperatorsSet(shell,&beforeA,&beforeP));
    /* KSPSetPC does not transfer the old PC's operators. This fixture supplies
       a fixed matrix explicitly, as BenchFrozenSystem does after Attach. */
    PetscCall(KSPSetDMActive(ksp,KSP_DMACTIVE_ALL,PETSC_FALSE));
    PetscCall(KSPSetOperators(ksp,J,J));
    PetscCall(PCGetOperatorsSet(shell,&afterA,&afterP));
    PetscCall(PetscPrintf(PETSC_COMM_SELF,"BENCH cycle_unit_operator_flags phase=bound cycle=%s before_A=%d before_P=%d after_A=%d after_P=%d\n",kind==0?"ras":"ras2",(int)beforeA,(int)beforeP,(int)afterA,(int)afterP));
    PetscCheck(afterA && afterP,PETSC_COMM_SELF,PETSC_ERR_PLIB,"SELF fixture did not bind both explicit operators");
    PetscCall(PCGetOperators(shell,&currentA,&currentP));
    PetscCall(MatGetLocalSize(currentA,&m,&n));
    PetscCall(PetscObjectGetId((PetscObject)J,&jid)); PetscCall(PetscObjectGetId((PetscObject)currentA,&aid)); PetscCall(PetscObjectGetId((PetscObject)currentP,&pid));
    PetscCall(PetscPrintf(PETSC_COMM_SELF,"BENCH cycle_unit_operators phase=bound cycle=%s after_A=%d after_P=%d rows=%" PetscInt_FMT " cols=%" PetscInt_FMT " J_id=%llu A_id=%llu P_id=%llu bound_same_J=%d dm_compute_explicitly_disabled=1\n",kind==0?"ras":"ras2",(int)afterA,(int)afterP,m,n,(unsigned long long)jid,(unsigned long long)aid,(unsigned long long)pid,(int)(currentA==J && currentP==J)));
    PetscCheck(afterA && afterP && currentA==J && currentP==J && m==4 && n==4,PETSC_COMM_SELF,PETSC_ERR_PLIB,"SELF fixture lost its explicitly bound J/P");
  }
  PetscCall(KSPSetUp(ksp));
  {
    PetscBool aSet,pSet; Mat currentA,currentP; PetscInt m,n; PetscObjectId jid,aid,pid;
    PetscCall(PCGetOperatorsSet(shell,&aSet,&pSet));
    PetscCall(PetscPrintf(PETSC_COMM_SELF,"BENCH cycle_unit_operator_flags phase=setup_done cycle=%s after_A=%d after_P=%d\n",kind==0?"ras":"ras2",(int)aSet,(int)pSet));
    PetscCheck(aSet && pSet,PETSC_COMM_SELF,PETSC_ERR_PLIB,"SELF setup lost its explicit operators");
    PetscCall(PCGetOperators(shell,&currentA,&currentP)); PetscCall(MatGetLocalSize(currentA,&m,&n));
    PetscCall(PetscObjectGetId((PetscObject)J,&jid)); PetscCall(PetscObjectGetId((PetscObject)currentA,&aid)); PetscCall(PetscObjectGetId((PetscObject)currentP,&pid));
    PetscCall(PetscPrintf(PETSC_COMM_SELF,"BENCH cycle_unit_operators phase=setup_done cycle=%s after_A=%d after_P=%d rows=%" PetscInt_FMT " cols=%" PetscInt_FMT " J_id=%llu A_id=%llu P_id=%llu bound_same_J=%d dm_compute_explicitly_disabled=1\n",kind==0?"ras":"ras2",(int)aSet,(int)pSet,m,n,(unsigned long long)jid,(unsigned long long)aid,(unsigned long long)pid,(int)(currentA==J && currentP==J)));
    PetscCheck(currentA==J && currentP==J && m==4 && n==4,PETSC_COMM_SELF,PETSC_ERR_PLIB,"SELF setup replaced its explicit J/P");
  }
  PetscCall(BenchmarkCycleBegin(ctx));
  for(PetscInt column=0;column<4;++column){
    const PetscScalar *array;
    PetscCall(VecZeroEntries(rhs)); PetscCall(VecSetValue(rhs,column,1.0,INSERT_VALUES)); PetscCall(VecAssemblyBegin(rhs)); PetscCall(VecAssemblyEnd(rhs));
    PetscCall(PCApply(shell,rhs,y)); PetscCall(VecGetArrayRead(y,&array));
    for(PetscInt row=0;row<4;++row){actual[row][column]=array[row];maximum=PetscMax(maximum,PetscAbsScalar(array[row]-expected[row][column]));}
    PetscCall(VecRestoreArrayRead(y,&array));
  }
  PetscCall(BenchmarkCycleReport(ctx,1));
  PetscCall(PetscPrintf(PETSC_COMM_SELF,"BENCH cycle_action_unit cycle=%s dimension=4 source_domain=explicit_SELF_identity ilu=0 max_error=%.17g difference_from_2B=%.17g passed=%d\n",kind==0?"ras":"ras2",(double)maximum,(double)notTwice,(int)(maximum<=1.e-12)));
  for(PetscInt i=0;i<4;++i)for(PetscInt j=0;j<4;++j)PetscCall(PetscPrintf(PETSC_COMM_SELF,"UNIT cycle=%s row=%" PetscInt_FMT " column=%" PetscInt_FMT " B=%.17g J=%.17g expected=%.17g actual=%.17g\n",kind==0?"ras":"ras2",i,j,(double)PetscRealPart(B[i][j]),(double)PetscRealPart(entries[4*i+j]),(double)PetscRealPart(expected[i][j]),(double)PetscRealPart(actual[i][j])));
  PetscCheck(maximum<=1.e-12 && (kind==0 || notTwice>1.e-6),PETSC_COMM_SELF,PETSC_ERR_PLIB,"Actual local-cycle action differs from independent B/2B-BJB oracle");
  PetscCall(KSPDestroy(&ksp)); PetscCall(VecDestroy(&rhs)); PetscCall(VecDestroy(&y)); PetscCall(MatDestroy(&J));
  PetscFunctionReturn(PETSC_SUCCESS);
}
int main(int argc,char **argv)
{
  PetscMPIInt size;
  PetscCall(PetscInitialize(&argc,&argv,NULL,NULL));
  PetscCallMPI(MPI_Comm_size(PETSC_COMM_WORLD,&size));
  PetscCheck(size==1,PETSC_COMM_WORLD,PETSC_ERR_SUP,"SELF action proof must be launched with one rank");
  PetscCall(Check(0)); PetscCall(Check(1));
  PetscCall(PetscFinalize());
  return 0;
}
