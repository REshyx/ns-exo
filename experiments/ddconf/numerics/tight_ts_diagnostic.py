#!/usr/bin/env python3
"""Two separately named tighter RAS TS solves; never replace controlled data."""
import argparse
import copy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import small_transient_validation as common

audit, entry, batch = common.audit, common.entry, common.batch
PROFILE = "diagnostic_tight_ts"
CHANGES = {"-ksp_rtol": "1e-8", "-ksp_atol": "1e-10", "-snes_rtol": "1e-8", "-snes_atol": "1e-10"}
CAMPAIGN = "small-ts-v9-tight-diagnostic-p4-20261120-r3"


def owned_module():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    result = common.module("owned_cleanup", Path(__file__).resolve().parents[1] / "mesh_stream_campaign.py")
    common.require(callable(result.OwnedProcesses.snapshot) and callable(result.OwnedProcesses.stop), "Owned cleanup API is incomplete")
    return result


def public_argv(root, manifest, storage, action="run"):
    run_id = storage + "-ras-tight-steps3-r3"
    return [sys.executable, str(root / "experiments/ddconf/run.py"), "--manifest", str(manifest), action, "--platform", "szcs", "--ranks", "4", "--threads", "1", "--role", "validation", "--campaign", CAMPAIGN,
            "--run-id", run_id, "--experiment", "E3", "--case", "y30-ts-" + storage, "--method", "ras", "--profile", PROFILE,
            "--phase", "transient", "--composition", "multiplicative", "--coarse-weight", "1", "--timeout", "120", "--", "-ts_max_steps", "3"]


def step_outlets(path):
    try:
        pending, steps = [], []
        for line in path.read_text().splitlines():
            match = re.fullmatch(r"WK step outlet([0-9]+) FaceSet=([0-9]+) Q=(\S+) dQdt=(\S+) P=(\S+) Pd=(\S+)\s*", line.strip())
            if match:
                number, face, *values = match.groups()
                row = {"outlet": int(number), "face_set": int(face), **dict(zip(("Q", "dQdt", "P", "Pd"), map(audit.finite, values)))}
                common.require(all(row[key] is not None for key in ("Q", "dQdt", "P", "Pd")), "Nonfinite outlet diagnostic")
                pending.append(row)
            match = re.search(r"\bTS step=([0-9]+) t=(\S+)", line)
            if match and int(match[1]) > 0:
                number, when = int(match[1]), audit.finite(match[2])
                common.require(number == len(steps) + 1 and sorted(row["face_set"] for row in pending) == [101, 102] and audit.relative_equal(when, number * .001), "Missing/mismatched step/outlet diagnostics")
                steps.append({"step": number, "time": when, "outlets": pending}); pending = []
        common.require(len(steps) == 3 and not pending, "Incomplete three-step outlet diagnostics")
        return {"available": True, "log": audit.fingerprint(path), "steps": steps, "precision": "original %g output only; not complete-field or high-precision equality"}
    except (OSError, ValueError) as error:
        return {"available": False, "error": str(error)}


