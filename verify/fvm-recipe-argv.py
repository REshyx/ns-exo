#!/usr/bin/env python3
"""Check the original FVM names and ordered PETSc argument vectors."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

sys.dont_write_bytecode = True
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--project", type=Path, default=Path(__file__).resolve().parents[1])
parser.add_argument("--candidate", type=Path)
args = parser.parse_args()
project = args.project.resolve()
baseline = project / "baseline/fvm-recipes"
candidate = (args.candidate or project / "recipes/work5-FVM").resolve()
spec = importlib.util.spec_from_file_location("recipe_trace", project / "verify/recipe-argv.py")
trace = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trace)
trace.SERIES = ("work5-FVM",)
trace.OVERRIDES = [
    "-dt", "0.0123", "-ksp_max_it", "37", "-pc_type", "jacobi",
    "-mesh_coarsen_ratio", "0.2", "-snes_max_it", "5",
    "-inlet_scale", "0.75", "-bc_config", "/audit/boundary-override.json",
]
records = {}
for version, source in (("reference", baseline / "reference"), ("candidate", candidate.parent)):
    with tempfile.TemporaryDirectory(prefix="fvm-argv-", dir=project / "runs") as directory:
        temporary = Path(directory)
        (temporary / "ns_fvm").symlink_to("/bin/true")
        (temporary / "dawn-env.sh").symlink_to(project / "dawn-env.sh")
        (temporary / "baseline").symlink_to(project / "baseline")
        (temporary / "capture.bash").write_text(trace.MPI_CAPTURE + "\n")
        records[version] = trace.capture(source, temporary)
if records["reference"].keys() != records["candidate"].keys():
    raise ValueError("FVM recipe names or default launchers changed")
rows = ["entry\tranks\tpc\tdt\tKSP_iterations\tSNES_iterations\tcoarse_levels\tstatus"]
for entry, previous in sorted(records["reference"].items()):
    current = records["candidate"][entry]
    expected = trace.translated_recipe("work5", previous["options"])
    if current["ranks"] != previous["ranks"] or current["options"] != expected:
        raise ValueError(f"{entry} reordered options\nexpected {expected}\nactual {current}")
    options = trace.effective_options(current["options"])
    if "-bench_phase" in options or "-centerline" in options:
        raise ValueError("Expected the native FVM PC path")
    if entry.endswith("+overrides"):
        if options["-bc_config"] != "/audit/boundary-override.json" or options["-inlet_scale"] != "0.75":
            raise ValueError("Caller boundary overrides lost priority")
    columns = ("-pc_type", "-dt", "-ksp_max_it", "-snes_max_it", "-parmmg_coarsen_levels")
    rows.append("\t".join([entry, str(current["ranks"])] + [options.get(key, "") for key in columns] + ["match"]))
names = [name for name in records["reference"] if name.rsplit("/", 1)[1] not in ("default", "slurm-default") and not name.endswith("+overrides")]
if len(names) != 50 or len(rows) - 1 != 120:
    raise ValueError(f"Expected 50 names and 120 traces, got {len(names)}, {len(rows)-1}")
(baseline / "argv-reference.json").write_text(json.dumps(records["reference"], indent=2, sort_keys=True) + "\n")
(baseline / "argv-candidate.json").write_text(json.dumps(records["candidate"], indent=2, sort_keys=True) + "\n")
(baseline / "argv-comparison.tsv").write_text("\n".join(rows) + "\n")
print("PASS 50 named FVM recipes and 120 ordered launch traces, including defaults and caller overrides")
