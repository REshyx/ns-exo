#!/usr/bin/env bash
# Pure algebraic one-level ASM (matrix-graph subdomains, no dm_subdomains).
CASE_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${CASE_DIR}"
# shellcheck disable=SC1091
source "${CASE_DIR}/../common.sh"

RECIPE="${1:-asm_ov1_dt01}"
NP="${2:-16}"
work6_begin "${RECIPE}" "${NP}"

KSP=(
  -ksp_type fgmres
  -ksp_gmres_restart 200
)

PC_ASM=(
  -pc_type asm
  -sub_pc_type ilu
  -sub_pc_factor_shift_type nonzero
)
case "${RECIPE}" in
  asm)
    PC=(
      "${PC_ASM[@]}"
      -pc_asm_overlap 2
      -sub_pc_factor_levels 2
    )
    ;;
  asm_ov1|asm_ov1_dt01|asm_ov1_p2p1_dt01)
    PC=(
      "${PC_ASM[@]}"
      -pc_asm_overlap 1
      -sub_pc_factor_levels 2
    )
    ;;
  asm_ov1_ilu1|asm_ov1_ilu1_dt01|asm_ov1_ilu1_p2p1_dt01)
    PC=(
      "${PC_ASM[@]}"
      -pc_asm_overlap 1
      -sub_pc_factor_levels 1
    )
    ;;
  asm_ras)
    # Winner ov1 (overlap 1, ILU 2) with restrict instead of interpolatory ASM.
    PC=(
      "${PC_ASM[@]}"
      -pc_asm_type restrict
      -pc_asm_overlap 1
      -sub_pc_factor_levels 2
    )
    ;;
  asm_bj)
    PC=(
      -pc_type bjacobi
      -sub_pc_type ilu
      -sub_pc_factor_levels 2
      -sub_pc_factor_shift_type nonzero
    )
    ;;
  *)
    echo "unknown recipe '${RECIPE}' (asm|asm_ov1|asm_ov1_dt01|asm_ov1_p2p1_dt01|asm_ov1_ilu1|asm_ov1_ilu1_dt01|asm_ov1_ilu1_p2p1_dt01|asm_ras|asm_bj)" >&2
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
