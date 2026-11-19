#!/usr/bin/env bash
# Fine1 in cm: algebraic ASM vs centerline 1D coarse vs wrap-cut 3D hand coarse.
# Outlet is Windkessel rc (Rp and L zeroed, capacitor kept).
CASE_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${CASE_DIR}"
# shellcheck disable=SC1091
source "${CASE_DIR}/common.sh"

RECIPE="${1:-asm}"
NP="${2:-30}"
hv_begin "${RECIPE}" "${NP}"

MESH_COARSE="${ROOT}/mesh/clipAndRemeshCoarse1_cm.e"
CL_GRAPH="${ROOT}/mesh/centerline_graph.txt"

KSP=(
  -ksp_type fgmres
  -ksp_gmres_restart 100
)

PC_ASM=(
  -pc_type asm
  -pc_asm_overlap 1
  -sub_pc_type ilu
  -sub_pc_factor_levels 2
  -sub_pc_factor_shift_type nonzero
)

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

EXTRA=()
PC=()
HIER_VTK=()

case "${RECIPE}" in
  cl|cl-paper|cl-residual|cl-galerkin|cl-galerkin-residual)
    PC=( "${PC_CL[@]}" )
    EXTRA=( -centerline "${CL_GRAPH}" -coarse_factor_solver petsc_default -centerline_diagnostic -centerline_full_pressure )
    case "${RECIPE}" in
      cl-paper)
        EXTRA+=( -nu 0.035 -dt 0.005 -bench_coarse_weight 0.001 )
        KSP=( -ksp_type gmres -ksp_gmres_restart 30 -ksp_atol 1.e-6 -snes_atol 1.e-6 -snes_max_it 30 )
        PC=( -pc_type asm -pc_asm_type restrict -pc_asm_overlap 1 -sub_pc_type ilu -sub_pc_factor_levels 1 -sub_pc_factor_shift_type nonzero )
        ;;
      cl-residual)
        EXTRA+=( -centerline_residual )
        ;;
      cl-galerkin)
        EXTRA+=( -centerline_galerkin )
        ;;
      cl-galerkin-residual)
        EXTRA+=( -centerline_galerkin -centerline_residual )
        ;;
    esac
    ;;
  asm)
    PC=( "${PC_ASM[@]}" )
    ;;
  hand)
    PC=( "${PC_HAND[@]}" )
    EXTRA=(
      -mesh_coarse "${MESH_COARSE}"
      -mesh_coarse_repart wrap
      -dm_distribute_overlap 1
      -mesh_fine_overlap 1
      -mesh_coarse_overlap 1
    )
    HIER_VTK=( -mesh_hierarchy_vtk_dir "${VTK_DIR}" )
    ;;
  *)
    echo "unknown recipe '${RECIPE}' (asm|cl|cl-paper|cl-residual|cl-galerkin|cl-galerkin-residual|hand)" >&2
    exit 1
    ;;
esac

hv_run \
  "${COMMON[@]}" \
  ${EXTRA[@]+"${EXTRA[@]}"} \
  ${HIER_VTK[@]+"${HIER_VTK[@]}"} \
  "${PHYSICS[@]}" \
  "${KSP[@]}" \
  "${PC[@]}" \
  "${VTK[@]}" \
  "${@:3}"
