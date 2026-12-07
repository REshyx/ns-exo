#!/usr/bin/env python3
"""Bounded synthetic raw-evidence counterexamples; never MPI/hardware proof."""
import argparse
import ast
import copy
import importlib.util
import json
from pathlib import Path
import tempfile
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("runtime_test_batch", ROOT / "experiments/ddconf/numerics/large_batch_audit.py")
batch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(batch)
audit, tool = batch.audit, batch.hardware


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n").encode())
    return audit.fingerprint(path)


def fixture(root, mutate=lambda stage, value: None, observation=False, unknown_mask=False, external_mode=False, sdk004=False):
    def record(name, value, stage=None, json_suffix=True):
        value = copy.deepcopy(value)
        mutate(stage or name, value)
        return save(root / (name + (".json" if json_suffix else "")), value)
    def binary(name, data):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return {**audit.fingerprint(path), "resolved_path": str(path.resolve())}
    def full(ref):
        return {**ref, "resolved_path": ref["path"]}
    frozen = ROOT / ("verify/fixtures/runtime-probe-sdk003" if external_mode else "verify/fixtures/runtime-probe-sdk002")
    reviewed = (tool.REVIEWED_EXTERNAL_RUNNING_FILES if sdk004 else tool.REVIEWED_EXTERNAL_PROBE_FILES) if external_mode else tool.REVIEWED_PROBE_FILES
    sources = {}
    for name in reviewed:
        original = ROOT / "verify/fixtures/runtime-probe-sdk004" / (name + ".txt") if sdk004 and name == "runtime_probe_policy.py" else frozen / (name + ".txt")
        sources[name] = binary("sdk/" + name, original.read_bytes())
    sources.update({name: binary("sdk/" + name, (ROOT / name.removeprefix("app/")).read_bytes()) for name in tool.APP_SOURCE_NAMES})
    profile = binary("profile.sh", (ROOT / "experiments/ddconf/platforms/profiles/szcs-neon-25.2.1-001.sh").read_bytes())
    libs = {name: {"path": "/synthetic/kml/gcc/" + name, "resolved_path": "/synthetic/kml/gcc/" + name,
                   "bytes": 100, "sha256": audit.signature(name)} for name in tool.KML_NAMES}
    build = full(record("build", {"kind": "synthetic-build-not-a-real-build"}))
    app = binary("unexecuted-app", b"never run this fixture")
    review = full(record("loader-review", {"kind": "ns_exo_szcs_fixed_neon_profile_review", "passed": True,
                           "profile": profile, "seven_libraries": libs, "reviewed_app": {"build_receipt": build, "binary": app}}))
    cls = {"implementer": "0x48", "part": "0xd01", "variant": "0x0", "architecture": "8", "revision": "0", "features": ["asimd", "fp"]}
    expected = None if observation else record("expected-class", {"schema_version": 1, "kind": "ns_exo_expected_cpu_class", "class": cls})
    contract = {"schema_version": 1, "kind": "ns_exo_final_runtime_contract", "mode": "observation_only" if observation else "require_performance",
                "probe_schema_version": 2, "witness_protocol": tool.PROTOCOL, "isolation_policy": "native_exclusive_allocation_v1" if unknown_mask or external_mode else "kernel_effective_cpuset_v1",
                "UCX_TLS": "tcp,sm,self", "threads_per_rank": 1, "profile": profile, "loader_review": review,
                "expected_cpu_class": expected, "probe_source_fingerprints": sources}
    if external_mode:
        actual_cli = {"path": "/opt/batch/cli/bin/djob", "resolved_path": "/opt/batch/cli/bin/djob", "bytes": tool.external.CLI_BYTES, "sha256": tool.external.CLI_SHA256}
        contract.update(native_capture_mode=tool.external.MODE, native_wait_seconds=90, observer_source=sources["runtime_probe_observer.py"],
                        observer_cli=copy.deepcopy(actual_cli),
                        expected_native_user="nsls_chenrl")
    mutate("contract", contract)
    p, job, host = 4, "12345", "synthetic-host"
    main_dir = root / "solver"
    main_dir.mkdir()
    submission = {"schema_version": 1, "platform": "szcs", "status": "submitted", "submission_exit": 0, "job_id": job,
                  "requested_ranks": p, "requested_nodes": 1, "ranks_per_node": p, "reserved_cores_per_rank": 1,
                  "resource_kind": "core", "exclusive": True, "memory_mb_per_rank": 2048,
                  "submission_command": ["dsub", "-N", "4", "-nn", "1", "-rpn", "4", "-R", "core=1,mem=2048MB", "--exclusive", "job"]}
    submit_fp = record("submission", submission)
    terminal = {"code": "success", "data": {"successData": [{"jobId": job, "state": "SUCCEEDED", "exitCode": 0, "jobExitCode": 0,
        "exclusive": True, "taskExecNodesCount": 1, "taskExecNodes": host, "resGroups": [{"replica": p, "nnodes": "1", "ntasksPerNode": p,
        "affinityRequest": ["core[count=1]"], "resReq": {"mem": 2048, "affResource": {"core": 1}},
        "resAlloc": {"cpu": 1, "mem": 2048}, "nodeResUsages": [{"execNode": host}]}]}]}}
    terminal_fp = record("terminal", terminal)
    running = copy.deepcopy(terminal)
    running["data"]["successData"][0]["state"] = "RUNNING"
    running_fp = record("native-running", running, "native-running")
    allocation = binary("allocation.txt", b"synthetic-host 4 4\n")
    submission_snapshot = record("submission-snapshot", submission)
    capture = record("capture-execution", {"schema_version": 2, "kind": "ns_exo_native_allocation_query",
                     "command": ["/usr/bin/djob", "-ll", "-J", job], "exit_code": 0,
                     "owned_cleanup": {"passed": True, "remaining_running": [], "tracking_errors": []}})
    native = full(record("native-observation", {"schema_version": 2, "kind": "ns_exo_native_allocation_observation", "job_id": job,
                            "state": "RUNNING", "exclusive": True, "resource_kind": "core", "core_per_rank": 1,
                            "ranks": p, "nodes": 1, "ranks_per_host": {host: p}, "hosts": [host], "memory_mb_per_rank": 2048,
                            "submission": submit_fp, "raw_djob": running_fp, "submission_snapshot": submission_snapshot,
                            "allocation_file_observed": allocation, "allocation_snapshot": allocation, "capture_execution": capture}))
    config = {"schema_version": 2, "kind": "ns_exo_external_cpu_library_probe_config", "witness_protocol": tool.PROTOCOL,
              "isolation_policy": contract["isolation_policy"], "ranks": p, "nodes": 1, "scheduler_job_id": job,
              "ucx_tls": "tcp,sm,self", "observation_only": observation, "expected_cpu_class": None if observation else cls,
              "source_fingerprints": sources, "libraries": libs, "app_commit": "a" * 40,
              "inputs": {"profile": profile, "loader_review": review, "build_receipt": build, "app_executable": app,
                         "native_submission": full(submit_fp), "native_observation": native},
              "petsc_soname": "libpetsc.so.3.23", "petsc_ldd_path": "/synthetic/libpetsc.so.3.23"}
    if expected is not None:
        config["inputs"]["expected_cpu_class"] = full(expected)
    native_request = None
    external_artifacts = {}
    if external_mode:
        namespace = "runs/probe/native-allocation/"
        config.update(native_capture_mode=tool.external.MODE, native_wait_seconds=90, requested_native_submission=submit_fp["path"],
                      project=str(root), output=str(root / "runs/probe"))
        config["inputs"].pop("native_submission"); config["inputs"].pop("native_observation")
        config["inputs"]["worker_python"] = {"path": "/usr/bin/python3.9", "resolved_path": "/usr/bin/python3.9", "bytes": 100, "sha256": "e" * 64}
        intent = copy.deepcopy(config)
        native_submit = record(namespace + "submission", submission, "external-submission-snapshot")
        native_alloc_path = root / namespace / "allocation.txt"
        native_alloc_path.write_bytes(b"synthetic-host 4 4\n")
        native_alloc = {**audit.fingerprint(native_alloc_path), "resolved_path": str(native_alloc_path.resolve())}
        request = {"schema_version": 2, "kind": "ns_exo_external_native_observation_request", "capture_mode": tool.external.MODE,
                   "witness_protocol": tool.PROTOCOL, "scheduler_job_id": job, "ranks": p, "nodes": 1,
                   "request_nonce": "0123456789abcdef" * 2, "created_ns": 999999999999,
                   "requested_native_submission": submit_fp["path"], "submission": full(submit_fp), "submission_snapshot": native_submit,
                   "allocation_file_observed": native_alloc, "allocation_snapshot": native_alloc,
                   "source_intent": intent, "source_intent_sha256": tool.external.signature(intent), "expected_observer_cli": actual_cli}
        native_request = record(namespace + "request", request, "external-request")
        running["data"]["successData"][0]["user"] = "nsls_chenrl"
        native_raw = record(namespace + "native.stdout", running, "external-running", json_suffix=False)
        observer = {"host": "login-test", "pid": 1234, "user": "nsls_chenrl", "uid": 1001,
                    "source": sources["runtime_probe_observer.py"], "cli": actual_cli}
        query = {"schema_version": 2, "kind": "ns_exo_native_allocation_query", "capture_mode": tool.external.MODE,
                 "command": [actual_cli["path"], "-ll", "-J", job], "passed": True, "exit_code": 0,
                 "owned_cleanup": {"passed": True, "remaining_running": [], "tracking_errors": []},
                 "request": full(native_request), "request_nonce": request["request_nonce"], "request_created_ns": request["created_ns"],
                 "source_intent_sha256": request["source_intent_sha256"], "observer": observer, "started_ns": 1, "finished_ns": 2}
        native_capture = record(namespace + "capture-execution", query, "external-query")
        native_value = {"schema_version": 2, "kind": "ns_exo_native_allocation_observation", "passed": True,
                        "capture_mode": tool.external.MODE, "job_id": job, "state": "RUNNING", "exclusive": True,
                        "resource_kind": "core", "core_per_rank": 1, "ranks": p, "nodes": 1, "ranks_per_host": {host: p}, "hosts": [host], "memory_mb_per_rank": 2048,
                        "submission": full(submit_fp), "submission_snapshot": native_submit, "raw_djob": native_raw,
                        "allocation_file_observed": native_alloc, "allocation_snapshot": native_alloc, "capture_execution": native_capture,
                        "request": full(native_request), "request_nonce": request["request_nonce"], "request_created_ns": request["created_ns"],
                        "source_intent_sha256": request["source_intent_sha256"], "observer": observer, "collected_ns": 3,
                        "source_input_scope": {"shared_inputs_verified": sorted(key for key in intent["inputs"] if key != "worker_python"),
                                               "compute_local_not_rehashed": {"worker_python": intent["inputs"]["worker_python"]}}}
        if sdk004 and "affResource" not in audit.read(Path(native_raw["path"]))["data"]["successData"][0]["resGroups"][0]["resReq"]:
            native_value["core_request_evidence_source"] = "running_native_affinity_request_and_actual_allocation"
        native = full(record(namespace + "observation", native_value, "external-response"))
        config["inputs"].update(native_submission=full(submit_fp), native_observation=native, native_request=full(native_request))
        external_artifacts = {"native-allocation/request.json": native_request, "native-allocation/observation.json": native,
                              "native-allocation/capture-execution.json": native_capture, "native-allocation/native.stdout": native_raw,
                              "native-allocation/submission.json": native_submit, "native-allocation/allocation.txt": native_alloc}
    cfg_fp = record("config", config)
    def process(cpu):
        return {"status_masks": {"Cpus_allowed_list": str(cpu), "Mems_allowed_list": "0"}, "cgroup": "0::/job_" + job,
                "cpuset_files": {} if unknown_mask else {"/job/cpuset.cpus.effective": "0-3"},
                "read_errors": {"/sys/cpuset": "EACCES"} if unknown_mask else {}}
    def launch(stage, base_pid, start):
        ranks = [{"rank": rank, "local_rank": None, "host": host, "pid": base_pid + rank, "cpus": [rank],
                  "scheduler_job_id": job, "mpi_rank_environment": {"PMIX_RANK": str(rank)},
                  "topology": [{"cpu": rank, "socket": 0, "core": rank}], "process_context": process(rank),
                  "transport_environment": {"schema_version": 1, "stage": "after_launcher_before_exec", "values": {"UCX_TLS": "tcp,sm,self"}}} for rank in range(p)]
        return {"schema_version": 1, "passed": True, "status": "passed", "launcher_exit": 0, "process_manager": "drun-pmix", "actual_ranks": p, "requested_ranks": p,
                "hosts": [host], "started_ns": start, "finished_ns": start + 30,
                "binding_check": {"passed": True, "physical_cores_unique": True}, "transport_environment_check": {"passed": True},
                "scheduler": {"kind": "donau", "job_id": job, "allocation_sha256": allocation["sha256"]}, "scheduler_containment": {"all_observed_ranks_in_job_cgroup": True},
                "rank_records": ranks,
                "runtime_rank_records": [{"rank": rank, "host": host, "process_context": process(rank),
                                           "samples": [{"cpus": [rank], "time_ns": start + 5, "topology": [{"cpu": rank, "socket": 0, "core": rank}]}]} for rank in range(p)]}
    probe_launch = launch("probe-launch", 9000, 100)
    probe_launch_fp = record("probe-launch", probe_launch)
    main_launch = launch("main-launch", 10000, 200)
    main_fp = record("solver/launch-evidence", main_launch, "main-launch")
    main_launch = audit.read(main_fp["path"])
    election = {"schema_version": 2, "kind": "ns_exo_runtime_probe_host_election", "witness_protocol": tool.PROTOCOL,
                "rank": 2, "host": host, "pid": 9002, "config_sha256": cfg_fp["sha256"]}
    election_fp = record("worker-records/election-host", election, "election")
    rank_refs = []
    workers = []
    for rank in range(p):
        row = {"schema_version": 2, "kind": "ns_exo_runtime_probe_rank", "witness_protocol": tool.PROTOCOL,
               "passed": True, "rank": rank, "local_rank": None, "host": host, "pid": 9000 + rank,
               "rank_environment": {"PMIX_RANK": rank}, "local_rank_environment": {},
               "cpus": [rank], "cpus_after": [rank], "process_context": process(rank),
               "config_sha256": cfg_fp["sha256"], "config_after_sha256": cfg_fp["sha256"],
               "source_before": sources, "source_after": sources,
               "inputs_before": {"profile": profile, "loader_review": review, "native_submission": full(submit_fp), "native_observation": native},
               "inputs_after": {"profile": profile, "loader_review": review, "native_submission": full(submit_fp), "native_observation": native}, "ld_library_path": "/synthetic/kml/gcc",
               "election_won": rank == 2, "election_path": election_fp["path"], "transport_environment": {"UCX_TLS": "tcp,sm,self"},
               "cpu_records": [{"cpu": rank, "raw": {key: " ".join(cls[key]) if key == "features" else cls[key] for key in tool.CPU_KEYS}, "class": cls}]}
        if native_request is not None:
            row["inputs_before"]["native_request"] = full(native_request)
            row["inputs_after"]["native_request"] = full(native_request)
        rank_refs.append(record("worker-records/rank-%06d" % rank, row, "worker")); workers.append(row)
    witness = {"schema_version": 2, "kind": "ns_exo_runtime_probe_host_witness", "witness_protocol": tool.PROTOCOL,
               "passed": True, "rank": 2, "local_rank": None, "host": host, "pid": 9002, "config_sha256": cfg_fp["sha256"],
               "election": election_fp, "ld_library_path": "/synthetic/kml/gcc", "libraries": libs,
               "profile_before": profile, "profile_after": profile, "app_before": app, "app_after": app,
               "ldd": {"exit_code": 0, "stdout": "\n".join(name + " => " + fp["path"] for name, fp in libs.items()) + "\nlibpetsc.so.3.23 => /synthetic/libpetsc.so.3.23"}}
    witness_fp = record("worker-records/host-host", witness, "witness")
    artifacts = {"config.json": cfg_fp, "launch/launch-evidence.json": probe_launch_fp,
                 "worker-records/election-host.json": election_fp, "worker-records/host-host.json": witness_fp,
                 **{"worker-records/rank-%06d.json" % r: fp for r, fp in enumerate(rank_refs)}}
    artifacts.update(external_artifacts)
    result = {"schema_version": 2, "kind": "ns_exo_external_cpu_library_probe", "witness_protocol": tool.PROTOCOL,
              "passed": True, "hardware_observed": True, "source_inputs_unchanged": True,
              "execution": {"passed": True, "exit_code": 0, "owned_cleanup": {"passed": True, "remaining_running": [], "tracking_errors": []}},
              "source_after": sources, "inputs_after": config["inputs"], "errors": [], "library_errors": [], "cpuset_errors": [],
              "cpu_class_status": "homogeneous", "homogeneous_hardware": True, "runtime_libraries_match": True,
              "kernel_cpuset": {"status": "unknown_unreadable" if unknown_mask else "observed_consistent",
                                "ranks": {str(r): {"status": "unknown_unreadable" if unknown_mask else "observed_consistent", "contradictions": []} for r in range(p)}},
              "rank_count": p, "hosts": [host], "ranks_per_host": {host: p}, "observed_cpu_classes": {tool.signature(cls): cls}, "expected_cpu_class_matches": not observation,
              "isolation_evidence": {"policy": contract["isolation_policy"], "passed": True},
              "hardware_qualification_passed": not observation, "artifacts": artifacts}
    probe_fp = record("result", result, "probe-result")
    closure = {"schema_version": 2, "kind": "ns_exo_runtime_profile_bootstrap_closure", "passed": True, "scheduler_job_id": job,
               "consumer_exit_code": 0, "bootstrap_exit_code": 0, "error": None, "profile_before": profile, "profile_after": profile,
               "main_launch": main_fp, "probe_result": probe_fp}
    closure_fp = record("profile-closure", closure, "closure")
    execution = {"schema_version": 1, "kind": "ns_exo_solver_runtime_execution", "scheduler_job_id": job, "main_run_directory": str(main_dir),
                 "probe_config": cfg_fp, "probe_result": probe_fp, "probe_launch": probe_launch_fp, "main_launch": main_fp,
                 "native_submission": submit_fp, "native_terminal": terminal_fp, "profile_closure": closure_fp}
    execution_fp = record("runtime-execution", execution, "execution")
    cohort = {"source_commit": "a" * 40, "binary_sha256": app["sha256"], "build_receipt_sha256": build["sha256"]}
    return contract, {"execution_path": execution_fp["path"]}, main_launch, main_dir, cohort


