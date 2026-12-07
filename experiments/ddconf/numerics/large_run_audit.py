#!/usr/bin/env python3
"""Independently audit recorded construction, frozen solves and three TS steps.

Standard library only. Does not import the experiment entry's acceptance code,
run MPI, export a large matrix, or reinterpret failed elapsed time as speedup.
"""
import argparse
import collections
import hashlib
import itertools
import json
import math
from pathlib import Path, PurePosixPath
import re
import shlex

SHA = re.compile(r"[0-9a-f]{64}")
BASE_TRANSPORT_KEYS = frozenset("UCX_TLS UCX_NET_DEVICES UCX_SHM_DEVICES UCX_SELF_DEVICES UCX_UNIFIED_MODE UCX_MEMTYPE_CACHE UCX_IB_GID_INDEX UCX_IB_ADDR_TYPE UCX_MAX_RNDV_RAILS UCX_RNDV_THRESH OMPI_MCA_pml OMPI_MCA_btl OMPI_MCA_coll OMPI_MCA_coll_hcoll_enable OMPI_MCA_coll_ucc_enable OMPI_MCA_coll_ucg_enable".split())
LEGAL_KSP = {"CONVERGED_RTOL", "CONVERGED_ATOL", "CONVERGED_RTOL_NORMAL", "CONVERGED_ATOL_NORMAL", "CONVERGED_HAPPY_BREAKDOWN"}
LEGAL_SNES = {"CONVERGED_FNORM_ABS", "CONVERGED_FNORM_RELATIVE", "CONVERGED_SNORM_RELATIVE"}
CRITICAL_RECORDS = ("mesh", "transfer", "transfer_remote", "transfer_assembly", "asm", "smoothers", "coarse_factor", "ready", "system", "linear", "frozen", "transient")
REVIEWED_NUMERICS = "5588063cab77e0b554a7490fc58c7bd2bdda61ae1e26f52e9cc5acb2648ac12c"
REVIEWED_PETSC = "48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502"
REVIEWED_SOLVER_FILES = {"src/fem/ns_exo_overlap_test.cxx": "9761085c96fca198570cab585da2eef75d57bf53fe558f8c2adf0962c84551a8",
                         "src/fem/centerline_pc.cxx": "a5b9f6c38df2f6462eec8ed689d913564a113e28032c15c81e108ce6fa91532c"}
# Each entry binds the reviewed solve/startup protocol to actual source bytes.
# Additional numerical implementations require independent source review and
# their own explicit entry; a caller-supplied cohort cannot extend this set.
REVIEWED_SOURCE_CONTRACTS = {
    REVIEWED_NUMERICS: REVIEWED_SOLVER_FILES,
    # Cellwise tensor + eager collective coordinate setup (96649af). The
    # frozen/BDF2 startup and local/coarse apply control flow are unchanged.
    # Actual helper gate2185501 passed; production PDE gates remain separate.
    "f623735c2cf65f4f2ef41fa40f12265afd29e04089b8c041fe6ac945d6f374c6": {
        "src/fem/ns_exo_overlap_test.cxx": "36d297eb717af8a4e3b279fd7ea0b8516c83778dc65a01a1fd0cfc95920f71cf",
        "src/fem/centerline_pc.cxx": "a5b9f6c38df2f6462eec8ed689d913564a113e28032c15c81e108ce6fa91532c",
    },
    # Actual integrated v4 clean build (9d1c360). Original frozen/BDF2 startup
    # and all 25 pre-existing coarse routines are preserved. This registers
    # the source protocol; actual FEM/coarse/TS/large gates remain separate.
    "183999c89bb0135435937ab1f4de83db1acdb5a5e6732aa448e5dfe2b683ad70": {
        "src/fem/ns_exo_overlap_test.cxx": "c99cb8dcf0787e2e154c5b6755e1652735b0eb0fab788744dbed99050b2847fc",
        "src/fem/centerline_pc.cxx": "3f7d8845559d8f942ac4d9f4357c18129b2f6f055e53e11da162052c85e263a8",
        "src/fem/centerline_pc.hxx": "cf6210cde294e825abebac66b34114ad345c345e365a29c0568f9f23425852c7",
        "src/fem/wk_rc_graph_preallocation.hxx": "eda03ce68c19a5a345bcce210d9d20f29dedd0fd1299634ef708bb7d670f197d",
        "src/fem/fine_pattern_pc.hxx": "602e136c4731675760992ff780eed8d05ce2ee2f9c0bff3b4227f9c18f8eb50c",
    },
}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def signature(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def fingerprint(path):
    path = Path(path)
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return {"path": str(path.resolve()), "bytes": path.stat().st_size, "sha256": digest.hexdigest()}


def read(path):
    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("Duplicate JSON key: " + key)
            value[key] = item
        return value
    def real(token):
        value = float(token)
        if not math.isfinite(value):
            raise ValueError("Nonfinite JSON number: " + token)
        return value
    def constant(token):
        raise ValueError("Nonfinite JSON constant: " + token)
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique, parse_float=real, parse_constant=constant)


