#include "centerline_pc.hxx"
#define CenterlinePCSetupTransfer AuditCenterlinePCSetupTransfer
#include "centerline_pc.cxx"
#undef CenterlinePCSetupTransfer

PetscErrorCode CenterlinePCSetupTransfer(CenterlinePC *cl, DM dm)
{
  PetscFunctionBeginUser;
  PetscCall(AuditCenterlinePCSetupTransfer(cl, dm));
  PetscCall(MatViewFromOptions(cl->E, NULL, "-audit_transfer_mat_view"));
  PetscFunctionReturn(PETSC_SUCCESS);
}

#define main AuditApplicationMain
#include "ns_exo_overlap_test.cxx"
#undef main

int main(int argc, char **argv)
{
  return AuditApplicationMain(argc, argv);
}
