# Source-only helpers for work5 category run.sh scripts.
# Not an entry point: do not execute this file; do not sbatch from work5/.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  echo "common.sh is source-only. cd to a category directory and sbatch run.job" >&2
  exit 1
fi

set -euo pipefail

WORK5="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CASE_DIR="$(pwd)"
NS_EXO_PROJECT="$(cd -- "${WORK5}/../.." && pwd -P)"
NS_EXO="${NS_EXO_PROJECT}/ns_fem"
MESH="${WORK5}/mesh/clipAndRemesh_petsc.e"

source "${NS_EXO_PROJECT}/dawn-env.sh"

# Frozen physics / mesh / coarsen metric (work4 phase6 current recipe).
# Categories own PC, -parmmg_coarsen_levels, and outer -ksp_type.
# Metric flags are unused when coarsen levels is 0.
# Smoke: ts_max_steps 20 so VTK interval 20 writes ts_0000 + ts_0020.
# Restore 200 for a long compare. ksp_rtol 1e-4 (geo200); keep max_it 300
# and ksp_converged_maxits so cold start is not killed at 200.
COMMON=(
  -mesh "${MESH}"
  -bc_config "${WORK5}/boundary.json"
  -physics ns
  -nu 0.03
  -dt 0.001
  -petscpartitioner_type parmetis
  -dm_plex_hash_location
  -dm_distribute_overlap 1
  -vel_petscspace_degree 1
  -pres_petscspace_degree 1
  -stabilization true
  # clipAndRemesh: ~1.67M tets. Target ~1/2 cells per coarsen level.
  -mesh_coarsen_ratio 0.5
  -mesh_coarsen_hsiz 0.50
  -mesh_coarsen_hsiz_growth 1.4
  -mesh_coarsen_hmin_frac 0.80
  -dm_plex_metric_h_min 0.40
  -dm_plex_metric_h_max 5.0
  -dm_plex_metric_hausdorff_number 1.6
  -dm_plex_metric_num_iterations 1
  -dm_plex_metric_nobalancing
)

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
  -ksp_max_it 300
  -ksp_converged_maxits
  -ksp_pc_side right
  -ksp_converged_reason
  -ksp_monitor_short
  -pc_mg_log
)

# Structure dump once per TSSolve / SNESSolve / KSPSolve, before the solve
# (not after: default -ksp_view / -snes_view reprint the same tree every Newton step).
# No -pc_view_pre in this PETSc; PC is nested in -ksp_view_pre.
VIEW=(
  -ts_view_pre
  -snes_view_pre
  -ksp_view_pre
)

# Same frequency as work4. vtk_monitor_dir is filled in work5_begin.
VTK=(
  -vtk_monitor
  -vtk_monitor_snes_interval 0
  -vtk_monitor_ts_interval 20
)

# Last-wins overlay for recipe names ending in _dt01.
# Frozen PHYSICS/COMMON stay dt=0.001, 20 steps, ksp_max_it 300, snes_max_it 8.
# 08 must last-wins -ksp_gmres_restart 800 after this (its winner already uses 300).
DT01=(
  -dt 0.01
  -ts_max_steps 100
  -ksp_max_it 800
  -snes_max_it 20
  -ksp_gmres_restart 200
)

# Last-wins coarsen overlays. COMMON keeps hsiz 0.50; these zero hsiz so ratio is used.
# Target cells ≈ fine * ratio on clipAndRemesh ~1.68M. Actual coarsening undershoots
# (R100 → 15.58× not 100×); more aggressive names are nominal 1/ratio only.
R10=(-mesh_coarsen_hsiz 0 -mesh_coarsen_ratio 0.1)
R50=(-mesh_coarsen_hsiz 0 -mesh_coarsen_ratio 0.02)
R100=(-mesh_coarsen_hsiz 0 -mesh_coarsen_ratio 0.01)
R200=(-mesh_coarsen_hsiz 0 -mesh_coarsen_ratio 0.005)
R500=(-mesh_coarsen_hsiz 0 -mesh_coarsen_ratio 0.002)
R1000=(-mesh_coarsen_hsiz 0 -mesh_coarsen_ratio 0.001)
R2000=(-mesh_coarsen_hsiz 0 -mesh_coarsen_ratio 0.0005)
R5000=(-mesh_coarsen_hsiz 0 -mesh_coarsen_ratio 0.0002)
R10000=(-mesh_coarsen_hsiz 0 -mesh_coarsen_ratio 0.0001)

RECIPE=""
NP=""
RUN_ID=""
LOG=""
LOGVIEW=""
OPTS=""
VTK_DIR=""
DT01_EXTRA=()

# Call after RECIPE is set. Fills DT01_EXTRA for work5_run last-wins.
work5_maybe_dt01() {
  DT01_EXTRA=()
  if [[ "${RECIPE}" == *_dt01 ]]; then
    DT01_EXTRA=("${DT01[@]}")
  fi
}

work5_begin() {
  RECIPE="${1:?recipe name required}"
  NP="${2:-16}"
  local stamp job
  stamp="$(date +%Y%m%d-%H%M%S)"
  job="${SLURM_JOB_ID:-pid$$}"
  RUN_ID="${RECIPE}_np${NP}_j${job}_${stamp}"
  mkdir -p "${CASE_DIR}/logs" "${CASE_DIR}/vtk/${RUN_ID}"
  LOG="${CASE_DIR}/logs/${RUN_ID}.log"
  LOGVIEW="${CASE_DIR}/logs/${RUN_ID}.logview"
  OPTS="${CASE_DIR}/logs/${RUN_ID}.opts"
  VTK_DIR="${CASE_DIR}/vtk/${RUN_ID}"
}

work5_run() {
  if [ -z "${RUN_ID}" ]; then
    echo "work5_begin RECIPE NP must be called first" >&2
    return 2
  fi
  if [ ! -x "${NS_EXO}" ]; then
    echo "missing ${NS_EXO}; make in ${NS_EXO_PROJECT} before submitting" >&2
    return 1
  fi
  {
    echo "=== recipe=${RECIPE} np=${NP} run_id=${RUN_ID} ==="
    echo "cwd=${CASE_DIR}"
    echo "work5=${WORK5}"
    echo "mesh=${MESH}"
    echo "ns_exo=${NS_EXO}"
    echo "vtk_dir=${VTK_DIR}"
    echo "started=$(date -Is)"
    echo "----- command -----"
    printf '%q ' mpiexec -n "${NP}" "${NS_EXO}" "$@" \
      -vtk_monitor_dir "${VTK_DIR}" \
      "${VIEW[@]}" \
      -log_view ":${LOGVIEW}" \
      -options_view_file "${OPTS}"
    printf '\n----- output -----\n'
  } | tee "${LOG}"
  set +e
  mpiexec -n "${NP}" "${NS_EXO}" "$@" \
    -vtk_monitor_dir "${VTK_DIR}" \
    "${VIEW[@]}" \
    -log_view ":${LOGVIEW}" \
    -options_view_file "${OPTS}" >>"${LOG}" 2>&1
  local rc=$?
  set -e
  echo "----- finished=$(date -Is) exit=${rc} run_id=${RUN_ID} -----" | tee -a "${LOG}"
  return "${rc}"
}
