"""Check RC print precision and detect swapped or missing patient outlet records."""
from decimal import Decimal
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"experiments/ddconf/numerics"))
from large_outlet_trajectories import compare, difference, half_print_unit, states


def rejects(function, *args):
    try:
        function(*args)
    except ValueError:
        return
    raise AssertionError("Expected rejection")


def main():
    pars = {i+80:(i,Decimal(1),Decimal(".001")) for i in range(1,57)}
    lines = []
    for tag,(i,_,_) in pars.items():
        lines.extend([f"WK outlet{i} FaceSet={tag} area=1", "  Rp=0. Rd=1. C=0.001 L=0. Pv=0. Pd0=0."])
    lines.append("0 TS dt 0.001 time 0.")
    # Manufactured P = step, with Q implied by a different RC per-step calculation.
    for step in (1,2,3):
        for tag,(i,_,_) in pars.items():
            lines.append(f"WK step outlet{i} FaceSet={tag} Q={step+1}. dQdt=1. P={step}. Pd={step}.")
        lines.append(f"{step} TS dt 0.001 time {step*.001}")
    work = states(lines,pars)
    assert [v["total_outlet_Q"] for v in work] == [112.,168.,224.]
    assert all(v["max_RC_defect_over_print_bound"] < 1.e-8 for v in work)
    assert half_print_unit(Decimal("1.00")) == half_print_unit(Decimal("1")) == 5.e-6
    assert half_print_unit(Decimal("0")) == 0.
    index = 113
    first = lines[index]
    assert first.startswith("WK step outlet1 FaceSet=81 ")
    for old,new in [("Q=2.","Q=2.04"), ("P=1.","P=3."), ("FaceSet=81","FaceSet=82")]:
        mutated = lines[:]
        mutated[index] = first.replace(old,new)
        rejects(states,mutated,pars)
    rejects(states,lines[:index]+lines[index+1:],pars)
    mutated = lines[:]
    mutated[-1] = "3 TS dt 0.001 time 0.002"
    rejects(states,mutated,pars)
    mutated = lines[:]
    mutated[1] = lines[1].replace("Rd=1.","Rd=2.")
    rejects(states,mutated,pars)
    common = dict(cohort={"source":"test"}, common_options="fixed", physical_inputs={}, accepted_steps=work)
    a,b = dict(common,job="a"),dict(common,job="b")
    pairs = compare(a,b)
    assert all(s["Q"]["relative_euclidean"] == 0 for s in pairs["steps"])
    rejects(compare,a,dict(b,common_options="other"))
    assert difference(work[0]["outlets"], work[2]["outlets"], "P")["relative_euclidean"] == 2.
    print("PASS three complete analytic steps and inconsistent flux, pressure, tag, time, coefficient and controls")


if __name__ == "__main__":
    main()
