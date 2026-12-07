#!/usr/bin/env python3
"""No-MPI publication/visibility races and rejected record counterexamples."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
P = ROOT / 'experiments/ddconf/platforms'
sys.path.insert(0, str(P))
import rank_wrapper as records
spec = importlib.util.spec_from_file_location('launch_publication_check', P / 'launch.py')
launch = importlib.util.module_from_spec(spec); spec.loader.exec_module(launch)
sys.path.insert(0, str(P.parent))
import publication_probe


def placement(rank, declared=False, window='123'):
    row = {'schema_version': 1, 'rank': rank, 'host': 'test-host', 'pid': 1000+rank,
           'cpus': [rank], 'topology': [{'cpu': rank, 'socket': 0, 'core': rank}]}
    if declared: row['runtime_monitor'] = {'schema_version': 1, 'seconds': 2., 'window': window,
                                        'file': 'runtime-affinity-test-host-'+window+'.json'}
    return row


def sample(rank, cpu=None):
    cpu = rank if cpu is None else cpu
    return {'rank': rank, 'host': 'test-host', 'samples': [{'time_ns': 1, 'cpus': [cpu],
            'topology': [{'cpu': cpu, 'socket': 0, 'core': cpu}]}]}


def prepare(root, p=2, declared=False):
    (root / 'rank-placement').mkdir()
    for rank in range(p): records.atomic_json(root / 'rank-placement' / ('rank-%06d.json' % rank), placement(rank, declared))


def runtime(root, ranks=(0, 1), complete=None, name='runtime-affinity-test-host-123.json'):
    value = {'schema_version': 1, 'host': 'test-host', 'ranks': [sample(r) for r in ranks]}
    if complete is not None: value['publication_completed'] = complete
    records.atomic_json(root / name, value)
    return root / name


class ProbeWorker(unittest.TestCase):
    def test_python_payload_is_frozen_file(self):
        command = publication_probe.worker_command()
        self.assertEqual(command, [sys.executable, str(P/'publication_probe_worker.py')])
        self.assertNotIn('-c', command)
        compile(Path(command[1]).read_bytes(), command[1], 'exec')

    @unittest.skipUnless(hasattr(os, 'sched_getaffinity'), 'requires real Linux affinity')
    def test_drun_style_shell_payload_runs_real_worker(self):
        command = publication_probe.worker_command()
        # Reproduce the relevant drun shell reconstruction rather than invoking
        # Python directly; the previous inline -c payload failed at this layer.
        env = dict(os.environ, UCX_TLS='tcp,sm,self', PMIX_RANK='7')
        result = subprocess.run(['bash', '-c', ' '.join(command)], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)
        self.assertEqual(row['rank']['PMIX_RANK'], '7')
        self.assertEqual(row['UCX_TLS'], 'tcp,sm,self')
        self.assertEqual(row['cpus'], sorted(os.sched_getaffinity(0)))


class Publication(unittest.TestCase):
    def test_atomic_final_not_visible_before_flush(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'rank.json'; opened, release = threading.Event(), threading.Event(); errors = []
            def pause(_fd): opened.set(); self.assertTrue(release.wait(1))
            def writer():
                try: records.atomic_json(p, {'data': 'x'*1024**2})
                except BaseException as e: errors.append(e)
            with mock.patch.object(records.os, 'fsync', side_effect=pause):
                t = threading.Thread(target=writer); t.start(); self.assertTrue(opened.wait(1))
                self.assertFalse(p.exists()); self.assertEqual(len(list(Path(directory).glob('*.partial-*'))), 1)
                release.set(); t.join(2)
            self.assertFalse(t.is_alive()); self.assertEqual(errors, []); self.assertEqual(len(json.loads(p.read_text())['data']), 1024**2)

    def test_no_overwrite_and_failed_private_inode_retained(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'rank.json'; records.atomic_json(p, {'rank': 1}); before = p.read_bytes()
            with self.assertRaises(FileExistsError): records.atomic_json(p, {'rank': 2})
            self.assertEqual(p.read_bytes(), before); self.assertEqual(len(list(Path(directory).glob('*.partial-*'))), 1)

    def test_owned_snapshot_replacement_is_complete(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'runtime.json'; records.atomic_json(p, {'done': False}); records.atomic_json(p, {'done': True}, replace=True)
            self.assertEqual(json.loads(p.read_text()), {'done': True})

    def test_large_aggregate_stream_is_not_a_single_record(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'launch-evidence.json'
            value = {'rank_records': [{'rank': i, 'witness': 'x'*8192} for i in range(2048)]}
            records.atomic_json(p, value, max_bytes=None)
            self.assertGreater(p.stat().st_size, records.RECORD_MAX_BYTES)
            stored = json.loads(p.read_bytes()); self.assertEqual(len(stored['rank_records']), 2048)
            self.assertEqual(stored['rank_records'][-1], value['rank_records'][-1])
            denied = Path(directory) / 'rank-too-large.json'
            with self.assertRaisesRegex(ValueError, 'byte limit'): records.atomic_json(denied, value)
            self.assertFalse(denied.exists())

    def test_delayed_missing_then_empty_then_complete(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'rank.json'; journal = []
            def later(): time.sleep(.02); p.write_bytes(b''); time.sleep(.05); p.write_bytes(b'{"rank":0}')
            t = threading.Thread(target=later); t.start()
            self.assertEqual(records.read_record(p, time.monotonic()+.5, journal), {'rank': 0}); t.join()
            self.assertGreater(journal[-1]['attempts'], 1); self.assertTrue(journal[-1]['last_transient_error'])

    def test_truncated_then_complete(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'rank.json'; p.write_bytes(b'{"rank":'); journal = []
            t = threading.Thread(target=lambda: (time.sleep(.05), p.write_bytes(b'{"rank":0}'))); t.start()
            self.assertEqual(records.read_record(p, time.monotonic()+.5, journal), {'rank': 0}); t.join()

    def test_permanent_bad_json_reports_path_bytes_deadline(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'bad.json'; p.write_bytes(b'{'); journal = []
            with self.assertRaisesRegex(ValueError, 'bad.json bytes=1.*deadline_monotonic'):
                records.read_record(p, time.monotonic()+.04, journal)
            self.assertFalse(journal[-1]['passed']); self.assertEqual(p.read_bytes(), b'{')

    def test_oversized_fails_without_wait(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'large.json'; p.write_bytes(b' '*65); journal = []; start = time.monotonic()
            with self.assertRaisesRegex(ValueError, 'byte limit'):
                records.read_record(p, start+1, journal, max_bytes=64)
            self.assertLess(time.monotonic()-start, .2); self.assertEqual(journal[-1]['attempts'], 1)

    def test_duplicate_keys_and_nonfinite_rejected(self):
        for raw in (b'{"rank":0,"rank":1}', b'{"value":NaN}', b'{"value":1e999}', b'[]'):
            with tempfile.TemporaryDirectory() as directory:
                p = Path(directory) / 'bad.json'; p.write_bytes(raw)
                with self.subTest(raw=raw), self.assertRaises(ValueError): records.read_record(p, time.monotonic()+.01, [])

    def test_semantic_bad_record_cannot_be_replaced_into_success(self):
        for raw in (b'{"rank":0,"rank":1}', b'{"value":NaN}'):
            with tempfile.TemporaryDirectory() as directory:
                p = Path(directory) / 'bad.json'; p.write_bytes(raw); journal = []
                t = threading.Thread(target=lambda: (time.sleep(.05), p.write_bytes(b'{"rank":0}'))); t.start()
                with self.assertRaisesRegex(ValueError, 'RecordSemanticError'):
                    records.read_record(p, time.monotonic()+.5, journal)
                t.join(); self.assertEqual(journal[-1]['attempts'], 1); self.assertFalse(journal[-1]['passed'])

    def test_all_retry_read_bytes_and_attempts_count_toward_budget(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'partial.json'; p.write_bytes(b'{'); journal = []
            with mock.patch.object(records, 'RECORD_TOTAL_BYTES', 2):
                with self.assertRaisesRegex(ValueError, 'cumulative record byte budget'):
                    records.read_record(p, time.monotonic()+1, journal)
            self.assertEqual(journal[0]['read_bytes'], 2); self.assertEqual(journal[0]['attempts'], 3)
            journal = []
            with mock.patch.object(records, 'RECORD_TOTAL_ATTEMPTS', 2):
                with self.assertRaisesRegex(ValueError, 'cumulative record attempt budget'):
                    records.read_record(p, time.monotonic()+1, journal)
            self.assertEqual(journal[0]['attempts'], 2); self.assertEqual(journal[0]['read_bytes'], 2)

    def test_permission_failure_is_not_retried(self):
        journal = []; start = time.monotonic()
        with mock.patch.object(Path, 'stat', side_effect=PermissionError('blocked')):
            with self.assertRaisesRegex(ValueError, 'PermissionError'): records.read_record(Path('/denied'), start+2, journal)
        self.assertEqual(journal[-1]['attempts'], 1); self.assertLess(time.monotonic()-start, .2)

    def test_present_valid_record_gets_one_read_after_retry_wait_budget(self):
        with tempfile.TemporaryDirectory() as directory:
            p = Path(directory) / 'valid.json'; p.write_bytes(b'{"rank":0}')
            self.assertEqual(records.read_record(p, time.monotonic()-1, []), {'rank': 0})


class Collector(unittest.TestCase):
    def test_high_rank_present_metadata_after_wait_deadline(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root/'rank-placement').mkdir(); count = 1024
            for rank in range(count):
                (root/'rank-placement'/('rank-%06d.json'%rank)).write_text(json.dumps(placement(rank)))
            runtime(root, range(count)); e = {}
            r, rt = launch.collect_records(root, count, 2., e, wait_seconds=0.)
            self.assertEqual(len(r), count); self.assertEqual(len(rt), count)
            self.assertTrue(launch.validate(r, count, {'allocated_hosts':['test-host']}, rt)['passed'])

    def test_legacy_records_and_existing_runtime(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); prepare(root); runtime(root); e = {}
            r, rt = launch.collect_records(root, 2, 2., e, .2)
            self.assertEqual(len(r), 2); self.assertEqual(len(rt), 2)
            self.assertTrue(e['runtime_record_collection']['legacy_without_window_declaration'])

    def test_duration_zero_retains_no_sampler_contract(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); prepare(root); e = {}
            self.assertEqual(launch.collect_records(root, 2, 0., e, .2)[1], [])
            self.assertTrue(e['runtime_record_collection']['sampling_explicitly_disabled'])

    def test_declared_window_waits_for_complete_atomic_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); prepare(root, declared=True); p = runtime(root, complete=False); e = {}
            def done():
                time.sleep(.05); value = json.loads(p.read_text()); value['publication_completed'] = True; records.atomic_json(p, value, replace=True)
            t = threading.Thread(target=done); t.start(); r, rt = launch.collect_records(root, 2, 2., e, .5); t.join()
            self.assertEqual(len(rt), 2); self.assertGreater(len(e['record_reads']), 3)

    def test_complete_marker_does_not_replace_physical_coverage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); prepare(root, declared=True); runtime(root, (0,), True)
            with self.assertRaisesRegex(ValueError, 'coverage/completion missing'): launch.collect_records(root, 2, 2., {}, .04)

    def test_missing_rank_uses_one_global_budget(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); prepare(root, p=1); e = {}; start = time.monotonic()
            with self.assertRaisesRegex(ValueError, 'rank-000001.json.*deadline_monotonic'):
                launch.collect_records(root, 8, 2., e, .05)
            self.assertLess(time.monotonic()-start, .25); self.assertEqual(len(e['rank_records']), 1)

    def test_valid_json_wrong_rank_not_retried(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); prepare(root); p = root/'rank-placement/rank-000001.json'; records.atomic_json(p, placement(0), replace=True)
            start = time.monotonic()
            with self.assertRaisesRegex(ValueError, 'misnumbered.*rank-000001'): launch.collect_records(root, 2, 2., {}, 1.)
            self.assertLess(time.monotonic()-start, .2); self.assertEqual(json.loads(p.read_text())['rank'], 0)

    def test_extra_rank_file_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); prepare(root, p=3)
            with self.assertRaisesRegex(ValueError, 'unexpected rank.*rank-000002'): launch.collect_records(root, 2, 0., {}, .2)

    def test_declared_path_escape_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); prepare(root, declared=True); p = root/'rank-placement/rank-000000.json'
            value = json.loads(p.read_text()); value['runtime_monitor']['file'] = '../outside.json'; records.atomic_json(p, value, replace=True)
            with self.assertRaisesRegex(ValueError, 'exact local basename'): launch.collect_records(root, 2, 2., {}, .2)

    def test_missing_runtime_file_is_not_passed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); prepare(root, declared=True)
            with self.assertRaisesRegex(ValueError, 'runtime-affinity-test-host-123.json'): launch.collect_records(root, 2, 2., {}, .04)

    def test_multiple_windows_all_retained_bad_sample_not_deduplicated(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); prepare(root); runtime(root); p = runtime(root, name='runtime-affinity-test-host-124.json')
            value = json.loads(p.read_text()); value['ranks'][0]['samples'] = [sample(0, 3)['samples'][0]]; records.atomic_json(p, value, replace=True)
            r, rt = launch.collect_records(root, 2, 2., {}, .2)
            self.assertEqual(len(rt), 4)
            result = launch.validate(r, 2, {'allocated_hosts': ['test-host']}, rt)
            self.assertFalse(result['passed']); self.assertIn('moved away', str(result['errors']))

    def test_topology_is_rejected_as_a_whole(self):
        for topology in ([{'socket':0,'core':0}, 'garbage'], [{'socket':0,'core':0}, {}], None,
                         [{'socket':True,'core':0}], [{'socket':0,'core':-1}]):
            row = placement(0); row['topology'] = topology
            with self.subTest(topology=topology):
                self.assertIsNone(launch.physical_keys(row))
                self.assertFalse(launch.validate([row], 1, {'allocated_hosts':['test-host']}, [])['passed'])

    def test_wrong_runtime_host_and_invalid_samples_rejected(self):
        for change in ('host', 'samples'):
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory); prepare(root); p = runtime(root); v = json.loads(p.read_text())
                if change == 'host': v['host'] = 'foreign'
                else: v['ranks'][0]['samples'] = []
                records.atomic_json(p, v, replace=True)
                with self.assertRaisesRegex(ValueError, 'invalid/?.*runtime'): launch.collect_records(root, 2, 2., {}, .2)

    def test_native_exit_zero_does_not_hide_collection_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fake = {'kind': 'local', 'allocated_hosts': ['test-host'], 'allocated_cpu_slots': 1}
            with mock.patch.dict(os.environ, {'DDCONF_RUN_DIR': str(root)}, clear=False), mock.patch.object(sys, 'argv', ['launch.py', 'local', '1', '/fake/executable']), \
                    mock.patch.object(launch.os, 'access', return_value=True), mock.patch.object(launch, 'allocation', return_value=fake), \
                    mock.patch.object(launch.shutil, 'which', return_value='/fake/mpiexec'), mock.patch.object(launch, 'capture', return_value={'exit': 0, 'stdout': 'Open MPI'}), \
                    mock.patch.object(launch, 'dependency_fingerprints', return_value={}), mock.patch.object(launch.subprocess, 'call', return_value=0), \
                    mock.patch.object(launch, 'collect_records', side_effect=ValueError('bad record path=raw.json bytes=0 deadline=1')):
                self.assertEqual(launch.main(), 3)
            value = json.loads((root/'launch-evidence.json').read_text())
            self.assertFalse(value['passed']); self.assertEqual(value['launcher_exit'], 0); self.assertEqual(value['status'], 'failed')


if __name__ == '__main__':
    suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in (Publication, Collector, ProbeWorker))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print(json.dumps({'kind': 'ns_exo_launch_publication_software_controls', 'tests': result.testsRun, 'passed': result.wasSuccessful(),
                      'actual_MPI': 0, 'actual_native_queries': 0, 'PDE_qualification': False}))
    raise SystemExit(0 if result.wasSuccessful() else 1)
