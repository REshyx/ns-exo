#!/usr/bin/env python3
"""Fixed v4 ELF/NEON loader review and original SDK plan-only checks. No MPI."""
import argparse
import datetime
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

BASE = Path('/home/share/nsls_chenrl/ns-exo-port-20261119')
APP = BASE / 'ddconf-rc-registered-integrated-v4-dev-20261120/ns-exo'
PROFILE = BASE / 'runtime-profiles/szcs-neon-20261120/profile-001/szcs-neon.sh'
OLD_REVIEW = PROFILE.with_name('loader-review.json')
EXPECTED_CPU = BASE / 'campaigns/ddconf-large-stabmetric-v1-20261120/ns-exo/runs/ddconf/controls/cpu-class-d22-001/expected-cpu-class.json'
APP_COMMIT = '9d1c360ad75324da1ac157012a55f5d5de7ab115'
BUILD_SHA = '231a00aa8e4fdf8a637cc7094743f35466427d8d2b740d0d8717b4aef1500797'
BINARY_SHA = '21498cfc3c8f7166749f20d435e4c6c8385ec975671acce761140fef8ccdbf83'
NUMERIC_SHA = '183999c89bb0135435937ab1f4de83db1acdb5a5e6732aa448e5dfe2b683ad70'
PETSC_SHA = '48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502'
PROFILE_SHA = 'a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948'
OLD_REVIEW_SHA = 'd172aac1013d8ef78f77c43dee2442478cfc21adc895c35d1679b79e8db1444d'
CLASS_SHA = '939f58406a2983d78e78ee9114d5be664bbc8ab54629d23fe617dfd1eb2bcad6'
COMMON_SHA = '4a5fd7ef65749b50a92b9ce48ec3c5eeb4f0ed01c7a45809dcf090862c17006d'
OWNER_SHA = '5d12a9ae02b1ab7c3dea5715331e216ee844547f95e39c3b66cde7ab653f7df2'
SDK_PINS = {'sdk-002': ('eabec3821c3153a66a73c977682c477b86b1669b8219011e59beeda5acaffbfd', 1375),
            'sdk-004': ('c0553982ca9e01c162344112ffd639a9e2ad9e8009c679aec1aa9b978db76a22', 3463)}


def require(value, message):
    if not value: raise ValueError(message)


def fp(path, maximum=64*1024**2):
    path = Path(path); before = path.stat(); require(path.is_file() and before.st_size <= maximum, 'Regular bounded file required')
    h, count = hashlib.sha256(), 0
    with path.open('rb') as src:
        remaining = before.st_size + 1
        while remaining:
            block = src.read(min(1024**2, remaining))
            if not block: break
            h.update(block); count += len(block); remaining -= len(block)
    after = path.stat()
    require(count == before.st_size and (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) ==
            (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns), 'File changed during hash')
    return {'path': str(path.absolute()), 'resolved_path': str(path.resolve()), 'bytes': count, 'sha256': h.hexdigest()}


def small(path):
    path = Path(path); before = path.stat(); require(0 < before.st_size < 1024**2, 'Small JSON required')
    with path.open('rb') as src: data = src.read(before.st_size + 1)
    require(len(data) == before.st_size and before.st_mtime_ns == path.stat().st_mtime_ns, 'Metadata changed')
    return json.loads(data)


def save(path, value):
    with Path(path).open('x', encoding='utf-8', newline='\n') as out:
        json.dump(value, out, indent=2, allow_nan=False); out.write('\n')


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path); value = importlib.util.module_from_spec(spec)
    require(name not in sys.modules, 'Module already imported: ' + name)
    sys.modules[name] = value; spec.loader.exec_module(value); return value


