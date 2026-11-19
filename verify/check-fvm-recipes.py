#!/usr/bin/env python3
"""Compare representative native FVM recipes on their frozen inputs."""
import math
from pathlib import Path
import re
import sys

run = Path(sys.argv[1])
category, recipe, requested = (run / "recipe.tsv").read_text().split()
metrics = []
for version in ("reference", "candidate"):
    directory = run / version
    files = list((directory / "recipes/work5-FVM" / category / "logs").glob("*.log"))
    if len(files) != 1:
        raise ValueError(f"Expected one {version} log, got {files}")
    log = files[0].read_text(errors="replace")
    pcs = re.findall(r"^([ \t]*)PC Object:[^\n]*\n\1  type: (\S+)", log, re.M)
    types = [pc for _, pc in pcs]
    if not types or types[0] != requested or "\nBENCH " in log:
        raise ValueError(f"{version} expected native PC {requested}, observed {types[:10]}")
    residuals = [(int(i), float(value)) for i, value in re.findall(r"^ +(\d+) KSP .* true resid norm (\S+)", log, re.M)]
    snes = re.findall(r"^ +\d+ SNES Function norm ([^\n]+)", log, re.M)
    data = {
        "pcs": types,
        "residuals": residuals,
        "snes": snes,
        "linear": re.findall(r"Linear solve (?:converged|did not converge) due to (\w+) iterations (\d+)", log),
        "nonlinear": re.findall(r"Nonlinear solve (?:converged|did not converge) due to (\w+) iterations (\d+)", log),
        "levels": re.findall(r"^  level (\d+): (\d+) cells", log, re.M),
        "metric": re.findall(r"^ +metric bounds (.*)$", log, re.M),
        "interpolator": re.findall(r"FVM interpolator: fine cells (\d+) missing (\d+) totDim (\d+)", log),
        "inlets": re.findall(r"FVM inlet sample: (.*)$", log, re.M),
        "steps": re.findall(r"^(\d+) TS dt \S+ time (\S+)", log, re.M),
        "exit": int((directory / "exit.txt").read_text()),
    }
    if len(residuals) < 2 or not snes or not data["linear"]:
        raise ValueError(f"{version} missing measured solver trace, exit={data['exit']}")
    if data["exit"] != 0:
        if version == "candidate" or "munmap_chunk(): invalid pointer" not in log:
            raise ValueError(f"{version} exit={data['exit']}")
    if version == "candidate":
        opts = files[0].with_suffix(".opts")
        if not opts.exists() or not re.search(r"^-pc_type " + requested + r"(?:\s|$)", opts.read_text(), re.M):
            raise ValueError("Candidate option table is missing")
    metrics.append(data)
reference, candidate = metrics
for key in ("pcs", "linear", "nonlinear", "levels", "metric", "interpolator", "inlets", "steps"):
    if reference[key] != candidate[key]:
        raise ValueError(f"{key} differs: {reference[key]} -> {candidate[key]}")
if len(reference["residuals"]) != len(candidate["residuals"]):
    raise ValueError("KSP monitor lengths differ")
for before, after in zip(reference["residuals"], candidate["residuals"]):
    if before[0] != after[0] or not math.isclose(before[1], after[1], rel_tol=5e-5, abs_tol=1e-10):
        raise ValueError(f"Explicit KSP residual differs: {before} -> {after}")
if len(reference["snes"]) != len(candidate["snes"]):
    raise ValueError("SNES monitor lengths differ")
for before, after in zip(reference["snes"], candidate["snes"]):
    if before.startswith("<") or after.startswith("<"):
        if before != after:
            raise ValueError("Short SNES residual bounds differ")
    elif not math.isclose(float(before), float(after), rel_tol=5e-6, abs_tol=1e-10):
        raise ValueError(f"SNES norm differs: {before} -> {after}")
print(f"PASS {category} {recipe}: native PC={requested}, SNES={candidate['snes'][0]}, linear={candidate['linear'][0]}, exits={reference['exit']}/{candidate['exit']}")
