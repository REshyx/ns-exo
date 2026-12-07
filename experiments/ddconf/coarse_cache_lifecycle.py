#!/usr/bin/env python3
"""Frozen tiny project-cache API build/plans; never submit scheduler jobs.

Three supported synthetic cases and one precise unsupported-post case are
independently checked. This utility cannot qualify geometry, FEM or a PDE.
"""
import argparse
import importlib.util
import os
from pathlib import Path
import shlex
import sys
import time

import rc_graph_lifecycle as common

entry = common.entry
read, save, fp, same = common.read, common.save, common.fp, common.same
require, check_pin = common.require, common.check_pin
ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SCOPE = 'synthetic_centerline_cache_api_lifecycle_only'
COHORT = {
    'source_commit': '9d1c360ad75324da1ac157012a55f5d5de7ab115',
    'numerical_sources_sha256': '183999c89bb0135435937ab1f4de83db1acdb5a5e6732aa448e5dfe2b683ad70',
    'ns_fem_sha256': '21498cfc3c8f7166749f20d435e4c6c8385ec975671acce761140fef8ccdbf83',
    'build_sha256': '231a00aa8e4fdf8a637cc7094743f35466427d8d2b740d0d8717b4aef1500797',
    'actual_libpetsc_sha256': '48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502',
    'profile_sha256': 'a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948',
    'owner_sha256': '5d12a9ae02b1ab7c3dea5715331e216ee844547f95e39c3b66cde7ab653f7df2',
}
RUNTIME = dict(UCX_TLS='tcp,sm,self', OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1')
FILES = ('src/fem/centerline_pc.cxx', 'src/fem/centerline_pc.hxx',
         'src/fem/fine_pattern_pc.hxx', 'src/fem/wk_rc_graph_preallocation.hxx',
         'src/fem/mesh_transfer.cxx', 'src/fem/mesh_transfer.hxx',
         'src/fem/mesh_transfer_remote.cxx', 'src/fem/mesh_transfer_remote.hxx', 'Makefile')


def checker():
    path = ROOT / 'verify/check-coarse-cache-lifecycle.py'
    spec = importlib.util.spec_from_file_location('coarse_cache_frozen_independent_checker', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def source_pins():
    paths = [Path(__file__), Path(common.__file__), Path(entry.__file__), HERE / 'runtime_probe_processes.py',
             HERE / 'runtime_probe_common.py', ROOT / 'verify/check-coarse-cache-lifecycle.py',
             ROOT / 'verify/check-coarse-cache-controls.py', ROOT / 'verify/coarse-cache-lifecycle.cxx']
    return [fp(path) for path in paths]


def candidate_identity(root):
    state = entry.git_state(root)
    require(state['clean'] and state['commit'] == COHORT['source_commit'], 'Exact clean reviewed v4 candidate is required')
    require(entry.numerical_sources(root)['sha256'] == COHORT['numerical_sources_sha256'], 'Candidate numerical sources changed')
    build = root / 'build/ddconf-build.json'
    require(fp(build)['sha256'] == COHORT['build_sha256'] and read(build).get('passed') is True,
            'Reviewed fresh FEM build receipt is required; it is not this utility build')
    require(fp(root / 'ns_fem')['sha256'] == COHORT['ns_fem_sha256'], 'Candidate FEM binary changed')
    return dict(root=str(root), source=state, numerical_sources_sha256=COHORT['numerical_sources_sha256'],
                fem_binary=fp(root / 'ns_fem'), fem_build=fp(build), source_files=[fp(root / path) for path in FILES])


def dependency_identity(binary):
    actual = entry.dependency_evidence(binary, ROOT)
    require(all(entry.valid_fingerprint(actual.get(key)) for key in common.PETSC_KEYS), 'Incomplete actual PETSc build/loader identity')
    require(actual['actual_libpetsc']['sha256'] == actual['libpetsc']['sha256'] == COHORT['actual_libpetsc_sha256'],
            'Actual PETSc does not match reviewed library')
    return actual


def build(args):
    candidate = args.candidate_root.resolve(strict=True)
    identity = candidate_identity(candidate)
    source = entry.git_state(ROOT)
    require(source['clean'], 'Utility source must be committed and clean')
    pins = source_pins()
    require(fp(HERE / 'runtime_probe_processes.py')['sha256'] == COHORT['owner_sha256'], 'Reviewed ESRCH-safe ownership helper required')
    directory = common.controlled_path(args.output)
    require(not directory.exists(), 'Fresh separate build directory required')
    prefix = Path(os.environ.get('PETSC_DIR', '')) / os.environ.get('PETSC_ARCH', '')
    variables = prefix / 'lib/petsc/conf/petscvariables'
    require(variables.is_file() and not any(c in str(variables) for c in ' \t\r\n#$'), 'Reviewed PETSc environment must be sourced')
    directory.mkdir(parents=True, exist_ok=False)
    binary, makefile = directory / 'coarse_cache_lifecycle', directory / 'build.mk'
    # The fixture belongs to this separate utility SDK. Its production .cxx
    # include and both reviewed headers still come from the frozen v4 APP.
    units = [ROOT / 'verify/coarse-cache-lifecycle.cxx', candidate / 'src/fem/mesh_transfer.cxx', candidate / 'src/fem/mesh_transfer_remote.cxx']
    objects = [directory / ('unit-%d.o' % i) for i in range(3)]
    command_flags = '-std=c++17 -O2 -fno-fast-math -Wall -Wextra $(PETSC_CC_INCLUDES) -I' + shlex.quote(str(candidate / 'src/fem'))
    define = '-DNS_EXO_COARSE_CACHE_SOURCE=' + shlex.quote('"' + str(candidate / 'src/fem/centerline_pc.cxx') + '"')
    lines = ['include ' + str(variables), 'all: ' + str(binary), str(binary) + ': ' + ' '.join(map(str, objects)),
             '\t$(CXX_LINKER) ' + ' '.join(map(shlex.quote, map(str, objects))) + ' -o ' + shlex.quote(str(binary)) + ' $(PETSC_LIB)']
    for index, (unit, obj) in enumerate(zip(units, objects)):
        lines += [str(obj) + ': ' + str(unit), '\t$(CXX_LINKER) ' + command_flags + (' ' + define if index == 0 else '') +
                  ' -MD -MF ' + shlex.quote(str(directory / ('unit-%d.d' % index))) + ' -c ' + shlex.quote(str(unit)) + ' -o ' + shlex.quote(str(obj))]
    makefile.write_bytes(('\n'.join(lines) + '\n').encode('utf-8'))
    execution = common.owned_command(['make', '-f', str(makefile), '-j2', 'all'], ROOT, directory / 'build.log', 180, os.environ.copy())
    receipt = dict(schema_version=1, kind='ns_exo_coarse_cache_build', passed=False, scope=SCOPE,
                   utility_source=source, utility_source_files=pins, candidate=identity, execution=execution,
                   driver_source=fp(units[0]), driver_source_scope='utility fixture; frozen production implementation is the explicit candidate-root include',
                   build_makefile=fp(makefile), pde_qualified=False, performance_qualified=False, driver_executed=False)
    try:
        require(execution['passed'], 'Separate tiny utility compilation failed')
        headers = set()
        for index in range(3):
            text = (directory / ('unit-%d.d' % index)).read_text(encoding='utf-8').replace('\\\n', ' ')
            require(': ' in text, 'Actual compiler dependency target separator missing')
            headers.update(shlex.split(text.split(': ', 1)[1]))
        receipt.update(binary=fp(binary), compiler_headers=[fp(path) for path in sorted(headers)], dependencies=dependency_identity(binary))
        require(headers and candidate_identity(candidate) == identity and source_pins() == pins and entry.git_state(ROOT) == source,
                'Source/build closure changed during compilation')
        receipt['passed'] = True
    except Exception as error:
        receipt['error'] = type(error).__name__ + ': ' + str(error)
    save(directory / 'build.json', receipt)
    require(receipt['passed'], 'Compilation/dependency/source closure failed; original build evidence retained')
    return receipt


def driver_identity(path):
    path = path.resolve(strict=True)
    receipt_path = path.parent / 'build.json'
    receipt = read(receipt_path)
    require(receipt.get('kind') == 'ns_exo_coarse_cache_build' and receipt.get('passed') is True and receipt.get('scope') == SCOPE,
            'Unaccepted separate coarse cache build')
    require(same(fp(path), receipt['binary']) and source_pins() == receipt['utility_source_files'] and
            entry.git_state(ROOT) == receipt['utility_source'], 'Utility binary/source differs from its actual build')
    for pin in receipt['compiler_headers'] + [receipt['build_makefile']] + receipt['candidate']['source_files']:
        check_pin(pin)
    require(candidate_identity(Path(receipt['candidate']['root'])) == receipt['candidate'], 'Frozen candidate changed')
    actual = dependency_identity(path)
    require(all(same(actual[key], receipt['dependencies'][key]) for key in common.PETSC_KEYS) and
            actual['actual_libpetsc']['resolved_path'] == receipt['dependencies']['actual_libpetsc']['resolved_path'], 'Loader/PETSc differs from utility build')
    return receipt, fp(receipt_path)


def plan_contract(value):
    require(value.get('kind') == 'ns_exo_coarse_cache_plan' and value.get('scope') == SCOPE and value.get('mode') == 'plan-only', 'Unknown cache plan')
    require(type(value.get('ranks')) is int and value['ranks'] in (1,2,4) and value.get('platform') == 'szcs' and
            value.get('runtime_environment') == RUNTIME and value.get('expected_actual_nodes') == 1, 'Changed bounded layout/runtime policy')
    require(value.get('timeout_seconds') == 180 and value.get('controller_timeout_seconds') == 780 and value.get('native_timeout_seconds') == 900,
            'Changed finite reviewed time ceilings')
    require(value.get('cohort') == COHORT and value.get('platform_env', {}).get('sha256') == COHORT['profile_sha256'], 'Unreviewed source/profile')
    require(value.get('expected_cases') == list(checker().CASES) and value.get('extraction_policy') == 'explicit_initial_singleis_then_owner_commit_v1', 'Case or extraction contract changed')
    expected = ['bash', str(ROOT / 'experiments/ddconf/platforms/launch.sh'), 'szcs', str(value['ranks']), value['driver']['path'],
                '-skip_petscrc', '-qual_output_dir', str(Path(value['run_output']) / 'products')]
    require(value.get('argv') == expected and value.get('pde_qualified') is False and value.get('performance_qualified') is False,
            'Changed argv or expanded numerical scope')


def plan(args):
    receipt, build_pin = driver_identity(args.driver)
    output = common.controlled_path(args.run_output)
    require(not output.exists(), 'No existing run directory may be reused')
    profile = fp(args.platform_env)
    require(profile['sha256'] == COHORT['profile_sha256'], 'Explicit reviewed NEON profile required')
    pins = source_pins() + [fp(ROOT / 'experiments/ddconf/platforms/launch.sh'), fp(ROOT / 'dawn-env.sh'), profile, fp(args.driver), build_pin]
    pins += [fp(path) for path in sorted((HERE / 'platforms').glob('*.py'))]
    value = dict(schema_version=1, kind='ns_exo_coarse_cache_plan', scope=SCOPE, mode='plan-only', cohort=COHORT,
                 ranks=args.ranks, platform='szcs', expected_actual_nodes=1, platform_env=profile, utility_source=receipt['utility_source'],
                 run_output=str(output), driver=fp(args.driver), build_receipt=build_pin, pins=pins,
                 runtime_environment=RUNTIME, timeout_seconds=180, controller_timeout_seconds=780, native_timeout_seconds=900,
                 expected_cases=list(checker().CASES), extraction_policy='explicit_initial_singleis_then_owner_commit_v1',
                 argv=['bash', str(ROOT / 'experiments/ddconf/platforms/launch.sh'), 'szcs', str(args.ranks), str(args.driver.resolve()),
                       '-skip_petscrc', '-qual_output_dir', str(output / 'products')],
                 pde_qualified=False, performance_qualified=False, scheduler_submission=False)
    plan_contract(value)
    save(args.output, value)
    return value


def validate_launch(evidence, planned, built):
    records = evidence.get('rank_records', [])
    require(evidence.get('passed') is True and evidence.get('status') == 'passed' and evidence.get('actual_ranks') == planned['ranks'] and
            evidence.get('binding_check', {}).get('passed') is True and evidence.get('transport_environment_check', {}).get('passed') is True,
            'Actual MPI launch/binding/transport failed')
    hosts = evidence.get('hosts', [])
    require(len(hosts) == 1 and len(records) == planned['ranks'] and sorted(r.get('rank',-1) for r in records) == list(range(planned['ranks'])) and
            all(r.get('host') == hosts[0] and r.get('transport_environment', {}).get('values', {}).get('UCX_TLS') == RUNTIME['UCX_TLS'] for r in records),
            'Actual rank/host/TCP receipts do not match')
    require(all(same(evidence.get('dependency', {}).get(key, {}), built['dependencies'][key]) for key in common.PETSC_KEYS) and
            evidence['dependency']['actual_libpetsc']['resolved_path'] == built['dependencies']['actual_libpetsc']['resolved_path'], 'Actual child loader/PETSc changed')


def run_one(path, expected_sha, deadline):
    require(fp(path)['sha256'] == expected_sha, 'Plan SHA mismatch')
    planned = read(path); plan_contract(planned)
    for pin in planned['pins']: check_pin(pin)
    built, build_pin = driver_identity(Path(planned['driver']['path']))
    require(same(build_pin, planned['build_receipt']), 'Changed utility build receipt')
    directory = common.controlled_path(planned['run_output']); directory.mkdir(parents=True, exist_ok=False)
    products = directory / 'products'; products.mkdir(); launch = directory / 'launch'; launch.mkdir()
    env = os.environ.copy(); env.update(RUNTIME)
    env.update(NS_EXO_PLATFORM_ENV=planned['platform_env']['path'], DDCONF_RUN_DIR=str(launch), DDCONF_EXPECT_NODES='1', DDCONF_THREADS='1')
    result = dict(schema_version=1, kind='ns_exo_coarse_cache_run', passed=False, scope=SCOPE, ranks=planned['ranks'], plan=fp(path),
                  pde_qualified=False, performance_qualified=False, native_termination_still_required=True)
    try:
        require(time.monotonic()+180 < deadline, 'Insufficient bounded controller time for another complete child')
        result['execution'] = common.owned_command(planned['argv'], ROOT, directory / 'process.log', 180, env)
        require(result['execution']['passed'], 'Actual child/owned cleanup failed')
        evidence = read(launch / 'launch-evidence.json'); validate_launch(evidence, planned, built)
        checked = checker().check(products, planned['ranks']); save(directory / 'independent-check.json', checked)
        result.update(passed=True, launch_evidence=fp(launch / 'launch-evidence.json'), independent_check=fp(directory / 'independent-check.json'))
    except Exception as error:
        result['error'] = type(error).__name__ + ': ' + str(error)
    finally:
        try:
            for pin in planned['pins']: check_pin(pin)
            driver_identity(Path(planned['driver']['path']))
            result['source_input_dependency_unchanged'] = True
        except Exception as error:
            result.update(passed=False, source_input_dependency_unchanged=False, identity_error=type(error).__name__+': '+str(error))
        result['raw_files'] = [fp(p) for p in sorted(products.glob('*.json'))]
        save(directory / 'result.json', result)
    return fp(directory / 'result.json'), result


def run_batch(args):
    require(len(args.plan) == len(args.plan_sha256) == 3, 'Exactly three immutable P1/P2/P4 plans required')
    plans = [read(p) for p in args.plan]
    require([p.get('ranks') for p in plans] == [1,2,4] and len({p.get('run_output') for p in plans}) == 3,
            'Ordered P1/P2/P4 and three fresh independent output paths required')
    require(len({p['driver']['sha256'] for p in plans}) == len({p['build_receipt']['sha256'] for p in plans}) == 1,
            'All layouts must use the same actual utility build')
    output = common.controlled_path(args.output); output.mkdir(parents=True, exist_ok=False)
    value = dict(schema_version=1, kind='ns_exo_coarse_cache_lifecycle_validation', passed=False, scope=SCOPE,
                 expected_executed_ranks=[1,2,4], executed_ranks=[], runs=[], pde_qualified=False, performance_qualified=False,
                 native_termination_still_required=True, controller_timeout_seconds=780)
    started = time.monotonic()
    try:
        require(os.environ.get('CCS_JOB_ID'), 'run-batch requires an actual reviewed Donau allocation')
        for path, sha in zip(args.plan, args.plan_sha256):
            pin, result = run_one(path, sha, started+780)
            value['runs'].append(pin); value['executed_ranks'].append(result['ranks'])
            require(result['passed'], 'Original child failed; later layouts are not automatically attempted')
        value['passed'] = True
    except Exception as error:
        value['error'] = type(error).__name__ + ': ' + str(error)
    value['wall_seconds'] = time.monotonic()-started
    save(output / 'validation.json', value)
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__); sub = parser.add_subparsers(dest='action', required=True)
    p = sub.add_parser('build'); p.add_argument('--candidate-root', type=Path, required=True); p.add_argument('--output', type=Path, required=True)
    p = sub.add_parser('plan'); p.add_argument('--driver', type=Path, required=True); p.add_argument('--platform-env', type=Path, required=True)
    p.add_argument('--ranks', type=int, choices=(1,2,4), required=True); p.add_argument('--run-output', type=Path, required=True); p.add_argument('--output', type=Path, required=True)
    p = sub.add_parser('run-batch'); p.add_argument('--plan', type=Path, action='append', required=True); p.add_argument('--plan-sha256', action='append', required=True)
    p.add_argument('--output', type=Path, required=True)
    args = parser.parse_args(argv)
    result = {'build':build,'plan':plan,'run-batch':run_batch}[args.action](args)
    print(common.json.dumps(dict(action=args.action, passed=result.get('passed'), scope=SCOPE)))
    return 0 if result.get('passed', True) else 1


if __name__ == '__main__':
    raise SystemExit(main())
