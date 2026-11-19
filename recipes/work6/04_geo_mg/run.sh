#!/usr/bin/env bash
# Geometric MG on the ParMMG coarse chain.
# Default smoothers: Richardson+SOR. Algebraic block smoothers (bjacobi / ASM
# from the matrix graph) are allowed. Geometric ASM (dm_subdomains) is 05.
# Never Chebyshev on indefinite NS.
CASE_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${CASE_DIR}"
# shellcheck disable=SC1091
source "${CASE_DIR}/../common.sh"

RECIPE="${1:-bjacobi_dt01}"
NP="${2:-16}"
work6_begin "${RECIPE}" "${NP}"

KSP=(
  -ksp_type fgmres
  -ksp_gmres_restart 200
)

# No -pc_mg_galerkin: ParMMG interpolation is non-nested; PtAP makes the
# coarse pmat ~8x denser than rediscretization, and SOR/LU both choke on it.
# Algebraic ASM: overlap only, never -mg_levels_pc_asm_dm_subdomains (that is 05).
MG_MUMPS_COARSE=(
  -mg_coarse_ksp_type preonly
  -mg_coarse_pc_type lu
  -mg_coarse_pc_factor_mat_solver_type mumps
  -mg_coarse_mat_mumps_icntl_14 50
  -mg_coarse_mat_mumps_icntl_24 1
)
case "${RECIPE}" in
  mg)
    PC=(
      -pc_type mg
      -pc_mg_levels 3
      -mg_levels_ksp_type richardson
      -mg_levels_ksp_max_it 2
      -mg_levels_pc_type sor
      -mg_coarse_ksp_type richardson
      -mg_coarse_ksp_max_it 8
      -mg_coarse_pc_type sor
    )
    ;;
  mumps)
    PC=(
      -pc_type mg
      -pc_mg_levels 3
      -mg_levels_ksp_type richardson
      -mg_levels_ksp_max_it 2
      -mg_levels_pc_type sor
      "${MG_MUMPS_COARSE[@]}"
    )
    ;;
  bjacobi|bjacobi_dt01|bjacobi_r100_p2p1_dt01)
    PC=(
      -pc_type mg
      -pc_mg_levels 3
      -mg_levels_ksp_type richardson
      -mg_levels_ksp_max_it 2
      -mg_levels_pc_type bjacobi
      -mg_levels_sub_pc_type ilu
      -mg_levels_sub_pc_factor_levels 2
      -mg_levels_sub_pc_factor_shift_type nonzero
      "${MG_MUMPS_COARSE[@]}"
    )
    ;;
  bjacobi_ilu0_r100_p2p1_dt01)
    PC=(
      -pc_type mg
      -pc_mg_levels 3
      -mg_levels_ksp_type richardson
      -mg_levels_ksp_max_it 2
      -mg_levels_pc_type bjacobi
      -mg_levels_sub_pc_type ilu
      -mg_levels_sub_pc_factor_levels 0
      -mg_levels_sub_pc_factor_shift_type nonzero
      "${MG_MUMPS_COARSE[@]}"
    )
    ;;
  asm)
    PC=(
      -pc_type mg
      -pc_mg_levels 3
      -mg_levels_ksp_type richardson
      -mg_levels_ksp_max_it 2
      -mg_levels_pc_type asm
      -mg_levels_pc_asm_overlap 1
      -mg_levels_sub_pc_type ilu
      -mg_levels_sub_pc_factor_levels 2
      -mg_levels_sub_pc_factor_shift_type nonzero
      "${MG_MUMPS_COARSE[@]}"
    )
    ;;
  *)
    echo "unknown recipe '${RECIPE}' (mumps|mg|bjacobi|bjacobi_dt01|bjacobi_r100_p2p1_dt01|bjacobi_ilu0_r100_p2p1_dt01|asm)" >&2
    exit 1
    ;;
esac

work6_maybe_dt01
work6_run \
  "${COMMON[@]}" \
  -parmmg_coarsen_levels 2 \
  "${PHYSICS[@]}" \
  "${KSP[@]}" \
  "${PC[@]}" \
  "${VTK[@]}" \
  ${DT01_EXTRA[@]+"${DT01_EXTRA[@]}"} \
  "${@:3}"
