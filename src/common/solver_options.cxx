#include "solver_options.hxx"

#include <algorithm>
#include <cctype>
#include <string>

static char optionsFile[PETSC_MAX_PATH_LEN];

static std::string Replacement(const std::string &name, const char value[], PetscBool fem)
{
  if (name == "bc_exodus_profile") return "Use -bc_config file with fields.normal, fields.amplitude and fields.pressure in boundary.json.";
  if (name == "outlet_pressure_type") {
    if (fem) return "Use -outlet_bc traction or -outlet_bc dirichlet, or set outlet.model in boundary.json. Keep any existing explicit -outlet_bc.";
    return "Set outlet.model to face_pressure in boundary.json. The old FVM flag only changed the log text.";
  }
  if (name == "inlet_scale_file") return "Set inlet_scale_file in boundary.json and pass it with -bc_config.";
  const std::string scaleSuffix = "_scale_file";
  if (name.compare(0, 5, "inlet") == 0 && name.size() > 5 + scaleSuffix.size()) {
    const auto suffix = name.size() - scaleSuffix.size();
    if (name.compare(suffix, scaleSuffix.size(), scaleSuffix) == 0 &&
        std::all_of(name.begin() + 5, name.begin() + suffix, [](unsigned char c) { return std::isdigit(c); })) {
      return "Set scale_file on the matching inlets entry in boundary.json and pass it with -bc_config.";
    }
  }
  if (name == "outlet_wk_rp_file" || name == "outlet_wk_rd_file" || name == "outlet_wk_c_file" || name == "outlet_wk_l_file") {
    return "Combine Rp, Rd, C and L in outlets.csv keyed by outlet_index, side_set and face_set_id. Set outlet.parameters in boundary.json.";
  }
  if (name == "mesh_coarsen_work6") return "Use -mesh_coarsen_profile work6 in ns_fem. Use profile standard for the old false value.";
  if (name == "centerline_weight") return "For the paper setup use -bench_coarse_weight value -coarse_factor_solver petsc_default. Keep any existing explicit -bench_coarse_weight and its coarse solver settings.";
  if (name == "centerline_legacy_search") return "Use -centerline_search bin24 for true, or -centerline_search bvh for false.";
  if (name == "centerline_legacy_velocity") return "Use -centerline_velocity_basis segment for true, or -centerline_velocity_basis nodal for false.";
  // The old PETSc prefix also applied to nested coarse KSP and PC options.
  const std::string centerlinePrefix = "centerline_";
  if (name.find(centerlinePrefix) == 0 &&
      name != "centerline_setup_only" && name != "centerline_gamma" &&
      name != "centerline_galerkin" && name != "centerline_residual" &&
      name != "centerline_diagnostic" && name != "centerline_full_pressure" &&
      name != "centerline_search" && name != "centerline_velocity_basis" &&
      name != "centerline_pressure_radius") {
    return "For the paper setup use -coarse_" + name.substr(centerlinePrefix.size()) + " with -coarse_factor_solver petsc_default. Keep the coarse_ options if -bench_coarse_weight was already supplied.";
  }
  if (name == "pin_pressure") return "Remove this flag. It had no effect on pressure assembly.";
  if (!fem && name == "stab_freeze_tau") return "Remove this flag from FVM commands. It was read only by the FEM stabilization.";
  if (name == "jac_reordered_mat_view") return "Use -jac_ordered_mat_view with the same PETSc viewer argument.";
  if (name == "options_view" && value && value[0] == ':') return "Use -options_view_file filename without the leading colon. Boolean -options_view remains valid.";
  return "";
}

PetscErrorCode CheckRetiredOptions(MPI_Comm comm, PetscBool fem)
{
  PetscInt    count;
  char      **names, **values;
  std::string migrations;

  PetscFunctionBegin;
  PetscCall(PetscOptionsLeftGet(NULL, &count, &names, &values));
  for (PetscInt i = 0; i < count; ++i) {
    const char *raw = names[i][0] == '-' ? names[i] + 1 : names[i];
    std::string name(raw);
    std::transform(name.begin(), name.end(), name.begin(), [](unsigned char c) { return std::tolower(c); });
    const std::string replacement = Replacement(name, values[i], fem);
    if (!replacement.empty()) migrations += "\n  -" + std::string(raw) + " was retired. " + replacement;
  }
  PetscCall(PetscOptionsLeftRestore(NULL, &count, &names, &values));
  PetscCheck(migrations.empty(), comm, PETSC_ERR_ARG_WRONG, "Retired solver options:%s", migrations.c_str());
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ViewOptionsFile(void)
{
  PetscViewer viewer;

  PetscFunctionBegin;
  PetscCall(PetscViewerASCIIOpen(PETSC_COMM_WORLD, optionsFile, &viewer));
  PetscCall(PetscOptionsView(NULL, viewer));
  PetscCall(PetscViewerDestroy(&viewer));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode ConfigureOptionsFile(MPI_Comm comm)
{
  PetscBool found;

  PetscFunctionBegin;
  PetscOptionsBegin(comm, "", "Solver option output", "DMPLEX");
  PetscCall(PetscOptionsString("-options_view_file", "Write the PETSc option table to a file at finalization", NULL, optionsFile, optionsFile, sizeof(optionsFile), &found));
  PetscOptionsEnd();
  PetscCheck(!found || optionsFile[0], comm, PETSC_ERR_ARG_WRONG, "-options_view_file requires a filename");
  if (found) PetscCall(PetscRegisterFinalize(ViewOptionsFile));
  PetscFunctionReturn(PETSC_SUCCESS);
}