def replay_sdk001(index_path):
    """Re-read the failed real observation, without rewriting its evidence."""
    index = audit.read(index_path)
    assert isinstance(index, list) and len(index) == 18
    captured = {}
    for row in index:
        relative = Path(row["relative_path"])
        assert not relative.is_absolute() and ".." not in relative.parts and row["bytes"] <= tool.MAX_FILE_BYTES
        path = index_path.parent / relative
        assert tool.content(audit.fingerprint(path), row)
        captured[row["relative_path"]] = (path, row)
    def selected(suffix):
        matches = [(p, r) for name, (p, r) in captured.items() if name.endswith(suffix)]
        assert len(matches) == 1
        return audit.read(matches[0][0]), matches[0][1]
    config, cfg_fp = selected("p4-observe-001/config.json")
    result, result_fp = selected("p4-observe-001/result.json")
    launch, launch_fp = selected("p4-observe-001/launch/launch-evidence.json")
    native, native_fp = selected("root-observation-001/native.stdout")
    assert config["schema_version"] == result["schema_version"] == 1 and result["passed"] is False
    assert result.get("hardware_observed") is False and result.get("hardware_qualification_passed") is False
    assert launch["actual_ranks"] == 4 and {r["rank"] for r in launch["rank_records"]} == set(range(4))
    original = {r["pid"]: r for r in launch["rank_records"]}
    for row in launch["rank_records"]:
        tool.global_rank_environment(row["mpi_rank_environment"], row["rank"])
        assert row.get("local_rank") is None
    startup = [audit.read(p) for name, (p, _) in captured.items() if "/worker-records/startup-" in name]
    assert len(startup) == 4 and {r["pid"] for r in startup} == set(original)
    assert all(r["passed"] is False and r["error"] == "ValueError: missing or conflicting rank variables: {}" for r in startup)
    assert not any("/worker-records/rank-" in name or "/worker-records/host-" in name for name in captured)
    actual = native["data"]["successData"][0]
    assert str(actual["jobId"]) == "2186117" and actual["state"] == "FAILED" and actual["jobExitCode"] == 2
    try:
        tool.recheck_probe(config, result, launch, [], [], [], {}, None, {}, None)
        raise AssertionError("Old unobserved SDK001 hardware was accepted")
    except ValueError as error:
        assert "Unsupported actual probe schema/protocol" in str(error)
    assert all(tool.content(audit.fingerprint(path), reference) for path, reference in captured.values())
    return {"scope": "real failed SDK001 observation replay; not a new probe, CPU/library witness or PDE test",
            "actual_job_id": "2186117", "native_state": actual["state"], "original_probe_passed": False,
            "hardware_qualified": False, "schema2_contract_refused": True, "actual_global_ranks": 4,
            "actual_startup_failures": 4, "local_rank_known": False, "no_cpu_or_host_library_witness": True,
            "original_files_unchanged": True, "index": audit.fingerprint(index_path),
            "proofs": {"config": cfg_fp, "result": result_fp, "launch": launch_fp, "native": native_fp}}


