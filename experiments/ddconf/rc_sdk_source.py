#!/usr/bin/env python3
"""Package/check a registered RC source SDK; never upload, build or launch it.

The package is a complete pinned Git archive, as in the existing solver SDKs.
Tracked symlinks are recorded as link payloads and are never followed. Both
commands require the source-owned RC registration and its actual small proofs.
In particular REGISTRATION=None cannot create a package or consume a SDK name.
"""
import argparse
import ast
import hashlib
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import tarfile
import types

KIND = "ns_exo_rc_main_gates_sdk_source_index"
POLICY = "experiments/ddconf/rc_gate_policy.py"
SELF = "experiments/ddconf/rc_sdk_source.py"
REQUIRED = (POLICY, SELF, "experiments/ddconf/mesh_capacity_gate.py",
            "experiments/ddconf/final_solver_gate.py",
            "experiments/ddconf/numerics/large_final_audit_plan.py",
            "experiments/ddconf/numerics/large_batch_audit.py",
            "experiments/ddconf/numerics/large_run_audit.py",
            "experiments/ddconf/numerics/large_runtime_audit.py",
            "experiments/ddconf/run.py", "experiments/ddconf/runtime_probe_common.py",
            "experiments/ddconf/runtime_probe_processes.py")
MAX_PROOF = 16 * 1024 * 1024
MAX_PROOFS = 128 * 1024 * 1024
MAX_SOURCE = 4 * 1024 * 1024 * 1024
MAX_FILES = 10000
MAX_INDEX = 16 * 1024 * 1024


def require(value, message):
    if not value:
        raise ValueError("RC_SDK_SOURCE: " + message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def hash_stream(stream):
    value, count = hashlib.sha256(), 0
    while True:
        data = stream.read(1024 * 1024)
        if not data:
            return count, value.hexdigest()
        value.update(data); count += len(data)


def bounded_bytes(path, limit):
    path = Path(path)
    before = path.stat()
    require(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= limit,
            "missing, empty or oversized metadata: " + str(path))
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    after = path.stat()
    require((before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_ino, after.st_size, after.st_mtime_ns) and len(data) == after.st_size,
            "metadata changed while reading: " + str(path))
    return data


def fp(path):
    path = Path(path)
    before = path.stat()
    require(stat.S_ISREG(before.st_mode), "not a regular file: " + str(path))
    with path.open("rb") as stream:
        count, sha = hash_stream(stream)
    after = path.stat()
    require((before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_ino, after.st_size, after.st_mtime_ns) and count == after.st_size,
            "file changed while hashing: " + str(path))
    return {"path": str(path), "bytes": count, "sha256": sha}


def parse_json(data):
    def pairs(items):
        result = {}
        for name, value in items:
            require(name not in result, "duplicate JSON key: " + name)
            result[name] = value
        return result
    def bad_constant(value):
        raise ValueError("RC_SDK_SOURCE: nonfinite JSON value: " + value)
    def number(value):
        result = float(value)
        require(math.isfinite(result), "nonfinite JSON float: " + value)
        return result
    return json.loads(data, object_pairs_hook=pairs, parse_constant=bad_constant, parse_float=number)


def save(path, value):
    with Path(path).open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False, allow_nan=False)
        stream.write("\n")


def git(repo, *args):
    result = subprocess.run(["git", *args], cwd=repo, capture_output=True, timeout=120)
    require(result.returncode == 0, "git command failed: " + result.stderr.decode(errors="replace"))
    return result.stdout


def relative_name(name):
    require(isinstance(name, str) and name and "\\" not in name and "\0" not in name and
            len(name.encode("utf-8")) <= 4096, "invalid archive path")
    path = PurePosixPath(name)
    require(not path.is_absolute() and str(path) == name and all(p not in (".", "..") for p in name.split("/")),
            "unsafe archive path: " + name)
    return name


def installed_name(value):
    path = PurePosixPath(value)
    require(path.is_absolute() and str(path) == value and ".." not in path.parts and
            path.name == "ns-exo", "installed root must be a canonical absolute ns-exo path")
    require(re.fullmatch(r"sdk-[0-9]{3}", path.parent.name) is not None and
            re.fullmatch(r"ddconf-rc-main-gates-sdk-[0-9]{8}", path.parent.parent.name) is not None,
            "use a fresh RC main-gates namespace, never an old formal/capacity SDK")
    return value


