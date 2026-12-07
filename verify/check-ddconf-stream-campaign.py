#!/usr/bin/env python3
"""Check byte accounting against a complete small complex and one large model.

Also execute a real controller child deadline and verify retained diagnostics.
No netCDF reader, MPI or scheduler is invoked by this check.
"""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'experiments/ddconf'))
import mesh_stream_campaign as campaign

spec = importlib.util.spec_from_file_location('geometry_fixture', ROOT / 'verify/check-ddconf-mesh-stream.py')
fixture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
records = fixture.records(*fixture.box(1))
header = {'nodes': 8, 'tetrahedra': 6, 'side_members': 12, 'named_side_members': 0, 'nodeset_members': 0,
          'block_sizes': [6], 'side_sizes': [12]}
model = campaign.byte_model(header, 1, euler_characteristic=1)
expected = sum(len(rows) * {'E': 104, 'I': 128, 'L': 120}[kind] for kind, rows in records.items())
assert model['conditional_estimate']['canonical_bytes'] == expected == 22776
assert model['raw_candidate_records'] == {'E': 74, 'I': 24, 'L': 18}
assert model['raw_candidate_bytes'] == 12928
assert model['per_face_random_connectivity_reads'] == 0
assert campaign.byte_model(header)['conditional_estimate'] is None
large = {'nodes': 7183990, 'tetrahedra': 37563960, 'side_members': 3735240,
         'named_side_members': 3735240, 'nodeset_members': 0,
         'block_sizes': [37563960], 'side_sizes': [3735240]}
model = campaign.byte_model(large, 256, euler_characteristic=0)
estimate = model['conditional_estimate']
assert estimate['counts']['edges'] == 46615570 and estimate['canonical_bytes'] == 82552396960
assert model['raw_candidate_bytes'] == 68357185520 and model['side_reference_bytes'] == 119527680
assert model['connectivity_chunk_reads_65536'] == 574
assert estimate['oracle_peak_generated_bytes_upper'] > 3 * model['raw_candidate_bytes']
assert campaign.merge_extra(10000000, 120, 1) > 0
args = campaign.parse(['plan', '--output', '/tmp/review.json', '--campaign-root', '/home/share/cohort/prepare-1',
                      '--cache-output', '/home/share/cohort/ns-exo/runs/cache',
                      '--source', '/data/mesh.e', '--oracle-script', '/tools/mesh_stream.py', '--oracle-driver', '/tools/oracle',
                      '--cache-script', '/tools/mesh_cache.py', '--cache-driver', '/tools/cache', '--scratch-root', '/home/share/cohort',
                      '--source-backend', 'indexed', '--total-seconds', '21600'])
args.key_reuse = True
commands, raw = campaign.command_plan(args, large, {'path': '/data/mesh.e'})
conversion = next(command for name, command, seconds in commands if name == 'conversion')
assert conversion[conversion.index('--ranks') + 1] == '1'
assert conversion[conversion.index('--exodus-reader') + 1] == 'indexed'
assert '--source-backend' not in conversion and '--stream-builtin-key-reuse' in conversion
assert str(raw) == '/home/share/cohort/prepare-1/oracle/sorted.json'
with tempfile.TemporaryDirectory(prefix='stream-controller-check-') as temporary:
    output = Path(temporary)
    args = SimpleNamespace(total_seconds=62, controller_started_monotonic=time.monotonic(),
                           scratch_root=output, disk_limit_bytes=1024**2, progress_seconds=1)
    runner = campaign.AllocationRunner(args, output)
    try:
        runner.run('short-deadline', [sys.executable, '-c', 'import time; time.sleep(10)'], 1)
    except ValueError:
        pass
    else:
        raise AssertionError('Controller must enforce its actual child deadline')
    finally:
        runner.progress.close()
    result = campaign.stream.read(output / 'short-deadline-execution.json')
    assert result['passed'] is False and result['error'] == 'stage_timeout'
    assert (output / 'short-deadline.log').is_file() and (output / 'controller-progress.jsonl').is_file()
