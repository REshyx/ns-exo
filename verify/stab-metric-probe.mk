# Compile only. Execution belongs to a separately reviewed small allocation.
include Makefile

PROBE_BINARY ?= build/stab-metric-probe
PROBE_APP_SOURCE ?= $(CURDIR)/src/fem/ns_exo_overlap_test.cxx
PROBE_LEGACY ?= 0

$(PROBE_BINARY): verify/stab-metric-probe.cxx $(PROBE_APP_SOURCE) $(filter-out build/fem/ns_exo_overlap_test.o,$(FEM)) $(COMMON)
	mkdir -p -- $(@D)
	$(CXX) $(CPPFLAGS) $(PETSC_CXX_FLAGS) $(CXXFLAGS) -Isrc/common -Isrc/fem -DNS_EXO_PROBE_LEGACY=$(PROBE_LEGACY) '-DNS_EXO_PROBE_APP_SOURCE="$(PROBE_APP_SOURCE)"' -o $@ $< $(filter-out build/fem/ns_exo_overlap_test.o,$(FEM)) $(COMMON) $(PETSC_LINK_LIBS) -ljansson $(LDLIBS)
