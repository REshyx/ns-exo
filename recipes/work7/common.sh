project="${BENCH_PROJECT:-$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)}"
source "$project/dawn-env.sh"

patient_mesh="$project/geometry/patient/cm"
case "${BENCH_CASE:-fine1}" in
  fine1|medium)
    fine="$patient_mesh/clipAndRemeshFine1_cm.e"
    if [[ "${BENCH_CASE:-fine1}" = medium ]]; then
      fine="$patient_mesh/clipAndRemesh_petsc_cm.e"
    fi
    hand="$patient_mesh/clipAndRemeshCoarse1_cm.e"
    graph="$patient_mesh/centerline_graph.txt"
    boundary="$project/cases/boundary/cl-paper/boundary.json"
    ;;
  y30|y65)
    case_dir="$project/cases/boundary/$BENCH_CASE"
    fine="$case_dir/fine.e"
    hand="$case_dir/coarse-on.e"
    graph="$case_dir/graph.txt"
    boundary="$case_dir/boundary.json"
    ;;
  *)
    printf 'Unknown BENCH_CASE %s. Choose fine1, medium, y30 or y65.\n' "$BENCH_CASE" >&2
    exit 2
    ;;
esac
boundary="${BENCH_BC_CONFIG:-$boundary}"
fine="${BENCH_FINE_MESH:-$fine}"
hand="${BENCH_HAND_MESH:-$hand}"
graph="${BENCH_CENTERLINE_GRAPH:-$graph}"

export HYDRA_LAUNCHER=fork OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
