#!/usr/bin/env python3
"""Verify stale builds cannot be attributed to a fresh numerical source tree."""

import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ddconf_entry", ROOT / "experiments/ddconf/run.py")
entry = importlib.util.module_from_spec(spec)
spec.loader.exec_module(entry)


def rejected(root, executable):
    try:
        entry.build_receipt(root, executable, required=True)
    except entry.Invalid:
        return
    raise AssertionError("A missing or stale build was accepted")


def git(root, *args):
    subprocess.run(["git", *args], cwd=root, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def main():
    with tempfile.TemporaryDirectory(prefix="ns-exo-ddconf-build-") as temporary:
        root = Path(temporary)
        for name in ("src/fem", "config/petsc", "build", "doc", "dep/include", "dep/lib/petsc/conf"):
            (root / name).mkdir(parents=True)
        (root / "Makefile").write_text("# source fixture\n")
        source = root / "src/fem/main.cxx"
        source.write_text("// numerical source v1\n")
        (root / "config/petsc/source.patch").write_text("# dependency source identity\n")
        (root / ".gitignore").write_text("build/\nns_fem\ndep/\n")
        executable = root / "ns_fem"
        executable.write_bytes(b"binary-v1")
        git(root, "init", "-q")
        git(root, "config", "user.name", "Build receipt fixture")
        git(root, "config", "user.email", "fixture@localhost")
        git(root, "add", ".")
        git(root, "commit", "-qm", "Numerical source fixture")
        rejected(root, executable)
        dependencies, named = [], {}
        for key, name in (("petscconf", "dep/include/petscconf.h"),
                          ("petscvariables", "dep/lib/petsc/conf/petscvariables"), ("libpetsc", "dep/lib/libpetsc.so")):
            path = root / name
            path.write_text(name)
            fingerprint = entry.file_fingerprint(path, source="PETSC_DIR")
            dependencies.append(fingerprint)
            named[key] = fingerprint
        named["ldd"] = {"output": "libpetsc.so.3.025 => " + str(root / "dep/lib/libpetsc.so") + " (0x1234)\n"}
        named["actual_libpetsc"] = entry.actual_petsc_from_ldd(named["ldd"])
        named["files"] = dependencies
        receipt = {"schema_version": 1, "status": "passed", "passed": True,
                   "source": entry.git_state(root), "source_files": entry.numerical_sources(root),
                   "executable": {"sha256": entry.digest(executable)}, "dependencies": named}
        entry.write_json(root / "build/ddconf-build.json", receipt)
        built = entry.build_receipt(root, executable, required=True)
        assert built["validated"]
        assert entry.runtime_dependency_match({"dependency": named}, built)["passed"]
        missing = dict(named)
        missing.pop("actual_libpetsc")
        assert not entry.runtime_dependency_match({"dependency": missing}, built)["passed"]
        other = root / "dep/lib/libpetsc-other.so"
        other.write_text("another library chosen through LD_LIBRARY_PATH")
        wrong_runtime = dict(named)
        wrong_runtime["ldd"] = {"stdout": "libpetsc.so.3.025 => " + str(other) + " (0x5678)\n"}
        wrong_runtime["actual_libpetsc"] = entry.actual_petsc_from_ldd(wrong_runtime["ldd"])
        assert not entry.runtime_dependency_match({"dependency": wrong_runtime}, built)["passed"]
        wrong_runtime["actual_libpetsc"] = named["actual_libpetsc"]
        assert not entry.runtime_dependency_match({"dependency": wrong_runtime}, built)["passed"]
        assert not entry.valid_fingerprint(entry.actual_petsc_from_ldd({"output": "libpetsc.so.3.025 => not found\n"}))
        assert not entry.valid_fingerprint(entry.actual_petsc_from_ldd({"output": named["ldd"]["output"] + "libpetsc-other.so => " + str(other) + " (0x1)\n"}))
        (root / "doc/plan.md").write_text("Documentation may change without changing the built numerical code.\n")
        git(root, "add", "doc/plan.md")
        git(root, "commit", "-qm", "Documentation-only update")
        assert entry.git_state(root)["commit"] != receipt["source"]["commit"]
        assert entry.build_receipt(root, executable, required=True)["validated"]
        source.write_text("// numerical source v2\n")
        rejected(root, executable)
        source.write_text("// numerical source v1\n")
        executable.write_bytes(b"stale-or-replaced-binary")
        rejected(root, executable)
        executable.write_bytes(b"binary-v1")
        library = root / "dep/lib/libpetsc.so"
        library.write_text("another PETSc build")
        rejected(root, executable)
        library.write_text("dep/lib/libpetsc.so")
        assert entry.build_receipt(root, executable, required=True)["validated"]
        receipt["status"] = "failed"
        receipt["passed"] = False
        entry.write_json(root / "build/ddconf-build.json", receipt)
        rejected(root, executable)
    print("PASS stale numerical/binary/dependency build rejection, missing/ambiguous runtime PETSc and loader-selected alternate library rejection; documentation-only update accepted")


if __name__ == "__main__":
    main()
