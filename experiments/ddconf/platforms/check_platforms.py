#!/usr/bin/env python3
"""Allocation and binding acceptance checks; no scheduler jobs are submitted."""
import os
import contextlib
import io
import json
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch
import launch
import submit
import resource_probe
import transport_env


def record(rank, host, core, cpus=None):
    return {'rank': rank, 'host': host,
            'topology': [{'cpu': cpu, 'socket': 0, 'core': core}
                         for cpu in (cpus if cpus is not None else [core])]}


class PlatformChecks(unittest.TestCase):
    def test_transport_snapshot_records_unset_without_exposing_other_environment(self):
        data = transport_env.snapshot({'UCX_TLS': 'sm,self', 'UCX_EXTRA_TEST': 'observed',
                                       'AUTH_TOKEN': 'must-not-be-recorded'})
        self.assertEqual(data['schema_version'], 1)
        self.assertEqual(data['stage'], 'after_launcher_before_exec')
        self.assertEqual(data['values']['UCX_TLS'], 'sm,self')
        self.assertIsNone(data['values']['UCX_NET_DEVICES'])
        self.assertEqual(data['values']['UCX_EXTRA_TEST'], 'observed')
        self.assertNotIn('AUTH_TOKEN', data['values'])
        self.assertEqual(data['recorded_keys'], sorted(data['values']))

    def test_transport_delivery_requires_actual_rank_snapshot(self):
        request = transport_env.snapshot({'UCX_TLS': 'sm,self'}, stage='controller_forward_request')
        good = {'rank': 0, 'transport_environment': transport_env.snapshot({'UCX_TLS': 'sm,self'})}
        bad = {'rank': 1, 'transport_environment': transport_env.snapshot({'UCX_TLS': 'all'})}
        self.assertTrue(transport_env.validate([good], request)['passed'])
        self.assertFalse(transport_env.validate([good, bad], request)['passed'])
        self.assertFalse(transport_env.validate([{'rank': 0}], request)['passed'])
        self.assertEqual(transport_env.forwarded_keys({'UCX_TLS': 'sm,self', 'OMPI_MCA_pml':'ucx',
                                                      'UNRELATED': 'ignored'}), ['OMPI_MCA_pml','UCX_TLS'])

    def test_shared_memory_only_profile_cannot_reach_multiple_szcs_hosts(self):
        self.assertTrue(transport_env.validate_scope('szcs',['cn1'],{'UCX_TLS':'sm,self'})['shared_memory_only'])
        with self.assertRaisesRegex(ValueError,'exactly one allocated host'):
            transport_env.validate_scope('szcs',['cn1','cn2'],{'UCX_TLS':'sm,self'})
        self.assertFalse(transport_env.validate_scope('szcs',['cn1','cn2'],{})['shared_memory_only'])

    def test_szcs_cannot_launch_on_login_node(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(ValueError, 'compute allocation'):
                launch.allocation('szcs', 4)

    def test_allocated_slots_are_a_hard_ceiling(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'allocation'
            path.write_text('cn1 2 2\ncn2 2 2\n')
            with patch.dict(os.environ, {'CCS_JOB_ID': '1', 'CCS_ALLOC_FILE': str(path)}, clear=True), \
                    patch.object(launch.os, 'sched_getaffinity', return_value={0, 1}, create=True):
                data = launch.allocation('szcs', 4)
                self.assertEqual(data['slots_per_host'], {'cn1': 2, 'cn2': 2})
                with self.assertRaisesRegex(ValueError, 'exceed'):
                    launch.allocation('szcs', 5)

    def test_duplicate_physical_core_is_rejected_even_with_distinct_cpu_ids(self):
        result = launch.validate([record(0, 'cn1', 7, [7]), record(1, 'cn1', 7, [47])],
                                 2, {'allocated_hosts': ['cn1']}, [])
        self.assertFalse(result['passed'])
        self.assertFalse(result['physical_cores_unique'])

    def test_rank_holes_and_unallocated_hosts_are_rejected(self):
        result = launch.validate([record(0, 'cn1', 1), record(2, 'outsider', 2)],
                                 2, {'allocated_hosts': ['cn1']}, [])
        self.assertFalse(result['passed'])
        self.assertEqual(len(result['errors']), 2)

    def test_two_hosts_can_reuse_local_cpu_numbers(self):
        result = launch.validate([record(0, 'cn1', 1), record(1, 'cn2', 1)],
                                 2, {'allocated_hosts': ['cn1', 'cn2']}, [])
        self.assertTrue(result['passed'])

    def test_runtime_unbinding_is_not_hidden_by_initial_binding(self):
        runtime = [{'rank': 0, 'samples': [{'topology': [
            {'cpu': 0, 'socket': 0, 'core': 0}, {'cpu': 1, 'socket': 0, 'core': 1}]}]}]
        result = launch.validate([record(0, 'cn1', 0)], 1, {'allocated_hosts': ['cn1']}, runtime)
        self.assertFalse(result['passed'])

    def test_submission_parser_preserves_argument_boundaries(self):
        args = submit.parser().parse_args(['--platform', 'szcs', '--ranks', '4', '--nodes', '2',
                                           '--project', '.', '--submission-dir', '/new', '--',
                                           'python3', 'run.py', '--label', 'a b', '$literal'])
        self.assertEqual(args.command, ['--', 'python3', 'run.py', '--label', 'a b', '$literal'])

    def test_dawn_defaults_to_normal_and_dry_run_does_not_create_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'new-submission'
            argv = ['submit.py', '--platform', 'dawn', '--ranks', '4', '--nodes', '2',
                    '--project', folder, '--submission-dir', str(output), '--dry-run', '--', '/bin/true']
            stream = io.StringIO()
            with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(stream):
                self.assertEqual(submit.main(), 0)
            receipt = json.loads(stream.getvalue())
            self.assertEqual(receipt['queue'], 'normal')
            self.assertEqual(receipt['max_requested_memory_mb_per_node'], 2048)
            self.assertEqual(receipt['bootstrap_python'], str(Path(sys.executable).resolve()))
            self.assertIn(receipt['bootstrap_python'], receipt['script'])
            self.assertFalse(output.exists())

    def test_szcs_node_list_is_one_literal_scheduler_argument_and_default_is_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'new-submission'
            base = ['submit.py', '--platform', 'szcs', '--ranks', '128', '--nodes', '1',
                    '--memory-mb-per-rank', '3072', '--project', folder,
                    '--submission-dir', str(output), '--dry-run']
            def preview(extra):
                stream = io.StringIO()
                argv = base + extra + ['--', '/bin/true']
                with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(stream), \
                        patch.object(submit.subprocess, 'run', side_effect=AssertionError('dry-run must not call a scheduler')):
                    self.assertEqual(submit.main(), 0)
                return json.loads(stream.getvalue())
            default = preview([])
            self.assertIsNone(default['node_list'])
            self.assertNotIn('-nl', default['submission_command'])
            for value in ['!cn12062', 'cn12078', 'host[10-20]+2 !host15']:
                constrained = preview(['--node-list', value])
                self.assertEqual(constrained['node_list'], value)
                argv = constrained['submission_command']
                index = argv.index('-nl')
                self.assertEqual(argv[index + 1], value)
                self.assertEqual(argv[:index] + argv[index + 2:], default['submission_command'])
                self.assertEqual(constrained['script'], default['script'])
                self.assertEqual(constrained['max_requested_memory_mb_per_node'], 393216)
            self.assertFalse(output.exists())

    def test_node_list_rejects_dawn_empty_and_control_characters_before_submission(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'new-submission'
            for platform, value, diagnostic in [('dawn', 'cn12078', 'unsupported'),
                                                 ('szcs', '  ', 'nonempty'),
                                                 ('szcs', 'cn12078\nother', 'control characters')]:
                argv = ['submit.py', '--platform', platform, '--ranks', '2', '--nodes', '1',
                        '--project', folder, '--submission-dir', str(output), '--node-list', value,
                        '--dry-run', '--', '/bin/true']
                with patch.object(sys, 'argv', argv), self.assertRaisesRegex(SystemExit, diagnostic):
                    submit.main()
            self.assertFalse(output.exists())

    def test_dawn_qos_is_forwarded_and_szcs_does_not_accept_slurm_qos(self):
        with tempfile.TemporaryDirectory() as folder:
            argv = ['submit.py', '--platform', 'dawn', '--ranks', '2', '--nodes', '1',
                    '--qos', 'test-qos', '--project', folder, '--submission-dir', str(Path(folder)/'new'),
                    '--dry-run', '--', '/bin/true']
            stream = io.StringIO()
            with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(stream):
                self.assertEqual(submit.main(), 0)
            self.assertIn('--qos=test-qos', json.loads(stream.getvalue())['submission_command'])
            argv[2] = 'szcs'
            with patch.object(sys, 'argv', argv), self.assertRaisesRegex(SystemExit, 'Slurm/Dawn'):
                submit.main()

    def test_bare_python_payload_is_pinned_without_changing_argument_boundaries(self):
        with tempfile.TemporaryDirectory() as folder:
            argv = ['submit.py', '--platform', 'dawn', '--ranks', '2', '--nodes', '1',
                    '--project', folder, '--submission-dir', str(Path(folder)/'new'),
                    '--dry-run', '--', 'python3', 'run.py', '--label', 'a b', '$literal']
            stream = io.StringIO()
            with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(stream):
                submit.main()
            receipt = json.loads(stream.getvalue())
            self.assertEqual(receipt['requested_command'][0], 'python3')
            self.assertEqual(receipt['command'][0], receipt['bootstrap_python'])
            self.assertEqual(receipt['command'][1:], ['run.py', '--label', 'a b', '$literal'])

    def test_memory_request_that_exceeds_a_node_is_rejected_before_submission(self):
        with tempfile.TemporaryDirectory() as folder:
            argv = ['submit.py', '--platform', 'szcs', '--ranks', '512', '--nodes', '1',
                    '--memory-mb-per-rank', '1024', '--project', folder,
                    '--submission-dir', str(Path(folder) / 'new'), '--dry-run', '--', '/bin/true']
            with patch.object(sys, 'argv', argv), self.assertRaisesRegex(SystemExit, 'per-node requested memory'):
                submit.main()
            self.assertFalse((Path(folder) / 'new').exists())

    def test_szcs_512_ranks_fit_two_nodes_with_256_ranks_each(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / 'new'
            argv = ['submit.py', '--platform', 'szcs', '--ranks', '512', '--nodes', '2',
                    '--ranks-per-node', '256', '--memory-mb-per-rank', '1024', '--project', folder,
                    '--submission-dir', str(output), '--dry-run', '--', '/bin/true']
            stream = io.StringIO()
            with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(stream):
                self.assertEqual(submit.main(), 0)
            receipt = json.loads(stream.getvalue())
            self.assertEqual(receipt['max_requested_memory_mb_per_node'], 262144)
            self.assertEqual(receipt['configured_node_memory_ceiling_mb'], 450000)
            self.assertEqual(receipt['configured_physical_cores_per_node'], 592)
            self.assertFalse(output.exists())

    def test_szcs_os_reserved_cores_cannot_be_requested(self):
        with tempfile.TemporaryDirectory() as folder:
            argv = ['submit.py', '--platform', 'szcs', '--ranks', '600', '--nodes', '1',
                    '--memory-mb-per-rank', '1', '--project', folder,
                    '--submission-dir', str(Path(folder)/'new'), '--dry-run', '--', '/bin/true']
            with patch.object(sys, 'argv', argv), self.assertRaisesRegex(SystemExit, 'schedulable-core ceiling'):
                submit.main()

    def test_single_replica_preparation_reserves_all_cores_and_memory(self):
        with tempfile.TemporaryDirectory() as folder:
            argv = ['submit.py', '--platform', 'szcs', '--ranks', '1', '--nodes', '1',
                    '--cores-per-rank', '16', '--memory-mb-per-rank', '262144',
                    '--project', folder, '--submission-dir', str(Path(folder)/'new'),
                    '--dry-run', '--', '/bin/true']
            stream = io.StringIO()
            with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(stream):
                self.assertEqual(submit.main(), 0)
            receipt = json.loads(stream.getvalue())
            command = receipt['submission_command']
            self.assertEqual(command[command.index('-N') + 1], '1')
            self.assertEqual(command[command.index('-R') + 1], 'core=16,mem=262144MB')
            self.assertEqual(receipt['max_requested_cores_per_node'], 16)
            self.assertEqual(receipt['max_requested_memory_mb_per_node'], 262144)
            self.assertEqual(receipt['requested_ranks'], 1)

    def test_multi_core_replicas_cannot_exceed_schedulable_core_ceiling(self):
        with tempfile.TemporaryDirectory() as folder:
            argv = ['submit.py', '--platform', 'szcs', '--ranks', '128', '--nodes', '1',
                    '--cores-per-rank', '8', '--memory-mb-per-rank', '1',
                    '--project', folder, '--submission-dir', str(Path(folder)/'new'),
                    '--dry-run', '--', '/bin/true']
            with patch.object(sys, 'argv', argv), self.assertRaisesRegex(SystemExit, 'schedulable-core ceiling'):
                submit.main()

    def test_szcs_128_rank_3072mb_pilot_remains_safe(self):
        with tempfile.TemporaryDirectory() as folder:
            argv = ['submit.py', '--platform', 'szcs', '--ranks', '128', '--nodes', '1',
                    '--memory-mb-per-rank', '3072', '--project', folder,
                    '--submission-dir', str(Path(folder)/'new'), '--dry-run', '--', '/bin/true']
            stream = io.StringIO()
            with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(stream):
                self.assertEqual(submit.main(), 0)
            self.assertEqual(json.loads(stream.getvalue())['max_requested_memory_mb_per_node'], 393216)

    def test_loaded_petsc_evidence_comes_from_ldd_and_rejects_ambiguity(self):
        with tempfile.TemporaryDirectory() as folder:
            library = Path(folder) / 'libpetsc.so'
            library.write_bytes(b'actual library')
            path = library.as_posix()
            # Use a POSIX fixture independently of this test host's path syntax.
            line = 'libpetsc.so => /actual/libpetsc.so (0x123)\n'
            with patch.object(launch, 'fingerprint', return_value={'exists': True, 'path': path, 'sha256': 'actual'}) as audit:
                evidence = launch.actual_petsc({'exit': 0, 'stdout': line})
                audit.assert_called_once_with('/actual/libpetsc.so')
                self.assertEqual(evidence['source'], 'ldd')
            self.assertFalse(launch.actual_petsc({'exit': 0, 'stdout': line + line})['exists'])
            self.assertFalse(launch.actual_petsc({'exit': 0, 'stdout': 'libpetsc.so => not found'})['exists'])

    def test_resource_memory_fields_preserve_units(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'meminfo'
            path.write_text('MemTotal: 1000 kB\nMemAvailable: 300 kB\nHugePages_Total: 8\n')
            self.assertEqual(resource_probe.meminfo(path), {'MemTotal': 1000, 'MemAvailable': 300})


if __name__ == '__main__':
    unittest.main()