def replay_main_binding(index_path):
    original, selected = audit.read(index_path), []
    for reference in original:
        remote = reference["remote_path"]
        if not remote.endswith("/launch-evidence.json") or "-006-solvers/" not in remote:
            continue
        assert Path(remote).parent.name in {"mesh-cache", "frozen-cache", "frozen-exodus"}
        path = Path(reference["archive_path"])
        assert tool.content(audit.fingerprint(path), reference) and path.stat().st_size <= tool.MAX_FILE_BYTES
        value = audit.read(path)
        rows = tool.launch_rows(value, 4, value["hosts"], "2185842", "tcp,sm,self")
        assert len(rows) == 4 and tool.content(audit.fingerprint(path), reference)
        selected.append(reference)
    assert len(selected) == 3
    return {"scope": "existing C6 three real public solver launcher/runtime-sample schema replay; no CPU class/library/performance qualification inferred",
            "actual_compute_execution_started_by_this_audit": False, "main_bindings_accepted": 3, "hardware_qualified_by_this_replay": False,
            "index": audit.fingerprint(index_path), "proofs": selected}


def frozen_actual_source_check():
    """Read the real reviewed source AST; never import/execute fixture code."""
    root = ROOT / "verify/fixtures/runtime-probe-sdk002"
    for name, sha in tool.REVIEWED_PROBE_FILES.items():
        assert audit.fingerprint(root / (name + ".txt"))["sha256"] == sha
    tree = ast.parse((root / "runtime_probe_policy.py.txt").read_text())
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "capture_native")
    assignments = [node for node in ast.walk(function) if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "execution" for t in node.targets)]
    assert len(assignments) == 1 and isinstance(assignments[0].value, ast.Dict)
    values = {key.value: value for key, value in zip(assignments[0].value.keys, assignments[0].value.values) if isinstance(key, ast.Constant)}
    assert isinstance(values["schema_version"], ast.Constant) and values["schema_version"].value == 2
    assert isinstance(values["kind"], ast.Constant) and values["kind"].value == "ns_exo_native_allocation_query"
    return {"name": "actual-frozen-CFD-query-schema-and-kind-not-mock-only", "passed": True,
            "source": audit.fingerprint(root / "runtime_probe_policy.py.txt"), "fixture_code_executed": False}


