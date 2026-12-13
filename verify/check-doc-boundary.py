#!/usr/bin/env python3
"""Reject repository documents that point outside the repository.

Two checks on every tracked Markdown file:
  * no workspace-only paths (`C:\\Agent\\...`, `_reports/`, `_recover/`, ...);
  * every relative link resolves to a tracked file or directory.

The workspace next to the clone is not shipped with it, so either kind of hit is
a dead end for everybody else. Cite a commit/tag or an
`experiments/ddconf/evidence/*.json` receipt instead.

`doc/notes/` and the archive directories keep original bytes and may carry dead
links from when they were written; they are skipped on purpose.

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
LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
SKIP_PREFIXES = ("baseline/", "build/", "runs/", "doc/figures/", "doc/notes/")
# The policy file has to name the forbidden patterns in order to forbid them.
SKIP_FILES = {"AGENTS.md"}


def tracked_markdown() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "*.md"],
        cwd=ROOT, capture_output=True, check=True,
    ).stdout.decode("utf-8", "replace")
    return [ROOT / p for p in out.split("\0") if p]


def check_links(rel: str, path: Path, text: str) -> list[str]:
    bad = []
    for raw in LINK.findall(text):
        target = raw.strip().strip("<>").split("#")[0].strip()
        if not target or target.startswith(("http://", "https://", "mailto:")):
            continue
        if not (path.parent / target).exists():
            bad.append(f"{rel}: broken link -> {raw.strip()}")
    return bad


def main() -> int:
    offenders = []
    for path in tracked_markdown():
        rel = path.relative_to(ROOT).as_posix()
        if rel in SKIP_FILES or rel.startswith(SKIP_PREFIXES):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for no, line in enumerate(text.splitlines(), 1):
            for pat in PATTERNS:
                m = pat.search(line)
                if m:
                    offenders.append(f"{rel}:{no}: {m.group(0)}  |  {line.strip()[:90]}")
                    break
        offenders.extend(check_links(rel, path, text))
    if offenders:
        print(f"document boundary: {len(offenders)} offending line(s)")
        for o in offenders:
            print("  " + o)
        print("\nCite a commit/tag or evidence/*.json instead of a workspace path.")
        return 1
    print("OK document boundary: no workspace paths, no broken relative links")
    return 0


if __name__ == "__main__":
    sys.exit(main())