def prepare(args):
    original = audit.read(args.preparation)
    root, out = Path(original["project"]), args.output.resolve()
    common.guard(root)
    common.require(not out.exists() and root in out.parents and common.unchanged(original["inputs"] + [original["manifest"], original["build"]]), "Use fresh output with unchanged original preparation")
    baseline = audit.read(args.controlled_gate)
    common.require(baseline.get("passed") is True and len(baseline.get("runs", [])) == 6 and audit.fingerprint(args.controlled_gate)["sha256"] == "19cddd7df562a47e5425d1aad33ba3e07679785f58943dcf24e0541b337fa645", "Pinned controlled six-run gate required")
    owner = owned_module()
    data = audit.read(Path(original["manifest"]["path"]))
    common.require(PROFILE not in data["profiles"], "A new diagnostic profile is required")
    data = copy.deepcopy(data); before = list(data["profiles"]["controlled"]["argv"]); after = list(before)
    for key, value in CHANGES.items():
        common.require(after.count(key) == 1, "Ambiguous original tolerance option")
        after[after.index(key) + 1] = value
    common.require([token for index, token in enumerate(before) if index == 0 or before[index - 1] not in CHANGES] ==
                   [token for index, token in enumerate(after) if index == 0 or after[index - 1] not in CHANGES], "Only the four tolerance values may change")
    data["profiles"][PROFILE] = {"description": "Diagnostic only: KSP/SNES rtol1e-8 atol1e-10; original controlled unchanged", "argv": after}
    out.mkdir(parents=True)
    manifest = out / "manifest-diagnostic-tight.json"; common.save(manifest, data)
    planned = []
    for storage in ("exodus", "cache"):
        command = public_argv(root, manifest, storage)
        preview = public_argv(root, manifest, storage, "dry-run")
        response = subprocess.run(preview, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False)
        common.require(response.returncode == 0, "Actual APP public dry-run failed: " + response.stderr)
        metadata = json.loads(response.stdout)
        opts = audit.option_map(metadata["argv"])
        common.require(metadata["source"]["commit"] == common.APP and metadata["request"]["ranks"] == 4 and metadata["profile"] == PROFILE and metadata["experiment_id"] == "E3" and
                       all(opts.get(key) == value for key, value in CHANGES.items()) and opts["-dt"] == "0.001" and opts["-ts_max_steps"] == "3" and opts["-ksp_max_it"] == "600" and opts["-snes_max_it"] == "20" and opts["-sub_pc_factor_levels"] == "1",
                       "Actual APP dry-run changed a reviewed control")
        common.save(out / ("command-" + storage + ".json"), command)
        common.save(out / ("preview-" + storage + ".json"), metadata)
        planned.append({"storage": storage, "public_command": command, "command_receipt": audit.fingerprint(out / ("command-" + storage + ".json")), "preview": audit.fingerprint(out / ("preview-" + storage + ".json"))})
    records = original["inputs"] + [original["build"], audit.fingerprint(args.controlled_gate), audit.fingerprint(args.preparation)]
    result = {"schema_version": 1, "kind": "ns_exo_tight_ts_diagnostic_preparation", "passed": True,
              "project": str(root), "original_preparation": audit.fingerprint(args.preparation), "controlled_gate": audit.fingerprint(args.controlled_gate),
              "manifest": audit.fingerprint(manifest), "profile": PROFILE, "only_changes": CHANGES, "original_references": records,
              "controller": audit.fingerprint(Path(__file__)), "planned_runs": planned,
              "startup_import": {"passed": True, "owned_helper": audit.fingerprint(Path(owner.__file__)), "netcdf_python_helper": audit.fingerprint(Path(__file__).resolve().parents[3] / "tools/exodus_netcdf.py")},
              "scope": "diagnostic preparation including full imports and actual public CLI previews; original six-run gate retained"}
    common.save(out / "preparation.json", result); print(json.dumps({"preparation": str(out / "preparation.json"), "passed": True}), flush=True)