def finite(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


def integer(value):
    number = finite(value)
    return int(number) if number is not None and number.is_integer() else None


def valid_fp(value):
    return isinstance(value, dict) and SHA.fullmatch(str(value.get("sha256", ""))) is not None and type(value.get("bytes")) is int and value["bytes"] > 0


def same_file(left, right):
    return valid_fp(left) and valid_fp(right) and all(left[key] == right[key] for key in ("bytes", "sha256"))


class Resolver:
    """Resolve archived small proofs. Never scans a multi-GB mesh or library."""
    def __init__(self, indices=()):
        self.archives = {}
        self.indices = [fingerprint(path) for path in indices]
        for path in indices:
            data = read(path)
            rows = data["files"] if isinstance(data, dict) else data
            if not isinstance(rows, list):
                raise ValueError("Expected a list of archived proof files")
            for row in rows:
                remote = row["remote_path"]
                if remote in self.archives and self.archives[remote]["sha256"] != row["sha256"]:
                    raise ValueError("Conflicting archive identity: " + remote)
                self.archives[remote] = row

    def locate(self, remote):
        if remote in self.archives:
            path = Path(self.archives[remote]["archive_path"])
            if not same_file(fingerprint(path), self.archives[remote]):
                raise ValueError("Archived proof changed: " + remote)
            return path
        path = Path(remote)
        if not path.is_file():
            raise ValueError("Required small proof is unavailable: " + remote)
        return path

    def proof(self, record):
        if not valid_fp(record) or not isinstance(record.get("path"), str):
            raise ValueError("Incomplete small proof fingerprint")
        path = self.locate(record["path"])
        if not same_file(fingerprint(path), record):
            raise ValueError("Small proof fingerprint differs: " + record["path"])
        return read(path)


def option_map(argv):
    if not isinstance(argv, list) or not all(isinstance(token, str) for token in argv):
        raise ValueError("PETSc argv must contain strings")
    values, index = {}, 0
    while index < len(argv):
        token = argv[index]
        if not isinstance(token, str) or not token.startswith("-"):
            raise ValueError("Unpaired or malformed PETSc option token")
        if "=" in token:
            key, value = token.split("=", 1)
        elif index + 1 < len(argv) and (not argv[index + 1].startswith("-") or finite(argv[index + 1]) is not None):
            key, value, index = token, argv[index + 1], index + 1
        else:
            key, value = token, True
        values[key] = value
        index += 1
    return values


def normalized(value):
    if value is True or str(value).lower() == "true":
        return True
    if value is False or str(value).lower() == "false":
        return False
    number = finite(value)
    return (0.0 if number == 0 else number).hex() if number is not None else value


def centerline_geometry(meta, options, effective, text, mesh, transfer):
    """Identify the actual graph coarse space, without calling it a tetra mesh.

    ClLoadGraph reads coordinates/radii/segments/terminals from the recorded
    graph. Runtime prints identify the chosen operator, basis and pressure
    support. Missing legacy prints remain unknown instead of inferred defaults.
    """
    unknown = {"status": "unknown_graph_basis", "identity": None,
               "scope": "1D graph coarse space; no Steiner tetrahedral generation"}
    def one(pattern, name):
        matches = set(re.findall(pattern, text, re.M))
        if len(matches) != 1:
            raise ValueError("actual centerline " + name + " is absent or inconsistent")
        return next(iter(matches))
    try:
        if not options.get("-centerline"):
            raise ValueError("recorded centerline graph input is absent")
        graph = input_record(meta, str(options["-centerline"]).removeprefix(project_root(meta) + "/"))
        if not valid_fp(graph):
            raise ValueError("centerline graph content fingerprint is incomplete")
        search, basis = one(r"^centerline modes: search=(bvh|bin24) velocity_basis=(nodal|segment)\s*$", "search/basis")
        operator, gamma = one(r"^centerline: operator=(1D Stokes beta=0|Galerkin E\^T J E) composition=\S+ weight=\S+ gamma=(\S+) Ro=\[", "operator/gamma")
        coarse, fine, support = one(r"^centerline transfer: coarse=(\d+) fine=(\d+) .* pressure support=(lumen|inscribed disk) mean zeta=", "transfer support")
        nodes, segments, terminals, inlets, outlets, dofs = one(r"^centerline: n=(\d+) segs=(\d+) terminals=(\d+) \(inlets (\d+) outlets (\d+)\)  1D dofs=(\d+)\s*$", "graph counts")
        counts = dict(zip(("nodes", "segments", "terminals", "inlets", "outlets", "dofs"), map(int, (nodes, segments, terminals, inlets, outlets, dofs))))
        if (any(counts[key] <= 0 for key in counts) or counts["terminals"] != counts["inlets"] + counts["outlets"] or
                int(coarse) != counts["dofs"] or int(coarse) != integer(transfer.get("coarse_dofs")) or
                int(fine) != integer(mesh.get("fine_dofs")) or finite(gamma) is None or float(gamma) <= 0):
            raise ValueError("actual centerline counts/gamma differ or are invalid")
        actual = {"search": search, "velocity_basis": basis, "operator": operator,
                  "pressure_support": support, "gamma_printed": normalized(gamma)}
        for key, observed in (("-centerline_search", search), ("-centerline_velocity_basis", basis)):
            if key in effective and effective[key] != observed:
                raise ValueError("actual centerline mode differs from " + key)
        for key, observed in (("-centerline_galerkin", operator == "Galerkin E^T J E"), ("-centerline_full_pressure", support == "lumen")):
            if key in effective:
                value = effective[key]
                boolean = value if type(value) is bool else {"true": True, "yes": True, "1": True, "false": False, "no": False, "0": False}.get(str(value).lower())
                if boolean is None or boolean != observed:
                    raise ValueError("actual centerline mode differs from " + key)
        parameters = {key: normalized(effective[key]) for key in ("-centerline_gamma", "-centerline_galerkin", "-centerline_full_pressure", "-centerline_search", "-centerline_velocity_basis") if key in effective}
        identity = {"kind": "graph_1d_coarse_space", "graph": {key: graph[key] for key in ("bytes", "sha256")},
                    "actual_modes": actual, "effective_parameters": parameters, "actual_graph_counts": counts}
        return {"status": "known_input_graph_basis", "identity": signature(identity), "definition": identity,
                "scope": "recorded graph bytes and actual 1D operator/transfer basis; no Steiner tetrahedral generation"}
    except (ValueError, KeyError, TypeError) as error:
        return {**unknown, "reason": str(error)}


def solver_observations(meta, options, effective, text, records):
    """Separate runtime records, option intent and reviewed-source defaults."""
    phase, method = meta.get("phase"), meta.get("method")
    inventory = meta.get("build", {}).get("receipt", {}).get("source_files", {})
    files = {row.get("path"): row.get("sha256") for row in inventory.get("files", [])}
    reviewed_files = REVIEWED_SOURCE_CONTRACTS.get(inventory.get("sha256"))
    known = reviewed_files is not None and all(files.get(key) == value for key, value in reviewed_files.items())
    errors = []
    requested = meta.get("composition")
    expected = "none" if method == "ras" else requested
    active = sorted({row.get("composition", "missing") for key in ("linear", "frozen") for row in records.get(key, [])})
    if phase in ("linear", "transient") and active != [expected]:
        errors.append("actual active composition differs from this method/request")
    dt = finite(options.get("-dt"))
    printed = [finite(value) for value in re.findall(r"^Time step dt = (\S+) \(TS \+ stabilization\)\s*$", text, re.M)]
    if phase in ("linear", "transient") and (not printed or dt is None or dt <= 0 or any(not relative_equal(value, dt, 5.1e-6) for value in printed)):
        errors.append("actual TS/stabilization dt print is absent or differs from explicit -dt")
    frozen = {"applicable": phase == "linear", "reviewed_source_contract": known,
              "rhs_definition": "-IFunction(dt/2, initial zero free vector, zero udot)" if known else "unknown source contract",
              "no_time_step_accepted": True if known else None}
    if phase == "linear":
        row = records.get("system", [{}])[-1]
        frozen.update(expected_time=dt / 2 if dt is not None and dt > 0 else None,
                      expected_shift=finite(2 / dt) if dt is not None and dt > 0 else None,
                      actual_time=finite(row.get("t")), actual_shift=finite(row.get("shift")))
        if known and not all(relative_equal(frozen[actual], frozen[expected]) for actual, expected in (("actual_time", "expected_time"), ("actual_shift", "expected_shift"))):
            errors.append("frozen startup t/shift differ from dt/2 and 2/dt")
    coarse = method != "ras"
    intent_keys = ("-ksp_type", "-ksp_pc_side", "-pc_type", "-pc_asm_type", "-pc_asm_dm_subdomains", "-sub_ksp_type", "-sub_pc_type", "-sub_pc_factor_levels", "-sub_pc_factor_shift_type", "-bench_post_ilu_levels", "-bench_coarse_weight", "-coarse_factor_solver", "-coarse_ksp_type", "-coarse_pc_type", "-coarse_pc_factor_mat_solver_type", "-ksp_view", "-coarse_ksp_view", "-sub_ksp_view")
    windows = records.get("coarse_factor", [])
    if any(finite(row.get("wall_s")) is None or finite(row["wall_s"]) < 0 for row in windows):
        errors.append("nonfinite/negative coarse setup/factor window")
    inference = {"status": "reviewed_source" if known else "unknown_source", "numerical_source_sha256": inventory.get("sha256"),
                 "matched_files": reviewed_files if known else {},
                 "local_applies_per_pc_apply": (2 if expected == "multiplicative" else 1) if known else None,
                 "coarse_defaults": {"ksp_type": "preonly", "pc_type": "lu", "factor_solver": "mumps", "prefix": "coarse_"} if known and coarse else None,
                 "post_factor_policy": ("independent_post_requested" if "-bench_post_ilu_levels" in effective else "reuse_inner") if known and expected == "multiplicative" else "not_applicable",
                 "scope": "source defaults and control flow; options can override defaults; not actual child KSP/factor introspection"}
    return {"errors": errors, "actual_observed": {"active_compositions": active, "printed_dt": printed, "asm": records.get("asm", []), "smoothers": records.get("smoothers", []),
                                                   "coarse_setup_windows": windows, "coarse_setup_window_count": len(windows),
                                                   "coarse_setup_window_sum_seconds": sum(finite(row.get("wall_s")) or 0 for row in windows)},
            "options_intent": {key: effective[key] for key in intent_keys if key in effective}, "source_inferred": inference, "frozen_startup": frozen,
            "view_limitations": ["options.txt records options database entries, not every runtime object default.",
                                 "Outer shell has no custom view; ksp_view does not introspect its inner ASM.",
                                 "coarse_ksp_view prints after every coarse KSPSolve; default ASCII ASM view shows rank-0 first block, not every rank/block.",
                                 "Setup-window count is not an independently measured numeric-factorization count."]}


def transfer_diagnostics(method, phase, records, text, ranks=None):
    """Report exact repairs versus remaining local projection, without domain claims."""
    applicable = method not in ("ras", "centerline") and phase != "mesh"
    if not applicable:
        return {"applicable": False, "complete": True, "scope": "no 3D nonnested transfer in this method/phase"}
    remote, assembly, errors = records.get("transfer_remote", []), records.get("transfer_assembly", []), []
    if not remote or not assembly:
        return {"applicable": True, "complete": False, "errors": ["missing actual remote/owner-P1 transfer diagnostics"], "remote": remote, "assembly": assembly}
    for row in remote:
        keys = ("moved_vertices", "queries", "repaired", "unresolved", "request_bytes", "response_bytes", "bytes", "bbox_logical_bytes", "counts_logical_bytes", "bbox_ranks")
        count = {key: integer(row.get(key)) for key in keys}
        if any(value is None or value < 0 for value in count.values()):
            errors.append("missing/negative/noninteger remote counts")
            continue
        if count["moved_vertices"] != count["repaired"] + count["unresolved"] or count["bytes"] != count["request_bytes"] + count["response_bytes"]:
            errors.append("remote repair/byte totals disagree")
        if count["repaired"] > count["queries"] or count["bbox_ranks"] < 1:
            errors.append("remote repair/query/rank counters are inconsistent")
        if ranks is not None and count["bbox_ranks"] != ranks:
            errors.append("remote bbox rank count differs from actual MPI launch")
        for key in ("comm_max_seconds", "total_max_seconds"):
            if finite(row.get(key)) is None or finite(row[key]) < 0:
                errors.append("nonfinite/negative remote timing")
    for row in assembly:
        owned, snapped = integer(row.get("owned_vertices")), integer(row.get("snapped_vertices"))
        if (row.get("owner_rows") != "1" or row.get("vertex_p1") != "1" or owned is None or owned < 1 or snapped is None or not 0 <= snapped <= owned or
                finite(row.get("max_snap")) is None or finite(row["max_snap"]) < 0 or finite(row.get("min_weight")) is None or finite(row["min_weight"]) < -1.e-6):
            errors.append("owner-P1 transfer counters/weights are invalid or unvalidated generic path was selected")
    if len(remote) == len(assembly) == 1 and integer(remote[0].get("unresolved")) != integer(assembly[0].get("snapped_vertices")):
        errors.append("remaining projected vertices differ from unresolved remote exact repairs")
    wrap_exact = [dict(zip(("exact", "total", "remaining"), map(int, values))) for values in re.findall(r"^wrap centroid: exact hits (\d+) / (\d+) remaining (\d+)\s*$", text, re.M)]
    wrap_remaining = [int(value) for value in re.findall(r"^wrap centroid: after NEAREST still-unassigned (\d+)\s*$", text, re.M)]
    return {"applicable": True, "complete": not errors, "errors": errors, "remote": remote, "assembly": assembly, "transfer": records.get("transfer", []),
            "wrap_centroid_exact": wrap_exact, "wrap_centroid_after_nearest_unassigned": wrap_remaining,
            "scope": "local/halo nearest support, global exact repair, then remaining local projection; no global coarse-domain membership proof",
            "limitations": ["Unresolved exact repairs retain local nearest projection when a support exists; this can depend on partition.",
                            "Nonzero projection is reported, not a new zero-projection acceptance threshold.", "These are interpolation-build statistics, not per-Krylov-iteration timings."]}


def check_snes_transient(text, options, final, linear, source_known, numerical_source_sha256=REVIEWED_NUMERICS):
    """The reviewed fresh BDF2/dt=.001/none, three-step protocol only."""
    errors, reasons = [], []
    protocol = (source_known and options.get("-ts_type") == "bdf" and integer(options.get("-ts_bdf_order")) == 2 and
                options.get("-ts_adapt_type") == "none" and relative_equal(finite(options.get("-dt")), .001, 1.e-14) and
                finite(options.get("-ts_time", 0)) == 0 and options.get("-snes_type") == "newtonls")
    if not protocol:
        errors.append("SNES count/completion scope requires reviewed fresh BDF2, dt=.001, adapt=none, t0=0, newtonls")
    if str(options.get("-snes_converged_reason", False)).lower() not in {"true", "1", "yes", "on"}:
        errors.append("actual nonlinear converged-reason reporting was not enabled")
    raw = [line.strip() for line in text.splitlines() if re.match(r"^\s*Nonlinear(?: \S+)? solve\b", line)]
    pattern = re.compile(r"Nonlinear(?: (\S+))? solve (converged|did not converge) due to (\S+) iterations ([0-9]+)\s*")
    for number, line in enumerate(raw, 1):
        match = pattern.fullmatch(line)
        if not match:
            errors.append("malformed nonlinear reason line %d" % number)
            continue
        prefix, status, reason, iterations = match.groups()
        iterations = int(iterations)
        issues = []
        if prefix:
            issues.append("prefixed/nested SNES is outside this outer-newtonls protocol")
        if status != "converged" or reason not in LEGAL_SNES:
            issues.append("non-normal, failed or unmeasured nonlinear convergence reason")
        limit = integer(options.get("-snes_max_it"))
        if limit is None or not 0 <= iterations <= limit:
            issues.append("nonlinear iteration count exceeds the explicit original cap")
        reasons.append({"solve": number, "prefix": prefix, "reason": reason, "iterations": iterations, "passed": not issues, "errors": issues})
        errors.extend("SNES %d: %s" % (number, issue) for issue in issues)
    # TSBDF_Restart solves the initial half step in addition to each accepted
    # full step. This lower bound is source/protocol-specific, never generic TS.
    minimum = 4 if protocol else None
    if not reasons or (minimum is not None and len(reasons) < minimum):
        errors.append("missing nonlinear reasons including the BDF2 startup half-step (need at least four, not exactly three)")
    nonlinear_sum = sum(row["iterations"] for row in reasons)
    linear_values = [integer(row.get("iterations")) for row in linear]
    linear_sum = sum(linear_values) if all(value is not None and value >= 0 for value in linear_values) else None
    if integer(final.get("newton_iterations")) != nonlinear_sum:
        errors.append("raw SNES iteration sum differs from BENCH transient newton_iterations")
    if linear_sum is None or integer(final.get("linear_iterations")) != linear_sum:
        errors.append("outer KSP iteration sum differs from BENCH transient linear_iterations")
    return {"applicable": True, "passed": not errors, "reviewed_protocol": protocol, "minimum_reason_lines": minimum,
            "protocol_source_identity": {"numerical_source_sha256": numerical_source_sha256, "actual_libpetsc_sha256": REVIEWED_PETSC},
            "reason_lines": reasons, "nonlinear_iteration_sum": nonlinear_sum, "outer_ksp_iteration_sum": linear_sum, "errors": errors,
            "scope": "all captured outer reasons and cumulative counts for fresh controlled BDF2 three-step execution; no actual trajectory inferred from fixtures"}


def saved_options(path):
    tokens = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("-"):
            tokens.extend(shlex.split(line.split(" # (source:", 1)[0]))
    return option_map(tokens)


def bench_records(text):
    records = collections.defaultdict(list)
    for line in text.splitlines():
        match = re.match(r"^BENCH ([A-Za-z_]+)\s+(.*)$", line)
        if match:
            row = {}
            for token in match[2].split():
                if "=" in token:
                    key, value = token.split("=", 1)
                    if key in row:
                        raise ValueError("Duplicate BENCH field: " + key)
                    row[key] = value
            records[match[1]].append(row)
    return dict(records)


def relative_equal(left, right, rtol=1.e-11, atol=1.e-13):
    return left is not None and right is not None and math.isclose(left, right, rel_tol=rtol, abs_tol=atol)


def bc_coordinate_sample(text):
    rows, errors = [], []
    for line in text.splitlines():
        if not line.startswith("BcDataVerifyMeshCoords:"):
            continue
        match = re.fullmatch(r"BcDataVerifyMeshCoords: checked ([0-9]+) vertices, mismatches ([0-9]+) \(rank ([0-9]+)\)", line.strip())
        if not match:
            errors.append("malformed optional BC coordinate sample diagnostic")
            continue
        checked, mismatches, rank = map(int, match.groups())
        rows.append({"checked": checked, "mismatches": mismatches, "rank": rank, "raw": line})
        if not (0 <= mismatches <= checked <= 20) or rank != 0:
            errors.append("optional BC coordinate sample exceeds the reviewed rank0/20-local-vertex scope")
        if mismatches > 0:
            errors.append("observed BC coordinate sample mismatch requires independent investigation")
    return {"observed": bool(rows), "records": rows, "errors": errors,
            "no_observed_mismatch": not errors if rows else None, "global_bc_coverage_proved": False,
            "scope": "optional rank0 sample of at most20 local vertices; zero mismatches does not prove global BC sampling or inlet coverage"}


def check_linear(rows, options):
    errors, checks = [], []
    rtol, atol = finite(options.get("-ksp_rtol")), finite(options.get("-ksp_atol"))
    if rtol is None or atol is None or rtol <= 0 or atol < 0:
        return [], ["Missing/invalid explicit original KSP tolerances"]
    if str(options.get("-snes_ksp_ew", False)).lower() not in {"false", "0", "no", "off"}:
        return [], ["Per-solve dynamic KSP tolerances are unmeasured; profile tolerances cannot be assumed"]
    for count, row in enumerate(rows, 1):
        rhs, residual, relative, displayed = (finite(row.get(key)) for key in ("rhs_norm", "true_residual", "true_relative", "target"))
        target = max(atol, rtol * rhs) if rhs is not None and rhs >= 0 else None
        target = target if target is not None and math.isfinite(target) else None
        issues = []
        if integer(row.get("solve")) != count or integer(row.get("iterations")) is None or integer(row["iterations"]) < 0:
            issues.append("nonsequential solve number or invalid iteration count")
        limit = integer(options.get("-ksp_max_it"))
        if limit is None or limit < 1 or (integer(row.get("iterations")) is not None and integer(row["iterations"]) > limit):
            issues.append("iteration count exceeds the recorded original cap")
        if row.get("reason") not in LEGAL_KSP:
            issues.append("illegal or unsuccessful KSP reason")
        if finite(row.get("estimated_residual")) is None or finite(row["estimated_residual"]) < 0:
            issues.append("missing/nonfinite/negative estimated residual diagnostic")
        if target is None or target <= 0 or residual is None or residual < 0:
            issues.append("missing/nonfinite/negative norm or tolerance target")
        elif residual > target * (1 + 1.e-6):
            issues.append("true residual exceeds independently recomputed original target")
        if not relative_equal(displayed, target, rtol=1.e-12, atol=1.e-15):
            issues.append("displayed target disagrees with profile tolerances and this RHS norm")
        computed_relative = residual / rhs if residual is not None and rhs is not None and rhs > 0 else residual
        if not relative_equal(relative, computed_relative):
            issues.append("reported true relative residual disagrees with its norms")
        if row.get("passed") != "1":
            issues.append("solver explicitly reported a failed linear solve")
        if finite(row.get("wall_s")) is None or finite(row["wall_s"]) < 0:
            issues.append("invalid monitor timing")
        checks.append({"solve": count, "passed": not issues, "reason": row.get("reason"), "rhs_norm": rhs,
                       "true_residual": residual, "independent_target": target, "displayed_target": displayed, "errors": issues})
        errors.extend("linear %d: %s" % (count, issue) for issue in issues)
    return checks, errors


def runtime_identity(launch):
    pm, rows = launch.get("process_manager"), launch.get("rank_records", [])
    ranks = launch.get("actual_ranks")
    if not isinstance(pm, str) or not pm or type(ranks) is not int or len(rows) != ranks or sorted(row.get("rank", -1) for row in rows) != list(range(ranks)):
        return {"status": "unknown", "reason": "incomplete actual PM/rank records"}
    hosts, configurations = collections.defaultdict(collections.Counter), {}
    for row in rows:
        capture = row.get("transport_environment", {})
        keys, values = capture.get("recorded_keys", []), capture.get("values", {})
        if (capture.get("schema_version") != 1 or capture.get("stage") != "after_launcher_before_exec" or
                not isinstance(keys, list) or keys != sorted(set(keys)) or not BASE_TRANSPORT_KEYS.issubset(keys) or
                not isinstance(values, dict) or set(values) != set(keys) or
                not all(value is None or isinstance(value, str) for value in values.values()) or not isinstance(row.get("host"), str)):
            return {"status": "unknown", "reason": "actual wrapper environment capture is incomplete"}
        identifier = signature({"recorded_keys": keys, "values": values})
        configurations[identifier] = {"recorded_keys": keys, "values": values}
        hosts[row["host"]][identifier] += 1
    host_shapes = sorted([sorted(counts.items()) for counts in hosts.values()])
    common = {"process_manager": pm, "transport_configurations": sorted(configurations.values(), key=lambda item: canonical(item))}
    full = dict(common, actual_ranks=ranks, ranks_per_host_shape=sorted(sum(counts.values()) for counts in hosts.values()), host_environment_shapes=host_shapes)
    return {"status": "known", "process_manager": pm, "actual_ranks": ranks, "actual_hosts_count": len(hosts),
            "ranks_per_host_shape": full["ranks_per_host_shape"], "fingerprint_sha256": signature(full),
            "transport_sha256": signature(common), "scope": "wrapper process environment and layout shape, not UCX final wire selection or hardware identity"}


def project_root(meta):
    output = str(meta.get("output", "")).replace("\\", "/")
    if "/runs/ddconf/" not in output:
        raise ValueError("Cannot identify the recorded project input namespace")
    return output.split("/runs/ddconf/", 1)[0]


def input_record(meta, name):
    name = str(name).replace("\\", "/")
    candidates = [row for row in meta.get("inputs", []) if str(row.get("path", "")).replace("\\", "/") == name]
    if len(candidates) != 1 or not valid_fp(candidates[0]):
        raise ValueError("Missing/ambiguous frozen input identity: " + name)
    return candidates[0]


def physics_options(options):
    excluded = {"-mesh", "-bc_source_mesh", "-bc_config", "-mesh_coarse", "-centerline", "-mesh_coarse_repart", "-mesh_repart_both",
                "-mesh_coarsen_serial_first", "-mesh_fine_overlap", "-mesh_coarse_overlap", "-petscpartitioner_type", "-dm_distribute_overlap",
                "-dm_plex_filename", "-dm_plex_name", "-dm_plex_hash_location", "-skip_petscrc", "-options_view_file", "-log_view"}
    prefixes = ("-bench_", "-centerline_", "-coarse_", "-parmmg_", "-mesh_coarsen_", "-mesh_transfer_", "-dm_plex_metric_", "-pc_", "-sub_", "-post_", "-ksp_", "-snes_")
    return {key: normalized(value) for key, value in options.items() if key not in excluded and not key.startswith(prefixes)}


def ldd_paths(record):
    text = str(record.get("output", record.get("stdout", "")))
    return {name: str(PurePosixPath(path)) for name, path in re.findall(r"^\s*(\S+)\s+=>\s+(/\S+)", text, re.M)}


def provenance(meta, result, launch, resolver, options):
    errors, root = [], project_root(meta)
    source, after = meta.get("source", {}), meta.get("source_after", {})
    if source.get("clean") is not True or source != after or re.fullmatch(r"[0-9a-f]{40}", str(source.get("commit", ""))) is None:
        errors.append("clean source identity was not preserved")
    receipt = meta.get("build", {}).get("receipt", {})
    build_record = {"path": root + "/" + str(meta.get("build", {}).get("path", "")), "sha256": meta.get("build", {}).get("sha256"), "bytes": 0}
    build_path = resolver.locate(build_record["path"])
    if fingerprint(build_path)["sha256"] != build_record["sha256"] or read(build_path) != receipt:
        errors.append("actual build receipt differs from the embedded record")
    inventory = receipt.get("source_files", {})
    if (meta.get("build", {}).get("validated") is not True or receipt.get("passed") is not True or not inventory.get("files") or signature(inventory["files"]) != inventory.get("sha256") or
            inventory.get("sha256") != receipt.get("source_files_after", {}).get("sha256")):
        errors.append("invalid numerical source/build inventory")
    binary = meta.get("executable", {}).get("sha256")
    if not SHA.fullmatch(str(binary)) or receipt.get("executable", {}).get("sha256") != binary:
        errors.append("build and executed binary identities differ")
    libraries = {}
    for key in ("petscconf", "petscvariables", "libpetsc", "actual_libpetsc"):
        expected, actual = receipt.get("dependencies", {}).get(key, {}), launch.get("dependency", {}).get(key, {})
        if not same_file(expected, actual) or not same_file(meta.get("dependencies", {}).get(key, {}), actual):
            errors.append("build/runtime " + key + " content identity differs")
        else:
            libraries[key] = {field: actual[field] for field in ("bytes", "sha256")}
    actual_lib = launch.get("dependency", {}).get("actual_libpetsc", {})
    ldd = launch.get("dependency", {}).get("ldd", {})
    linked = ldd_paths(ldd)
    if (actual_lib.get("source") != "ldd" or not actual_lib.get("resolved_path") or
            str(PurePosixPath(actual_lib.get("path", ""))) not in [path for name, path in linked.items() if name.startswith("libpetsc")]):
        errors.append("actual loader-selected PETSc library was not captured")
    if not linked or linked != ldd_paths(meta.get("dependencies", {}).get("ldd", {})) or linked != ldd_paths(receipt.get("dependencies", {}).get("ldd", {})):
        errors.append("actual runtime dynamic-library resolution differs from the build/prelaunch capture")
    evidence = result.get("evidence_acceptance", {})
    for key in ("passed", "source_unchanged", "input_unchanged", "cache_proofs_unchanged", "executable_unchanged"):
        if evidence.get(key) is not True:
            errors.append("public evidence did not preserve " + key)
    requested = meta.get("request", {}).get("ranks")
    if launch.get("passed") is not True or launch.get("status") != "passed" or launch.get("actual_ranks") != requested:
        errors.append("actual launch/rank acceptance did not pass")
    if result.get("evidence_acceptance", {}).get("launch", {}).get("evidence") != launch:
        errors.append("raw launch evidence differs from the embedded result")
    mesh_inputs = meta.get("mesh_inputs", {})
    mesh, bc = input_record(meta, mesh_inputs.get("mesh")), input_record(meta, mesh_inputs.get("bc_source_mesh"))
    admission_hash, reader_proof = None, None
    if mesh_inputs.get("mesh_format") == "petsc_hdf5":
        selected = mesh_inputs.get("cache_admission", {})
        admission_record = input_record(meta, selected.get("path"))
        admission = resolver.proof(dict(admission_record, path=root + "/" + admission_record["path"]))
        admission_hash = admission_record["sha256"]
        expected = admission.get("verification", {}).get("expected_reader_ranks", [])
        readers = admission.get("verification", {}).get("reader_ranks", [])
        required_checks = "source_unchanged cache_unchanged physical_topology_coordinates_labels_equal expected_reader_ranks_complete producer_and_runtime_match raw_oracle_independent exhaustive_record_comparison geometry_passed".split()
        if (admission.get("schema_version") != 2 or admission.get("kind") != "ns_exo_mesh_cache_admission" or admission.get("passed") is not True or
                admission.get("verification_policy") != "streaming-exhaustive-v1" or selected.get("sha256") != admission_hash or
                not same_file(admission.get("source_exodus", {}), bc) or not same_file(admission.get("cache", {}), mesh) or
                not expected or expected != sorted(set(expected)) or readers != expected or requested not in readers or
                not all(admission.get("checks", {}).get(key) is True for key in required_checks)):
            errors.append("cache/source/final schema2 admission identity or actual P proof differs")
        matched = [row for row in admission.get("verification", {}).get("reader_streams", []) if row.get("ranks") == requested]
        selected_reader = selected.get("selected_reader_proof", {})
        if (len(matched) != 1 or not same_file(matched[0], selected_reader) or selected_reader.get("ranks") != requested or
                selected_reader.get("format") != "hdf5" or selected.get("reader_ranks") != readers or selected.get("expected_reader_ranks") != expected):
            errors.append("selected actual P-reader fingerprint differs")
        else:
            group = resolver.proof(matched[0])
            reader_launch = resolver.proof(group.get("execution", {}).get("launch_evidence", {}))
            if (group.get("passed") is not True or group.get("phase") != "reader" or group.get("format") != "hdf5" or group.get("ranks") != requested or
                    not same_file(group.get("input", {}), mesh) or not same_file(group.get("input_after", {}), mesh) or
                    reader_launch.get("passed") is not True or reader_launch.get("actual_ranks") != requested):
                errors.append("actual cache P-reader execution did not prove this file")
            reader_proof = matched[0]
    boundary = [row for row in meta.get("inputs", []) if row["path"] not in {mesh["path"], bc["path"], meta.get("manifest", {}).get("path"), mesh_inputs.get("cache_admission", {}).get("path")}
                and row["path"] != str(options.get("-mesh_coarse", "")).removeprefix(root + "/")
                and row["path"] != str(options.get("-centerline", "")).removeprefix(root + "/")]
    identity = {"source_commit": source.get("commit"), "numerical_source_sha256": inventory.get("sha256"), "binary_sha256": binary,
                "build_receipt_sha256": meta.get("build", {}).get("sha256"), "manifest_sha256": meta.get("manifest", {}).get("sha256"),
                "libraries": libraries, "linked_library_paths": linked,
                "mesh_format": mesh_inputs.get("mesh_format"),
                "fine_mesh": {key: mesh[key] for key in ("sha256", "bytes")}, "bc_source": {key: bc[key] for key in ("sha256", "bytes")},
                "final_admission_sha256": admission_hash, "boundary_inputs": sorted((row["sha256"], row["bytes"]) for row in boundary),
            "physics_options": physics_options(options)}
    return {"passed": not errors, "errors": errors, "identity": identity, "selected_reader_proof": reader_proof,
            "scope": "raw small proof fingerprints and recorded pre/post source/build/input/runtime identities; PETSc/config content fingerprints plus other ldd paths; no full mesh/all-library rehash or matrix-equality proof"}


def audit_run(directory, resolver):
    row = {"path": str(directory.resolve()), "passed": False, "classification": "metadata_incomplete", "errors": []}
    try:
        meta, result = read(directory / "run.json"), read(directory / "result.json")
        if meta.get("schema_version") != 1 or meta.get("kind") != "solver" or result.get("schema_version") != 1 or result.get("run_id") != meta.get("run_id"):
            raise ValueError("Requires matching versioned public solver run/result receipts")
        log_path = directory / "solve.log"
        text = log_path.read_text(encoding="utf-8", errors="replace")
        records, options = bench_records(text), option_map(meta["argv"])
        effective = saved_options(directory / "options.txt") if (directory / "options.txt").is_file() else {}
        options_errors = ["saved effective option differs: " + key for key in options if key in effective and normalized(effective[key]) != normalized(options[key])]
        options_errors += ["saved options missing original " + key for key in ("-ksp_rtol", "-ksp_atol", "-dt") if key not in effective]
        profile_controls = {}
        try:
            name = meta["manifest"]["path"]
            declared = input_record(meta, name)
            manifest = resolver.proof(dict(declared, path=project_root(meta) + "/" + name))
            profile = option_map(manifest["profiles"][meta["profile"]]["argv"])
            for key in ("-ksp_type", "-ksp_pc_side", "-ksp_rtol", "-ksp_atol", "-ksp_max_it", "-dt", "-ts_type", "-ts_bdf_order", "-ts_adapt_type",
                        "-ts_max_snes_failures", "-ts_max_step_rejections", "-snes_type", "-snes_rtol", "-snes_atol", "-snes_stol", "-snes_max_it"):
                if key not in profile or normalized(profile[key]) != normalized(options.get(key)):
                    options_errors.append("actual original control differs from frozen profile " + key)
                if key in profile:
                    profile_controls[key] = profile[key]
        except (OSError, ValueError, KeyError, TypeError) as error:
            options_errors.append("frozen profile controls are unavailable: " + str(error))
        record_errors = ["raw BENCH/result records differ: " + key for key in CRITICAL_RECORDS if records.get(key, []) != result.get("records", {}).get(key, [])]
        phase = meta.get("phase")
        if phase not in ("mesh", "setup", "linear", "transient"):
            raise ValueError("Unsupported numerical scope")
        if options.get("-bench_phase") != phase or result.get("scope") != "solver_" + phase or result.get("role") != meta.get("role"):
            raise ValueError("Actual benchmark phase and result scope differ")
        mesh = records.get("mesh", [{}])[-1]
        ready = records.get("ready", [{}])[-1]
        constructed = all(integer(mesh.get(key)) is not None and integer(mesh[key]) > 0 for key in ("fine_cells", "fine_dofs")) and finite(ready.get("setup_s")) is not None and finite(ready["setup_s"]) >= 0
        linear, linear_errors = check_linear(records.get("linear", []), {**options, **profile_controls}) if phase in ("linear", "transient") else ([], [])
        if phase in ("linear", "transient") and not linear:
            linear_errors.append("missing independently checkable linear solves")
        if phase == "linear" and (len(linear) != 1 or len(records.get("frozen", [])) != 1 or len(records.get("system", [])) != 1):
            linear_errors.append("requires exactly one completed frozen system, not replay/composition comparison")
        elif phase == "linear" and not relative_equal(finite(records["system"][0].get("rhs_norm")), linear[0].get("rhs_norm")):
            linear_errors.append("assembled frozen RHS norm changed before the monitored solve")
        if phase == "linear" and records.get("system") and any(finite(records["system"][0].get(key)) is None or finite(records["system"][0][key]) < 0 for key in ("assembly_s", "jacobian_probe_norm")):
            linear_errors.append("nonfinite/negative frozen assembly/probe diagnostic")
        transient_errors, transient = [], records.get("transient", [])
        if phase == "transient":
            dt, start = finite(options.get("-dt")), finite(options.get("-ts_time", 0))
            expected_time = start + 3 * dt if dt is not None and dt > 0 and start is not None else None
            final = transient[-1] if len(transient) == 1 else {}
            if integer(options.get("-ts_max_steps")) != 3 or integer(final.get("accepted")) != 3 or integer(final.get("rejected")) != 0:
                transient_errors.append("strict three accepted steps and zero rejections were not completed")
            if final.get("reason") not in {"CONVERGED_ITS", "CONVERGED_TIME"}:
                transient_errors.append("illegal or unsuccessful TS completion reason")
            if not relative_equal(finite(final.get("time")), expected_time) or finite(final.get("solution_norm")) is None or finite(final["solution_norm"]) < 0:
                transient_errors.append("nonfinite result or wrong t0+3dt endpoint")
            if options.get("-ts_adapt_type") != "none":
                transient_errors.append("adaptive time-step endpoint is outside this fixed-step protocol")
            if records.get("frozen") or records.get("system"):
                transient_errors.append("frozen-system records cannot be promoted to a completed TS trajectory")
            for key in ("newton_iterations", "linear_iterations"):
                if integer(final.get(key)) is None or integer(final[key]) < 0:
                    transient_errors.append("missing/invalid cumulative TS " + key)
        launch = read(directory / "launch-evidence.json") if (directory / "launch-evidence.json").is_file() else {}
        command = meta.get("command", [])
        command_errors = []
        if (len(command) < 5 or command[5:] != meta["argv"] or str(command[3]) != str(meta.get("request", {}).get("ranks")) or
                launch.get("command", [])[-len(meta["argv"]) - 1:] != [command[4], *meta["argv"]] or
                any(rank.get("executable") != command[4] for rank in launch.get("rank_records", []))):
            command_errors.append("actual launch binary/option tail differs from recorded argv")
        try:
            proof = provenance(meta, result, launch, resolver, effective)
        except (OSError, ValueError, KeyError, TypeError) as error:
            proof = {"passed": False, "errors": [type(error).__name__ + ": " + str(error)], "identity": None}
        observed = solver_observations(meta, options, effective, text, records)
        diagnostics = transfer_diagnostics(meta.get("method"), phase, records, text, launch.get("actual_ranks"))
        snes = {"applicable": False, "passed": None, "scope": "frozen linear does not execute SNESSolve" if phase == "linear" else "no transient solve"}
        if phase == "transient":
            snes = check_snes_transient(text, options, transient[-1] if transient else {}, records.get("linear", []),
                                        observed["source_inferred"]["status"] == "reviewed_source" and launch.get("dependency", {}).get("actual_libpetsc", {}).get("sha256") == REVIEWED_PETSC,
                                        observed["source_inferred"].get("numerical_source_sha256"))
            transient_errors.extend(snes["errors"])
        if phase == "linear":
            linear_errors.extend(observed["errors"])
        elif phase == "transient":
            transient_errors.extend(observed["errors"])
        bc_sample = bc_coordinate_sample(text)
        errors = options_errors + command_errors + record_errors + linear_errors + transient_errors + proof["errors"] + bc_sample["errors"] + (observed["errors"] if phase not in ("linear", "transient") else [])
        if not constructed:
            errors.append("construction did not finish with actual positive cells/free DOFs")
        execution = result.get("execution", {})
        if execution.get("exit_code") != 0 or execution.get("error"):
            errors.append("process did not complete normally")
        if result.get("passed") is not True or meta.get("status") != "passed":
            errors.append("original overall run is not accepted")
        timing = finite(records.get("frozen", [{}])[-1].get("wall_s")) if phase == "linear" else finite(transient[-1].get("wall_s")) if phase == "transient" and transient else finite(ready.get("setup_s"))
        if timing is None or timing < 0:
            errors.append("complete phase timing is unavailable or invalid")
        classification = "passed" if not errors else "acceptance_failure"
        if errors and re.search(r"UCX.*(?:timeout|timed out|unreachable)|(?:RoCE|UD).*timeout", text, re.I):
            classification = "infrastructure_transport_failure"
        elif errors and re.search(r"oom.kill|out of memory|std::bad_alloc|Cannot allocate memory", text, re.I):
            classification = "memory_resource_failure"
        elif execution.get("exit_code") == 124 or "TimeoutExpired" in str(execution.get("error", "")):
            classification = "runtime_deadline"
        elif any(str(check["reason"]).startswith("DIVERGED_") for check in linear):
            classification = "linear_nonconvergence_or_breakdown"
        elif not constructed:
            classification = "construction_incomplete"
        elif options_errors or command_errors or record_errors or not proof["passed"]:
            classification = "provenance_or_record_failure"
        elif observed["errors"]:
            classification = "runtime_configuration_or_frozen_contract_failure"
        elif linear_errors:
            classification = "linear_residual_or_incomplete_failure"
        elif transient_errors:
            classification = "transient_not_completed"
        method_inputs = {}
        for key in ("-mesh_coarse", "-centerline"):
            if key in options:
                declared = input_record(meta, str(options[key]).removeprefix(project_root(meta) + "/"))
                method_inputs[key] = {field: declared[field] for field in ("sha256", "bytes")}
        policy_prefixes = ("-centerline_", "-coarse_", "-parmmg_", "-mesh_coarsen_", "-mesh_transfer_", "-dm_plex_metric_", "-pc_", "-sub_", "-post_", "-ksp_", "-snes_")
        policy_keys = {"-mesh_coarse_repart", "-mesh_repart_both", "-mesh_coarsen_serial_first", "-mesh_fine_overlap", "-mesh_coarse_overlap", "-petscpartitioner_type", "-bench_coarse_weight", "-bench_composition", "-bench_post_ilu_levels"}
        policy_options = {key: normalized(value) for key, value in effective.items() if key in policy_keys or key.startswith(policy_prefixes)}
        row.update({"run_id": meta.get("run_id"), "recorded_run_directory": meta.get("output"), "case": meta.get("case"), "role": meta.get("role"), "method": meta.get("method"), "phase": phase, "requested": meta.get("request"),
                    "reported_passed": result.get("passed"), "passed": not errors, "classification": classification, "errors": errors,
                    "levels": {"construction_completed": constructed, "linear_applicable": phase in ("linear", "transient"),
                               "linear_passed": not linear_errors if phase in ("linear", "transient") else None,
                               "three_step_transient_passed": not transient_errors if phase == "transient" else None},
                    "linear_checks": linear, "transient": transient[-1] if transient else None, "mesh": mesh, "system": records.get("system", [{}])[-1],
                    "solver_observations": observed, "transfer_diagnostics": diagnostics, "snes_checks": snes, "frozen_profile_controls": profile_controls,
                    "bc_coordinate_sample": bc_sample,
                    "actual_launch": {"ranks": launch.get("actual_ranks"), "hosts": launch.get("hosts"), "process_manager": launch.get("process_manager"),
                                      "runtime_audit_seconds": launch.get("runtime_audit_seconds")},
                    "provenance": proof, "runtime": runtime_identity(launch), "configuration": {"method": meta.get("method"), "composition": meta.get("composition"), "coarse_weight": meta.get("coarse_weight"),
                    "profile": meta.get("profile"), "shared_configuration_sha256": meta.get("shared_configuration_sha256"), "threads_per_rank": meta.get("request", {}).get("threads_per_rank"),
                    "method_input_fingerprints": method_inputs, "actual_policy_options": policy_options},
                    "timing": {"complete_phase_seconds": timing, "scope": "frozen KSPSolve including PC/setup-on-blocks" if phase == "linear" else "three-step TSSolve" if phase == "transient" else "BENCH ready setup window",
                               "monitor_window_sum_seconds_diagnostic_only": sum(finite(check.get("wall_s")) or 0 for check in records.get("linear", [])), "process_seconds_diagnostic_only": finite(execution.get("wall_seconds"))},
                    "inputs": [fingerprint(directory / name) for name in ("run.json", "result.json", "solve.log", "options.txt", "launch-evidence.json") if (directory / name).is_file()]})
        coarse = options.get("-mesh_coarse")
        if meta.get("method") == "ras":
            geometry = {"status": "not_applicable", "identity": "no-coarse-space"}
        elif meta.get("method") == "centerline":
            geometry = centerline_geometry(meta, options, effective, text, mesh, records.get("transfer", [{}])[-1])
        elif coarse:
            coarse_record = input_record(meta, str(coarse).removeprefix(project_root(meta) + "/"))
            geometry = {"status": "known_input_geometry", "identity": coarse_record["sha256"], "scope": "provided manual coarse mesh bytes"}
        else:
            geometry = {"status": "unknown_generated_geometry", "identity": None, "scope": "equal coarse DOFs do not prove equal generated tetrahedral geometry"}
        if meta.get("method") == "centerline":
            counts = geometry.get("definition", {}).get("actual_graph_counts", {})
            workload = {"cells": counts.get("segments"), "dofs": integer(records.get("transfer", [{}])[-1].get("coarse_dofs")),
                        "counts_kind": "graph_segments_and_1d_dofs", "count_source": "actual graph and BENCH transfer prints"}
        else:
            workload = {"cells": integer(mesh.get("coarse_cells")), "dofs": integer(mesh.get("coarse_dofs")),
                        "counts_kind": "none" if meta.get("method") == "ras" else "tetrahedra_and_3d_free_dofs", "count_source": "BENCH mesh"}
        row["coarse_workload"] = {**workload, "geometry": geometry,
                                  "mesh_record_counts_diagnostic": {key: integer(mesh.get(key)) for key in ("coarse_cells", "coarse_dofs")}}
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
        row["errors"].append(type(error).__name__ + ": " + str(error))
    return row


def compare_runs(left, right, scaling_layouts=None):
    scaling_layouts = scaling_layouts or {}
    physical_errors, control_errors, runtime_errors, workload_errors = [], [], [], []
    a, b = left.get("provenance", {}).get("identity"), right.get("provenance", {}).get("identity")
    if not a or not b:
        physical_errors.append("complete recorded physical/source identities are unavailable")
    elif a != b:
        physical_errors.extend("different " + key for key in a if a.get(key) != b.get(key))
    if left.get("phase") != right.get("phase"):
        physical_errors.append("different construction/linear/transient scopes")
    for key in ("fine_cells", "fine_dofs"):
        if not left.get("mesh", {}).get(key) or left.get("mesh", {}).get(key) != right.get("mesh", {}).get(key):
            physical_errors.append("different or absent actual " + key)
    if left.get("phase") == right.get("phase") == "linear":
        for key in ("t", "shift", "rhs_norm"):
            if not relative_equal(finite(left.get("system", {}).get(key)), finite(right.get("system", {}).get(key)), 1.e-10):
                physical_errors.append("different or absent frozen system " + key)
    if left.get("configuration") != right.get("configuration"):
        control_errors.append("different method/profile/sweep/weight/thread controls")
    ra, rb = left.get("runtime", {}), right.get("runtime", {})
    if left.get("actual_launch", {}).get("runtime_audit_seconds") != right.get("actual_launch", {}).get("runtime_audit_seconds"):
        runtime_errors.append("actual runtime-affinity observation windows differ")
    if ra.get("status") != "known" or rb.get("status") != "known":
        runtime_errors.append("actual PM/transport/layout capture is unknown; never pool timings")
    else:
        if ra.get("transport_sha256") != rb.get("transport_sha256"):
            runtime_errors.append("different actual process manager or transport environment")
        for side, runtime in (("left", ra), ("right", rb)):
            declared = scaling_layouts.get(runtime.get("actual_ranks"))
            if declared is not None and runtime.get("ranks_per_host_shape") != declared:
                runtime_errors.append(side + " actual layout differs from its declared scaling shape")
        if ra.get("actual_hosts_count") != rb.get("actual_hosts_count") and not all(
                runtime.get("actual_ranks") in scaling_layouts for runtime in (ra, rb)):
            runtime_errors.append("different node-count layout requires a separately declared scaling design")
    for side, row in (("left", left), ("right", right)):
        diagnostics = row.get("transfer_diagnostics", {})
        if diagnostics.get("applicable") is True and diagnostics.get("complete") is not True:
            runtime_errors.append(side + " transfer/fallback evidence is missing or inconsistent; do not aggregate timings")
    hardware = [row.get("runtime_contract") for row in (left, right)]
    if any(value is not None for value in hardware):
        if not all(isinstance(value, dict) and value.get("applicable") is True and value.get("passed") is True and
                   value.get("performance_qualified") is True for value in hardware):
            runtime_errors.append("explicit same-allocation hardware/library performance qualification is missing or observation-only")
        elif not hardware[0].get("performance_identity") or hardware[0]["performance_identity"] != hardware[1].get("performance_identity"):
            runtime_errors.append("different declared/observed CPU class, library content, profile or isolation/probe policy")
    wa, wb = left.get("coarse_workload", {}), right.get("coarse_workload", {})
    for key in ("cells", "dofs", "counts_kind"):
        if wa.get(key) is None or wa.get(key) != wb.get(key):
            workload_errors.append("different or absent actual coarse " + key)
    ga, gb = wa.get("geometry", {}), wb.get("geometry", {})
    if ga.get("identity") is None or ga.get("identity") != gb.get("identity"):
        workload_errors.append("coarse geometry identity differs or is unmeasured")
    denominator = left.get("timing", {}).get("complete_phase_seconds")
    numerator = right.get("timing", {}).get("complete_phase_seconds")
    if denominator is None or numerator is None or min(denominator, numerator) <= 0:
        runtime_errors.append("a complete positive phase time is unmeasured")
    success = left.get("passed") is True and right.get("passed") is True
    policy_eligible = success and not (physical_errors or control_errors or runtime_errors)
    eligible = policy_eligible and not workload_errors
    ratio = denominator / numerator if policy_eligible and denominator is not None and numerator is not None and min(denominator, numerator) > 0 else None
    if ratio is not None and not math.isfinite(ratio):
        ratio = None
        policy_eligible = eligible = False
        runtime_errors.append("complete phase time ratio overflows")
    projection = {}
    for side, row in (("left", left), ("right", right)):
        diagnostics = row.get("transfer_diagnostics", {})
        assembly = diagnostics.get("assembly", [])
        projection[side] = {"applicable": diagnostics.get("applicable"), "complete": diagnostics.get("complete"),
                            "actual_assembly_records": assembly,
                            "possible_partition_dependent_local_fallback": any((integer(item.get("snapped_vertices")) or 0) > 0 for item in assembly),
                            "transfer_operator_identity": "not_applicable" if row.get("method") == "ras" else "unmeasured"}
    return {"left": left["path"], "right": right["path"], "both_runs_passed": success,
            "recorded_physical_system_consistent": not physical_errors, "physical_errors": physical_errors,
            "same_controls": not control_errors, "control_errors": control_errors, "runtime_errors": runtime_errors,
            "runtime_design": {"declared_layouts": {str(key): value for key, value in scaling_layouts.items()},
                               "left_actual_shape": ra.get("ranks_per_host_shape"), "right_actual_shape": rb.get("ranks_per_host_shape")},
            "coarse_workload": {"left": wa, "right": wb, "differences_or_unknowns": workload_errors},
            "projection_and_transfer_operator_scope": projection,
            "policy_level_scaling_eligible": policy_eligible, "policy_level_observed_time_ratio": ratio,
            "same_coarse_geometry_and_counts_eligible": eligible, "same_coarse_geometry_and_counts_time_ratio": ratio if eligible else None,
            "same_work_scaling_eligible": eligible, "strict_same_coarse_work_time_ratio": ratio if eligible else None,
            "strict_same_coarse_work_scope": "deprecated field name: same recorded coarse geometry and dimension/counts only; transfer/RAP operator identity is unmeasured",
            "timing_repeat_pooling_allowed": eligible and ra.get("fingerprint_sha256") == rb.get("fingerprint_sha256"),
            "partition_diagnostics": {"left_fine_layout": left.get("mesh", {}).get("fine_layout"), "right_fine_layout": right.get("mesh", {}).get("fine_layout"),
                                      "left_random_jacobian_probe_norm": left.get("system", {}).get("jacobian_probe_norm"), "right_random_jacobian_probe_norm": right.get("system", {}).get("jacobian_probe_norm"),
                                      "scope": "partition-dependent layout and random probe are diagnostics, not cross-P equality gates"},
            "limitations": ["Recorded source/input/physics consistency does not prove full large-matrix equality.",
                            "Policy-level ratio compares the fixed fine problem and method policy; it does not assert identical generated coarse geometry or coarse setup workload.",
                            "Strict same-coarse-work refers to recorded geometry and counts, not transfer/RAP matrix equality; remaining local projection may depend on partition.",
                            "Failure elapsed times are retained but never used in a speedup denominator."]}


def scaling_layout(value):
    match = re.fullmatch(r"([1-9][0-9]*):([1-9][0-9]*)x([1-9][0-9]*)", value)
    if not match:
        raise argparse.ArgumentTypeError("Use P:NODESxRANKS_PER_NODE, for example 256:2x128")
    ranks, nodes, per_node = map(int, match.groups())
    if ranks != nodes * per_node:
        raise argparse.ArgumentTypeError("Declared layout must contain exactly P ranks")
    return ranks, [per_node] * nodes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dirs", type=Path, nargs="+", required=True)
    parser.add_argument("--archive-index", type=Path, action="append", default=[])
    parser.add_argument("--scaling-layout", type=scaling_layout, action="append", default=[],
                        help="Explicit planned shape, e.g. 128:1x128 and 256:2x128; never pools different layouts as repeats")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Use a new audit artifact path")
    resolver = Resolver(args.archive_index)
    layouts = dict(args.scaling_layout)
    if len(layouts) != len(args.scaling_layout):
        parser.error("Each P must have at most one scaling-layout declaration")
    rows = [audit_run(directory, resolver) for directory in args.run_dirs]
    for row in rows:
        runtime = row.get("runtime", {})
        declared = layouts.get(runtime.get("actual_ranks"))
        row["declared_scaling_shape"] = declared
        row["runtime_layout_matches_design"] = runtime.get("ranks_per_host_shape") == declared if declared is not None else None
    report = {"schema_version": 1, "kind": "ns_exo_large_run_numerical_audit", "passed": all(row["passed"] for row in rows),
              "scope": "recorded numerical acceptance and conservative cross-P comparability; not a large-success claim",
              "auditor_source": fingerprint(Path(__file__)),
              "archive_indices": resolver.indices, "scaling_layouts": {str(key): value for key, value in layouts.items()},
              "runs": rows, "comparisons": [compare_runs(a, b, layouts) for a, b in itertools.combinations(rows, 2)],
              "limitations": ["No MPI, large J export, new PDE solve or full large-input rehash is performed.",
                              "A small real demonstration and synthetic counterexamples do not establish P128/P256 success."]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "passed": report["passed"], "runs": len(rows)}))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
