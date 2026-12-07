#!/usr/bin/env python3
"""Bounded controller contract counterexamples; no solver/MPI execution."""
import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("consumer_gate", ROOT / "experiments/ddconf/numerics/stabilized_consumer_validation.py")
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)
count = 0


def check(value):
    global count
    assert value
    count += 1


def rejected(action):
    try:
        action()
    except (ValueError, KeyError, TypeError):
        check(True)
        return
    raise AssertionError("Counterexample was accepted")


def fp(sha, size=1):
    return {"path": "/immutable/metadata.json", "sha256": sha, "bytes": size}


source, cache, generated_fp = fp(gate.SOURCE_SHA, 265480), fp("b" * 64, 1487636), fp("c" * 64, 5000)
admission = {"schema_version": 2, "kind": "ns_exo_mesh_cache_admission", "passed": True,
             "scope": "topology_coordinates_labels_equivalence", "verification_policy": "streaming-exhaustive-v1",
             "source_exodus": source, "cache": cache,
             "verification": {"reader_ranks": [1, 2, 4], "expected_reader_ranks": [1, 2, 4], "generation_receipt": generated_fp,
                              "physical": {"counts": {"tetrahedra": 8477}, "sha256": "d" * 64}}}
generation = {"kind": "ns_exo_mesh_cache_generation", "passed": True, "reader_backend": "indexed", "stream_builtin_key_reuse": True,
              "single_exodus_load_for_prewrite_and_hdf5_write": True, "source_exodus": source, "cache": cache}
backend = {"schema_version": 1, "kind": "ns_exo_mesh_stream_backend_gate", "passed": True,
           "scope": "small_raw_native_indexed_and_physical_system_equivalence",
           "indexed": {"source_exodus": source, "generation": generated_fp, "stream_builtin_key_reuse": True},
           "physical_system": {"old_consumer": "deliberately unavailable; must not be consulted"}}


def geometry(b=backend, s=source, c=cache, a=admission, g=generation):
    return gate.geometry_layer(b, s, c, a, g)


check(geometry()["previous_consumer_results_used"] is False)
no_old = copy.deepcopy(backend); del no_old["physical_system"]
check(geometry(b=no_old)["physical_sha256"] == "d" * 64)
for field, value in [("schema_version", 1), ("kind", "ns_exo_mesh_cache_generation"), ("passed", False),
                     ("verification_policy", "hash-only"), ("scope", "conversion-only")]:
    bad = copy.deepcopy(admission); bad[field] = value
    rejected(lambda: geometry(a=bad))
for readers in ([4], [1, 2], [1, 2, 4, 128], [1, 2, 2, 4]):
    bad = copy.deepcopy(admission); bad["verification"]["reader_ranks"] = readers
    rejected(lambda: geometry(a=bad))
bad = copy.deepcopy(admission); bad["verification"]["physical"]["counts"]["tetrahedra"] = 37563960
rejected(lambda: geometry(a=bad))
for field, value in [("reader_backend", "native"), ("stream_builtin_key_reuse", False), ("passed", False),
                     ("single_exodus_load_for_prewrite_and_hdf5_write", False)]:
    bad = copy.deepcopy(generation); bad[field] = value
    rejected(lambda: geometry(g=bad))
bad = copy.deepcopy(cache); bad["sha256"] = "e" * 64
rejected(lambda: geometry(c=bad))
bad = copy.deepcopy(source); bad["sha256"] = "f" * 64
rejected(lambda: geometry(s=bad))

line = "directional Jacobian check: shift=1000 ||FD||=100 ||Jv-FD||=1e-06 relative=1e-08"
check(gate.direction_check(line)["passed"])
for bad in ("", line + "\n" + line, line.replace("relative=1e-08", "relative=1e-07"),
            line.replace("100 ||Jv", "0 ||Jv"), line.replace("shift=1000", "shift=nan"),
            line.replace("relative=1e-08", "relative=inf"), line.replace("1e-06 relative", "-1e-06 relative"),
            line.replace("relative=1e-08", "relative=1e-09")):
    check(not gate.direction_check(bad)["passed"])
check(not gate.coordinate_sample("BcDataVerifyMeshCoords: checked 20 vertices, mismatches 1 (rank 0)")["passed"])
check(gate.coordinate_sample("BcDataVerifyMeshCoords: checked 20 vertices, mismatches 0 (rank 0)")["rows"] == [{"rank": 0, "checked": 20, "mismatches": 0}])
check(gate.coordinate_sample("")["passed"] and not gate.coordinate_sample("")["observed"])

