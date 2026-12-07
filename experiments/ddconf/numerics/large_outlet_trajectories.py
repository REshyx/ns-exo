"""Recover accepted 56-outlet RC histories from original patient solver logs."""
import argparse
import csv
from decimal import Decimal
from itertools import combinations
import json
import math
from pathlib import Path, PurePosixPath
import re

import large_run_audit as audit
from large_closed_scaling import closed_execution, require


NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?"
STATE = re.compile(rf"WK step outlet(\d+) FaceSet=(\d+) Q=({NUMBER}) dQdt=({NUMBER}) P=({NUMBER}) Pd=({NUMBER})")
MONITOR = re.compile(rf"(\d+) TS dt ({NUMBER}) time ({NUMBER})")
HEADER = re.compile(r"WK outlet(\d+) FaceSet=(\d+) area=.*")
PARAMS = re.compile(rf"  Rp=({NUMBER}) Rd=({NUMBER}) C=({NUMBER}) L=({NUMBER}) Pv=({NUMBER}) Pd0=({NUMBER})")


def half_print_unit(value):
    # The solver uses %g with its default six significant digits, suppressing trailing zeros.
    return 0.5 * 10.0**(value.copy_abs().adjusted()-5) if value else 0.0


def coefficients(path):
    with path.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    require(len(rows) == 56, "Expected the full patient outlet parameter table")
    pars = {}
    for i, row in enumerate(rows, 1):
        tag = int(row["face_set_id"])
        rd, c = Decimal(row["Rd"]), Decimal(row["C"])
        require(int(row["outlet_index"]) == i and tag not in pars and rd > 0 and c > 0, "Invalid RC table")
        pars[tag] = (i, rd, c)
    return pars


def circuit_check(q, pressure, previous, older, rd, c, dt, step):
    # C*dP/dt + (P-Pv)/Rd = Q, with zero Pv and initial distal pressure.
    weights = (1.0, -1.0, 0.0) if step == 1 else (1.5, -2.0, 0.5)
    a, b, d = (mult * float(c)/dt for mult in weights)
    a += 1.0/float(rd)
    values = (pressure, previous, older, q)
    coeff = (a, b, d, -1.0)
    terms = [k*float(x) for k, x in zip(coeff, values)]
    defect = abs(math.fsum(terms))
    display_bound = math.fsum(abs(k)*half_print_unit(x) for k, x in zip(coeff, values))
    roundoff = 32.0*math.ulp(1.0)*math.fsum(map(abs, terms))
    require(defect <= display_bound+roundoff, "Outlet circuit defect exceeds the printed-data bound")
    return defect/(display_bound+roundoff) if display_bound+roundoff else 0.0


def states(lines, pars):
    history = []
    headers = {}
    zero = Decimal(0)
    previous = dict.fromkeys(pars, zero)
    older = previous.copy()
    ends = [(i, m) for i, line in enumerate(lines) if (m := MONITOR.fullmatch(line))]
    require([int(m[1]) for _, m in ends] == [0, 1, 2, 3], "TS step markers differ")
    require(all(Decimal(m[2]) == Decimal(".001") and Decimal(m[3]) == Decimal(".001")*i
                for i, (_, m) in enumerate(ends)), "Expected fixed accepted time endpoints")
    for line_no, line in enumerate(lines[:ends[0][0]]):
        match = HEADER.fullmatch(line)
        if match:
            tag = int(match[2])
            require(tag in pars and int(match[1]) == pars[tag][0] and tag not in headers, "Outlet setup identity differs")
            fit = PARAMS.fullmatch(lines[line_no+1])
            require(fit is not None, "Missing effective Windkessel coefficients")
            rp, rd, c, inductance, pv, pd0 = map(Decimal, fit.groups())
            require(rp == inductance == pv == pd0 == 0 and
                    all(abs(float(a-b)) <= half_print_unit(a) for a,b in zip((rd,c),pars[tag][1:])),
                    "Effective RC parameters differ from the registered table")
            headers[tag] = line_no+1
    require(headers.keys() == pars.keys() and sum(l.startswith("WK step outlet") for l in lines) == 168,
            "Missing or extra patient outlet sets")
    for step, (end_at, m) in enumerate(ends[1:], 1):
        block = lines[end_at-len(pars):end_at]
        data, fractions, current = [], [], {}
        for i, line in enumerate(block, 1):
            item = STATE.fullmatch(line)
            require(item is not None, "Missing consecutive outlet records at accepted step")
            ordinal, tag = int(item[1]), int(item[2])
            require(tag in pars and ordinal == i == pars[tag][0] and tag not in current, "Mismatched outlet numbering")
            q, derivative, p, pd = map(Decimal, item.groups()[2:])
            require(p == pd, "RC total pressure differs from distal pressure")
            fractions.append(circuit_check(q,p,previous[tag],older[tag],*pars[tag][1:],float(m[2]),step))
            current[tag] = p
            data.append(dict(outlet=i, face_set=tag, Q=float(q), dQdt=float(derivative), P=float(p),
                             Q_rounding=half_print_unit(q), P_rounding=half_print_unit(p)))
        require(current.keys() == pars.keys(), "Incomplete outlet coverage")
        older, previous = previous, current
        history.append(dict(step=step, time=float(m[3]), first_outlet_line=end_at-len(pars)+1,
                            last_outlet_line=end_at, monitor_line=end_at+1,
                            total_outlet_Q=math.fsum(r["Q"] for r in data),
                            max_RC_defect_over_print_bound=max(fractions), outlets=data))
    return history


