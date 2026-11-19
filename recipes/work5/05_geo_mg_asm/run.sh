#!/usr/bin/env bash
# Geometric MG with ASM smoothers. Match work4 MG_ASM: GMRES(2)+ILU(2)
# levels, iterative GMRES coarse (not Chebyshev, not preonly, not LU).
# Coarse ILU fill is 1 (work4 used 0).
CASE_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${CASE_DIR}"
# shellcheck disable=SC1091
source "${CASE_DIR}/../common.sh"

RECIPE="${1:-mg_asm}"
NP="${2:-16}"
work5_begin "${RECIPE}" "${NP}"

KSP=(
  -ksp_type fgmres
  -ksp_gmres_restart 100
)

PC=(
  -pc_type mg
  -pc_mg_levels 3
  -pc_mg_galerkin pmat
  -mg_levels_ksp_type gmres
  -mg_levels_ksp_max_it 2
  -mg_levels_ksp_rtol 0
  -mg_levels_pc_type asm
  # Do not pass -pc_asm_overlap with dm_subdomains: SetFromOptions forces
  # dm_subdomains=FALSE if overlap appears. Halo comes from -dm_distribute_overlap 1.
  -mg_levels_pc_asm_dm_subdomains
  -mg_levels_sub_pc_type ilu
  -mg_levels_sub_pc_factor_levels 2
  -mg_levels_sub_pc_factor_shift_type nonzero
  -mg_coarse_ksp_type gmres
  -mg_coarse_ksp_rtol 1.e-2
  -mg_coarse_ksp_max_it 30
  -mg_coarse_pc_type asm
  -mg_coarse_pc_asm_dm_subdomains
  -mg_coarse_sub_pc_type ilu
  -mg_coarse_sub_pc_factor_levels 1
  -mg_coarse_sub_pc_factor_shift_type nonzero
)

work5_run \
  "${COMMON[@]}" \
  -parmmg_coarsen_levels 2 \
  "${PHYSICS[@]}" \
  "${KSP[@]}" \
  "${PC[@]}" \
  "${VTK[@]}" \
  "${@:3}"
