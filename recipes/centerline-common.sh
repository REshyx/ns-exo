# Source-only helpers shared by the two Work6 centerline experiment profiles.
set -euo pipefail
CASE_DIR="${ROOT}"
NS_EXO_PROJECT="$(cd -- "${ROOT}/../.." && pwd -P)"
source "${NS_EXO_PROJECT}/dawn-env.sh"
NS_EXO="${NS_EXO_PROJECT}/ns_fem"
MESH="${ROOT}/mesh/clipAndRemeshFine1_cm.e"
JACOBIAN=()
case "${CENTERLINE_PROFILE}" in
  handvscl) ;;
  repro)
    NS_EXO="${HV_EXE:-${NS_EXO}}"
    MESH="${HV_MESH:-${MESH}}"
    JACOBIAN=(-outlet_wk_consistent_jacobian)
    ;;
  *) echo "Unknown centerline profile: ${CENTERLINE_PROFILE}" >&2; return 2 ;;
esac

COMMON=(
  -mesh "${MESH}"
  -bc_config "${ROOT}/boundary.json"
  -physics ns -nu 0.03 -dt 0.001
  -outlet_bc rc
  ${JACOBIAN[@]+"${JACOBIAN[@]}"}
  -outlet_wk_pv 0
  -petscpartitioner_type parmetis -dm_plex_hash_location
  -dm_distribute_overlap 1
  -vel_petscspace_degree 1 -pres_petscspace_degree 1 -stabilization true
  -inlet_scale 1.0
  -parmmg_coarsen_levels 0
)

case "${CENTERLINE_PROFILE}" in
  handvscl)
PHYSICS=(
  -ts_type bdf
  -ts_bdf_order 2
  -ts_adapt_type none
  -ts_max_steps 20
  -ts_max_snes_failures -1
  -ts_monitor
  -snes_type newtonls
  -snes_rtol 1.e-4
  -snes_atol 1.e-10
  -snes_stol 0
  -snes_max_it 8
  -snes_converged_reason
  -snes_monitor_short
  -ksp_rtol 1.e-4
  -ksp_atol 1.e-10
  -ksp_max_it 800
  -ksp_converged_maxits
  -ksp_pc_side right
  -ksp_converged_reason
  -ksp_monitor_short
  -pc_mg_log
)
    ;;
  repro)
PHYSICS=(
  -ts_type bdf
  -ts_bdf_order 2
  -ts_adapt_type none
  -ts_max_steps 20
  -ts_max_snes_failures 1
  -ts_max_step_rejections 0
  -ts_monitor
  -ts_converged_reason
  -snes_type newtonls
  -snes_rtol 1.e-4
  -snes_atol 1.e-10
  -snes_stol 0
  -snes_max_it 8
  -snes_converged_reason
  -snes_monitor_short
  -ksp_rtol 1.e-4
  -ksp_atol 1.e-10
  -ksp_max_it 800
  -ksp_pc_side right
  -ksp_converged_reason
  -ksp_monitor_true_residual
  -pc_mg_log
)
    ;;
esac

VIEW=(
  -ts_view_pre
  -snes_view_pre
  -ksp_view_pre
)

VTK=(
  -vtk_monitor
  -vtk_monitor_snes_interval 0
  -vtk_monitor_ts_interval 20
)

RECIPE=""
NP=""
RUN_ID=""
LOG=""
LOGVIEW=""
OPTS=""
VTK_DIR=""

hv_begin() {
  RECIPE="${1:?recipe name required}"
  NP="${2:-30}"
  local stamp job
  stamp="$(date +%Y%m%d-%H%M%S)"
  job="${SLURM_JOB_ID:-pid$$}"
  RUN_ID="${RECIPE}_np${NP}_j${job}_${stamp}"
  mkdir -p "${CASE_DIR}/logs" "${CASE_DIR}/vtk/${RUN_ID}"
  LOG="${CASE_DIR}/logs/${RUN_ID}.log"
  LOGVIEW="${CASE_DIR}/logs/${RUN_ID}.logview"
  OPTS="${CASE_DIR}/logs/${RUN_ID}.opts"
  OPTIONS_VIEW=(-options_view_file "${OPTS}")
  if [[ "${CENTERLINE_PROFILE}" == repro ]]; then OPTIONS_VIEW=(-options_view); fi
  VTK_DIR="${CASE_DIR}/vtk/${RUN_ID}"
}

hv_run() {
  if [ -z "${RUN_ID}" ]; then
    echo "hv_begin RECIPE NP must be called first" >&2
    return 2
  fi
  if [ ! -x "${NS_EXO}" ]; then
    echo "missing ${NS_EXO}; build ns_fem in ${NS_EXO_PROJECT}" >&2
    return 1
  fi
  {
    echo "=== recipe=${RECIPE} np=${NP} run_id=${RUN_ID} ==="
    echo "cwd=${CASE_DIR}"
    echo "root=${ROOT}"
    echo "mesh=${MESH}"
    echo "ns_exo=${NS_EXO}"
    echo "vtk_dir=${VTK_DIR}"
    echo "started=$(date -Is)"
    echo "----- command -----"
    printf '%q ' mpiexec -n "${NP}" "${NS_EXO}" "$@" \
      -vtk_monitor_dir "${VTK_DIR}" \
      "${VIEW[@]}" \
      -log_view ":${LOGVIEW}" \
      "${OPTIONS_VIEW[@]}"
    printf '\n----- output -----\n'
  } | tee "${LOG}"
  set +e
  mpiexec -n "${NP}" "${NS_EXO}" "$@" \
    -vtk_monitor_dir "${VTK_DIR}" \
    "${VIEW[@]}" \
    -log_view ":${LOGVIEW}" \
    "${OPTIONS_VIEW[@]}" >>"${LOG}" 2>&1
  local rc=$?
  set -e
  echo "----- finished=$(date -Is) exit=${rc} run_id=${RUN_ID} -----" | tee -a "${LOG}"
  return "${rc}"
}
