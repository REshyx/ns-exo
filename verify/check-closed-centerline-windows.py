"""Parser/data-integrity controls for an offline scientific comparison."""
import argparse
import csv
import importlib.util
import json
from pathlib import Path
import tempfile

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('closed_windows',ROOT/'experiments/ddconf/numerics/compare_closed_centerline_windows.py')
tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)


def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--actual-report',type=Path);a=p.parse_args();checks=[]
 def check(name,value):
  assert value,name
  checks.append(dict(name=name,passed=True))
 def reject(name,call):
  try:call()
  except(ValueError,KeyError,TypeError):checks.append(dict(name=name,passed=True));return
  raise AssertionError(name)
 event='KSPSolve 1 1.0 2.2002e+02 1.0 1.14e+10 1.3 9.5e+04 9.5e+03 2.0e+02\nPCSetUp 2 1.0 1.0609e+02 1.6 2.39e+09 1.6 6.6e+04 6.9e+04 5.3e+02\n'
 e=tool.events(event)
 check('preserves-rounded-max-and-count-semantics',e['KSPSolve']['max_seconds']==220.02 and e['PCSetUp']['max_count']==2 and e['PCSetUp']['time_max_min_ratio']==1.6)
 reject('duplicate-event-needs-explicit-stage-model',lambda:tool.events(event+event))
 reject('missing-event-not-invented-zero',lambda:tool.events(event.splitlines()[0]))
 reject('nonfinite-event-rejected',lambda:tool.events(event.replace('1.0609e+02','1e999')))
 records=tool.bench('BENCH frozen wall_s=257.247860852\nBENCH memory stage=complete max_rank_hwm_bytes=2466967552\n')
 check('separate-overlapping-record-types',tool.one(records,'frozen')['wall_s']=='257.247860852')
 reject('duplicate-BENCH-field',lambda:tool.bench('BENCH frozen wall_s=1 wall_s=2'))
 reject('duplicate-BENCH-record-not-collapsed',lambda:tool.one(tool.bench('BENCH frozen wall_s=1\nBENCH frozen wall_s=2'),'frozen'))
 reject('duplicate-env-assignment',lambda:tool.assignments(['UCX_TLS=tcp','UCX_TLS=sm']))
 with tempfile.TemporaryDirectory()as directory:
  root=Path(directory);(root/'originals/raw').mkdir(parents=True);raw=root/'originals/raw/0';raw.write_bytes(b'{}')
  row=tool.fp(raw);item=dict(remote_path='/closed/original',member='raw/0',bytes=row['bytes'],sha256=row['sha256'])
  (root/'originals/index.json').write_text(json.dumps(dict(files=[item])),encoding='utf-8')
  arc=tool.Archive(root);check('exact-archive-identity',arc.json('/closed/original')=={} and arc.verified_files==1)
  raw.write_bytes(b'{"changed":true}')
  reject('changed-archive-rejected-before-analysis',lambda:tool.Archive(root))
  for n,data in enumerate([b'{"x":1e999}',b'{"x":NaN}',b'{"x":1,"x":2}',b'']):
   q=root/str(n);q.write_bytes(data);reject('strict-json-%d'%n,lambda q=q:tool.read(q))
 if a.actual_report:
  report=tool.read(a.actual_report);require=tool.require
  check('actual-exact-three-jobs',report['passed'] and {r['job']for r in report['runs']}==tool.JOBS)
  check('no-fictitious-first-PC-timer',all(r['timing']['first_full_PC_setup_seconds']is None for r in report['runs']))
  with a.actual_report.with_name('timing.csv').open(newline='',encoding='utf-8')as f:rows=list(csv.DictReader(f))
  check('actual-csv-contract-and-distinct-window-scope',len(rows)==7 and all(r['2192106_seconds'] and r['2192667_seconds'] and r['2192668_seconds'] and r['median'] and 'not additive'in r['scope']for r in rows))
 tool.save(a.output,dict(passed=True,checks=checks,new_MPI=0,new_queries=0,scope='Offline parser/integrity and original derived-output controls only'))
 print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':main()
