#!/usr/bin/env bash
# Geometric two-level Schwarz: fine ASM + coarse ASM (not a 3-level MG).
# Match the 21797945 trial that finished 20 steps: GMRES(2)+ILU(2) on the
# fine level, iterative GMRES coarse (not Chebyshev, not preonly, not LU).
# Coarse ILU fill is 0 (work4); 05 uses 1 because it has an extra geometric level.
CASE_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${CASE_DIR}"
# shellcheck disable=SC1091
source "${CASE_DIR}/../common.sh"

RECIPE="${1:-asm_coarse}"
NP="${2:-16}"
work5_begin "${RECIPE}" "${NP}"

KSP=(
  -ksp_type fgmres
  -ksp_gmres_restart 100
)

# Do not pass -pc_asm_overlap with dm_subdomains: SetFromOptions forces
# dm_subdomains=FALSE if overlap appears. Halo comes from -dm_distribute_overlap 1.
PC_FINE=(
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
  -mg_coarse_pc_type asm
  -mg_coarse_pc_asm_dm_subdomains
  -mg_coarse_sub_pc_type ilu
  -mg_coarse_sub_pc_factor_levels 0
  -mg_coarse_sub_pc_factor_shift_type nonzero
)
PC_SMOOTH=(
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
)
PC_COARSE_MUMPS=(
  -mg_coarse_ksp_type preonly
  -mg_coarse_pc_type lu
  -mg_coarse_pc_factor_mat_solver_type mumps
  -mg_coarse_mat_mumps_icntl_14 50
  -mg_coarse_mat_mumps_icntl_24 1
)
PC_COARSE_REDUN=(
  -mg_coarse_ksp_type preonly
  -mg_coarse_pc_type redundant
  -mg_coarse_redundant_pc_type lu
)

EXTRA=()
COARSEN_LEVELS=1
PROBE=0
KNOWN="asm_coarse|asm_coarse_c10|asm_coarse_c5|asm_coarse_c5_dt01|asm_coarse_c3|asm_coarse_c5_g1|asm_coarse_r25|probe_r10|probe_r50|probe_r100|probe_r200|probe_r500|probe_r1000|probe_r2000|probe_r5000|probe_r10000|probe_l2_r10|probe_r10_bal|probe_r10_serial|asm_coarse_c5_r10_dt01|asm_coarse_c5_r50_dt01|asm_coarse_c5_r100_dt01|asm_coarse_c5_r200_dt01|asm_coarse_c5_r10000_dt01|asm_coarse_mumps_r10_dt01|asm_coarse_mumps_r50_dt01|asm_coarse_mumps_r100_dt01|asm_coarse_redun_r10_dt01|asm_coarse_redun_r50_dt01|asm_coarse_redun_r100_dt01|asm_coarse_c5_l2_r10_dt01|asm_coarse_c5_r10_lag2_dt01|asm_coarse_c5_r50_lag2_dt01|asm_coarse_c5_r100_lag2_dt01|asm_coarse_c5_r50_bal_dt01|asm_coarse_c5_r100_bal_dt01|asm_coarse_c30_r50_dt01|asm_coarse_c5_r100_ov0_dt01|asm_coarse_c5_r100_ov2_dt01|asm_coarse_c5_r100_f1_dt01|asm_coarse_c5_r100_c1_dt01"

