"""Closed RC small-TS admission and raw callback coverage; no process launch."""
import hashlib
import json
import math
import os
from pathlib import Path
import re

PROFILE = "controlled_rc_graph"
SCOPE = "registered_rc_candidate_six_small_TS_v1"
COHORT_KEYS = frozenset(("source_commit", "numerical_source_sha256", "binary_sha256",
                         "actual_libpetsc_sha256", "build_receipt_sha256"))
FILES = ("src/fem/ns_exo_overlap_test.cxx", "src/fem/centerline_pc.cxx",
         "src/fem/centerline_pc.hxx", "src/fem/wk_rc_graph_preallocation.hxx",
         "src/fem/fine_pattern_pc.hxx")
RECORDS = ("rc_graph_preallocation", "rc_graph_pattern_change", "rc_graph_solver_notification")
# Filled only after ROOT reviews the actual exact build, generic P1/2/4 and
# production-pair native closures. A caller cannot register a new cohort.
REGISTRATION = {
    "admission": {
        "bytes": 3924,
        "sha256": "032bb91c98e52d5afc72330b963f48cb2d5dacbb1805c0c077755bb1c332e4c2"
    },
    "cohort": {
        "numerical_source_sha256": "183999c89bb0135435937ab1f4de83db1acdb5a5e6732aa448e5dfe2b683ad70",
        "binary_sha256": "21498cfc3c8f7166749f20d435e4c6c8385ec975671acce761140fef8ccdbf83",
        "build_receipt_sha256": "231a00aa8e4fdf8a637cc7094743f35466427d8d2b740d0d8717b4aef1500797",
        "source_commit": "9d1c360ad75324da1ac157012a55f5d5de7ab115",
        "actual_libpetsc_sha256": "48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502"
    },
    "source_files": {
        "src/fem/ns_exo_overlap_test.cxx": "c99cb8dcf0787e2e154c5b6755e1652735b0eb0fab788744dbed99050b2847fc",
        "src/fem/centerline_pc.cxx": "3f7d8845559d8f942ac4d9f4357c18129b2f6f055e53e11da162052c85e263a8",
        "src/fem/centerline_pc.hxx": "cf6210cde294e825abebac66b34114ad345c345e365a29c0568f9f23425852c7",
        "src/fem/wk_rc_graph_preallocation.hxx": "eda03ce68c19a5a345bcce210d9d20f29dedd0fd1299634ef708bb7d670f197d",
        "src/fem/fine_pattern_pc.hxx": "602e136c4731675760992ff780eed8d05ce2ee2f9c0bff3b4227f9c18f8eb50c"
    },
    "platform_profile": {
        "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/runtime-profiles/szcs-neon-20261120/profile-001/szcs-neon.sh",
        "bytes": 3602,
        "sha256": "a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948"
    },
    "owned_helper": {
        "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-rc-registered-integrated-v4-dev-20261120/ns-exo/experiments/ddconf/mesh_stream_campaign.py",
        "bytes": 49664,
        "sha256": "8bcc9629eca42eb70cc5247c9e9591bbf02437ef84d5a386a37931955095b89e"
    }
}


def require(value, message):
    if not value:
        raise ValueError(message)


def fingerprint(path, limit=32 * 1024**2):
    path = Path(path)
    before = path.stat()
    require(path.is_file() and 0 < before.st_size <= limit, "Bounded nonempty RC proof required: " + str(path))
    raw = path.read_bytes()
    after = path.stat()
    require((before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_ino, after.st_size, after.st_mtime_ns), "RC proof changed while reading")
    return dict(path=str(path.resolve()), bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())


def same(left, right):
    return isinstance(left, dict) and isinstance(right, dict) and type(left.get("bytes")) is int and left["bytes"] > 0 and all(
        left.get(k) == right.get(k) for k in ("bytes", "sha256"))


def bounded_text(path, limit=32 * 1024**2):
    path = Path(path)
    before = path.stat()
    require(path.is_file() and 0 < before.st_size <= limit, "Tiny RC log exceeded bound or is empty")
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    after = path.stat()
    require(len(raw) <= limit and len(raw) == before.st_size and
            (before.st_ino, before.st_size, before.st_mtime_ns) == (after.st_ino, after.st_size, after.st_mtime_ns),
            "Tiny RC log grew, exceeded bound or changed while reading")
    return raw.decode("utf-8", errors="replace")


