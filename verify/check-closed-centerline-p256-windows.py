"""Bounded offline controls; no MPI, network, native queries or large payload."""
import argparse
import copy
import csv
import importlib.util
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'experiments/ddconf/numerics'))
spec=importlib.util.spec_from_file_location('p256_windows', ROOT/'experiments/ddconf/numerics/compare_closed_centerline_p256_windows.py')
tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)


def runtime_fixture():
    placements=[];samples=[];windows=[]
    for h in range(2):
        host='fixture'+str(h);block=[]
        for local in range(128):
            rank=128*h+local;top=dict(cpu=local, socket=0, core=local)
            placements.append(dict(rank=rank, host=host, cpus=[local], topology=[top]))
            block.append(dict(rank=rank, host=host, samples=[dict(time_ns=1000000000+rank, cpus=[local], topology=[top])]))
        samples+=block;windows.append((dict(path='/closed/'+host), dict(host=host, schema_version=1, ranks=block)))
    return dict(passed=True, requested_ranks=256, actual_ranks=256, hosts=['fixture0','fixture1'],
        runtime_audit_seconds=2.0, started_ns=1000000000, rank_records=placements, runtime_rank_records=samples), windows


def synthetic_run(job='2192384', duration=2):
    return dict(job=job, identity=dict(source='fixed', layout='fixed'), host_environment=dict(configured_runtime_seconds=duration),
        timing=dict(total=10., hook=8., first_full_PC_setup_seconds=None),
        petsc_events={k:dict(max_count=n, max_seconds=5., time_max_min_ratio=1.) for k,n in (('KSPSolve',1), ('PCSetUp',2))})


