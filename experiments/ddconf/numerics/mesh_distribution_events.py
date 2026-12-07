#!/usr/bin/env python3
"""Recover inclusive PETSc load and distribution event times for audited mesh-only runs."""
import argparse
from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re

from large_scaling_summary import load_json, require
from mesh_capacity_stages import summarize as construction_stages


EVENTS = ("DMLoad", "DMPlexDistribute", "Mesh Partition", "Mesh Migration")


class OriginalIndex:
    def __init__(self, index):
        self.directory = index.parent
        rows = json.loads(index.read_bytes())["files"]
        self.rows = {row.get("remote_path") or row["path"]: row for row in rows}
        require(len(self.rows) == len(rows), "Duplicate original path")

    def file(self, path):
        row = self.rows[path]
        local = Path(row["archive_path"]) if "archive_path" in row else self.directory/"raw"/row["relative_path"]
        data = local.read_bytes()
        require(len(data) == row["bytes"] and hashlib.sha256(data).hexdigest() == row["sha256"],
                "Archived file content differs: " + path)
        return local, {k: row[k] for k in ("bytes", "sha256")} | {"path": path}


def events(text, directory, ranks):
    require(re.search(re.escape(directory + "/solver") + r" on a .* named \S+ with " + str(ranks) + r" processes,",
                      text) is not None, "PETSc profiler executable or size differs")
    require("Max - maximum over all processes" in text and
            "--- Event Stage 0: Main Stage" in text, "Unknown PETSc time convention")
    require(not re.search(r"^--- Event Stage [1-9]", text, flags=re.M), "Expected one PETSc stage")
    timing = {}
    for event in EVENTS:
        lines = re.findall("^" + re.escape(event) + r"[ \t]+([0-9]+)[ \t]+(\S+)[ \t]+(\S+)[ \t]+(\S+)[ \t]+",
                           text, flags=re.M)
        require(len(lines) == 1, "Missing or repeated profiler event: " + event)
        count, count_ratio, seconds, time_ratio = lines[0]
        seconds, time_ratio = float(seconds), float(time_ratio)
        require(int(count) > 0 and float(count_ratio) == 1 and seconds > 0 and math.isfinite(seconds)
                and time_ratio >= 1 and math.isfinite(time_ratio), "Inconsistent event statistics")
        timing[event] = dict(calls_per_rank=int(count), max_rank_seconds=seconds, max_to_min_rank_time=time_ratio)
    require(all(timing[k]["calls_per_rank"] == 1 for k in EVENTS[:2]), "Expected one fine load and distribution")
    return timing


def profile(final_name, index_path):
    files = OriginalIndex(index_path)
    final_path, final_ref = files.file(final_name)
    final, _ = load_json(final_path)
    exec_path, _ = files.file(final["execution"]["path"])
    prep_path, _ = files.file(final["preparation"]["path"])
    execution, _ = load_json(exec_path, final["execution"])
    original = execution["public_run"]
    directory = original["directory"]
    run_path, _ = files.file(original["proofs"]["run.json"]["path"])
    run, _ = load_json(run_path, original["proofs"]["run.json"])
    log_path, _ = files.file(original["proofs"]["solve.log"]["path"])
    measured = construction_stages(final_path, exec_path, prep_path, log_path)
    require(run["source"]["clean"] and run["source"]["commit"] == measured["source_commit"]
            and run["executable"]["sha256"] == measured["binary_sha256"], "Numerical program differs")
    require((run["method"], run["phase"], run["status"]) == ("ras", "mesh", "passed")
            and run["request"]["ranks"] == measured["ranks"]
            and measured["fine_tetrahedra"] == 37563960 and measured["free_dofs"] == 23151328,
            "Expected the accepted 37M RAS mesh-only run")
    log_argv = run["argv"]
    require(log_argv.count("-log_view") == 1, "Missing unique PETSc logging target")
    view = log_argv[log_argv.index("-log_view")+1]
    log_target = str(PurePosixPath(directory)/"petsc.log")
    require(view == ":" + log_target, "Unexpected PETSc log target")
    profiler_path, profiler_ref = files.file(log_target)
    stats = events(profiler_path.read_text(encoding="utf-8"), directory, measured["ranks"])
    fine, = [row for row in measured["stages"] if row["stage"] == "fine_load_build_partition_combined"]
    inputs = {v["path"]: [v["bytes"], v["sha256"]] for v in run["inputs"]}
    require(run["mesh_inputs"]["mesh_format"] == "petsc_hdf5", "Unexpected input format")
    return dict(job=measured["job"], ranks=measured["ranks"], hosts=measured["hosts"],
                source_commit=measured["source_commit"], binary_sha256=measured["binary_sha256"],
                actual_libpetsc_sha256=run["dependencies"]["actual_libpetsc"]["sha256"],
                cache=inputs[run["mesh_inputs"]["mesh"]], exodus=inputs[run["mesh_inputs"]["bc_source_mesh"]],
                fine_setup_window_seconds=fine["max_rank_seconds"], ready_seconds=measured["ready_seconds"],
                events=stats, final=final_ref, public_run=original["proofs"]["run.json"], petsc_log=profiler_ref)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", nargs=2, action="append", required=True, metavar=("ORIGINAL_FINAL", "ARCHIVE_INDEX"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    runs = [profile(remote, Path(index)) for remote, index in args.run]
    require(len({x["job"] for x in runs}) == len(runs), "Repeated job")
    for field in ("cache", "exodus", "actual_libpetsc_sha256"):
        require(all(runs[0][field] == row[field] for row in runs), "Mismatched physical or library input")
    groups = defaultdict(list)
    for row in runs:
        groups[row["source_commit"]].append(row)
    for rows in groups.values():
        require({r["ranks"] for r in rows} == {128, 256} and len({r["binary_sha256"] for r in rows}) == 1,
                "Each numerical build must cover P128 and P256")
    output = dict(kind="ns_exo_petsc_mesh_distribution_events", scope="Native mesh-only runs. PETSc Main Stage inclusive "
                  "event time is the maximum over ranks. Partition and migration include all event calls. "
                  "Overlapping events and rank maxima are not additive or exclusive I/O measurements.", runs=runs)
    with args.output.open("x", encoding="utf-8", newline="\n") as out:
        json.dump(output, out, indent=2, allow_nan=False)
        out.write("\n")

