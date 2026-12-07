"""Closed RC qualification registry. No caller can register a cohort or gate.

Four small native job closures qualify this fixed application and PETSc build.
Each process count has separate mesh, linear and transient results.
Old requests without policy_id retain their separate schema1 implementation.
"""
import copy
import importlib.util
from pathlib import Path, PurePosixPath
import re
import sys

POLICY_ID = "rc_registered_cpu_aij_v1"
PROFILE_NAME = "controlled_rc_graph"
# Loader reviews include the executable and build receipt of the application.
# The numerical qualifications and the shared NEON shell profile are separate.
CANDIDATE_LOADER_REVIEW = {
    "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/runtime-profiles/szcs-neon-v4-20261120/review-003/loader-review.json",
    "bytes": 8210,
    "sha256": "ce459175af2188d482bb737bb3fe1eb7d7ca0494b9f9b033b82e4bfcf439c780",
}
COHORT_KEYS = frozenset(("source_commit", "numerical_source_sha256", "binary_sha256",
                         "actual_libpetsc_sha256", "build_receipt_sha256"))
GATES = ("generic_lifecycle", "production_pair", "six_ts", "coarse_cache")
PETSC_SHA = "48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502"

# Source-owned constants only. Templates, CLI JSON, successful compile receipts
# and an old f623 qualification cannot populate this registry at runtime.
REGISTRATION = {
    "capacity_finalizer_sha256": "bccc1a7d0fde4c502576a9993bf1d912e875ef513cb06a216d5c76274598b4c7",
    "cohort": {
        "actual_libpetsc_sha256": "48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502",
        "binary_sha256": "21498cfc3c8f7166749f20d435e4c6c8385ec975671acce761140fef8ccdbf83",
        "build_receipt_sha256": "231a00aa8e4fdf8a637cc7094743f35466427d8d2b740d0d8717b4aef1500797",
        "numerical_source_sha256": "183999c89bb0135435937ab1f4de83db1acdb5a5e6732aa448e5dfe2b683ad70",
        "source_commit": "9d1c360ad75324da1ac157012a55f5d5de7ab115"
    },
    "gate_contracts": {
        "coarse_cache": {
            "kind": "ns_exo_coarse_cache_lifecycle_validation",
            "native_job_id": "2190956",
            "native_terminal": {
                "bytes": 4232,
                "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-coarse-cache-lifecycle-sdk-20261120/sdk-004/preparation-004/independent-observation-2190956/native-002.stdout",
                "sha256": "8b3ddbf2f92e8076f160067996d12f8287cb963a33d75ab8341c858d36859c46"
            },
            "result": {
                "bytes": 1332,
                "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-coarse-cache-lifecycle-sdk-20261120/sdk-004/preparation-004/execution/batch/validation.json",
                "sha256": "44050b33e2e533ac140d1bc7eded43757f46fe77fd614cf55e9c77f64aac47b7"
            },
            "scope": "synthetic_centerline_cache_api_lifecycle_only"
        },
        "generic_lifecycle": {
            "kind": "ns_exo_rc_registered_generic_admission",
            "native_job_id": "2189764",
            "native_terminal": {
                "bytes": 4229,
                "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-rc-lifecycle-driver-dev-20261120/sdk-009/controls-registered-generic-001/terminal-json-001/native.stdout",
                "sha256": "e9f941bfac16cec0385c27b88e24649edce3b8fa80c9d9da10339ecee0253e37"
            },
            "result": {
                "bytes": 2383,
                "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-rc-lifecycle-driver-dev-20261120/sdk-009/controls-registered-generic-001/root-independent-terminal-002/generic-admission.json",
                "sha256": "8b73194c175934c7b3f0aeb8cd10186352a0cada4751a297035840da815ffaba"
            },
            "scope": "Matched-reference standalone direct CPU-AIJ PC lifecycle with one deduplicated ASM; actual P1/P2/P4, not FEM/coarse/PDE/performance qualification"
        },
        "production_pair": {
            "kind": "ns_exo_wk_rc_production_pair_gate",
            "native_job_id": "2190280",
            "native_terminal": {
                "bytes": 4226,
                "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-rc-registered-integrated-v4-dev-20261120/ns-exo/runs/ddconf/controls/wk-rc-production-pair-v4-001/terminal-json-001/native.stdout",
                "sha256": "890fb4523514f9fb64468bf554ee46104f7ce849288d890d0019568194102b1c"
            },
            "result": {
                "bytes": 26546,
                "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-rc-registered-integrated-v4-dev-20261120/ns-exo/runs/ddconf/controls/wk-rc-production-pair-v4-001/agent-terminal-001/production-pair-gate.json",
                "sha256": "1dd339aa243ff6db7c20d74a819be31632e7877a6dd1e3dcc9ff6757e691741d"
            },
            "scope": "One small production RAS on/off graph union, complete stored CSR and physical J/RHS/constraints/true residuals; no old4c or transient equivalence inferred"
        },
        "six_ts": {
            "kind": "ns_exo_small_transient_validation",
            "native_job_id": "2190606",
            "native_terminal": {
                "bytes": 4202,
                "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-rc-registered-integrated-v4-dev-20261120/ns-exo/runs/ddconf/controls/rc-six-ts-v4-001/terminal-json-001/native.stdout",
                "sha256": "4420f34cc8d41a71e89cdb5e33705b6c5e28e210eaf84e1b658802bbb1a67640"
            },
            "result": {
                "bytes": 235634,
                "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-rc-registered-integrated-v4-dev-20261120/ns-exo/runs/ddconf/controls/rc-six-ts-v4-001/execution/controller/transient-gate.json",
                "sha256": "c83ad91274f6e1510f201cf5685f439309e0dbefbafccc039a3bb7bad1485d52"
            },
            "scope": "six tiny three-step storage/method executions, not P128/P256 or complete-field equality"
        }
    },
    "owned_processes_common": {
        "bytes": 23035,
        "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-rc-registered-integrated-v4-dev-20261120/ns-exo/experiments/ddconf/runtime_probe_common.py",
        "sha256": "4a5fd7ef65749b50a92b9ce48ec3c5eeb4f0ed01c7a45809dcf090862c17006d"
    },
    "owned_processes_regression": {
        "bytes": 4147,
        "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-rc-registered-integrated-v4-dev-20261120/ns-exo/build/owned-process-race-check.json",
        "sha256": "68ae8002f841090063b66a0a7036ddb2979512fa092b15ee1b8b8449e9462f5b"
    },
    "owned_processes_source": {
        "bytes": 5271,
        "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-rc-registered-integrated-v4-dev-20261120/ns-exo/experiments/ddconf/runtime_probe_processes.py",
        "sha256": "5d12a9ae02b1ab7c3dea5715331e216ee844547f95e39c3b66cde7ab653f7df2"
    },
    "qualification_bundle": {
        "bytes": 5903,
        "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-rc-registered-integrated-v4-dev-20261120/controls/root-four-gates-2190956/qualification-bundle.json",
        "sha256": "4e0cad5cc69406cb9d3cc0468366c84afbd455b6d11902a637cdabe779ce1e8a"
    },
    "source_contract": {
        "bytes": 8216,
        "path": "/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-rc-registered-integrated-v4-dev-20261120/controls/root-source-contract-001.json",
        "sha256": "aed3be17e28a8989c128a9706e0095d9f2240490f701d7a8df7e01c9caba6443"
    }
}


