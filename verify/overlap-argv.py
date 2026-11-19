#!/usr/bin/env python3
"""Compare every Work5 overlap/locate launch with the original ordered recipe."""
import argparse
import importlib.util
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile

sys.dont_write_bytecode = True
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--project", type=Path, default=Path(__file__).resolve().parents[1])
parser.add_argument("--candidate", type=Path)
args = parser.parse_args()
project = args.project.resolve()
archive = project / "baseline/overlap-locate-20261119"
candidate = (args.candidate or project / "recipes/work5/11_overlap_locate").resolve()
spec = importlib.util.spec_from_file_location("recipe_trace", project / "verify/recipe-argv.py")
trace = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trace)
trace.SERIES = ("work5",)
legacy = archive / "reference/work5/11_overlap_locate"
stems = re.search(r'^STEMS="([^"]+)"', (legacy / "run.sh").read_text(), re.M).group(1).split("|")
assert len(stems) == len(set(stems)) == 18
overrides = [
    "-dt", "0.0123", "-ksp_max_it", "7", "-snes_max_it", "2", "-ts_max_steps", "5",
    "-mesh_coarsen_ratio", "0.2", "-mesh_coarsen_hsiz", "4.5", "-pc_type", "jacobi",
    "-mesh_fine_overlap", "2", "-mesh_coarse_overlap", "0", "-mesh_coarse_skip_bc", "false",
    "-mesh_coarsen_serial_first", "false", "-mesh_coarse_repart", "parmetis",
    "-dm_plex_metric_nobalancing", "false", "-dm_plex_metric_num_iterations", "2",
    "-bc_config", "/audit/boundary-override.json", "-inlet_scale", "0.75",
]
entries = []
for stem in stems:
    for suffix in ("", "_probe", "_s60", "_dt01"):
        name = stem + suffix
        for extra in ([], overrides):
            entries.append((name + ("+overrides" if extra else ""), "run.sh", [name, "24"] + extra))
entries += [
    ("direct-default", "run.sh", []),
    ("slurm-default", "run.job", []),
    ("slurm-leading-separator", "run.job", ["--"]),
    ("slurm-named-separator+overrides", "run.job", ["--", "pmat_nobc_f1c1_dt01"] + overrides),
]
records = {}
for version, source in (("reference", legacy), ("candidate", candidate)):
    with tempfile.TemporaryDirectory(prefix="overlap-argv-", dir=str(project / "runs")) as name:
        temporary = Path(name)
        suite = temporary / "recipes/work5"
        folder = suite / "11_overlap_locate"
        folder.mkdir(parents=True)
        for item in ("run.sh", "run.job"):
            shutil.copy2(str(source / item), str(folder / item))
        shutil.copy2(str(source.parent / "common.sh"), str(suite / "common.sh"))
        (suite / "ns_exo_overlap_test").symlink_to("/bin/true")
        (temporary / "ns_fem").symlink_to("/bin/true")
        (temporary / "dawn-env.sh").symlink_to(project / "dawn-env.sh")
        (temporary / "baseline").symlink_to(project / "baseline")
        (temporary / "capture.bash").write_text(trace.MPI_CAPTURE + "\n")
        records[version] = {}
        for entry, command, flags in entries:
            raw = trace.run(folder, command, flags, temporary / "args")
            if version == "candidate" and raw[2] != str(temporary / "ns_fem"):
                raise ValueError("Candidate did not select ns_fem")
            records[version][entry] = trace.normalize(raw, suite, folder)
rows = ["entry\tranks\tpc\tfine_overlap\tcoarse_overlap\tdt\tsteps\tKSP_iterations\tstatus"]
for entry, before in records["reference"].items():
    after = records["candidate"][entry]
    expected = trace.translated_recipe("work5", before["options"])
    if before["ranks"] != after["ranks"] or expected != after["options"]:
        raise ValueError("{} reordered parameters\nexpected {}\nactual {}".format(entry, expected, after))
    effective = trace.effective_options(after["options"])
    if "-bench_phase" in effective or "-centerline" in effective:
        raise ValueError("Expected the ordinary mesh/PCMG path")
    if entry.endswith("+overrides"):
        for key, value in zip(overrides[::2], overrides[1::2]):
            if effective.get(key) != value:
                raise ValueError("Caller override lost priority: " + entry + " " + key)
    columns = ("-pc_type", "-mesh_fine_overlap", "-mesh_coarse_overlap", "-dt", "-ts_max_steps", "-ksp_max_it")
    rows.append("\t".join([entry, str(after["ranks"])] + [effective.get(key, "") for key in columns] + ["match"]))
assert len(rows) == 149
for version in records:
    (archive / ("argv-" + version + ".json")).write_text(json.dumps(records[version], indent=2, sort_keys=True) + "\n")
(archive / "argv-comparison.tsv").write_text("\n".join(rows) + "\n")
header = ["name", "distribute_overlap", "fine_overlap", "coarse_overlap", "serial_first", "coarse_repart", "repart_both", "metric_iterations", "nobalancing", "coarse_skip_bc", "mesh_coarse", "coarsen_levels", "ratio", "hsiz"]
table = ["\t".join(header)]
keys = ("-dm_distribute_overlap", "-mesh_fine_overlap", "-mesh_coarse_overlap", "-mesh_coarsen_serial_first", "-mesh_coarse_repart", "-mesh_repart_both",
        "-dm_plex_metric_num_iterations", "-dm_plex_metric_nobalancing", "-mesh_coarse_skip_bc",
        "-mesh_coarse", "-parmmg_coarsen_levels", "-mesh_coarsen_ratio", "-mesh_coarsen_hsiz")
defaults = ("1", "1", "1", "false", "default", "false", "1", "true", "false", "", "", "", "")
for stem in stems:
    effective = trace.effective_options(records["candidate"][stem]["options"])
    table.append("\t".join([stem] + [effective.get(key, default) for key, default in zip(keys, defaults)]))
(candidate / "recipes.tsv").write_text("\n".join(table) + "\n")
print("PASS 18 groups, 72 named mode variants and 148 ordered launch comparisons, including caller priority and Slurm '--' forwarding")
