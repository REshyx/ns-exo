#!/usr/bin/env bash
# Work5 overlap / locate factor matrix. Uses the shared ns_fem executable.
# Frozen: 30 ranks, traction, nu=0.03, c5 PC, ParMMG 1 level, R200 (ratio 0.005).
CASE_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${CASE_DIR}"
# shellcheck disable=SC1091
source "${CASE_DIR}/../common.sh"
NS_EXO="${NS_EXO_PROJECT}/ns_fem"

RECIPE="${1:-base_f1c1_probe}"
NP="${2:-30}"
work5_begin "${RECIPE}" "${NP}"

KSP=(
  -ksp_type fgmres
  -ksp_gmres_restart 100
)

# Align PC with 06 asm_coarse_c5 (fine GMRES(2)+ASM/ILU(2), coarse GMRES max_it 5).
PC=(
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

COARSEN_LEVELS=1
MODE=s1
STEM="${RECIPE}"
OVL=( -dm_distribute_overlap 1 -mesh_fine_overlap 1 -mesh_coarse_overlap 1 )
FACTORS=()
STEMS="base_f1c1|f0c0|f1c0|f0c1|f2c0|f1c2|f2c1|rebal_f1c1|niter3_f1c1|niter3_rebal_f1c1|repart_coarse_f1c1|repart_both_f1c1|unlock_parmetis_f1c1|unlock_wrap_f1c1|unlock_wrap_f1c0|unlock_wrap_f0c0|pmat_nobc_f1c1|hand_wrap_f1c1"
KNOWN="${STEMS} plus suffix _probe / _s60 / _dt01 (no suffix = 1 TS step)"

set_ovl() {
  OVL=( -dm_distribute_overlap "$1" -mesh_fine_overlap "$1" -mesh_coarse_overlap "$2" )
}

if [[ "${RECIPE}" == *_probe ]]; then
  MODE=probe
  STEM="${RECIPE%_probe}"
elif [[ "${RECIPE}" == *_s60 ]]; then
  MODE=s60
  STEM="${RECIPE%_s60}"
elif [[ "${RECIPE}" == *_dt01 ]]; then
  MODE=dt01
  STEM="${RECIPE%_dt01}"
fi

case "${STEM}" in
  base_f1c1) set_ovl 1 1 ;;
  f0c0)      set_ovl 0 0 ;;
  f1c0)      set_ovl 1 0 ;;
  f0c1)      set_ovl 0 1 ;;
  f2c0)      set_ovl 2 0 ;;
  f1c2)      set_ovl 1 2 ;;
  f2c1)      set_ovl 2 1 ;;
  rebal_f1c1)
    set_ovl 1 1
    FACTORS=( -dm_plex_metric_nobalancing 0 )
    ;;
  niter3_f1c1)
    set_ovl 1 1
    FACTORS=( -dm_plex_metric_num_iterations 3 )
    ;;
  niter3_rebal_f1c1)
    set_ovl 1 1
    FACTORS=( -dm_plex_metric_num_iterations 3 -dm_plex_metric_nobalancing 0 )
    ;;
  repart_coarse_f1c1)
    set_ovl 1 1
    FACTORS=( -mesh_coarse_repart parmetis )
    ;;
  repart_both_f1c1)
    set_ovl 1 1
    FACTORS=( -mesh_repart_both )
    ;;
  unlock_parmetis_f1c1)
    set_ovl 1 1
    FACTORS=( -mesh_coarsen_serial_first )
    ;;
  unlock_wrap_f1c1)
    set_ovl 1 1
    FACTORS=( -mesh_coarsen_serial_first -mesh_coarse_repart wrap )
    ;;
  unlock_wrap_f1c0)
    set_ovl 1 0
    FACTORS=( -mesh_coarsen_serial_first -mesh_coarse_repart wrap )
    ;;
  unlock_wrap_f0c0)
    set_ovl 0 0
    FACTORS=( -mesh_coarsen_serial_first -mesh_coarse_repart wrap )
    ;;
  pmat_nobc_f1c1)
    set_ovl 1 1
    FACTORS=( -mesh_coarse_skip_bc )
    ;;
  hand_wrap_f1c1)
    set_ovl 1 1
    FACTORS=( -mesh_coarse "${WORK5}/mesh/clipAndRemeshCourse_petsc.e" -mesh_coarse_repart wrap )
    ;;
  *)
    echo "unknown recipe '${RECIPE}' (${KNOWN})" >&2
    exit 1
    ;;
esac

work5_maybe_dt01
HIER_VTK=(-mesh_hierarchy_vtk_dir "${VTK_DIR}")
EXTRA=( "${R200[@]}" "${OVL[@]}" ${FACTORS[@]+"${FACTORS[@]}"} )

if [ "${MODE}" = probe ]; then
  work5_run \
    "${COMMON[@]}" \
    ${EXTRA[@]+"${EXTRA[@]}"} \
    -parmmg_coarsen_levels "${COARSEN_LEVELS}" \
    -mesh_interp_probe \
    ${HIER_VTK[@]+"${HIER_VTK[@]}"} \
    "${@:3}"
elif [ "${MODE}" = s1 ]; then
  work5_run \
    "${COMMON[@]}" \
    ${EXTRA[@]+"${EXTRA[@]}"} \
    -parmmg_coarsen_levels "${COARSEN_LEVELS}" \
    ${HIER_VTK[@]+"${HIER_VTK[@]}"} \
    "${PHYSICS[@]}" \
    -ts_max_steps 1 \
    "${KSP[@]}" \
    "${PC[@]}" \
    "${VTK[@]}" \
    "${@:3}"
elif [ "${MODE}" = s60 ]; then
  work5_run \
    "${COMMON[@]}" \
    ${EXTRA[@]+"${EXTRA[@]}"} \
    -parmmg_coarsen_levels "${COARSEN_LEVELS}" \
    ${HIER_VTK[@]+"${HIER_VTK[@]}"} \
    "${PHYSICS[@]}" \
    -ts_max_steps 60 \
    "${KSP[@]}" \
    "${PC[@]}" \
    "${VTK[@]}" \
    "${@:3}"
else
  work5_run \
    "${COMMON[@]}" \
    ${EXTRA[@]+"${EXTRA[@]}"} \
    -parmmg_coarsen_levels "${COARSEN_LEVELS}" \
    ${HIER_VTK[@]+"${HIER_VTK[@]}"} \
    "${PHYSICS[@]}" \
    "${KSP[@]}" \
    "${PC[@]}" \
    "${VTK[@]}" \
    ${DT01_EXTRA[@]+"${DT01_EXTRA[@]}"} \
    "${@:3}"
fi
