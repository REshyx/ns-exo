#!/usr/bin/env python3
"""Actual small TetGen P/E zero-effect control; no scheduler or PDE invocation."""
import argparse
import importlib.util
import json
from pathlib import Path
import signal
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/ddconf"))
spec = importlib.util.spec_from_file_location("e6_driver_check_construct", ROOT / "experiments/ddconf/construct.py")
tool = importlib.util.module_from_spec(spec); spec.loader.exec_module(tool)
from e6_geometry import Domain, FACES
from e6_audit import backend_output


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument("--driver", required=True); parser.add_argument("--output", required=True)
    args = parser.parse_args(); output = tool.fresh(args.output); identity = tool.verify_driver(args.driver)
    points = [(0., 0., 0.), (1., 0., 0.), (0., 1., 0.), (0., 0., 1.), (.2, .2, .2), (.3, .2, .2)]
    facets = [(face, marker) for face, marker in zip(FACES, (11, 21, 101, 102))]
    source = {"fine_volume": 1/6, "domain": Domain(points[:4], [(0, 1, 2, 3)], facets)}
    point_file = output / "shared-points.txt"; tool.write_text(point_file, tool.text_points(points)); rows = []
    deadline = time.monotonic()+60
    try:
        for name, edges in (("P", []), ("E", [(4, 5)])):
            directory = tool.fresh(output / name); inp, raw = directory / "input.txt", directory / "raw.json"
            tool.backend_input(inp, point_file, points, facets, edges)
            execution = tool.run_child([str(Path(args.driver).resolve()), str(inp), str(raw)], directory / "process", 10, deadline)
            assert execution["passed"], execution
            tets, all_edges, result = backend_output(tool.load(raw), points, facets, [(4, 5)], source)
            assert result["point_bijection"]["added_points"] == 0 and result["segment_retention"] == [True]
            rows.append({"method": name, "nodes": len(points), "tetrahedra": len(tets), "constraint_present": True,
                         "exterior_markers_exact": result["exterior_markers_exact"], "raw": tool.fingerprint(raw),
                         "process": tool.fingerprint(directory / "process/execution.json"), "tet_signature": result["tet_connectivity_signature"]})
        assert tool.verify_driver(args.driver) == identity
        tool.save(output / "result.json", {"kind": "ns_exo_e6_actual_tetgen_zero_effect_control", "passed": True, "rows": rows,
                  "same_point_file": tool.fingerprint(point_file), "driver": identity,
                  "purpose": "actual edge recovery API control where unconstrained mesh already has the edge; not blood-geometry or solver qualification",
                  "pde_qualification": False, "performance_qualification": False})
    finally: signal.setitimer(signal.ITIMER_REAL, 0)
    print(json.dumps({"passed": True, "cases": len(rows), "output": str(output)})); return 0


if __name__ == "__main__": raise SystemExit(main())
