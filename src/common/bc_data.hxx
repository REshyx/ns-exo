#pragma once

#include <petsc.h>
#include <petscdmplex.h>

#ifdef __cplusplus
extern "C" {
#endif

#define BC_MAX_INLETS 16

typedef struct BcData BcData;
typedef struct BcConfig BcConfig;

typedef enum {
  BC_FIELD_SAMPLING_AUTO,
  BC_FIELD_SAMPLING_NODE,
  BC_FIELD_SAMPLING_IDW2
} BcFieldSampling;

typedef struct {
  BcData  *bc;
  PetscInt inletNumber; /* 1-based waveform index */
} InletBcCtx;

struct BcData {
  PetscInt   numNodes;
  PetscInt   dim;
  PetscReal *coords;    /* numNodes * dim, exodus ordering */
  PetscReal *normal;    /* numNodes * dim */
  PetscReal *speed;     /* node-wise multiplier in the Exodus profile */
  PetscReal *pressure;  /* prescribed nodal pressure, zero without a profile */
  PetscBool  useNodalSpeed;
  PetscBool  useConstantPressure;
  PetscReal  constantPressure;
  PetscInt   fieldSampling;
  PetscBool  interpolateVelocity;
  PetscBool  interpolatePressure;
  PetscReal  tol;       /* coordinate match tolerance */
  PetscReal  inletScale; /* extra constant multiplier (default 1) */
  PetscInt   nScale;    /* fallback time-scale table length; 0 = unused */
  PetscReal *scaleT;
  PetscReal *scaleV;
  PetscInt   nScaleInlet[BC_MAX_INLETS + 1];
  PetscReal *scaleTInlet[BC_MAX_INLETS + 1];
  PetscReal *scaleVInlet[BC_MAX_INLETS + 1];
  PetscInt   gridNx;
  PetscInt   gridNy;
  PetscInt   gridNz;
  PetscReal  xmin[3];
  PetscReal  h[3];
  PetscInt  *gridHead;
  PetscInt  *gridNext;
  PetscInt  *inletIds;
  PetscInt  *inletNumbers;
  InletBcCtx *inletCtx;
  PetscInt   numInlets;
  PetscInt  *wallIds;
  PetscInt   numWalls;
  PetscInt  *outletIds;
  PetscInt   numOutlets;
};

PetscErrorCode BcDataCreate(MPI_Comm, BcData **);
PetscErrorCode BcDataDestroy(BcData **);
PetscErrorCode BcDataReadExodus(MPI_Comm, const char[], BcData *, const BcConfig *);
PetscErrorCode BcDataAudit(MPI_Comm, const char[], const BcData *);
PetscErrorCode BcDataLoadTimeTables(MPI_Comm, BcData *, const BcConfig *, PetscBool);
PetscErrorCode BcDataScaleAtTime(const BcData *, PetscReal, PetscReal *);
PetscErrorCode BcDataScaleAtTimeInlet(const BcData *, PetscInt, PetscReal, PetscReal *);
PetscErrorCode BcDataBuildGrid(BcData *);
PetscErrorCode BcDataFindNode(const BcData *, const PetscReal[], PetscInt *);
PetscErrorCode BcDataSampleVelocity(const BcData *, const PetscReal[], PetscInt, PetscScalar[]);
PetscErrorCode BcDataSamplePressure(const BcData *, const PetscReal[], PetscScalar *);
PetscErrorCode BcDataVerifyMeshCoords(MPI_Comm, DM, const BcData *);

PetscErrorCode zero_velocity(PetscInt, PetscReal, const PetscReal[], PetscInt, PetscScalar[], void *);
PetscErrorCode inlet_velocity(PetscInt, PetscReal, const PetscReal[], PetscInt, PetscScalar[], void *);
PetscErrorCode outlet_pressure(PetscInt, PetscReal, const PetscReal[], PetscInt, PetscScalar[], void *);

#ifdef __cplusplus
}
#endif
