#!/usr/bin/env python3
"""Check staged batch planning, failure continuation and honest grouping.

Process callbacks below are development fixtures, never numerical results.
"""

import contextlib
import copy
import importlib.util
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "experiments/ddconf"))
import campaign
import run as entry


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def options(**changes):
    values = dict(matrix="experiments/ddconf/matrix.json", manifest=None, stage="e3-synthetic",
                  campaign="fixture", batch_id="batch-a", platform="local", ranks=None,
                  cases=None, methods=None, profiles=["controlled"], phase=None,
                  repeats=1, timeout=0, role="validation", run=False, steps=None)
    values.update(changes)
    return SimpleNamespace(**values)


def invalid(root, args):
    try:
        campaign.load_plan(root, args)
    except entry.Invalid:
        return
    raise AssertionError("Invalid campaign selection was accepted")


def main():
    with tempfile.TemporaryDirectory(prefix="ns-exo-ddconf-campaign-") as temporary:
        root = Path(temporary)
        target = root / "experiments/ddconf"
        target.mkdir(parents=True)
        for name in ("matrix.json", "manifest.json"):
            shutil.copy2(ROOT / "experiments/ddconf" / name, target / name)
        (root / ".gitignore").write_text("runs/\n")
        git(root, "init", "-q")
        git(root, "config", "user.name", "Campaign fixture")
        git(root, "config", "user.email", "fixture@localhost")
        git(root, "add", ".")
        git(root, "commit", "-qm", "Campaign development fixture")
        plan = campaign.load_plan(root, options())
        assert len(plan["children"]) == 10
        assert {x["method"] for x in plan["children"]} == {"ras", "coarse-off", "coarse-on", "centerline", "parmmg"}
        assert len(campaign.load_plan(root, options(stage="e3-medium"))["children"]) == 4
        e5 = campaign.load_plan(root, options(stage="e5-strong-pilot"))
        assert {x["ranks"] for x in e5["children"]} == {32, 64, 128, 256, 512}
        assert all("not-a-new-large-mesh" in e5["mesh_scope"] for _ in [0])
        assert {x["measurement_scope"] for x in e5["children"]} == {"construction-only", "frozen-linear"}
        multi = campaign.load_plan(root, options(stage="e5-strong-multinode"))
        assert {x["ranks"] for x in multi["children"]} == {1024, 2048}
        assert multi["requested_resources"]["2048"] == {"nodes": 8, "ranks_per_node": 256}
        invalid(root, options(run=True, ranks=None))
        invalid(root, options(stage="e5-strong-pilot", run=True, ranks=[32], phase=None))
        invalid(root, options(stage="e5-strong-pilot", phase="transient"))
        invalid(root, options(methods=["hand"]))
        invalid(root, options(stage="e5-strong-multinode", ranks=[512]))
        both = campaign.load_plan(root, options(profiles=["controlled", "robust-ilu3"]))
        assert len(both["children"]) == 20
        base = both["resolved_manifest"]["profiles"]["controlled"]["argv"]
        robust = both["resolved_manifest"]["profiles"]["robust-ilu3"]["argv"]
        lhs, rhs = entry.option_map(base), entry.option_map(robust)
        assert {k for k in lhs.keys() | rhs.keys() if lhs.get(k) != rhs.get(k)} == {"-sub_pc_factor_levels", "-bench_post_ilu_levels"}
        preview = io.StringIO()
        with contextlib.redirect_stdout(preview):
            assert campaign.main(["--root", str(root), "--stage", "e3-synthetic", "--campaign", "fixture"]) == 0
        assert json.loads(preview.getvalue())["mode"] == "preview"
        assert not (root / "runs").exists()

        plan = campaign.load_plan(root, options(ranks=[4], cases=["y30"]))
        calls = []
        def invoke(child, log_path):
            calls.append(child["run_id"])
            log_path.write_text("Development process fixture only.\n")
            output = Path(child["output"])
            output.mkdir(parents=True)
            bad = len(calls) == 1
            metadata = {"schema_version": 1, "kind": "solver", "experiment_id": "E3", "role": "validation",
                        "run_id": child["run_id"], "source": {"commit": "fixture-source"},
                        "executable": {"sha256": "fixture-binary"}, "shared_configuration_sha256": "fixture-config",
                        "case": child["case"], "profile": child["profile"], "method": child["method"],
                        "phase": child["phase"], "composition": "multiplicative", "coarse_weight": 1,
                        "request": {"platform": "local", "ranks": 4, "threads_per_rank": 1},
                        "status": "failed" if bad else "passed"}
            result = {"passed": not bad, "execution": {"wall_seconds": 1000 if bad else 2},
                      "records": {"mesh": [{"fine_dofs": "100", "fine_cells": "120", "coarse_dofs": "10", "coarse_cells": "20", "fine_layout": "fixture-layout"}],
                                  "asm": [{"signature": "fixture-subdomains"}], "ready": [{"setup_s": "1"}],
                                  "system": [{"t": "0.0005", "shift": "2000", "rhs_norm": "2", "jacobian_probe_norm": "3"}],
                                  "linear": [{"iterations": "5"}], "frozen": [{"wall_s": "0.5"}]}}
            entry.write_json(output / "run.json", metadata)
            entry.write_json(output / "result.json", result)
            return 1 if bad else 0
        receipt = campaign.execute_plan(root, plan, invoke)
        assert len(calls) == 5 and len(receipt["children"]) == 5
        assert receipt["status"] == "completed_with_failures"
        assert sum(x["accepted"] for x in receipt["children"]) == 4
        summary = campaign.summarize_plan(plan)
        failed_group = next(x for x in summary["groups"] if x["method"] == "ras")
        assert failed_group["timing"]["process_seconds"] is None
        assert all(x["numerically_comparable_to_ras"] == "yes" for x in summary["rows"])
        try:
            campaign.execute_plan(root, plan, invoke)
        except entry.Invalid:
            pass
        else:
            raise AssertionError("Existing run outputs were overwritten")

        # A corrupt child receipt is a failed row and cannot stop other methods.
        another = campaign.load_plan(root, options(batch_id="batch-b", ranks=[4], cases=["y65"]))
        def malformed(child, log_path):
            output = Path(child["output"])
            output.mkdir(parents=True)
            (output / "result.json").write_text("{invalid")
            log_path.write_text("Malformed fixture\n")
            return 0
        broken = campaign.execute_plan(root, another, malformed)
        assert len(broken["children"]) == 5 and not any(x["accepted"] for x in broken["children"])
        assert all(not x["passed"] for x in campaign.summarize_plan(another)["rows"])

        # Coarse size, source commit and role are all explicit group boundaries.
        for i, child in enumerate(plan["children"]):
            path = Path(child["output"]) / "run.json"
            metadata = entry.read_json(path)
            metadata["method"] = "coarse-on"
            metadata["role"] = "probe" if i == 0 else "validation"
            metadata["source"]["commit"] = "other-source" if i == 1 else "fixture-source"
            entry.write_json(path, metadata)
            child["method"] = "coarse-on"
            result_path = Path(child["output"]) / "result.json"
            result = entry.read_json(result_path)
            result["records"]["mesh"][-1]["coarse_dofs"] = "11" if i == 2 else "10"
            entry.write_json(result_path, result)
        grouped = campaign.summarize_plan(plan)["groups"]
        # This legacy fixture has no actual transport capture: each timing must
        # remain separate, including the two otherwise identical final runs.
        assert len(grouped) == 5 and not any(x["performance_repeat_pooling"] for x in grouped)
    print("PASS campaign preview-only default, staged rank/phase selection, explicit smoother overlays, failure continuation, no overwrite and isolated unknown-runtime timings")


if __name__ == "__main__":
    main()