def require(value, message):
    if not value:
        raise ValueError("RC_POLICY_UNQUALIFIED: " + message)


def descriptor(value):
    return (isinstance(value, dict) and isinstance(value.get("path"), str) and
            (Path(value["path"]).is_absolute() or PurePosixPath(value["path"]).is_absolute()) and
            type(value.get("bytes")) is int and value["bytes"] > 0 and
            re.fullmatch("[0-9a-f]{64}", str(value.get("sha256", ""))) is not None)


def registered():
    value = REGISTRATION
    require(isinstance(value, dict) and set(value) == {"cohort", "qualification_bundle", "source_contract",
            "capacity_finalizer_sha256", "gate_contracts", "owned_processes_source", "owned_processes_common",
            "owned_processes_regression"}, "fixed RC registry is not populated")
    cohort = value["cohort"]
    require(isinstance(cohort, dict) and set(cohort) == COHORT_KEYS and
            re.fullmatch("[0-9a-f]{40}", str(cohort.get("source_commit", ""))) is not None and
            all(re.fullmatch("[0-9a-f]{64}", str(cohort.get(k, ""))) for k in COHORT_KEYS - {"source_commit"}) and
            cohort["actual_libpetsc_sha256"] == PETSC_SHA, "fixed application tuple is missing/unreviewed")
    require(all(descriptor(value[key]) for key in ("qualification_bundle", "source_contract", "owned_processes_source",
                                                 "owned_processes_common", "owned_processes_regression")) and
            re.fullmatch("[0-9a-f]{64}", str(value["capacity_finalizer_sha256"])), "fixed qualifier/source/finalizer pins are missing")
    contracts = value["gate_contracts"]
    require(isinstance(contracts, dict) and set(contracts) == set(GATES), "all four fixed gate contracts are required")
    for name in GATES:
        item = contracts[name]
        require(isinstance(item, dict) and set(item) == {"result", "kind", "scope", "native_terminal", "native_job_id"} and
                descriptor(item["result"]) and descriptor(item["native_terminal"]) and
                re.fullmatch("[0-9]+", str(item["native_job_id"])) is not None and type(item["native_job_id"]) is str and
                isinstance(item["kind"], str) and item["kind"] and isinstance(item["scope"], str) and item["scope"],
                "fixed original " + name + " contract is missing")
    return copy.deepcopy(value)


