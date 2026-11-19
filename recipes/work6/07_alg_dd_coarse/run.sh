#!/usr/bin/env bash
# Algebraic two-level Schwarz (HPDDM / GenEO). No ParMMG coarse mesh.
# Options follow src/ksp/ksp/tutorials/ex72.c (hpddm_gen_non_hermitian).
# block_splitting builds the auxiliary Mat from the assembled AIJ graph.
# With DMPLEX attached, -pc_hpddm_has_neumann false is required or the Plex
# hook auto-sets Neumann and PCSetUp errors. No harmonic_overlap. ILU not LU.
CASE_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${CASE_DIR}"
# shellcheck disable=SC1091
source "${CASE_DIR}/../common.sh"

RECIPE="${1:-hpddm_nev5_dt01}"
NP="${2:-16}"
work6_begin "${RECIPE}" "${NP}"

HPDDM=(
  -pc_type hpddm
  -pc_hpddm_define_subdomains
  -pc_hpddm_block_splitting
  # Plex hook auto-sets Neumann=true unless we pin this; that conflicts with block_splitting.
  -pc_hpddm_has_neumann false
  -pc_hpddm_levels_1_eps_gen_non_hermitian
  -pc_hpddm_levels_1_sub_pc_type ilu
  -pc_hpddm_levels_1_sub_pc_factor_levels 1
  -pc_hpddm_levels_1_sub_pc_factor_shift_type nonzero
  -pc_hpddm_coarse_mat_type aij
)
case "${RECIPE}" in
  hpddm)
    KSP=(
      -ksp_type gmres
      -ksp_gmres_restart 200
    )
    PC=(
      "${HPDDM[@]}"
      -pc_hpddm_levels_1_eps_nev 10
    )
    ;;
  hpddm_nev5|hpddm_nev5_dt01|hpddm_nev5_p2p1_dt01)
    KSP=(
      -ksp_type gmres
      -ksp_gmres_restart 200
    )
    PC=(
      "${HPDDM[@]}"
      -pc_hpddm_levels_1_eps_nev 5
    )
    ;;
  hpddm_nev3)
    KSP=(
      -ksp_type gmres
      -ksp_gmres_restart 200
    )
    PC=(
      "${HPDDM[@]}"
      -pc_hpddm_levels_1_eps_nev 3
    )
    ;;
  hpddm_nev3_ilu0_p2p1_dt01)
    KSP=(
      -ksp_type gmres
      -ksp_gmres_restart 200
    )
    PC=(
      "${HPDDM[@]}"
      -pc_hpddm_levels_1_eps_nev 3
      -pc_hpddm_levels_1_sub_pc_factor_levels 0
    )
    ;;
  hpddm_nev5_lag)
    KSP=(
      -ksp_type gmres
      -ksp_gmres_restart 200
      -snes_lag_preconditioner 2
    )
    PC=(
      "${HPDDM[@]}"
      -pc_hpddm_levels_1_eps_nev 5
    )
    ;;
  hpddm_coarse_gamg)
    KSP=(
      -ksp_type gmres
      -ksp_gmres_restart 200
    )
    PC=(
      "${HPDDM[@]}"
      -pc_hpddm_levels_1_eps_nev 5
      -pc_hpddm_coarse_pc_type gamg
    )
    ;;
  hpddm_asm_gamg)
    # Algebraic two-level: matrix-graph ASM + GAMG coarse. No ParMMG, no GenEO.
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 200
    )
    PC=(
      -pc_type mg
      -pc_mg_levels 2
      -pc_mg_galerkin pmat
      -mg_levels_ksp_type gmres
      -mg_levels_ksp_max_it 2
      -mg_levels_ksp_rtol 0
      -mg_levels_pc_type asm
      -mg_levels_pc_asm_overlap 1
      -mg_levels_sub_pc_type ilu
      -mg_levels_sub_pc_factor_levels 1
      -mg_levels_sub_pc_factor_shift_type nonzero
      -mg_coarse_pc_type gamg
    )
    ;;
  hpddm_asm_gamg_p2p1_dt01)
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 200
    )
    PC=(
      -pc_type mg
      -pc_mg_levels 2
      -pc_mg_galerkin pmat
      -mg_levels_ksp_type gmres
      -mg_levels_ksp_max_it 2
      -mg_levels_ksp_rtol 0
      -mg_levels_pc_type asm
      -mg_levels_pc_asm_overlap 1
      -mg_levels_sub_pc_type ilu
      -mg_levels_sub_pc_factor_levels 2
      -mg_levels_sub_pc_factor_shift_type nonzero
      -mg_coarse_pc_type gamg
    )
    ;;
  *)
    echo "unknown recipe '${RECIPE}' (hpddm|hpddm_nev5|hpddm_nev5_dt01|hpddm_nev5_p2p1_dt01|hpddm_nev3|hpddm_nev3_ilu0_p2p1_dt01|hpddm_nev5_lag|hpddm_coarse_gamg|hpddm_asm_gamg|hpddm_asm_gamg_p2p1_dt01)" >&2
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