def initial_sources():
    paths = {'build': APP / 'build/ddconf-build.json', 'binary': APP / 'ns_fem', 'profile': PROFILE,
             'old_review': OLD_REVIEW, 'expected_cpu_class': EXPECTED_CPU,
             'site_source': BASE / 'jobs/szcs-env.sh', 'app_environment': APP / 'dawn-env.sh',
             'common': APP / 'experiments/ddconf/runtime_probe_common.py',
             'owner': APP / 'experiments/ddconf/runtime_probe_processes.py'}
    pins = dict(build=BUILD_SHA, binary=BINARY_SHA, profile=PROFILE_SHA, old_review=OLD_REVIEW_SHA,
                expected_cpu_class=CLASS_SHA, common=COMMON_SHA, owner=OWNER_SHA,
                site_source='dd817d0b65246291da98bbef8480729ab81063fc73fa0653a6cf9faa0c1d5df4')
    rows = {key: fp(path) for key, path in paths.items()}
    require(all(rows[key]['sha256'] == sha for key, sha in pins.items()), 'Fixed source/profile/build identity differs')
    build = small(paths['build'])
    require(build.get('passed') is True and build['source']['commit'] == APP_COMMIT and build['source'] == build['source_after'] and
            build['source_files']['sha256'] == build['source_files_after']['sha256'] == NUMERIC_SHA and
            build['executable']['sha256'] == BINARY_SHA, 'Actual v4 build tuple differs')
    return rows, build


def library_agreement(current, recorded):
    """Read actual files at both paths; never infer identity from spelling."""
    require(set(current) == set(recorded), 'Actual ldd SONAME set differs from build')
    rows = {}
    for name in sorted(current):
        observed, by_build_path = fp(current[name]), fp(recorded[name])
        require(all(observed[key] == by_build_path[key] for key in ('resolved_path', 'bytes', 'sha256')),
                'Actual library identity differs at build-recorded/current paths: ' + name)
        rows[name] = {'raw_build_path': recorded[name], 'raw_current_path': current[name],
                      'current_file_at_build_recorded_path': by_build_path, 'current_loader_file': observed}
    return rows


def complete_mapping(text, parsed):
    """ldd's absolute interpreter row is a file; the vdso address is not."""
    value = dict(parsed)
    for line in text.splitlines():
        direct = re.fullmatch(r'\s*(/\S+)\s+\(0x[0-9a-fA-F]+\)\s*', line)
        if direct:
            path = direct[1]; name = Path(path).name
            require(name not in value, 'Duplicate absolute ldd file: ' + name)
            value[name] = path
    return value


