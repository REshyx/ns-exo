#!/usr/bin/env python3
"""Capture the actual mpiexec arguments from the old and migrated recipe scripts."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

PROJECT = Path(__file__).resolve().parents[1]
BASELINE = PROJECT / "baseline" / "fem-recipes"
RETIREMENT = PROJECT / "baseline" / "retired-options"
SERIES = ("work5", "work6")
OVERRIDES = ["-dt", "0.0123", "-ksp_max_it", "37", "-mesh_coarsen_ratio", "0.2",
             "-vel_petscspace_degree", "3", "-pc_type", "jacobi"]
DEFAULT = re.compile(r'RECIPE="\$\{1:-(.*?)\}"')
CASE_ARM = re.compile(r"^ *([a-zA-Z0-9_][\w.-]*(?:\|[\w.-]+)*)\)", re.M)
MPI_CAPTURE = '''mpiexec() { if [[ "$3" != hostname ]]; then printf '%s\\0' "$@" > "$NS_EXO_CAPTURE"; fi; }'''


def run(folder, entry, args, argv_file):
    if argv_file.exists():
        argv_file.unlink()
    env = dict(os.environ)
    env.update({
        "BASH_ENV": str(argv_file.parent / "capture.bash"),
        "NS_EXO_CAPTURE": str(argv_file),
        "SLURM_JOB_ID": "argv-audit",
        "SLURM_JOB_NODELIST": "argv-audit",
        "SLURM_NNODES": "1",
        "SLURM_NTASKS": "24",
        "SLURM_JOB_PARTITION": "argv-audit",
    })
    result = subprocess.run(["bash", entry] + args, cwd=str(folder), env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode or not argv_file.exists():
        raise RuntimeError("{} {} {}\n{}".format(folder, entry, args, result.stdout.decode(errors="replace")))
    return argv_file.read_bytes().decode().split("\0")[:-1]


def normalize(argv, suite, folder):
    if argv[0] != "-n" or len(argv) < 4:
        raise ValueError("Unexpected mpiexec argv: {}".format(argv))
    if folder.parent.name not in SERIES:
        raise ValueError("Unexpected recipe tree: {}".format(folder))
    values = []
    for arg in argv[3:]:
        if arg.startswith(str(folder) + "/"):
            arg = "$CASE" + arg[len(str(folder)):]
        elif arg.startswith(":" + str(folder) + "/"):
            arg = ":$CASE" + arg[len(str(folder)) + 1:]
        elif arg.startswith(str(suite) + "/"):
            arg = "$SERIES" + arg[len(str(suite)):]
        arg = re.sub(r"_np\d+_jargv-audit_\d{8}-\d{6}", "_np{}_jRUN".format(argv[1]), arg)
        values.append(arg)
    return {"ranks": int(argv[1]), "options": values}


def capture(source, temporary, extra_overrides=()):
    records = {}
    for series in SERIES:
        old_suite = source / series
        suite = temporary / "recipes" / series
        suite.mkdir(parents=True)
        shutil.copy2(str(old_suite / "common.sh"), str(suite))
        if (old_suite / "ns_exo").exists():
            (suite / "ns_exo").symlink_to("/bin/true")
        for folder in sorted(old_suite.glob("[01][0-9]_*")):
            # Experimental suites have their own complete argument audit.
            if int(folder.name[:2]) > 10:
                continue
            if not (folder / "run.sh").exists():
                continue
            copy = suite / folder.name
            copy.mkdir()
            for name in ("run.sh", "run.job"):
                shutil.copy2(str(folder / name), str(copy / name))
            script = (copy / "run.sh").read_text()
            default = DEFAULT.search(script).group(1)
            names = {default}
            for arm in CASE_ARM.findall(script):
                names.update(arm.split("|"))
            prefix = "{}/{}/".format(series, copy.name)
            argv_file = temporary / "args"
            for mode, entry in (("default", "run.sh"), ("slurm-default", "run.job")):
                records[prefix + mode] = normalize(run(copy, entry, [], argv_file), suite, copy)
            for name in sorted(names):
                for suffix, options in (("", []), ("+overrides", OVERRIDES + list(extra_overrides))):
                    records[prefix + name + suffix] = normalize(
                        run(copy, "run.sh", [name, "24"] + options, argv_file), suite, copy)
    return records


def effective_options(tokens):
    current = {}
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if not re.match(r"^-[A-Za-z]", token):
            raise ValueError("Unexpected PETSc option token: {}".format(token))
        if i + 1 < len(tokens) and not re.match(r"^-[A-Za-z]", tokens[i + 1]):
            current[token] = tokens[i + 1]
            i += 2
        else:
            current[token] = "true"
            i += 1
    return current


def compare():
    reference = json.loads((BASELINE / "argv-reference.json").read_text())
    migrated = json.loads((BASELINE / "argv-migrated.json").read_text())
    if set(reference) != set(migrated):
        raise ValueError("The script trees contain different recipe entries")
    rows = ["entry\tranks\tpc\tksp\tdt\tsteps\tKSP_iterations\tdegree_u\tcoarse_levels\tratio\tstatus"]
    for name in sorted(reference):
        old, new = reference[name], migrated[name]
        extra = ["-mesh_coarsen_work6"] if name.startswith("work6/") else []
        expected = extra + old["options"]
        if old["ranks"] != new["ranks"] or new["options"] != expected:
            raise ValueError("{} differs from its legacy argv\nold: {}\nnew: {}".format(name, expected, new["options"]))
        options = effective_options(new["options"])
        if options.get("-bench_phase", "off") != "off" or "-centerline" in options:
            raise ValueError("Unexpected benchmark or centerline path in {}".format(name))
        columns = ("-pc_type", "-ksp_type", "-dt", "-ts_max_steps", "-ksp_max_it",
                   "-vel_petscspace_degree", "-parmmg_coarsen_levels", "-mesh_coarsen_ratio")
        rows.append("\t".join([name, str(new["ranks"])] + [options.get(c, "") for c in columns] + ["match"]))
    (BASELINE / "argv-comparison.tsv").write_text("\n".join(rows) + "\n")
    print("Matched {} launch traces and option order".format(len(reference)))


def translated_recipe(series, tokens):
    """Translate the old recipe defaults and output alias without moving the user flags."""
    paired = []
    for token in tokens:
        if re.match(r"^-[A-Za-z]", token):
            paired.append([token])
        else:
            paired[-1].append(token)

    legacy_defaults = {"-inlet_scale": ["1.0"]}
    for number in range(1, 5):
        legacy_defaults["-inlet{}_scale_file".format(number)] = ["$SERIES/inlet_{}.dat".format(number)]
    if series == "work5":
        legacy_defaults["-outlet_pressure_type"] = ["traction"]
    else:
        legacy_defaults.update({"-outlet_bc": ["rcrl"], "-outlet_wk_pv": ["0"]})
        for column in ("rp", "rd", "c", "l"):
            legacy_defaults["-outlet_wk_{}_file".format(column)] = ["$SERIES/wk_{}.dat".format(column)]

    translated = []
    inserted = False
    for key, *values in paired:
        if key in legacy_defaults:
            if legacy_defaults.pop(key) != values:
                raise ValueError("Unexpected legacy boundary default: {} {}".format(key, values))
        elif key == "-mesh_coarsen_work6":
            translated.extend(["-mesh_coarsen_profile", "work6"])
        elif key == "-options_view" and values and values[0].startswith(":"):
            translated.extend(["-options_view_file", values[0][1:]])
        else:
            translated.extend([key] + values)
            if key == "-mesh" and not inserted:
                translated.extend(["-bc_config", "$SERIES/boundary.json"])
                if series == "work6":
                    translated.extend(["-bc_field_sampling", "idw2"])
                inserted = True
    if legacy_defaults or not inserted:
        raise ValueError("Incomplete boundary defaults in historical recipe")
    return translated


def compare_retirement(current, override_path):
    before = json.loads((BASELINE / "argv-migrated.json").read_text())
    if before.keys() != current.keys():
        raise ValueError("Named, default, or Slurm recipe entries changed")
    rows = ["entry\tranks\tpc\tdt\tKSP_iterations\tdegree_u\tratio\tstatus"]
    for name, previous in sorted(before.items()):
        new_args = current[name]
        suite = name.split("/", 1)[0]
        expected = translated_recipe(suite, previous["options"])
        if name.endswith("+overrides"):
            # The capture exercises the replacements together with the original duplicate flags.
            # Only the added flags occupy a new span, immediately after the original user options.
            user = next(i for i in range(len(expected)) if expected[i:i + len(OVERRIDES)] == OVERRIDES)
            expected[user + len(OVERRIDES):user + len(OVERRIDES)] = override_path
        if previous["ranks"] != new_args["ranks"] or new_args["options"] != expected:
            raise ValueError("{} reordered options\nexpected: {}\nactual: {}".format(name, expected, new_args["options"]))
        resolved = effective_options(new_args["options"])
        if name.endswith("+overrides"):
            if resolved["-bc_config"] != "/audit/boundary-override.json" or resolved["-inlet_scale"] != "0.75":
                raise ValueError("Caller boundary overrides did not win")
            if resolved["-bc_field_sampling"] != "node":
                raise ValueError("Caller field sampling override did not win")
            if suite == "work6" and resolved["-mesh_coarsen_profile"] != "standard":
                raise ValueError("Caller coarsening profile did not win")
            if "p2p1" in name and suite == "work6":
                if (resolved["-vel_petscspace_degree"], resolved["-pres_petscspace_degree"], resolved["-stabilization"]) != ("2", "1", "false"):
                    raise ValueError("The P2–P1 overlay lost priority")
            if "r100" in name and suite == "work6" and resolved["-mesh_coarsen_ratio"] != "0.01":
                raise ValueError("The R100 overlay lost priority")
        columns = ("-pc_type", "-dt", "-ksp_max_it", "-vel_petscspace_degree", "-mesh_coarsen_ratio")
        rows.append("\t".join([name, str(new_args["ranks"])] + [resolved.get(key, "") for key in columns] + ["match"]))
    (RETIREMENT / "argv-comparison.tsv").write_text("\n".join(rows) + "\n")
    print("Matched {} live launch traces after translating the retired defaults, including user and final recipe overrides".format(len(before)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", choices=("reference", "migrated", "compare", "retired"))
    args = parser.parse_args()
    if args.source == "compare":
        compare()
        return
    trees = {
        "reference": BASELINE / "reference",
        "migrated": RETIREMENT / "recipes-before",
        "retired": PROJECT / "recipes",
    }
    tree = trees[args.source]
    replacements = ["-bc_config", "/audit/boundary-override.json", "-inlet_scale", "0.75",
                    "-mesh_coarsen_profile", "standard", "-bc_field_sampling", "node"] if args.source == "retired" else []
    with tempfile.TemporaryDirectory(prefix="recipe-argv-", dir=str(PROJECT / "runs")) as name:
        tmp = Path(name)
        (tmp / "ns_fem").symlink_to("/bin/true")
        (tmp / "capture.bash").write_text(MPI_CAPTURE + "\n")
        (tmp / "dawn-env.sh").symlink_to(PROJECT / "dawn-env.sh")
        records = capture(tree, tmp, replacements)
    if args.source == "retired":
        compare_retirement(records, replacements)
    destination = RETIREMENT if args.source == "retired" else BASELINE
    (destination / ("argv-" + args.source + ".json")).write_text(json.dumps(records, indent=2, sort_keys=True) + "\n")
    count = sum(1 for key in records if key.rsplit("/", 1)[1] not in ("default", "slurm-default") and not key.endswith("+overrides"))
    print("{}: {} named recipe entries, {} launch traces".format(args.source, count, len(records)))


if __name__ == "__main__":
    main()