def read_run(receipt, index, table, pars):
    ident, meta, _, row = closed_execution(audit.read(receipt), index)
    require(row is not None and row["phase"] == "transient" and row["case"] == "fine1-red1-cache"
            and row["transient"]["accepted"] == "3" and row["transient"]["rejected"] == "0",
            "Expected a formally accepted three-step patient run")
    resolver = audit.Resolver([index])
    refs = {PurePosixPath(x["path"]).name:x for x in row["snapshot_before"]}
    run = resolver.proof(refs["run.json"])
    log_ref = refs["solve.log"]
    path = resolver.locate(log_ref["path"])
    require(audit.same_file(audit.fingerprint(path), log_ref) and
            all(PurePosixPath(r["path"]).parent == PurePosixPath(row["path"]) for r in (log_ref,refs["run.json"]))
            and run["run_id"] == row["run_id"] and run["status"] == "passed" and run["process_exit"] == 0,
            "Archived public run or log differs")
    opts = audit.option_map(run["argv"])
    require(opts["-outlet_bc"] == "rc" and opts["-ts_type"] == "bdf" and int(opts["-ts_bdf_order"]) == 2
            and float(opts["-dt"]) == .001, "Unexpected time or outlet model")
    inputs = {x["path"]:x for x in run["inputs"]}
    table_ref = inputs["cases/boundary/outlets.csv"]
    require(audit.same_file(table_ref, audit.fingerprint(table)), "Local CSV differs from the one used by the solver")
    bc = {k:v for k,v in inputs.items() if k.startswith("cases/boundary/") or k in
          (run["mesh_inputs"]["mesh"], run["mesh_inputs"]["bc_source_mesh"])}
    require(len(bc) == 8, "Unexpected patient physical input closure")
    return dict(job=meta["job"], method=run["method"], ranks=row["expected_execution"]["ranks"],
                cohort=ident[0], common_options=run["shared_configuration_sha256"], physical_inputs=bc,
                original_final=meta["final"], public_run=refs["run.json"], log=log_ref,
                accepted_steps=states(path.read_text(encoding="utf-8").splitlines(), pars))


def difference(left, right, name):
    a = [x[name] for x in left]
    b = [x[name] for x in right]
    e = [x[name+"_rounding"] for x in left]
    ab = [x+y[name+"_rounding"] for x,y in zip(e,right)]
    delta = [abs(x-y) for x,y in zip(a,b)]
    norm = lambda x: math.sqrt(math.fsum(z*z for z in x))
    lower = norm(max(0.,d-u) for d,u in zip(delta,ab))/norm(abs(x)+u for x,u in zip(a,e))
    upper = norm(d+u for d,u in zip(delta,ab))/norm(max(0.,abs(x)-u) for x,u in zip(a,e))
    return dict(max_absolute=max(delta), max_absolute_face_set=left[delta.index(max(delta))]["face_set"],
                relative_euclidean=norm(delta)/norm(a), print_interval_relative_euclidean=[lower,upper])


def compare(left, right):
    require(all(left[k] == right[k] for k in ("cohort","common_options","physical_inputs")),
            "Patient runs have different source, physical inputs or shared controls")
    steps = []
    for a,b in zip(left["accepted_steps"], right["accepted_steps"]):
        require(a["time"] == b["time"] and [x["face_set"] for x in a["outlets"]] == [x["face_set"] for x in b["outlets"]],
                "Outlet/time coordinates differ")
        steps.append(dict(step=a["step"], time=a["time"], Q=difference(a["outlets"],b["outlets"],"Q"),
                          P=difference(a["outlets"],b["outlets"],"P"),
                          signed_total_Q_difference=b["total_outlet_Q"]-a["total_outlet_Q"]))
    return dict(reference=left["job"], compared=right["job"], steps=steps)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", nargs=2, type=Path, action="append", required=True, metavar=("RECEIPT","INDEX"))
    parser.add_argument("--outlets", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    pars = coefficients(args.outlets)
    runs = [read_run(r,i,args.outlets,pars) for r,i in args.run]
    require(len({r["job"] for r in runs}) == len(runs), "Duplicate original job")
    output = dict(kind="ns_exo_patient_closed_outlet_histories", schema_version=1, runs=runs,
                  comparisons=[compare(a,b) for a,b in combinations(runs,2)],
                  scope="Committed post-step Windkessel values as printed. RC circuit closure uses six-significant-digit bounds. Relative Euclidean differences use the first listed run as reference. No input-flow balance or continuous-time error is inferred.")
    with args.output.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(output,stream,indent=2,allow_nan=False)
        stream.write("\n")
    print(json.dumps(dict(jobs=[r["job"] for r in runs], outlet_steps=len(runs)*3*56)))


if __name__ == "__main__":
    main()
