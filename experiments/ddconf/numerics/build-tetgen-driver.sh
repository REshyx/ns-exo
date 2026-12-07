#!/usr/bin/env bash
set -euo pipefail
source_dir="${1:?supply pinned external TetGen-1.6 directory containing tetgen.h and libtet.a}"
output="${2:?supply output executable path}"
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
[[ -f "$source_dir/tetgen.h" && -f "$source_dir/libtet.a" ]] || { echo 'missing TetGen header/library' >&2; exit 2; }
[[ ! -e "$output" ]] || { echo 'refusing to overwrite an existing executable' >&2; exit 2; }
mkdir -p -- "$(dirname -- "$output")"
"${CXX:-g++}" -std=c++11 -O2 -DTETLIBRARY -I"$source_dir" "$here/tetgen_driver.cxx" "$source_dir/libtet.a" -o "$output"
sha256sum -- "$here/tetgen_driver.cxx" "$source_dir/tetgen.h" "$source_dir/tetgen.cxx" "$source_dir/predicates.cxx" "$source_dir/LICENSE" "$source_dir/libtet.a" "$output" > "$output.sha256"
