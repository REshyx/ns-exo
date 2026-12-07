"""Opt-in, read-only same-allocation hardware contract for solver timings.

This verifier reads bounded small evidence, never launches a process or hashes a
mesh, executable or library. It independently checks the probe's raw records;
the probe's passed/qualification booleans are not acceptance evidence alone.
"""
import collections
import hashlib
import importlib.util
import json
import math
from pathlib import Path, PurePosixPath
import re

_external_spec = importlib.util.spec_from_file_location("large_external_native_audit", Path(__file__).with_name("large_external_native_audit.py"))
external = importlib.util.module_from_spec(_external_spec)
_external_spec.loader.exec_module(external)

MAX_FILE_BYTES = 16 * 1024**2
MAX_TOTAL_BYTES = 256 * 1024**2
CPU_KEYS = ("implementer", "part", "variant", "architecture", "revision", "features")
RANK_KEYS = {"OMPI_COMM_WORLD_RANK", "PMI_RANK", "PMIX_RANK", "MV2_COMM_WORLD_RANK"}
LOCAL_KEYS = {"OMPI_COMM_WORLD_LOCAL_RANK", "MPI_LOCALRANKID", "PMI_LOCAL_RANK", "PMIX_LOCAL_RANK"}
PROTOCOL = "host-exclusive-election-v1"
# Source-reviewed SDK002 cfd8b7b. A caller cannot whitelist a new implementation
# merely by supplying its own fingerprints or reusing its protocol string.
REVIEWED_PROBE_FILES = {
    "runtime_probe.py": "8dd473df95c86dfc04eb30e548f1dfe5836733fcdce669f86d35e6747ec092e7",
    "runtime_probe_common.py": "ff27582f928a9daaf1e3fbd065c3bc284b9837c9695db11859bc44fd0834f1b6",
    "runtime_probe_worker.py": "229bae0b522b9eb9eab727830be6a3f201e0e9223c2043a3bf02ff2d8511d6fe",
    "runtime_probe_processes.py": "c8783666f3f634b9b59bcbeb78e7a5443a912518f4ee1ef994b083ca52bef391",
    "runtime_probe_policy.py": "bc3a422faf7d6316a5464c181172fbd186b4544f08e52fde1e316ca32202c1e8",
}
# SDK003 9510a763 includes the final 9c12b5a observer. Selecting this new
# implementation requires the explicit external mode; SDK002 is unchanged.
REVIEWED_EXTERNAL_PROBE_FILES = {
    "runtime_probe.py": "7c614be7ede68de71dab5c987120484935623bafdfb4c4ab78b9bb4d1072e108",
    "runtime_probe_common.py": "4a5fd7ef65749b50a92b9ce48ec3c5eeb4f0ed01c7a45809dcf090862c17006d",
    "runtime_probe_worker.py": "8a695945f356284e705bc331f0a63580524d6c8e3f6a29adff12e9eadac44be9",
    "runtime_probe_processes.py": "c8783666f3f634b9b59bcbeb78e7a5443a912518f4ee1ef994b083ca52bef391",
    "runtime_probe_policy.py": "c6f0082324ce5b4136d0800666f4e564be999dc10ddd2dfae9b4dd2bc09adf38",
    "runtime_probe_observer.py": "0967326146f6fef4c16069128a0c9f1b58c32233cf12d2f0d047205778cd113c",
}
REVIEWED_EXTERNAL_RUNNING_FILES = {**REVIEWED_EXTERNAL_PROBE_FILES,
    "runtime_probe_policy.py": "53aa00e668b4c19a2336c72bc6bd33e63642246060c7ad8cc12895c62ed14ea4"}
APP_SOURCE_NAMES = {"app/experiments/ddconf/platforms/launch.sh", "app/experiments/ddconf/platforms/launch.py",
                    "app/experiments/ddconf/platforms/rank_wrapper.py", "app/experiments/ddconf/platforms/runtime_affinity.py",
                    "app/experiments/ddconf/platforms/transport_env.py", "app/dawn-env.sh"}
POLICIES = {"kernel_effective_cpuset_v1", "native_exclusive_allocation_v1"}
KML_NAMES = {"libkblas.so.25.2.1", "libkservice.so.25.2.1", "libklapack.so.25.2.1", "libklapack_full.so",
             "libkscalapack.so.25.2.1", "libkscalapack_full.so", "libkm.so.25.2.1"}


def require(value, message):
    if not value:
        raise ValueError(message)


def positive_int(value):
    return type(value) is int and value > 0


def content(left, right):
    return (isinstance(left, dict) and isinstance(right, dict) and
            all(key in left and key in right and left[key] == right[key] for key in ("bytes", "sha256")))


def identity(left, right):
    return content(left, right) and left.get("resolved_path", left.get("path")) == right.get("resolved_path", right.get("path"))


def loader_path(value):
    """Collapse only redundant interior POSIX separators, without filesystem I/O.

    SDK004 already applies normpath to its host PETSc ldd comparison. The
    independent consumer permits the narrower spelling difference observed in
    2191858: /prefix//lib and /prefix/lib. This never resolves a symlink or uses
    the auditor machine to invent the historical compute host's file identity.
    Dot components, relative paths and the implementation-defined // root are
    outside this equivalence. Content/real-file witnesses remain separate.
    """
    require(isinstance(value, str) and 1 < len(value) <= 4096 and value.startswith("/") and
            not value.startswith("//") and not value.endswith("/") and
            not any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value), "Invalid absolute loader file path")
    parts = value.split("/")
    require(not {".", ".."}.intersection(parts), "Dot components are not loader spelling equivalence")
    return "/" + "/".join(part for part in parts if part)