def read(path):
    fingerprint(path)
    def unique(pairs):
        value = {}
        for key, item in pairs:
            require(key not in value, "Duplicate RC metadata key")
            value[key] = item
        return value
    def number(token):
        value = float(token)
        require(math.isfinite(value), "Nonfinite RC metadata")
        return value
    def invalid(token):
        raise ValueError("Nonfinite RC metadata: " + token)
    return json.loads(Path(path).read_bytes(), object_pairs_hook=unique, parse_float=number, parse_constant=invalid)


def pin(record):
    require(isinstance(record, dict) and isinstance(record.get("path"), str) and Path(record["path"]).is_absolute(), "Absolute RC proof pin required")
    require(same(record, fingerprint(record["path"])), "RC proof fingerprint changed: " + record["path"])
    return record


def selection(profile, qualification):
    require(profile in ("controlled", PROFILE), "Six TS permits controlled or its fixed RC-on profile")
    if profile == "controlled":
        require(qualification is None, "Legacy controlled TS cannot receive RC qualification")
        return False
    require(qualification is not None and isinstance(REGISTRATION, dict),
            "RC six-TS admission is pending actual ROOT-reviewed generic/pair/build closure")
    return True


def native(record, job_id):
    pin(record)
    raw = read(record["path"])
    rows = raw.get("data", {}).get("successData", [])
    require(raw.get("code") == "success" and len(rows) == 1 and
            str(rows[0].get("jobId")) == job_id and rows[0].get("state") == "SUCCEEDED" and
            type(rows[0].get("exitCode")) is int and rows[0]["exitCode"] == 0 and
            type(rows[0].get("jobExitCode")) is int and rows[0]["jobExitCode"] == 0,
            "RC prerequisite native closure is not actual SUCCEEDED0/0")


def admit(path, root, cohort, build_record, owner):
    require(isinstance(REGISTRATION, dict) and set(REGISTRATION) == {
        "admission", "cohort", "source_files", "platform_profile", "owned_helper"}, "RC six-TS registration is incomplete")
    require(set(cohort) == COHORT_KEYS and cohort == REGISTRATION["cohort"], "RC six-TS is bound to one reviewed actual FEM tuple")
    require(build_record["sha256"] == cohort["build_receipt_sha256"], "RC FEM build receipt changed")
    actual = fingerprint(path)
    require(same(actual, REGISTRATION["admission"]), "Exact ROOT-registered six-TS admission is required")
    result = read(path)
    require(result.get("schema_version") == 1 and result.get("kind") == "ns_exo_rc_small_transient_admission" and
            result.get("scope") == SCOPE and result.get("passed") is True and result.get("expected_cohort") == cohort and
            result.get("profile") == PROFILE and result.get("pde_qualified") is False and result.get("performance_qualified") is False,
            "RC six-TS prerequisite admission has wrong scope")
    require(set(REGISTRATION["source_files"]) == set(FILES) and result.get("source_files") == REGISTRATION["source_files"], "RC source contract differs")
    for name, digest in REGISTRATION["source_files"].items():
        require(fingerprint(Path(root) / name)["sha256"] == digest, "RC FEM source file differs: " + name)
    profile_path = os.environ.get("NS_EXO_PLATFORM_ENV")
    require(profile_path and same(fingerprint(profile_path), REGISTRATION["platform_profile"]) and
            same(result.get("platform_profile"), REGISTRATION["platform_profile"]), "RC actual platform profile differs")
    helper = fingerprint(Path(owner.__file__))
    require(same(helper, REGISTRATION["owned_helper"]) and same(result.get("owned_helper"), REGISTRATION["owned_helper"]), "RC actual process owner helper differs")
    gates = result.get("gates", {})
    require(set(gates) == {"generic_lifecycle", "production_pair"}, "RC six-TS needs both actual prerequisites")
    for name, descriptor in gates.items():
        pin(descriptor["result"])
        value = read(descriptor["result"]["path"])
        job_id = descriptor.get("native_job_id")
        require(isinstance(job_id, str) and re.fullmatch(r"[0-9]+", job_id) and value.get("passed") is True,
                "RC prerequisite result is missing or failed")
        native(descriptor["native_terminal"], job_id)
        if name == "generic_lifecycle":
            require(value.get("kind") == "ns_exo_rc_registered_generic_admission" and value.get("executed_ranks") == [1, 2, 4] and
                    value.get("native_passed") is True and value.get("actual_libpetsc_sha256") == cohort["actual_libpetsc_sha256"] and
                    value.get("platform_profile_sha256") == REGISTRATION["platform_profile"]["sha256"] and
                    value.get("pde_qualified") is False and value.get("performance_qualified") is False,
                    "RC generic prerequisite has wrong actual scope")
            require(same(value.get("original_native_terminal"), descriptor["native_terminal"]), "RC generic native proof differs")
            for header in FILES[-2:]:
                pin(value["candidate_headers"][header])
                require(value["candidate_headers"][header]["sha256"] == REGISTRATION["source_files"][header], "Generic did not exercise these headers")
            for key in ("driver_build", "source_index", "root_independent_audit"):
                pin(value[key])
        else:
            require(value.get("kind") == "ns_exo_wk_rc_production_pair_gate" and value.get("expected_cohort") == cohort and
                    value.get("native_job_id") == job_id and value.get("actual_MPI_runs") == 2 and
                    same(value.get("native_terminal"), descriptor["native_terminal"]) and
                    same(value.get("registered_generic_admission"), gates["generic_lifecycle"]["result"]),
                    "RC production prerequisite does not bind this FEM/native/generic tuple")
            for key in ("preparation", "original_execution", "original_pair_check"):
                pin(value[key])
    return actual


