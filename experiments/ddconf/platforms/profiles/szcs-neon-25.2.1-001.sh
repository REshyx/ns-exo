#!/usr/bin/env bash
# Candidate runtime profile for a NEW campaign. No compute qualification is
# implied. Source this before public run.py and use it as NS_EXO_PLATFORM_ENV.
# Keep the site script and frozen applications unchanged.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  echo 'Source this runtime profile from bash.' >&2
  exit 2
fi

_ddconf_neon_site=/home/share/nsls_chenrl/ns-exo-port-20261119/jobs/szcs-env.sh
if ! printf '%s  %s\n' dd817d0b65246291da98bbef8480729ab81063fc73fa0653a6cf9faa0c1d5df4 "$_ddconf_neon_site" | sha256sum --check --status -; then
  echo 'DDCONF_KML_PROFILE site environment fingerprint mismatch' >&2
  return 2
fi
if ! source "$_ddconf_neon_site"; then
  echo 'DDCONF_KML_PROFILE site environment failed' >&2
  return 2
fi

_ddconf_neon_root=/work_ssd/software/HPCKit/25.2.1/kml/gcc
_ddconf_neon_dirs=(
  "$_ddconf_neon_root/lib/neon"
  "$_ddconf_neon_root/lib/neon/kblas/multi"
  "$_ddconf_neon_root/lib/neon/kspblas/multi"
  "$_ddconf_neon_root/lib/noarch/kvml/single"
  "$_ddconf_neon_root/lib/noarch"
  "$_ddconf_neon_root/lib"
)
_ddconf_neon_prefix=
for _ddconf_neon_dir in "${_ddconf_neon_dirs[@]}"; do
  if [[ ! -d $_ddconf_neon_dir ]]; then
    echo "DDCONF_KML_PROFILE missing directory: $_ddconf_neon_dir" >&2
    return 2
  fi
  _ddconf_neon_prefix+="${_ddconf_neon_prefix:+:}$_ddconf_neon_dir"
done

# Remove inherited KML paths before adding the complete pinned set. This is
# idempotent when launch.sh sources this profile again. Preserve other stacks.
_ddconf_neon_paths() {
  local _ddconf_neon_item _ddconf_neon_rest=
  local -a _ddconf_neon_items
  IFS=: read -r -a _ddconf_neon_items <<< "$1"
  for _ddconf_neon_item in "${_ddconf_neon_items[@]}"; do
    [[ -n $_ddconf_neon_item ]] || continue
    case $_ddconf_neon_item in
      "$_ddconf_neon_root/lib"|"$_ddconf_neon_root/lib/"*) continue ;;
    esac
    _ddconf_neon_rest+=":$_ddconf_neon_item"
  done
  printf '%s%s' "$_ddconf_neon_prefix" "$_ddconf_neon_rest"
}
export LD_LIBRARY_PATH="$(_ddconf_neon_paths "${LD_LIBRARY_PATH:-}")"
export LIBRARY_PATH="$(_ddconf_neon_paths "${LIBRARY_PATH:-}")"
export KMLROOT="$_ddconf_neon_root"

# This checks the sourcing process's readable files. Per-rank runtime identity
# and hardware qualification remain separate actual compute gates.
if ! sha256sum --check --status <<'DDCONF_NEON_SHA256'
869e6880c89965cb0b9e81a80545464572bb2f8410cdda642422519c16631b07  /work_ssd/software/HPCKit/25.2.1/kml/gcc/lib/neon/libkscalapack.so.25.2.1
a52612dd8a3eb16aee9fdadec5e2e32f7a04c23ac973a0f380ab5587841af12d  /work_ssd/software/HPCKit/25.2.1/kml/gcc/lib/neon/libkscalapack_full.so
f030e103e89e0e28d4bd7a7b75a7bfeb77b34ce1bbddb7d7aaa3eee10a08cb4d  /work_ssd/software/HPCKit/25.2.1/kml/gcc/lib/neon/kblas/multi/libkblas.so.25.2.1
c49f22b23986c296378b43d5229637a2cdc93c2f1096d78f55ef20b8c55f56c1  /work_ssd/software/HPCKit/25.2.1/kml/gcc/lib/neon/libklapack.so.25.2.1
b251663cbe1017e3ac4378cbbc769ef70b8c7410d75b92c0d25800cd9c6da467  /work_ssd/software/HPCKit/25.2.1/kml/gcc/lib/neon/libklapack_full.so
382069d86d01953925b9b3f13585e160d63287b3a14ada2ecb368e7f05516173  /work_ssd/software/HPCKit/25.2.1/kml/gcc/lib/neon/libkservice.so.25.2.1
5c4adfc27c9c0e7f5ffbed619d02e221dddb28431c26ca035419a08d86dd4bde  /work_ssd/software/HPCKit/25.2.1/kml/gcc/lib/noarch/libkm.so.25.2.1
DDCONF_NEON_SHA256
then
  echo 'DDCONF_KML_PROFILE reviewed library fingerprint mismatch' >&2
  return 2
fi

export NS_EXO_KML_PROFILE=szcs-neon-25.2.1-001
unset -f _ddconf_neon_paths
unset _ddconf_neon_site _ddconf_neon_root _ddconf_neon_dirs
unset _ddconf_neon_prefix _ddconf_neon_dir
