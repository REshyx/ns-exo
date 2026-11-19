#!/usr/bin/env bash
# Pure geometric one-level ASM (DM partition subdomains, no coarse mesh).
CASE_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${CASE_DIR}"
# shellcheck disable=SC1091
source "${CASE_DIR}/../common.sh"

RECIPE="${1:-asm_dm_ilu1_dt01}"
NP="${2:-16}"
work6_begin "${RECIPE}" "${NP}"

KSP=(
  -ksp_type fgmres
  -ksp_gmres_restart 200
)

# Do not pass -pc_asm_overlap with dm_subdomains: SetFromOptions forces
# dm_subdomains=FALSE if overlap appears. Halo comes from -dm_distribute_overlap 1.
PC_DM=(
  -pc_type asm
  -pc_asm_dm_subdomains
  -sub_pc_type ilu
  -sub_pc_factor_shift_type nonzero
)
case "${RECIPE}" in
  asm_dm|asm_dm_dt01|asm_dm_p2p1_dt01)
    PC=(
      "${PC_DM[@]}"
      -sub_pc_factor_levels 2
    )
    ;;
  asm_dm_ilu1|asm_dm_ilu1_dt01|asm_dm_ilu1_p2p1_dt01)
    PC=(
      "${PC_DM[@]}"
      -sub_pc_factor_levels 1
    )
    ;;
  asm_dm_ilu0)
    PC=(
      "${PC_DM[@]}"
      -sub_pc_factor_levels 0
    )
    ;;
  *)
    echo "unknown recipe '${RECIPE}' (asm_dm|asm_dm_dt01|asm_dm_p2p1_dt01|asm_dm_ilu1|asm_dm_ilu1_dt01|asm_dm_ilu1_p2p1_dt01|asm_dm_ilu0)" >&2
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
