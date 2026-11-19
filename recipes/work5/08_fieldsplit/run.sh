#!/usr/bin/env bash
# Velocity-pressure fieldsplit.
# Inner KSP must be prefixed: unprefixed -ksp_type fgmres -ksp_max_it 300
# otherwise leaks into the splits (~16 min/outer iteration on schur).
CASE_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${CASE_DIR}"
# shellcheck disable=SC1091
source "${CASE_DIR}/../common.sh"

RECIPE="${1:-fieldsplit}"
NP="${2:-16}"
work5_begin "${RECIPE}" "${NP}"

KSP=(
  -ksp_type fgmres
  -ksp_gmres_restart 100
)

case "${RECIPE}" in
  fieldsplit)
    PC=(
      -pc_type fieldsplit
      -fieldsplit_velocity_ksp_type preonly
      -fieldsplit_pressure_ksp_type preonly
    )
    ;;
  schur)
    PC=(
      -pc_type fieldsplit
      -pc_fieldsplit_type schur
      -pc_fieldsplit_schur_precondition selfp
      -pc_fieldsplit_schur_fact_type full
      -fieldsplit_velocity_ksp_type gmres
      -fieldsplit_velocity_ksp_rtol 1e-1
      -fieldsplit_velocity_ksp_max_it 15
      -fieldsplit_velocity_ksp_converged_maxits
      -fieldsplit_velocity_ksp_converged_reason
      -fieldsplit_velocity_pc_type gamg
      -fieldsplit_pressure_ksp_type gmres
      -fieldsplit_pressure_ksp_rtol 1e-1
      -fieldsplit_pressure_ksp_max_it 15
      -fieldsplit_pressure_ksp_converged_maxits
      -fieldsplit_pressure_ksp_converged_reason
      -fieldsplit_pressure_pc_type gamg
    )
    ;;
  schur_amg)
    # FULL + tight A00 (GAMG) + Hypre on selfp. Prefixes are field names, not 0/1.
    PC=(
      -pc_type fieldsplit
      -pc_fieldsplit_type schur
      -pc_fieldsplit_schur_precondition selfp
      -pc_fieldsplit_schur_fact_type full
      -fieldsplit_velocity_ksp_type gmres
      -fieldsplit_velocity_ksp_rtol 1e-4
      -fieldsplit_velocity_ksp_max_it 40
      -fieldsplit_velocity_ksp_converged_maxits
      -fieldsplit_velocity_pc_type gamg
      -fieldsplit_pressure_ksp_type preonly
      -fieldsplit_pressure_pc_type hypre
      -fieldsplit_pressure_pc_hypre_type boomeramg
      -fieldsplit_pressure_pc_hypre_boomeramg_coarsen_type HMIS
      -fieldsplit_pressure_pc_hypre_boomeramg_interp_type ext+i
      -fieldsplit_pressure_pc_hypre_boomeramg_truncfactor 0.3
      -fieldsplit_pressure_pc_hypre_boomeramg_P_max 5
      -fieldsplit_pressure_pc_hypre_boomeramg_strong_threshold 0.5
      -fieldsplit_pressure_pc_hypre_boomeramg_agg_nl 1
    )
    ;;
  schur_lower)
    # LOWER + both blocks preonly Hypre. Prefixes are field names, not 0/1.
    PC=(
      -pc_type fieldsplit
      -pc_fieldsplit_type schur
      -pc_fieldsplit_schur_precondition selfp
      -pc_fieldsplit_schur_fact_type lower
      -fieldsplit_velocity_ksp_type preonly
      -fieldsplit_velocity_pc_type hypre
      -fieldsplit_velocity_pc_hypre_type boomeramg
      -fieldsplit_velocity_pc_hypre_boomeramg_coarsen_type HMIS
      -fieldsplit_velocity_pc_hypre_boomeramg_interp_type ext+i
      -fieldsplit_velocity_pc_hypre_boomeramg_truncfactor 0.3
      -fieldsplit_velocity_pc_hypre_boomeramg_P_max 5
      -fieldsplit_velocity_pc_hypre_boomeramg_strong_threshold 0.5
      -fieldsplit_velocity_pc_hypre_boomeramg_agg_nl 1
      -fieldsplit_pressure_ksp_type preonly
      -fieldsplit_pressure_pc_type hypre
      -fieldsplit_pressure_pc_hypre_type boomeramg
      -fieldsplit_pressure_pc_hypre_boomeramg_coarsen_type HMIS
      -fieldsplit_pressure_pc_hypre_boomeramg_interp_type ext+i
      -fieldsplit_pressure_pc_hypre_boomeramg_truncfactor 0.3
      -fieldsplit_pressure_pc_hypre_boomeramg_P_max 5
      -fieldsplit_pressure_pc_hypre_boomeramg_strong_threshold 0.5
      -fieldsplit_pressure_pc_hypre_boomeramg_agg_nl 1
    )
    ;;
  schur_a00)
    # FULL + actually invert A00 (GAMG-GMRES) + Hypre on selfp.
    # Outer restart=max_it so FGMRES does not dump the Krylov space at 100.
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 300
    )
    PC=(
      -pc_type fieldsplit
      -pc_fieldsplit_type schur
      -pc_fieldsplit_schur_precondition selfp
      -pc_fieldsplit_schur_fact_type full
      -fieldsplit_velocity_ksp_type gmres
      -fieldsplit_velocity_ksp_rtol 1e-2
      -fieldsplit_velocity_ksp_max_it 80
      -fieldsplit_velocity_ksp_gmres_restart 80
      -fieldsplit_velocity_ksp_converged_maxits
      -fieldsplit_velocity_ksp_converged_reason
      -fieldsplit_velocity_pc_type gamg
      -fieldsplit_pressure_ksp_type preonly
      -fieldsplit_pressure_pc_type hypre
      -fieldsplit_pressure_pc_hypre_type boomeramg
      -fieldsplit_pressure_pc_hypre_boomeramg_coarsen_type HMIS
      -fieldsplit_pressure_pc_hypre_boomeramg_interp_type ext+i
      -fieldsplit_pressure_pc_hypre_boomeramg_truncfactor 0.3
      -fieldsplit_pressure_pc_hypre_boomeramg_P_max 5
      -fieldsplit_pressure_pc_hypre_boomeramg_strong_threshold 0.5
      -fieldsplit_pressure_pc_hypre_boomeramg_agg_nl 1
    )
    ;;
  schur_sp)
    # schur_a00 but invert selfp too: pressure preonly Hypre left outer FGMRES
    # stuck at rnorm~6. Velocity already hits 1e-2 in 2-3 its; tighten to 1e-4.
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 300
    )
    PC=(
      -pc_type fieldsplit
      -pc_fieldsplit_type schur
      -pc_fieldsplit_schur_precondition selfp
      -pc_fieldsplit_schur_fact_type full
      -fieldsplit_velocity_ksp_type gmres
      -fieldsplit_velocity_ksp_rtol 1e-4
      -fieldsplit_velocity_ksp_max_it 20
      -fieldsplit_velocity_ksp_gmres_restart 20
      -fieldsplit_velocity_ksp_converged_maxits
      -fieldsplit_velocity_ksp_converged_reason
      -fieldsplit_velocity_pc_type gamg
      -fieldsplit_pressure_ksp_type gmres
      -fieldsplit_pressure_ksp_rtol 1e-2
      -fieldsplit_pressure_ksp_max_it 20
      -fieldsplit_pressure_ksp_gmres_restart 20
      -fieldsplit_pressure_ksp_converged_maxits
      -fieldsplit_pressure_ksp_converged_reason
      -fieldsplit_pressure_pc_type hypre
      -fieldsplit_pressure_pc_hypre_type boomeramg
      -fieldsplit_pressure_pc_hypre_boomeramg_coarsen_type HMIS
      -fieldsplit_pressure_pc_hypre_boomeramg_interp_type ext+i
      -fieldsplit_pressure_pc_hypre_boomeramg_truncfactor 0.3
      -fieldsplit_pressure_pc_hypre_boomeramg_P_max 5
      -fieldsplit_pressure_pc_hypre_boomeramg_strong_threshold 0.5
      -fieldsplit_pressure_pc_hypre_boomeramg_agg_nl 1
    )
    ;;
  schur_a11)
    # ex62/ex69/ex46: FULL + a11 (PSPG A11 is the pressure Poisson).
    # Same inner KSP as schur_sp; only selfp -> a11.
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 300
    )
    PC=(
      -pc_type fieldsplit
      -pc_fieldsplit_type schur
      -pc_fieldsplit_schur_precondition a11
      -pc_fieldsplit_schur_fact_type full
      -fieldsplit_velocity_ksp_type gmres
      -fieldsplit_velocity_ksp_rtol 1e-4
      -fieldsplit_velocity_ksp_max_it 20
      -fieldsplit_velocity_ksp_gmres_restart 20
      -fieldsplit_velocity_ksp_converged_maxits
      -fieldsplit_velocity_ksp_converged_reason
      -fieldsplit_velocity_pc_type gamg
      -fieldsplit_pressure_ksp_type gmres
      -fieldsplit_pressure_ksp_rtol 1e-2
      -fieldsplit_pressure_ksp_max_it 20
      -fieldsplit_pressure_ksp_gmres_restart 20
      -fieldsplit_pressure_ksp_converged_maxits
      -fieldsplit_pressure_ksp_converged_reason
      -fieldsplit_pressure_pc_type hypre
      -fieldsplit_pressure_pc_hypre_type boomeramg
      -fieldsplit_pressure_pc_hypre_boomeramg_coarsen_type HMIS
      -fieldsplit_pressure_pc_hypre_boomeramg_interp_type ext+i
      -fieldsplit_pressure_pc_hypre_boomeramg_truncfactor 0.3
      -fieldsplit_pressure_pc_hypre_boomeramg_P_max 5
      -fieldsplit_pressure_pc_hypre_boomeramg_strong_threshold 0.5
      -fieldsplit_pressure_pc_hypre_boomeramg_agg_nl 1
    )
    ;;
  schur_a11v)
    # schur_a11 but invert convective A00: TS1 hit velocity max_it 20 and
    # outer FGMRES stalled after 1 it. Longer prefixed A00; EW so the
    # outer solve does not grind 300 times on a floor.
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 300
      -snes_ksp_ew
    )
    PC=(
      -pc_type fieldsplit
      -pc_fieldsplit_type schur
      -pc_fieldsplit_schur_precondition a11
      -pc_fieldsplit_schur_fact_type full
      -fieldsplit_velocity_ksp_type gmres
      -fieldsplit_velocity_ksp_rtol 1e-3
      -fieldsplit_velocity_ksp_max_it 80
      -fieldsplit_velocity_ksp_gmres_restart 80
      -fieldsplit_velocity_ksp_converged_maxits
      -fieldsplit_velocity_ksp_converged_reason
      -fieldsplit_velocity_pc_type gamg
      -fieldsplit_pressure_ksp_type gmres
      -fieldsplit_pressure_ksp_rtol 1e-2
      -fieldsplit_pressure_ksp_max_it 40
      -fieldsplit_pressure_ksp_gmres_restart 40
      -fieldsplit_pressure_ksp_converged_maxits
      -fieldsplit_pressure_ksp_converged_reason
      -fieldsplit_pressure_pc_type hypre
      -fieldsplit_pressure_pc_hypre_type boomeramg
      -fieldsplit_pressure_pc_hypre_boomeramg_coarsen_type HMIS
      -fieldsplit_pressure_pc_hypre_boomeramg_interp_type ext+i
      -fieldsplit_pressure_pc_hypre_boomeramg_truncfactor 0.3
      -fieldsplit_pressure_pc_hypre_boomeramg_P_max 5
      -fieldsplit_pressure_pc_hypre_boomeramg_strong_threshold 0.5
      -fieldsplit_pressure_pc_hypre_boomeramg_agg_nl 1
    )
    ;;
  schur_a11s|schur_a11s_dt01)
    # schur_a11 + GAMG level smoother Chebyshev -> Richardson(2)+SOR.
    # Prefix mg_levels so it does not leak into the outer FGMRES.
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 300
    )
    PC=(
      -pc_type fieldsplit
      -pc_fieldsplit_type schur
      -pc_fieldsplit_schur_precondition a11
      -pc_fieldsplit_schur_fact_type full
      -pc_fieldsplit_off_diag_use_amat
      -fieldsplit_velocity_ksp_type gmres
      -fieldsplit_velocity_ksp_rtol 1e-4
      -fieldsplit_velocity_ksp_max_it 20
      -fieldsplit_velocity_ksp_gmres_restart 20
      -fieldsplit_velocity_ksp_converged_maxits
      -fieldsplit_velocity_ksp_converged_reason
      -fieldsplit_velocity_pc_type gamg
      -fieldsplit_velocity_mg_levels_ksp_type richardson
      -fieldsplit_velocity_mg_levels_ksp_max_it 2
      -fieldsplit_velocity_mg_levels_ksp_rtol 0
      -fieldsplit_velocity_mg_levels_pc_type sor
      -fieldsplit_pressure_ksp_type gmres
      -fieldsplit_pressure_ksp_rtol 1e-2
      -fieldsplit_pressure_ksp_max_it 20
      -fieldsplit_pressure_ksp_gmres_restart 20
      -fieldsplit_pressure_ksp_converged_maxits
      -fieldsplit_pressure_ksp_converged_reason
      -fieldsplit_pressure_pc_type hypre
      -fieldsplit_pressure_pc_hypre_type boomeramg
      -fieldsplit_pressure_pc_hypre_boomeramg_coarsen_type HMIS
      -fieldsplit_pressure_pc_hypre_boomeramg_interp_type ext+i
      -fieldsplit_pressure_pc_hypre_boomeramg_truncfactor 0.3
      -fieldsplit_pressure_pc_hypre_boomeramg_P_max 5
      -fieldsplit_pressure_pc_hypre_boomeramg_strong_threshold 0.5
      -fieldsplit_pressure_pc_hypre_boomeramg_agg_nl 1
    )
    ;;
  schur_a11si)
    # schur_a11 + GAMG level GMRES(2)+bjacobi/ILU. Naked ILU on mpiaij
    # aborted (21805594); wrap like 01/06 subdomains.
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 300
    )
    PC=(
      -pc_type fieldsplit
      -pc_fieldsplit_type schur
      -pc_fieldsplit_schur_precondition a11
      -pc_fieldsplit_schur_fact_type full
      -pc_fieldsplit_off_diag_use_amat
      -fieldsplit_velocity_ksp_type gmres
      -fieldsplit_velocity_ksp_rtol 1e-4
      -fieldsplit_velocity_ksp_max_it 20
      -fieldsplit_velocity_ksp_gmres_restart 20
      -fieldsplit_velocity_ksp_converged_maxits
      -fieldsplit_velocity_ksp_converged_reason
      -fieldsplit_velocity_pc_type gamg
      -fieldsplit_velocity_mg_levels_ksp_type gmres
      -fieldsplit_velocity_mg_levels_ksp_max_it 2
      -fieldsplit_velocity_mg_levels_ksp_rtol 0
      -fieldsplit_velocity_mg_levels_pc_type bjacobi
      -fieldsplit_velocity_mg_levels_sub_pc_type ilu
      -fieldsplit_velocity_mg_levels_sub_pc_factor_shift_type nonzero
      -fieldsplit_pressure_ksp_type gmres
      -fieldsplit_pressure_ksp_rtol 1e-2
      -fieldsplit_pressure_ksp_max_it 20
      -fieldsplit_pressure_ksp_gmres_restart 20
      -fieldsplit_pressure_ksp_converged_maxits
      -fieldsplit_pressure_ksp_converged_reason
      -fieldsplit_pressure_pc_type hypre
      -fieldsplit_pressure_pc_hypre_type boomeramg
      -fieldsplit_pressure_pc_hypre_boomeramg_coarsen_type HMIS
      -fieldsplit_pressure_pc_hypre_boomeramg_interp_type ext+i
      -fieldsplit_pressure_pc_hypre_boomeramg_truncfactor 0.3
      -fieldsplit_pressure_pc_hypre_boomeramg_P_max 5
      -fieldsplit_pressure_pc_hypre_boomeramg_strong_threshold 0.5
      -fieldsplit_pressure_pc_hypre_boomeramg_agg_nl 1
    )
    ;;
  schur_a11sp)
    # schur_a11s + tighter pressure S^{-1} (rtol 1e-4, max_it 40).
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 300
    )
    PC=(
      -pc_type fieldsplit
      -pc_fieldsplit_type schur
      -pc_fieldsplit_schur_precondition a11
      -pc_fieldsplit_schur_fact_type full
      -pc_fieldsplit_off_diag_use_amat
      -fieldsplit_velocity_ksp_type gmres
      -fieldsplit_velocity_ksp_rtol 1e-4
      -fieldsplit_velocity_ksp_max_it 20
      -fieldsplit_velocity_ksp_gmres_restart 20
      -fieldsplit_velocity_ksp_converged_maxits
      -fieldsplit_velocity_ksp_converged_reason
      -fieldsplit_velocity_pc_type gamg
      -fieldsplit_velocity_mg_levels_ksp_type richardson
      -fieldsplit_velocity_mg_levels_ksp_max_it 2
      -fieldsplit_velocity_mg_levels_ksp_rtol 0
      -fieldsplit_velocity_mg_levels_pc_type sor
      -fieldsplit_pressure_ksp_type gmres
      -fieldsplit_pressure_ksp_rtol 1e-4
      -fieldsplit_pressure_ksp_max_it 40
      -fieldsplit_pressure_ksp_gmres_restart 40
      -fieldsplit_pressure_ksp_converged_maxits
      -fieldsplit_pressure_ksp_converged_reason
      -fieldsplit_pressure_pc_type hypre
      -fieldsplit_pressure_pc_hypre_type boomeramg
      -fieldsplit_pressure_pc_hypre_boomeramg_coarsen_type HMIS
      -fieldsplit_pressure_pc_hypre_boomeramg_interp_type ext+i
      -fieldsplit_pressure_pc_hypre_boomeramg_truncfactor 0.3
      -fieldsplit_pressure_pc_hypre_boomeramg_P_max 5
      -fieldsplit_pressure_pc_hypre_boomeramg_strong_threshold 0.5
      -fieldsplit_pressure_pc_hypre_boomeramg_agg_nl 1
    )
    ;;
  schur_a11s_p5|schur_a11s_p5_dt01)
    # schur_a11s with cheaper S^{-1}: a11sp showed tighter pressure
    # only slowed the run. Loosen to rtol 1e-1 / max_it 5.
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 300
    )
    PC=(
      -pc_type fieldsplit
      -pc_fieldsplit_type schur
      -pc_fieldsplit_schur_precondition a11
      -pc_fieldsplit_schur_fact_type full
      -pc_fieldsplit_off_diag_use_amat
      -fieldsplit_velocity_ksp_type gmres
      -fieldsplit_velocity_ksp_rtol 1e-4
      -fieldsplit_velocity_ksp_max_it 20
      -fieldsplit_velocity_ksp_gmres_restart 20
      -fieldsplit_velocity_ksp_converged_maxits
      -fieldsplit_velocity_ksp_converged_reason
      -fieldsplit_velocity_pc_type gamg
      -fieldsplit_velocity_mg_levels_ksp_type richardson
      -fieldsplit_velocity_mg_levels_ksp_max_it 2
      -fieldsplit_velocity_mg_levels_ksp_rtol 0
      -fieldsplit_velocity_mg_levels_pc_type sor
      -fieldsplit_pressure_ksp_type gmres
      -fieldsplit_pressure_ksp_rtol 1e-1
      -fieldsplit_pressure_ksp_max_it 5
      -fieldsplit_pressure_ksp_gmres_restart 5
      -fieldsplit_pressure_ksp_converged_maxits
      -fieldsplit_pressure_ksp_converged_reason
      -fieldsplit_pressure_pc_type hypre
      -fieldsplit_pressure_pc_hypre_type boomeramg
      -fieldsplit_pressure_pc_hypre_boomeramg_coarsen_type HMIS
      -fieldsplit_pressure_pc_hypre_boomeramg_interp_type ext+i
      -fieldsplit_pressure_pc_hypre_boomeramg_truncfactor 0.3
      -fieldsplit_pressure_pc_hypre_boomeramg_P_max 5
      -fieldsplit_pressure_pc_hypre_boomeramg_strong_threshold 0.5
      -fieldsplit_pressure_pc_hypre_boomeramg_agg_nl 1
    )
    ;;
  schur_a11s_lo)
    # schur_a11s with LOWER: A00 is now 1-2 its, so skip the second
    # velocity solve per apply. Old schur_lower failed on preonly Hypre.
    KSP=(
      -ksp_type fgmres
      -ksp_gmres_restart 300
    )
    PC=(
      -pc_type fieldsplit
      -pc_fieldsplit_type schur
      -pc_fieldsplit_schur_precondition a11
      -pc_fieldsplit_schur_fact_type lower
      -pc_fieldsplit_off_diag_use_amat
      -fieldsplit_velocity_ksp_type gmres
      -fieldsplit_velocity_ksp_rtol 1e-4
      -fieldsplit_velocity_ksp_max_it 20
      -fieldsplit_velocity_ksp_gmres_restart 20
      -fieldsplit_velocity_ksp_converged_maxits
      -fieldsplit_velocity_ksp_converged_reason
      -fieldsplit_velocity_pc_type gamg
      -fieldsplit_velocity_mg_levels_ksp_type richardson
      -fieldsplit_velocity_mg_levels_ksp_max_it 2
      -fieldsplit_velocity_mg_levels_ksp_rtol 0
      -fieldsplit_velocity_mg_levels_pc_type sor
      -fieldsplit_pressure_ksp_type gmres
      -fieldsplit_pressure_ksp_rtol 1e-2
      -fieldsplit_pressure_ksp_max_it 20
      -fieldsplit_pressure_ksp_gmres_restart 20
      -fieldsplit_pressure_ksp_converged_maxits
      -fieldsplit_pressure_ksp_converged_reason
      -fieldsplit_pressure_pc_type hypre
      -fieldsplit_pressure_pc_hypre_type boomeramg
      -fieldsplit_pressure_pc_hypre_boomeramg_coarsen_type HMIS
      -fieldsplit_pressure_pc_hypre_boomeramg_interp_type ext+i
      -fieldsplit_pressure_pc_hypre_boomeramg_truncfactor 0.3
      -fieldsplit_pressure_pc_hypre_boomeramg_P_max 5
      -fieldsplit_pressure_pc_hypre_boomeramg_strong_threshold 0.5
      -fieldsplit_pressure_pc_hypre_boomeramg_agg_nl 1
    )
    ;;
  *)
    echo "unknown recipe '${RECIPE}' (fieldsplit|schur|schur_amg|schur_lower|schur_a00|schur_sp|schur_a11|schur_a11v|schur_a11s|schur_a11s_dt01|schur_a11si|schur_a11sp|schur_a11s_p5|schur_a11s_p5_dt01|schur_a11s_lo)" >&2
    exit 1
    ;;
esac

work5_maybe_dt01
# DT01 restart 200 would last-wins over this class's restart 300; match new max_it.
if [[ "${RECIPE}" == *_dt01 ]]; then
  DT01_EXTRA+=(-ksp_gmres_restart 800)
fi
work5_run \
  "${COMMON[@]}" \
  -parmmg_coarsen_levels 0 \
  "${PHYSICS[@]}" \
  "${KSP[@]}" \
  "${PC[@]}" \
  "${VTK[@]}" \
  ${DT01_EXTRA[@]+"${DT01_EXTRA[@]}"} \
  "${@:3}"
