#!/usr/bin/env bash
# Pure algebraic multigrid (HYPRE BoomerAMG on the monolithic NS Jacobian).
CASE_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${CASE_DIR}"
# shellcheck disable=SC1091
source "${CASE_DIR}/../common.sh"

RECIPE="${1:-hypre}"
NP="${2:-16}"
work5_begin "${RECIPE}" "${NP}"

KSP=(
  -ksp_type fgmres
  -ksp_gmres_restart 100
)

case "${RECIPE}" in
  hypre|hypre_dt01)
    PC=(
      -pc_type hypre
      -pc_hypre_type boomeramg
    )
    ;;
  gamg)
    PC=(
      -pc_type gamg
    )
    ;;
  gamg_agg)
    PC=(
      -pc_type gamg
      -pc_gamg_agg_nsmooths 1
      -pc_gamg_threshold 0.08
    )
    ;;
  *)
    echo "unknown recipe '${RECIPE}' (hypre|hypre_dt01|gamg|gamg_agg)" >&2
    exit 1
    ;;
esac

work5_maybe_dt01
work5_run \
  "${COMMON[@]}" \
  -parmmg_coarsen_levels 0 \
  "${PHYSICS[@]}" \
  "${KSP[@]}" \
  "${PC[@]}" \
  "${VTK[@]}" \
  ${DT01_EXTRA[@]+"${DT01_EXTRA[@]}"} \
  "${@:3}"
