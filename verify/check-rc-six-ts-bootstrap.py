#!/usr/bin/env python3
"""Bounded wrapper-policy checks; no solver, MPI or scheduler operation."""
import argparse
import copy
import importlib.util
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
import time
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("rc_six_ts_wrapper_controls", ROOT / "experiments/ddconf/numerics/rc_six_ts_bootstrap.py")
wrapper = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wrapper)
checks = []


def accept(name, value):
    assert value, name
    checks.append({"name": name, "passed": True})


def reject(name, action, token):
    try:
        action()
    except (ValueError, OSError) as error:
        assert token in str(error), (name, str(error))
        checks.append({"name": name, "rejected": True})
    else:
        raise AssertionError(name + " was accepted")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    assert not args.output.exists()
    with tempfile.TemporaryDirectory(prefix="ns-exo-six-ts-wrapper-") as temporary:
        root = Path(temporary)
        app = root / "app"; app.mkdir()
        (app / "runs").mkdir()
        proof = root / "proof.json"; proof.write_bytes(b'{"synthetic":true}\n')
        row = wrapper.fp(proof)
        value = {"schema_version": 1, "kind": "ns_exo_rc_six_ts_execution_contract", "limits": wrapper.LIMITS.copy(),
                 "project": str(app), "sdk_root": str(root / "sdk"), "output": str(app / "runs/output"),
                 "pins": [row], "seven_libraries": {name: row for name in wrapper.KML}, "performance_qualified": False}
        value.update({key: row for key in ("preparation", "controller", "source_index", "profile", "loader_review", "owned_helper")})
        wrapper.validate_contract(value)
        accept("explicit_finite_wrapper_contract", True)
        for name, mutation, token in (
            ("wrong_kind", lambda v: v.update(kind="passed"), "contract"),
            ("old_900s_total_not_reused", lambda v: v["limits"].update(controller_seconds=900), "limits"),
            ("solver_120_unchanged", lambda v: v["limits"].update(solver_child_seconds=121), "limits"),
            ("public_145_unchanged", lambda v: v["limits"].update(public_wrapper_seconds=146), "limits"),
            ("native_2100_explicit", lambda v: v["limits"].update(native_seconds=1800), "limits"),
            ("relative_application", lambda v: v.update(project="relative"), "Absolute"),
            ("duplicate_pin_path", lambda v: v["pins"].append(v["pins"][0]), "Unique"),
            ("six_libraries_incomplete", lambda v: v["seven_libraries"].pop(next(iter(wrapper.KML))), "seven"),
            ("no_performance_promotion", lambda v: v.update(performance_qualified=True), "performance"),
            ("missing_owner", lambda v: v.pop("owned_helper"), "pin"),
        ):
            broken = copy.deepcopy(value); mutation(broken)
            reject(name, lambda b=broken: wrapper.validate_contract(b), token)
        wrapper.fresh_output(app / "runs/new", app)
        accept("fresh_APP_runs_output", True)
        reject("outside_output", lambda: wrapper.fresh_output(root / "outside", app), "Fresh")
        old = app / "runs/old"; old.mkdir()
        reject("existing_output", lambda: wrapper.fresh_output(old, app), "Fresh")
        accept("matching_content_pin", wrapper.pin(row) == row)
        proof.write_bytes(b'{"synthetic":false}\n')
        reject("changed_pinned_bytes", lambda: wrapper.pin(row), "changed")
        duplicate = root / "duplicate.json"; duplicate.write_bytes(b'{"a":1,"a":2}')
        reject("duplicate_JSON_key", lambda: wrapper.read(duplicate), "Duplicate")
        nonfinite = root / "nonfinite.json"; nonfinite.write_bytes(b'{"a":1e999}')
        reject("nonfinite_JSON", lambda: wrapper.read(nonfinite), "Nonfinite")
        bounded = root / "bounded.json"; bounded.write_bytes(b'{}')
        accept("JSON_exact_byte_limit", wrapper.read(bounded, 2) == {})
        reject("JSON_oversize_rejected", lambda: wrapper.read(bounded, 1), "Bounded")
        bounded.write_bytes(b'')
        reject("empty_JSON_rejected", lambda: wrapper.read(bounded), "empty")
        bounded.write_bytes(b'{}')
        class GrowingReader:
            seen = 0
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self, size):
                assert 0 < size <= 3 and self.seen + size <= 3, "Reader followed an unbounded writer"
                self.seen += size
                return b'x' * size
        growing = GrowingReader()
        with mock.patch.object(Path, "open", return_value=growing):
            reject("growing_stream_fingerprint_rejected", lambda: wrapper.fp(bounded), "changed")
        accept("growing_stream_reads_only_initial_size_plus_one", growing.seen == 3)
        if os.name == "posix":
            target = app / "runs/link"; target.symlink_to(root, target_is_directory=True)
            reject("symlink_output_ancestor", lambda: wrapper.fresh_output(target / "escape", app), "symlink")
            sys.path.insert(0, str(ROOT / "experiments/ddconf"))
            owner_module = wrapper.load("six_ts_test_controller", ROOT / "experiments/ddconf/numerics/small_transient_validation.py").owned_module()
            fast = wrapper.invoke(owner_module.OwnedProcesses, [sys.executable, "-B", "-c", "print('owned finite child')"], root, root / "fast", 3, time.monotonic() + 5)
            accept("real_local_finite_child_closed", fast["passed"] and fast["cleanup"]["remaining_running"] == [])
            code = "import subprocess,sys,time; p=subprocess.Popen([sys.executable,'-B','-c','import time;time.sleep(20)'],start_new_session=True);print(p.pid,flush=True);time.sleep(20)"
            slow = wrapper.invoke(owner_module.OwnedProcesses, [sys.executable, "-B", "-c", code], root, root / "slow", .6, time.monotonic() + 5)
            accept("real_nested_new_session_deadline_failed", slow["passed"] is False and "deadline" in slow.get("error", ""))
            accept("real_nested_descendants_cleaned", slow["cleanup"]["passed"] and len(slow["cleanup"]["known"]) >= 2 and not slow["cleanup"]["remaining_running"])
            # Global alarm expires during the helper's TERM grace. Both local
            # descendants ignore TERM, forcing the actual KILL/reap path.
            original_alarm = signal.getsignal(signal.SIGALRM)
            def alarm(_number, _frame):
                signal.setitimer(signal.ITIMER_REAL, 0)
                raise TimeoutError("synthetic global alarm")
            signal.signal(signal.SIGALRM, alarm)
            signal.setitimer(signal.ITIMER_REAL, .5)
            stubborn = "import signal,subprocess,sys,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);p=subprocess.Popen([sys.executable,'-B','-c','import signal,time;signal.signal(signal.SIGTERM,signal.SIG_IGN);time.sleep(20)'],start_new_session=True);print(p.pid,flush=True);time.sleep(20)"
            try:
                actual = wrapper.invoke(owner_module.OwnedProcesses, [sys.executable, "-B", "-c", stubborn], root, root / "alarm-cleanup", .2, time.monotonic() + .5)
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
                signal.signal(signal.SIGALRM, original_alarm)
            accept("global_alarm_only_paused_for_bounded_cleanup", actual["cleanup_alarm_pause"]["was_active"] and actual.get("global_deadline_exceeded") is True)
            accept("global_expiry_not_promoted_to_success", actual["passed"] is False and actual["cleanup"]["passed"] is True)
            accept("global_expiry_did_not_skip_KILL", len(actual["cleanup"]["known"]) >= 2 and not actual["cleanup"]["remaining_running"] and any(row["signal"] == int(signal.SIGKILL) for row in actual["cleanup"]["signals"]))
    result = {"schema_version": 1, "kind": "rc_six_ts_wrapper_controls", "passed": True, "checks": checks,
              "real_local_process_controls_executed": os.name == "posix",
              "scope": "Synthetic contract/path/pin boundaries and, on Linux, actual owned local child/session cleanup; zero MPI, solver, native query or submission",
              "new_MPI": 0, "new_queries": 0, "new_submissions": 0, "performance_qualified": False}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    wrapper.save(args.output, result)
    print("PASS", len(checks), "six-TS wrapper controls; zero MPI/query/submit")


if __name__ == "__main__":
    main()