def policy_module(payload):
    tree = ast.parse(payload, filename=POLICY)
    assignments = [node for node in tree.body if isinstance(node, ast.Assign) and
                   any(isinstance(t, ast.Name) and t.id == "REGISTRATION" for t in node.targets)]
    require(len(assignments) == 1, "registration must be one source-owned literal")
    literal = ast.literal_eval(assignments[0].value)
    require(isinstance(literal, dict), "fixed registration is not populated; no package is created")
    module = types.ModuleType("rc_sdk_source_fixed_policy")
    exec(compile(tree, POLICY, "exec"), module.__dict__)
    require(module.POLICY_ID == "rc_registered_cpu_aij_v1" and module.PROFILE_NAME == "controlled_rc_graph",
            "unreviewed policy/profile")
    require(module.registered() == literal, "source literal differs from effective fixed registration")
    return module


def proofs(policy):
    """Use the registered policy's checks on bounded actual small originals."""
    original, cached, total = {}, {}, 0
    def pin(record, sha):
        nonlocal total
        require(policy.descriptor(record) and record["sha256"] == sha, "invalid proof descriptor")
        key = record["path"]
        require(key not in original or original[key] == record, "conflicting descriptors for one proof path")
        data = bounded_bytes(key, MAX_PROOF)
        require(len(data) == record["bytes"] and digest(data) == sha, "proof file does not match source pin: " + key)
        if key not in cached:
            total += len(data)
            require(total <= MAX_PROOFS, "aggregate proof metadata cap")
        original[key], cached[key] = dict(record), data
        return dict(record)
    def read(path):
        require(str(path) in cached, "read of an unpinned proof")
        return parse_json(cached[str(path)])
    selected = policy.registered()
    request = {"schema_version": 2, "policy_id": policy.POLICY_ID,
               "files": {"rc_qualification": selected["qualification_bundle"]}}
    summary, records = policy.qualifications(request, pin, read)
    for record in records:
        pin(record, record["sha256"])
    return {"registration": selected, "qualification_summary": summary,
            "proofs": list(original.values()), "unique_proof_bytes": total}


def archive_index(archive, root):
    files, links, seen, total = [], [], set(), 0
    with tarfile.open(archive, "r:") as source:
        for member in source:
            name = relative_name(member.name.rstrip("/") if member.isdir() else member.name)
            require(name not in seen, "duplicate archive member: " + name)
            seen.add(name)
            require(len(seen) <= MAX_FILES, "archive entity cap")
            if member.isdir():
                continue
            if member.issym():
                require("\0" not in member.linkname and len(member.linkname.encode("utf-8")) <= 4096,
                        "invalid link payload")
                links.append({"relative_path": name, "link_target": member.linkname,
                              "link_target_sha256": digest(member.linkname.encode("utf-8"))})
            else:
                require(member.isfile(), "archive hardlink or special member refused")
                count, sha = hash_stream(source.extractfile(member))
                total += count
                require(count == member.size and total <= MAX_SOURCE, "source size cap")
                files.append({"path": root + "/" + name, "relative_path": name, "bytes": count, "sha256": sha})
    names = {item["relative_path"] for item in files}
    require(set(REQUIRED) <= names and "ns_fem" not in names, "incomplete SDK source closure or tracked application binary")
    for name in seen:
        require(not any(name.startswith(link["relative_path"] + "/") for link in links),
                "archive traverses a symbolic link ancestor")
    return sorted(files, key=lambda item: item["relative_path"]), sorted(links, key=lambda item: item["relative_path"])


def source_contract(files, closure):
    rows = {row["relative_path"]: row for row in files}
    selected = closure["registration"]
    require(rows["experiments/ddconf/mesh_capacity_gate.py"]["sha256"] == selected["capacity_finalizer_sha256"],
            "packaged capacity finalizer differs from the registered new-cohort finalizer")
    for relative, key in (("experiments/ddconf/runtime_probe_processes.py", "owned_processes_source"),
                          ("experiments/ddconf/runtime_probe_common.py", "owned_processes_common")):
        require(all(rows[relative][field] == selected[key][field] for field in ("bytes", "sha256")),
                "packaged outer helper/common differs from fixed proof: " + relative)


