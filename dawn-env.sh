#!/bin/bash

# Prefer the frozen Dawn dependency when available; allow an explicit dependency elsewhere.
project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
compiler="${DAWN_GCC_ROOT:-/public/software/compiler/devtoolset-11/root/usr}"
if [[ -n "${NS_EXO_PETSC_DIR:-}" ]]; then
  export PETSC_DIR="$NS_EXO_PETSC_DIR"
elif [[ -r "$project_dir/baseline/petsc/arch-linux-c-release-plex/lib/petsc/conf/petscvariables" ]]; then
  export PETSC_DIR="$project_dir/baseline/petsc"
  export PETSC_ARCH=arch-linux-c-release-plex
elif [[ -z "${PETSC_DIR:-}" ]]; then
  echo "Set PETSC_DIR (and PETSC_ARCH for a source build), then source ./dawn-env.sh." >&2
  return 1 2>/dev/null || exit 1
fi
if [[ "${NS_EXO_PETSC_ARCH+x}" ]]; then
  export PETSC_ARCH="$NS_EXO_PETSC_ARCH"
elif [[ ! "${PETSC_ARCH+x}" ]]; then
  if [[ -r "$PETSC_DIR/lib/petsc/conf/petscvariables" ]]; then
    export PETSC_ARCH=""
  else
    export PETSC_ARCH=arch-linux-c-release-plex
  fi
fi
if [[ ! -r "$PETSC_DIR/${PETSC_ARCH}/lib/petsc/conf/petscvariables" ]]; then
  echo "PETSc configuration not found under PETSC_DIR=$PETSC_DIR PETSC_ARCH=$PETSC_ARCH." >&2
  return 1 2>/dev/null || exit 1
fi
if [[ -x "$compiler/bin/g++" ]]; then
  export PATH="$compiler/bin:$PATH"
  export LD_LIBRARY_PATH="$compiler/lib64${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
fi
export PATH="$PETSC_DIR/${PETSC_ARCH}/bin:$PATH"
export LD_LIBRARY_PATH="$PETSC_DIR/${PETSC_ARCH}/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
if [[ -z "${BENCH_PYTHON:-}" ]]; then
  if [[ -x /work1/siat_crl_2/SHYX/SoftWare/miniconda3/bin/python ]]; then
    export BENCH_PYTHON=/work1/siat_crl_2/SHYX/SoftWare/miniconda3/bin/python
  else
    export BENCH_PYTHON="$(command -v python3)"
  fi
fi
unset project_dir compiler
