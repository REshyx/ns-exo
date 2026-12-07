# Compile-only, in an independently frozen SDK. Never overwrite APP/ns_fem.
include Makefile

SOURCE_ROOT ?= $(CURDIR)
PROBE_BINARY ?= build/coarse-cache-lifecycle
.DEFAULT_GOAL := $(PROBE_BINARY)

$(PROBE_BINARY): verify/coarse-cache-lifecycle.cxx $(SOURCE_ROOT)/src/fem/centerline_pc.cxx $(SOURCE_ROOT)/src/fem/centerline_pc.hxx $(SOURCE_ROOT)/src/fem/fine_pattern_pc.hxx $(SOURCE_ROOT)/src/fem/wk_rc_graph_preallocation.hxx $(SOURCE_ROOT)/src/fem/mesh_transfer.cxx $(SOURCE_ROOT)/src/fem/mesh_transfer.hxx $(SOURCE_ROOT)/src/fem/mesh_transfer_remote.cxx $(SOURCE_ROOT)/src/fem/mesh_transfer_remote.hxx
	mkdir -p -- $(@D)
	$(CXX) $(CPPFLAGS) $(PETSC_CXX_FLAGS) $(CXXFLAGS) $(LDFLAGS) -O2 -fno-fast-math -I$(SOURCE_ROOT)/src/fem '-DNS_EXO_COARSE_CACHE_SOURCE="$(SOURCE_ROOT)/src/fem/centerline_pc.cxx"' -o $@ $< $(SOURCE_ROOT)/src/fem/mesh_transfer.cxx $(SOURCE_ROOT)/src/fem/mesh_transfer_remote.cxx $(PETSC_LINK_LIBS) $(LDLIBS)
