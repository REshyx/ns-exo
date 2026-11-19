import csv
import math
from pathlib import Path
import sys


def read(path):
    signatures = {}
    times = {}
    rows = {}
    for line in Path(path).read_text().splitlines():
        if not line.startswith("BENCH ") or line.startswith("BENCH command"):
            continue
        _, kind, *tokens = line.split()
        fields = dict(token.split("=", 1) for token in tokens if "=" in token)
        if kind in ("mesh", "asm"):
            key = {"mesh": "fine_layout", "asm": "signature"}[kind]
            if kind in signatures and fields[key] != signatures[kind]:
                raise ValueError(f"{path}: {kind} signature changed")
            signatures[kind] = fields[key]
        elif kind == "snapshot_read":
            times[fields["step"]] = fields["t"]
        elif kind == "coarse_error":
            step = fields.pop("step")
            rows[step] = {"step": step, "t": times[step], **{k: float(v) for k, v in fields.items()}}
    if signatures.keys() != {"mesh", "asm"}:
        raise ValueError(f"{path}: missing fine layout or RAS signature")
    return signatures, rows


def main():
    steps = sys.argv[1].split(",")
    reference_signature, centerline = read(sys.argv[2])
    hand_signature, hand = read(sys.argv[3])
    if reference_signature != hand_signature or set(steps) != hand.keys() or hand.keys() != centerline.keys():
        raise ValueError("Different fine layouts, RAS subdomains or snapshots")
    components = ("axial", "transverse", "pressure", "residual")
    report = []
    for step in steps:
        if centerline[step]["t"] != hand[step]["t"]:
            raise ValueError(f"Different times at step {step}")
        for component in components:
            key = f"{component}_before"
            if not math.isclose(centerline[step][key], hand[step][key], rel_tol=1e-10, abs_tol=1e-14):
                raise ValueError(f"RAS starting {component} differs at step {step}")
        for method, data in (("centerline", centerline), ("hand", hand)):
            row = {"method": method, **data[step]}
            for component in components:
                before = row[f"{component}_before"]
                after = row[f"{component}_after"]
                row[f"{component}_removed_pct"] = 100 * (1 - after / before) if before else ""
            report.append(row)
    writer = csv.DictWriter(sys.stdout, fieldnames=list(report[0]))
    writer.writeheader()
    writer.writerows(report)


if __name__ == "__main__":
    main()
