#!/usr/bin/env bash
# Fine1: 1D centerline coarse PC vs wrap-cut 3D hand coarse. Uses the shared ns_fem and current corrected centerline model.
CASE_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${CASE_DIR}"
# shellcheck disable=SC1091
source "${CASE_DIR}/../common.sh"
NS_EXO="${NS_EXO_PROJECT}/ns_fem"
MESH_FINE="${WORK5}/mesh/clipAndRemeshFine1_petsc.e"
MESH_COARSE="${WORK5}/mesh/clipAndRemeshCoarse1_petsc.e"
CL_GRAPH="${WORK5}/mesh/centerline_graph.txt"

RECIPE="${1:-cl_probe}"
NP="${2:-30}"
work5_begin "${RECIPE}" "${NP}"

# Last-wins over PHYSICS -ksp_max_it 300. Other categories keep 300.
KSP=(
  -ksp_type fgmres
  -ksp_gmres_restart 100
  -ksp_max_it 800
)

PC_ASM=(
  -pc_type asm
  -pc_asm_overlap 1
  -sub_pc_type ilu
  -sub_pc_factor_levels 2
  -sub_pc_factor_shift_type nonzero
)

# One-level part matches the working asm baseline (overlap 1, ILU(2)).
# Restricted ASM + ILU(1) from the paper does not reach rtol within ksp_max_it 800 on Fine1.
PC_CL=(
  -pc_type asm
  -pc_asm_overlap 1
  -sub_pc_type ilu
  -sub_pc_factor_levels 2
  -sub_pc_factor_shift_type nonzero
)

PC_HAND=(
  -pc_type mg
  -pc_mg_levels 2
  -pc_mg_galerkin pmat
  -mg_levels_ksp_type gmres
  -mg_levels_ksp_max_it 2
  -mg_levels_ksp_rtol 0
  -mg_levels_pc_type asm
  -mg_levels_pc_asm_dm_subdomains
  -mg_levels_sub_pc_type ilu
  -mg_levels_sub_pc_factor_levels 2
  -mg_levels_sub_pc_factor_shift_type nonzero
  -mg_coarse_ksp_type gmres
  -mg_coarse_ksp_rtol 1.e-2
  -mg_coarse_ksp_max_it 5
  -mg_coarse_pc_type asm
  -mg_coarse_pc_asm_dm_subdomains
  -mg_coarse_sub_pc_type ilu
  -mg_coarse_sub_pc_factor_levels 0
  -mg_coarse_sub_pc_factor_shift_type nonzero
)

MESH_OVERRIDE=( -mesh "${MESH_FINE}" )
EXTRA=()
PC=()
COARSEN_LEVELS=0
MODE=s20
HIER_VTK=()

case "${RECIPE}" in
  cl_probe)
    MODE=cl_probe
    PC=( "${PC_CL[@]}" )
    EXTRA=( -centerline "${CL_GRAPH}" -coarse_factor_solver petsc_default -centerline_setup_only -parmmg_coarsen_levels 0 )
    ;;
  cl|cl_dt01)
    MODE=s20
    PC=( "${PC_CL[@]}" )
    EXTRA=( -centerline "${CL_GRAPH}" -coarse_factor_solver petsc_default -parmmg_coarsen_levels 0 )
    ;;
  asm|asm_dt01)
    MODE=s20
    PC=( "${PC_ASM[@]}" )
    EXTRA=( -parmmg_coarsen_levels 0 )
    ;;
  hand_probe)
    MODE=hand_probe
    PC=( "${PC_HAND[@]}" )
    EXTRA=(
      -parmmg_coarsen_levels 0
      -mesh_coarse "${MESH_COARSE}"
      -mesh_coarse_repart wrap
      -dm_distribute_overlap 1
      -mesh_fine_overlap 1
      -mesh_coarse_overlap 1
      -mesh_interp_probe
    )
    HIER_VTK=( -mesh_hierarchy_vtk_dir "${VTK_DIR}" )
    ;;
  hand|hand_dt01)
    MODE=s20
    PC=( "${PC_HAND[@]}" )
    EXTRA=(
      -parmmg_coarsen_levels 0
      -mesh_coarse "${MESH_COARSE}"
      -mesh_coarse_repart wrap
      -dm_distribute_overlap 1
      -mesh_fine_overlap 1
      -mesh_coarse_overlap 1
    )
    HIER_VTK=( -mesh_hierarchy_vtk_dir "${VTK_DIR}" )
    ;;
  *)
    echo "unknown recipe '${RECIPE}' (cl_probe|cl|cl_dt01|hand_probe|hand|hand_dt01|asm|asm_dt01)" >&2
    exit 1
    ;;
esac

work5_maybe_dt01
if [ "${MODE}" = cl_probe ]; then
  work5_run \
    "${COMMON[@]}" \
    "${MESH_OVERRIDE[@]}" \
    ${EXTRA[@]+"${EXTRA[@]}"} \
    "${@:3}"
elif [ "${MODE}" = hand_probe ]; then
  work5_run \
    "${COMMON[@]}" \
    "${MESH_OVERRIDE[@]}" \
    ${EXTRA[@]+"${EXTRA[@]}"} \
    ${HIER_VTK[@]+"${HIER_VTK[@]}"} \
    "${@:3}"
else
  work5_run \
    "${COMMON[@]}" \
    "${MESH_OVERRIDE[@]}" \
    ${EXTRA[@]+"${EXTRA[@]}"} \
    ${HIER_VTK[@]+"${HIER_VTK[@]}"} \
    "${PHYSICS[@]}" \
    "${KSP[@]}" \
    "${PC[@]}" \
    "${VTK[@]}" \
    ${DT01_EXTRA[@]+"${DT01_EXTRA[@]}"} \
    "${@:3}"
fi