with tempfile.TemporaryDirectory(prefix='stream-nested-session-') as temporary:
    output = Path(temporary)
    args = SimpleNamespace(total_seconds=62, controller_started_monotonic=time.monotonic(),
                           scratch_root=output, disk_limit_bytes=1024**2, progress_seconds=1)
    marker = output / 'orphan-wrote.txt'
    child = 'import time,pathlib;time.sleep(2);pathlib.Path(' + repr(str(marker)) + ').write_text("orphan");time.sleep(10)'
    wrapper = 'import subprocess,sys,time;subprocess.Popen([sys.executable,"-c",' + repr(child) + '],start_new_session=True);time.sleep(10)'
    runner = campaign.AllocationRunner(args, output)
    try:
        runner.run('nested-new-session', [sys.executable, '-c', wrapper], 1)
    except ValueError:
        pass
    else:
        raise AssertionError('Nested session must be terminated on deadline')
    finally:
        runner.progress.close()
    result = campaign.stream.read(output / 'nested-new-session-execution.json')
    cleanup = result['process_cleanup']
    assert result['passed'] is False and result['error'] == 'stage_timeout'
    assert cleanup['passed'] and not cleanup['remaining_running']
    assert len(cleanup['known']) >= 2 and len({row['session'] for row in cleanup['known']}) >= 2
    time.sleep(1.2)
    assert not marker.exists(), 'A leaked new-session child continued writing after wrapper termination'
with tempfile.TemporaryDirectory(prefix='stream-fast-cap-') as temporary:
    output = Path(temporary)
    args = SimpleNamespace(total_seconds=65, controller_started_monotonic=time.monotonic(),
                           scratch_root=output, disk_limit_bytes=1024**2, progress_seconds=30)
    runner = campaign.AllocationRunner(args, output)
    code = 'from pathlib import Path;Path(' + repr(str(output / 'payload.bin')) + ').write_bytes(b"x"*(2*1024**2))'
    try:
        runner.run('fast-cap', [sys.executable, '-c', code], 3)
    except ValueError:
        pass
    else:
        raise AssertionError('A quick completed child exceeding the aggregate cap must fail')
    finally:
        runner.progress.close()
    result = campaign.stream.read(output / 'fast-cap-execution.json')
    assert result['passed'] is False and result['error'] == 'aggregate_scratch_cap_after_exit'
    assert (output / 'payload.bin').stat().st_size == 2 * 1024**2
with tempfile.TemporaryDirectory(prefix='stream-monitor-fault-') as temporary:
    output = Path(temporary)
    args = SimpleNamespace(total_seconds=65, controller_started_monotonic=time.monotonic(),
                           scratch_root=output, disk_limit_bytes=1024**2, progress_seconds=1)
    marker = output / 'monitor-orphan.txt'
    child = 'import time,pathlib;time.sleep(2);pathlib.Path(' + repr(str(marker)) + ').write_text("orphan");time.sleep(10)'
    wrapper = 'import subprocess,sys,time;subprocess.Popen([sys.executable,"-c",' + repr(child) + '],start_new_session=True);time.sleep(10)'
    original = campaign.tree_bytes
    calls = [0]
    def broken_monitor(path, allowed=None):
        calls[0] += 1
        if calls[0] == 3:
            raise OSError('deliberate monitor fault')
        return original(path, allowed)
    campaign.tree_bytes = broken_monitor
    runner = campaign.AllocationRunner(args, output)
    try:
        runner.run('monitor-fault', [sys.executable, '-c', wrapper], 4)
    except ValueError:
        pass
    else:
        raise AssertionError('Monitor failure must fail and clean up descendants')
    finally:
        campaign.tree_bytes = original
        runner.progress.close()
    result = campaign.stream.read(output / 'monitor-fault-execution.json')
    assert result['error'] == 'controller_monitor_exception' and result['process_cleanup']['passed']
    assert not result['process_cleanup']['remaining_running']
    time.sleep(1.2)
    assert not marker.exists()
print('PASS: byte model, chi0, merge bounds, backend argv, deadline, nested sessions, fast-child cap, monitor-fault cleanup')
