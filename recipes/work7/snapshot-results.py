"""Verify the shared snapshots and summarize each replayed linear solve."""
import csv
import math
from pathlib import Path
import shlex
import sys


def records(path):
    for line in path.read_text().splitlines():
        if line.startswith("BENCH ") and not line.startswith("BENCH command"):
            _, kind, *tokens = line.split()
            yield kind, dict(token.split("=", 1) for token in tokens if "=" in token)


def load_reference(path):
    snapshots = {}
    pending = None
    layout = None
    asm = None
    for kind, row in records(path):
        if kind == "mesh":
            layout = row["fine_layout"]
        elif kind == "asm":
            asm = row["signature"]
        elif kind == "snapshot_write":
            pending = row
        elif kind == "linear" and pending:
            snapshots[pending["step"]] = {**pending, "rhs_norm": row["rhs_norm"]}
            pending = None
    if not snapshots or not layout or not asm:
        raise ValueError("Reference snapshots or fine-level signatures are missing")
    return layout, asm, snapshots


def replay(path, reference):
    expected_layout, expected_asm, snapshots = reference
    pending = None
    rows = {}
    run = {}
    layout = None
    asm = None
    transfer = {}
    setup = {}
    for kind, row in records(path):
        if kind == "run":
            run = row
        elif kind == "mesh":
            layout = row["fine_layout"]
        elif kind == "asm":
            asm = row["signature"]
        elif kind == "transfer":
            transfer = row
        elif kind == "ready":
            setup = row
        elif kind == "snapshot_read":
            pending = row
        elif kind == "linear" and pending:
            step = pending["step"]
            original = snapshots[step]
            for k in ("t", "shift"):
                if pending[k] != original[k]:
                    raise ValueError(f"{path}: {k} differs at step {step}")
            if not math.isclose(float(row["rhs_norm"]), float(original["rhs_norm"]), rel_tol=1e-12):
                raise ValueError(f"{path}: RHS differs at step {step}")
            rows[step] = dict(
                method=run["method"], host=run["host"], ranks=run["ranks"],
                fine_layout=layout, asm_signature=asm, **pending, **row,
                coarse_dofs=transfer.get("coarse_dofs", "0"),
                transfer_s=transfer.get("wall_s", ""), setup_s=setup.get("setup_s", ""),
            )
            pending = None
        elif kind == "snapshot_solve":
            rows[row["step"]]["solve_with_pc_setup_s"] = row["wall_s"]
    with path.open() as log:
        command = next(shlex.split(line) for line in log if line.startswith("BENCH command "))
    expected_steps = set(command[command.index("-bench_snapshot_steps") + 1].split(","))
    if layout != expected_layout or asm != expected_asm or rows.keys() != expected_steps or pending:
        raise ValueError(f"{path}: missing results or fine-level signature mismatch")
    return rows


def main():
    reference = load_reference(Path(sys.argv[1]))
    rows = [replay(Path(path), reference) for path in sys.argv[2:]]
    if not rows or any(group.keys() != rows[0].keys() for group in rows):
        raise ValueError("Replay methods did not finish the same set of snapshots")
    writer = csv.DictWriter(sys.stdout, fieldnames=list(next(iter(rows[0].values()))))
    writer.writeheader()
    for group in rows:
        writer.writerows(group.values())


if __name__ == "__main__":
    main()
