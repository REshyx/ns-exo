#pragma once

#include <petsc.h>
#include <array>
#include <string>
#include <vector>

struct BcSideSet {
  PetscInt    id = 0;
  std::string name;
};

struct BcInlet {
  BcSideSet   side;
  PetscInt    number = 0;
  std::string scaleFile;
};

struct BcOutlet {
  BcSideSet                  side;
  std::array<PetscReal, 4>   parameters{}; /* Rp, Rd, C, L */
};

struct BcConfig {
  std::array<std::string, 3> normal;
  std::string               amplitude;
  std::string               pressureField;
  std::string               meshLengthUnit;
  std::string               scaleFile;
  std::string               outletModel;
  std::string               outletTable;
  PetscReal                 inletScale = 1.0;
  PetscReal                 constantPressure = 0.0;
  PetscBool                 hasConstantPressure = PETSC_FALSE;
  std::vector<BcInlet>      inlets;
  std::vector<BcSideSet>    walls;
  std::vector<BcOutlet>     outlets;
};

PetscErrorCode BcConfigFromOptions(MPI_Comm, PetscBool, BcConfig *, const BcConfig **, PetscBool *);
