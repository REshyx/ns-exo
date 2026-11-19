#include "bc_config.hxx"
#include "bc_data.hxx"

#include <jansson.h>
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <fstream>
#include <limits>
#include <memory>
#include <sstream>

static PetscErrorCode ReadText(MPI_Comm comm, const std::string &path, std::string *text)
{
  PetscMPIInt rank, size = -1;

  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  if (rank == 0) {
    std::ifstream input(path, std::ios::binary);
    if (input) {
      std::ostringstream contents;
      contents << input.rdbuf();
      *text = contents.str();
      if (!input.bad() && text->size() <= static_cast<size_t>(std::numeric_limits<PetscMPIInt>::max())) size = static_cast<PetscMPIInt>(text->size());
    }
  }
  PetscCallMPI(MPI_Bcast(&size, 1, MPI_INT, 0, comm));
  PetscCheck(size >= 0, comm, PETSC_ERR_FILE_READ, "Cannot read boundary input %s", path.c_str());
  text->resize(static_cast<size_t>(size));
  if (size) PetscCallMPI(MPI_Bcast(&(*text)[0], size, MPI_CHAR, 0, comm));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static std::string RelativeTo(const std::string &file, const std::string &path)
{
  const auto slash = file.find_last_of('/');
  if (path.empty() || path.front() == '/' || slash == std::string::npos) return path;
  return file.substr(0, slash + 1) + path;
}

static PetscErrorCode ReadString(MPI_Comm comm, json_t *object, const char *key, PetscBool required, std::string *value)
{
  json_t *entry = json_object_get(object, key);

  PetscFunctionBegin;
  if (entry || required) {
    PetscCheck(json_is_string(entry) && json_string_length(entry), comm, PETSC_ERR_ARG_WRONG, "Boundary key '%s' requires a nonempty string", key);
    *value = json_string_value(entry);
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ReadSideSet(MPI_Comm comm, json_t *entry, BcSideSet *side)
{
  json_t    *id = json_object_get(entry, "id");
  json_int_t value = json_integer_value(id);

  PetscFunctionBegin;
  PetscCall(ReadString(comm, entry, "side_set", PETSC_TRUE, &side->name));
  PetscCheck(json_is_integer(id) && value > 0 && value <= PETSC_MAX_INT, comm, PETSC_ERR_ARG_WRONG, "Invalid Face Set ID for %s", side->name.c_str());
  side->id = static_cast<PetscInt>(value);
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* The first line is the schema header. A quoted name may contain commas or doubled quotes. */
static bool SplitCsv(const std::string &line, std::vector<std::string> *fields)
{
  size_t pos = 0;
  for (;;) {
    std::string field;
    if (pos < line.size() && line[pos] == '"') {
      bool closed = false;
      ++pos;
      while (pos < line.size()) {
        const char ch = line[pos++];
        if (ch != '"') field += ch;
        else if (pos < line.size() && line[pos] == '"') {
          field += '"';
          ++pos;
        } else {
          closed = true;
          break;
        }
      }
      if (!closed || (pos < line.size() && line[pos] != ',')) return false;
    } else {
      const auto end = line.find(',', pos);
      field = line.substr(pos, end - pos);
      pos = end == std::string::npos ? line.size() : end;
    }
    fields->push_back(field);
    if (pos == line.size()) return true;
    ++pos;
  }
}

static PetscErrorCode ReadOutlets(MPI_Comm comm, const std::string &path, std::vector<BcOutlet> *outlets)
{
  std::string           text, line;
  const std::string     header = "outlet_index,side_set,face_set_id,Rp,Rd,C,L";
  std::vector<PetscInt> indices;

  PetscFunctionBegin;
  PetscCall(ReadText(comm, path, &text));
  std::istringstream input(text);
  std::getline(input, line);
  if (!line.empty() && line.back() == '\r') line.pop_back();
  PetscCheck(line == header, comm, PETSC_ERR_FILE_READ, "%s must start with %s", path.c_str(), header.c_str());
  while (std::getline(input, line)) {
    std::vector<std::string> cols;
    BcOutlet                 outlet;
    long long                id, index;
    char                    *end = nullptr;

    if (!line.empty() && line.back() == '\r') line.pop_back();
    if (line.empty()) continue;
    PetscCheck(SplitCsv(line, &cols) && cols.size() == 7 && !cols[1].empty(), comm, PETSC_ERR_FILE_READ, "Invalid Windkessel row in %s", path.c_str());
    index = std::strtoll(cols[0].c_str(), &end, 10);
    PetscCheck(!*end && index > 0 && index <= PETSC_MAX_INT, comm, PETSC_ERR_FILE_READ, "Invalid outlet_index for %s in %s", cols[1].c_str(), path.c_str());
    id = std::strtoll(cols[2].c_str(), &end, 10);
    PetscCheck(!*end && id > 0 && id <= PETSC_MAX_INT, comm, PETSC_ERR_FILE_READ, "Invalid face_set_id for %s in %s", cols[1].c_str(), path.c_str());
    outlet.side = {static_cast<PetscInt>(id), cols[1]};
    for (size_t k = 0; k < outlet.parameters.size(); ++k) {
      const char *start = cols[k + 3].c_str();
      outlet.parameters[k] = std::strtod(start, &end);
      PetscCheck(end != start && !*end && std::isfinite(outlet.parameters[k]), comm, PETSC_ERR_FILE_READ, "Invalid Windkessel coefficient for %s in %s", cols[1].c_str(), path.c_str());
    }
    indices.push_back(static_cast<PetscInt>(index));
    outlets->push_back(outlet);
  }
  PetscCheck(!outlets->empty(), comm, PETSC_ERR_FILE_READ, "No outlet rows in %s", path.c_str());
  std::vector<PetscInt> ids;
  for (const auto &outlet : *outlets) ids.push_back(outlet.side.id);
  std::sort(ids.begin(), ids.end());
  for (size_t k = 0; k < indices.size(); ++k) {
    PetscCheck(indices[k] <= static_cast<PetscInt>(ids.size()) && (*outlets)[k].side.id == ids[indices[k] - 1], comm, PETSC_ERR_FILE_READ, "outlet_index for %s in %s disagrees with the ascending Face Set ID order", (*outlets)[k].side.name.c_str(), path.c_str());
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode ReadBoundaryConfig(MPI_Comm comm, const char *path, BcConfig *config)
{
  std::string  text;
  json_error_t error;

  PetscFunctionBegin;
  PetscCall(ReadText(comm, path, &text));
  std::unique_ptr<json_t, decltype(&json_decref)> root(json_loadb(text.data(), text.size(), JSON_REJECT_DUPLICATES, &error), &json_decref);
  PetscCheck(root, comm, PETSC_ERR_FILE_READ, "%s line %d: %s", path, error.line, error.text);
  json_t *fields = json_object_get(root.get(), "fields"), *normals = json_object_get(fields, "normal");
  json_t *inlets = json_object_get(root.get(), "inlets"), *walls = json_object_get(root.get(), "walls");
  json_t *outlet = json_object_get(root.get(), "outlet"), *value = json_object_get(root.get(), "inlet_scale");
  PetscCheck(json_integer_value(json_object_get(root.get(), "version")) == 1, comm, PETSC_ERR_ARG_WRONG, "%s requires boundary schema version 1", path);
  PetscCall(ReadString(comm, root.get(), "mesh_length_unit", PETSC_TRUE, &config->meshLengthUnit));
  PetscCheck(json_is_array(normals) && json_array_size(normals) == config->normal.size(), comm, PETSC_ERR_ARG_WRONG, "%s requires three Exodus fields in fields.normal", path);
  for (size_t i = 0; i < config->normal.size(); ++i) {
    json_t *name = json_array_get(normals, i);
    PetscCheck(json_is_string(name) && json_string_length(name), comm, PETSC_ERR_ARG_WRONG, "fields.normal must contain Exodus field names");
    config->normal[i] = json_string_value(name);
  }
  PetscCheck(config->normal[0] != config->normal[1] && config->normal[0] != config->normal[2] && config->normal[1] != config->normal[2], comm, PETSC_ERR_ARG_WRONG, "fields.normal contains duplicate Exodus fields");
  PetscCall(ReadString(comm, fields, "amplitude", PETSC_FALSE, &config->amplitude));
  PetscCall(ReadString(comm, fields, "pressure", PETSC_FALSE, &config->pressureField));
  PetscCall(ReadString(comm, root.get(), "inlet_scale_file", PETSC_FALSE, &config->scaleFile));
  config->scaleFile = RelativeTo(path, config->scaleFile);
  if (value) {
    PetscCheck(json_is_number(value) && std::isfinite(json_number_value(value)), comm, PETSC_ERR_ARG_WRONG, "inlet_scale must be finite");
    config->inletScale = json_number_value(value);
  }
  PetscCheck(json_is_array(inlets) && json_is_array(walls), comm, PETSC_ERR_ARG_WRONG, "%s requires inlets and walls arrays", path);
  for (size_t i = 0; i < json_array_size(inlets); ++i) {
    BcInlet   inlet;
    json_t   *entry = json_array_get(inlets, i);
    json_t   *number = json_object_get(entry, "number");
    json_int_t n = json_integer_value(number);

    PetscCall(ReadSideSet(comm, entry, &inlet.side));
    PetscCheck(json_is_integer(number) && n >= 1 && n <= BC_MAX_INLETS, comm, PETSC_ERR_ARG_WRONG, "Invalid inlet number for %s", inlet.side.name.c_str());
    inlet.number = static_cast<PetscInt>(n);
    PetscCall(ReadString(comm, entry, "scale_file", PETSC_FALSE, &inlet.scaleFile));
    inlet.scaleFile = RelativeTo(path, inlet.scaleFile);
    config->inlets.push_back(inlet);
  }
  for (size_t i = 0; i < json_array_size(walls); ++i) {
    BcSideSet side;
    PetscCall(ReadSideSet(comm, json_array_get(walls, i), &side));
    config->walls.push_back(side);
  }

  PetscCall(ReadString(comm, outlet, "model", PETSC_TRUE, &config->outletModel));
  const bool windkessel = config->outletModel == "rc" || config->outletModel == "rcr" || config->outletModel == "rcrl";
  PetscCheck(windkessel || config->outletModel == "traction" || config->outletModel == "dirichlet" || config->outletModel == "face_pressure", comm, PETSC_ERR_ARG_WRONG, "Unknown boundary outlet model %s", config->outletModel.c_str());
  if (windkessel) {
    PetscCheck(!json_object_get(outlet, "side_sets"), comm, PETSC_ERR_ARG_WRONG, "The Windkessel CSV supplies the outlet side-set bindings");
    PetscCall(ReadString(comm, outlet, "parameters", PETSC_TRUE, &config->outletTable));
    config->outletTable = RelativeTo(path, config->outletTable);
    PetscCall(ReadOutlets(comm, config->outletTable, &config->outlets));
  } else {
    json_t *sides = json_object_get(outlet, "side_sets");
    value = json_object_get(outlet, "pressure");
    PetscCheck(json_is_array(sides), comm, PETSC_ERR_ARG_WRONG, "%s requires outlet.side_sets for %s", path, config->outletModel.c_str());
    if (value) {
      PetscCheck(config->pressureField.empty() && json_is_number(value) && std::isfinite(json_number_value(value)), comm, PETSC_ERR_ARG_WRONG, "outlet.pressure requires a finite constant and no fields.pressure");
      config->constantPressure = json_number_value(value);
      config->hasConstantPressure = PETSC_TRUE;
    }
    for (size_t i = 0; i < json_array_size(sides); ++i) {
      BcOutlet item;
      PetscCall(ReadSideSet(comm, json_array_get(sides, i), &item.side));
      config->outlets.push_back(item);
    }
  }
  PetscCheck(!config->inlets.empty() && !config->walls.empty() && !config->outlets.empty(), comm, PETSC_ERR_ARG_WRONG, "%s requires inlet, wall and outlet bindings", path);
  std::sort(config->outlets.begin(), config->outlets.end(), [](const BcOutlet &lhs, const BcOutlet &rhs) { return lhs.side.id < rhs.side.id; });

  /* These scalar defaults remain available to the existing PETSc option parser. */
  if (windkessel) {
    const char *keys[] = {"pv", "pd0"};
    const char *options[] = {"-outlet_wk_pv", "-outlet_wk_pd0"};
    for (size_t i = 0; i < 2; ++i) {
      value = json_object_get(outlet, keys[i]);
      if (value) {
        PetscBool set;
        char num[64];
        PetscCheck(json_is_number(value) && std::isfinite(json_number_value(value)), comm, PETSC_ERR_ARG_WRONG, "outlet.%s must be finite", keys[i]);
        PetscCall(PetscOptionsHasName(NULL, NULL, options[i], &set));
        if (!set) {
          PetscCall(PetscSNPrintf(num, sizeof(num), "%.17g", json_number_value(value)));
          PetscCall(PetscOptionsSetValue(NULL, options[i], num));
        }
      }
    }
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode SetDefault(const char *option, const std::string &value)
{
  PetscBool set;

  PetscFunctionBegin;
  PetscCall(PetscOptionsHasName(NULL, NULL, option, &set));
  if (!set && !value.empty()) PetscCall(PetscOptionsSetValue(NULL, option, value.c_str()));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BcConfigFromOptions(MPI_Comm comm, PetscBool fem, BcConfig *config, const BcConfig **active, PetscBool *audit)
{
  char      path[PETSC_MAX_PATH_LEN] = "", number[64];
  PetscBool present;

  PetscFunctionBegin;
  *active = nullptr;
  PetscOptionsBegin(comm, "", "Boundary input", "DMPLEX");
  PetscCall(PetscOptionsString("-bc_config", "Boundary JSON configuration file", NULL, path, path, sizeof(path), &present));
  PetscCall(PetscOptionsBool("-bc_audit_only", "Report resolved boundary inputs without assembling or solving", NULL, *audit, audit, NULL));
  PetscOptionsEnd();
  if (!present) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCheck(path[0], comm, PETSC_ERR_ARG_WRONG, "Provide a boundary JSON file with -bc_config");
  PetscCall(ReadBoundaryConfig(comm, path, config));
  PetscCheck(fem ? config->outletModel != "face_pressure" : config->outletTable.empty(), comm, PETSC_ERR_SUP, "Outlet model %s is unavailable in this solver", config->outletModel.c_str());
  PetscCall(PetscSNPrintf(number, sizeof(number), "%.17g", (double)config->inletScale));
  PetscCall(SetDefault("-inlet_scale", number));
  if (fem) PetscCall(SetDefault("-outlet_bc", config->outletModel));
  *active = config;
  PetscCall(PetscPrintf(comm, "Boundary configuration %s (mesh length unit %s)\n", path, config->meshLengthUnit.c_str()));
  PetscFunctionReturn(PETSC_SUCCESS);
}
