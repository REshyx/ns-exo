"""Pure post-audit of the explicit login-side native-observer handshake.

No CLI, process, MPI, node-local interpreter, executable or library is read or
executed here. The caller supplies a bounded, fingerprint-checking Evidence.
"""
import copy
import hashlib
import json
from pathlib import Path, PurePosixPath
import re

MODE = "external_login_observer_v1"
PROTOCOL = "host-exclusive-election-v1"
CLI_BYTES = 5805072
CLI_SHA256 = "0a8a14fdfb418b5917610a57fb1870aa77ff0053c38f00f8f2850dd8daf07af5"
NATIVE_INPUTS = {"native_submission", "native_observation", "native_request"}


def require(value, message):
    if not value:
        raise ValueError(message)


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def signature(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def same(left, right):
    return isinstance(left, dict) and isinstance(right, dict) and all(key in left and key in right and left[key] == right[key] for key in ("bytes", "sha256"))


def identity(left, right):
    return same(left, right) and left.get("resolved_path", left.get("path")) == right.get("resolved_path", right.get("path"))


def absolute(value):
    require(isinstance(value, str) and value, "External observer has an absent path")
    path = PurePosixPath(value) if PurePosixPath(value).is_absolute() else Path(value)
    require(path.is_absolute() and ".." not in path.parts, "External observer path is not absolute/canonical")
    return path


def descriptor(value):
    require(isinstance(value, dict) and type(value.get("bytes")) is int and value["bytes"] > 0 and
            isinstance(value.get("sha256"), str) and re.fullmatch(r"[0-9a-f]{64}", value["sha256"]), "Incomplete external observer file descriptor")
    absolute(value.get("path")); absolute(value.get("resolved_path"))


def validate_contract_fields(contract, sources, evidence):
    require(contract.get("native_capture_mode") == MODE and contract.get("isolation_policy") == "native_exclusive_allocation_v1",
            "External observer must be explicitly paired with native-exclusive policy")
    require(contract.get("native_wait_seconds") == 90, "This reviewed external wait budget is 90 seconds")
    source, cli = contract.get("observer_source"), contract.get("observer_cli")
    descriptor(source); descriptor(cli)
    require(identity(source, sources.get("runtime_probe_observer.py")), "External observer source is outside the selected immutable SDK")
    evidence.bytes(source)
    require(cli["bytes"] == CLI_BYTES and cli["sha256"] == CLI_SHA256, "Unreviewed login CLI content identity")
    require(PurePosixPath(cli["path"]).name == "djob", "External observer did not declare the native CLI")
    require(isinstance(contract.get("expected_native_user"), str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}", contract["expected_native_user"]),
            "New external mode requires an explicitly expected native account")


def validate(contract, config, execution, observation, capture, raw_native, evidence):
    """Rebuild the pre-native intent and bind request, response and query.

    Native raw resource facts and main CPU coverage are independently rechecked
    by the parent verifier. Cross-host clocks are not assumed synchronized.
    """
    require(config.get("native_capture_mode") == contract.get("native_capture_mode") == MODE and
            config.get("isolation_policy") == "native_exclusive_allocation_v1" and config.get("native_wait_seconds") == 90,
            "Actual external capture mode/policy/wait differs")
    require(observation.get("schema_version") == capture.get("schema_version") == 2 and
            observation.get("kind") == "ns_exo_native_allocation_observation" and capture.get("kind") == "ns_exo_native_allocation_query" and
            observation.get("passed") is True and capture.get("passed") is True, "Original typed external observation/query did not pass")
    request_fp = config.get("inputs", {}).get("native_request")
    request = evidence.json(request_fp)
    require(request.get("schema_version") == 2 and request.get("kind") == "ns_exo_external_native_observation_request" and
            request.get("capture_mode") == MODE and request.get("witness_protocol") == PROTOCOL, "Unknown external native request protocol")
    nonce, created = request.get("request_nonce"), request.get("created_ns")
    require(isinstance(nonce, str) and re.fullmatch(r"[0-9a-f]{32}", nonce) and type(created) is int and created > 0,
            "External native request nonce/creation event missing")
    job = config.get("scheduler_job_id")
    require(all(type(value) is int and value > 0 for value in (config.get("ranks"), config.get("nodes"), request.get("ranks"), request.get("nodes"))) and
            config["ranks"] % config["nodes"] == 0, "External request/config rank layout types are invalid")
    require(isinstance(job, str) and re.fullmatch(r"[0-9]{1,16}", job) and
            request.get("scheduler_job_id") == job and request.get("ranks") == config["ranks"] and request.get("nodes") == config["nodes"],
            "External request belongs to another job/layout")
    require(request.get("requested_native_submission") == config.get("requested_native_submission") == execution["native_submission"]["path"] and
            identity(request.get("submission"), config["inputs"]["native_submission"]) and same(request["submission"], execution["native_submission"]),
            "External request is not tied to the original own-job submission")
    project, output = absolute(config.get("project")), absolute(config.get("output"))
    require(output.is_relative_to(project / "runs"), "External request output is outside the application runs")
    namespace = output / "native-allocation"
    require(absolute(request_fp["path"]) == namespace / "request.json" and
            absolute(config["inputs"]["native_observation"]["path"]) == namespace / "observation.json", "External request/response namespace differs")
    before = copy.deepcopy(config)
    before.pop("config_sha256", None)  # post-auditor's in-memory cache only
    for name in NATIVE_INPUTS:
        before["inputs"].pop(name, None)
    intent = request.get("source_intent")
    require(isinstance(intent, dict) and canonical(before) == canonical(intent) and
            request.get("source_intent_sha256") == signature(intent), "External pre-native source intent differs from final config")
    require(intent.get("native_capture_mode") == MODE and intent.get("isolation_policy") == "native_exclusive_allocation_v1" and
            intent.get("scheduler_job_id") == job and intent.get("app_commit") == config.get("app_commit"), "External intent did not bind the reviewed own application")
    require(identity(request.get("expected_observer_cli"), contract["observer_cli"]), "Request expected another CLI")
    for key, filename in (("submission_snapshot", "submission.json"), ("allocation_snapshot", "allocation.txt")):
        require(identity(request.get(key), observation.get(key)) and absolute(request[key]["path"]) == namespace / filename,
                "External response changed a compute snapshot")
    for key, filename in (("raw_djob", "native.stdout"), ("capture_execution", "capture-execution.json")):
        require(absolute(observation[key]["path"]) == namespace / filename, "External query artifact left its request namespace")
    require(identity(request.get("allocation_file_observed"), observation.get("allocation_file_observed")), "External response changed compute-local allocation identity")
    require(observation.get("capture_mode") == capture.get("capture_mode") == MODE, "Missing explicit external response/query mode")
    for value in (observation, capture):
        require(identity(value.get("request"), request_fp) and value.get("request_nonce") == nonce and
                value.get("request_created_ns") == created and value.get("source_intent_sha256") == request["source_intent_sha256"],
                "External query/response request/nonce/intent linkage differs")
    observer = observation.get("observer")
    require(isinstance(observer, dict) and observer == capture.get("observer"), "External observer identity changed within its response")
    require(isinstance(observer.get("host"), str) and re.fullmatch(r"[A-Za-z0-9._-]{1,255}", observer["host"]) and
            type(observer.get("pid")) is int and observer["pid"] > 0 and type(observer.get("uid")) is int and observer["uid"] >= 0,
            "External observer host/PID/UID is incomplete")
    require(observer.get("user") == contract["expected_native_user"], "External observer account differs from the declaration")
    jobs = raw_native.get("data", {}).get("successData", [])
    require(len(jobs) == 1 and str(jobs[0].get("jobId")) == job and jobs[0].get("state") == "RUNNING" and
            jobs[0].get("user") == observer["user"], "Native raw query is not the observer's own RUNNING job")
    require(identity(observer.get("source"), contract["observer_source"]) and identity(observer.get("cli"), contract["observer_cli"]),
            "External observer actual source or CLI identity differs")
    require(capture.get("command") == [observer["cli"]["path"], "-ll", "-J", job], "External observer ran another native command")
    started, finished, collected = capture.get("started_ns"), capture.get("finished_ns"), observation.get("collected_ns")
    require(all(type(value) is int and value > 0 for value in (started, finished, collected)) and started <= finished <= collected,
            "Login-host query/response event order is incomplete")
    scope = observation.get("source_input_scope", {})
    require(scope.get("shared_inputs_verified") == sorted(key for key in intent["inputs"] if key != "worker_python") and
            scope.get("compute_local_not_rehashed") == {"worker_python": intent["inputs"]["worker_python"]},
            "Login observer incorrectly claims a compute-local interpreter observation")
    descriptor(intent["inputs"]["worker_python"])
    return {"capture_mode": MODE, "request": request_fp, "source_intent_sha256": request["source_intent_sha256"],
            "request_nonce": nonce, "request_created_ns": created, "observer": observer,
            "own_running_job_rechecked": True, "login_host_event_order_rechecked": True,
            "cross_host_clock_order_assumed": False, "compute_local_interpreter_rehashed_on_login": False}
