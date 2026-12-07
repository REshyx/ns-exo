.DEFAULT_GOAL := all
.DELETE_ON_ERROR:

PETSC_SOURCE ?= /work1/siat_crl_2/SHYX/SoftWare/petsc
PETSC_SNAPSHOT ?= $(if $(NS_EXO_PETSC_DIR),$(NS_EXO_PETSC_DIR),$(if $(wildcard $(CURDIR)/baseline/petsc),$(CURDIR)/baseline/petsc,$(PETSC_DIR)))
PETSC_ARCH ?= arch-linux-c-release-plex
DAWN_GCC_ROOT ?= /public/software/compiler/devtoolset-11/root/usr

include $(PETSC_SNAPSHOT)/$(PETSC_ARCH)/lib/petsc/conf/petscvariables

CXX := $(subst $(PETSC_SOURCE),$(PETSC_SNAPSHOT),$(CXX_LINKER))
ifneq ($(wildcard $(DAWN_GCC_ROOT)/bin/g++),)
export MPICH_CXX := $(DAWN_GCC_ROOT)/bin/g++
endif
PETSC_CXX_FLAGS := $(CXX_FLAGS) $(CXX_DEPFLAGS) $(subst $(PETSC_SOURCE),$(PETSC_SNAPSHOT),$(PETSC_CC_INCLUDES) $(EXODUSII_INCLUDE))
PETSC_LINK_LIBS := $(subst $(PETSC_SOURCE),$(PETSC_SNAPSHOT),$(PETSC_LIB))

COMMON := build/common/bc_data.o build/common/bc_config.o build/common/solver_options.o build/common/mesh_serial.o
FEM := build/fem/ns_exo_overlap_test.o build/fem/centerline_pc.o build/fem/mesh_transfer.o build/fem/mesh_transfer_remote.o build/fem/mesh_cache.o
FVM := build/fvm/ns_exo.o
TOOL := build/tools/cache_probe.o

.PHONY: all clean
all: ns_fem ns_fvm

ns_fem: $(FEM) $(COMMON)
	$(CXX) $(LDFLAGS) -o $@ $^ $(PETSC_LINK_LIBS) -ljansson $(LDLIBS)

ns_fvm: $(FVM) $(COMMON)
	$(CXX) $(LDFLAGS) -o $@ $^ $(PETSC_LINK_LIBS) -ljansson $(LDLIBS)

# Standalone harness for the mesh cache: write, rebuild and verify a cached mesh.
cache_probe: $(TOOL) build/fem/mesh_cache.o
	$(CXX) $(LDFLAGS) -o $@ $^ $(PETSC_LINK_LIBS) -ljansson $(LDLIBS)

build/%.o: src/%.cxx
	mkdir -p -- $(@D)
	$(CXX) $(CPPFLAGS) $(PETSC_CXX_FLAGS) $(CXXFLAGS) -Isrc/common -c $< -o $@

build/tools/%.o: tools/%.cxx
	mkdir -p -- $(@D)
	$(CXX) $(CPPFLAGS) $(PETSC_CXX_FLAGS) $(CXXFLAGS) -Isrc/common -Isrc/fem -c $< -o $@

clean:
	$(RM) ns_fem ns_fvm cache_probe $(FEM) $(FVM) $(COMMON) $(TOOL) $(FEM:.o=.d) $(FVM:.o=.d) $(COMMON:.o=.d) $(TOOL:.o=.d)

-include $(FEM:.o=.d) $(FVM:.o=.d) $(COMMON:.o=.d) $(TOOL:.o=.d)