def select(request):
    """Return None only for a legacy request without any policy selector."""
    require(isinstance(request, dict), "request must be an object")
    if "policy_id" not in request:
        require(request.get("schema_version") != 2, "schema2 requires the explicit fixed policy")
        return None
    require(request.get("schema_version") == 2 and type(request["schema_version"]) is int and
            request["policy_id"] == POLICY_ID, "unknown policy/schema; no legacy fallback")
    return registered()


def cohort(request, legacy):
    selected = select(request) if request is not None else None
    return copy.deepcopy(legacy if selected is None else selected["cohort"])


def profile(request):
    return "controlled" if select(request) is None else PROFILE_NAME


def validate_selector(request):
    selected = select(request)
    if selected is not None:
        require(request.get("cohort") == selected["cohort"] and request.get("profile_name") == PROFILE_NAME,
                "request cannot choose another cohort/profile")
    return selected


def validate_profile(base, request):
    if select(request) is None:
        return
    profiles = base.get("profiles", {})
    original = profiles.get("controlled", {}).get("argv")
    selected = profiles.get(PROFILE_NAME, {})
    require(isinstance(original, list) and selected.get("argv") == original + ["-wk_rc_preallocate_graph", "true"] and
            selected.get("construction_policy") == "rc_graph_preallocation_on", "protected named profile differs")


def qualifications(request, pin, read):
    """Hash the fixed small original proofs; never reinterpret old schemas.

    ROOT's exact bundle closes independently reviewed generic, production,
    transient and coarse-cache originals. Their kinds/scopes/FPs are fixed in
    source after success, rather than accepted from caller-supplied booleans.
    """
    selected = select(request)
    require(selected is not None, "RC qualifications called on legacy request")
    ref = request.get("files", {}).get("rc_qualification")
    require(ref == selected["qualification_bundle"], "request does not reference the fixed ROOT bundle")
    proofs = [pin(ref, selected["qualification_bundle"]["sha256"])]
    bundle = read(proofs[0]["path"])
    require(bundle.get("schema_version") == 1 and bundle.get("kind") == "ns_exo_rc_candidate_qualification_bundle" and
            bundle.get("scope") == "fixed_registered_rc_candidate_small_qualification" and bundle.get("passed") is True and
            bundle.get("policy_id") == POLICY_ID and bundle.get("cohort") == selected["cohort"] and
            bundle.get("qualified_profiles") == [PROFILE_NAME] and bundle.get("source_contract") == selected["source_contract"] and
            bundle.get("owned_processes_source") == selected["owned_processes_source"] and
            bundle.get("owned_processes_common") == selected["owned_processes_common"] and
            bundle.get("owned_processes_regression") == selected["owned_processes_regression"] and
            bundle.get("gate_contracts") == selected["gate_contracts"], "fixed ROOT bundle identity/scope differs")
    for key in ("owned_processes_source", "owned_processes_common", "owned_processes_regression"):
        proofs.append(pin(selected[key], selected[key]["sha256"]))
    require(read(proofs[-1]["path"]).get("passed") is True, "fixed outer helper regression did not pass")
    proofs.append(pin(selected["source_contract"], selected["source_contract"]["sha256"]))
    source = read(proofs[-1]["path"])
    require(source.get("kind") == "ns_exo_rc_reviewed_source_contract" and source.get("passed") is True and
            source.get("cohort") == selected["cohort"] and source.get("profile_name") == PROFILE_NAME,
            "fixed RC source review is not complete")
    for name in GATES:
        contract = selected["gate_contracts"][name]
        proof = pin(contract["result"], contract["result"]["sha256"])
        gate = read(proof["path"]); proofs.append(proof)
        require(gate.get("kind") == contract["kind"] and gate.get("scope") == contract["scope"] and gate.get("passed") is True,
                "original " + name + " result is not its fixed passed gate")
        terminal = pin(contract["native_terminal"], contract["native_terminal"]["sha256"])
        native = read(terminal["path"]); proofs.append(terminal)
        rows = native.get("data", {}).get("successData", [])
        require(isinstance(rows, list) and len(rows) == 1 and rows[0].get("state") == "SUCCEEDED" and
                str(rows[0].get("jobId")) == contract["native_job_id"] and
                type(rows[0].get("exitCode")) is int and rows[0]["exitCode"] == 0 and
                type(rows[0].get("jobExitCode")) is int and rows[0]["jobExitCode"] == 0,
                "original " + name + " native terminal is not successful")
    return ({"passed": True, "policy_id": POLICY_ID, "scope": "fixed small qualification only; no large PDE acceptance",
             "qualified_profile": PROFILE_NAME, "qualification_bundle": proofs[0], "large_pde_success": None}, proofs)


