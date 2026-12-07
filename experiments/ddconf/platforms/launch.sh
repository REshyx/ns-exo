#!/usr/bin/env bash
set -euo pipefail
[[ $# -ge 3 ]] || { echo 'usage: launch.sh local|dawn|szcs RANKS EXECUTABLE [ARGS...]' >&2; exit 2; }
platform=$1
here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
project=$(cd -- "$here/../../.." && pwd -P)
case "$platform" in
  local|dawn|szcs) ;;
  *) echo "Unknown platform: $platform" >&2; exit 2 ;;
esac
if [[ -n ${NS_EXO_PLATFORM_ENV:-} ]]; then
  [[ -r $NS_EXO_PLATFORM_ENV ]] || { echo 'NS_EXO_PLATFORM_ENV is unreadable' >&2; exit 2; }
  source "$NS_EXO_PLATFORM_ENV"
elif [[ $platform == szcs ]]; then
  found=''
  for candidate in "$project/../jobs/szcs-env.sh" "$project/../../jobs/szcs-env.sh"; do
    if [[ -r $candidate ]]; then found=$candidate; break; fi
  done
  [[ -n $found ]] || { echo 'Set NS_EXO_PLATFORM_ENV to the installed szcs environment script' >&2; exit 2; }
  export NS_EXO_PLATFORM_ENV=$found
  source "$found"
fi
if [[ $platform == dawn || $platform == szcs ]]; then source "$project/dawn-env.sh"; fi
# A borrowed work7 shell must never force the remote launcher into local fork.
unset HYDRA_LAUNCHER HYDRA_BOOTSTRAP
export OMP_NUM_THREADS=${DDCONF_THREADS:-1} OMP_DYNAMIC=FALSE
export OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 BLAS_NUM_THREADS=1
"${BENCH_PYTHON:-python3}" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else "ddconf platform tools require Python >= 3.8; select BENCH_PYTHON explicitly")'
exec "${BENCH_PYTHON:-python3}" "$here/launch.py" "$@"
