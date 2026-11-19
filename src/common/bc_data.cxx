#include "bc_data.hxx"
#include "bc_config.hxx"

#include <exodusII.h>
#include <algorithm>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <cstdint>
#include <climits>
#include <map>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

static PetscErrorCode BcDataSetIds(PetscInt n, const std::vector<int> &src, PetscInt **dst)
{
  PetscFunctionBegin;
  PetscCall(PetscFree(*dst));
  *dst = NULL;
  if (!n) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscMalloc1(n, dst));
  for (PetscInt i = 0; i < n; ++i) (*dst)[i] = src[(size_t)i];
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BcDataAllocate(BcData *bc, PetscInt numNodes, PetscInt dim)
{
  PetscFunctionBegin;
  bc->numNodes = numNodes;
  bc->dim      = dim;
  bc->tol      = 1.0e-8;
  bc->gridNx = bc->gridNy = bc->gridNz = 0;
  bc->gridHead = bc->gridNext = NULL;
  bc->inletIds = bc->wallIds = bc->outletIds = NULL;
  bc->numInlets = bc->numWalls = bc->numOutlets = 0;
  PetscCall(PetscCalloc4(numNodes * dim, &bc->coords, numNodes * dim, &bc->normal, numNodes, &bc->speed, numNodes, &bc->pressure));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BcDataCreate(MPI_Comm comm, BcData **bc)
{
  const char *sampling[] = {"auto", "node", "idw2"};

  PetscFunctionBegin;
  PetscCall(PetscNew(bc));
  PetscCall(PetscOptionsGetEList(NULL, NULL, "-bc_field_sampling", sampling, 3, &(*bc)->fieldSampling, NULL));
  (*bc)->interpolateVelocity = (*bc)->interpolatePressure = (PetscBool)((*bc)->fieldSampling == BC_FIELD_SAMPLING_IDW2);
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BcDataDestroy(BcData **bc)
{
  PetscFunctionBegin;
  if (!*bc) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(PetscFree4((*bc)->coords, (*bc)->normal, (*bc)->speed, (*bc)->pressure));
  PetscCall(PetscFree2((*bc)->gridHead, (*bc)->gridNext));
  PetscCall(PetscFree2((*bc)->scaleT, (*bc)->scaleV));
  for (PetscInt i = 1; i <= BC_MAX_INLETS; ++i) PetscCall(PetscFree2((*bc)->scaleTInlet[i], (*bc)->scaleVInlet[i]));
  PetscCall(PetscFree((*bc)->inletIds));
  PetscCall(PetscFree((*bc)->inletNumbers));
  PetscCall(PetscFree((*bc)->inletCtx));
  PetscCall(PetscFree((*bc)->wallIds));
  PetscCall(PetscFree((*bc)->outletIds));
  PetscCall(PetscFree(*bc));
  *bc = NULL;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BcDataFieldIndex(MPI_Comm comm, const std::vector<char *> &names, const std::string &field, int *index)
{
  PetscFunctionBegin;
  *index = 0;
  for (size_t i = 0; i < names.size(); ++i) {
    if (field != names[i]) continue;
    PetscCheck(!*index, comm, PETSC_ERR_ARG_INCOMP, "Exodus nodal field %s is ambiguous", field.c_str());
    *index = static_cast<int>(i) + 1;
  }
  PetscCheck(*index, comm, PETSC_ERR_ARG_WRONG, "Exodus nodal field %s was not found", field.c_str());
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BcDataBindSideSet(MPI_Comm comm, const BcSideSet &side, std::map<int, std::string> *unbound)
{
  const auto found = side.id <= INT_MAX ? unbound->find(static_cast<int>(side.id)) : unbound->end();

  PetscFunctionBegin;
  PetscCheck(found != unbound->end() && found->second == side.name, comm, PETSC_ERR_ARG_INCOMP, "Cannot bind Exodus Side Set %s (ID %" PetscInt_FMT "). Check its name, ID and role assignments", side.name.c_str(), side.id);
  unbound->erase(found);
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BcDataReadExodusLocal(int exoid, const char filename[], BcData *bc, const BcConfig *config)
{
  MPI_Comm            comm = PETSC_COMM_SELF;
  int                 num_dim, num_nodes, num_elem, num_el_blk, num_ns, num_ss, num_nod_var, num_time, nameLength = MAX_STR_LENGTH;
  char                title[MAX_LINE_LENGTH + 1];
  std::vector<double> tmp;

  PetscFunctionBegin;
  if (config) {
    const auto length = ex_inquire_int(exoid, EX_INQ_DB_MAX_USED_NAME_LENGTH);
    PetscCheck(length >= 0 && length < INT_MAX, comm, PETSC_ERR_FILE_READ, "Cannot read Exodus name length");
    nameLength = std::max(nameLength, static_cast<int>(length));
    PetscCallExternal(ex_set_max_name_length, exoid, nameLength);
  }
  PetscCallExternal(ex_get_init, exoid, title, &num_dim, &num_nodes, &num_elem, &num_el_blk, &num_ns, &num_ss);
  PetscCallExternal(ex_inquire, exoid, EX_INQ_TIME, &num_time, NULL, NULL);
  PetscCheck(num_dim == 3, comm, PETSC_ERR_ARG_WRONG, "Expected 3D mesh, got dim %d", num_dim);
  PetscCallExternal(ex_get_variable_param, exoid, EX_NODAL, &num_nod_var);
  PetscCheck(num_nod_var >= 3, comm, PETSC_ERR_ARG_WRONG, "Expected at least 3 nodal variables (inlet normals), got %d", num_nod_var);
  PetscCall(BcDataAllocate(bc, num_nodes, num_dim));
  std::vector<double> xcoord(num_nodes), ycoord(num_nodes), zcoord(num_nodes);
  PetscCallExternal(ex_get_coord, exoid, xcoord.data(), ycoord.data(), zcoord.data());
  for (int i = 0; i < num_nodes; ++i) {
    bc->coords[3 * i + 0] = xcoord[i];
    bc->coords[3 * i + 1] = ycoord[i];
    bc->coords[3 * i + 2] = zcoord[i];
  }
  {
    int normals[3] = {1, 2, 3}, amplitude = 0, pressure = 0;

    std::vector<std::vector<char>> storage(num_nod_var, std::vector<char>(nameLength + 1));
    std::vector<char *>            names;
    for (auto &name : storage) names.push_back(name.data());
    PetscCallExternal(ex_get_variable_names, exoid, EX_NODAL, num_nod_var, names.data());
    if (config) {
      for (int d = 0; d < 3; ++d) PetscCall(BcDataFieldIndex(comm, names, config->normal[d], &normals[d]));
      if (!config->amplitude.empty()) PetscCall(BcDataFieldIndex(comm, names, config->amplitude, &amplitude));
      if (!config->pressureField.empty()) PetscCall(BcDataFieldIndex(comm, names, config->pressureField, &pressure));
      PetscCall(PetscPrintf(comm, "Boundary Exodus fields normal=(%s,%s,%s) amplitude=%s pressure=%s\n", config->normal[0].c_str(), config->normal[1].c_str(), config->normal[2].c_str(), amplitude ? config->amplitude.c_str() : "constant 1", pressure ? config->pressureField.c_str() : "constant"));
    } else {
      for (int i = 0; i < num_nod_var; ++i) {
        if (strstr(names[i], "Normal_x") || strstr(names[i], "normal_x")) normals[0] = i + 1;
        if (strstr(names[i], "Normal_y") || strstr(names[i], "normal_y")) normals[1] = i + 1;
        if (strstr(names[i], "Normal_z") || strstr(names[i], "normal_z")) normals[2] = i + 1;
      }
      PetscCall(PetscPrintf(comm, "Inlet normals from nodal vars %d/%d/%d (%s, %s, %s); BoundaryVariable unused\n", normals[0], normals[1], normals[2], names[normals[0] - 1], names[normals[1] - 1], names[normals[2] - 1]));
    }

    tmp.resize(num_nodes);
    for (int d = 0; d < 3; ++d) {
      PetscCallExternal(ex_get_nodal_var, exoid, 1, normals[d], num_nodes, tmp.data());
      for (int i = 0; i < num_nodes; ++i) bc->normal[3 * i + d] = std::isfinite(tmp[i]) ? (PetscReal)tmp[i] : 0.0;
    }
    if (amplitude) {
      PetscCallExternal(ex_get_nodal_var, exoid, 1, amplitude, num_nodes, tmp.data());
      for (int i = 0; i < num_nodes; ++i) bc->speed[i] = std::isfinite(tmp[i]) ? (PetscReal)tmp[i] : 0.0;
    }
    if (pressure) {
      PetscCallExternal(ex_get_nodal_var, exoid, 1, pressure, num_nodes, tmp.data());
      for (int i = 0; i < num_nodes; ++i) bc->pressure[i] = std::isfinite(tmp[i]) ? (PetscReal)tmp[i] : 0.0;
    }
  }

  {
    if (num_ss > 0) {
      struct InletRec {
        PetscInt number;
        int      id;
      };
      std::vector<InletRec> inlets;
      std::vector<int>      walls, outlets, ids(num_ss);
      std::vector<char>     fs_name(nameLength + 1);
      std::map<int, std::string> available;
      PetscCallExternal(ex_get_ids, exoid, EX_SIDE_SET, ids.data());
      for (const int id : ids) {
        if (ex_get_name(exoid, EX_SIDE_SET, id, fs_name.data()) != 0) continue;
        if (config) available.emplace(id, fs_name.data());
        else if (!strncmp(fs_name.data(), "inlet", 5)) {
          const char *p = fs_name.data() + 5;
          int         num;
          while (*p == '_') ++p;
          num = atoi(p);
          if (num < 1) num = 1;
          inlets.push_back({num, id});
        } else if (!strncmp(fs_name.data(), "wall", 4)) walls.push_back(id);
        else outlets.push_back(id);
      }
      if (config) {
        for (const auto &inlet : config->inlets) {
          PetscCall(BcDataBindSideSet(comm, inlet.side, &available));
          inlets.push_back({inlet.number, static_cast<int>(inlet.side.id)});
        }
        for (const auto &wall : config->walls) {
          PetscCall(BcDataBindSideSet(comm, wall, &available));
          walls.push_back(static_cast<int>(wall.id));
        }
        for (const auto &outlet : config->outlets) {
          PetscCall(BcDataBindSideSet(comm, outlet.side, &available));
          outlets.push_back(static_cast<int>(outlet.side.id));
        }
        PetscCheck(available.empty(), comm, PETSC_ERR_ARG_INCOMP, "Boundary input leaves an Exodus Side Set unbound: %s", available.empty() ? "" : available.begin()->second.c_str());
      }
      std::sort(inlets.begin(), inlets.end(), [](const InletRec &a, const InletRec &b) {
        if (a.number != b.number) return a.number < b.number;
        return a.id < b.id;
      });
      std::sort(walls.begin(), walls.end());
      std::sort(outlets.begin(), outlets.end());
      bc->numInlets  = (PetscInt)inlets.size();
      bc->numWalls   = (PetscInt)walls.size();
      bc->numOutlets = (PetscInt)outlets.size();
      {
        std::vector<int> ids((size_t)bc->numInlets);
        for (PetscInt i = 0; i < bc->numInlets; ++i) ids[(size_t)i] = inlets[(size_t)i].id;
        PetscCall(BcDataSetIds(bc->numInlets, ids, &bc->inletIds));
      }
      PetscCall(PetscFree(bc->inletNumbers));
      if (bc->numInlets > 0) {
        PetscCall(PetscMalloc1(bc->numInlets, &bc->inletNumbers));
        for (PetscInt i = 0; i < bc->numInlets; ++i) bc->inletNumbers[i] = inlets[(size_t)i].number;
      }
      PetscCall(BcDataSetIds(bc->numWalls, walls, &bc->wallIds));
      PetscCall(BcDataSetIds(bc->numOutlets, outlets, &bc->outletIds));
    }
    PetscCheck(bc->numInlets > 0 && bc->numWalls > 0 && bc->numOutlets > 0, comm, PETSC_ERR_ARG_WRONG, "Could not find inlet/wall/outlet side sets in %s (inlet* and wall* named, remaining Face Sets are outlets)", filename);
  }

  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BcDataReadExodus(MPI_Comm comm, const char filename[], BcData *bc, const BcConfig *config)
{
  MPI_Comm       comm_dup;
  PetscMPIInt    rank;
  PetscErrorCode error = PETSC_SUCCESS;

  PetscFunctionBegin;
  bc->useNodalSpeed = (PetscBool)(config && !config->amplitude.empty());
  if (config) {
    bc->useConstantPressure = config->hasConstantPressure;
    bc->constantPressure = config->constantPressure;
  }
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  PetscCallMPI(MPI_Comm_dup(comm, &comm_dup));
  if (rank == 0) {
    int   cpu = sizeof(double), ws = 0;
    float version = 0.0;
    int   exoid = ex_open(filename, EX_READ, &cpu, &ws, &version);
    if (exoid < 0) error = PETSC_ERR_FILE_OPEN;
    else {
      error = BcDataReadExodusLocal(exoid, filename, bc, config);
      if (ex_close(exoid) != 0 && !error) error = PETSC_ERR_FILE_READ;
    }
  }
  PetscCallMPI(MPI_Bcast(&error, 1, MPI_INT, 0, comm_dup));
  PetscCheck(!error, comm, error, "Cannot read boundary data from %s", filename);
  PetscCallMPI(MPI_Bcast(&bc->numNodes, 1, MPIU_INT, 0, comm_dup));
  PetscCallMPI(MPI_Bcast(&bc->dim, 1, MPIU_INT, 0, comm_dup));
  if (rank != 0) PetscCall(BcDataAllocate(bc, bc->numNodes, bc->dim));
  PetscCallMPI(MPI_Bcast(bc->coords, bc->numNodes * bc->dim, MPIU_REAL, 0, comm_dup));
  PetscCallMPI(MPI_Bcast(bc->normal, bc->numNodes * bc->dim, MPIU_REAL, 0, comm_dup));
  PetscCallMPI(MPI_Bcast(bc->speed, bc->numNodes, MPIU_REAL, 0, comm_dup));
  PetscCallMPI(MPI_Bcast(bc->pressure, bc->numNodes, MPIU_REAL, 0, comm_dup));
  PetscCallMPI(MPI_Bcast(&bc->numInlets, 1, MPIU_INT, 0, comm_dup));
  PetscCallMPI(MPI_Bcast(&bc->numWalls, 1, MPIU_INT, 0, comm_dup));
  PetscCallMPI(MPI_Bcast(&bc->numOutlets, 1, MPIU_INT, 0, comm_dup));
  if (rank != 0 && bc->numInlets > 0) {
    PetscCall(PetscMalloc1(bc->numInlets, &bc->inletIds));
    PetscCall(PetscMalloc1(bc->numInlets, &bc->inletNumbers));
  }
  if (rank != 0 && bc->numWalls > 0) PetscCall(PetscMalloc1(bc->numWalls, &bc->wallIds));
  if (rank != 0 && bc->numOutlets > 0) PetscCall(PetscMalloc1(bc->numOutlets, &bc->outletIds));
  if (bc->numInlets > 0) {
    PetscCallMPI(MPI_Bcast(bc->inletIds, bc->numInlets, MPIU_INT, 0, comm_dup));
    PetscCallMPI(MPI_Bcast(bc->inletNumbers, bc->numInlets, MPIU_INT, 0, comm_dup));
  }
  if (bc->numWalls > 0) PetscCallMPI(MPI_Bcast(bc->wallIds, bc->numWalls, MPIU_INT, 0, comm_dup));
  if (bc->numOutlets > 0) PetscCallMPI(MPI_Bcast(bc->outletIds, bc->numOutlets, MPIU_INT, 0, comm_dup));
  if (bc->numInlets > 0) {
    PetscCall(PetscMalloc1(bc->numInlets, &bc->inletCtx));
    for (PetscInt i = 0; i < bc->numInlets; ++i) {
      bc->inletCtx[i].bc           = bc;
      bc->inletCtx[i].inletNumber = bc->inletNumbers[i];
    }
  }
  PetscCallMPI(MPI_Comm_free(&comm_dup));
  PetscCall(BcDataBuildGrid(bc));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscInt BcDataGridKey(const BcData *bc, const PetscReal x[])
{
  PetscInt ix, iy, iz;

  ix = PetscMax(0, PetscMin(bc->gridNx - 1, (PetscInt)((x[0] - bc->xmin[0]) / bc->h[0])));
  iy = PetscMax(0, PetscMin(bc->gridNy - 1, (PetscInt)((x[1] - bc->xmin[1]) / bc->h[1])));
  iz = PetscMax(0, PetscMin(bc->gridNz - 1, (PetscInt)((x[2] - bc->xmin[2]) / bc->h[2])));
  return ix + bc->gridNx * (iy + bc->gridNy * iz);
}

PetscErrorCode BcDataBuildGrid(BcData *bc)
{
  PetscReal xmax[3];
  PetscInt  n, d, key, nCells;

  PetscFunctionBegin;
  for (d = 0; d < bc->dim; ++d) {
    bc->xmin[d] = PETSC_MAX_REAL;
    xmax[d]     = PETSC_MIN_REAL;
  }
  for (n = 0; n < bc->numNodes; ++n) {
    for (d = 0; d < bc->dim; ++d) {
      bc->xmin[d] = PetscMin(bc->xmin[d], bc->coords[n * bc->dim + d]);
      xmax[d]     = PetscMax(xmax[d], bc->coords[n * bc->dim + d]);
    }
  }
  for (d = 0; d < bc->dim; ++d) {
    PetscReal extent = xmax[d] - bc->xmin[d];
    bc->h[d]         = PetscMax(extent / 64.0, 1.0e-6);
  }
  bc->tol = PetscMax(1.0e-8, PetscMax(bc->h[0], PetscMax(bc->h[1], bc->h[2])) * 0.01);
  bc->gridNx = (PetscInt)PetscCeilReal((xmax[0] - bc->xmin[0]) / bc->h[0]) + 1;
  bc->gridNy = (PetscInt)PetscCeilReal((xmax[1] - bc->xmin[1]) / bc->h[1]) + 1;
  bc->gridNz = (PetscInt)PetscCeilReal((xmax[2] - bc->xmin[2]) / bc->h[2]) + 1;
  nCells     = bc->gridNx * bc->gridNy * bc->gridNz;
  PetscCall(PetscCalloc2(nCells, &bc->gridHead, bc->numNodes, &bc->gridNext));
  for (n = 0; n < bc->numNodes; ++n) {
    const PetscReal *x = &bc->coords[n * bc->dim];
    key                = BcDataGridKey(bc, x);
    bc->gridNext[n]    = bc->gridHead[key];
    bc->gridHead[key]  = n + 1;
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Distances to the nearest one or two Exodus vertices in the grid stencil. */
static PetscErrorCode BcDataFindNearest(const BcData *bc, const PetscReal x[], PetscInt count, PetscInt nodes[], PetscReal distance[])
{
  PetscReal squared[2];
  PetscInt  i, d, key, c, n;

  PetscFunctionBegin;
  for (i = 0; i < count; ++i) {
    nodes[i]    = -1;
    squared[i]  = PETSC_MAX_REAL;
    distance[i] = PETSC_MAX_REAL;
  }
  key = BcDataGridKey(bc, x);
  for (c = 0; c < 27; ++c) {
    PetscInt ix = key % bc->gridNx + (c % 3) - 1;
    PetscInt iy = (key / bc->gridNx) % bc->gridNy + ((c / 3) % 3) - 1;
    PetscInt iz = key / (bc->gridNx * bc->gridNy) + (c / 9) - 1;
    PetscInt kk;

    if (ix < 0 || iy < 0 || iz < 0 || ix >= bc->gridNx || iy >= bc->gridNy || iz >= bc->gridNz) continue;
    kk = ix + bc->gridNx * (iy + bc->gridNy * iz);
    for (n = bc->gridHead[kk]; n > 0; n = bc->gridNext[n - 1]) {
      PetscReal      d2 = 0.0;
      const PetscInt id = n - 1;

      for (d = 0; d < bc->dim; ++d) {
        const PetscReal diff = x[d] - bc->coords[id * bc->dim + d];
        d2 += diff * diff;
      }
      for (i = count; i > 0 && d2 < squared[i - 1]; --i) {
        if (i < count) {
          squared[i] = squared[i - 1];
          nodes[i]   = nodes[i - 1];
        }
      }
      if (i < count) {
        squared[i] = d2;
        nodes[i]   = id;
      }
    }
  }
  for (i = 0; i < count; ++i) {
    if (nodes[i] >= 0) distance[i] = PetscSqrtReal(squared[i]);
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BcDataFindNode(const BcData *bc, const PetscReal x[], PetscInt *node)
{
  PetscReal distance;
  PetscInt  nearest;

  PetscFunctionBegin;
  PetscCall(BcDataFindNearest(bc, x, 1, &nearest, &distance));
  *node = distance <= bc->tol ? nearest : -1;
  PetscFunctionReturn(PETSC_SUCCESS);
}

/* Use the Work6 nearest-two rule for either field, including its single-neighbor fallback. */
static PetscErrorCode BcDataSampleField(const BcData *bc, const PetscReal x[], PetscInt components, PetscInt stride, const PetscReal field[], const PetscReal scale[], PetscBool interpolate, PetscScalar values[])
{
  PetscInt  nodes[2] = {-1, -1}, d;
  PetscReal distance[2], firstScale;

  PetscFunctionBegin;
  for (d = 0; d < components; ++d) values[d] = 0.0;
  PetscCall(BcDataFindNearest(bc, x, interpolate ? 2 : 1, nodes, distance));
  if (nodes[0] < 0 || (!interpolate && distance[0] > bc->tol)) PetscFunctionReturn(PETSC_SUCCESS);
  firstScale = scale ? scale[nodes[0]] : 1.0;
  if (distance[0] <= bc->tol || nodes[1] < 0 || distance[1] > 4.0 * PetscMax(distance[0], bc->tol)) {
    for (d = 0; d < components; ++d) values[d] = firstScale * field[nodes[0] * stride + d];
  } else {
    const PetscReal secondScale = scale ? scale[nodes[1]] : 1.0;
    const PetscReal w0 = 1.0 / PetscMax(distance[0], 1.0e-30);
    const PetscReal w1 = 1.0 / PetscMax(distance[1], 1.0e-30);
    const PetscReal iw = 1.0 / (w0 + w1);

    for (d = 0; d < components; ++d) values[d] = iw * (w0 * (firstScale * field[nodes[0] * stride + d]) + w1 * (secondScale * field[nodes[1] * stride + d]));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BcDataSampleVelocity(const BcData *bc, const PetscReal x[], PetscInt dim, PetscScalar u[])
{
  PetscFunctionBegin;
  PetscCall(BcDataSampleField(bc, x, dim, bc->dim, bc->normal, bc->useNodalSpeed ? bc->speed : NULL, bc->interpolateVelocity, u));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BcDataSamplePressure(const BcData *bc, const PetscReal x[], PetscScalar *p)
{
  PetscFunctionBegin;
  if (bc->useConstantPressure) *p = bc->constantPressure;
  else PetscCall(BcDataSampleField(bc, x, 1, 1, bc->pressure, NULL, bc->interpolatePressure, p));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BcDataVerifyMeshCoords(MPI_Comm comm, DM dm, const BcData *bc)
{
  PetscSection       cs;
  Vec                coords;
  const PetscScalar *carr;
  PetscInt           cdim, n, vStart, vEnd, checked = 0, mismatches = 0;
  PetscMPIInt        rank;

  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  if (rank != 0) PetscFunctionReturn(PETSC_SUCCESS);
  PetscCall(DMGetCoordinateDim(dm, &cdim));
  PetscCheck(cdim == bc->dim, comm, PETSC_ERR_ARG_WRONG, "Coordinate dim %" PetscInt_FMT " != BC dim %" PetscInt_FMT, cdim, bc->dim);
  PetscCall(DMGetCoordinateSection(dm, &cs));
  PetscCall(DMGetCoordinatesLocal(dm, &coords));
  PetscCall(DMPlexGetDepthStratum(dm, 0, &vStart, &vEnd));
  PetscCall(VecGetArrayRead(coords, &carr));
  for (n = vStart; n < PetscMin(vEnd, vStart + 20); ++n) {
    PetscInt  d, off, node = -1;
    PetscReal x[3] = {0, 0, 0}, dist = 0.0;

    PetscCall(PetscSectionGetOffset(cs, n, &off));
    for (d = 0; d < cdim; ++d) x[d] = PetscRealPart(carr[off + d]);
    PetscCall(BcDataFindNode(bc, x, &node));
    ++checked;
    if (node < 0) {
      ++mismatches;
      continue;
    }
    for (d = 0; d < cdim; ++d) {
      PetscReal diff = x[d] - bc->coords[node * cdim + d];
      dist += diff * diff;
    }
    if (PetscSqrtReal(dist) > bc->tol) ++mismatches;
  }
  PetscCall(VecRestoreArrayRead(coords, &carr));
  PetscCall(PetscPrintf(comm, "BcDataVerifyMeshCoords: checked %" PetscInt_FMT " vertices, mismatches %" PetscInt_FMT " (rank %d)\n", checked, mismatches, rank));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode zero_velocity(PetscInt dim, PetscReal, const PetscReal[], PetscInt, PetscScalar u[], void *)
{
  PetscInt d;
  for (d = 0; d < dim; ++d) u[d] = 0.0;
  return PETSC_SUCCESS;
}

static PetscErrorCode InterpScaleTable(PetscInt n, const PetscReal t[], const PetscReal v[], PetscReal time, PetscReal *scale)
{
  PetscInt i;

  PetscFunctionBegin;
  if (n < 1) {
    *scale = 1.0;
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  if (time <= t[0]) {
    *scale = v[0];
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  if (time >= t[n - 1]) {
    *scale = v[n - 1];
    PetscFunctionReturn(PETSC_SUCCESS);
  }
  i = 1;
  while (i < n && time > t[i]) ++i;
  {
    const PetscReal t0 = t[i - 1], t1 = t[i];
    const PetscReal a  = (t1 > t0) ? (time - t0) / (t1 - t0) : 1.0;
    *scale             = (1.0 - a) * v[i - 1] + a * v[i];
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode LoadScaleTable(MPI_Comm comm, const char filename[], PetscInt *nOut, PetscReal **tOut, PetscReal **vOut)
{
  PetscMPIInt rank;
  PetscInt    n = 0, ok = 1;
  std::vector<PetscReal> t, v;

  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  if (rank == 0) {
    std::ifstream in(filename);
    if (!in) ok = 0;
    else {
      std::string line;
      while (std::getline(in, line)) {
        const std::string::size_type hash = line.find('#');
        if (hash != std::string::npos) line.resize(hash);
        std::istringstream iss(line);
        PetscReal          tt, vv;
        if (!(iss >> tt)) continue;
        if (!(iss >> vv)) {
          ok = -1;
          break;
        }
        if (!t.empty() && tt < t.back()) {
          ok = -2;
          break;
        }
        t.push_back(tt);
        v.push_back(vv);
      }
      n = (PetscInt)t.size();
      if (ok == 1 && n < 1) ok = -3;
    }
  }
  PetscCallMPI(MPI_Bcast(&ok, 1, MPIU_INT, 0, comm));
  PetscCheck(ok != 0, comm, PETSC_ERR_FILE_OPEN, "Could not open inlet scale file: %s", filename);
  PetscCheck(ok != -1, comm, PETSC_ERR_FILE_READ, "Inlet scale file %s: each data line must be 'time scale'", filename);
  PetscCheck(ok != -2, comm, PETSC_ERR_FILE_READ, "Inlet scale file %s: time column must be nondecreasing", filename);
  PetscCheck(ok != -3, comm, PETSC_ERR_FILE_READ, "Inlet scale file %s: no data rows", filename);

  PetscCallMPI(MPI_Bcast(&n, 1, MPIU_INT, 0, comm));
  PetscCall(PetscFree2(*tOut, *vOut));
  PetscCall(PetscMalloc2(n, tOut, n, vOut));
  if (rank == 0) {
    for (PetscInt i = 0; i < n; ++i) {
      (*tOut)[i] = t[(size_t)i];
      (*vOut)[i] = v[(size_t)i];
    }
  }
  PetscCallMPI(MPI_Bcast(*tOut, n, MPIU_REAL, 0, comm));
  PetscCallMPI(MPI_Bcast(*vOut, n, MPIU_REAL, 0, comm));
  *nOut = n;
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BcDataLoadScaleFile(MPI_Comm comm, const char filename[], BcData *bc)
{
  PetscFunctionBegin;
  PetscCall(LoadScaleTable(comm, filename, &bc->nScale, &bc->scaleT, &bc->scaleV));
  PetscCall(PetscPrintf(comm, "Inlet scale file %s (all inlets fallback): %" PetscInt_FMT " samples, t=[%g, %g], scale=[%g, %g]\n", filename, bc->nScale, (double)bc->scaleT[0], (double)bc->scaleT[bc->nScale - 1], (double)bc->scaleV[0], (double)bc->scaleV[bc->nScale - 1]));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BcDataLoadInletScaleFile(MPI_Comm comm, const char filename[], BcData *bc, PetscInt inletNumber)
{
  PetscFunctionBegin;
  PetscCheck(inletNumber >= 1 && inletNumber <= BC_MAX_INLETS, comm, PETSC_ERR_ARG_OUTOFRANGE, "inletNumber %" PetscInt_FMT " not in [1, %d]", inletNumber, BC_MAX_INLETS);
  PetscCall(LoadScaleTable(comm, filename, &bc->nScaleInlet[inletNumber], &bc->scaleTInlet[inletNumber], &bc->scaleVInlet[inletNumber]));
  PetscCall(PetscPrintf(comm, "inlet%" PetscInt_FMT " scale file %s: %" PetscInt_FMT " samples, t=[%g, %g], scale=[%g, %g]\n", inletNumber, filename, bc->nScaleInlet[inletNumber], (double)bc->scaleTInlet[inletNumber][0], (double)bc->scaleTInlet[inletNumber][bc->nScaleInlet[inletNumber] - 1], (double)bc->scaleVInlet[inletNumber][0], (double)bc->scaleVInlet[inletNumber][bc->nScaleInlet[inletNumber] - 1]));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BcDataLoadTimeTables(MPI_Comm comm, BcData *bc, const BcConfig *config, PetscBool steady)
{
  std::map<PetscInt, std::string> inletFiles;

  PetscFunctionBegin;
  if (!config) PetscFunctionReturn(PETSC_SUCCESS);
  if (!config->scaleFile.empty()) {
    PetscCall(BcDataLoadScaleFile(comm, config->scaleFile.c_str(), bc));
    if (steady) PetscCall(PetscPrintf(comm, "Warning: inlet_scale_file with steady_ns uses t=0 (first table value = %g)\n", (double)bc->scaleV[0]));
  }
  for (const auto &inlet : config->inlets) {
    auto result = inletFiles.emplace(inlet.number, inlet.scaleFile);
    PetscCheck(result.second || result.first->second == inlet.scaleFile, comm, PETSC_ERR_ARG_WRONG, "Inlets sharing number %" PetscInt_FMT " must use the same time table", inlet.number);
  }
  for (const auto &entry : inletFiles) {
    if (!entry.second.empty()) PetscCall(BcDataLoadInletScaleFile(comm, entry.second.c_str(), bc, entry.first));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BcDataScaleAtTime(const BcData *bc, PetscReal time, PetscReal *scale)
{
  PetscFunctionBegin;
  PetscCall(InterpScaleTable(bc->nScale, bc->scaleT, bc->scaleV, time, scale));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BcDataScaleAtTimeInlet(const BcData *bc, PetscInt inletNumber, PetscReal time, PetscReal *scale)
{
  PetscFunctionBegin;
  if (inletNumber >= 1 && inletNumber <= BC_MAX_INLETS && bc->nScaleInlet[inletNumber] > 0) {
    PetscCall(InterpScaleTable(bc->nScaleInlet[inletNumber], bc->scaleTInlet[inletNumber], bc->scaleVInlet[inletNumber], time, scale));
  } else {
    PetscCall(BcDataScaleAtTime(bc, time, scale));
  }
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode inlet_velocity(PetscInt dim, PetscReal time, const PetscReal x[], PetscInt, PetscScalar u[], void *ctx)
{
  InletBcCtx *ictx = (InletBcCtx *)ctx;
  BcData     *bc   = ictx->bc;
  PetscReal   s    = bc->inletScale;
  PetscReal   fs   = 1.0;
  PetscInt    d;

  PetscCall(BcDataSampleVelocity(bc, x, dim, u));
  PetscCall(BcDataScaleAtTimeInlet(bc, ictx->inletNumber, time, &fs));
  s *= fs;
  if (s != 1.0) {
    for (d = 0; d < dim; ++d) u[d] *= s;
  }
  return PETSC_SUCCESS;
}

PetscErrorCode outlet_pressure(PetscInt, PetscReal, const PetscReal x[], PetscInt, PetscScalar p[], void *ctx)
{
  return BcDataSamplePressure((BcData *)ctx, x, p);
}

static void BcDataAuditValue(uint64_t *hash, PetscReal value)
{
  const auto *bytes = reinterpret_cast<const unsigned char *>(&value);
  for (size_t i = 0; i < sizeof(value); ++i) {
    *hash ^= bytes[i];
    *hash *= UINT64_C(1099511628211);
  }
}

static PetscErrorCode BcDataAuditSide(int exoid, const BcData *bc, const char role[], PetscInt id, PetscInt number)
{
  MPI_Comm comm = PETSC_COMM_SELF;
  int      faces, df, length;
  PetscInt count;
  uint64_t profile = UINT64_C(14695981039346656037), waveform = profile;
  std::vector<int> nodes, counts;

  PetscFunctionBegin;
  PetscCallExternal(ex_get_set_param, exoid, EX_SIDE_SET, id, &faces, &df);
  PetscCallExternal(ex_get_side_set_node_list_len, exoid, id, &length);
  PetscCheck(faces > 0 && length > 0, comm, PETSC_ERR_ARG_WRONG, "Boundary Side Set %" PetscInt_FMT " is empty", id);
  counts.resize(faces);
  nodes.resize(length);
  PetscCallExternal(ex_get_side_set_node_list, exoid, id, counts.data(), nodes.data());
  std::sort(nodes.begin(), nodes.end());
  nodes.erase(std::unique(nodes.begin(), nodes.end()), nodes.end());
  for (const int node : nodes) {
    PetscCheck(node > 0 && node <= bc->numNodes, comm, PETSC_ERR_FILE_READ, "Invalid Exodus node %d in Side Set %" PetscInt_FMT, node, id);
    if (number > 0) {
      const PetscReal amp = bc->useNodalSpeed ? bc->speed[node - 1] : 1.0;
      for (PetscInt d = 0; d < bc->dim; ++d) BcDataAuditValue(&profile, amp * bc->normal[(node - 1) * bc->dim + d]);
    } else if (!strcmp(role, "outlet")) {
      BcDataAuditValue(&profile, bc->useConstantPressure ? bc->constantPressure : bc->pressure[node - 1]);
    }
  }
  const bool ownScale = number > 0 && number <= BC_MAX_INLETS && bc->nScaleInlet[number];
  const PetscInt n = number ? (ownScale ? bc->nScaleInlet[number] : bc->nScale) : 0;
  const PetscReal *times = ownScale ? bc->scaleTInlet[number] : bc->scaleT, *values = ownScale ? bc->scaleVInlet[number] : bc->scaleV;
  for (PetscInt i = 0; i < n; ++i) {
    BcDataAuditValue(&waveform, times[i]);
    BcDataAuditValue(&waveform, values[i]);
  }
  PetscCall(PetscIntCast(nodes.size(), &count));
  PetscCall(PetscPrintf(comm, "BC_AUDIT %s id=%" PetscInt_FMT " inlet=%" PetscInt_FMT " faces=%d nodes=%" PetscInt_FMT " profile=%016llx times=%" PetscInt_FMT " waveform=%016llx scale=%.17g\n", role, id, number, faces, count, (unsigned long long)profile, n, (unsigned long long)waveform, (double)(number ? bc->inletScale : 1.0)));
  PetscFunctionReturn(PETSC_SUCCESS);
}

static PetscErrorCode BcDataAuditLocal(int exoid, const BcData *bc)
{
  PetscFunctionBegin;
  for (PetscInt i = 0; i < bc->numInlets; ++i) PetscCall(BcDataAuditSide(exoid, bc, "inlet", bc->inletIds[i], bc->inletNumbers[i]));
  for (PetscInt i = 0; i < bc->numWalls; ++i) PetscCall(BcDataAuditSide(exoid, bc, "wall", bc->wallIds[i], 0));
  for (PetscInt i = 0; i < bc->numOutlets; ++i) PetscCall(BcDataAuditSide(exoid, bc, "outlet", bc->outletIds[i], 0));
  PetscFunctionReturn(PETSC_SUCCESS);
}

PetscErrorCode BcDataAudit(MPI_Comm comm, const char filename[], const BcData *bc)
{
  PetscMPIInt    rank;
  PetscErrorCode error = PETSC_SUCCESS;

  PetscFunctionBegin;
  PetscCallMPI(MPI_Comm_rank(comm, &rank));
  if (rank == 0) {
    int   cpu = sizeof(double), ws = 0;
    float version = 0.0;
    int   exoid = ex_open(filename, EX_READ, &cpu, &ws, &version);
    if (exoid < 0) error = PETSC_ERR_FILE_OPEN;
    else {
      error = BcDataAuditLocal(exoid, bc);
      if (ex_close(exoid) != 0 && !error) error = PETSC_ERR_FILE_READ;
    }
  }
  PetscCallMPI(MPI_Bcast(&error, 1, MPI_INT, 0, comm));
  PetscCheck(!error, comm, error, "Cannot audit boundary data from %s", filename);
  PetscFunctionReturn(PETSC_SUCCESS);
}