def outer_owner(request, legacy_owner, pin):
    """Select only the fixed RC outer cleanup helper, never hardware-worker code."""
    selected = select(request) if request is not None else None
    if selected is None:
        return legacy_owner, []
    record = pin(selected["owned_processes_source"], selected["owned_processes_source"]["sha256"])
    common = pin(selected["owned_processes_common"], selected["owned_processes_common"]["sha256"])
    # The outer controller owns this import. Hardware workers and frozen
    # validators run in separate interpreters with their original SDK imports.
    # Never overwrite an already imported module, including a byte-identical
    # leaf at another SDK path: it is not the registered APP common identity.
    actual_common = sys.modules.get("runtime_probe_common")
    if actual_common is None:
        spec = importlib.util.spec_from_file_location("runtime_probe_common", common["path"])
        actual_common = importlib.util.module_from_spec(spec)
        require("runtime_probe_common" not in sys.modules, "outer common import collision")
        sys.modules["runtime_probe_common"] = actual_common
        spec.loader.exec_module(actual_common)
    require(actual_common is not None and isinstance(getattr(actual_common, "__file__", None), str),
            "actual imported outer helper common is unavailable")
    require(Path(actual_common.__file__).resolve() == Path(common["path"]).resolve(),
            "outer helper common is not the registered APP source")
    actual_ref = dict(common, path=str(Path(actual_common.__file__).resolve()))
    actual_ref = pin(actual_ref, common["sha256"])
    spec = importlib.util.spec_from_file_location("fixed_rc_gate_owned_processes", record["path"])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    require(module.require is actual_common.require and sys.modules.get("runtime_probe_common") is actual_common,
            "outer helper imported a different common object")
    pin(record, record["sha256"])
    pin(common, common["sha256"])
    pin(actual_ref, common["sha256"])
    return module.OwnedProcesses, [record, common, actual_ref]


def require_capacity_finalizer(request, sha, legacy):
    selected = select(request)
    if selected is None:
        require(sha in legacy, "no reviewed legacy capacity finalizer")
    else:
        require(sha == selected["capacity_finalizer_sha256"], "new RC cohort needs its own fresh same-P capacity finalizer")


def template_selector(value):
    """A deliberately non-executable template, not a successful registration."""
    result = copy.deepcopy(value)
    result.update(schema_version=2, policy_id=POLICY_ID, cohort=None, profile_name=PROFILE_NAME)
    for name in ("consumer", "consumer_native", "consumer_profile", "six_ts"):
        result.get("files", {}).pop(name, None)
    result.setdefault("files", {})["rc_qualification"] = None
    result["files"]["profile_review"] = copy.deepcopy(CANDIDATE_LOADER_REVIEW)
    return result
