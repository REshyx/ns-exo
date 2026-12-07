The wrap centroid exact-location stage uses `DM_POINTLOCATION_REMOVE` and maps
its compact cell SF through `ilocal`. In the pinned PETSc 3.25 development build,
`NONE` reports `numFound` but retains an uncompressed cell array and null
`ilocal` when only some queries hit. Traversing the returned SF can then discard
exact hits after earlier misses. `REMOVE` locates the original coordinates
without performing nearest-point projection and explicitly maps partial hits.

The probe uses one tetrahedron and four bbox candidates in the order
miss, hit, miss, hit. It asserts that `REMOVE` returns precisely query indices
1 and 3, including the late hit, and leaves all input coordinates unchanged.
`NONE` output is diagnostic: the probe still passes if a future PETSc fixes it.

Build after sourcing the selected PETSc/MPI environment:

```sh
mkdir -p build
mpicxx -std=c++11 -O2 -I"$PETSC_DIR/include" \
  verify/ddconf_location_probe.cxx -L"$PETSC_DIR/lib" \
  -Wl,-rpath,"$PETSC_DIR/lib" -lpetsc -o build/ddconf_location_probe
```

Run one rank inside a real compute allocation with `-skip_petscrc
-dm_plex_hash_location`. The final marker must report
`DDCONF_LOCATION_PROBE passed=1 remove_usable=2 remove_late_hit=1
remove_coordinate_change=0` (with other diagnostic fields interspersed).

The FEM call-site audit finds only the wrap centroid exact stage used strict
`NONE`; it now uses `REMOVE`. The remote-support helper already uses `REMOVE`.
Other FEM calls use `NEAREST` deliberately and retain explicit projection
diagnostics or serve the existing nearest fallback. The FVM path is unchanged.
Existing pre-fix cohorts must retain their source/binary identity and cannot be
combined with a corrected wrap cohort as a final same-source timing comparison.

SZCS job 2180877 passed on cn12038 on 2026-11-19 with one typed core and 256 MB
requested memory. The pinned library returned NONE edges for query 0 (not found)
and query 1, discarding the late exact query 3. REMOVE returned query 1 and query
3, retained both exact hits, and changed no coordinate. Launcher rank, binding
and exit checks also passed. Raw evidence is under
`/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-platform-dev-20261119/ns-exo/runs/ddconf-platform/location-remove-regression-20261119-214437/`.
