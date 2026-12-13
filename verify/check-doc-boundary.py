#!/usr/bin/env python3
"""Reject repository documents that point outside the repository.

The workspace next to the clone is not shipped with it, so any tracked Markdown
that names a workspace-only path is a dead link for everybody else. Cite a
commit/tag or an `experiments/ddconf/evidence/*.json` receipt instead.

Exit 0 when clean, 1 with a list of offenders.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PATTERNS = [
    re.compile(r"C:[\\/]Agent[\\/]", re.I),
    re.compile(r"(?<![A-Za-z0-9_])_(reports|recover|split|probe)/"),
]
SKIP_PREFIXES = ("baseline/", "build/", "runs/", "doc/figures/")
# The policy file has to name the forbidden patterns in order to forbid them.
SKIP_FILES = {"AGENTS.md"}


def tracked_markdown() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "*.md"],
        cwd=ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8", "replace")
    return [ROOT / p for p in out.split("\0") if p]


def main() -> int:
    offenders = []
    for path in tracked_markdown():
        rel = path.relative_to(ROOT).as_posix()
        if rel in SKIP_FILES or rel.startswith(SKIP_PREFIXES):
            continue
        for no, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            for pat in PATTERNS:
                m = pat.search(line)
                if m:
                    offenders.append(f"{rel}:{no}: {m.group(0)}  |  {line.strip()[:90]}")
                    break
    if offenders:
        print(f"document boundary: {len(offenders)} offending line(s)")
        for o in offenders:
            print("  " + o)
        print("\nCite a commit/tag or evidence/*.json instead of a workspace path.")
        return 1
    print("OK document boundary: no tracked Markdown points outside the repository")
    return 0


if __name__ == "__main__":
    sys.exit(main())