def main():
    p=argparse.ArgumentParser();p.add_argument('--output', type=Path, required=True)
    p.add_argument('--actual-report', type=Path);p.add_argument('--previous-report',type=Path)
    args=p.parse_args();checks=[]
    tool.require(args.previous_report is None or args.actual_report is not None, 'Previous comparison requires the new actual report')
    def check(name, ok):
        if not ok:raise AssertionError(name)
        checks.append(name)
    def reject(name, call):
        try:call()
        except (ValueError, TypeError, KeyError):checks.append(name);return
        raise AssertionError('Accepted '+name)
    check('original-P128-parser-byte-preserved', tool.fp(tool.original.__file__)['sha256'] ==
        '8d27020fc217d4dc948916d8a5bdb7e0de317aadc35dff46dbac71509b6d6f89')
    check('original-P128-data-byte-preserved', tool.fp(ROOT/'experiments/ddconf/evidence/20261120/agent-platform-rc-cl128-three-closed-timing-comparison.json')['sha256'] ==
        '192abf7f795028c0a7e78c6f28ba00586c69eb53cf2fb1c6977bd81d24211384')
    check('drun-resource-is-not-env', tool.forwarded(['drun','-R','core=1','/usr/bin/env','UCX_TLS=tcp,sm,self','python']) == {'UCX_TLS':'tcp,sm,self'})
    reject('duplicate-forwarded-env', lambda:tool.forwarded(['/usr/bin/env','X=1','X=2','python']))
    reject('absent-env-not-guessed', lambda:tool.forwarded(['drun','core=1','python']))
    l,w=runtime_fixture();r=tool.runtime_observations(l,w)
    check('actual-two-hosts-256-single-cores', r['ranks_per_host'] == {'fixture0':128,'fixture1':128} and r['runtime_rank_count'] == 256)
    check('finite-startup-window-scope', len(r['recorded_runtime_files']) == 2 and r['recorded_sample_ns_range'] == [1000000000,1000000255])
    l2,w2=copy.deepcopy((l,w));l2['runtime_rank_records']+=copy.deepcopy(l2['runtime_rank_records'])
    w2+=copy.deepcopy(w2);r2=tool.runtime_observations(l2,w2)
    check('overlapping-envelopes-preserved', r2['runtime_envelopes'] == 512 and r2['runtime_rank_count'] == 256 and len(r2['recorded_runtime_files']) == 4)
    for name,change in (
        ('missing-placement', lambda x,y:x['rank_records'].pop()),
        ('missing-runtime-rank', lambda x,y:x['runtime_rank_records'].pop()),
        ('nonunique-physical-CPU', lambda x,y:x['rank_records'][1].update(cpus=[0],topology=[dict(cpu=0,socket=0,core=0)])),
        ('different-runtime-binding', lambda x,y:x['runtime_rank_records'][0]['samples'][0]['topology'][0].update(core=9)),
        ('missing-raw-runtime-file', lambda x,y:y.pop()),
        ('unknown-raw-host', lambda x,y:y[0][1].update(host='other')),
        ('duplicate-raw-rank', lambda x,y:y[0][1]['ranks'].append(copy.deepcopy(y[0][1]['ranks'][0]))),
        ('empty-raw-window', lambda x,y:y[0][1].update(ranks=[])),
        ('different-raw-sample', lambda x,y:y[0][1]['ranks'][0]['samples'][0].update(time_ns=3)),
        ('wrong-requested-P', lambda x,y:x.update(requested_ranks=128)),
        ('wrong-actual-P', lambda x,y:x.update(actual_ranks=128)),
        ('zero-duration', lambda x,y:x.update(runtime_audit_seconds=0)),
        ('nonfinite-duration', lambda x,y:x.update(runtime_audit_seconds=float('inf'))),
        ('boolean-duration', lambda x,y:x.update(runtime_audit_seconds=True))):
        # Break shared references as real separate original JSON files do.
        lx=json.loads(json.dumps(l));wx=json.loads(json.dumps(w));change(lx,wx)
        reject(name, lambda lx=lx,wx=wx:tool.runtime_observations(lx,wx))
    a,b=synthetic_run(),synthetic_run('2192797');b['timing'].update(total=20., hook=19.)
    out=tool.compare([a,b]);g=out['groups_by_recorded_policy_and_workload'][0]
    check('matched-policy-descriptive-only', len(out['groups_by_recorded_policy_and_workload']) == 1 and g['timing_summary']['total']['median'] == 15.)
    check('unmeasured-first-PC-remains-null', all(r['timing']['first_full_PC_setup_seconds'] is None for r in out['runs']))
    b['host_environment']['configured_runtime_seconds']=10
    check('two-and-ten-second-groups-not-pooled', len(tool.compare([a,b])['groups_by_recorded_policy_and_workload']) == 2)
    b['host_environment']['configured_runtime_seconds']=2;b['identity']['layout']='different'
    check('different-layout-not-pooled', len(tool.compare([a,b])['groups_by_recorded_policy_and_workload']) == 2)
    reject('duplicate-job-not-extra-sample', lambda:tool.compare([a,a]))
    reject('unknown-job-not-admitted', lambda:tool.compare([a,synthetic_run('other')]))
    reject('single-repeat-not-pair', lambda:tool.compare([a]))
    b=synthetic_run('2192797');b['petsc_events']['PCSetUp']['max_count']=3
    check('different-count-preserved-not-silent-match', tool.compare([a,b])['groups_by_recorded_policy_and_workload'][0]['all_event_names_and_max_counts_same'] is False)
    records=tool.bench('BENCH frozen wall_s=10\nBENCH linear wall_s=8 passed=1 true_residual=0.01 target=0.1\nBENCH system assembly_s=3\nBENCH ready setup_s=4\nBENCH coarse_factor wall_s=0.2')
    result=dict(execution=dict(wall_seconds=30))
    check('timer-difference-not-PC-setup', tool.timing(records,result)['outside_hook_but_inside_complete_seconds'] == 2 and tool.timing(records,result)['first_full_PC_setup_seconds'] is None)
    bad=copy.deepcopy(records);bad['frozen'][0]['values']['wall_s']='7'
    reject('negative-nesting-difference', lambda:tool.timing(bad,result))
    bad=copy.deepcopy(records);bad['linear'][0]['values']['true_residual']='1e999'
    reject('nonfinite-bench-number', lambda:tool.timing(bad,result))
    bad=copy.deepcopy(records);bad['linear'][0]['values']['true_residual']='1'
    reject('failed-original-target', lambda:tool.timing(bad,result))
    with tempfile.TemporaryDirectory() as directory:
        p=Path(directory);(p/'originals/raw').mkdir(parents=True);raw=p/'originals/raw/0';raw.write_bytes(b'{}')
        ref=tool.fp(raw);item=dict(remote_path='/closed/final',member='raw/0',bytes=ref['bytes'],sha256=ref['sha256'])
        (p/'originals/index.json').write_text(json.dumps(dict(files=[item])),encoding='utf-8')
        archive=tool.original.Archive(p);descriptor=archive.record('/closed/final')
        check('terminal-reference-hash-bound', tool.archived_ref(archive,descriptor) == {})
        descriptor['sha256']='0'*64
        reject('terminal-cross-reference-refused', lambda:tool.archived_ref(archive,descriptor))
        tool.tables(p, tool.compare([synthetic_run(),synthetic_run('2192797')]))
        with (p/'timing.csv').open(encoding='utf-8',newline='') as f:rows=list(csv.DictReader(f))
        check('two-repeat-CSV-no-third-hardcoding', len(rows) == 3 and '2192797_seconds' in rows[0] and '2192668_seconds' not in rows[0])
    if args.actual_report:
        report=tool.read(args.actual_report)
        check('actual-two-or-three-fixed-accepted-jobs', 2 <= len(report['runs']) <= 3 and all(r['job'] in tool.JOBS and r['original_strict_acceptance_recorded'] for r in report['runs']))
        check('actual-two-host-each-seven-libraries', all(len(r['host_environment']['host_witnesses']) == 2 and all(len(h['libraries']) == 7 for h in r['host_environment']['host_witnesses'].values()) for r in report['runs']))
        check('actual-complete-runtime-raw-reconciliation', all(r['host_environment']['raw_and_merged_envelopes_identical'] and r['host_environment']['runtime_rank_count'] == 256 for r in report['runs']))
        check('actual-first-PC-timer-not-invented', all(r['timing']['first_full_PC_setup_seconds'] is None for r in report['runs']))
        check('actual-old-success-not-new-qualification', report['new_MPI'] == report['new_scheduler_queries'] == 0 and all(r['new_formal_acceptance_granted'] is False for r in report['runs']))
        if args.previous_report:
            previous=tool.read(args.previous_report)
            check('previous-two-report-byte-preserved',tool.fp(args.previous_report)['sha256']=='b03139adf0000a2362c19eccfe7f78cf0f8f1a3aa370cc05731e67ee10649cec')
            current={r['job']:r for r in report['runs']}
            check('previous-two-run-objects-identical',len(previous['runs'])==2 and all(r==current[r['job']]for r in previous['runs']))
            groups=report['groups_by_recorded_policy_and_workload']
            check('exact-three-named-jobs-single-two-second-group',set(current)==tool.JOBS and len(groups)==1
                and groups[0]['jobs']==sorted(tool.JOBS)and groups[0]['configured_runtime_seconds']==2.)
            values=[r['timing']['complete_frozen_KSPSolve_seconds']for r in report['runs']]
            check('three-summary-median-explicit',groups[0]['timing_summary']['complete_frozen_KSPSolve_seconds']['median']==sorted(values)[1]==241.286241588)
            with args.actual_report.with_name('timing.csv').open(encoding='utf-8',newline='')as f:table=list(csv.DictReader(f))
            check('three-column-CSV-all-window-values',len(table)==len(report['runs'][0]['timing'])and all(
                (row[r['job']+'_seconds']==''if r['timing'][row['window']]is None else float(row[r['job']+'_seconds'])==r['timing'][row['window']])
                for row in table for r in report['runs']))
            with args.actual_report.with_name('events.csv').open(encoding='utf-8',newline='')as f:table=list(csv.DictReader(f))
            check('three-event-column-order-and-counts',len(table)==79 and all(
                int(row[r['job']+'_max_count'])==r['petsc_events'][row['event']]['max_count']
                and float(row[r['job']+'_max_seconds'])==r['petsc_events'][row['event']]['max_seconds']
                and float(row[r['job']+'_time_max_min_ratio'])==r['petsc_events'][row['event']]['time_max_min_ratio']
                for row in table for r in report['runs']))
            check('analysis-and-original-parser-source-identical',report['script']==previous['script']and report['reused_parser']==previous['reused_parser'])
    tool.save(args.output, dict(passed=True, checks=checks, count=len(checks), scope='Offline parser/data controls only',new_MPI=0,new_queries=0))
    print(json.dumps(dict(passed=True, checks=len(checks))))


if __name__=='__main__':
    main()
