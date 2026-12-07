#!/usr/bin/env python3
"""Check Git hygiene invariants for this repository.

Fails (exit 1) when:

* a tracked file matches .gitignore, i.e. the index and the ignore policy
  disagree (tracked files are never ignored, so this is always a policy bug);
* a tracked blob exceeds MAX_TRACKED_BYTES.

Warns (does not fail) when a tracked symlink points at a path that is absent
in this checkout.  Large external inputs are expected to be absent in a fresh
clone, so this is deliberately only a warning.

Usage: python verify/check-repo-hygiene.py
"""

import subprocess
import sys
from pathlib import Path
from typing import List

MAX_TRACKED_BYTES = 8 * 1024 * 1024
MAX_WARNINGS = 10


def git(*args):
    """Run git and return stdout (compatible with Python 3.6)."""
    return subprocess.run(
        ["git"] + list(args),
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        universal_newlines=True,
    ).stdout


def main():
    # type: () -> int
    failures = []  # type: List[str]
    warnings = []  # type: List[str]

    ignored = [p for p in git("ls-files", "-ci", "--exclude-standard").splitlines() if p]
    if ignored:
        failures.append("tracked files that match .gitignore:")
        failures.extend("  " + p for p in ignored)

    for line in git("ls-tree", "-rl", "HEAD").splitlines():
        meta, path = line.split("\t", 1)
        size = int(meta.split()[3])
        if size > MAX_TRACKED_BYTES:
            failures.append(
                "tracked blob over %d MiB: %s (%d bytes)"
                % (MAX_TRACKED_BYTES // (1024 * 1024), path, size)
            )

    missing = 0
    for line in git("ls-files", "-s").splitlines():
        meta, path = line.split("\t", 1)
        if not meta.startswith("120000"):
            continue
        target = git("show", ":" + path).strip()
        if not (Path(path).parent / target).resolve().exists():
            missing += 1
            if missing <= MAX_WARNINGS:
                warnings.append("missing symlink target: %s -> %s" % (path, target))
    if missing > MAX_WARNINGS:
        warnings.append("... %d more missing symlink targets" % (missing - MAX_WARNINGS))

    for warning in warnings:
        print("WARN " + warning)
    for failure in failures:
        print("FAIL " + failure)
    if failures:
        return 1
    print(
        "OK tracked integrity: no ignored-tracked files, no blob over %d MiB, %d missing symlink target(s)"
        % (MAX_TRACKED_BYTES // (1024 * 1024), missing)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