def capture(output):
    before, build = initial_sources()
    require(os.environ.get('NS_EXO_PLATFORM_ENV') == str(PROFILE) and
            os.environ.get('NS_EXO_KML_PROFILE') == 'szcs-neon-25.2.1-001', 'Actual source profile environment absent')
    common = module('runtime_probe_common', before['common']['path'])
    def command(argv):
        run = subprocess.run(argv, cwd=APP, capture_output=True, text=True, timeout=20)
        require(run.returncode == 0 and len(run.stdout.encode()) < 128*1024 and len(run.stderr.encode()) < 128*1024,
                'Bounded ELF/ldd tool failed: ' + argv[0])
        return {'argv': argv, 'exit_code': run.returncode, 'stdout': run.stdout, 'stderr': run.stderr}
    header = command(['readelf', '-h', str(APP / 'ns_fem')])
    dynamic = command(['readelf', '-d', str(APP / 'ns_fem')])
    program = command(['readelf', '-l', str(APP / 'ns_fem')])
    ldd = command(['ldd', str(APP / 'ns_fem')])
    head = command(['git', 'rev-parse', 'HEAD'])
    dirty = command(['git', 'status', '--porcelain', '--untracked-files=no'])
    require(head['stdout'].strip() == APP_COMMIT and not dirty['stdout'].strip(), 'Actual APP Git source differs')
    require('ELF64' in header['stdout'] and 'AArch64' in header['stdout'], 'Expected actual ARM64 ELF')
    mapping = complete_mapping(ldd['stdout'], common.parse_ldd(ldd['stdout']))
    built_text = build['dependencies']['ldd'].get('stdout', build['dependencies']['ldd'].get('output'))
    built_mapping = complete_mapping(built_text, common.parse_ldd(built_text))
    save(output.with_suffix('.partial.json'), {'scope': 'Raw bounded facts before loader admission; not a passed review',
         'input_fingerprints': before, 'elf_header': header, 'elf_dynamic': dynamic, 'elf_program_headers': program, 'ldd': ldd,
         'mapping': mapping, 'build_recorded_mapping': built_mapping, 'actual_git_head': head, 'actual_git_dirty': dirty})
    agreement = library_agreement(mapping, built_mapping)
    needed = re.findall(r'\(NEEDED\).*?\[([^\]]+)\]', dynamic['stdout'])
    require(needed and set(needed) <= set(mapping), 'ELF NEEDED unresolved in actual ldd')
    paths = {key: value for key, value in mapping.items() if '/kml/gcc/' in value}
    libraries = {key: fp(value) for key, value in paths.items()}
    require(libraries == small(OLD_REVIEW)['seven_libraries'] and len(libraries) == 7, 'Seven original fixed NEON files differ')
    petsc = [name for name in mapping if name.startswith('libpetsc')]
    require(len(petsc) == 1, 'Ambiguous PETSc')
    library = dict(fp(mapping[petsc[0]]), exists=True, source='ldd')
    require(library['sha256'] == PETSC_SHA, 'Actual PETSc differs')
    after, _ = initial_sources(); require(before == after, 'Actual source/build/profile changed')
    value = {'kind': 'ns_exo_actual_v4_loader_source_observation', 'passed': True, 'host': socket.gethostname(),
             'input_fingerprints': before, 'source_after_equal': True, 'elf_header': header, 'elf_dynamic': dynamic, 'elf_program_headers': program,
             'elf_interpreter': re.findall(r'Requesting program interpreter:\s*([^\]]+)', program['stdout']),
             'virtual_nonfile_ldd_lines': [line for line in ldd['stdout'].splitlines() if 'linux-vdso' in line],
             'needed': needed, 'rpath_runpath_lines': [line for line in dynamic['stdout'].splitlines() if '(RPATH)' in line or '(RUNPATH)' in line],
             'ldd': ldd, 'mapping': mapping, 'build_recorded_mapping': built_mapping,
             'runtime_file_identity_agreement': agreement,
             'runtime_identity_scope': 'Current readable files at actual loader and build-recorded paths; not historical build-time SHA observations',
             'actual_git_head': head, 'actual_git_dirty': dirty, 'seven_libraries': libraries, 'libpetsc': library,
             'environment': {key: os.environ.get(key) for key in ('LD_LIBRARY_PATH', 'LIBRARY_PATH', 'NS_EXO_PLATFORM_ENV', 'NS_EXO_KML_PROFILE', 'PETSC_DIR', 'PETSC_ARCH')},
             'scope': 'Actual login ELF loader/file identities only; no MPI/compute hardware qualification'}
    save(output, value); return value


def source_command(output, repeats):
    shell = ('set -euo pipefail\nprintf "%s  %s\\n" "$2" "$1" | sha256sum --check --status -\n'
             'export NS_EXO_PLATFORM_ENV="$1" BENCH_PYTHON=/usr/bin/python3.9 PYTHONDONTWRITEBYTECODE=1\n'
             'unset PETSC_OPTIONS PETSC_OPTIONS_YAML\n'
             'export UCX_TLS=tcp,sm,self OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 BLIS_NUM_THREADS=1\n'
             'for ((i=0;i<$3;i++)); do source "$1"; done\nsource "$4/dawn-env.sh"\n'
             'exec /usr/bin/python3.9 -B "$5" _capture --output "$6"')
    return ['bash', '-c', shell, 'v4-loader-source', str(PROFILE), PROFILE_SHA, str(repeats), str(APP), str(Path(__file__).resolve()), str(output)]


