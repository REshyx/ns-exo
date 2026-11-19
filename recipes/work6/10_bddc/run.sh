#!/usr/bin/env bash
# BDDC substructuring (non-overlapping). MATIS required; no ParMMG.
CASE_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${CASE_DIR}"
# shellcheck disable=SC1091
source "${CASE_DIR}/../common.sh"

RECIPE="${1:-bddc_lag_forever_dt01}"
NP="${2:-16}"
work6_begin "${RECIPE}" "${NP}"

# PCBDDC requires MATIS (AIJ aborts at PCSetUp). Last-wins over
# COMMON's -dm_distribute_overlap 1: BDDC is non-overlapping.
PC_BDDC=(
  -dm_mat_type is
  -dm_distribute_overlap 0
  -pc_type bddc
)
case "${RECIPE}" in
  bddc)
    KSP=(
      -ksp_type fgmres
    )
    PC=(
      "${PC_BDDC[@]}"
    )
    ;;
  bddc_lag)
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 200
      -snes_lag_preconditioner 2
    )
    PC=(
      "${PC_BDDC[@]}"
    )
    ;;
  bddc_gamg)
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 200
    )
    PC=(
      "${PC_BDDC[@]}"
      -pc_bddc_coarse_pc_type gamg
    )
    ;;
  bddc_lag_gamg)
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 200
      -snes_lag_preconditioner 2
    )
    PC=(
      "${PC_BDDC[@]}"
      -pc_bddc_coarse_pc_type gamg
    )
    ;;
  bddc_lag4|bddc_lag4_dt01)
    # TS resets lag unless persist is on; every 4 Jacobians across the whole run.
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 200
      -snes_lag_preconditioner 4
      -snes_lag_preconditioner_persists
    )
    PC=(
      "${PC_BDDC[@]}"
    )
    ;;
  bddc_lag_forever|bddc_lag_forever_dt01|bddc_lag_forever_p2p1_dt01)
    # Command line cannot use -1; -2 = rebuild next chance then never. Persist across TS.
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 200
      -snes_lag_preconditioner -2
      -snes_lag_preconditioner_persists
    )
    PC=(
      "${PC_BDDC[@]}"
    )
    ;;
  bddc_lag_forever_ilu0_p2p1_dt01)
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 200
      -snes_lag_preconditioner -2
      -snes_lag_preconditioner_persists
    )
    PC=(
      "${PC_BDDC[@]}"
      -pc_bddc_dirichlet_pc_type ilu
      -pc_bddc_dirichlet_pc_factor_levels 0
      -pc_bddc_neumann_pc_type ilu
      -pc_bddc_neumann_pc_factor_levels 0
    )
    ;;
  *)
    echo "unknown recipe '${RECIPE}' (bddc|bddc_lag|bddc_gamg|bddc_lag_gamg|bddc_lag4|bddc_lag4_dt01|bddc_lag_forever|bddc_lag_forever_dt01|bddc_lag_forever_p2p1_dt01|bddc_lag_forever_ilu0_p2p1_dt01)" >&2
    exit 1
    ;;
esac

work6_maybe_dt01
work6_run \
  "${COMMON[@]}" \
  -parmmg_coarsen_levels 0 \
  "${PHYSICS[@]}" \
  "${KSP[@]}" \
  "${PC[@]}" \
  "${VTK[@]}" \
  ${DT01_EXTRA[@]+"${DT01_EXTRA[@]}"} \
  "${@:3}"
