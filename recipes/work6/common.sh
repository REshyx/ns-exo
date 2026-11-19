# Source-only helpers for work6 category run.sh scripts.
# Not an entry point: do not execute this file; do not sbatch from work6/.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  echo "common.sh is source-only. cd to a category directory and sbatch run.job" >&2
  exit 1
fi

set -euo pipefail

WORK6="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CASE_DIR="$(pwd)"
NS_EXO_PROJECT="$(cd -- "${WORK6}/../.." && pwd -P)"
NS_EXO="${NS_EXO_PROJECT}/ns_fem"
MESH="${WORK6}/mesh/clipAndRemesh_petsc_cm.e"

source "${NS_EXO_PROJECT}/dawn-env.sh"

# Frozen physics / mesh / coarsen metric (work4 phase6 current recipe).
# Units are CGS (cm, s): mesh is clipAndRemesh_petsc.e scaled x0.1 (mm->cm);
# inlet tables are already cm/s; nu=0.03 is blood in cm^2/s.
# Outlet RCRL uses the indexed table (L all 0). Categories own PC,
# -parmmg_coarsen_levels, and outer -ksp_type.
# Metric flags are unused when coarsen levels is 0.
# Smoke: ts_max_steps 20 so VTK interval 20 writes ts_0000 + ts_0020.
# Restore 200 for a long compare. ksp_rtol 1e-4; ksp_max_it 800 /
# restart 200; ksp_converged_maxits so cold start is not killed at 200.
COMMON=(
  -mesh "${MESH}"
  -bc_config "${WORK6}/boundary.json"
  -bc_field_sampling idw2
  -physics ns
  -nu 0.03
  -dt 0.001
  -petscpartitioner_type parmetis
  -dm_plex_hash_location
  -dm_distribute_overlap 1
  -vel_petscspace_degree 1
  -pres_petscspace_degree 1
  -stabilization true
  # clipAndRemesh: ~1.67M tets. Lengths in cm (mm recipe / 10).
  -mesh_coarsen_ratio 0.5
  -mesh_coarsen_hsiz 0.050
  -mesh_coarsen_hsiz_growth 1.4
  -mesh_coarsen_hmin_frac 0.80
  -dm_plex_metric_h_min 0.040
  -dm_plex_metric_h_max 0.50
  -dm_plex_metric_hausdorff_number 0.16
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
  -ksp_max_it 800
  -ksp_gmres_restart 200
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

# Same frequency as work4. vtk_monitor_dir is filled in work6_begin.
VTK=(
  -vtk_monitor
  -vtk_monitor_snes_interval 0
  -vtk_monitor_ts_interval 20
)

# Last-wins overlay for recipe names ending in _dt01.
# Frozen PHYSICS/COMMON stay dt=0.001, 20 steps, snes_max_it 8.
# ksp_max_it 800 / restart 200 already in PHYSICS; DT01 repeats them last-wins.
DT01=(
  -dt 0.01
  -ts_max_steps 100
  -ksp_max_it 800
  -snes_max_it 20
  -ksp_gmres_restart 200
)

# Last-wins overlays from recipe name (work6_run appends after COMMON).
# P2P1: Taylor-Hood, no SUPG/PSPG. COMMON stays degree 1 + stabilization true.
# R100: zero hsiz so ratio is used. Nominal 100x; work5 actual ~15.6x / 107k tets.
P2P1=(
  -vel_petscspace_degree 2
  -pres_petscspace_degree 1
  -stabilization false
)
R100=(
  -mesh_coarsen_hsiz 0
  -mesh_coarsen_ratio 0.01
)

RECIPE=""
NP=""
RUN_ID=""
LOG=""
LOGVIEW=""
OPTS=""
VTK_DIR=""
DT01_EXTRA=()

# Call after RECIPE is set. Fills DT01_EXTRA for work6_run last-wins.
work6_maybe_dt01() {
  DT01_EXTRA=()
  if [[ "${RECIPE}" == *_dt01 ]]; then
    DT01_EXTRA=("${DT01[@]}")
  fi
}

work6_begin() {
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

work6_run() {
  set -- -mesh_coarsen_profile work6 "$@"
  if [ -z "${RUN_ID}" ]; then
    echo "work6_begin RECIPE NP must be called first" >&2
    return 2
  fi
  if [ ! -x "${NS_EXO}" ]; then
    echo "missing ${NS_EXO}; make in ${NS_EXO_PROJECT} before submitting" >&2
    return 1
  fi
  local overlay=()
  if [[ "${RECIPE}" == *p2p1* ]]; then
    overlay+=("${P2P1[@]}")
  fi
  if [[ "${RECIPE}" == *r100* ]]; then
    overlay+=("${R100[@]}")
  fi
  {
    echo "=== recipe=${RECIPE} np=${NP} run_id=${RUN_ID} ==="
    echo "cwd=${CASE_DIR}"
    echo "work6=${WORK6}"
    echo "mesh=${MESH}"
    echo "ns_exo=${NS_EXO}"
    echo "vtk_dir=${VTK_DIR}"
    echo "started=$(date -Is)"
    echo "----- command -----"
    printf '%q ' mpiexec -n "${NP}" "${NS_EXO}" "$@" \
      -vtk_monitor_dir "${VTK_DIR}" \
      "${VIEW[@]}" \
      -log_view ":${LOGVIEW}" \
      -options_view_file "${OPTS}" \
      ${overlay[@]+"${overlay[@]}"}
    printf '\n----- output -----\n'
  } | tee "${LOG}"
  set +e
  mpiexec -n "${NP}" "${NS_EXO}" "$@" \
    -vtk_monitor_dir "${VTK_DIR}" \
    "${VIEW[@]}" \
    -log_view ":${LOGVIEW}" \
    -options_view_file "${OPTS}" \
    ${overlay[@]+"${overlay[@]}"} >>"${LOG}" 2>&1
  local rc=$?
  set -e
  echo "----- finished=$(date -Is) exit=${rc} run_id=${RUN_ID} -----" | tee -a "${LOG}"
  return "${rc}"
}
