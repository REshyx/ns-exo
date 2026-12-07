#!/usr/bin/env python3
"""Check preservation of every old centerline function; no PETSc/MPI execution."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
BASE_REF = "ce249ed"
BASE_SHA = "a5b9f6c38df2f6462eec8ed689d913564a113e28032c15c81e108ce6fa91532c"


def body_end(text, begin):
    """Balance C++ braces while ignoring comments and quoted literal contents."""
    depth, index, state = 0, begin, "code"
    while index < len(text):
        char, pair = text[index], text[index:index + 2]
        if state == "line":
            if char == "\n": state = "code"
        elif state == "block":
            if pair == "*/": state, index = "code", index + 1
        elif state in ("'", '"'):
            if char == "\\": index += 1
            elif char == state: state = "code"
        elif pair == "//": state, index = "line", index + 1
        elif pair == "/*": state, index = "block", index + 1
        elif char in ("'", '"'): state = char
        elif char == "{": depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0: return index + 1
        index += 1
    raise ValueError("Unclosed C++ function")


def functions(data):
    text = data.decode("utf-8")
    result = {}
    pattern = r"^(?:static\s+)?PetscErrorCode\s+(\w+)\([^;]*?\)\s*\{"
    for match in re.finditer(pattern, text, re.M):
        if match.group(1) in result: raise ValueError("Duplicate function")
        result[match.group(1)] = text[match.start():body_end(text, match.end() - 1)]
    if not result: raise ValueError("No functions found")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    baseline = (args.baseline_source.read_bytes() if args.baseline_source else
                subprocess.check_output(["git", "show", BASE_REF + ":src/fem/centerline_pc.cxx"], cwd=ROOT))
    current_path = ROOT / "src/fem/centerline_pc.cxx"
    current = current_path.read_bytes()
    before, after = functions(baseline), functions(current)
    names = sorted(before)
    checks = [{"name": "pinned_old_source", "passed": hashlib.sha256(baseline).hexdigest() == BASE_SHA}]
    checks += [{"name": "old_function_unchanged:" + name, "passed": before[name] == after.get(name)} for name in names]
    changed = dict(after)
    changed["CenterlinePCApply"] = changed["CenterlinePCApply"].replace("++cl->applications", "cl->applications += 2")
    checks.append({"name": "checker_detects_apply_mutation", "passed": before["CenterlinePCApply"] != changed["CenterlinePCApply"]})
    # Independent lexer edge cases; braces in messages/comments must not hide a
    # changed subsequent function or truncate the text being compared.
    example = b'PetscErrorCode A(){const char *s="}\\\""; /* } */ // }\n return 0;}\nPetscErrorCode B(){return 1;}\n'
    decoded = functions(example)
    checks.append({"name": "lexer_keeps_two_functions", "passed": set(decoded) == {"A", "B"} and decoded["B"].endswith("return 1;}")})
    value = {"schema_version": 1, "kind": "ns_exo_centerline_pattern_source_preservation",
             "scope": "old_function_text_preservation_only", "actual_compute_execution": False,
             "passed": all(row["passed"] for row in checks), "checks": checks,
             "baseline": {"git_ref": BASE_REF, "bytes": len(baseline), "sha256": hashlib.sha256(baseline).hexdigest()},
             "candidate": {"path": str(current_path), "bytes": len(current), "sha256": hashlib.sha256(current).hexdigest()},
             "old_function_count": len(names), "new_functions": sorted(set(after) - set(before)),
             "limitations": "No compilation, PC lifecycle, factor-count, MPI or PDE proof."}
    if args.output.exists(): raise ValueError("Output already exists")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"passed": value["passed"], "checks": len(checks), "old_functions": len(names)}))
    return 0 if value["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
