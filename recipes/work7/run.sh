#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
cd -- "$project"

method="${1:?usage: run.sh asm|hand|centerline|parmmg [ranks] [shared PETSc flags]}"
ranks="${2:-${SLURM_NTASKS:-30}}"
phase="${BENCH_PHASE:-linear}"
composition="${BENCH_COMPOSITION:-multiplicative}"
coarse_weight="${BENCH_COARSE_WEIGHT:-1}"
parmmg_hsiz="${BENCH_PARMMG_HSIZ:-0.08}"
suite="${BENCH_SUITE:-$project/runs/${SLURM_JOB_ID:-local-$$}}"
exe="${BENCH_EXE:-$project/ns_fem}"

case "$phase" in mesh|setup|linear|transient) ;; *) echo "unknown phase $phase" >&2; exit 2 ;; esac
case "$composition" in
  additive|multiplicative) ;;
  compare)
    [[ "$phase" == linear && "$method" != asm ]] ||
      { echo "compare requires the linear phase and a method with a coarse space" >&2; exit 2; }
    ;;
  *) echo "unknown composition $composition" >&2; exit 2 ;;
esac
[[ "$ranks" =~ ^[1-9][0-9]*$ ]] || { echo "invalid rank count $ranks" >&2; exit 2; }
case "$method" in
  asm)        coarse=() ;;
  hand)       coarse=(-mesh_coarse "$hand" -mesh_coarse_repart wrap) ;;
  centerline) coarse=(-centerline "$graph" -centerline_full_pressure) ;;
  parmmg)
    (( ranks > 1 )) || { echo "ParMMG needs at least two MPI ranks" >&2; exit 2; }
    coarse=(-parmmg_coarsen_levels 1 -mesh_coarsen_hsiz "$parmmg_hsiz"
            -mesh_coarsen_hmin_frac 0.8 -dm_plex_metric_num_iterations 1 -dm_plex_metric_nobalancing)
    ;;
  *) echo "unknown method $method" >&2; exit 2 ;;
esac

shared=(
  -bench_phase "$phase"
  -bench_composition "$composition"
  -mesh "$fine" -bc_config "$boundary" -physics ns -nu 0.03 -dt 0.001
  -outlet_bc rc -outlet_wk_consistent_jacobian -outlet_wk_pv 0
  -petscpartitioner_type parmetis -dm_plex_hash_location
  -mesh_fine_overlap 1 -mesh_coarse_overlap 1
  -vel_petscspace_degree 1 -pres_petscspace_degree 1 -stabilization
  -ts_type bdf -ts_bdf_order 2 -ts_adapt_type none -ts_max_steps 1
  -ts_max_snes_failures 1 -ts_max_step_rejections 0 -ts_monitor -ts_converged_reason
  -snes_type newtonls -snes_rtol 1e-4 -snes_atol 1e-6 -snes_stol 0
  -snes_max_it 20 -snes_monitor_short -snes_converged_reason
  -ksp_type fgmres -ksp_pc_side right -ksp_gmres_restart 140
  -ksp_rtol 1e-4 -ksp_atol 1e-6 -ksp_max_it 600 -ksp_converged_reason
  -pc_type asm -pc_asm_type restrict -pc_asm_dm_subdomains
  -sub_ksp_type preonly -sub_pc_type ilu -sub_pc_factor_levels 3 -sub_pc_factor_shift_type nonzero
)
for option in "${@:3}"; do
  case "${option%%=*}" in
    -mesh|-mesh_coarse|-mesh_coarse_repart|-mesh_repart_both|-mesh_coarsen_serial_first|\
    -centerline|-centerline_galerkin|-centerline_residual|-centerline_setup_only|\
    -parmmg_coarsen_levels|-mesh_coarsen_hsiz|-bench_phase|-bench_composition|-bench_coarse_weight|-pc_type|-pc_asm_overlap|\
    -pc_asm_dm_subdomains|-ksp_converged_maxits|-ksp_error_if_not_converged)
      echo "option $option would change the benchmark structure or hide a failed solve" >&2
      exit 2 ;;
    -ksp_guess_type|-ksp_guess_knoll|-ksp_initial_guess_nonzero|-ksp_diagonal_scale|-ksp_diagonal_scale_fix)
      if [[ "$composition" == compare ]]; then
        echo "option $option conflicts with the fixed-system, zero-initial-guess comparison" >&2
        exit 2
      fi ;;
  esac
done

[[ -x "$exe" ]] || { echo "Build ns_fem from the ns-exo directory first" >&2; exit 2; }
mkdir -p -- "$suite"
log="$suite/$method.log"
[[ ! -e "$log" ]] || { echo "log already exists: $log" >&2; exit 2; }
command=(mpiexec -n "$ranks" "$exe" "${shared[@]}" ${coarse[@]+"${coarse[@]}"})
if [[ "$method" != asm ]]; then command+=(-bench_coarse_weight "$coarse_weight"); fi
command+=("${@:3}" -log_view ":$suite/$method.logview" -options_view)
shared_hash=$(printf '%s\0' "${shared[@]}" "${@:3}" | sha256sum)

{
  printf 'BENCH run method=%s phase=%s composition=%s ranks=%s host=%s job=%s coarse_weight=%s parmmg_hsiz=%s shared_sha256=%s\n' \
    "$method" "$phase" "$composition" "$ranks" "$(hostname)" "${SLURM_JOB_ID:-local}" "$coarse_weight" "$parmmg_hsiz" "${shared_hash%% *}"
  printf 'BENCH command'
  printf ' %q' "${command[@]}"
  printf '\n'
} >"$log"
echo "$log"
rc=0
/usr/bin/time -f 'BENCH process wall_s=%e launcher_maxrss_kb=%M' "${command[@]}" >>"$log" 2>&1 || rc=$?
printf 'BENCH exit code=%s\n' "$rc" >>"$log"
exit "$rc"