def generate(output):
    output = Path(output).absolute()
    require(not os.path.lexists(output) and not any(p.is_symlink() for p in (output, *output.parents)), 'Fresh real review directory required')
    require(output.parent == BASE / 'runtime-profiles/szcs-neon-v4-20261120', 'Fixed new review namespace required')
    output.mkdir(parents=True); controls = output / 'controls'; controls.mkdir()
    result = {'kind': 'ns_exo_v4_loader_review_generation', 'passed': False, 'new_MPI_launches': 0,
              'new_native_submissions': 0, 'new_scheduler_queries': 0, 'compute_qualified': False, 'steps': []}
    started = time.monotonic()
    try:
        before, build = initial_sources()
        module('runtime_probe_common', before['common']['path'])
        owner = module('v4_loader_review_owner', before['owner']['path']).OwnedProcesses
        cap = module('v4_loader_review_invoke', BASE / 'ddconf-rc-main-gates-sdk-20261120/sdk-002/ns-exo/experiments/ddconf/mesh_capacity_gate.py')
        def run(name, argv, seconds=40, expected_error=None):
            require(time.monotonic()-started < 240, 'Whole loader review deadline')
            step = cap.invoke(owner, argv, APP, controls / (name + '.stdout'), seconds, separate_stderr=True)
            result['steps'].append(step)
            if expected_error is None: require(step['passed'], 'Loader review step failed: ' + name)
            else:
                require(not step['passed'] and step.get('exit_code') not in (None, 0) and step['owned_cleanup']['passed'] and
                        expected_error in Path(step['stderr']['path']).read_text(), 'Expected precise old-review rejection absent')
            return step
        run('bash-n', ['bash', '-n', str(PROFILE)])
        observations = []
        for count in (1, 2):
            path = output / ('loader-source%d.json' % count)
            run('loader-source%d' % count, source_command(path, count)); observations.append(small(path))
        first, second = (observation['runtime_file_identity_agreement'] for observation in observations)
        require(set(first) == set(second) and all(all(first[name]['current_loader_file'][key] == second[name]['current_loader_file'][key]
                for key in ('resolved_path', 'bytes', 'sha256')) for name in first) and
                observations[0]['seven_libraries'] == observations[1]['seven_libraries'], 'Repeat source changed actual library identity')
        review = {'schema_version': 1, 'kind': 'ns_exo_szcs_fixed_neon_profile_review', 'passed': True,
                  'status': 'prepared_not_compute_qualified', 'compute_qualified': False,
                  'scope': 'Actual v4 login ELF/NEEDED/RPATH/ldd and seven-file NEON source/re-source review; original SDK plan-only checks. No MPI, compute hardware/PDE/performance acceptance.',
                  'created_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'profile': before['profile'],
                  'site_source': fp(BASE / 'jobs/szcs-env.sh'),
                  'reviewed_app': {'path': str(APP), 'source_commit': APP_COMMIT, 'numerical_source_sha256': NUMERIC_SHA,
                                   'binary': {'path': 'ns_fem', 'bytes': before['binary']['bytes'], 'sha256': BINARY_SHA},
                                   'build_receipt': before['build'], 'libpetsc': observations[0]['libpetsc']},
                  'source_checks': [fp(output / ('loader-source%d.json' % count)) for count in (1, 2)],
                  'seven_libraries': observations[0]['seven_libraries'], 'seven_library_sha_bytes_per_source': sum(row['bytes'] for row in observations[0]['seven_libraries'].values()),
                  'build_ldd_kml_paths': {name: row['path'] for name, row in observations[0]['seven_libraries'].items()},
                  'expected_cpu_class': before['expected_cpu_class'], 'expected_cpu_scope': 'Future same-allocation declared class; not observed by this login review',
                  'legacy_review_reference': before['old_review'], 'producer': fp(__file__),
                  'checks': {'actual_ELF_AArch64': True, 'actual_needed_resolved': True, 'actual_full_ldd_matches_build': True,
                             'all_seven_unchanged_from_fixed_profile': True, 'source_then_app_env': True,
                             'bootstrap_then_launch_profile_then_app_env': True, 'source_build_profile_before_after_equal': True},
                  'limitations': ['Actual compute per-host libraries, CPU class, affinity and same-job proof are still required.', 'Old APP4c profile review and all old SDKs/jobs remain unchanged.']}
        path = output / 'loader-review.json'; save(path, review); ref = fp(path)
        plans, strict_configs = [], []
        for sdk_name in ('sdk-002', 'sdk-004'):
            sdk = BASE / 'ddconf-runtime-hardware-probe-sdk-20261120' / sdk_name
            index = fp(sdk / 'source-index.json'); sha, size = SDK_PINS[sdk_name]
            require(index['sha256'] == sha and index['bytes'] == size, 'Actual frozen hardware SDK differs')
            for row in small(index['path'])['files']:
                actual = fp(sdk / row['relative_path']); require(all(actual[k] == row[k] for k in ('bytes', 'sha256')), 'Hardware SDK source changed')
            for p in (128, 256):
                probe_out = output / ('uncreated-' + sdk_name + '-p%d' % p)
                command = ['/usr/bin/python3.9', '-B', str(sdk / 'experiments/ddconf/runtime_probe.py'), 'plan', '--project', str(APP),
                           '--output', str(probe_out), '--ranks', str(p), '--nodes', str(p//128), '--python', '/usr/bin/python3.9',
                           '--timeout', '120', '--postprocess-seconds', '60' if p == 128 else '90', '--ucx-tls', 'tcp,sm,self',
                           '--profile', str(PROFILE), '--profile-sha256', PROFILE_SHA, '--loader-review', str(path), '--loader-review-sha256', ref['sha256']]
                if sdk_name == 'sdk-002': command += ['--isolation-policy', 'kernel_effective_cpuset_v1', '--observation-only']
                else: command += ['--isolation-policy', 'native_exclusive_allocation_v1', '--native-capture-mode', 'external_login_observer_v1',
                                  '--native-wait-seconds', '90', '--expected-cpu-class', str(EXPECTED_CPU),
                                  '--native-submission', str(APP / ('runs/ddconf/submissions/loader-review-unsubmitted-p%d/submission.json' % p))]
                step = run('plan-' + sdk_name + '-p%d' % p, cap.profiled(command, before['profile']))
                plan = small(step['log']['path']); config = plan['config']
                require(plan['passed'] and plan['scheduler_submission'] is False and not probe_out.exists() and
                        config['app_commit'] == APP_COMMIT and config['inputs']['build_receipt']['sha256'] == BUILD_SHA and
                        config['inputs']['app_executable']['sha256'] == BINARY_SHA and config['inputs']['loader_review']['sha256'] == ref['sha256'] and
                        config['libraries'] == review['seven_libraries'], 'Actual frozen SDK plan not bound to v4 review')
                if sdk_name == 'sdk-004':
                    require(config['inputs']['expected_cpu_class']['sha256'] == CLASS_SHA and config['observation_only'] is False, 'Strict class intent differs')
                    strict_configs.append(config)
                plans.append(dict(sdk=sdk_name, ranks=p, plan=step['log'], new_probe_output_created=False))
                if p == 128:
                    bad = list(command); bad[bad.index('--loader-review')+1] = str(OLD_REVIEW); bad[bad.index('--loader-review-sha256')+1] = OLD_REVIEW_SHA
                    run('reject-old-' + sdk_name, cap.profiled(bad, before['profile']), expected_error='build receipt differs from profile review')
                    if sdk_name == 'sdk-002':
                        inverse = list(command); inverse[inverse.index('--project')+1] = str(BASE / 'campaigns/ddconf-large-stabmetric-v1-20261120/ns-exo')
                        run('reject-new-review-for-old-app', cap.profiled(inverse, before['profile']), expected_error='build receipt differs from profile review')
        require(strict_configs[0]['source_fingerprints'] == strict_configs[1]['source_fingerprints'] and
                strict_configs[0]['inputs'] == strict_configs[1]['inputs'], 'P128/P256 strict shared source/input maps differ')
        after, _ = initial_sources(); require(before == after, 'Original source/build/profile changed')
        result.update(passed=True, loader_review=ref, actual_plans=plans, source_before=before, source_after_equal=True,
                      producer=fp(__file__), wall_seconds=time.monotonic()-started)
    except BaseException as error: result.update(error=type(error).__name__ + ': ' + str(error), wall_seconds=time.monotonic()-started)
    save(output / 'generation.json', result); return result


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('action', choices=('generate', '_capture'))
    parser.add_argument('--output', type=Path, required=True); args = parser.parse_args()
    result = generate(args.output) if args.action == 'generate' else capture(args.output)
    print(json.dumps(result)); return 0 if result['passed'] else 1


if __name__ == '__main__': raise SystemExit(main())
