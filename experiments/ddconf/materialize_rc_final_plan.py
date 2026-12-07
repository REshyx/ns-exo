#!/usr/bin/env python3
"""Reuse an actual v4 capacity manifest and bind a metadata-only final plan.

No scheduler, MPI, solver, cache_case, payload hashing or capacity acceptance.
The reviewed external SDK remains the authority for all qualification checks.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import signal
import stat
import sys
import time
from types import SimpleNamespace

LIMIT = 32 * 1024**2
POLICY = "rc_registered_cpu_aij_v1"


def require(value, message):
    if not value:
        raise ValueError(message)


def no_links(path):
    path = Path(path).absolute()
    require(not any(p.is_symlink() for p in (path,) + tuple(path.parents)), "Symlink path/ancestor: " + str(path))
    return path


def identity(value):
    return (value.st_dev, value.st_ino, value.st_size, stat.S_IFMT(value.st_mode))


def capture(path, expected=None):
    path = no_links(path)
    before = path.stat()
    require(stat.S_ISREG(before.st_mode) and 0 < before.st_size <= LIMIT, "Small regular metadata required: " + str(path))
    with path.open("rb", buffering=0) as stream:
        opened = os.fstat(stream.fileno())
        require(identity(opened) == identity(before), "Metadata fd/path differ")
        raw = stream.read(before.st_size + 1)
        ended = os.fstat(stream.fileno())
    after = path.stat()
    require(identity(before) == identity(ended) == identity(after) and
            before.st_mtime_ns == after.st_mtime_ns and len(raw) == before.st_size, "Metadata changed during bounded read")
    record = {"path": str(path.resolve()), "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
    if expected is not None:
        require(all(record[k] == expected.get(k) for k in ("bytes", "sha256")), "Wrong reviewed metadata: " + str(path))
    return record, raw


def read(raw):
    def unique(pairs):
        result = {}
        for k, v in pairs:
            require(k not in result, "Duplicate metadata JSON key")
            result[k] = v
        return result
    def invalid(value):
        raise ValueError("Nonfinite JSON: " + value)
    def real(value):
        number = float(value)
        require(math.isfinite(number), "Nonfinite JSON number")
        return number
    return json.loads(raw, object_pairs_hook=unique, parse_constant=invalid, parse_float=real)


def save(path, value):
    with Path(path).open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")


def copy_small(source, target, expected, staging):
    """Publish only a fresh independent inode; failed private output remains."""
    source, target, staging = no_links(source), no_links(target), no_links(staging)
    require(not os.path.lexists(target) and not os.path.lexists(staging), "Fresh metadata destination/private name required")
    original = source.stat()
    fp, raw = capture(source, expected)
    target.parent.mkdir(parents=True, exist_ok=True)
    with os.fdopen(os.open(staging, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600), "w+b", buffering=0) as stream:
        count = 0
        while count < len(raw):
            n = stream.write(memoryview(raw)[count:])
            require(n and n > 0, "Short metadata write")
            count += n
        os.fsync(stream.fileno())
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_size == len(raw), "Wrong private metadata type/length")
        stream.seek(0)
        actual = stream.read(len(raw) + 1)
        after = os.fstat(stream.fileno())
        require(actual == raw and identity(before) == identity(after), "Private metadata fd readback failed")
    observed = staging.stat()
    require(identity(after) == identity(observed) and observed.st_nlink == 1 and
            (original.st_dev, original.st_ino) != (observed.st_dev, observed.st_ino), "Independent private inode required")
    # The only link is our NEW verified output; never hardlink an input.
    os.link(staging, target, follow_symlinks=False)
    require(identity(target.stat()) == identity(observed), "Published metadata inode differs")
    staging.unlink()
    published = target.stat()
    require(published.st_nlink == 1, "Unexpected output hardlink remains")
    final_fp = {"path": str(target.resolve()), "bytes": len(actual), "sha256": hashlib.sha256(actual).hexdigest()}
    require(all(final_fp[k] == expected[k] for k in ("bytes", "sha256")), "Published metadata identity differs")
    source_after = source.stat()
    require(identity(original) == identity(source_after) and original.st_mtime_ns == source_after.st_mtime_ns and
            original.st_ctime_ns == source_after.st_ctime_ns and original.st_nlink == source_after.st_nlink, "Original metadata changed")
    return {"source": fp, "target": final_fp, "independent_inode": True, "final_nlink": 1,
            "publication": "exclusive_link_of_new_verified_output_then_private_unlink", "baseline_hardlinks_created": 0}


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def preparation_sources(preparation, registration, controller_fp, declared):
    request = preparation.get("request", {})
    root = Path(declared["frozen_application"]["root"]).resolve()
    require(preparation.get("kind") == "ns_exo_mesh_capacity_preparation" and preparation.get("passed") is True,
            "A passed actual capacity preparation is required; this does not assert its native capacity passed")
    require(request.get("policy_id") == POLICY and request.get("schema_version") == 2 and
            preparation.get("cohort") == request.get("cohort") == registration["cohort"] and
            request.get("profile_name") == "controlled_rc_graph" and Path(request.get("project", "")).resolve() == root and
            request.get("ranks") in (128, 256), "Capacity preparation uses another policy/cohort/project/P")
    require(preparation.get("controller") == controller_fp and controller_fp["sha256"] == registration["capacity_finalizer_sha256"],
            "Capacity did not use the final registered SDK/controller")
    manifest = preparation["manifest"]
    path = no_links(manifest["path"])
    require(path.resolve().is_relative_to(root / "runs"), "Capacity manifest must be inside current APP runs")
    provenance = path.with_suffix(path.suffix + ".provenance.json")
    proofs = [x for x in preparation["input_fingerprints"] if Path(x["path"]).resolve() == provenance.resolve()]
    require(len(proofs) == 1, "Capacity preparation did not pin its original provenance")
    return root, manifest, proofs[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preview", "materialize"))
    parser.add_argument("--sdk-root", type=Path, required=True)
    parser.add_argument("--sdk-source-index", type=Path, required=True)
    parser.add_argument("--sdk-source-index-sha256", required=True)
    parser.add_argument("--capacity-preparation", type=Path, required=True)
    parser.add_argument("--capacity-preparation-sha256", required=True)
    parser.add_argument("--declaration", type=Path, required=True)
    parser.add_argument("--declaration-sha256", required=True)
    parser.add_argument("--runtime-contract", type=Path, required=True)
    parser.add_argument("--runtime-contract-sha256", required=True)
    parser.add_argument("--common-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="Fresh operation directory; failures remain")
    parser.add_argument("--timeout-seconds", type=int, default=300, help="Finite metadata-only operation ceiling")
    args = parser.parse_args()
    require(30 <= args.timeout_seconds <= 600, "Finite metadata ceiling 30..600s required")
    no_links(args.output); require(not os.path.lexists(args.output), "Fresh operation output required")
    args.output.mkdir(parents=True)
    started = time.monotonic()
    old_alarm = None
    if hasattr(signal, "SIGALRM"):
        def timeout(_number, _frame):
            raise TimeoutError("Original metadata-only operation deadline exceeded")
        old_alarm = signal.signal(signal.SIGALRM, timeout)
        signal.setitimer(signal.ITIMER_REAL, args.timeout_seconds)
    result = {"schema_version": 1, "kind": "ns_exo_rc_common_manifest_and_plan_materialization", "passed": False,
              "action": args.action, "new_MPI": 0, "new_solver_executions": 0, "new_submissions": 0,
              "large_payload_hashes": 0, "capacity_accepted": False, "large_PDE_accepted": False,
              "timeout_seconds": args.timeout_seconds,
              "scope": "Small metadata reuse and strict plan binding only; no capacity/public/runtime/native gate waived"}
    watched = []
    result["input_fingerprints"] = watched
    verifier = source_before = source_after = None
    try:
        def pin(path, sha=None):
            ref, raw = capture(path)
            require(sha is None or ref["sha256"] == sha, "Wrong pinned operation input")
            watched.append(ref)
            return ref, raw
        index_fp, index_raw = pin(args.sdk_source_index, args.sdk_source_index_sha256)
        index = read(index_raw)
        require(isinstance(index, dict) and index.get("files"), "Actual immutable SDK source index required")
        sdk = no_links(args.sdk_root).resolve()
        core_path = sdk / "experiments/ddconf/numerics/large_final_audit_plan.py"
        # Pin the verifier before import, then use its complete source/link and
        # original-proof contract. Never treat all Git entries as regular files
        # or follow the sixty legitimate tracked source link targets.
        verifier_name = "experiments/ddconf/rc_sdk_source.py"
        verifier_rows = [row for row in index["files"] if row.get("relative_path") == verifier_name]
        require(len(verifier_rows) == 1, "Exact source verifier missing from index")
        verifier_fp, _ = capture(sdk / verifier_name, verifier_rows[0]); watched.append(verifier_fp)
        sys.dont_write_bytecode = True
        verifier = module("rc_v4_actual_sdk_source_verifier", sdk / verifier_name)
        source_before = verifier.verify(sdk, args.sdk_source_index, index_fp["bytes"], index_fp["sha256"])
        result["actual_complete_SDK_check_before"] = source_before
        indexed = {str(sdk / row["relative_path"]): {"path": str(sdk / row["relative_path"]),
                    "bytes": row["bytes"], "sha256": row["sha256"]} for row in index["files"]}
        require(str(core_path.resolve()) in indexed, "Strict materializer absent from exact SDK index")
        core = module("rc_v4_actual_final_plan", core_path)
        cap = module("rc_v4_actual_capacity_source", sdk / "experiments/ddconf/mesh_capacity_gate.py")
        registration = core.rc_policy.registered()
        require(registration["capacity_finalizer_sha256"] == indexed[str(Path(cap.__file__).resolve())]["sha256"], "SDK registry/controller tuple differs")
        declaration_fp, raw = pin(args.declaration, args.declaration_sha256); declared = read(raw)
        preparation_fp, raw = pin(args.capacity_preparation, args.capacity_preparation_sha256); prepared = read(raw)
        runtime_fp, _ = pin(args.runtime_contract, args.runtime_contract_sha256)
        root, manifest_ref, provenance_ref = preparation_sources(prepared, registration, indexed[str(Path(cap.__file__).resolve())], declared)
        common = no_links(args.common_dir).absolute()
        require(common.resolve().is_relative_to(root / "runs") and args.output.resolve().is_relative_to(root / "runs"), "Current APP runs output required")
        require(declared.get("common_input_binding", {}).get("common_manifest") == str(common / "manifest.json"), "Declaration common manifest destination differs")
        manifest_fp, _ = pin(manifest_ref["path"], manifest_ref["sha256"])
        provenance_fp, _ = pin(provenance_ref["path"], provenance_ref["sha256"])
        require(manifest_fp["bytes"] == manifest_ref["bytes"] and provenance_fp["bytes"] == provenance_ref["bytes"], "Pinned manifest/provenance size differs")
        admission = declared["common_input_binding"]["admission"]
        def options(declaration, manifest):
            return SimpleNamespace(declaration=Path(declaration), manifest=Path(manifest), manifest_sha256=manifest_fp["sha256"],
                admission_sha256=admission["sha256"], runtime_contract=args.runtime_contract,
                runtime_contract_sha256=args.runtime_contract_sha256, base_manifest="experiments/ddconf/manifest-large-v4.json",
                base_case="fine1-red1", linear_repeats=["002", "003"])
        # Validate every existing small original proof before creating common files.
        checked = core.create_plan(options(args.declaration, manifest_fp["path"]))
        require(len(checked["runs"]) == 24 and checked.get("policy_id") == POLICY, "Complete 24-row registered plan required")
        targets = {"declaration": common / "first-pass-declaration.json", "manifest": common / "manifest.json",
                   "provenance": common / "manifest.json.provenance.json", "plan": common / "final-audit-plan.json"}
        require(not any(os.path.lexists(p) for p in targets.values()), "Common metadata exists; do not overwrite or silently reuse")
        result.update(sdk_source_index=index_fp, capacity_preparation=preparation_fp, declaration=declaration_fp,
                      manifest=manifest_fp, provenance=provenance_fp, runtime_contract=runtime_fp,
                      intended_outputs={k: str(v) for k, v in targets.items()}, planned_rows=24, actual_large_runs_accepted=0)
        if args.action == "materialize":
            common.mkdir(parents=True, exist_ok=True)
            copies = []
            result["copies"] = copies
            for key, source, record in (("manifest", manifest_fp["path"], manifest_fp), ("provenance", provenance_fp["path"], provenance_fp),
                                        ("declaration", declaration_fp["path"], declaration_fp)):
                copies.append(copy_small(source, targets[key], record, args.output / (key + ".private")))
            value = core.create_plan(options(targets["declaration"], targets["manifest"]))
            core.save(targets["plan"], value)
            result.update(copies=copies, strict_plan=capture(targets["plan"])[0])
        for ref in watched:
            capture(ref["path"], ref)
        source_after = verifier.verify(sdk, args.sdk_source_index, index_fp["bytes"], index_fp["sha256"])
        result["actual_complete_SDK_check_after"] = source_after
        require(source_after == source_before, "Complete installed SDK/source/proof check changed")
        require(time.monotonic() - started < args.timeout_seconds, "Original metadata-only operation deadline exceeded")
        result.update(passed=True, status="preview-only" if args.action == "preview" else "metadata-materialized",
                      small_inputs_unchanged=True, input_fingerprints=watched,
                      actual_complete_SDK_check_before=source_before, actual_complete_SDK_check_after=source_after)
    except Exception as error:
        result["error"] = type(error).__name__ + ": " + str(error)
    finally:
        if source_before is not None and source_after is None:
            if time.monotonic() - started < args.timeout_seconds:
                try:
                    result["actual_complete_SDK_check_after"] = verifier.verify(sdk, args.sdk_source_index, index_fp["bytes"], index_fp["sha256"])
                    require(result["actual_complete_SDK_check_after"] == source_before, "SDK source/proof closure changed on failed operation")
                except Exception as error:
                    result["failed_operation_SDK_postcheck_error"] = type(error).__name__ + ": " + str(error)
            else:
                result["failed_operation_SDK_postcheck"] = "not_observed_after_original_deadline; no extra budget or success inferred"
        if old_alarm is not None:
            signal.setitimer(signal.ITIMER_REAL, 0)
            signal.signal(signal.SIGALRM, old_alarm)
        result["wall_seconds"] = time.monotonic() - started
        result["finished_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        save(args.output / "result.json", result)
    print(json.dumps({"passed": result["passed"], "result": str(args.output / "result.json"), "new_solver_executions": 0}))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