def execute(args):
    prep = audit.read(args.preparation); root, out = Path(prep["project"]), args.output.resolve()
    common.require(prep.get("passed") is True and not out.exists() and root in out.parents and os.environ.get("UCX_TLS") == "tcp,sm,self", "Fresh explicit tcp tiny diagnostic required")
    state, built = common.guard(root)
    common.require(common.unchanged(prep["original_references"] + [prep["manifest"], prep["controller"]]), "Original/diagnostic inputs changed")
    campaign_module = owned_module()
    common.require(common.unchanged([prep["startup_import"]["owned_helper"], prep["startup_import"]["netcdf_python_helper"]]), "Prepared import dependencies changed")
    campaign = CAMPAIGN; out.mkdir(parents=True)
    report = {"schema_version": 1, "kind": "ns_exo_tight_ts_diagnostic", "passed": False,
              "scope": "two tiny tighter RAS solves; not the controlled cohort or full-field equality",
              "preparation": audit.fingerprint(args.preparation), "profile": PROFILE, "only_changes": CHANGES, "commands": [], "runs": []}
    try:
        for storage in ("exodus", "cache"):
            run_id = storage + "-ras-tight-steps3-r3"; directory = root / "runs/ddconf" / campaign / run_id
            selected = next(value for value in prep["planned_runs"] if value["storage"] == storage)
            argv = public_argv(root, prep["manifest"]["path"], storage)
            common.require(selected["public_command"] == argv and common.unchanged([selected["command_receipt"], selected["preview"]]), "Actual command differs from the reviewed APP preview")
            start, error, cleanup = time.monotonic(), None, None
            with (out / (run_id + ".log")).open("w") as log:
                process = subprocess.Popen(argv, cwd=root, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
                owned = campaign_module.OwnedProcesses(process.pid)
                while process.poll() is None:
                    owned.snapshot()
                    if time.monotonic() - start > 145:
                        cleanup = owned.stop(process); error = "controller wait exceeded145s; observed owned local descendants cleaned; remote exit not independently asserted"
                        break
                    try: process.wait(timeout=.25)
                    except subprocess.TimeoutExpired: pass
            report["commands"].append({"run_id": run_id, "argv": argv, "returncode": process.returncode, "error": error, "cleanup": cleanup, "seconds": time.monotonic() - start, "log": audit.fingerprint(out / (run_id + ".log"))})
            row = audit.audit_run(directory, audit.Resolver()); row["storage"] = storage
            row["outlet_steps_diagnostic"] = step_outlets(directory / "solve.log")
            report["runs"].append(row)
            print(json.dumps({"run_id": run_id, "returncode": process.returncode, "strict_passed": row["passed"]}), flush=True)
        baseline = audit.read(Path(prep["controlled_gate"]["path"]))
        original_pair = next(value for value in baseline["pairs"] if value["method"] == "ras")
        old_delta = original_pair["absolute_norm_difference_diagnostic_only"]
        norms = [audit.finite((row.get("transient") or {}).get("solution_norm")) for row in report["runs"]]
        delta = abs(norms[0] - norms[1]) if all(value is not None for value in norms) else None
        comparisons = []
        for row in report["runs"]:
            previous = next(value for value in baseline["runs"] if value.get("method") == "ras" and value.get("case") == "y30-ts-" + row["storage"])
            comparisons.append({"storage": row["storage"], "controlled_layout": previous["mesh"]["fine_layout"], "tight_layout": row.get("mesh", {}).get("fine_layout"),
                                "controlled_asm": previous["solver_observations"]["actual_observed"]["asm"], "tight_asm": row.get("solver_observations", {}).get("actual_observed", {}).get("asm"),
                                "controlled_outlets": step_outlets(Path(previous["path"]) / "solve.log")})
            launch = audit.read(Path(row["path"]) / "launch-evidence.json")
            common.require(launch.get("actual_ranks") == 4 and len(launch.get("hosts", [])) == 1 and launch.get("passed") is True and all(rank["transport_environment"]["values"]["UCX_TLS"] == "tcp,sm,self" for rank in launch["rank_records"]), "Actual diagnostic rank/transport evidence differs")
        report.update(controlled_gate=prep["controlled_gate"], controlled_norm_difference=old_delta, tight_norms=norms,
                      tight_norm_difference_diagnostic_only=delta, difference_reduction_factor_diagnostic_only=old_delta / delta if delta and delta > 0 else None,
                      layout_and_original_outlet_records=comparisons, source=state, binary=built["executable"],
                      references_unchanged=common.unchanged(prep["original_references"] + [prep["manifest"], prep["controller"]]),
                      limitations=["Tolerance-only diagnostic, original controlled data are not replaced.", "End norm or rounded outlet agreement does not prove complete physical-field equality or unique causal attribution."])
        common.require(entry.git_state(root) == state, "App source changed")
        report["passed"] = all(row["passed"] for row in report["runs"]) and report["references_unchanged"] and all(row["returncode"] == 0 and row["error"] is None for row in report["commands"])
    except (OSError, ValueError, KeyError, TypeError, StopIteration, entry.Invalid) as error:
        report["error"] = type(error).__name__ + ": " + str(error)
    common.save(out / "diagnostic.json", report)
    print(json.dumps({"result": str(out / "diagnostic.json"), "passed": report["passed"]}), flush=True)
    return 0 if report["passed"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__); sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare"); p.add_argument("--preparation", type=Path, required=True); p.add_argument("--controlled-gate", type=Path, required=True); p.add_argument("--output", type=Path, required=True)
    p = sub.add_parser("run"); p.add_argument("--preparation", type=Path, required=True); p.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(); return prepare(args) if args.command == "prepare" else execute(args)


if __name__ == "__main__":
    raise SystemExit(main())