def package(repo, commit, root, output):
    repo, output = Path(repo), Path(output)
    installed_name(root)
    require(re.fullmatch("[0-9a-f]{40}", commit) is not None, "full source commit required")
    require(not os.path.lexists(output), "fresh package output already exists")
    require(git(repo, "rev-parse", "HEAD").decode().strip() == commit and
            not git(repo, "status", "--porcelain", "--untracked-files=normal").strip(), "source checkout must be clean at pinned HEAD")
    policy_bytes = git(repo, "show", commit + ":" + POLICY)
    policy = policy_module(policy_bytes)  # None refuses BEFORE output/archive creation.
    closure = proofs(policy)
    require(git(repo, "show", commit + ":" + SELF) == Path(__file__).read_bytes(), "executing packager differs from pinned source")
    # Precount Git blob sizes, including links, before allowing archive output.
    entries = git(repo, "ls-tree", "-r", "-l", "-z", commit).split(b"\0")
    size, count = 0, 0
    for entry in filter(None, entries):
        fields, name = entry.split(b"\t", 1)
        mode, kind, oid, length = fields.split()
        require(kind == b"blob" and mode in (b"100644", b"100755", b"120000"), "special Git entry refused")
        relative_name(name.decode("utf-8")); size += int(length); count += 1
        require(size <= MAX_SOURCE and count <= MAX_FILES, "Git source quota")
    output.mkdir(parents=False)
    try:
        archive = output / "source.tar"
        git(repo, "archive", "--format=tar", "--output=" + str(archive.resolve()), commit)
        files, links = archive_index(archive, root)
        require(next(row["sha256"] for row in files if row["relative_path"] == POLICY) == digest(policy_bytes), "archived policy drift")
        source_contract(files, closure)
        require(git(repo, "rev-parse", "HEAD").decode().strip() == commit and
                not git(repo, "status", "--porcelain", "--untracked-files=normal").strip(), "source checkout changed")
        require(proofs(policy) == closure, "qualification closure changed while packaging")
        index = {"schema_version": 1, "kind": KIND, "source_commit": commit, "installed_root": root,
                 "policy_id": policy.POLICY_ID, "profile_name": policy.PROFILE_NAME,
                 "source_selection": "complete pinned git archive; symbolic link payloads recorded without following targets",
                 "files": files, "symbolic_links": links, "qualification_closure": closure,
                 "scope": "Registered source package only. No install, build, MPI, capacity or large PDE/performance acceptance."}
        save(output / "source-index.json", index)
        result = {"schema_version": 1, "kind": "ns_exo_rc_sdk_source_package", "passed": True,
                  "source_commit": commit, "source_index": fp(output / "source-index.json"),
                  "archive": fp(archive), "regular_files": len(files), "symbolic_links": len(links),
                  "installed_root": root, "qualification_scope": "fixed small original proofs only",
                  "new_MPI_launches": 0, "new_native_submissions": 0, "new_scheduler_queries": 0,
                  "capacity_success": None, "large_pde_success": None, "performance_qualified": False}
        save(output / "package.json", result)
        return result
    except BaseException as error:
        save(output / "package-failure.json", {"passed": False, "error": repr(error), "source_commit": commit,
                                               "scope": "Failed package retained. No upload/build/MPI/submit."})
        raise


