#!/usr/bin/env python3
"""Force a fresh ns_fem build and fingerprint numerical sources and dependencies."""

import argparse
import datetime as dt
import os
from pathlib import Path
import sys
import time

from run import (DEFAULT_ROOT, Invalid, SCHEMA, capture, dependency_evidence,
                 digest, execute, git_state, numerical_sources, stamp, valid_fingerprint, write_json)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("-j", "--jobs", type=int, default=2)
    parser.add_argument("--allow-dirty", action="store_true", help="Development build; source content is still fingerprinted")
    parser.add_argument("--timeout", type=int, default=0)
    args = parser.parse_args(argv)
    try:
        root = args.root.resolve()
        if args.jobs < 1 or args.timeout < 0:
            raise Invalid("Build jobs must be positive and timeout nonnegative")
        source = git_state(root)
        if not source["clean"] and not args.allow_dirty:
            raise Invalid("Commit source changes before a formal build, or explicitly use --allow-dirty for development")
        before = numerical_sources(root)
        run_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ") + "-" + str(os.getpid())
        directory = root / "build/ddconf-builds" / run_id
        directory.mkdir(parents=True, exist_ok=False)
        command = ["make", "-B", "-j" + str(args.jobs), "ns_fem"]
        receipt = {"schema_version": SCHEMA, "kind": "ns_fem_build", "status": "running", "passed": False,
                   "build_id": run_id, "source": source, "source_files": before,
                   "command": command, "started_utc": stamp(), "build_log": str((directory / "build.log").relative_to(root)),
                   "toolchain": {}}
        for label, tool in (("make", ["make", "--version"]), ("mpicc", ["mpicc", "--version"]),
                            ("mpicc_show", ["mpicc", "-show"]), ("mpicxx", ["mpicxx", "--version"]),
                            ("mpicxx_show", ["mpicxx", "-show"]), ("gcc", ["gcc", "--version"])):
            receipt["toolchain"][label] = capture(tool, root)
        write_json(directory / "receipt.json", receipt)
        write_json(root / "build/ddconf-build.json", receipt)
        start = time.monotonic()
        rc, error = execute(command, root, os.environ.copy(), directory / "build.log", args.timeout)
        after = numerical_sources(root)
        source_after = git_state(root)
        executable = root / "ns_fem"
        errors = []
        if rc != 0:
            errors.append(f"make exited {rc}")
        if error:
            errors.append(error)
        if before["sha256"] != after["sha256"]:
            errors.append("numerical source files changed during compilation")
        if not executable.is_file() or not os.access(executable, os.X_OK):
            errors.append("fresh executable is missing or not executable")
        if executable.is_file():
            receipt["executable"] = {"path": "ns_fem", "sha256": digest(executable), "bytes": executable.stat().st_size}
            receipt["dependencies"] = dependency_evidence(executable, root)
            libraries = receipt["dependencies"]["ldd"]
            if libraries.get("returncode") != 0 or "not found" in libraries.get("output", ""):
                errors.append("built executable dependencies did not resolve")
            files = receipt["dependencies"].get("files", [])
            for suffix in ("/include/petscconf.h", "/lib/petsc/conf/petscvariables", "/lib/libpetsc.so"):
                if not any(x["path"].endswith(suffix) or (suffix == "/lib/libpetsc.so" and "/lib/libpetsc.so." in x["path"]) for x in files):
                    errors.append("missing PETSc fingerprint " + suffix)
            dependencies = receipt["dependencies"]
            for key in ("petscconf", "petscvariables", "libpetsc", "actual_libpetsc"):
                if not valid_fingerprint(dependencies.get(key)):
                    errors.append("missing valid PETSc fingerprint " + key)
            if dependencies.get("actual_libpetsc", {}).get("sha256") != dependencies.get("libpetsc", {}).get("sha256"):
                errors.append("PETSC_DIR library differs from the actual library resolved by ldd")
        receipt.update({"status": "passed" if not errors else "failed", "passed": not errors,
                        "execution": {"exit_code": rc, "error": error, "wall_seconds": time.monotonic() - start},
                        "errors": errors, "source_after": source_after, "source_files_after": after,
                        "completed_utc": stamp()})
        write_json(directory / "receipt.json", receipt)
        write_json(root / "build/ddconf-build.json", receipt)
        print(str(root / "build/ddconf-build.json"))
        print("PASS fresh ns_fem build" if not errors else "FAIL " + "; ".join(errors))
        return 0 if not errors else 1
    except (Invalid, OSError, ValueError) as exc:
        print(f"ddconf-build: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
