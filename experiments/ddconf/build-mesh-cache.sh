#!/usr/bin/env bash
set -euo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
exec "${BENCH_PYTHON:-python3}" "$here/mesh_cache.py" build "$@"
