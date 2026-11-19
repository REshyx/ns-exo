#!/usr/bin/env python3
"""Add variant names and pair comparability to the common BENCH summary."""
import argparse
import csv
import importlib.util
from pathlib import Path
import sys

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location('bench_summary', Path(__file__).resolve().parents[1]/'summarize.py')
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('logs', type=Path, nargs='+')
args = parser.parse_args()
rows = []
for path in args.logs:
    records = bench.read_run(path)
    modes = ('additive', 'multiplicative') if bench.last(records, 'run').get('composition') == 'compare' else (None,)
    for mode in modes:
        row = bench.report(records, mode)
        row['variant'] = path.parent.name
        row['log'] = str(path)
        rows.append(row)
reference = next((r for r in rows if r.get('variant') == 'asm'), rows[0])
for row in rows:
    row['comparison_reference'] = reference['variant']
    row['comparable_to_reference'] = bench.comparable(row, reference)
columns = list(dict.fromkeys(key for row in rows for key in row))
writer = csv.DictWriter(sys.stdout, fieldnames=columns)
writer.writeheader()
writer.writerows(rows)
