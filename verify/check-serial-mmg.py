#!/usr/bin/env python3
"""Check serial MMG publication and the unchanged locked-interface probe."""
from pathlib import Path
import math
import re
import sys

root = Path(sys.argv[1])
for name in ("serial-parmetis", "serial-wrap", "serial-two-level", "serial-no-surf", "locked", "locked-reference"):
    path = root / name / "solver.log"
    if not path.exists():
        continue
    log = path.read_text(encoding="utf-8", errors="replace")
    assert "Process exit=0\n" in log, name
    dims = re.findall(r"interpolation OK  P is fine x coarse = (\d+) x (\d+)", log)
    assert len(dims) == 1 and all(int(x) > 0 for x in dims[0]), name
    if name.startswith("serial-"):
        assert "Serial MMG completed on rank zero with PETSC_COMM_SELF" in log, name
        counts = re.findall(r"mmg level (\d+) result: (\d+) cells", log)
        assert counts and all(int(n) > 0 for _, n in counts), name
    if "wrap" in name or name == "serial-no-surf":
        wrap = re.findall(r"wrap: \|W\|=(\d+) .*ifaceMiss=(\d+) centroidMiss=(\d+)", log)
        assert len(wrap) == 1 and wrap[0][1:] == ("0", "0"), name
    norms = re.findall(r"max/mean (\S+)/(\S+)", log)
    assert norms and all(math.isfinite(float(v)) for pair in norms for v in pair), name
    walls = re.findall(r"\|u\| wall n=\d+ max/mean (\S+)/(\S+)", log)
    assert walls and all(abs(float(v)) < 1e-12 for pair in walls for v in pair), name
    print("PASS {} interpolation {} x {}".format(name, *dims[0]))
reference = root / "locked-reference/solver.log"
current = root / "locked/solver.log"
if reference.exists() and current.exists():
    patterns = (
        r"^  parmmg level \d+ result: \d+ cells",
        r"^interp_probe: interpolation OK .*",
        r"^  overlap-part level \d+ rank \d+ local cells \d+",
        r"^Face Sets.*",
        r"^  level \d+ faces wall/inlet/outlet/other.*",
        r"^  (?:fine|coarse) .* \|u\| wall .*",
    )
    for pattern in patterns:
        old = re.findall(pattern, reference.read_text(encoding="utf-8", errors="replace"), re.M)
        new = re.findall(pattern, current.read_text(encoding="utf-8", errors="replace"), re.M)
        assert old and sorted(old) == sorted(new), pattern
    print("PASS locked-interface coarse cells, labels, partition layout and transfer probes match")
