#!/usr/bin/env bash
# Geometric two-level Schwarz: fine ASM + coarse ASM (not a 3-level MG).
# Match the 21797945 trial that finished 20 steps: GMRES(2)+ILU(2) on the
# fine level, iterative GMRES coarse (not Chebyshev, not preonly, not LU).
# Coarse ILU fill is 0 (work4); 05 uses 1 because it has an extra geometric level.
CASE_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${CASE_DIR}"
# shellcheck disable=SC1091
source "${CASE_DIR}/../common.sh"

RECIPE="${1:-asm_coarse_c5_dt01}"
NP="${2:-16}"
work6_begin "${RECIPE}" "${NP}"

KSP=(
  -ksp_type fgmres
  -ksp_gmres_restart 200
)

# Do not pass -pc_asm_overlap with dm_subdomains: SetFromOptions forces
# dm_subdomains=FALSE if overlap appears. Halo comes from -dm_distribute_overlap 1.
PC_FINE=(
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
  -mg_coarse_pc_type asm
  -mg_coarse_pc_asm_dm_subdomains
  -mg_coarse_sub_pc_type ilu
  -mg_coarse_sub_pc_factor_levels 0
  -mg_coarse_sub_pc_factor_shift_type nonzero
)
EXTRA=()
case "${RECIPE}" in
  asm_coarse)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 30
    )
    ;;
  asm_coarse_c10)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 10
    )
    ;;
  asm_coarse_c5|asm_coarse_c5_dt01|asm_coarse_c5_r100_p2p1_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
    )
    ;;
  asm_coarse_c5_ilu0_r100_p2p1_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
      -mg_levels_sub_pc_factor_levels 0
      -pc_mg_galerkin none
    )
    ;;
  asm_coarse_c3)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 3
    )
    ;;
  asm_coarse_c5_g1)
    # c5 winner, but fine smoother GMRES(1) instead of (2); last-wins on max_it.
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
      -mg_levels_ksp_max_it 1
    )
    ;;
  asm_coarse_r25)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 30
    )
    EXTRA=(-mesh_coarsen_ratio 0.25)
    ;;
  *)
    echo "unknown recipe '${RECIPE}' (asm_coarse|asm_coarse_c10|asm_coarse_c5|asm_coarse_c5_dt01|asm_coarse_c5_r100_p2p1_dt01|asm_coarse_c5_ilu0_r100_p2p1_dt01|asm_coarse_c3|asm_coarse_c5_g1|asm_coarse_r25)" >&2
    exit 1
    ;;
esac

work6_maybe_dt01
# ${arr[@]+"${arr[@]}"} : bash 4.2 + set -u treats empty EXTRA[@] as unbound.
work6_run \
  "${COMMON[@]}" \
  ${EXTRA[@]+"${EXTRA[@]}"} \
  -parmmg_coarsen_levels 1 \
  "${PHYSICS[@]}" \
  "${KSP[@]}" \
  "${PC[@]}" \
  "${VTK[@]}" \
  ${DT01_EXTRA[@]+"${DT01_EXTRA[@]}"} \
  "${@:3}"
