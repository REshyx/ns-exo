#!/usr/bin/env python3
"""Synthetic small publisher/source-closure checks; no actual SDK publication."""
import argparse
import ast
import copy
import importlib.util
import io
import json
import os
from pathlib import Path
import pprint
import shutil
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module


pub = load("synthetic_rc_sdk_publisher", ROOT / "experiments/ddconf/rc_sdk_source.py")
fixture = load("synthetic_rc_registration_fixture", ROOT / "verify/check-rc-fixed-gates.py")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    assert not os.path.lexists(args.output)
    args.output.mkdir(parents=True)
    checks = []
    def check(name, value):
        if not value: raise AssertionError(name)
        checks.append({"name": name, "passed": True})
    def reject(name, function, token=None):
        try:
            function()
        except (ValueError, OSError, KeyError, TypeError) as error:
            check(name, token is None or token in str(error))
        else:
            raise AssertionError("accepted " + name)
    def write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="\n") as stream:
            stream.write(data)
    def git(repo, *argv):
        result = subprocess.run(["git", *argv], cwd=repo, capture_output=True, timeout=30)
        assert result.returncode == 0, result.stderr.decode()
        return result.stdout
    def commit(repo):
        git(repo, "add", "-A"); git(repo, "commit", "-m", "Synthetic publisher fixture only")
        return git(repo, "rev-parse", "HEAD").decode().strip()

    result = {"kind": "ns_exo_rc_sdk_source_synthetic_checks", "passed": False,
              "synthetic_only": True, "actual_SDK_publications": 0, "new_MPI_launches": 0,
              "new_native_submissions": 0, "new_scheduler_queries": 0, "checks": checks}
    try:
        repository = args.output / "synthetic-git"
        repository.mkdir()
        git(repository, "init"); git(repository, "config", "user.email", "synthetic.invalid@example.invalid")
        git(repository, "config", "user.name", "Synthetic metadata fixture")
        git(repository, "config", "core.autocrlf", "false")
        for name in pub.REQUIRED:
            write(repository / name, "# Synthetic source placeholder only\n")
        shutil.copyfile(ROOT / pub.SELF, repository / pub.SELF)
        policy_source = (ROOT / pub.POLICY).read_text(encoding="utf-8")
        # The temporary Git repo begins with an explicitly unregistered policy.
        # The installed or checked-out policy and its proofs are never edited.
        assignments = [node for node in ast.parse(policy_source).body if isinstance(node, ast.Assign)
                       and any(isinstance(target, ast.Name) and target.id == "REGISTRATION" for target in node.targets)]
        assert len(assignments) == 1
        lines = policy_source.splitlines(keepends=True)
        lines[assignments[0].lineno - 1:assignments[0].end_lineno] = ["REGISTRATION = None\n"]
        policy_text = "".join(lines)
        write(repository / pub.POLICY, policy_text)
        none_commit = commit(repository)
        logical = "/synthetic-only/ddconf-rc-main-gates-sdk-20990101/sdk-001/ns-exo"
        reject("None_refuses_before_output", lambda: pub.package(repository, none_commit, logical, args.output / "not-created"), "not populated")
        check("None_did_not_consume_output", not (args.output / "not-created").exists())
        registration = fixture.registration(args.output / "synthetic-proofs")
        for name, key in (("runtime_probe_common.py", "owned_processes_common"),
                          ("runtime_probe_processes.py", "owned_processes_source")):
            shutil.copyfile(registration[key]["path"], repository / "experiments/ddconf" / name)
        registration["capacity_finalizer_sha256"] = pub.fp(repository / "experiments/ddconf/mesh_capacity_gate.py")["sha256"]
        # The bundle does not contain the finalizer pin; its existing fixed proof
        # remains byte-identical. Only this synthetic code registration changes.
        registered_text = policy_text.replace("REGISTRATION = None", "REGISTRATION = " + pprint.pformat(registration, sort_dicts=True))
        write(repository / pub.POLICY, registered_text)
        revision = commit(repository)
        package = args.output / "synthetic-package"
        report = pub.package(repository, revision, logical, package)
        check("registered_small_package", report["passed"] and report["new_MPI_launches"] == 0 and report["performance_qualified"] is False)
        index = pub.parse_json((package / "source-index.json").read_bytes())
        check("complete_regular_source_set", {x["relative_path"] for x in index["files"]} == set(pub.REQUIRED))
        installed = args.output / "synthetic-installed"
        installed.mkdir()
        # All archive members in this fixture are regular files/directories.
        with tarfile.open(package / "source.tar") as archive:
            for member in archive:
                if member.isdir(): (installed / member.name).mkdir(parents=True, exist_ok=True)
                else:
                    assert member.isfile()
                    target = installed / member.name; target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(archive.extractfile(member).read())
        identity = pub.fp(package / "source-index.json")
        def verify(index_path=package / "source-index.json", pin=identity):
            return pub.verify(installed, index_path, pin["bytes"], pin["sha256"], relocated_source_check=True)
        check("installed_complete_source_check", verify()["passed"])
        check("cold_copy_not_installed_observation", verify()["installed_path_observed"] is False)
        reject("default_rejects_relocated_path", lambda: pub.verify(installed, package / "source-index.json", identity["bytes"], identity["sha256"]), "installed path differs")
        reject("duplicate_package_output", lambda: pub.package(repository, revision, logical, package), "already exists")
        check("duplicate_preserves_index", pub.fp(package / "source-index.json") == identity)
        reject("old_sdk_namespace", lambda: pub.package(repository, revision, "/synthetic-only/ddconf-final-solver-sdk-20990101/sdk-001/ns-exo", args.output / "old-sdk"), "fresh RC")
        reject("short_commit", lambda: pub.package(repository, revision[:8], logical, args.output / "short"), "full source commit")
        write(repository / "dirty.txt", "untracked synthetic source\n")
        reject("dirty_checkout", lambda: pub.package(repository, revision, logical, args.output / "dirty"), "clean at pinned HEAD")
        (repository / "dirty.txt").unlink()
        target = installed / "experiments/ddconf/mesh_capacity_gate.py"
        original = target.read_bytes(); target.write_bytes(original + b"# changed\n")
        reject("installed_size_drift", verify, "size drift")
        target.write_bytes(original.replace(b"source", b"SOURCE", 1))
        reject("installed_same_size_byte_drift", verify, "file drift")
        target.write_bytes(original)
        write(installed / "extra.py", "# not indexed\n")
        reject("extra_regular_file", verify, "unindexed")
        (installed / "extra.py").unlink()
        target.unlink(); reject("missing_regular_file", verify, "missing indexed")
        target.write_bytes(original)
        reject("wrong_index_pin", lambda: pub.verify(installed, package / "source-index.json", identity["bytes"], "0" * 64, True), "pin mismatch")
        proof = Path(registration["source_contract"]["path"])
        before = proof.read_bytes(); proof.write_bytes(before + b"\n")
        reject("actual_proof_drift", verify, "source pin")
        proof.write_bytes(before)
        check("restored_synthetic_positive", verify()["passed"])
        for name in ("../escape", "/absolute", "a//b", "a/./b", "a/../b", "a\\b"):
            reject("unsafe_path_" + repr(name), lambda name=name: pub.relative_name(name), "path")
        reject("duplicate_json", lambda: pub.parse_json(b'{"a":1,"a":2}'), "duplicate")
        reject("nonfinite_json", lambda: pub.parse_json(b'{"a":NaN}'), "nonfinite")
        reject("overflow_float_json", lambda: pub.parse_json(b'{"a":1e999}'), "nonfinite")
        require_none = registered_text.replace("REGISTRATION = " + pprint.pformat(registration, sort_dicts=True), "REGISTRATION = None")
        reject("literal_None_module", lambda: pub.policy_module(require_none), "not populated")
        malformed = copy.deepcopy(registration); malformed["cohort"]["source_commit"] = "not-a-commit"
        reject("malformed_literal_registration", lambda: pub.policy_module(policy_text.replace("REGISTRATION = None", "REGISTRATION = " + pprint.pformat(malformed))), "tuple")
        wrong_closure = copy.deepcopy(index["qualification_closure"])
        wrong_closure["registration"]["capacity_finalizer_sha256"] = "0" * 64
        reject("finalizer_source_mismatch", lambda: pub.source_contract(index["files"], wrong_closure), "finalizer")
        wrong_closure = copy.deepcopy(index["qualification_closure"])
        wrong_closure["registration"]["owned_processes_common"]["sha256"] = "0" * 64
        reject("common_source_mismatch", lambda: pub.source_contract(index["files"], wrong_closure), "helper/common")
        # Exercise the actual archive contract independently, including legal
        # outside-target symlinks whose targets must not be opened by indexing.
        tar_path = args.output / "synthetic-links.tar"
        with tarfile.open(tar_path, "w") as archive:
            for name in pub.REQUIRED:
                data = (repository / name).read_bytes(); info = tarfile.TarInfo(name); info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
            info = tarfile.TarInfo("outside-source-link"); info.type = tarfile.SYMTYPE
            info.linkname = "/nonexistent-do-not-read/large-mesh.e"; archive.addfile(info)
        files, links = pub.archive_index(tar_path, logical)
        check("archive_link_payload_only", len(links) == 1 and links[0]["link_target"] == "/nonexistent-do-not-read/large-mesh.e")
        require_native_links = os.name != "nt"
        try:
            os.symlink(links[0]["link_target"], installed / "outside-source-link")
        except OSError:
            if require_native_links: raise
            result["native_symlink_checks"] = "unavailable_on_this_Windows_host; Linux run required"
        else:
            linked_index = copy.deepcopy(index); linked_index["symbolic_links"] = links
            linked = package / "synthetic-linked-index.json"; pub.save(linked, linked_index)
            linked_pin = pub.fp(linked)
            check("actual_broken_outside_link_not_followed", pub.verify(installed, linked, linked_pin["bytes"], linked_pin["sha256"], True)["passed"])
            (installed / "outside-source-link").unlink()
            os.symlink("/another-unread-outside-target", installed / "outside-source-link")
            reject("actual_link_payload_changed", lambda: pub.verify(installed, linked, linked_pin["bytes"], linked_pin["sha256"], True), "changed symbolic link")
            (installed / "outside-source-link").unlink()
            result["native_symlink_checks"] = "passed"
        hostile = args.output / "hostile.tar"
        with tarfile.open(hostile, "w") as archive:
            info = tarfile.TarInfo("../escape"); info.size = 1; archive.addfile(info, io.BytesIO(b"x"))
        reject("archive_traversal", lambda: pub.archive_index(hostile, logical), "unsafe")
        descendant = args.output / "link-descendant.tar"
        shutil.copyfile(tar_path, descendant)
        with tarfile.open(descendant, "a") as archive:
            info = tarfile.TarInfo("outside-source-link/child"); info.size = 1
            archive.addfile(info, io.BytesIO(b"x"))
        reject("archive_link_ancestor", lambda: pub.archive_index(descendant, logical), "traverses")
        hardlink = args.output / "hardlink.tar"
        with tarfile.open(hardlink, "w") as archive:
            info = tarfile.TarInfo("hardlink"); info.type = tarfile.LNKTYPE; info.linkname = "outside"
            archive.addfile(info)
        reject("archive_hardlink", lambda: pub.archive_index(hardlink, logical), "hardlink")
        # A post-output packaging failure is retained separately; it is never
        # repaired into a successful package or silently removed.
        (repository / "experiments/ddconf/run.py").unlink()
        incomplete_revision = commit(repository)
        failed = args.output / "synthetic-failed-package"
        reject("missing_source_dependency", lambda: pub.package(repository, incomplete_revision, logical, failed), "incomplete")
        check("post_output_failure_retained", (failed / "source.tar").is_file() and
              pub.parse_json((failed / "package-failure.json").read_bytes())["passed"] is False and
              not (failed / "source-index.json").exists())
        write(repository / pub.SELF, (ROOT / pub.SELF).read_text(encoding="utf-8") + "\n# synthetic byte drift\n")
        changed_publisher = commit(repository)
        reject("executing_publisher_mismatch", lambda: pub.package(repository, changed_publisher, logical, args.output / "publisher-drift"), "packager differs")
        check("publisher_mismatch_before_output", not (args.output / "publisher-drift").exists())
        result["passed"] = True
        result["checks_count"] = len(checks)
        pub.save(args.output / "result.json", result)
        print(json.dumps({"passed": True, "checks": len(checks), "output": str(args.output)}))
    except BaseException as error:
        result["error"] = repr(error)
        pub.save(args.output / "result.json", result)
        raise


if __name__ == "__main__":
    main()