def whole(row, key):
    token = row.get(key)
    require(isinstance(token, str) and re.fullmatch(r"[0-9]+", token) is not None, "Missing nonnegative RC integer: " + key)
    return int(token)


def real(row, key):
    try:
        number = float(row[key])
    except (ValueError, TypeError, KeyError):
        raise ValueError("Missing finite RC number: " + key)
    require(math.isfinite(number) and number >= 0, "Invalid RC numeric field: " + key)
    return number


def coverage(text, receipt_records, method):
    """Audit every actual IJacobian window, including no-union callbacks."""
    require(method in ("ras", "hand", "centerline"), "Unknown RC TS method")
    records = {name: [] for name in RECORDS}
    windows, active = [], None
    start = re.compile(r"^\s*\[timing t=\s*\S+s \+\s*\S+s\] IJacobian begin\s*$")
    end = re.compile(r"^\s*\[timing t=\s*\S+s \+\s*\S+s\] IJacobian ([0-9.]+)s\s*$")
    for line in text.splitlines():
        if start.fullmatch(line):
            require(active is None, "Nested or unfinished RC Jacobian callback")
            active = []
        elif end.fullmatch(line):
            require(active is not None and active, "Jacobian window lacks actual RC callback records")
            windows.append(active)
            active = None
        elif line.startswith("BENCH rc_graph_"):
            parts = line.split()
            kind, row = parts[1], {}
            require(kind in RECORDS and active is not None, "Unexpected RC record or record outside an actual Jacobian")
            for token in parts[2:]:
                require("=" in token, "Malformed RC callback field")
                key, value = token.split("=", 1)
                require(key not in row, "Duplicate RC callback field")
                row[key] = value
            records[kind].append(row)
            active.append((kind, row))
    require(active is None and windows, "No complete actual RC Jacobian callback window")
    require(all(records[name] == receipt_records.get(name, []) for name in RECORDS), "Raw RC records differ from public result receipt")
    callbacks = []
    for callback, window in enumerate(windows, 1):
        groups, block = [], []
        for kind, row in window:
            require(whole(row, "callback") == callback, "Missing, repeated or reordered actual RC callback ID")
            block.append((kind, row))
            if kind == "rc_graph_preallocation":
                groups.append(block)
                block = []
        require(not block and [g[-1][1].get("matrix") for g in groups] in (["JacP"], ["JacP", "Jac"]), "Missing or reordered actual JacP/Jac roles")
        details = []
        for group in groups:
            graph = group[-1][1]
            added, union = whole(graph, "added_unique_entries"), whole(graph, "union_performed")
            require(graph.get("enabled") == "1" and union == int(added > 0) and
                    graph.get("policy") == "controlled_real_cpu_aij_actual_graph_each_callback" and
                    graph.get("malloc_counter_scope") == ("new_storage_after_header_replacement" if union else "existing_storage_unchanged"),
                    "RC graph union policy/cardinality differs")
            require(whole(graph, "owned_row_visits") > 0 and real(graph, "elapsed_min_s") <= real(graph, "elapsed_max_s"), "RC graph traversal/time is incomplete")
            require(graph.get("hwm_scope") == "since_process_start_at_ensure_end" and graph.get("hwm_available_all") in ("0", "1"), "RC HWM scope differs")
            lo, hi, total = (whole(graph, k + "_rank_hwm_bytes") for k in ("min", "max", "sum"))
            require(lo <= hi <= total and (graph["hwm_available_all"] == "0" or lo > 0), "RC process HWM bounds differ")
            expected = ["rc_graph_solver_notification", "rc_graph_pattern_change", "rc_graph_preallocation"] if union else ["rc_graph_preallocation"]
            require([k for k, _ in group] == expected and all(r.get("matrix") == graph["matrix"] for _, r in group), "RC notification is missing, duplicated or not tied to graph growth")
            detail = {"matrix": graph["matrix"], "union_performed": bool(union), "added_unique_entries": added, "graph": graph}
            if union:
                notification, change = group[0][1], group[1][1]
                require(change.get("handler") == "ns_exo_outer_inner_post_galerkin_v1" and all(change.get(k) == "1" for k in
                    ("preflight", "commit", "singleis_setter_called", "state_order_is_not_qualification")), "Missing completed registered RC notification")
                require(notification.get("scope") == "rank_local_known_registry" and whole(notification, "outer_seen") == 1,
                        "RC notification has wrong rank-local registry scope")
                for prefix in ("outer", "inner_post"):
                    seen, matched, invalidated, domains = (whole(notification, prefix + "_" + key) for key in ("seen", "matched", "invalidated", "asm_domains"))
                    require(invalidated == matched <= seen <= 1 and domains <= matched, "RC notification registry counts disagree")
                require(whole(notification, "inner_post_seen") == int(method != "ras"), "RC local/coarse owner registry differs")
                flags = {key: whole(notification, key) for key in ("galerkin_product_matched", "galerkin_product_dropped", "galerkin_rebuild_pending", "coarse_ksp_preserved", "coarse_vectors_preserved", "physical_coarse_retained")}
                require(all(v in (0, 1) for v in flags.values()) and flags["galerkin_product_matched"] == flags["galerkin_product_dropped"] and
                        flags["coarse_ksp_preserved"] == flags["coarse_vectors_preserved"] == flags["galerkin_product_dropped"] and
                        flags["galerkin_product_dropped"] <= flags["galerkin_rebuild_pending"], "RC coarse product lifecycle flags disagree")
                require((method == "hand" or not any(flags[k] for k in flags if k != "physical_coarse_retained")) and
                        flags["physical_coarse_retained"] == int(method == "centerline"), "RC coarse mode differs from actual method")
                detail.update(notification=notification, product_flags=flags)
            details.append(detail)
        callbacks.append({"callback": callback, "roles": details})
    return dict(passed=True, scope="actual callback records and rank-local notification acknowledgements; not factor-event or field-equivalence evidence",
                callbacks=callbacks, completed_ijacobian_callbacks=len(callbacks),
                graph_growth_notifications=len(records["rc_graph_pattern_change"]),
                no_growth_roles=sum(not r["union_performed"] for c in callbacks for r in c["roles"]),
                limitation="No-union callbacks do not exercise warm graph invalidation. Physical-retained is the source mode acknowledgement, not proof of a materialized coarse factor.")
