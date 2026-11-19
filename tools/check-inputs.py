#!/usr/bin/env python3
"""Check package-local geometry, boundary files and production links."""
import argparse
import csv
import re
import hashlib
import json
import os
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
args = parser.parse_args()
root = args.root.resolve()

def inside(path):
    target = path.resolve()
    if os.path.commonpath([str(root), str(target)]) != str(root):
        raise ValueError("Input resolves outside the project: " + str(path))
    if not target.is_file():
        raise ValueError("Missing input: " + str(path))
    return target

def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1048576), b""):
            value.update(block)
    return value.hexdigest()

catalog = json.loads((root / "geometry/catalog.json").read_text())
for record in catalog["files"]:
    path = inside(root / record["file"])
    if path.stat().st_size != record["bytes"] or digest(path) != record["sha256"]:
        raise ValueError("Geometry checksum mismatch: " + record["file"])
cases = json.loads((root / "cases/inputs.json").read_text())["cases"]
for name, case in cases.items():
    for field, relative in case["files"].items():
        inside(root / relative)
manifests = list((root / "cases/boundary").glob("*/boundary.json"))
manifests += list((root / "recipes").glob("work*/boundary.json"))
for path in manifests:
    data = json.loads(path.read_text())
    references = [inlet["scale_file"] for inlet in data.get("inlets", []) if "scale_file" in inlet]
    if "inlet_scale_file" in data:
        references.append(data["inlet_scale_file"])
    if "parameters" in data.get("outlet", {}):
        references.append(data["outlet"]["parameters"])
    for reference in references:
        if Path(reference).is_absolute():
            raise ValueError("Boundary data path must be relative: " + str(path))
        inside(path.parent / reference)
links = 0
jobs = 0
for start in (root / "recipes", root / "cases", root / "geometry"):
    for directory, folders, files in os.walk(str(start), followlinks=False):
        folders[:] = [name for name in folders if name not in ("logs", "vtk", "__pycache__")]
        for name in folders + files:
            path = Path(directory) / name
            if path.is_symlink():
                if os.path.isabs(os.readlink(str(path))):
                    raise ValueError("Absolute input link: " + str(path))
                inside(path)
                links += 1
        for name in files:
            path = Path(directory) / name
            if path.suffix not in (".sh", ".job"):
                continue
            text = path.read_text()
            if start.name == "recipes" and "baseline/" in text:
                raise ValueError("Production recipe still requires baseline inputs: " + str(path))
            if path.name == "run.job" and path.parent.parent.name in ("work5", "work6", "work5-FVM"):
                if any(line.startswith("#SBATCH -D") for line in text.splitlines()):
                    raise ValueError("Fixed Slurm working directory: " + str(path))
                jobs += 1
if jobs != 32:
    raise ValueError("Expected 32 category Slurm launchers, got " + str(jobs))
table=root/"recipes/work5/11_overlap_locate/recipes.tsv"
with table.open() as handle:
    names=[row["name"] for row in csv.DictReader(handle,delimiter="\t")]
script=(table.parent/"run.sh").read_text()
stems=re.search(r'^STEMS="([^"]+)"',script,re.M).group(1).split("|")
if len(names)!=18 or names!=stems:
    raise ValueError("Overlap/locate parameter table is incomplete or reordered")
presets=json.loads((root/"recipes/centerline-presets.json").read_text())
preset_count=0
expected_pairs=set()
for suite in presets["suites"]:
    folder=root/suite["directory"]
    script=(folder/"run.sh").read_text()
    arms=re.findall(r"^ *([a-zA-Z0-9_][\w.-]*(?:\|[\w.-]+)*)\)",script,re.M)
    names={name for arm in arms for name in arm.split("|")}
    if names!=set(suite["names"]):
        raise ValueError("Incomplete centerline preset names: "+str(folder))
    for job in suite["jobs"]:
        text=(folder/job).read_text()
        if any(line.startswith("#SBATCH -D") for line in text.splitlines()):
            raise ValueError("Fixed Slurm working directory: "+str(folder/job))
    preset_count+=len(names)
    expected_pairs.update((suite["directory"],name) for name in names)
with (root/"recipes/centerline-presets.tsv").open() as handle:
    recorded_pairs=[(r["directory"],r["name"]) for r in csv.DictReader(handle,delimiter="\t")]
if preset_count!=18 or len(recorded_pairs)!=18 or set(recorded_pairs)!=expected_pairs:
    raise ValueError("Incomplete centerline parameter table")
for name in ("exo_tet4_petsc.py","scale_exo_coords.py","exodus_netcdf.py"):
    inside(root/"tools"/name)
for name in ("paired-3d.job","bifurcation.job","run.sh","summarize.py"):
    inside(root/"recipes/work7/hand-study"/name)
print("PASS 18 centerline preset names, their parameter table, study entries and mesh tools")
print("PASS {} geometry checksums, {} cases, {} boundary manifests, {} relative input links and {} relocatable category launchers".format(
    len(catalog["files"]), len(cases), len(manifests), links, jobs))
