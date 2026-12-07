#!/usr/bin/env python3
"""Bounded separate-APP/four-pin controller checks; no MPI or solver execution."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "experiments/ddconf/numerics"
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("stream_project_controller", HERE / "stream_cache_validation.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
import small_transient_validation as reviewed
checks = 0


def check(value):
    global checks
    assert value
    checks += 1


def rejects(action):
    try:
        action()
    except (ValueError, gate.entry.Invalid):
        check(True)
        return
    raise AssertionError("Invalid explicit consumer selection was accepted")


check(gate.application_context() == (gate.entry.DEFAULT_ROOT, None, None))
rejects(lambda: gate.application_context(Path("/separate/app")))
rejects(lambda: gate.application_context(expected_cohort=Path("/cohort.json")))

with tempfile.TemporaryDirectory() as raw:
    root = Path(raw) / "project"
    root.mkdir()
    path = Path(raw) / "cohort.json"
    pins = {"source_commit": "a" * 40, "numerical_source_sha256": "f623735c2cf65f4f2ef41fa40f12265afd29e04089b8c041fe6ac945d6f374c6",
            "binary_sha256": "b" * 64, "actual_libpetsc_sha256": reviewed.audit.REVIEWED_PETSC}

    def write(value):
        path.write_text(json.dumps(value))

    for wrong in ({}, {"schema_version": 1, "kind": "unreviewed", "expected_cohort": pins},
                  {"schema_version": 2, "kind": "ns_exo_reviewed_application_cohort", "expected_cohort": pins}):
        write(wrong)
        rejects(lambda: gate.application_context(root, path))
    for key, bad in (("source_commit", "bad"), ("numerical_source_sha256", "c" * 64), ("actual_libpetsc_sha256", "d" * 64)):
        wrong = dict(pins, **{key: bad})
        write({"schema_version": 1, "kind": "ns_exo_reviewed_application_cohort", "expected_cohort": wrong})
        rejects(lambda: gate.application_context(root, path))
    write({"schema_version": 1, "kind": "ns_exo_reviewed_application_cohort", "expected_cohort": pins})
    # Valid syntax is insufficient: the real guard must reject the missing
    # numerical Git/build/binary/actual-library closure before any execution.
    rejects(lambda: gate.application_context(root, path))
    with mock.patch.object(reviewed, "guard", return_value=({}, {})) as guard:
        selected, observed, record = gate.application_context(root, path)
        check(selected == root.resolve() and observed == pins and record["sha256"] == gate.entry.digest(path))
        guard.assert_called_once_with(root.resolve(), pins)
        checks += 1

help_run = subprocess.run([sys.executable, str(HERE / "stream_cache_validation.py"), "--help"], capture_output=True, text=True)
check(help_run.returncode == 0 and all(option in help_run.stdout for option in ("--project", "--expected-cohort", "--transport", "--native-reference", "--cache-driver", "--stream-driver")))
print(json.dumps({"passed": True, "checks": checks, "scope": "separate application selection/guard and actual CLI import only; no numerical execution"}))
