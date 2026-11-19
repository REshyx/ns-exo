#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
export BENCH_PROJECT="$(cd -- "$script_dir/../../.." && pwd -P)"
project="$BENCH_PROJECT"
source "$project/dawn-env.sh"
mode="${1:?usage: run.sh paired size [PETSc flags] or run.sh bifurcation y30|y65|case-directory [PETSc flags]}"
shift
export BENCH_COMPOSITION=multiplicative BENCH_COARSE_WEIGHT=1
case "$mode" in
  paired)
    export BENCH_PARMMG_HSIZ="${1:?ParMMG target edge size required}"
    shift
    export BENCH_CASE=medium BENCH_PHASE=linear
    export BENCH_FINE_MESH="$project/geometry/patient/cm/clipAndRemesh_petsc_cm.e"
    export BENCH_HAND_MESH="$project/geometry/patient/cm/clipAndRemeshCoarse1_cm.e"
    export BENCH_CENTERLINE_GRAPH="$project/geometry/patient/cm/centerline_graph.txt"
    export BENCH_BC_CONFIG="$project/cases/boundary/cl-paper/boundary.json"
    variants=(parmmg hand)
    coarse_inputs=("$BENCH_HAND_MESH")
    ;;
  bifurcation)
    case_input="${1:?supply y30, y65, or a directory containing fine.e, graph.txt and boundary.json}"
    shift
    case "$case_input" in
      y30|y65)
        case_dir="$project/geometry/$case_input"
        boundary="$project/cases/boundary/$case_input/boundary.json"
        export BENCH_CASE="$case_input"
        ;;
      *)
        case_dir="$(cd -- "$case_input" && pwd -P)"
        boundary="$case_dir/boundary.json"
        export BENCH_CASE=y30
        ;;
    esac
    export BENCH_FINE_MESH="$case_dir/fine.e"
    export BENCH_CENTERLINE_GRAPH="$case_dir/graph.txt"
    export BENCH_BC_CONFIG="$boundary"
    export BENCH_PHASE="${BENCH_PHASE:-linear}"
    variants=(asm coarse-off coarse-off-matched coarse-on centerline)
    if [[ -n "${STUDY_VARIANT:-}" ]]; then
      case "$STUDY_VARIANT" in
        asm|coarse-off|coarse-off-matched|coarse-on|centerline) variants=("$STUDY_VARIANT") ;;
        *) echo "Unknown STUDY_VARIANT: $STUDY_VARIANT" >&2; exit 2 ;;
      esac
    fi
    coarse_inputs=()
    for variant in "${variants[@]}"; do
      if [[ "$variant" == coarse-* ]]; then coarse_inputs+=("$case_dir/$variant.e"); fi
    done
    ;;
  *) echo "Unknown study mode: $mode" >&2; exit 2 ;;
esac
ranks="${SLURM_NTASKS:-${STUDY_NP:-16}}"
if [[ "$mode" == bifurcation ]]; then ranks="${SLURM_NTASKS:-${STUDY_NP:-4}}"; fi
[[ "$ranks" =~ ^[1-9][0-9]*$ ]] || { echo "Invalid rank count: $ranks" >&2; exit 2; }
source_exe="${BENCH_EXE:-$project/ns_fem}"
root="${BENCH_SUITE:-$project/runs/hand-study-${SLURM_JOB_ID:-local-$$}}"
[[ ! -e "$root" ]] || { echo "Study output already exists: $root" >&2; exit 2; }
mkdir -p -- "$root/launchers/hand-study"
root="$(cd -- "$root" && pwd -P)"
cp -p -- "$source_exe" "$root/solver"
cp -p -- "$project/recipes/work7/"{run.sh,common.sh,summarize.py} "$root/launchers/"
cp -p -- "$script_dir/"{run.sh,paired-3d.job,bifurcation.job,summarize.py} "$root/launchers/hand-study/"
export BENCH_EXE="$root/solver"
"$BENCH_PYTHON" - "$root" "$BENCH_FINE_MESH" "$BENCH_CENTERLINE_GRAPH" "$BENCH_BC_CONFIG" ${coarse_inputs[@]+"${coarse_inputs[@]}"} <<'PY'
from pathlib import Path
import hashlib,json,sys
suite,fine,graph,boundary=map(Path,sys.argv[1:5])
files=[suite/'solver',fine,graph,boundary]+[Path(p) for p in sys.argv[5:]]
files+=sorted(p for p in (suite/'launchers').rglob('*') if p.is_file())
data=json.loads(boundary.read_text())
for inlet in data.get('inlets',[]):
    if 'scale_file' in inlet: files.append(boundary.parent/inlet['scale_file'])
if 'inlet_scale_file' in data: files.append(boundary.parent/data['inlet_scale_file'])
if 'parameters' in data.get('outlet',{}): files.append(boundary.parent/data['outlet']['parameters'])
with (suite/'inputs.sha256').open('w') as output:
    for path in sorted(set(files)):
        digest=hashlib.sha256()
        with path.open('rb') as handle:
            for block in iter(lambda:handle.read(1048576),b''): digest.update(block)
        output.write(digest.hexdigest()+'  '+str(path)+'\n')
PY
status=0
logs=()
for variant in "${variants[@]}"; do
  method="$variant"
  if [[ "$variant" == coarse-* ]]; then
    method=hand
    export BENCH_HAND_MESH="$case_dir/$variant.e"
  fi
  export BENCH_SUITE="$root/$variant"
  bash "$root/launchers/run.sh" "$method" "$ranks" "$@" || status=1
  logs+=("$BENCH_SUITE/$method.log")
done
"$BENCH_PYTHON" "$root/launchers/hand-study/summarize.py" "${logs[@]}" > "$root/summary.csv" || status=1
printf 'Study output: %s\n' "$root"
exit "$status"
