#!/usr/bin/env python3
"""Bounded metadata/cleanup fixtures. Never admits a large mesh or runs MPI."""
import argparse
import base64
import copy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('capacity', ROOT / 'experiments/ddconf/mesh_capacity_gate.py')
gate = importlib.util.module_from_spec(SPEC); SPEC.loader.exec_module(gate)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--hardware-sdk', type=Path,
                        help='immutable SDK002 dependency for isolated SDK Linux cleanup fixtures')
    args = parser.parse_args()
    checks = []
    cleanup_dependency = None
    def check(name, condition):
        if not condition: raise AssertionError(name)
        checks.append({'name': name, 'passed': True})
    def rejects(name, function, contains=None):
        try: function()
        except (ValueError, OSError, KeyError, TypeError) as error:
            check(name, contains is None or contains in str(error))
        else: raise AssertionError(name + ' unexpectedly accepted')
    def mutate(value, function):
        result = copy.deepcopy(value); function(result); return result
    with tempfile.TemporaryDirectory(prefix='ddconf-capacity-') as directory:
        tmp = Path(directory).resolve()
        request = gate.template(128, tmp)['request_template']
        request.update(campaign='capacity-fixture-p128', cache=str(tmp / 'cache.h5'),
                       submission_dir=str(tmp / 'runs/submission-001'), python=sys.executable)
        gate.validate_request(request)
        check('typed P128 request only, not preparation', True)
        p256 = gate.template(256, tmp)['request_template']
        p256.update(campaign='capacity-fixture-p256', cache=str(tmp / 'cache.h5'),
                    submission_dir=str(tmp / 'runs/submission-002'), python=sys.executable)
        gate.validate_request(p256)
        check('P256 exact two nodes and finite 270/90 hardware budget', p256['nodes'] == 2 and
              p256['deadlines']['hardware_wrapper'] == 270 and p256['deadlines']['hardware_postprocess'] == 90)
        template = gate.template(128, tmp)
        check('template carries no readiness/admission success', template['executable'] is False and
              template['ready_to_review'] is False and template['actual_admission_available'] is False)
        for name, change in [
            ('reject template as request', lambda d: d.update(campaign='UNREVIEWED')),
            ('reject guessed 256 single node', lambda d: d.update(ranks=256, nodes=1)),
            ('reject boolean P', lambda d: d.update(ranks=True)),
            ('reject linear phase', lambda d: d.update(phase='linear')),
            ('reject hand in RAS mesh scope', lambda d: d.update(method='hand')),
            ('reject changed numerical source', lambda d: d['cohort'].update(numerical_source_sha256='0' * 64)),
            ('reject changed native timeout', lambda d: d['deadlines'].update(native=5401)),
            ('reject boolean core', lambda d: d['resources'].update(cores_per_rank=True)),
            ('reject smaller memory request', lambda d: d['resources'].update(memory_mib_per_rank=1024)),
            ('reject unreviewed native policy', lambda d: d['hardware_observation'].update(isolation_policy='native_exclusive_allocation_v1')),
            ('reject non-observation hardware mode', lambda d: d['hardware_observation'].update(observation_only=False)),
            ('reject native model expression', lambda d: d.update(node_list='model=72F5')),
        ]: rejects(name, lambda change=change: gate.validate_request(mutate(request, change)))
        for payload, name in [('{' + '"a":1,"a":2}', 'duplicate JSON'), ('{"x":NaN}', 'NaN JSON'),
                              ('{"x":1e999}', 'overflow JSON')]:
            path = tmp / (name.replace(' ', '-') + '.json'); path.write_text(payload)
            rejects(name, lambda: gate.read(path))
        large = tmp / 'large.bin'; large.write_bytes(b'x' * 64)
        rejects('small proof cap', lambda: gate.fp(large, 32))
        proof = gate.fp(large); large.write_bytes(b'y' * 64)
        rejects('same-size fingerprint drift', lambda: gate.pinned(proof))
        reused = tmp / 'reused'; reused.mkdir()
        rejects('fresh output cannot overwrite', lambda: gate.fresh(reused))
        rejects('output cannot escape APP runs', lambda: gate.fresh(tmp / 'outside', tmp / 'runs'))
        source, destination = tmp / 'allocation-source.txt', tmp / 'allocation.txt'
        source.write_text('cn1 128 128\n')
        snapshot = gate.snapshot_file(source, destination, 1024)
        check('allocation snapshot preserves exact bytes', gate.same(snapshot['observed_source'], snapshot['snapshot']))
        rejects('snapshot cannot overwrite', lambda: gate.snapshot_file(source, destination, 1024))
        check('typed allocation exact P128 layout', gate.allocation_shape('cn1 128 128\n', 128, 1) == {'cn1': 128})
        rejects('allocation core and replica columns disagree', lambda: gate.allocation_shape('cn1 256 128\n', 128, 1))
        rejects('allocation guessed two half nodes rejected', lambda: gate.allocation_shape('cn1 64 64\ncn2 64 64\n', 128, 1))

        # Missing admission must reject before public/cache materialization or any process.
        (tmp / 'runs').mkdir()
        request['files']['admission'] = {'path': str(tmp / 'never-created-admission.json'), 'bytes': 3, 'sha256': '0' * 64}
        request_path = tmp / 'request.json'; gate.save(request_path, request)
        result = gate.prepare(argparse.Namespace(request=request_path, output=tmp / 'runs/prepare-failed'))
        check('missing admission gives preserved fresh failure before big hashes/commands',
              result['passed'] is False and result['commands'] == [] and
              (tmp / 'runs/prepare-failed/preparation-failed.json').is_file() and
              not (tmp / 'runs/prepare-failed/manifest.json').exists())

        admission = gate.read(ROOT / 'verify/fixtures/capacity-small-cache-union-admission.json')
        check('real small schema2 metadata recognizes P128/P256, not large qualification',
              gate.admission_metadata(admission, 128)['fine_cells'] == 8477 and
              gate.admission_metadata(admission, 256)['readers'] == [128, 256])
        rejects('unproven P512 admission', lambda: gate.admission_metadata(admission, 512))
        rejects('missing exact reader proof', lambda: gate.admission_metadata(
            mutate(admission, lambda d: d['verification'].update(reader_streams=[])), 128))
        rejects('reader list expected mismatch', lambda: gate.admission_metadata(
            mutate(admission, lambda d: d['verification'].update(expected_reader_ranks=[128])), 128))
        rejects('incomplete geometry admission', lambda: gate.admission_metadata(
            mutate(admission, lambda d: d['checks'].update(geometry_passed=False)), 128))

        # Synthetic metadata is used only to falsify acceptance branches.
        config = dict(gate.HARDWARE_MODE, ranks=128, nodes=1, expected_cpu_class=None, scheduler_job_id='123')
        config.pop('performance_qualified')
        launch = {'passed': True, 'actual_ranks': 128, 'process_manager': 'drun-pmix', 'hosts': ['cn1'],
                  'scheduler': {'job_id': '123'}, 'rank_records': [], 'runtime_rank_records': []}
        result = {'schema_version': 2, 'kind': 'ns_exo_external_cpu_library_probe',
                  'witness_protocol': 'host-exclusive-election-v1', 'passed': True, 'hardware_observed': True,
                  'runtime_libraries_match': True, 'source_inputs_unchanged': True,
                  'execution': {'passed': True, 'owned_cleanup': {'passed': True}},
                  'hardware_qualification_passed': False, 'cpu_class_status': 'homogeneous',
                  'homogeneous_hardware': True, 'observed_cpu_classes': {'synthetic': {}},
                  'kernel_cpuset': {'status': 'unknown_unreadable', 'ranks': {
                      str(rank): {'status': 'unknown_unreadable', 'contradictions': []} for rank in range(128)}},
                  'isolation_evidence': {'passed': False}}
        check('unreadable kernel remains unknown with performance false', gate.observation(config, result, launch, 128, 1)[
            'kernel_cpuset_status'] == 'unknown_unreadable')
        mixed = mutate(result, lambda d: d.update(cpu_class_status='mixed', homogeneous_hardware=False))
        check('mixed class is capacity observation only', gate.observation(config, mixed, launch, 128, 1)['performance_qualified'] is False)
        rejects('known kernel contradiction never allowed', lambda: gate.observation(config, mutate(result,
            lambda d: d['kernel_cpuset']['ranks']['3'].update(status='contradiction')), launch, 128, 1))
        rejects('missing kernel rank never complete', lambda: gate.observation(config, mutate(result,
            lambda d: d['kernel_cpuset']['ranks'].pop('3')), launch, 128, 1))
        rejects('library mismatch never waived by observation mode', lambda: gate.observation(config,
            mutate(result, lambda d: d.update(runtime_libraries_match=False)), launch, 128, 1))
        for rank in range(128):
            launch['rank_records'].append({'rank': rank, 'host': 'cn1', 'cpus': [rank],
                'topology': [{'cpu': rank, 'socket': 0, 'core': rank}],
                'transport_environment': {'values': {'UCX_TLS': 'tcp,sm,self'}}})
            launch['runtime_rank_records'].append({'rank': rank, 'host': 'cn1', 'samples': [{
                'cpus': [rank], 'topology': [{'cpu': rank, 'socket': 0, 'core': rank}]}]})
        check('same-job same-host full CPU coverage is capacity-only',
              gate.hardware_main_link(result, config, launch, launch, 128, 1)['performance_qualified'] is False)
        for name, change in [
            ('reject another main allocation', lambda d: d['scheduler'].update(job_id='124')),
            ('reject main unobserved CPU', lambda d: d['rank_records'][3].update(cpus=[999])),
            ('reject missing main runtime rank', lambda d: d['runtime_rank_records'].pop()),
            ('reject moved runtime sample', lambda d: d['runtime_rank_records'][3]['samples'][0].update(cpus=[999])),
            ('reject main TCP drift', lambda d: d['rank_records'][3]['transport_environment']['values'].update(UCX_TLS='sm,self')),
            ('reject physical core mismatch', lambda d: d['rank_records'][3]['topology'][0].update(core=999)),
        ]: rejects(name, lambda change=change: gate.hardware_main_link(result, config, launch, mutate(launch, change), 128, 1))

        reader = {'passed': True, 'phase': 'reader', 'format': 'hdf5', 'ranks': 128,
                  'input': admission['cache'], 'input_after': admission['cache']}
        gate.selected_reader(reader, launch, admission, 128, 1)
        check('exact-layout reader metadata recognized separately from main', True)
        rejects('reader has changed cache bytes', lambda: gate.selected_reader(
            mutate(reader, lambda d: d.update(input_after={'bytes': 1, 'sha256': '0' * 64})), launch, admission, 128, 1))
        rejects('reader wrong actual node layout', lambda: gate.selected_reader(reader,
            mutate(launch, lambda d: d.update(hosts=['cn1', 'cn2'])), admission, 128, 1))
        rejects('reader cannot use SM-only transport', lambda: gate.selected_reader(reader,
            mutate(launch, lambda d: d['rank_records'][0]['transport_environment']['values'].update(UCX_TLS='sm,self')),
            admission, 128, 1))

        identity = {key: gate.COHORT[key] for key in ('source_commit', 'numerical_source_sha256', 'binary_sha256', 'build_receipt_sha256')}
        identity['libraries'] = {'actual_libpetsc': {'sha256': gate.COHORT['actual_libpetsc_sha256']}}
        audit = {'passed': True, 'runs': [{'passed': True, 'phase': 'mesh', 'method': 'ras',
            'provenance': {'identity': identity}, 'levels': {'construction_completed': True,
            'linear_applicable': False, 'linear_passed': None, 'three_step_transient_passed': None}}]}
        meta = {'phase': 'mesh', 'method': 'ras', 'role': 'formal', 'experiment_id': 'E5'}
        public_result = {'passed': True, 'records': {'mesh': [{'fine_cells': 100, 'fine_dofs': 70}],
            'ready': [{'setup_s': .25}], 'memory': [{'stage': 'complete', 'available': '1',
            'min_rank_hwm_bytes': 100, 'max_rank_hwm_bytes': 120, 'sum_rank_hwm_bytes': 400}]}}
        metrics = gate.capacity_metrics(meta, public_result, audit, 100)
        check('capacity reports only actual fixture cells/DOF/HWM and no solve success',
              metrics['fine_cells'] == 100 and metrics['free_dofs'] == 70 and metrics['linear_success'] is None and
              metrics['transient_success'] is None and metrics['large_pde_success'] is None)
        rejects('missing complete HWM rejected', lambda: gate.capacity_metrics(meta,
            mutate(public_result, lambda d: d['records'].update(memory=[])), audit, 100))
        rejects('wrong actual cell count rejected', lambda: gate.capacity_metrics(meta, public_result, audit, 101))
        rejects('frozen system cannot masquerade as capacity mesh', lambda: gate.capacity_metrics(meta,
            mutate(public_result, lambda d: d['records'].update(system=[{}])), audit, 100))
        rejects('failed independent mesh audit rejected', lambda: gate.capacity_metrics(meta, public_result,
            mutate(audit, lambda d: d.update(passed=False)), 100))
        rejects('mesh result cannot claim TS level', lambda: gate.capacity_metrics(meta, public_result,
            mutate(audit, lambda d: d['runs'][0]['levels'].update(three_step_transient_passed=True)), 100))

        hardware_command = gate.hardware_command(request, tmp / 'hardware')
        check('SDK2 kernel command never asks compute djob/native inputs', '--native-submission' not in hardware_command and
              '--observation-only' in hardware_command and 'kernel_effective_cpuset_v1' in hardware_command and
              'native_exclusive_allocation_v1' not in hardware_command)
        public = gate.command_for(tmp, tmp / 'manifest.json', request, 'run')
        check('public command is one formal E5 RAS mesh, original profile and finite child',
              public[public.index('--phase') + 1] == 'mesh' and public[public.index('--method') + 1] == 'ras' and
              public[public.index('--role') + 1] == 'formal' and public[-2:] == ['--timeout', '3600'] and
              '--frozen-export' not in public)
        profile = gate.profiled([sys.executable, 'example.py'], {'path': '/fixture/profile.sh', 'sha256': gate.PROFILE_SHA})
        check('bootstrap sources fixed profile before Python and fixes threads/TCP',
              profile[2].index('source "$1"') < profile[2].index('exec "$@"') and 'UCX_TLS=tcp,sm,self' in profile[2] and
              'BENCH_PYTHON' in profile[2] and 'dawn-env.sh' not in profile[2])
        check('profile wrapper removes both hidden PETSc option sources after environment setup',
              profile[2].index('source "$1"') < profile[2].index('unset PETSC_OPTIONS PETSC_OPTIONS_YAML') <
              profile[2].index('exec "$@"'))
        prep_fp = {'path': str(tmp / 'runs/prep/preparation.json'), 'bytes': 20, 'sha256': '1' * 64}
        controller_fp = gate.fp(ROOT / 'experiments/ddconf/mesh_capacity_gate.py')
        native_command = gate.native_bootstrap(request, prep_fp, controller_fp)
        check('native bootstrap removes hidden PETSc options after fixed profile source',
              native_command[2].index('source "$1"') < native_command[2].index('unset PETSC_OPTIONS PETSC_OPTIONS_YAML') <
              native_command[2].index('exec "$3"'))
        submitted = {'status': 'submitted', 'job_id': '123', 'requested_ranks': 128, 'requested_nodes': 1,
                     'reserved_cores_per_rank': 1, 'resource_kind': 'core', 'ranks_per_node': 128,
                     'memory_mb_per_rank': 3072, 'exclusive': True, 'timeout_seconds': 5400,
                     'requested_command': native_command, 'submission_command': ['dsub', '-N', '128', '-R', 'core=1,mem=3072MB', '--exclusive', 'job']}
        gate.own_submission(submitted, request, prep_fp, controller_fp, '123')
        check('own submitted resource and exact bootstrap metadata recognized', True)
        rejects('submission from another job rejected', lambda: gate.own_submission(submitted, request, prep_fp, controller_fp, '124'))
        rejects('native changed public-bootstrap command rejected', lambda: gate.own_submission(
            mutate(submitted, lambda d: d['requested_command'].append('--unsafe')), request, prep_fp, controller_fp, '123'))
        rejects('typed core metadata cannot hide different literal native request', lambda: gate.own_submission(
            mutate(submitted, lambda d: d['submission_command'].__setitem__(4, 'cpu=1,mem=3072MB')), request, prep_fp, controller_fp, '123'))

        # Real closed native serialization, not a main-capacity qualification.
        actual_path = ROOT / 'verify/fixtures/capacity-native-terminal-006.json.b64'
        encoded = actual_path.read_bytes()
        assert encoded.endswith(b'\n') and b'\n' not in encoded[:-1]
        actual_bytes = base64.b64decode(encoded[:-1], validate=True)
        check('actual006 terminal fixture retains exact 4198 byte f68b source', hashlib.sha256(actual_bytes).hexdigest() ==
              'f68bcd2cc7dea255e5f67b2529da56505faa73b2af3343b3c00fcbbdbfcb4c6f' and len(actual_bytes) == 4198)
        actual = gate.native_row(json.loads(actual_bytes)); group = actual['resGroups'][0]
        check('closed actual006 is SUCCEEDED P4 only, with absent affResource', str(actual['jobId']) == '2186385' and
              actual['state'] == 'SUCCEEDED' and actual['exitCode'] == actual['jobExitCode'] == 0 and
              group['replica'] == 4 and 'affResource' not in group['resReq'])
        declared = {'resource_kind': 'core', 'reserved_cores_per_rank': 1, 'memory_mb_per_rank': 1024,
                    'submission_command': ['dsub', '-R', 'core=1,mem=1024MB']}
        check('absent redundant terminal key uses explicit literal and actual core evidence',
              gate.terminal_core_request(actual, group, declared) == 'submitted_literal_plus_terminal_affinity_actual_core1_v1')
        explicit = mutate(group, lambda d: d['resReq'].update(affResource={'core': 1}))
        check('explicit terminal core1 key retains its own evidence source',
              gate.terminal_core_request(actual, explicit, declared) == 'terminal_resReq_affResource_core_v1')
        for label, value in [('core2', {'core': 2}), ('empty', {}), ('bool', True), ('null', None),
                             ('corebool', {'core': True}), ('corestr', {'core': '1'}),
                             ('other-known-affinity', {'core': 1, 'numa': 1})]:
            rejects('known terminal affResource contradiction ' + label, lambda value=value:
                    gate.terminal_core_request(actual, mutate(group, lambda d: d['resReq'].update(affResource=value)), declared))
        for label, value in [('false', False), ('null', None), ('integer1', 1)]:
            rejects('terminal affinity flag is not true ' + label, lambda value=value:
                    gate.terminal_core_request(mutate(actual, lambda d: d.update(hasResourceAffinityReq=value)), group, declared))
        for label, value in [('two', 2), ('bool', True), ('string1', '1')]:
            rejects('terminal actual cpu contradiction ' + label, lambda value=value:
                    gate.terminal_core_request(actual, mutate(group, lambda d: d['resAlloc'].update(cpu=value)), declared))
        rejects('terminal literal affinity contradiction', lambda: gate.terminal_core_request(actual,
                mutate(group, lambda d: d.update(affinityRequest=['core[count=2]'])), declared))
        rejects('terminal submitted literal contradiction', lambda: gate.terminal_core_request(actual, group,
                mutate(declared, lambda d: d.update(submission_command=['dsub', '-R', 'core=2,mem=1024MB']))))
        rejects('terminal submitted boolean core rejected', lambda: gate.terminal_core_request(actual, group,
                mutate(declared, lambda d: d.update(reserved_cores_per_rank=True))))
        rejects('terminal allocated memory differs', lambda: gate.terminal_core_request(actual,
                mutate(group, lambda d: d['resAlloc'].update(mem=2048)), declared))

        linux_cleanup = os.name == 'posix' and Path('/proc/self/stat').is_file()
        if linux_cleanup:
            selected_sdk = args.hardware_sdk
            if selected_sdk is None and not (ROOT / 'experiments/ddconf/runtime_probe_processes.py').is_file():
                selected_sdk = Path(gate.HARDWARE)
            if selected_sdk:
                OwnedProcesses, dependency_records = gate.load_hardware(selected_sdk)
                cleanup_dependency = {'mode': 'pinned_external_SDK002', 'source_fingerprints': dependency_records}
            else:
                sys.path.insert(0, str(ROOT / 'experiments/ddconf'))
                from runtime_probe_processes import OwnedProcesses
                cleanup_dependency = {'mode': 'repository_helper', 'source_fingerprint': gate.fp(
                    ROOT / 'experiments/ddconf/runtime_probe_processes.py')}
            hidden = tmp / 'hidden-options.sh'
            hidden.write_text('export PETSC_OPTIONS=unreviewed\nexport PETSC_OPTIONS_YAML=unreviewed\n')
            desc = gate.fp(hidden)
            command = gate.profiled([sys.executable, '-c',
                'import os,time;assert "PETSC_OPTIONS" not in os.environ;assert "PETSC_OPTIONS_YAML" not in os.environ;time.sleep(.2)'], desc)
            clean = gate.invoke(OwnedProcesses, command, tmp, tmp / 'hidden-options.log', 3)
            check('actual shell hidden option cleanup before Python succeeds', clean['passed'] is True)
            for name, body in [('profiled', profile[2]), ('native_bootstrap', native_command[2])]:
                syntax = subprocess.run(['bash', '-n'], input=body, text=True, capture_output=True, timeout=3)
                check('actual bash syntax ' + name, syntax.returncode == 0)
            good = gate.invoke(OwnedProcesses, [sys.executable, '-c', 'import time;print("fixture");time.sleep(.2)'],
                               tmp, tmp / 'good.log', 2)
            check('actual Linux owned non-MPI child completes and cleans', good['passed'] is True)
            marker = tmp / 'orphan-marker'
            child = 'import time,pathlib;time.sleep(2);pathlib.Path(' + repr(str(marker)) + ').write_text("bad")'
            parent = ('import subprocess,sys,time;subprocess.Popen([sys.executable,"-c",' + repr(child) +
                      '],start_new_session=True);time.sleep(10)')
            bad = gate.invoke(OwnedProcesses, [sys.executable, '-c', parent], tmp, tmp / 'timeout.log', .5)
            time.sleep(2)
            check('actual timeout cleans nested-session local descendants and preserves failure',
                  bad['passed'] is False and bad['owned_cleanup']['passed'] is True and
                  bad['owned_cleanup']['remaining_running'] == [] and not marker.exists() and (tmp / 'timeout.log').exists())
    report = {'schema_version': 1, 'kind': 'ns_exo_mesh_capacity_controller_fixture', 'passed': True,
              'checks': checks, 'checks_count': len(checks), 'linux_cleanup_executed': linux_cleanup,
              'cleanup_dependency': cleanup_dependency,
              'actual_admission_preparation': False, 'new_MPI': 0, 'new_scheduler_submission': 0,
              'new_large_input_reads': 0, 'large_pde_success': None,
              'source': gate.fp(ROOT / 'experiments/ddconf/mesh_capacity_gate.py')}
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True); gate.save(args.output, report)
    print(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