case "${RECIPE}" in
  asm_coarse)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 30
    )
    ;;
  asm_coarse_c10)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 10
    )
    ;;
  asm_coarse_c5|asm_coarse_c5_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
    )
    ;;
  asm_coarse_c3)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 3
    )
    ;;
  asm_coarse_c5_g1)
    # c5 winner, but fine smoother GMRES(1) instead of (2); last-wins on max_it.
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
      -mg_levels_ksp_max_it 1
    )
    ;;
  asm_coarse_r25)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 30
    )
    EXTRA=(-mesh_coarsen_ratio 0.25)
    ;;
  probe_r10)
    PROBE=1
    EXTRA=("${R10[@]}" -mesh_coarsen_only)
    ;;
  probe_r50)
    PROBE=1
    EXTRA=("${R50[@]}" -mesh_coarsen_only)
    ;;
  probe_r100)
    PROBE=1
    EXTRA=("${R100[@]}" -mesh_coarsen_only)
    ;;
  probe_r200)
    PROBE=1
    EXTRA=("${R200[@]}" -mesh_coarsen_only)
    ;;
  probe_r500)
    PROBE=1
    EXTRA=("${R500[@]}" -mesh_coarsen_only)
    ;;
  probe_r1000)
    PROBE=1
    EXTRA=("${R1000[@]}" -mesh_coarsen_only)
    ;;
  probe_r2000)
    PROBE=1
    EXTRA=("${R2000[@]}" -mesh_coarsen_only)
    ;;
  probe_r5000)
    PROBE=1
    EXTRA=("${R5000[@]}" -mesh_coarsen_only)
    ;;
  probe_r10000)
    PROBE=1
    EXTRA=("${R10000[@]}" -mesh_coarsen_only)
    ;;
  probe_l2_r10)
    PROBE=1
    COARSEN_LEVELS=2
    EXTRA=("${R10[@]}" -mesh_coarsen_only)
    ;;
  probe_r10_bal)
    PROBE=1
    EXTRA=("${R10[@]}" -mesh_coarsen_only -dm_plex_metric_nobalancing 0)
    ;;
  probe_r10_serial)
    PROBE=1
    EXTRA=("${R10[@]}" -mesh_coarsen_only -mesh_coarsen_serial_first)
    ;;
  asm_coarse_c5_r10_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
    )
    EXTRA=("${R10[@]}")
    ;;
  asm_coarse_c5_r50_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
    )
    EXTRA=("${R50[@]}")
    ;;
  asm_coarse_c5_r100_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
    )
    EXTRA=("${R100[@]}")
    ;;
  asm_coarse_c5_r200_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
    )
    EXTRA=("${R200[@]}")
    ;;
  asm_coarse_c5_r10000_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
    )
    EXTRA=("${R10000[@]}")
    ;;
  asm_coarse_c5_r100_ov0_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
    )
    EXTRA=("${R100[@]}" -dm_distribute_overlap 0)
    ;;
  asm_coarse_c5_r100_ov2_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
    )
    EXTRA=("${R100[@]}" -dm_distribute_overlap 2)
    ;;
  asm_coarse_c5_r100_f1_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
      -mg_levels_sub_pc_factor_levels 1
    )
    EXTRA=("${R100[@]}")
    ;;
  asm_coarse_c5_r100_c1_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
      -mg_coarse_sub_pc_factor_levels 1
    )
    EXTRA=("${R100[@]}")
    ;;
  asm_coarse_mumps_r10_dt01)
    PC=(
      "${PC_SMOOTH[@]}"
      "${PC_COARSE_MUMPS[@]}"
    )
    EXTRA=("${R10[@]}")
    ;;
  asm_coarse_mumps_r50_dt01)
    PC=(
      "${PC_SMOOTH[@]}"
      "${PC_COARSE_MUMPS[@]}"
    )
    EXTRA=("${R50[@]}")
    ;;
  asm_coarse_mumps_r100_dt01)
    PC=(
      "${PC_SMOOTH[@]}"
      "${PC_COARSE_MUMPS[@]}"
    )
    EXTRA=("${R100[@]}")
    ;;
  asm_coarse_redun_r10_dt01)
    PC=(
      "${PC_SMOOTH[@]}"
      "${PC_COARSE_REDUN[@]}"
    )
    EXTRA=("${R10[@]}")
    ;;
  asm_coarse_redun_r50_dt01)
    PC=(
      "${PC_SMOOTH[@]}"
      "${PC_COARSE_REDUN[@]}"
    )
    EXTRA=("${R50[@]}")
    ;;
  asm_coarse_redun_r100_dt01)
    PC=(
      "${PC_SMOOTH[@]}"
      "${PC_COARSE_REDUN[@]}"
    )
    EXTRA=("${R100[@]}")
    ;;
  asm_coarse_c5_l2_r10_dt01)
    COARSEN_LEVELS=2
    PC=(
      "${PC_FINE[@]}"
      -pc_mg_levels 3
      -mg_coarse_ksp_max_it 5
    )
    EXTRA=("${R10[@]}")
    ;;
  asm_coarse_c5_r10_lag2_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
    )
    EXTRA=("${R10[@]}" -snes_lag_preconditioner 2)
    ;;
  asm_coarse_c5_r50_lag2_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
    )
    EXTRA=("${R50[@]}" -snes_lag_preconditioner 2)
    ;;
  asm_coarse_c5_r100_lag2_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
    )
    EXTRA=("${R100[@]}" -snes_lag_preconditioner 2)
    ;;
  asm_coarse_c5_r50_bal_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
    )
    EXTRA=("${R50[@]}" -dm_plex_metric_nobalancing 0)
    ;;
  asm_coarse_c5_r100_bal_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 5
    )
    EXTRA=("${R100[@]}" -dm_plex_metric_nobalancing 0)
    ;;
  asm_coarse_c30_r50_dt01)
    PC=(
      "${PC_FINE[@]}"
      -mg_coarse_ksp_max_it 30
    )
    EXTRA=("${R50[@]}")
    ;;
  *)
    echo "unknown recipe '${RECIPE}' (${KNOWN})" >&2
    exit 1
    ;;
esac

work5_maybe_dt01
HIER_VTK=(-mesh_hierarchy_vtk_dir "${VTK_DIR}")
# ${arr[@]+"${arr[@]}"} : bash 4.2 + set -u treats empty EXTRA[@] as unbound.
if [ "${PROBE}" -eq 1 ]; then
  work5_run \
    "${COMMON[@]}" \
    ${EXTRA[@]+"${EXTRA[@]}"} \
    -parmmg_coarsen_levels "${COARSEN_LEVELS}" \
    ${HIER_VTK[@]+"${HIER_VTK[@]}"} \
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
