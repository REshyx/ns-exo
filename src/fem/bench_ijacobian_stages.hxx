#pragma once

#include <petscmat.h>
#include <petsclog.h>
#include <petscviewer.h>

/* Diagnostic-only, bounded summaries. There is no entry barrier here. End
   reductions and metadata collection add synchronization/observer overhead. */
struct BenchIJacobianTrace {
  PetscBool active = PETSC_FALSE;
  PetscInt  callback = 0;
};

static PetscErrorCode BenchIJacobianStageBegin(const BenchIJacobianTrace &trace, MPI_Comm comm, const char *stage, const char *matrix, PetscLogDouble *start)
{
  PetscFunctionBegin;
  if (!trace.active) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscPrintf(comm, "BENCH ijac_stage diagnostic=1 callback=%" PetscInt_FMT " stage=%s matrix=%s event=begin clock=rank_local_no_entry_barrier\n", trace.callback, stage, matrix));
  PetscCall(PetscViewerFlush(PETSC_VIEWER_STDOUT_(comm)));
  PetscCall(PetscTime(start));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BenchIJacobianStageEnd(const BenchIJacobianTrace &trace, MPI_Comm comm, const char *stage, const char *matrix, PetscLogDouble start)
{
  PetscLogDouble end, elapsed, minimum, maximum;

  PetscFunctionBegin;
  if (!trace.active) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscTime(&end));
  elapsed = end - start;
  PetscCallMPI(MPI_Allreduce(&elapsed, &minimum, 1, MPIU_PETSCLOGDOUBLE, MPI_MIN, comm));
  PetscCallMPI(MPI_Allreduce(&elapsed, &maximum, 1, MPIU_PETSCLOGDOUBLE, MPI_MAX, comm));
  PetscCall(PetscPrintf(comm, "BENCH ijac_stage diagnostic=1 callback=%" PetscInt_FMT " stage=%s matrix=%s event=end elapsed_min_s=%.9e elapsed_max_s=%.9e scope=local_work_excludes_end_reductions\n", trace.callback, stage, matrix, (double)minimum, (double)maximum));
  PetscCall(PetscViewerFlush(PETSC_VIEWER_STDOUT_(comm)));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BenchIJacobianMatrixInfo(const BenchIJacobianTrace &trace, Mat matrix, const char *stage, const char *role)
{
  MPI_Comm       comm;
  MatType        type;
  MatInfo        info = {};
  PetscBool      assembled, supported;
  PetscInt       localState[2], globalState[2];
  PetscLogDouble local[3], minimum[3], maximum[3], sum[3];

  PetscFunctionBegin;
  if (!trace.active) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscObjectGetComm((PetscObject)matrix, &comm));
  PetscCall(MatGetType(matrix, &type));
  PetscCall(MatAssembled(matrix, &assembled));
  PetscCall(MatHasOperation(matrix, MATOP_GETINFO, &supported));
  localState[0] = assembled ? 1 : 0;
  localState[1] = supported ? 1 : 0;
  PetscCallMPI(MPI_Allreduce(localState, globalState, 2, MPIU_INT, MPI_MIN, comm));
  if (!globalState[0] || !globalState[1]) {
    PetscCall(PetscPrintf(comm, "BENCH ijac_matrix diagnostic=1 callback=%" PetscInt_FMT " stage=%s matrix=%s mat_type_rank0=%s assembled_all=%" PetscInt_FMT " getinfo_supported_all=%" PetscInt_FMT " info_status=not_measured\n", trace.callback, stage, role, type ? type : "unset", globalState[0], globalState[1]));
    PetscCall(PetscViewerFlush(PETSC_VIEWER_STDOUT_(comm)));
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  /* SeqAIJ transfers pending reallocs into this cumulative counter during
     assembly. Never report this as a live insertion-time realloc count. */
  PetscCall(MatGetInfo(matrix, MAT_LOCAL, &info));
  local[0] = info.mallocs;
  local[1] = info.nz_used;
  local[2] = info.nz_allocated;
  PetscCallMPI(MPI_Allreduce(local, minimum, 3, MPIU_PETSCLOGDOUBLE, MPI_MIN, comm));
  PetscCallMPI(MPI_Allreduce(local, maximum, 3, MPIU_PETSCLOGDOUBLE, MPI_MAX, comm));
  PetscCallMPI(MPI_Allreduce(local, sum, 3, MPIU_PETSCLOGDOUBLE, MPI_SUM, comm));
  PetscCall(PetscPrintf(comm, "BENCH ijac_matrix diagnostic=1 callback=%" PetscInt_FMT " stage=%s matrix=%s mat_type_rank0=%s assembled_all=1 getinfo_supported_all=1 info_status=measured scope=assembled_cumulative mallocs_min=%.9e mallocs_max=%.9e mallocs_sum=%.9e nz_used_min=%.9e nz_used_max=%.9e nz_used_sum=%.9e nz_allocated_min=%.9e nz_allocated_max=%.9e nz_allocated_sum=%.9e\n", trace.callback, stage, role, type ? type : "unset", (double)minimum[0], (double)maximum[0], (double)sum[0], (double)minimum[1], (double)maximum[1], (double)sum[1], (double)minimum[2], (double)maximum[2], (double)sum[2]));
  PetscCall(PetscViewerFlush(PETSC_VIEWER_STDOUT_(comm)));
  PetscFunctionReturn(PETSC_SUCCESS);
}
