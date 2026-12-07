#!/usr/bin/env python3
"""Freeze old/new canonical validators and run bounded standalone C++ records.

No PETSc, MPI, large mesh or external sorting. Old literal Require overload and
complete header are kept separate from the new checked-stack implementation.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
OLD = "fbf03e250a353a039a7c0d06073c2f542863b710"
NEW = "bc5c2d6aa063384bcb51a75812ad571736d19aad"
HEADER = "experiments/ddconf/mesh_stream_format.hxx"
TOOL = "experiments/ddconf/mesh_stream_tool.cxx"


def fp(path):
    return {"path": str(path.resolve()), "bytes": path.stat().st_size, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def validate_template(text):
    marker = "template<std::size_t N> void Validate("
    if text.count(marker) != 1:
        raise ValueError("Validate template is absent or ambiguous")
    start = text.index(marker)
    opening = text.index("{", start)
    depth, state, index = 0, "code", opening
    while index < len(text):
        c, following = text[index], text[index:index + 2]
        if state == "line":
            if c == "\n":
                state = "code"
        elif state == "block":
            if following == "*/":
                state, index = "code", index + 1
        elif state in ("\"", "'"):
            if c == "\\":
                index += 1
            elif c == state:
                state = "code"
        elif following in ("//", "/*"):
            state, index = ("line" if following == "//" else "block"), index + 1
        elif c in ("\"", "'"):
            state = c
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return text[start:index + 1]
        index += 1
    raise ValueError("Unterminated Validate template")


def command(argv, cwd, output, timeout=120):
    start = time.monotonic()
    process = subprocess.run(argv, cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    output.write_text(process.stdout + process.stderr, encoding="utf-8")
    return {"argv": argv, "returncode": process.returncode, "wall_seconds": time.monotonic() - start, "log": fp(output)}, process.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old-ref", default=OLD)
    parser.add_argument("--new-ref", default=NEW)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--count", type=int, default=24000)
    parser.add_argument("--cxx", default="g++")
    parser.add_argument("--wsl", action="store_true")
    parser.add_argument("--sanitize", action="store_true")
    args = parser.parse_args()
    if args.count < 1000 or args.count > 100000:
        parser.error("bounded random record count must be 1000..100000")
    if args.wsl and os.name != "nt":
        parser.error("--wsl is only for the Windows orchestration process")
    directory = args.output.resolve()
    directory.mkdir(parents=True, exist_ok=False)
    result = {"schema_version": 1, "kind": "ns_exo_fast_validator_differential_gate", "passed": False,
              "scope": "bounded canonical-format acceptance/decoded-fields equivalence; no geometry/PDE/large-run claim",
              "requested_random_records": args.count, "sanitizers": args.sanitize, "source_snapshots": {}}
    try:
        for side, reference in (("old", args.old_ref), ("new", args.new_ref)):
            commit = subprocess.check_output(["git", "rev-parse", reference + "^{commit}"], cwd=ROOT, text=True).strip()
            raw_header = subprocess.check_output(["git", "show", commit + ":" + HEADER], cwd=ROOT)
            raw_tool = subprocess.check_output(["git", "show", commit + ":" + TOOL], cwd=ROOT)
            header_path, tool_path = directory / (side + "_format.hxx"), directory / (side + "_tool.cxx")
            header_path.write_bytes(raw_header)
            tool_path.write_bytes(raw_tool)
            snippet = validate_template(raw_tool.decode("utf-8"))
            validation_path = directory / (side + "_validate.hxx")
            namespace = "frozen_old_format" if side == "old" else "checked_new_format"
            validation_path.write_text("namespace " + side + "_validation {\nusing namespace " + namespace + ";\nstruct Registry {std::vector<std::string> names;};\n" + snippet + "\n}\n", encoding="utf-8")
            result["source_snapshots"][side] = {"commit": commit, "header": fp(header_path), "full_tool": fp(tool_path), "exact_validate_template": fp(validation_path)}
        old_header = (directory / "old_format.hxx").read_text()
        new_header = (directory / "new_format.hxx").read_text()
        if "Require(bool condition, const char *message)" in old_header or "DecodeKeyFixed" in old_header or "DecodeKeyFixed" not in new_header:
            raise ValueError("Old vector baseline/new checked-stack source identities differ from this gate's scope")
        harness = directory / "differential.cxx"
        shutil.copyfile(ROOT / "verify/fast-validator-differential.cxx", harness)
        binary = directory / "fast-validator-differential"
        def native(path):
            return subprocess.check_output(["wsl.exe", "--exec", "wslpath", "-a", str(path)], text=True).strip() if args.wsl else str(path)
        prefix = ["wsl.exe", "--exec", args.cxx] if args.wsl else [args.cxx]
        version, _ = command(prefix + ["--version"], ROOT, directory / "compiler.log")
        flags = ["-std=c++17", "-O1" if args.sanitize else "-O2", "-Wall", "-Wextra", "-Werror", "-fstrict-aliasing"]
        if args.sanitize:
            flags += ["-fsanitize=address,undefined", "-fno-omit-frame-pointer"]
        build, _ = command(prefix + flags + ["-I", native(directory), native(harness), "-o", native(binary)], ROOT, directory / "build.log")
        result.update(compiler=version, build=build, harness=fp(harness))
        if build["returncode"] != 0:
            raise ValueError("Differential harness compilation failed")
        run_argv = (["wsl.exe", "--exec", native(binary)] if args.wsl else [str(binary)]) + [str(args.count)]
        execution, stdout = command(run_argv, ROOT, directory / "run.log", timeout=120)
        receipt = json.loads(stdout)
        before_after_equal = all(fp(Path(item["path"]))["sha256"] == item["sha256"]
                                 for side in result["source_snapshots"].values() for item in (side["header"], side["full_tool"], side["exact_validate_template"]))
        result.update(execution=execution, binary=fp(binary), receipt=receipt, source_snapshots_unchanged=before_after_equal)
        result["passed"] = execution["returncode"] == 0 and receipt.get("passed") is True and receipt.get("mismatches") == 0 and before_after_equal
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        result["error"] = type(error).__name__ + ": " + str(error)
    (directory / "result.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"result": str(directory / "result.json"), "passed": result["passed"], "error": result.get("error")}))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
