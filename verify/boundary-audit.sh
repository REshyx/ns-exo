#!/bin/bash
set -euo pipefail
project=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
source "$project/dawn-env.sh"
export HYDRA_LAUNCHER=fork OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
baseline="$project/baseline/boundary-config"

for case_name in round-tube work6-rcrl cl-paper schur-amg; do
  case_dir="$baseline/$case_name"
  read -r target < "$case_dir/solver.txt"
  for version in legacy config; do
    dir="$case_dir/audit/$version"
    mkdir -p -- "$dir"
    cd -- "$dir"
    mapfile -t args < "$case_dir/$version.args"
    mpiexec -n 1 "$baseline/candidate-final/$target" "${args[@]}" -bc_audit_only -options_view false < /dev/null > solver.log 2>&1 || {
      tail -80 solver.log >&2
      exit 1
    }
    grep '^BC_AUDIT ' solver.log > "$case_dir/$version.boundaries"
  done
  diff -u "$case_dir/legacy.boundaries" "$case_dir/config.boundaries"
  sides=$(grep -cE '^BC_AUDIT (inlet|wall|outlet) id=' "$case_dir/config.boundaries")
  wk=$(grep -cE '^BC_AUDIT wk id=' "$case_dir/config.boundaries" || true)
  test "$sides" -gt 0
  printf 'OK %s - %s side sets, %s Windkessel rows\n' "$case_name" "$sides" "$wk"
done