# These lines were emitted by the independently built application in 2185605,
# not synthesized by copying the new parser. Full source/log hashes accompany
# the excerpt; the historical controller rejected the real BC_AUDIT wk grammar.
fixture = json.loads((ROOT / "verify/fixtures/stabilized-consumer-2185605-bc-signatures.json").read_text())
texts = ["\n".join(row["lines"]) for row in fixture["stores"]]
check(fixture["source_native_job"] == "2185605" and gate.bc_source_equivalence(texts)["passed"])
check(gate.bc_source_equivalence(["unrelated launcher diagnostics\n" + text for text in texts])["passed"])
bad_records = [
    texts[1].replace("BC_AUDIT wk id=101", "WK_AUDIT id=101"),
    "\n".join(line for line in texts[1].splitlines() if not line.startswith("BC_AUDIT wk id=101")),
    "\n".join(line for line in texts[1].splitlines() if not line.startswith("BC_AUDIT inlet")),
    texts[1].replace("BC_AUDIT wk id=102", "BC_AUDIT wk id=101"),
    texts[1].replace("C=0.01", "C=nan"),
    texts[1].replace("C=0.01", "C=-0.01"),
    texts[1].replace("profile=5fad276b4c633bba", "profile=bad"),
    texts[1] + "\nBC_AUDIT fabricated record=1",
    texts[1].replace("profile=5fad276b4c633bba", "profile=5fad276b4c633bbb"),
    texts[1].replace("waveform=d9d8adaed5c2f035", "waveform=d9d8adaed5c2f036"),
    texts[1].replace("scale=1", "scale=inf"),
    texts[1].replace("outlet_model=rc consistent=1", "outlet_model=rc consistent=0"),
    texts[1].replace("outlet id=102", "outlet id=103"),
]
for changed in bad_records:
    check(not gate.bc_source_equivalence([texts[0], changed])["passed"])
check(not gate.bc_source_equivalence(texts[:1])["passed"])

with tempfile.TemporaryDirectory() as raw:
    directory = Path(raw); (directory / "products").mkdir()
    expected = {"-skip_petscrc": True, "-physics": "ns", "-dt": ".01", "-nu": ".1", "-vel_petscspace_degree": "1", "-pres_petscspace_degree": "1",
                "-stabilization": "true", "-ksp_type": "gmres", "-ksp_rtol": "1e-10", "-ksp_atol": "1e-12",
                "-ksp_pc_side": "right", "-ksp_norm_type": "unpreconditioned", "-pc_type": "asm", "-sub_pc_type": "lu", "-sub_pc_factor_mat_solver_type": "mumps"}
    suite = {"runs": []}
    good = "BENCH linear solve=1 reason=CONVERGED_RTOL rhs_norm=2 true_residual=1e-10 true_relative=5e-11 target=2e-10 passed=1\n"
    for model in ("traction", "dirichlet", "rc"):
        args = ["bash", "launch.sh", "szcs", "4", "solver"]
        for key, value in dict(expected, **{"-outlet_bc": model}).items():
            args.append(key)
            if value is not True: args.append(value)
        suite["runs"].append({"model": model, "launch": {"argv": args}})
        (directory / "products" / (model + ".log")).write_text(good)
    check(all(row["passed"] for row in gate.nullspace_linear_checks(suite, directory)))
    for old, new in [("CONVERGED_RTOL", "DIVERGED_ITS"), ("1e-10 true_relative=5e-11", "1e-8 true_relative=5e-9"),
                     ("target=2e-10", "target=2e-9"), ("passed=1", "passed=0")]:
        (directory / "products/traction.log").write_text(good.replace(old, new))
        check(not gate.nullspace_linear_checks(suite, directory)[0]["passed"])
    (directory / "products/traction.log").write_text(good)
    bad = copy.deepcopy(suite); bad["runs"][0]["launch"]["argv"][bad["runs"][0]["launch"]["argv"].index("1e-10")] = "1e-4"
    rejected(lambda: gate.nullspace_linear_checks(bad, directory))
    # Explicit new pins are required; numerical provenance cannot be borrowed
    # from the old successful C5/551 consumers.
    for numeric in (gate.NUMERICS, gate.audit.REVIEWED_NUMERICS):
        p = directory / "cohort.json"
        p.write_text(json.dumps({"schema_version": 1, "kind": "ns_exo_reviewed_application_cohort", "expected_cohort": {
            "source_commit": "a" * 40, "numerical_source_sha256": numeric, "binary_sha256": "b" * 64,
            "actual_libpetsc_sha256": gate.audit.REVIEWED_PETSC}}))
        if numeric == gate.NUMERICS: check(gate.reviewed_pins(p)["numerical_source_sha256"] == gate.NUMERICS)
        else: rejected(lambda: gate.reviewed_pins(p))

command = gate.public_command(ROOT, ROOT / "manifest.json", "new-campaign", "cache")
options = gate.entry.parse_arguments(command[2:])
check(options.action == "run" and options.experiment == "E3" and options.extra == ["-check_jacobian_direction"] and
      options.frozen_export and options.ranks == 4 and options.phase == "linear" and options.profile == "controlled")
options = gate.entry.parse_arguments(gate.tool_command(ROOT, ROOT / "manifest.json", "new-campaign")[2:])
check(options.name == "e0-nullspace" and options.role == "validation" and options.extra == [])
print(json.dumps({"passed": True, "checks": count, "scope": "bounded metadata/parser/strict-threshold counterexamples only; no new PETSc or PDE execution"}))
