#!/usr/bin/env python3
"""Assert every controlled_* profile is an explicit, minimal derivation of controlled.

The protocol names are identity cards: `controlled` must keep meaning what it
means today, and a variant may only differ from it in a declared slot.  Without
this check a copied profile silently drifts once the baseline changes, and the
drift is invisible in the evidence because only the name travels with the run.
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "experiments/ddconf/manifest.json"

# How each controlled_* profile is allowed to differ from profiles.controlled.argv.
DERIVATIONS = {
    "controlled_scotch": {"replace": ("-petscpartitioner_type", "parmetis", "ptscotch")},
    "controlled_rc_graph": {"append": ["-wk_rc_preallocate_graph", "true"], "policy": "rc_graph_preallocation_on"},
    "controlled_rc_graph_off": {"append": ["-wk_rc_preallocate_graph", "false"], "policy": "rc_graph_preallocation_off"},
}

manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
profiles = manifest["profiles"]
assert "controlled" in profiles, "the controlled profile is missing"
base = profiles["controlled"]["argv"]


def value_index(argv, option):
    assert option in argv, f"{option} is missing from the baseline profile"
    index = argv.index(option) + 1
    assert index < len(argv), f"{option} has no value in the baseline profile"
    return index


for name, profile in profiles.items():
    if name == "controlled" or not name.startswith("controlled"):
        continue
    assert name in DERIVATIONS, f"undeclared profile {name}: register it in DERIVATIONS or rename it"
    rule = DERIVATIONS[name]
    argv = profile["argv"]
    if "append" in rule:
        assert argv == base + rule["append"], f"{name} must be exactly controlled.argv + {rule['append']}"
        assert profile.get("construction_policy") == rule["policy"], f"{name} must declare construction_policy {rule['policy']}"
        continue
    option, expected, replacement = rule["replace"]
    index = value_index(base, option)
    assert len(argv) == len(base), f"{name} must not add or drop arguments"
    assert base[index] == expected, f"baseline {option} is {base[index]}, not {expected}"
    assert argv[index] == replacement, f"{name} must set {option} to {replacement}"
    differing = [i for i, (a, b) in enumerate(zip(base, argv)) if a != b]
    assert differing == [index], f"{name} differs from controlled at {differing}, expected only {index}"

for name in DERIVATIONS:
    assert name in profiles, f"declared derivation {name} is missing from the manifest"

print(f"profile derivation check passed: {len(profiles)} profiles, {len(DERIVATIONS)} declared derivations")