def library_identity(left, right):
    """Observed real-file identity, independently of the ldd spelling check."""
    for reference in (left, right):
        if not isinstance(reference, dict) or not positive_int(reference.get("bytes")) or re.fullmatch(r"[0-9a-f]{64}", str(reference.get("sha256", ""))) is None:
            return False
        if not isinstance(reference.get("path"), str) or not isinstance(reference.get("resolved_path"), str):
            return False
        loader_path(reference["path"]); loader_path(reference["resolved_path"])
    return (identity(left, right) and
            loader_path(left["path"]) == loader_path(right["path"]))


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def signature(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def cpu_class(raw):
    require(isinstance(raw, dict) and set(raw) == set(CPU_KEYS), "CPU identity fields are incomplete")
    result = {}
    for key in CPU_KEYS:
        value = raw[key]
        require(isinstance(value, str) and value.strip(), "CPU field absent: " + key)
        value = value.strip().lower()
        if key in ("implementer", "part", "variant"):
            number = int(value, 0)
            require(0 <= number <= {"implementer": 255, "part": 4095, "variant": 15}[key], "CPU field range")
            result[key] = hex(number)
        elif key == "revision":
            number = int(value, 10)
            require(0 <= number <= 255, "CPU revision range")
            result[key] = str(number)
        elif key == "features":
            tokens = value.split()
            require(tokens and len(tokens) == len(set(tokens)) and all(re.fullmatch(r"[a-z0-9_+.-]+", x) for x in tokens), "CPU features invalid")
            result[key] = sorted(tokens)
        else:
            result[key] = value
    return result


def expected_class(value):
    require(value.get("schema_version") == 1 and value.get("kind") == "ns_exo_expected_cpu_class", "Expected CPU class has wrong schema")
    expected = value.get("class")
    require(isinstance(expected, dict) and set(expected) == set(CPU_KEYS) and isinstance(expected.get("features"), list), "Expected CPU class incomplete")
    raw = {key: " ".join(expected[key]) if key == "features" else expected[key] for key in CPU_KEYS}
    require(cpu_class(raw) == expected, "Expected CPU class is not canonical")
    return expected


def cpu_mask(text):
    require(isinstance(text, str) and 0 < len(text) <= 65536, "Missing/oversized CPU mask")
    result = set()
    for term in text.split(","):
        parts = term.split("-")
        require(len(parts) in (1, 2) and all(x.isdigit() for x in parts), "Malformed CPU mask")
        low, high = int(parts[0]), int(parts[-1])
        require(0 <= low <= high <= 262143 and high - low <= 65536, "CPU mask bound exceeded")
        result.update(range(low, high + 1))
    return result


def global_rank_environment(value, rank, integer_values=False):
    require(isinstance(value, dict), "Global rank environment missing")
    observed = {key: token for key, token in value.items() if key in RANK_KEYS}
    require(observed and all((type(token) is int and token == rank) if integer_values else
                            (isinstance(token, str) and re.fullmatch(r"[0-9]{1,12}", token) and int(token) == rank) for token in observed.values()),
            "Actual global-rank environment is missing or conflicting")


class Evidence:
    """A bounded resolver over actual small proofs, with a final repeat hash."""
    def __init__(self, audit, resolver):
        self.audit, self.resolver, self.seen, self.total = audit, resolver, {}, 0

    def locate(self, remote):
        indexed = self.resolver.archives.get(remote)
        return Path(indexed["archive_path"]) if indexed else Path(remote)

    @staticmethod
    def bounded(path):
        with path.open("rb") as stream:
            raw = stream.read(MAX_FILE_BYTES + 1)
        require(0 < len(raw) <= MAX_FILE_BYTES, "Runtime small proof exceeded the fixed read limit")
        return raw, {"bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}

    def capture(self, remote):
        _, reference = self.bounded(self.locate(remote))
        return dict(reference, path=remote)

    def bytes(self, reference):
        require(self.audit.valid_fp(reference) and isinstance(reference.get("path"), str) and reference["bytes"] <= MAX_FILE_BYTES,
                "Missing/oversized runtime proof fingerprint")
        path = self.locate(reference["path"])
        raw, fp = self.bounded(path)
        require(content(fp, reference), "Runtime proof fingerprint differs: " + reference["path"])
        if reference["path"] in self.resolver.archives:
            require(content(fp, self.resolver.archives[reference["path"]]), "Runtime archive index identity differs")
        if reference["path"] not in self.seen:
            self.total += fp["bytes"]
            require(self.total <= MAX_TOTAL_BYTES and len(self.seen) < 8192, "Runtime evidence budget exceeded")
            self.seen[reference["path"]] = (path, fp)
        return raw

    def json(self, reference):
        def unique(pairs):
            result = {}
            for key, value in pairs:
                require(key not in result, "Duplicate runtime JSON key: " + key)
                result[key] = value
            return result
        def real(token):
            result = float(token)
            require(math.isfinite(result), "Nonfinite runtime JSON number")
            return result
        def constant(token):
            raise ValueError("Nonfinite runtime JSON constant: " + token)
        return json.loads(self.bytes(reference).decode("utf-8-sig"), object_pairs_hook=unique, parse_float=real, parse_constant=constant)

    def unchanged(self):
        return all(content(self.bounded(path)[1], before) for path, before in self.seen.values())


def validate_contract(contract, evidence):
    allowed = {"schema_version", "kind", "mode", "probe_schema_version", "witness_protocol", "isolation_policy", "UCX_TLS",
               "threads_per_rank", "profile", "loader_review", "expected_cpu_class", "probe_source_fingerprints", "scope",
               "native_capture_mode", "native_wait_seconds", "observer_source", "observer_cli", "expected_native_user"}
    require(isinstance(contract, dict) and not set(contract) - allowed, "Unknown strict runtime contract fields")
    require(contract.get("schema_version") == 1 and contract.get("kind") == "ns_exo_final_runtime_contract", "Unknown strict runtime contract")
    require(contract.get("mode") in {"require_performance", "observation_only"}, "Explicit runtime qualification mode is required")
    require(contract.get("probe_schema_version") == 2 and contract.get("witness_protocol") == PROTOCOL, "Unreviewed probe/election protocol")
    require(contract.get("isolation_policy") in POLICIES, "Unknown isolation evidence policy")
    require(contract.get("UCX_TLS") == "tcp,sm,self", "This contract requires explicitly delivered TCP transport configuration")
    require(type(contract.get("threads_per_rank")) is int and contract["threads_per_rank"] == 1, "One thread per rank is required")
    for key in ("profile", "loader_review"):
        evidence.bytes(contract[key])
    review = evidence.json(contract["loader_review"])
    require(review.get("kind") == "ns_exo_szcs_fixed_neon_profile_review" and review.get("passed") is True and
            identity(review.get("profile"), contract["profile"]), "Profile does not match the pinned loader review")
    sources = contract.get("probe_source_fingerprints")
    if contract.get("native_capture_mode") is None:
        require(not {"native_wait_seconds", "observer_source", "observer_cli", "expected_native_user"}.intersection(contract),
                "SDK002 contract cannot silently carry external-observer policy fields")
        reviewed = REVIEWED_PROBE_FILES
    else:
        require(contract["native_capture_mode"] == external.MODE and REVIEWED_EXTERNAL_PROBE_FILES, "Unreviewed explicit external-observer implementation")
        reviewed = external_source_review(sources)["files"]
    require(isinstance(sources, dict) and set(sources) == set(reviewed) | APP_SOURCE_NAMES and
            all(sources.get(name, {}).get("sha256") == sha for name, sha in reviewed.items()), "Probe source implementation is incomplete or unreviewed")
    for ref in sources.values():
        evidence.bytes(ref)
    if contract.get("native_capture_mode") is not None:
        external.validate_contract_fields(contract, sources, evidence)
    expected = expected_class(evidence.json(contract["expected_cpu_class"])) if contract.get("expected_cpu_class") else None
    require(contract["mode"] != "require_performance" or expected is not None, "Performance mode requires a predeclared CPU class")
    return expected, review


def external_source_review(sources):
    """Source identity explicitly selects the RUNNING metadata representation."""
    for name, files, omitted in (("sdk003-9510a763", REVIEWED_EXTERNAL_PROBE_FILES, False),
                                 ("sdk004-5d706cbc", REVIEWED_EXTERNAL_RUNNING_FILES, True)):
        if isinstance(sources, dict) and set(sources) == set(files) | APP_SOURCE_NAMES and all(sources[key].get("sha256") == sha for key, sha in files.items()):
            return {"name": name, "files": files, "running_core_omission": omitted}
    raise ValueError("External observer source implementation is unreviewed")


def topology(record):
    cpus, rows = record.get("cpus"), record.get("topology", [])
    require(isinstance(cpus, list) and len(cpus) == 1 and type(cpus[0]) is int and cpus[0] >= 0, "Rank is not bound to one actual CPU")
    require(len(rows) == 1 and rows[0].get("cpu") == cpus[0] and all(type(rows[0].get(k)) is int and rows[0][k] >= 0 for k in ("socket", "core")), "Physical CPU topology is incomplete")
    return cpus[0], rows[0]["socket"], rows[0]["core"]


def context(record, job_id, cpu):
    current = record.get("process_context", {})
    require(cpu_mask(current.get("status_masks", {}).get("Cpus_allowed_list")) == {cpu}, "Proc CPU affinity disagrees")
    cpu_mask(current.get("status_masks", {}).get("Mems_allowed_list"))
    group = current.get("cgroup")
    require(isinstance(group, str) and re.search(r"(?<!\d)" + re.escape(job_id) + r"(?!\d)", group), "Rank is outside its recorded native job cgroup")
    effective = [value for path, value in current.get("cpuset_files", {}).items()
                 if path.endswith(("cpuset.cpus.effective", "cpuset.effective_cpus")) and value]
    configured = [value for path, value in current.get("cpuset_files", {}).items() if path.endswith("/cpuset.cpus") and value]
    require(all(cpu in cpu_mask(value) for value in effective + configured), "Known kernel cpuset contradicts the actual CPU")
    return "observed_consistent" if effective else "unknown_unreadable"


def launch_rows(launch, p, hosts, job, tls):
    require(launch.get("schema_version") == 1 and launch.get("passed") is True and launch.get("status") == "passed" and launch.get("launcher_exit") == 0,
            "Original actual launcher did not pass")
    require(launch.get("process_manager") == "drun-pmix" and launch.get("actual_ranks") == p and launch.get("requested_ranks") == p,
            "Actual process manager/rank count differs")
    require(launch.get("binding_check", {}).get("passed") is True and launch.get("binding_check", {}).get("physical_cores_unique") is True and
            launch.get("transport_environment_check", {}).get("passed") is True, "Original binding/transport evidence failed")
    require(launch.get("scheduler", {}).get("kind") == "donau" and str(launch["scheduler"].get("job_id")) == job and
            launch.get("scheduler_containment", {}).get("all_observed_ranks_in_job_cgroup") is True, "Launcher does not belong to the same native allocation")
    require(sorted(launch.get("hosts", [])) == sorted(hosts), "Actual hosts differ from the shared allocation")
    require(positive_int(launch.get("started_ns")) and positive_int(launch.get("finished_ns")) and launch["finished_ns"] >= launch["started_ns"], "Actual launcher time interval incomplete")
    rows, byhost, physical, processes = {}, collections.defaultdict(set), collections.defaultdict(set), set()
    for row in launch.get("rank_records", []):
        rank, host = row.get("rank"), row.get("host")
        require(type(rank) is int and 0 <= rank < p and rank not in rows and host in hosts, "Duplicate/missing/foreign launcher rank")
        require(positive_int(row.get("pid")), "Launcher PID identity absent")
        require((host, row["pid"]) not in processes, "Two ranks claim one concurrent process")
        processes.add((host, row["pid"]))
        require(row.get("local_rank") is None or (type(row["local_rank"]) is int and row["local_rank"] >= 0), "Invalid recorded native local rank")
        require(str(row.get("scheduler_job_id")) == job, "Per-rank launcher native job identity differs")
        global_rank_environment(row.get("mpi_rank_environment"), rank)
        cpu, socket, core = topology(row)
        require(cpu not in byhost[host] and (socket, core) not in physical[host], "CPU/physical core is shared by two ranks")
        byhost[host].add(cpu); physical[host].add((socket, core)); rows[rank] = row
        context(row, job, cpu)
        capture = row.get("transport_environment", {})
        require(capture.get("schema_version") == 1 and capture.get("stage") == "after_launcher_before_exec" and
                capture.get("values", {}).get("UCX_TLS") == tls, "Actual wrapper transport configuration differs")
    require(set(rows) == set(range(p)), "Original launcher global rank coverage incomplete")
    require(sorted(len(cpus) for cpus in byhost.values()) == [p // len(hosts)] * len(hosts), "Actual ranks-per-host shape differs")
    runtime = launch.get("runtime_rank_records", [])
    # The pinned launcher concatenates per-host, per-time-window sampler files.
    # One MPI rank can therefore have several envelopes. Keep every envelope:
    # mapping by rank would silently discard a bad sample in an earlier window.
    require(isinstance(runtime, list) and len(runtime) >= p and
            all(isinstance(r, dict) and type(r.get("rank")) is int for r in runtime) and
            {r["rank"] for r in runtime} == set(range(p)), "Complete actual runtime-affinity samples are required")
    multiple_windows = len(runtime) > p
    for record in runtime:
        prior = rows[record["rank"]]
        require(record.get("host") == prior["host"] and isinstance(record.get("samples"), list) and record["samples"], "Runtime host/affinity samples missing")
        require(not multiple_windows or isinstance(record.get("process_context"), dict) and record["process_context"],
                "Every multi-window runtime envelope needs its original context")
        for sample in record["samples"]:
            require(topology(sample) == topology(prior), "Main/probe runtime CPU migrated beyond its witnessed binding")
            require(type(sample.get("time_ns")) is int and launch["started_ns"] <= sample["time_ns"] <= launch["finished_ns"], "Runtime CPU sample is outside the original launch interval")
        # Keep the single-window legacy rule; newly accepted multi-window
        # envelopes must all carry context. This format has no runtime PID;
        # do not invent one or infer an extra MPI process from another window.
        if record.get("process_context"):
            context(record, job, topology(prior)[0])
    return rows


def native_task_hosts(value, count):
    """Expand a bounded native summary, without shell or implicit deduplication.

    Observed djob uses cn[12162,12172]. Also accept explicit bounded integer
    intervals of equal width; every expanded name must still agree with the
    independent per-host resources, allocation file and actual probe/main.
    Unknown, nested or mixed compressed expressions remain unsupported.
    """
    require(type(count) is int and 0 < count <= 512 and isinstance(value, str) and
            0 < len(value) <= 8192, "Native host summary type/size/count invalid")
    value = value.strip()
    names = []
    if "[" in value or "]" in value:
        match = re.fullmatch(r"([A-Za-z][A-Za-z0-9_.-]{0,127})\[([0-9,-]+)\]", value)
        require(match is not None, "Unknown or malformed compressed native host summary")
        prefix, suffixes = match.groups()
        for item in suffixes.split(","):
            require(re.fullmatch(r"[0-9]{1,12}(?:-[0-9]{1,12})?", item) is not None,
                    "Malformed native host numeric suffix")
            bounds = item.split("-")
            if len(bounds) == 1:
                names.append(prefix + bounds[0])
            else:
                first, last = bounds
                require(len(first) == len(last) and int(first) <= int(last) and
                        int(last) - int(first) + 1 <= count - len(names),
                        "Invalid or oversized native host interval")
                names.extend(prefix + str(i).zfill(len(first)) for i in range(int(first), int(last) + 1))
            require(len(names) <= count, "Native host summary has extra members")
    else:
        names = list(filter(None, re.split(r"[,\s]+", value)))
        require(all(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,255}", name) for name in names),
                "Malformed literal native host summary")
    require(len(names) == count and len(set(names)) == count, "Native host summary missing/duplicate/extra members")
    return sorted(names)


def native_allocation(submission, terminal, p, n, job, hosts, terminal_required=True, allow_running_core_omission=False,
                      verified_running_proof=None):
    require(submission.get("schema_version") == 1 and submission.get("platform") == "szcs" and submission.get("status") == "submitted" and
            submission.get("submission_exit") == 0 and str(submission.get("job_id")) == job, "Native submission identity did not pass")
    fixed = {"requested_ranks": p, "requested_nodes": n, "ranks_per_node": p // n,
             "reserved_cores_per_rank": 1, "resource_kind": "core", "exclusive": True}
    require(all(submission.get(key) == value for key, value in fixed.items()), "Native exclusive/core1/P/N submission differs")
    command = submission.get("submission_command", [])
    require(isinstance(command, list) and command and command[0] == "dsub", "Missing literal dsub command")
    def value(option):
        require(command.count(option) == 1 and command.index(option) + 1 < len(command), "Ambiguous native resource option " + option)
        return command[command.index(option) + 1]
    require(positive_int(submission.get("memory_mb_per_rank")) and value("-N") == str(p) and value("-nn") == str(n) and
            value("-rpn") == str(p // n) and value("--exclusive") == "job" and
            value("-R") == "core=1,mem=%dMB" % submission["memory_mb_per_rank"], "Literal native resource command differs")
    jobs = terminal.get("data", {}).get("successData", [])
    require(terminal.get("code") == "success" and len(jobs) == 1, "Native detailed terminal receipt absent/ambiguous")
    actual = jobs[0]
    require(str(actual.get("jobId")) == job, "Native actual job id differs")
    if terminal_required:
        require(actual.get("state") == "SUCCEEDED" and actual.get("exitCode") == 0 and actual.get("jobExitCode") == 0,
                "Own native job did not finish successfully")
    else:
        require(actual.get("state") == "RUNNING", "Probe native observation was not captured in its own running allocation")
    require(actual.get("exclusive") is True and type(actual.get("taskExecNodesCount")) is int and actual["taskExecNodesCount"] == n and
            native_task_hosts(actual.get("taskExecNodes"), n) == sorted(hosts), "Native exclusive actual hosts differ")
    groups = actual.get("resGroups", [])
    require(len(groups) == 1 and groups[0].get("replica") == p and int(groups[0].get("nnodes", -1)) == n and groups[0].get("ntasksPerNode") == p // n and
            groups[0].get("affinityRequest") == ["core[count=1]"] and
            groups[0].get("resReq", {}).get("mem") == submission.get("memory_mb_per_rank") and groups[0].get("resAlloc", {}).get("cpu") == 1 and
            groups[0].get("resAlloc", {}).get("mem") == submission.get("memory_mb_per_rank"), "Native actual P/N/core/memory allocation differs")
    request = groups[0].get("resReq", {})
    if "hasResourceAffinityReq" in actual:
        require(actual["hasResourceAffinityReq"] is True, "Known native resource affinity flag contradicts core1")
    if "affResource" in request:
        affinity = request["affResource"]
        require(isinstance(affinity, dict) and type(affinity.get("core")) is int and affinity["core"] == 1,
                "Present native affResource contradicts the submitted core1 request")
    else:
        require(allow_running_core_omission and actual.get("hasResourceAffinityReq") is True and
                type(groups[0].get("resAlloc", {}).get("cpu")) is int and groups[0]["resAlloc"]["cpu"] == 1,
                "This source contract requires explicit native affResource/core1")
        if terminal_required:
            require(isinstance(verified_running_proof, dict) and verified_running_proof.get("job_id") == job and
                    all(isinstance(verified_running_proof.get(key), dict) and isinstance(verified_running_proof[key].get("path"), str) and
                        type(verified_running_proof[key].get("bytes")) is int and verified_running_proof[key]["bytes"] > 0 and
                        re.fullmatch(r"[0-9a-f]{64}", str(verified_running_proof[key].get("sha256", ""))) for key in ("observation", "raw_djob")),
                    "SDK004 omitted terminal core request requires its same-job fingerprinted RUNNING proof")
            native_allocation(submission, verified_running_proof["raw_native"], p, n, job, hosts,
                              terminal_required=False, allow_running_core_omission=True)
    require(sorted(row.get("execNode") for row in groups[0].get("nodeResUsages", [])) == sorted(hosts), "Native per-host resource witnesses incomplete")
    return actual


def native_probe_observation(config, launch, execution, evidence, p, n, job, hosts, allow_running_core_omission=False):
    reference = config["inputs"].get("native_observation")
    value = evidence.json(reference)
    require(value.get("schema_version") == 2 and value.get("kind") == "ns_exo_native_allocation_observation", "Unknown actual native observation schema")
    require(content(value.get("submission"), execution["native_submission"]) and
            content(config["inputs"].get("native_submission"), execution["native_submission"]), "Native probe configured another actual submission")
    original = evidence.json(execution["native_submission"])
    snapshot = evidence.json(value["submission_snapshot"])
    require(snapshot == original and content(value["submission_snapshot"], value["submission"]), "Native submission snapshot changed")
    raw = evidence.json(value["raw_djob"])
    actual = native_allocation(original, raw, p, n, job, hosts, terminal_required=False,
                               allow_running_core_omission=allow_running_core_omission)
    expected = {"job_id": job, "state": actual["state"], "exclusive": True, "resource_kind": "core", "core_per_rank": 1,
                "ranks": p, "nodes": n, "ranks_per_host": {host: p // n for host in hosts}, "hosts": sorted(hosts),
                "memory_mb_per_rank": original["memory_mb_per_rank"]}
    omitted = "affResource" not in actual["resGroups"][0]["resReq"]
    marker = "running_native_affinity_request_and_actual_allocation" if omitted else None
    require(value.get("core_request_evidence_source") == marker, "Typed native core evidence marker disagrees with the raw representation")
    require(all(value.get(key) == item for key, item in expected.items()), "Typed native probe observation differs from its raw evidence")
    capture = evidence.json(value["capture_execution"])
    command = capture.get("command", [])
    require(capture.get("schema_version") == 2 and capture.get("kind") == "ns_exo_native_allocation_query" and
            len(command) == 4 and PurePosixPath(command[0]).is_absolute() and PurePosixPath(command[0]).name == "djob" and
            command[1:] == ["-ll", "-J", job] and capture.get("exit_code") == 0 and capture.get("owned_cleanup", {}).get("passed") is True and
            capture["owned_cleanup"].get("remaining_running") == [] and capture["owned_cleanup"].get("tracking_errors") == [] and
            not capture.get("error"), "Actual native observation command or owned cleanup did not pass")
    copied = evidence.bytes(value["allocation_snapshot"])
    observed = value["allocation_file_observed"]
    require(content(value["allocation_snapshot"], observed) and
            hashlib.sha256(copied).hexdigest() == launch.get("scheduler", {}).get("allocation_sha256"), "Native allocation file snapshot differs from the original launcher")
    replicas = collections.Counter()
    for line in copied.decode().splitlines():
        fields = line.split()
        if not fields or fields[0].startswith("#"):
            continue
        require(len(fields) >= 3 and fields[1].isdigit() and fields[2].isdigit() and int(fields[1]) == int(fields[2]) > 0,
                "Native allocation file has no consistent typed core1 slots/replicas")
        replicas[fields[0].split(".")[0]] += int(fields[2])
    require(dict(replicas) == expected["ranks_per_host"], "Actual native allocation file host/rank shape differs")
    return reference


def recheck_probe(config, result, launch, raw_ranks, witnesses, elections, contract, expected, review, evidence):
    require(config.get("schema_version") == result.get("schema_version") == 2 and result.get("kind") == "ns_exo_external_cpu_library_probe" and
            result.get("witness_protocol") == PROTOCOL and
            config.get("kind") == "ns_exo_external_cpu_library_probe_config" and config.get("witness_protocol") == PROTOCOL,
            "Unsupported actual probe schema/protocol")
    require(config.get("isolation_policy") == contract["isolation_policy"], "Actual probe isolation policy differs")
    require(config.get("source_fingerprints") == contract["probe_source_fingerprints"], "Actual probe source implementation differs from declaration")
    require(config.get("ucx_tls") == contract["UCX_TLS"] and type(config.get("observation_only")) is bool, "Probe transport/mode incomplete")
    require(config["observation_only"] == (contract["mode"] == "observation_only") and config.get("expected_cpu_class") == expected,
            "Probe observation/declared CPU-class mode differs")
    for key in ("profile", "loader_review"):
        require(identity(config["inputs"].get(key), contract[key]), "Actual probe input differs: " + key)
    if expected is not None:
        require(identity(config["inputs"].get("expected_cpu_class"), contract["expected_cpu_class"]), "Actual predeclared CPU class file differs")
    require(content(review.get("reviewed_app", {}).get("build_receipt"), config["inputs"].get("build_receipt")) and
            content(review.get("reviewed_app", {}).get("binary"), config["inputs"].get("app_executable")), "Probe app/build differs from the reviewed fixed-library profile")
    require(result.get("passed") is True and result.get("source_inputs_unchanged") is True and not result.get("worker_startup_errors"), "Actual probe did not close")
    require(result.get("errors") == [] and result.get("library_errors") == [] and result.get("cpuset_errors") == [], "Original probe retained an actual error")
    execution = result.get("execution", {})
    require(execution.get("passed") is True and execution.get("exit_code") == 0 and execution.get("owned_cleanup", {}).get("passed") is True and
            execution["owned_cleanup"].get("remaining_running") == [] and execution["owned_cleanup"].get("tracking_errors") == [],
            "Probe process or owned cleanup failed")
    for name, reference in config["source_fingerprints"].items():
        require(identity(result.get("source_after", {}).get(name), reference), "Probe post-source fingerprint differs")
    for name, reference in config["inputs"].items():
        require(identity(result.get("inputs_after", {}).get(name), reference), "Probe post-input fingerprint differs")
    p, n, job = config["ranks"], config["nodes"], str(config["scheduler_job_id"])
    require(positive_int(p) and positive_int(n) and p % n == 0, "Probe rank design invalid")
    hosts = sorted({row.get("host") for row in raw_ranks})
    require(len(hosts) == n, "Probe host count differs")
    original = launch_rows(launch, p, hosts, job, contract["UCX_TLS"])
    require(len(raw_ranks) == p and {row.get("rank") for row in raw_ranks} == set(range(p)), "Missing/duplicate worker ranks")
    classes, coverage, masks, byhost = {}, {}, {}, collections.defaultdict(list)
    for row in raw_ranks:
        rank, host = row["rank"], row["host"]
        prior = original[rank]
        require(row.get("schema_version") == 2 and row.get("passed") is True and positive_int(row.get("pid")), "Incomplete actual worker")
        global_rank_environment(row.get("rank_environment"), rank, integer_values=True)
        require(row.get("kind") == "ns_exo_runtime_probe_rank" and row.get("witness_protocol") == PROTOCOL, "Unknown worker record protocol")
        require(row.get("host") == prior["host"] and row["pid"] == prior["pid"] and row.get("local_rank") == prior.get("local_rank"), "Worker/launcher host/PID/local-rank identity differs")
        local = {key: int(value) for key, value in prior.get("mpi_rank_environment", {}).items() if key in LOCAL_KEYS}
        require(row.get("local_rank_environment") == local, "Actual optional native local-rank aliases differ")
        require(row.get("config_sha256") == config["config_sha256"] == row.get("config_after_sha256"), "Worker config changed")
        for key, reference in config["source_fingerprints"].items():
            require(identity(row.get("source_before", {}).get(key), reference) and identity(row.get("source_after", {}).get(key), reference), "Worker source closure differs")
        for key in ("profile", "loader_review", *(name for name in ("native_submission", "native_observation", "native_request") if name in config["inputs"])):
            require(identity(row.get("inputs_before", {}).get(key), config["inputs"][key]) and identity(row.get("inputs_after", {}).get(key), config["inputs"][key]), "Worker profile closure differs")
        cpu, socket, core = topology(prior)
        require(row.get("cpus") == row.get("cpus_after") == [cpu] and row.get("transport_environment", {}).get("UCX_TLS") == contract["UCX_TLS"], "Worker CPU/transport changed")
        cpurows = row.get("cpu_records", [])
        require(len(cpurows) == 1 and cpurows[0].get("cpu") == cpu, "Bound CPU class witness incomplete")
        cls = cpu_class(cpurows[0].get("raw"))
        require(cls == cpurows[0].get("class"), "CPU class disagrees with actual raw fields")
        classes[signature(cls)] = cls
        masks[str(rank)] = context(row, job, cpu)
        require(isinstance(row.get("ld_library_path"), str), "Per-rank loader environment unknown")
        require(type(row.get("election_won")) is bool, "Host election outcome is not explicit")
        coverage[(host, cpu)] = (socket, core)
        byhost[host].append(row)
    require(len(elections) == len(witnesses) == n and {r.get("record", {}).get("host") for r in elections} == set(hosts) == {r.get("host") for r in witnesses}, "Missing/duplicate/foreign host election or library witness")
    libraries = config.get("libraries", {})
    require(set(libraries) == KML_NAMES and set(review.get("seven_libraries", {})) == KML_NAMES and
            all(library_identity(libraries[key], review["seven_libraries"][key]) for key in libraries), "Seven declared KML file identities differ")
    for witness in witnesses:
        host = witness["host"]
        selected = [r for r in elections if r["record"]["host"] == host]
        require(len(selected) == 1, "Host election is ambiguous")
        election, election_ref = selected[0]["record"], selected[0]["fingerprint"]
        require(election.get("schema_version") == 2 and election.get("kind") == "ns_exo_runtime_probe_host_election" and
                election.get("witness_protocol") == PROTOCOL and election.get("config_sha256") == config["config_sha256"], "Host witness election protocol/config differs")
        owner = [r for r in byhost[host] if r.get("rank") == election.get("rank") and r.get("pid") == election.get("pid")]
        require(len(owner) == 1 and owner[0].get("election_won") is True and
                sum(r.get("election_won") is True for r in byhost[host]) == 1, "Election does not identify exactly one actual live worker")
        require(evidence.json(election_ref) == election, "Winning worker election fingerprint differs")
        require(all(row.get("election_path") == election_ref["path"] for row in byhost[host]), "Ranks on one host observed different election identities")
        require(witness.get("schema_version") == 2 and witness.get("passed") is True and witness.get("rank") == election["rank"] and
                witness.get("kind") == "ns_exo_runtime_probe_host_witness" and witness.get("witness_protocol") == PROTOCOL and witness.get("local_rank") == owner[0].get("local_rank") and
                witness.get("pid") == election["pid"] and witness.get("config_sha256") == config["config_sha256"] and
                content(witness.get("election"), election_ref), "Library witness is not bound to its actual elected PID")
        require(all(row["ld_library_path"] == witness.get("ld_library_path") for row in byhost[host]), "Rank loader paths differ within a host")
        for key, value in (("profile", config["inputs"]["profile"]), ("app", config["inputs"]["app_executable"])):
            require(identity(witness.get(key + "_before"), value) and identity(witness.get(key + "_after"), value), "Host witness source/profile changed")
        ldd = witness.get("ldd", {})
        require(ldd.get("exit_code") == 0 and isinstance(ldd.get("stdout"), str), "Host loader observation failed")
        require(len(ldd["stdout"].encode()) <= 128 * 1024 and "not found" not in ldd["stdout"], "Unresolved/oversized actual host loader observation")
        pairs = re.findall(r"^\s*(\S+)\s+=>\s+(/\S+)", ldd["stdout"], re.M)
        require(len({name for name, _ in pairs}) == len(pairs), "Duplicate actual loader SONAME")
        linked = dict(pairs)
        canonical_linked = {name: loader_path(path) for name, path in linked.items()}
        require({name: path for name, path in canonical_linked.items() if "/kml/gcc/" in path} ==
                {name: loader_path(row["path"]) for name, row in libraries.items()}, "Actual KML loader paths differ")
        require(config["petsc_soname"] in linked and
                canonical_linked[config["petsc_soname"]] == loader_path(config["petsc_ldd_path"]), "Host PETSc loader path differs")
        require(set(witness.get("libraries", {})) == KML_NAMES and all(library_identity(witness["libraries"][name], ref) for name, ref in libraries.items()), "Actual per-host KML current file contents differ")
    homogeneous = len(classes) == 1
    matches = homogeneous and expected is not None and next(iter(classes.values())) == expected
    mask_status = "observed_consistent" if all(value == "observed_consistent" for value in masks.values()) else "unknown_unreadable"
    require(result.get("homogeneous_hardware") is homogeneous and result.get("cpu_class_status") == ("homogeneous" if homogeneous else "mixed"), "Reported CPU homogeneity disagrees with raw witnesses")
    require(result.get("kernel_cpuset", {}).get("status") == mask_status, "Reported kernel cpuset status disagrees with raw witnesses")
    declared_masks = result.get("kernel_cpuset", {}).get("ranks", {})
    require(set(declared_masks) == set(masks) and all(declared_masks[key].get("status") == value and not declared_masks[key].get("contradictions") for key, value in masks.items()),
            "Reported per-rank kernel cpuset status disagrees with the complete raw witnesses")
    require(result.get("observed_cpu_classes") == classes and result.get("expected_cpu_class_matches") is matches and
            result.get("rank_count") == p and result.get("hosts") == hosts and result.get("ranks_per_host") == {host: p // n for host in hosts},
            "Reported CPU classes/rank/host/shape differ from the raw probe")
    require(result.get("runtime_libraries_match") is True and result.get("hardware_observed") is True, "Probe raw identity observation incomplete")
    return {"hosts": hosts, "ranks": p, "nodes": n, "job_id": job, "coverage": coverage,
            "classes": classes, "homogeneous": homogeneous, "expected_matches": matches,
            "kernel_cpuset_status": mask_status, "libraries": libraries}


def audit_runtime(audit, resolver, contract, entry, main_launch, main_directory, cohort):
    result = {"applicable": True, "passed": False, "performance_qualified": False, "errors": [],
              "mode": contract.get("mode"), "scope": "independent bounded raw hardware/library and same-allocation CPU coverage; not PDE or final UCX wire selection"}
    evidence = Evidence(audit, resolver)
    try:
        expected, review = validate_contract(contract, evidence)
        path = entry.get("execution_path")
        require(isinstance(path, str) and Path(path).is_absolute(), "A predeclared absolute runtime execution path is required")
        execution_ref = evidence.capture(path)
        execution = evidence.json(execution_ref)
        require(execution.get("schema_version") == 1 and execution.get("kind") == "ns_exo_solver_runtime_execution" and
                execution.get("main_run_directory") == str(main_directory), "Runtime execution belongs to another main solver run")
        required = ("probe_result", "probe_config", "probe_launch", "main_launch", "native_submission", "native_terminal", "profile_closure")
        records = {key: evidence.json(execution[key]) for key in required}
        require(records["main_launch"] == main_launch, "Runtime execution does not bind this original main launch")
        config, probe = records["probe_config"], records["probe_result"]
        config["config_sha256"] = execution["probe_config"]["sha256"]
        artifacts = probe.get("artifacts", {})
        require(isinstance(artifacts, dict) and 0 < len(artifacts) <= 6 * config.get("ranks", 0) + 100, "Probe raw artifact closure missing/oversized")
        ranks, witnesses, elections = [], [], []
        for name, reference in artifacts.items():
            require(isinstance(name, str) and not PurePosixPath(name).is_absolute() and ".." not in PurePosixPath(name).parts, "Probe artifact path is not relative")
            if name.startswith("worker-records/") and name.endswith(".json"):
                value = evidence.json(reference)
                if PurePosixPath(name).name.startswith("rank-"):
                    ranks.append(value)
                elif PurePosixPath(name).name.startswith("host-"):
                    witnesses.append(value)
                elif PurePosixPath(name).name.startswith("election-"):
                    elections.append({"record": value, "fingerprint": reference})
                else:
                    require(False, "Unexpected probe worker diagnostic retained: " + name)
        for key, name in (("probe_config", "config.json"), ("probe_launch", "launch/launch-evidence.json")):
            require(content(artifacts.get(name), execution[key]), "Probe artifact does not bind actual " + name)
        observed = recheck_probe(config, probe, records["probe_launch"], ranks, witnesses, elections, contract, expected, review, evidence)
        job, p, n, hosts = observed["job_id"], observed["ranks"], observed["nodes"], observed["hosts"]
        require(str(execution.get("scheduler_job_id")) == job, "Runtime execution allocation identity differs")
        require(config.get("app_commit") == cohort["source_commit"] and config["inputs"]["app_executable"]["sha256"] == cohort["binary_sha256"] and
                config["inputs"]["build_receipt"]["sha256"] == cohort["build_receipt_sha256"], "Probe app/build/source cohort differs")
        if "native_submission" in config["inputs"]:
            require(content(config["inputs"]["native_submission"], execution["native_submission"]), "Probe was configured with another native submission")
        external_details, external_review, running_core_proof = None, None, None
        if contract.get("native_capture_mode") is not None:
            external_review = external_source_review(contract["probe_source_fingerprints"])
        if contract["isolation_policy"] == "native_exclusive_allocation_v1":
            native_ref = native_probe_observation(config, records["probe_launch"], execution, evidence, p, n, job, hosts,
                allow_running_core_omission=external_review["running_core_omission"] if external_review else False)
            if contract.get("native_capture_mode") is not None:
                native_value = evidence.json(native_ref)
                external_details = external.validate(contract, config, execution, native_value,
                    evidence.json(native_value["capture_execution"]), evidence.json(native_value["raw_djob"]), evidence)
                if external_review["running_core_omission"]:
                    running_core_proof = {"job_id": job, "observation": native_ref, "raw_djob": native_value["raw_djob"],
                                          "raw_native": evidence.json(native_value["raw_djob"])}
        actual = native_allocation(records["native_submission"], records["native_terminal"], p, n, job, hosts,
                                  allow_running_core_omission=external_review["running_core_omission"] if external_review else False,
                                  verified_running_proof=running_core_proof)
        main = launch_rows(main_launch, p, hosts, job, contract["UCX_TLS"])
        for row in main.values():
            cpu, socket, core = topology(row)
            require(observed["coverage"].get((row["host"], cpu)) == (socket, core), "Main actual physical CPU was not observed by this same-job probe")
        main_masks = [context(row, job, topology(row)[0]) for row in main.values()]
        main_masks += [context(row, job, topology(main[row["rank"]])[0]) for row in main_launch["runtime_rank_records"] if row.get("process_context")]
        main_kernel = "observed_consistent" if all(value == "observed_consistent" for value in main_masks) else "unknown_unreadable"
        require(positive_int(records["probe_launch"].get("finished_ns")) and
                records["probe_launch"]["finished_ns"] <= main_launch.get("started_ns", -1), "Actual probe did not finish before this main solver launch")
        closure = records["profile_closure"]
        require(closure.get("schema_version") == 2 and closure.get("kind") == "ns_exo_runtime_profile_bootstrap_closure" and
                str(closure.get("scheduler_job_id")) == job and closure.get("passed") is True and
                closure.get("consumer_exit_code") == closure.get("bootstrap_exit_code") == 0 and closure.get("error") is None,
                "Same-job actual profile bootstrap closure did not pass")
        require(content(closure.get("main_launch"), execution["main_launch"]) and content(closure.get("probe_result"), execution["probe_result"]) and
                identity(closure.get("profile_before"), contract["profile"]) and identity(closure.get("profile_after"), contract["profile"]),
                "Profile closure is not bound to this main/probe and unchanged runtime profile")
        policy = contract["isolation_policy"]
        probe_isolation = observed["kernel_cpuset_status"] == "observed_consistent" or policy == "native_exclusive_allocation_v1"
        isolation = probe_isolation and (main_kernel == "observed_consistent" or policy == "native_exclusive_allocation_v1")
        # Native-exclusive is a separate evidence policy. It never turns the
        # unknown kernel mask into a claimed observed kernel isolation mask.
        qualified = (contract["mode"] == "require_performance" and observed["homogeneous"] and observed["expected_matches"] and isolation)
        require(probe.get("isolation_evidence", {}).get("policy") == policy and
                probe.get("isolation_evidence", {}).get("passed") is probe_isolation, "Probe isolation qualification differs from its evidence policy")
        require(probe.get("hardware_qualification_passed") is (observed["homogeneous"] and observed["expected_matches"] and probe_isolation), "Probe final qualification disagrees with independent raw checks")
        require(evidence.unchanged(), "Runtime small evidence changed while auditing")
        result.update(passed=True, performance_qualified=qualified, scheduler_job_id=job,
                      hardware_homogeneous=observed["homogeneous"], expected_cpu_class_matches=observed["expected_matches"],
                      kernel_cpuset_status=observed["kernel_cpuset_status"], main_kernel_cpuset_status=main_kernel,
                      isolation_policy=policy, isolation_evidence_passed=isolation,
                      main_actual_cpu_coverage_passed=True, native_state=actual["state"], hosts=hosts,
                      external_native_observer=external_details,
                      reviewed_probe_implementation=external_review["name"] if external_review else "sdk002-cfd8b7b",
                      terminal_core_request_scope=({"evidence_source": "same_job_verified_RUNNING_and_terminal_actual_core_allocation",
                            "running_observation": running_core_proof["observation"], "running_raw": running_core_proof["raw_djob"],
                            "terminal": execution["native_terminal"], "affResource_invented": False}
                            if running_core_proof and "affResource" not in actual["resGroups"][0]["resReq"] else None),
                      ranks=p, ranks_per_host=[p // n] * n, execution=execution_ref,
                      observed_cpu_classes=observed["classes"], profile_sha256=contract["profile"]["sha256"],
                      performance_identity=signature({"classes": observed["classes"], "profile_sha256": contract["profile"]["sha256"],
                          "libraries": {key: {field: value.get(field, value.get("path")) for field in ("resolved_path", "sha256", "bytes")} for key, value in observed["libraries"].items()},
                          "probe_source": {key: ref["sha256"] for key, ref in contract["probe_source_fingerprints"].items()},
                          "witness_protocol": PROTOCOL, "isolation_policy": policy}),
                      small_metadata_files=len(evidence.seen), small_metadata_bytes=evidence.total)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as error:
        result["errors"].append(type(error).__name__ + ": " + str(error))
    return result
