#!/usr/bin/env python3
"""Bounded synthetic parser controls; these are never actual MPI evidence."""
import copy
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("metric_gate", ROOT / "experiments/ddconf/numerics/stab_metric_probe_gate.py")
gate = importlib.util.module_from_spec(spec); spec.loader.exec_module(gate)
keys = sorted(gate.audit.BASE_TRANSPORT_KEYS)
capture = {"schema_version": 1, "stage": "after_launcher_before_exec", "recorded_keys": keys,
           "values": {key: "tcp,sm,self" if key == "UCX_TLS" else None for key in keys}}
library = {"path": "synthetic-library", "bytes": 12, "sha256": "a" * 64}
launch = {"passed": True, "status": "passed", "actual_ranks": 1, "process_manager": "drun-pmix",
          "rank_records": [{"rank": 0, "host": "synthetic-host", "executable": "synthetic-binary", "transport_environment": capture}],
          "dependency": {"actual_libpetsc": library}}
build = {"dependencies": {"new": {"actual_libpetsc": library}}}
row = {"expected": "positive", "ranks": 1, "binary": {"path": "synthetic-binary"}}


def text(legacy=False):
    lines = []
    for phase in sorted(gate.PHASES):
        cube = "cube" in phase
        seen = "1,1,1,1,1,1" if cube else "1,1,0,0,0,0"
        lines.append("STAB_METRIC_PROBE phase=%s legacy=%d ranks=1 owned_cells=%d ghost_cells=0 empty_ranks=0 primary_dofs=24 callbacks=%d max_error=%g seen=%s" %
                     (phase, legacy, 6 if cube else 2, 6 if cube else 2, 2 if legacy else 0, seen))
    lines.append("STAB_METRIC_PROBE passed=%d legacy=%d failures=%d" % (not legacy, legacy, 6 if legacy else 0))
    return "\n".join(lines)


assert gate.verify_row(row, 0, None, text(), launch, build)["passed"]
legacy = {**row, "expected": "legacy_counterexample"}
assert gate.verify_row(legacy, 1, None, text(True), launch, build)["passed"]  # launcher may aggregate the native nonzero
assert not gate.verify_row(legacy, 1, None, "MPI_Init failed\n", launch, build)["passed"]
assert not gate.verify_row(row, 0, None, text().replace("seen=1,1,1,1,1,1", "seen=6,0,0,0,0,0"), launch, build)["passed"]
assert not gate.verify_row(row, 0, "child_deadline", text(), launch, build)["passed"]
bad = copy.deepcopy(launch); bad["dependency"]["actual_libpetsc"]["sha256"] = "0" * 64
assert not gate.verify_row(row, 0, None, text(), bad, build)["passed"]
api = {**row, "expected": "api_existing"}
message = "Stabilization metric cannot overwrite an existing auxiliary field\nSTAB_METRIC_PROBE api_rejection=73 case=existing-aux\nSTAB_METRIC_PROBE api_exit=73 legacy=0\n"
assert gate.verify_row(api, 1, None, message, launch, build)["passed"]
assert not gate.verify_row(api, 1, None, "arbitrary startup error\n", launch, build)["passed"]
assert not gate.verify_row(api, 1, None, message.replace("api_exit=73", "not_finalized=73"), launch, build)["passed"]
fatal = {**row, "expected": "fatal_missing"}
message = "Cellwise stabilization requires its P0 tensor auxiliary field\nMPI_Abort was invoked\n"
assert gate.verify_row(fatal, 73, None, message, launch, build)["passed"]
assert not gate.verify_row(fatal, 73, None, message.replace("MPI_Abort", "unrelated"), launch, build)["passed"]
assert not gate.verify_row(fatal, 73, None, "MPI_Abort from unknown startup error\n", launch, build)["passed"]
print("PASS 12 synthetic callback/parser/negative controls; no MPI")
