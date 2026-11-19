#!/usr/bin/env bash
# Hybrid geometric-algebraic MG: one ParMMG level, GAMG on the coarsest.
# Fine-level Richardson+ASM/ILU(2); coarse GAMG unchanged.
CASE_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${CASE_DIR}"
# shellcheck disable=SC1091
source "${CASE_DIR}/../common.sh"

RECIPE="${1:-hybrid_hypre_dt01}"
NP="${2:-16}"
work6_begin "${RECIPE}" "${NP}"

KSP=(
  -ksp_type fgmres
  -ksp_gmres_restart 200
)

# Do not pass -pc_asm_overlap with dm_subdomains: SetFromOptions forces
# dm_subdomains=FALSE if overlap appears. Halo comes from -dm_distribute_overlap 1.
PC_GEO=(
  -pc_type mg
  -pc_mg_levels 2
  -pc_mg_galerkin pmat
  -mg_levels_pc_type asm
  -mg_levels_pc_asm_dm_subdomains
  -mg_levels_sub_pc_type ilu
  -mg_levels_sub_pc_factor_levels 2
  -mg_levels_sub_pc_factor_shift_type nonzero
)
case "${RECIPE}" in
  hybrid)
    PC=(
      "${PC_GEO[@]}"
      -mg_levels_ksp_type richardson
      -mg_levels_ksp_max_it 2
      -mg_coarse_pc_type gamg
    )
    ;;
  hybrid_hypre|hybrid_hypre_dt01|hybrid_hypre_r100_p2p1_dt01)
    PC=(
      "${PC_GEO[@]}"
      -mg_levels_ksp_type richardson
      -mg_levels_ksp_max_it 2
      -mg_coarse_pc_type hypre
    )
    ;;
  hybrid_hypre_ilu0_r100_p2p1_dt01)
    PC=(
      "${PC_GEO[@]}"
      -mg_levels_ksp_type richardson
      -mg_levels_ksp_max_it 2
      -mg_coarse_pc_type hypre
      -mg_levels_sub_pc_factor_levels 0
      -pc_mg_galerkin none
    )
    ;;
  hybrid_gmres)
    PC=(
      "${PC_GEO[@]}"
      -mg_levels_ksp_type gmres
      -mg_levels_ksp_max_it 2
      -mg_levels_ksp_rtol 0
      -mg_coarse_pc_type gamg
    )
    ;;
  hybrid_hypre_gmres)
    PC=(
      "${PC_GEO[@]}"
      -mg_levels_ksp_type gmres
      -mg_levels_ksp_max_it 2
      -mg_levels_ksp_rtol 0
      -mg_coarse_pc_type hypre
    )
    ;;
  *)
    echo "unknown recipe '${RECIPE}' (hybrid|hybrid_hypre|hybrid_hypre_dt01|hybrid_hypre_r100_p2p1_dt01|hybrid_hypre_ilu0_r100_p2p1_dt01|hybrid_gmres|hybrid_hypre_gmres)" >&2
    exit 1
    ;;
esac

work6_maybe_dt01
work6_run \
  "${COMMON[@]}" \
  -parmmg_coarsen_levels 1 \
  "${PHYSICS[@]}" \
  "${KSP[@]}" \
  "${PC[@]}" \
  "${VTK[@]}" \
  ${DT01_EXTRA[@]+"${DT01_EXTRA[@]}"} \
  "${@:3}"
