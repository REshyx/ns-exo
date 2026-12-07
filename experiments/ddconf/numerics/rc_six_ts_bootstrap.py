#!/usr/bin/env python3
"""Bounded allocation wrapper for one reviewed six-run small RC TS plan.

This wrapper never submits, queries native state, retries, changes physics or
issues an admission. The unchanged public six-run controller owns each MPI
child. This process tracks that controller across local session boundaries.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import time

LIMITS = {"solver_child_seconds": 120, "public_wrapper_seconds": 145,
          "controller_seconds": 1500, "native_seconds": 2100}
KML = frozenset("libkscalapack.so.25.2.1 libkscalapack_full.so libkblas.so.25.2.1 libklapack.so.25.2.1 libklapack_full.so libkservice.so.25.2.1 libkm.so.25.2.1".split())


def require(value, message):
    if not value:
        raise ValueError(message)


def read(path, limit=4 * 1024**2):
    path = Path(path)
    before = path.stat()
    require(path.is_file() and 0 < before.st_size <= limit, "Bounded wrapper JSON exceeded or is empty")
    with path.open("rb") as src:
        raw = src.read(limit + 1)
    after = path.stat()
    require(len(raw) <= limit and len(raw) == before.st_size and
            (before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_ino, after.st_size, after.st_mtime_ns), "Wrapper JSON changed while reading")
    def unique(pairs):
        value = {}
        for key, item in pairs:
            require(key not in value, "Duplicate wrapper JSON key")
            value[key] = item
        return value
    def number(token):
        value = float(token)
        require(math.isfinite(value), "Nonfinite wrapper JSON")
        return value
    def invalid(token):
        raise ValueError("Nonfinite wrapper JSON: " + token)
    return json.loads(raw, object_pairs_hook=unique, parse_float=number, parse_constant=invalid)


def fp(path):
    path = Path(path)
    before = path.stat()
    require(path.is_file() and before.st_size <= 256 * 1024**2, "Bounded wrapper file exceeded: " + str(path))
    h, seen = hashlib.sha256(), 0
    with path.open("rb") as src:
        # One extra byte proves that a concurrently growing stream is not the
        # pinned initial file. Never chase a writer after a failed cleanup.
        remaining = before.st_size + 1
        while remaining:
            chunk = src.read(min(1024**2, remaining))
            if not chunk:
                break
            h.update(chunk)
            seen += len(chunk)
            remaining -= len(chunk)
    after = path.stat()
    require(seen == before.st_size and (before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_ino, after.st_size, after.st_mtime_ns), "Wrapper file changed while hashing")
    return {"path": str(path.resolve()), "bytes": after.st_size, "sha256": h.hexdigest()}


def same(a, b):
    return isinstance(a, dict) and isinstance(b, dict) and all(a.get(k) == b.get(k) for k in ("bytes", "sha256"))


def pin(record):
    require(isinstance(record, dict) and Path(record.get("path", "")).is_absolute(), "Absolute wrapper pin required")
    actual = fp(record["path"])
    require(same(actual, record), "Wrapper pin changed: " + record["path"])
    return actual


def save(path, value):
    with Path(path).open("xb") as out:
        out.write((json.dumps(value, indent=2, allow_nan=False) + "\n").encode())


def fresh_output(path, project):
    require(path.is_absolute() and project.is_absolute(), "Absolute project/output required")
    for item in (path, *path.parents):
        require(not item.is_symlink(), "Output ancestor is a symlink")
    require(not path.exists() and path.resolve().is_relative_to((project / "runs").resolve()), "Fresh output below APP/runs required")


def validate_contract(value):
    require(value.get("schema_version") == 1 and value.get("kind") == "ns_exo_rc_six_ts_execution_contract", "Wrong six-TS wrapper contract")
    require(value.get("limits") == LIMITS, "Six-TS limits differ from the reviewed finite budget")
    for name in ("project", "sdk_root", "output"):
        require(isinstance(value.get(name), str) and Path(value[name]).is_absolute(), "Absolute contract path required: " + name)
    for name in ("preparation", "controller", "source_index", "profile", "loader_review", "owned_helper"):
        record = value.get(name)
        require(isinstance(record, dict) and Path(record.get("path", "")).is_absolute() and
                type(record.get("bytes")) is int and record["bytes"] > 0 and
                re.fullmatch(r"[0-9a-f]{64}", str(record.get("sha256"))) is not None, "Invalid contract pin: " + name)
    require(isinstance(value.get("pins"), list) and value["pins"] and
            len({r.get("path") for r in value["pins"]}) == len(value["pins"]), "Unique nonempty full pin closure required")
    require(set(value.get("seven_libraries", {})) == KML, "Exactly seven reviewed KML libraries required")
    require(value.get("performance_qualified") is False, "Small TS wrapper cannot grant performance qualification")


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def invoke(owner_class, argv, cwd, output, seconds, deadline):
    started, process, owner = time.monotonic(), None, None
    result = {"argv": argv, "timeout_seconds": seconds, "passed": False}
    old = {}
    try:
        def stop(number, _frame):
            raise InterruptedError("Six-TS wrapper signal " + str(number))
        for number in (signal.SIGINT, signal.SIGTERM):
            old[number] = signal.signal(number, stop)
        with output.with_suffix(".stdout").open("xb") as out, output.with_suffix(".stderr").open("xb") as err:
            process = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=out, stderr=err, start_new_session=True)
            owner = owner_class(process.pid)
            while process.poll() is None:
                owner.snapshot()
                require(time.monotonic() < min(deadline, started + seconds), "Six-TS owned command deadline exceeded")
                time.sleep(.1)
            result["returncode"] = process.returncode
    except BaseException as error:
        result["error"] = type(error).__name__ + ": " + str(error)
    finally:
        # The one global deadline must not interrupt TERM-wait before the
        # reviewed helper reaches its bounded KILL/reap path. No successful
        # runtime budget is extended: an expired deadline remains a failure.
        timer = signal.setitimer(signal.ITIMER_REAL, 0)
        cleanup_started = time.monotonic()
        result["cleanup_alarm_pause"] = {"was_active": timer[0] > 0,
                                         "remaining_seconds": timer[0], "scope": "bounded owned-local cleanup only"}
        for number in old:
            signal.signal(number, signal.SIG_IGN)
        try:
            result["cleanup"] = owner.stop(process) if owner else {"passed": process is None, "remaining_running": []}
        except BaseException as error:
            result["cleanup"] = {"passed": False, "error": str(error)}
        for number, handler in old.items():
            signal.signal(number, handler)
        remaining = min(timer[0] - (time.monotonic() - cleanup_started), deadline - time.monotonic())
        if timer[0] > 0 and remaining > 0:
            signal.setitimer(signal.ITIMER_REAL, remaining, timer[1])
        if time.monotonic() >= deadline or (timer[0] > 0 and remaining <= 0):
            result["global_deadline_exceeded"] = True
            result.setdefault("error", "Global deadline expired during bounded cleanup; original limit retained")
    result.update(wall_seconds=time.monotonic() - started,
                  stdout=fp(output.with_suffix(".stdout")), stderr=fp(output.with_suffix(".stderr")))
    result["passed"] = result.get("returncode") == 0 and not result.get("error") and result["cleanup"]["passed"] is True
    return result


def library_snapshot(contract, app, out, label, owner, deadline):
    result = invoke(owner.OwnedProcesses, ["/usr/bin/ldd", str(app / "ns_fem")], app, out / (label + "-ldd"), 30, deadline)
    save(out / (label + "-ldd-execution.json"), result)
    require(result["passed"], "Actual compute ldd failed")
    text = Path(result["stdout"]["path"]).read_text()
    parsed = {}
    for line in text.splitlines():
        match = re.match(r"\s*(\S+)\s+=>\s+(/\S+)\s+\(", line)
        if match:
            require(match[1] not in parsed, "Duplicate actual ldd library")
            parsed[match[1]] = match[2]
    require({k for k, p in parsed.items() if "/kml/gcc/" in p} == KML, "Actual compute KML library set differs")
    records = {}
    for name, expected in contract["seven_libraries"].items():
        require(parsed.get(name) == expected["path"], "Actual compute KML path differs: " + name)
        actual = fp(parsed[name])
        require(same(actual, expected) and actual["path"] == expected["resolved_path"], "Actual compute KML content/resolved path differs: " + name)
        records[name] = actual
    petsc = [path for name, path in parsed.items() if name.startswith("libpetsc.so")]
    require(len(petsc) == 1, "Actual compute PETSc is missing or ambiguous")
    actual = fp(petsc[0])
    expected = contract["actual_libpetsc"]
    require(petsc[0] == expected["path"] and actual["path"] == expected["resolved_path"] and same(actual, expected),
            "Actual compute PETSc path/resolved path/bytes differ")
    return {"libraries": records, "actual_libpetsc": actual, "ldd_execution": fp(out / (label + "-ldd-execution.json"))}


def run(args):
    started = time.monotonic()
    contract_fp = fp(args.contract)
    require(contract_fp["sha256"] == args.contract_sha256, "Scheduled execution contract differs")
    c = read(args.contract)
    validate_contract(c)
    app, sdk, out = (Path(c[name]) for name in ("project", "sdk_root", "output"))
    fresh_output(out, app)
    # An allocation is required, but its real rank/layout and cgroup proof
    # remains the responsibility of each of the six public launch receipts.
    alloc = os.environ.get("CCS_ALLOC_FILE")
    require(alloc and Path(alloc).is_file() and Path(alloc).stat().st_size <= 1024**2, "No bounded actual CCS allocation file")
    require(os.environ.get("UCX_TLS") == "tcp,sm,self" and all(os.environ.get(name) == "1" for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")), "Explicit TCP and one thread required")
    require(os.environ.get("NS_EXO_PLATFORM_ENV") == c["profile"]["path"], "Actual profile path differs")
    for key in ("preparation", "controller", "source_index", "profile", "loader_review", "owned_helper"):
        pin(c[key])
    sys.path.insert(0, str(sdk / "experiments/ddconf"))
    tool = load("rc_six_ts_controller", Path(c["controller"]["path"]))
    owner = tool.owned_module()
    require(same(fp(owner.__file__), c["owned_helper"]), "Actual outer owner is not the reviewed SDK stream copy")
    prep = read(c["preparation"]["path"])
    require(prep.get("profile") == "controlled_rc_graph" and prep.get("passed") is True, "RC-on actual preparation required")
    state, built = tool.guard(app, prep["expected_cohort"])
    sdk_state = tool.entry.git_state(sdk)
    source_index = read(c["source_index"]["path"])
    require(sdk_state.get("clean") is True and sdk_state == source_index["source"], "Frozen SDK source changed")
    deadline = started + LIMITS["controller_seconds"]
    out.mkdir(parents=True)
    allocation = out / "allocation.txt"
    allocation.write_bytes(Path(alloc).read_bytes())
    receipt = {"schema_version": 1, "kind": "ns_exo_rc_six_ts_bootstrap_execution", "passed": False,
               "started_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(), "contract": contract_fp,
               "limits": LIMITS, "host": socket.gethostname(), "parent_affinity": sorted(os.sched_getaffinity(0)),
               "allocation": fp(allocation), "source_before": state, "sdk_source_before": sdk_state,
               "performance_qualified": False, "scope": "Six small actual production TS runs; no scheduler query/submission or large/performance qualification"}
    previous = signal.getsignal(signal.SIGALRM)
    def alarm(_number, _frame):
        # A single global alarm includes preflight and final audit; cleanup is
        # bounded separately by the reviewed local OwnedProcesses contract.
        signal.setitimer(signal.ITIMER_REAL, 0)
        raise TimeoutError("Six-TS total controller alarm1500s")
    signal.signal(signal.SIGALRM, alarm)
    signal.setitimer(signal.ITIMER_REAL, max(.001, deadline - time.monotonic()))
    try:
        receipt["pins_before"] = [pin(row) for row in c["pins"]]
        receipt["libraries_before"] = library_snapshot(c, app, out, "before", owner, deadline)
        command = [sys.executable, "-B", c["controller"]["path"], "run", "--preparation", c["preparation"]["path"], "--output", str(out / "controller")]
        receipt["controller_execution"] = invoke(owner.OwnedProcesses, command, sdk, out / "controller", LIMITS["controller_seconds"], deadline)
        require(receipt["controller_execution"]["passed"], "Original six-TS controller failed")
        gate = out / "controller/transient-gate.json"
        result = read(gate)
        require(result.get("passed") is True and result.get("profile") == "controlled_rc_graph" and len(result.get("commands", [])) == len(result.get("runs", [])) == 6, "Original six actual TS gate did not close")
        require(all(row.get("passed") is True and row.get("rc_callback_coverage", {}).get("passed") is True for row in result["runs"]), "Six actual RC callback audits did not close")
        receipt["original_transient_gate"] = fp(gate)
        receipt["libraries_after"] = library_snapshot(c, app, out, "after", owner, deadline)
        require(all(receipt["libraries_before"][key] == receipt["libraries_after"][key] for key in ("libraries", "actual_libpetsc")), "Compute library closure changed")
        receipt["pins_after"] = [pin(row) for row in c["pins"]]
        receipt["source_after"] = tool.entry.git_state(app)
        receipt["sdk_source_after"] = tool.entry.git_state(sdk)
        require(receipt["source_after"] == state and receipt["sdk_source_after"] == sdk_state, "Source changed during six TS")
        require(time.monotonic() < deadline, "Six-TS total budget exhausted")
        receipt["passed"] = True
    except BaseException as error:
        receipt["error"] = type(error).__name__ + ": " + str(error)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        receipt["wall_seconds"] = time.monotonic() - started
        receipt["finished_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        save(out / "bootstrap-result.json", receipt)
    print(json.dumps({"passed": receipt["passed"], "error": receipt.get("error"), "output": str(out / "bootstrap-result.json")}))
    return 0 if receipt["passed"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--contract", type=Path, required=True)
    parser.add_argument("--contract-sha256", required=True)
    args = parser.parse_args()
    # Cover even the pre-output contract/import/source preflight. The inner
    # alarm uses the same remaining global budget and records runtime failure.
    previous = signal.getsignal(signal.SIGALRM)
    def alarm(_number, _frame):
        signal.setitimer(signal.ITIMER_REAL, 0)
        raise TimeoutError("Six-TS global wrapper alarm1500s")
    signal.signal(signal.SIGALRM, alarm)
    signal.setitimer(signal.ITIMER_REAL, LIMITS["controller_seconds"])
    try:
        return run(args)
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


if __name__ == "__main__":
    raise SystemExit(main())