def replay_sdk002_observation(index_path):
    """Recompute the closed actual observation, without accepting main/PDE."""
    references = audit.read(index_path)
    resolver, evidence = audit.Resolver([index_path]), None
    evidence = tool.Evidence(audit, resolver)
    def reference(suffix):
        selected = [row for row in references if row["remote_path"].endswith(suffix)]
        assert len(selected) == 1
        return {"path": selected[0]["remote_path"], "bytes": selected[0]["bytes"], "sha256": selected[0]["sha256"]}
    cfg_fp, result_fp, launch_fp = [reference(suffix) for suffix in
        ("p4-observe-004/config.json", "p4-observe-004/result.json", "p4-observe-004/launch/launch-evidence.json")]
    config, original, launch = [evidence.json(ref) for ref in (cfg_fp, result_fp, launch_fp)]
    contract = {"schema_version": 1, "kind": "ns_exo_final_runtime_contract", "mode": "observation_only", "probe_schema_version": 2,
                "witness_protocol": tool.PROTOCOL, "isolation_policy": "kernel_effective_cpuset_v1", "UCX_TLS": "tcp,sm,self", "threads_per_rank": 1,
                "profile": config["inputs"]["profile"], "loader_review": config["inputs"]["loader_review"], "expected_cpu_class": None,
                "probe_source_fingerprints": config["source_fingerprints"]}
    expected, review = tool.validate_contract(contract, evidence)
    ranks, witnesses, elections = [], [], []
    for name, fp in original["artifacts"].items():
        if name.startswith("worker-records/") and name.endswith(".json"):
            value = evidence.json(fp)
            if Path(name).name.startswith("rank-"): ranks.append(value)
            elif Path(name).name.startswith("host-"): witnesses.append(value)
            elif Path(name).name.startswith("election-"): elections.append({"record": value, "fingerprint": fp})
    config["config_sha256"] = cfg_fp["sha256"]
    observed = tool.recheck_probe(config, original, launch, ranks, witnesses, elections, contract, expected, review, evidence)
    frozen = audit.read(ROOT / "experiments/ddconf/plans/large-stabmetric-v1-first-pass.json")["frozen_application"]
    build = evidence.json(config["inputs"]["build_receipt"])
    assert config["app_commit"] == frozen["source_commit"] and config["inputs"]["app_executable"]["sha256"] == frozen["binary_sha256"]
    assert config["inputs"]["build_receipt"]["sha256"] == frozen["build_receipt_sha256"]
    assert build["source_files"]["sha256"] == frozen["numerical_source_sha256"] and build["dependencies"]["actual_libpetsc"]["sha256"] == frozen["actual_libpetsc_sha256"]
    assert observed["ranks"] == 4 and observed["nodes"] == 1 and observed["homogeneous"] and not observed["expected_matches"]
    assert observed["kernel_cpuset_status"] == "unknown_unreadable" and original["isolation_evidence"]["passed"] is False and original["hardware_qualification_passed"] is False
    terminal_ref = reference("runtime-hardware-p4-004/root-observation-001/native.stdout")
    terminal = evidence.json(terminal_ref)["data"]["successData"][0]
    assert str(terminal["jobId"]) == config["scheduler_job_id"] == "2186251" and terminal["state"] == "SUCCEEDED" and terminal["exitCode"] == terminal["jobExitCode"] == 0
    assert terminal["taskExecNodes"] == observed["hosts"][0]
    assert evidence.unchanged()
    return {"scope": "real SDK002/2186251 CPU/seven-library/election observation; no main solver, native-policy or performance qualification",
            "passed": True, "actual_job_id": "2186251", "native_terminal_succeeded": True, "original_probe_passed": True,
            "raw_probe_recomputed": True, "homogeneous_cpu_fields": True, "observed_cpu_classes": observed["classes"],
            "kernel_cpuset_status": "unknown_unreadable", "isolation_passed": False, "performance_qualified": False,
            "main_cpu_coverage_observed": False, "new_processes_started": 0, "PDE_executions": 0,
            "application_cohort": frozen, "small_files_read": len(evidence.seen), "small_bytes_read": evidence.total,
            "original_evidence_unchanged": True, "index": audit.fingerprint(index_path),
            "proofs": {"config": cfg_fp, "result": result_fp, "launch": launch_fp, "native_terminal": terminal_ref}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sdk001-failed-index", type=Path)
    parser.add_argument("--real-c6-launch-index", type=Path)
    parser.add_argument("--sdk002-observation-index", type=Path)
    args = parser.parse_args()
    assert not args.output.exists()
    checks = []
    checks.append(frozen_actual_source_check())
    with tempfile.TemporaryDirectory(prefix="runtime-audit-synthetic-") as temporary:
        base = Path(temporary)
        def check(name, mutate=lambda s, d: None, passed=False, qualified=False, **kw):
            contract, entry, launch, directory, cohort = fixture(base / name, mutate, **kw)
            result = tool.audit_runtime(audit, audit.Resolver(), contract, entry, launch, directory, cohort)
            assert result["passed"] is passed and result["performance_qualified"] is qualified, (name, result)
            checks.append({"name": name, "passed": True, "accepted": result["passed"], "performance_qualified": result["performance_qualified"], "errors": result["errors"]})
            return result
        check("schema2-native-election-null-local-rank-positive", passed=True, qualified=True)
        check("interior-double-separator-petsc-spelling-only", lambda stage, d:
              d["ldd"].update(stdout=d["ldd"]["stdout"].replace("/synthetic/libpetsc", "/synthetic//libpetsc")) if stage == "witness" else None,
              passed=True, qualified=True)
        check("interior-double-separator-kml-spelling-content-still-checked", lambda stage, d:
              d["ldd"].update(stdout=d["ldd"]["stdout"].replace("/kml/gcc/", "/kml//gcc/")) if stage == "witness" else None,
              passed=True, qualified=True)
        check("native-exclusive-unknown-kernel-separate", passed=True, qualified=True, unknown_mask=True)
        observed = check("observation-only-has-no-timing-qualification", passed=True, observation=True)
        def modify(stage, operation):
            return lambda where, value: operation(value) if where == stage else None
        controls = [
            ("old-schema1-refused", "config", lambda d: d.update(schema_version=1)),
            ("wrong-witness-protocol", "config", lambda d: d.update(witness_protocol="guess-local-zero")),
            ("different-probe-job", "config", lambda d: d.update(scheduler_job_id="99999")),
            ("wrong-probe-source", "config", lambda d: d["source_fingerprints"].update(extra=d["source_fingerprints"]["runtime_probe.py"])),
            ("profile-drift", "config", lambda d: d["inputs"]["profile"].update(sha256="0" * 64)),
            ("bad-worker-pid", "worker", lambda d: d.update(pid=5) if d["rank"] == 1 else None),
            ("conflicting-local-rank", "worker", lambda d: d.update(local_rank=0)),
            ("worker-source-drift", "worker", lambda d: d.update(source_after={})),
            ("worker-moved-cpu", "worker", lambda d: d.update(cpus_after=[99])),
            ("forged-cpu-class", "worker", lambda d: d["cpu_records"][0].update(raw={**d["cpu_records"][0]["raw"], "part": "0xd22"})),
            ("known-mask-contradiction", "worker", lambda d: d["process_context"].update(cpuset_files={"/x/cpuset.cpus.effective": "99"})),
            ("same-host-loader-environment-differs", "worker", lambda d: d.update(ld_library_path="/changed") if d["rank"] == 0 else None),
            ("bad-election-owner", "election", lambda d: d.update(rank=0)),
            ("wrong-election-pid", "election", lambda d: d.update(pid=2)),
            ("fake-library-content", "witness", lambda d: d["libraries"][sorted(tool.KML_NAMES)[0]].update(sha256="0" * 64)),
            ("wrong-library-loader-path", "witness", lambda d: d["ldd"].update(stdout=d["ldd"]["stdout"].replace("/synthetic/kml/gcc/", "/wrong/"))),
            ("wrong-petsc-loader-prefix", "witness", lambda d: d["ldd"].update(stdout=d["ldd"]["stdout"].replace("/synthetic/libpetsc", "/different/libpetsc"))),
            ("wrong-petsc-soname", "witness", lambda d: d["ldd"].update(stdout=d["ldd"]["stdout"].replace("libpetsc.so.3.23 =>", "libpetsc.so.3.24 =>"))),
            ("loader-parent-component-not-a-spelling-alias", "witness", lambda d: d["ldd"].update(stdout=d["ldd"]["stdout"].replace("/synthetic/libpetsc", "/synthetic/sub/../libpetsc"))),
            ("loader-dot-component-not-a-spelling-alias", "witness", lambda d: d["ldd"].update(stdout=d["ldd"]["stdout"].replace("/synthetic/libpetsc", "/synthetic/./libpetsc"))),
            ("loader-double-root-not-a-spelling-alias", "witness", lambda d: d["ldd"].update(stdout=d["ldd"]["stdout"].replace("/synthetic/libpetsc", "//synthetic/libpetsc"))),
            ("loader-relative-path-refused", "config", lambda d: d.update(petsc_ldd_path="synthetic/libpetsc.so.3.23")),
            ("kml-double-separator-wrong-sha-still-refused", "witness", lambda d: (d["ldd"].update(stdout=d["ldd"]["stdout"].replace("/kml/gcc/", "/kml//gcc/")), d["libraries"][sorted(tool.KML_NAMES)[0]].update(sha256="0" * 64))),
            ("kml-double-separator-wrong-bytes-still-refused", "witness", lambda d: (d["ldd"].update(stdout=d["ldd"]["stdout"].replace("/kml/gcc/", "/kml//gcc/")), d["libraries"][sorted(tool.KML_NAMES)[0]].update(bytes=99))),
            ("kml-double-separator-wrong-resolved-path-refused", "witness", lambda d: (d["ldd"].update(stdout=d["ldd"]["stdout"].replace("/kml/gcc/", "/kml//gcc/")), d["libraries"][sorted(tool.KML_NAMES)[0]].update(resolved_path="/different/library"))),
            ("kml-missing-real-file-path-refused", "witness", lambda d: d["libraries"][sorted(tool.KML_NAMES)[0]].pop("resolved_path")),
            ("kml-content-record-raw-path-disagrees-refused", "witness", lambda d: d["libraries"][sorted(tool.KML_NAMES)[0]].update(path="/different/library")),
            ("missing-seven-libraries", "witness", lambda d: d.update(libraries={})),
            ("probe-cleanup-incomplete", "probe-result", lambda d: d["execution"].update(owned_cleanup={"passed": False})),
            ("different-main-job", "main-launch", lambda d: d["scheduler"].update(job_id="99999")),
            ("missing-main-runtime-sample", "main-launch", lambda d: d["runtime_rank_records"].pop()),
            ("main-runtime-migrated", "main-launch", lambda d: d["runtime_rank_records"][0]["samples"][0].update(cpus=[9])),
            ("main-probe-cpu-not-covered", "main-launch", lambda d: d["rank_records"][0]["topology"][0].update(socket=9)),
            ("native-not-exclusive", "submission", lambda d: d.update(exclusive=False)),
            ("native-literal-resource-cpu-instead-core", "submission", lambda d: d["submission_command"].__setitem__(d["submission_command"].index("core=1,mem=2048MB"), "cpu=1,mem=2048MB")),
            ("native-final-failed", "terminal", lambda d: d["data"]["successData"][0].update(state="FAILED", jobExitCode=1)),
            ("native-wrong-job", "terminal", lambda d: d["data"]["successData"][0].update(jobId="99999")),
            ("closure-old-no-job-binding", "closure", lambda d: d.update(schema_version=1)),
            ("closure-other-job", "closure", lambda d: d.update(scheduler_job_id="99999")),
            ("closure-profile-changed", "closure", lambda d: d.update(profile_after={**d["profile_after"], "sha256": "0" * 64})),
            ("runtime-execution-other-directory", "execution", lambda d: d.update(main_run_directory="/other/run")),
        ]
        for name, stage, operation in controls:
            check(name, modify(stage, operation))
        for name, stage, operation in (
            ("native-snapshot-wrong-job", "native-observation", lambda d: d.update(job_id="99999")),
            ("native-snapshot-wrong-class-of-resource", "native-observation", lambda d: d.update(resource_kind="cpu")),
            ("native-snapshot-other-host", "native-observation", lambda d: d.update(hosts=["foreign-host"])),
            ("native-capture-command-wrong-job", "capture-execution", lambda d: d["command"].__setitem__(-1, "99999")),
            ("native-capture-owned-child-remains", "capture-execution", lambda d: d.update(owned_cleanup={"passed": False})),
            ("native-running-snapshot-is-not-running", "native-running", lambda d: d["data"]["successData"][0].update(state="PENDING")),
            ("native-kernel-configured-mask-contradiction", "worker", lambda d: d["process_context"].update(cpuset_files={"/x/cpuset.cpus": "99"})),
        ):
            check(name, modify(stage, operation), unknown_mask=True)
        # An observation remains usable numerical evidence but never contributes
        # a time ratio or repeated-timing pool in the old compare interface.
        row = {"path": "synthetic", "passed": True, "phase": "linear", "mesh": {"fine_cells": "1", "fine_dofs": "4"},
               "provenance": {"identity": {"synthetic": True}}, "configuration": {}, "system": {"t": "0", "shift": "1", "rhs_norm": "2"},
               "runtime": {"status": "known", "transport_sha256": "a", "actual_hosts_count": 1, "actual_ranks": 4, "ranks_per_host_shape": [4], "fingerprint_sha256": "a"},
               "coarse_workload": {"cells": 0, "dofs": 0, "counts_kind": "none", "geometry": {"identity": "no-coarse-space"}},
               "timing": {"complete_phase_seconds": 1}, "runtime_contract": observed}
        comparison = audit.compare_runs(row, copy.deepcopy(row))
        assert comparison["both_runs_passed"] is True and comparison["policy_level_observed_time_ratio"] is None and not comparison["timing_repeat_pooling_allowed"]
        checks.append({"name": "observation-retains-numerical-acceptance-no-ratio", "passed": True})
        # Exercise the opt-in batch wiring. The numerical audit is explicitly
        # mocked here; actual small numerical replay uses the existing suite.
        for mode in ("require_performance", "observation_only"):
            contract, entry, launch, directory, cohort = fixture(base / ("batch-" + mode), observation=mode == "observation_only")
            common = {**cohort, "numerical_source_sha256": "d" * 64, "manifest_sha256": "e" * 64,
                      "final_admission_sha256": "f" * 64, "actual_libpetsc_sha256": "1" * 64, "mesh_format": "petsc_hdf5"}
            labels = {"case": "synthetic", "method": "ras", "phase": "linear", "profile": "controlled", "role": "validation", "ranks": 4, "threads_per_rank": 1}
            row = {"path": str(directory), "passed": True, "errors": [], "case": "synthetic", "method": "ras", "phase": "linear", "role": "validation",
                   "actual_launch": {"ranks": 4}, "configuration": {"profile": "controlled"}, "requested": {"threads_per_rank": 1},
                   "provenance": {"identity": {**{key: val for key, val in common.items() if key != "actual_libpetsc_sha256"},
                                               "libraries": {"actual_libpetsc": {"sha256": "1" * 64}}}},
                   "runtime": {"status": "known", "ranks_per_host_shape": [4]}, "transfer_diagnostics": {"complete": True},
                   "solver_observations": {"source_inferred": {"status": "reviewed_source"}}, "levels": {"linear_passed": True}}
            plan = {"schema_version": 1, "kind": "ns_exo_large_run_audit_plan", "expected_cohort": common, "scaling_layouts": ["4:1x4"],
                    "runtime_contract": contract, "runs": [{"id": "synthetic", "directory": str(directory), "expected": labels, "runtime_evidence": entry}]}
            plan_path = base / ("batch-plan-" + mode + ".json")
            save(plan_path, plan)
            with mock.patch.object(audit, "audit_run", side_effect=lambda *args: copy.deepcopy(row)):
                report = batch.audit_plan(plan_path)
            assert report["passed"] and report["runs"][0]["numerical_and_original_evidence_acceptance"]
            assert report["runs"][0]["timing_qualified"] is (mode == "require_performance")
            checks.append({"name": "batch-mocked-numeric-" + mode, "passed": True})
            plan["runs"][0]["runtime_evidence"]["execution_path"] = str(directory / "not-executed.json")
            save(plan_path, plan)
            with mock.patch.object(audit, "audit_run", side_effect=lambda *args: copy.deepcopy(row)):
                failed = batch.audit_plan(plan_path)
            assert not failed["passed"] and failed["runs"][0]["numerical_and_original_evidence_acceptance"] and not failed["runs"][0]["timing_qualified"]
            assert failed["runs"][0]["classification"] == "runtime_hardware_or_library_contract_failure"
            checks.append({"name": "batch-runtime-missing-keeps-original-numeric-acceptance-" + mode, "passed": True})
    actual_failure = replay_sdk001(args.sdk001_failed_index) if args.sdk001_failed_index else None
    actual_launch = replay_main_binding(args.real_c6_launch_index) if args.real_c6_launch_index else None
    actual_sdk002 = replay_sdk002_observation(args.sdk002_observation_index) if args.sdk002_observation_index else None
    save(args.output, {"schema_version": 1, "kind": "ns_exo_strict_runtime_audit_synthetic_fixture", "passed": True,
                       "scope": "small fabricated metadata/parser counterexamples; zero actual hardware, MPI or PDE qualification",
                       "checks": checks, "actual_compute_execution": False, "prior_actual_failure_replay": actual_failure, "prior_actual_main_launch_replay": actual_launch,
                       "prior_actual_sdk002_observation_replay": actual_sdk002,
                       "sources": [audit.fingerprint(Path(__file__)), audit.fingerprint(Path(tool.__file__))]})
    print("PASS %d bounded strict runtime checks; no compute execution" % len(checks))


if __name__ == "__main__":
    main()
