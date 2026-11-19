# Source-only profile for the shared centerline launcher.
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
CENTERLINE_PROFILE="repro"
source "${ROOT}/../centerline-common.sh"