def verify(root, index_path, index_bytes, index_sha, relocated_source_check=False):
    root, index_path = Path(root), Path(index_path)
    require(not root.is_symlink() and root.is_dir(), "installed root must be a real directory")
    data = bounded_bytes(index_path, MAX_INDEX)
    require(type(index_bytes) is int and len(data) == index_bytes and digest(data) == index_sha, "external source-index pin mismatch")
    index = parse_json(data)
    require(type(index.get("schema_version")) is int and index["schema_version"] == 1 and index.get("kind") == KIND and
            re.fullmatch("[0-9a-f]{40}", str(index.get("source_commit", ""))) is not None,
            "invalid source-index schema")
    installed_name(index["installed_root"])
    require(relocated_source_check or str(root) == index["installed_root"],
            "installed path differs; cold relocated checking requires an explicit flag")
    expected, actual = {}, set()
    for item in index["files"]:
        name = relative_name(item["relative_path"])
        require(name not in expected and item["path"] == index["installed_root"] + "/" + name and
                type(item["bytes"]) is int and 0 <= item["bytes"] <= MAX_SOURCE and
                re.fullmatch("[0-9a-f]{64}", str(item["sha256"])) is not None, "invalid regular file index")
        expected[name] = ("file", item)
    for item in index["symbolic_links"]:
        name = relative_name(item["relative_path"])
        require(name not in expected and digest(item["link_target"].encode("utf-8")) == item["link_target_sha256"],
                "invalid symbolic link index")
        expected[name] = ("link", item)
    require(set(REQUIRED) <= set(expected) and all(expected[name][0] == "file" for name in REQUIRED) and
            "ns_fem" not in expected and len(expected) <= MAX_FILES,
            "incomplete source index or compiled application")
    require(sum(item["bytes"] for item in index["files"]) <= MAX_SOURCE, "aggregate indexed source quota")
    for directory, dirs, files in os.walk(root, followlinks=False):
        for name in dirs[:] + files:
            path = Path(directory) / name
            if path.is_symlink():
                if name in dirs: dirs.remove(name)
                relative = path.relative_to(root).as_posix(); actual.add(relative)
                require(expected.get(relative, (None,))[0] == "link" and
                        os.readlink(path) == expected[relative][1]["link_target"], "unindexed/changed symbolic link")
            elif path.is_file():
                relative = path.relative_to(root).as_posix(); actual.add(relative)
                require(expected.get(relative, (None,))[0] == "file", "unindexed or replaced regular file")
                record = expected[relative][1]
                require(path.stat().st_size == record["bytes"], "installed file size drift: " + relative)
                value = fp(path)
                require(value["bytes"] == record["bytes"] and value["sha256"] == record["sha256"], "installed file drift: " + relative)
            else:
                require(path.is_dir(), "installed special entry refused")
    require(actual == set(expected), "installed source missing indexed files or links")
    require(fp(Path(__file__))["sha256"] == expected[SELF][1]["sha256"], "executing verifier differs from pinned source")
    policy = policy_module(bounded_bytes(root / POLICY, MAX_PROOF))
    require(index["policy_id"] == policy.POLICY_ID and index["profile_name"] == policy.PROFILE_NAME and
            proofs(policy) == index["qualification_closure"], "installed qualification closure drift")
    source_contract(index["files"], index["qualification_closure"])
    return {"schema_version": 1, "kind": "ns_exo_rc_sdk_installed_source_check", "passed": True,
            "source_commit": index["source_commit"], "source_index": fp(index_path), "checked_root": str(root),
            "regular_files": len(index["files"]), "symbolic_links": len(index["symbolic_links"]),
            "installed_path_observed": not relocated_source_check,
            "scope": "source/proof closure only; no software tests, MPI, capacity, PDE or performance acceptance",
            "symlink_targets_followed": False, "new_MPI_launches": 0, "new_native_submissions": 0,
            "new_scheduler_queries": 0, "capacity_success": None, "large_pde_success": None, "performance_qualified": False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("package")
    create.add_argument("--repo", required=True, type=Path); create.add_argument("--source-commit", required=True)
    create.add_argument("--installed-root", required=True); create.add_argument("--output", required=True, type=Path)
    check = commands.add_parser("verify")
    check.add_argument("--root", required=True, type=Path); check.add_argument("--index", required=True, type=Path)
    check.add_argument("--index-bytes", required=True, type=int); check.add_argument("--index-sha256", required=True)
    check.add_argument("--relocated-source-check", action="store_true",
                       help="Explicit offline copy check; cannot observe the intended installed path")
    args = parser.parse_args()
    if args.command == "package":
        result = package(args.repo, args.source_commit, args.installed_root, args.output)
    else:
        result = verify(args.root, args.index, args.index_bytes, args.index_sha256, args.relocated_source_check)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
