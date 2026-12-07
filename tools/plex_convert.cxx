/* Convert an Exodus/DMPlex-readable mesh into PETSc's native HDF5 DMPlex layout.
 *
 * The first conversion still pays the one-off Exodus read (PETSc's Exodus reader
 * builds the whole mesh on rank 0 and distributes it); every later run loads the
 * .h5 through DMPlexCreateFromFile instead, which skips the Exodus connectivity
 * and side-set parsing that dominates large meshes.
 *
 *   plex_convert -in mesh.e -out mesh.h5 [-plex_name coarse] [-view_face_sets]
 *
 * Pair it with  -mesh mesh.h5 -bc_source_mesh mesh.e  so the boundary reader
 * still gets the Exodus side sets and nodal fields.
 */
#include <petscdm.h>
#include <petscdmplex.h>
#include <petscsf.h>
#include <petscviewerhdf5.h>
#include <petsctime.h>

static PetscErrorCode ReportFaceSets(DM dm)
{
  DMLabel  label = NULL;
  PetscInt nv    = 0;
  PetscFunctionBegin;
  PetscCall(DMGetLabel(dm, "Face Sets", &label));
  if (label) PetscCall(DMLabelGetNumValues(label, &nv));
  PetscCall(PetscPrintf(PetscObjectComm((PetscObject)dm), "face-set label values: %" PetscInt_FMT "\n", nv));
  PetscFunctionReturn(PETSC_SUCCESS);
}

int main(int argc, char **argv)
{
  DM            dm = NULL, dmd = NULL;
  PetscViewer   viewer;
  PetscSF       sf = NULL;
  char          infile[PETSC_MAX_PATH_LEN] = "", outfile[PETSC_MAX_PATH_LEN] = "", plexname[64] = "coarse";
  PetscInt      cStart, cEnd, vStart, vEnd, fStart, fEnd;
  PetscBool     flg, viewSets = PETSC_FALSE;
  PetscLogDouble t0, t1;
  PetscMPIInt   rank, size;

  PetscCall(PetscInitialize(&argc, &argv, NULL, NULL));
  MPI_Comm_rank(PETSC_COMM_WORLD, &rank);
  MPI_Comm_size(PETSC_COMM_WORLD, &size);

  PetscCall(PetscOptionsGetString(NULL, NULL, "-in", infile, sizeof(infile), &flg));
  PetscCall(PetscOptionsGetString(NULL, NULL, "-out", outfile, sizeof(outfile), &flg));
  PetscCall(PetscOptionsGetString(NULL, NULL, "-plex_name", plexname, sizeof(plexname), NULL));
  PetscCall(PetscOptionsGetBool(NULL, NULL, "-view_face_sets", &viewSets, NULL));
  if (!infile[0] || !outfile[0]) {
    PetscCall(PetscPrintf(PETSC_COMM_WORLD, "usage: plex_convert -in mesh.e -out mesh.h5 [-plex_name coarse] [-view_face_sets]\n"));
    PetscCall(PetscFinalize());
    return 1;
  }

  PetscCall(PetscTime(&t0));
  PetscCall(DMPlexCreateFromFile(PETSC_COMM_WORLD, infile, plexname, PETSC_TRUE, &dm));
  if (size > 1) {
    PetscCall(DMPlexDistribute(dm, 0, &sf, &dmd));
    if (dmd) {
      PetscCall(DMDestroy(&dm));
      dm = dmd;
    }
    PetscCall(PetscSFDestroy(&sf));
  }
  PetscCall(PetscTime(&t1));
  PetscCall(DMPlexGetHeightStratum(dm, 0, &cStart, &cEnd));
  PetscCall(DMPlexGetDepthStratum(dm, 0, &vStart, &vEnd));
  PetscCall(DMPlexGetHeightStratum(dm, 1, &fStart, &fEnd));
  PetscCall(PetscPrintf(PETSC_COMM_WORLD,
                        "read %s: cells=%" PetscInt_FMT " vertices=%" PetscInt_FMT " faces=%" PetscInt_FMT " read_s=%.3f ranks=%d\n",
                        infile, cEnd - cStart, vEnd - vStart, fEnd - fStart, (double)(t1 - t0), (int)size));
  if (viewSets) PetscCall(ReportFaceSets(dm));

  PetscObjectSetName((PetscObject)dm, plexname);
  PetscCall(PetscTime(&t0));
  PetscCall(PetscViewerCreate(PETSC_COMM_WORLD, &viewer));
  PetscCall(PetscViewerSetType(viewer, PETSCVIEWERHDF5));
  PetscCall(PetscViewerFileSetMode(viewer, FILE_MODE_WRITE));
  PetscCall(PetscViewerFileSetName(viewer, outfile));
  PetscCall(DMView(dm, viewer));
  PetscCall(PetscViewerDestroy(&viewer));
  PetscCall(PetscTime(&t1));
  PetscCall(PetscPrintf(PETSC_COMM_WORLD, "wrote %s: write_s=%.3f\n", outfile, (double)(t1 - t0)));
  if (rank == 0) PetscCall(PetscPrintf(PETSC_COMM_WORLD, "done\n"));

  PetscCall(DMDestroy(&dm));
  PetscCall(PetscFinalize());
  return 0;
}
