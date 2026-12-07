#!/usr/bin/env python3
"""Build, plan, execute and independently check the bounded RC lifecycle probe.

This tool never submits a job. run must be invoked inside an approved allocation.
The candidate header and every build/run input are pinned; JSON is bounded by N=6.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shlex
import shutil
import struct
import subprocess
import sys
import time

import run as entry
from runtime_probe_processes import OwnedProcesses

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SOURCE = HERE / 'rc_graph_lifecycle.cxx'
HEADER = Path('src/fem/wk_rc_graph_preallocation.hxx')
PATTERN_PC_HEADER = Path('src/fem/fine_pattern_pc.hxx')
SCOPE = 'generic-graph-and-pc-lifecycle-diagnostic'
CASES = [
    ('inactive_base', (0., 0.), 0, False),
    ('activate_first', (.5, 0.), 0, False),
    ('same_graph_new_values', (.75, 0.), 1, False),
    ('activate_overlap', (.75, .25), 1, False),
    ('both_inactive', (0., 0.), 2, False),
    ('reactivate_same_graph', (.125, .5), 2, False),
    ('fresh_matrix', (.125, 0.), 2, True),
]
OUTLETS = [((0, 2, 4), (1., 2., -1.)), ((0, 2, 5), (.5, -1., 2.))]
NEGATIVES = {'unregistered_state_collision': 'RC_GRAPH_STATE_NOT_NEWER',
             'unknown_consumer_unset': 'RC_PATTERN_PC_UNSUPPORTED', 'unknown_consumer_unassociated': 'RC_PATTERN_PC_UNSUPPORTED',
             'consumer_reuse_true': 'RC_PATTERN_PC_UNSUPPORTED', 'consumer_factor_inplace': 'RC_PATTERN_PC_UNSUPPORTED',
             'consumer_multi_domain': 'RC_PATTERN_PC_UNSUPPORTED',
             'multiple_asm_unset': 'RC_PATTERN_PC_MULTIPLE_ASM_UNSUPPORTED',
             'private_options': 'private options', 'unknown_mat_option': 'controlled CPU AIJ',
             'unknown_history_type': 'RC_GRAPH_HISTORY_INVALID', 'invalid_history_schema': 'RC_GRAPH_HISTORY_INVALID',
             'external_graph_removal': 'RC_GRAPH_EXTERNAL_PATTERN_CHANGE'}
PETSC_KEYS = ('petscconf', 'petscvariables', 'libpetsc', 'actual_libpetsc')
LIFETIME_PHASES = ('before-local-vectors', 'after-local-vectors', 'after-set-operators',
                   'after-ksp-setup', 'after-ksp-solve', 'after-local-vector-destroy')
SYMMETRY_PROPERTIES = ('symmetric', 'hermitian', 'structurally_symmetric', 'spd')
REFERENCE_POLICY = 'reference-singleis-before-each-setup-v1'


def require(value, message):
    if not value:
        raise ValueError(message)


def read(path):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, 'Duplicate JSON key: ' + key)
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding='utf-8'), object_pairs_hook=pairs,
                      parse_constant=lambda token: (_ for _ in ()).throw(ValueError('Nonfinite JSON: ' + token)))


def save(path, value):
    with Path(path).open('x', encoding='utf-8', newline='\n') as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write('\n')


def fp(path):
    path = Path(path).resolve(strict=True)
    require(path.is_file(), 'Not a regular input file: ' + str(path))
    return {'path': str(path), 'bytes': path.stat().st_size, 'sha256': entry.digest(path)}


def same(left, right):
    return left.get('bytes') == right.get('bytes') and left.get('sha256') == right.get('sha256')


def check_pin(pin):
    require(isinstance(pin, dict) and same(fp(pin['path']), pin), 'Changed pinned file: ' + str(pin))


def controlled_path(path):
    path = Path(path).absolute()
    for parent in (path, *path.parents):
        require(not parent.is_symlink(), 'Probe outputs cannot use a symbolic-link ancestor: ' + str(parent))
    return path


def owned_command(argv, directory, log, timeout, environment=None):
    require(0 < timeout <= 600, 'Finite small-probe timeout must be in 1..600 seconds')
    started = time.monotonic()
    owner = process = cleanup = None
    error = None
    code = None
    with Path(log).open('x', encoding='utf-8') as stream:
        try:
            process = subprocess.Popen(list(map(str, argv)), cwd=directory, env=environment,
                                       stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
            owner = OwnedProcesses(process.pid)
            while process.poll() is None:
                owner.snapshot()
                require(time.monotonic() - started < timeout, 'Owned probe command deadline')
                time.sleep(.1)
            code = process.returncode
        except Exception as exc:
            error = type(exc).__name__ + ': ' + str(exc)
        finally:
            if owner is not None:
                cleanup = owner.stop(process)
                code = process.returncode if code is None else code
    return {'argv': list(map(str, argv)), 'exit_code': code, 'error': error,
            'wall_seconds': time.monotonic() - started, 'timeout_seconds': timeout, 'cleanup': cleanup,
            'passed': code == 0 and error is None and cleanup is not None and cleanup['passed'] is True}


def source_pins():
    return [fp(p) for p in (SOURCE, Path(__file__), HERE / 'run.py', HERE / 'runtime_probe_processes.py', HERE / 'runtime_probe_common.py')]


def build(args):
    directory = controlled_path(args.output)
    directory.mkdir(parents=True, exist_ok=False)
    state = entry.git_state(ROOT)
    candidate = args.candidate_root.resolve(strict=True)
    candidate_state = entry.git_state(candidate)
    header = candidate / HEADER
    require(state['clean'] and candidate_state['clean'], 'Both probe and candidate source repositories must be clean')
    require(candidate_state['commit'] == args.candidate_commit, 'Candidate commit mismatch')
    require(fp(header)['sha256'] == args.candidate_header_sha256, 'Candidate header SHA mismatch')
    require(re.fullmatch('[0-9a-f]{40}', args.candidate_commit) and re.fullmatch('[0-9a-f]{64}', args.candidate_header_sha256), 'Invalid candidate identities')
    files = source_pins()
    original = fp(header)
    copy = directory / HEADER.name
    copy.write_bytes(header.read_bytes())
    pattern_original = pattern_copy = None
    if args.pc_pattern_header_sha256 is not None:
        require(re.fullmatch('[0-9a-f]{64}', args.pc_pattern_header_sha256), 'Invalid shared PC pattern header identity')
        pattern_header = candidate / PATTERN_PC_HEADER
        pattern_original = fp(pattern_header)
        require(pattern_original['sha256'] == args.pc_pattern_header_sha256, 'Shared PC pattern header SHA mismatch')
        pattern_copy = directory / PATTERN_PC_HEADER.name
        pattern_copy.write_bytes(pattern_header.read_bytes())
    variables_prefix = Path(os.environ.get('PETSC_DIR', '')) / os.environ.get('PETSC_ARCH', '')
    variables = variables_prefix / 'lib/petsc/conf/petscvariables'
    require(variables.is_file(), 'Source the reviewed platform environment before building')
    require(not any(c in str(variables) for c in ' \t\r\n#$'), 'PETSc makefile path must not contain make metacharacters')
    target, dependencies = directory / 'rc_graph_lifecycle', directory / 'headers.d'
    makefile = directory / 'build.mk'
    define = '-DDDCONF_REGISTERED_PATTERN=' + ('1' if pattern_copy is not None else '0')
    makefile.write_text('include ' + str(variables) + '\nifndef CXX_LINKER\n$(error PETSc CXX_LINKER is missing)\nendif\nall:\n\t$(CXX_LINKER) -std=c++17 -O2 -fno-fast-math -Wall -Wextra ' + define + ' -MD -MF ' +
                        shlex.quote(str(dependencies)) + ' $(PETSC_CC_INCLUDES) -I' + shlex.quote(str(directory)) + ' ' +
                        shlex.quote(str(SOURCE)) + ' -o ' + shlex.quote(str(target)) + ' $(PETSC_LIB)\n', encoding='utf-8')
    command = ['make', '-f', str(makefile), 'all']
    execution = owned_command(command, ROOT, directory / 'build.log', args.timeout, os.environ.copy())
    actual = entry.dependency_evidence(target, ROOT) if target.is_file() else {}
    headers = []
    if dependencies.is_file():
        text = dependencies.read_text(encoding='utf-8').replace('\\\n', ' ')
        require(': ' in text, 'Compiler dependency file lacks its target separator')
        paths = shlex.split(text.split(': ', 1)[1])
        headers = [fp(path) for path in sorted(set(paths))]
    candidate_after = entry.git_state(candidate)
    passed = execution['passed'] and files == source_pins() and original == fp(header)
    passed = passed and candidate_state == candidate_after and state == entry.git_state(ROOT)
    if pattern_original is not None:
        passed = passed and pattern_original == fp(pattern_original['path']) and same(pattern_original, fp(pattern_copy))
    passed = passed and bool(headers) and all(entry.valid_fingerprint(actual.get(k)) for k in PETSC_KEYS)
    passed = passed and actual.get('actual_libpetsc', {}).get('sha256') == actual.get('libpetsc', {}).get('sha256')
    receipt = {'schema_version': 1, 'kind': 'rc_graph_lifecycle_build', 'passed': passed, 'scope': SCOPE,
               'source': state, 'source_files': files, 'candidate_source': candidate_state, 'candidate_source_after': candidate_after,
               'candidate_root': str(candidate), 'candidate_header': original, 'compiled_header': fp(copy),
               'registered_pattern_handler_support': pattern_copy is not None,
               'candidate_pattern_pc_header': pattern_original, 'compiled_pattern_pc_header': fp(pattern_copy) if pattern_copy is not None else None,
               'compiler_headers': headers, 'build_makefile': fp(makefile), 'binary': fp(target) if target.is_file() else None,
               'dependencies': actual, 'execution': execution, 'performance_qualified': False,
               'numerical_application_compiled': False, 'driver_executed': False}
    save(directory / 'build.json', receipt)
    require(passed, 'Probe compilation or source/dependency closure failed; build evidence retained')
    return receipt


def driver_identity(path):
    path = path.resolve(strict=True)
    receipt_path = path.parent / 'build.json'
    receipt = read(receipt_path)
    require(receipt.get('kind') == 'rc_graph_lifecycle_build' and receipt.get('passed') is True and receipt.get('scope') == SCOPE, 'Unaccepted lifecycle build')
    require(same(fp(path), receipt['binary']), 'Changed lifecycle binary')
    for pin in receipt['source_files'] + receipt['compiler_headers'] + [receipt['candidate_header'], receipt['compiled_header'], receipt['build_makefile']]:
        check_pin(pin)
    if receipt.get('registered_pattern_handler_support'):
        check_pin(receipt['candidate_pattern_pc_header']); check_pin(receipt['compiled_pattern_pc_header'])
    for key in PETSC_KEYS:
        check_pin(receipt['dependencies'][key])
    actual = entry.dependency_evidence(path, ROOT)
    require(all(same(actual.get(k, {}), receipt['dependencies'][k]) for k in PETSC_KEYS), 'Current resolved PETSc differs from probe build')
    require(actual['actual_libpetsc']['resolved_path'] == receipt['dependencies']['actual_libpetsc']['resolved_path'], 'Actual PETSc library path changed')
    require(entry.git_state(Path(receipt['candidate_root'])) == receipt['candidate_source'], 'Candidate source repository changed')
    return receipt, fp(receipt_path)


def plan(args):
    require(args.ranks in (1, 2, 4), 'Only the declared 1/2/4 layouts are supported')
    require(args.purpose != 'state-refusal' or args.ranks == 1, 'The state-refusal diagnostic is explicitly P1 only')
    require(0 < args.timeout <= 600, 'Small-probe timeout must be in 1..600 seconds')
    output = controlled_path(args.run_output)
    require(not output.exists(), 'Run output already exists')
    receipt, build_pin = driver_identity(args.driver)
    require(args.purpose != 'full-lifecycle' or receipt.get('registered_pattern_handler_support') is True,
            'New positive lifecycle plans require the exact shared registered PC handler header; old no-handler records remain separate')
    launcher = ROOT / 'experiments/ddconf/platforms/launch.sh'
    pins = source_pins() + [fp(launcher), fp(args.platform_env), fp(args.driver), build_pin]
    pins += [fp(p) for p in sorted((HERE / 'platforms').glob('*.py'))]
    products = output / 'products'
    argv = ['bash', str(launcher), args.platform, str(args.ranks), str(args.driver.resolve()),
            '-skip_petscrc', '-rc_lifecycle_output', str(products)]
    argv += ['-rc_lifecycle_reference_singleis', 'true' if args.purpose == 'full-lifecycle' else 'false']
    result = {'schema_version': 1, 'kind': 'rc_graph_lifecycle_plan', 'scope': SCOPE, 'mode': 'plan-only',
              'ranks': args.ranks, 'platform': args.platform, 'platform_env': fp(args.platform_env),
              'run_output': str(output), 'products': str(products), 'driver': fp(args.driver), 'build_receipt': build_pin,
              'candidate_source': receipt['candidate_source'], 'source': entry.git_state(ROOT), 'pins': pins, 'argv': argv,
              'registered_pattern_handler_support': receipt.get('registered_pattern_handler_support') is True,
              'reference_extraction_policy': REFERENCE_POLICY if args.purpose == 'full-lifecycle' else 'legacy-unhinted-reference',
              'candidate_extraction_policy': 'reviewed-handler-and-original-asm-path; no additional observer setter',
              'runtime_environment': {'UCX_TLS': 'tcp,sm,self', 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1'},
              'expected_actual_nodes': 1,
              'timeout_seconds': args.timeout, 'expected_cases': [c[0] for c in CASES],
              'purpose': args.purpose, 'expected_original_failure': ({'callback': 2, 'case': 'activate_first', 'token': 'RC_GRAPH_STATE_NOT_NEWER', 'petsc_error_code': 56} if args.purpose == 'state-refusal' else None),
              'expected_negative_policy': 'precise-public-error-and-no-mutation', 'candidate_real_graph_removal_policy': 'strict-reject',
              'pc': {'type': 'asm', 'mode': 'restrict', 'outer': 'fixed full six-DOF IS on every rank', 'inner': 'actual owned rows, including empty rank',
                     'sub_ksp': 'preonly', 'sub_pc': 'ilu', 'levels': 0, 'factor_solver': 'petsc'},
              'small_numerical_contract': {'rtol': 1.e-12, 'atol': 1.e-14, 'max_iterations': 30, 'true_rtol': 1.e-11, 'true_atol': 1.e-12},
              'scheduler_submission': False, 'performance_qualified': False, 'pde_or_constraint_qualified': False}
    save(args.output, result)
    return result


def closed_matrix(tangents, variant):
    matrix = [[0. for _ in range(6)] for _ in range(6)]
    for i in range(6):
        matrix[i][i] = 8. + i + .5 * variant
        if i:
            matrix[i][i - 1] = -.25
        if i + 1 < 6:
            matrix[i][i + 1] = -.25
    for t, (vertices, weights) in zip(tangents, OUTLETS):
        for i, row in enumerate(vertices):
            for j, col in enumerate(vertices):
                matrix[row][col] += t * weights[i] * weights[j]
    return matrix


def base_pattern():
    return {(row, col) for row in range(6) for col in range(6) if abs(row - col) <= 1}


def add_pattern(pattern, tangents):
    result = set(pattern)
    for t, (vertices, _) in zip(tangents, OUTLETS):
        if t:
            result.update((row, col) for row in vertices for col in vertices)
    return result


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def bits_equal(left, right):
    return finite(left) and finite(right) and struct.pack('!d', left) == struct.pack('!d', right)


def layout(ranks):
    sizes = {1: [6], 2: [4, 2], 4: [2, 2, 2, 0]}[ranks]
    result, first = [], 0
    for size in sizes:
        result.append((first, first + size))
        first += size
    return result


def check_snapshot(value, rank, ranks, role):
    first, last = layout(ranks)[rank]
    require(value.get('metadata_exact') is True and value['first'] == first and value['last'] == last, 'Lost metadata or ownership')
    require(value['fixed_block_sizes'] == [2, 2] and sum(value['variable_block_sizes']) == last - first and
            value['vector_type'] == 'standard' and value['name'] == role and value['prefix'] == role + '_', 'Changed blocks/vector/name/prefix')
    require(value['mat_type'] == ('seqaij' if ranks == 1 else 'mpiaij'), 'Unexpected actual matrix type')
    require(type(value.get('object_reference_count')) is int and value['object_reference_count'] > 0, 'Missing actual public Mat reference count')
    require(value.get('private_options_present') is False and value.get('private_options_address') == 0, 'Positive matrix has a private options database')
    require(len(value['metadata_refs']) == 6 and all(type(n) is int and n > 0 for n in value['metadata_refs']), 'Missing metadata references')
    require(value.get('mapping_objects_distinct') is True and
            len(value.get('mapping_object_ids', [])) == len(value.get('mapping_addresses', [])) == len(value.get('layout_addresses', [])) == 2 and
            all(type(n) is int and n > 0 for key in ('mapping_object_ids', 'mapping_addresses', 'layout_addresses') for n in value[key]) and
            len(set(value['mapping_object_ids'])) == len(set(value['mapping_addresses'])) == 2,
            'Missing distinct public mapping identities or process-local layout witnesses')
    symmetry = value.get('symmetry_metadata', {})
    require(set(symmetry) == set(SYMMETRY_PROPERTIES) | {'eternal'} and type(symmetry['eternal']) is bool,
            'Missing public known-symmetry metadata')
    for key in SYMMETRY_PROPERTIES:
        item = symmetry[key]
        require(set(item) == {'known', 'value'} and type(item['known']) is bool and
                (type(item['value']) is bool if item['known'] else item['value'] is None),
                'Unknown symmetry must not be relabelled as a known false value')
    require(not symmetry['eternal'] or symmetry['symmetric']['known'], 'Eternal symmetry has no known symmetric value')
    rows = value['rows']
    require([r['row'] for r in rows] == list(range(first, last)), 'Stored row ownership incomplete/duplicated')
    for row in rows:
        cols, vals = row['columns'], row['values']
        require(cols == sorted(set(cols)) and len(cols) == len(vals) and all(type(c) is int and 0 <= c < 6 for c in cols), 'Invalid stored columns')
        require(all(finite(v) for v in vals), 'Nonfinite stored values')


def check_ensure_references(before, after, changed):
    require(before['mapping_objects_distinct'] is True and after['mapping_objects_distinct'] is True and
            before['mapping_object_ids'] == after['mapping_object_ids'] and before['mapping_addresses'] == after['mapping_addresses'],
            'Ensure changed the distinct row/column mapping identities')
    require(before['object_reference_count'] == after['object_reference_count'], 'Ensure or handler leaked a public Mat reference')
    deltas = [b - a for a, b in zip(before['metadata_refs'], after['metadata_refs'])]
    require(len(deltas) == 6 and all(delta in (0, 1) if changed and index in (1, 2) else delta == 0
                                   for index, delta in enumerate(deltas)),
            'Ensure reference delta exceeds the reviewed old-layout ownership window')
    for key in SYMMETRY_PROPERTIES:
        left, right = before['symmetry_metadata'][key], after['symmetry_metadata'][key]
        require(left['known'] is right['known'] and (not left['known'] or left['value'] is right['value']),
                'Ensure changed the known-symmetry classification')
    require(before['symmetry_metadata']['eternal'] is after['symmetry_metadata']['eternal'], 'Ensure changed eternal-symmetry policy')
    return {'metadata_ref_deltas': deltas, 'mapping_objects_distinct': True,
            'policy': 'changed-only-row-and-column-layout-slots-may-increase-by-one; final-destroy-baseline-remains-required'}


def check_subdomain_operators(value, require_current, expected=None):
    require(value.get('pc_type') == 'asm' and type(value.get('parent_a_set')) is bool and
            value['parent_a_set'] is value.get('parent_p_set'), 'Unknown observed parent ASM operator state')
    status, code = value.get('status'), value.get('get_sub_ksp_error')
    require(type(code) is int and code in (0, 58) and type(value.get('subksp_array_present')) is bool,
            'Unknown GetSubKSP error or materialization state')
    require(value.get('first_local_requested') is False and type(value.get('get_sub_ksp_message')) is str,
            'Missing exact getter intent/error evidence or an added first-local collective')
    if status in ('not-materialized-null', 'not-materialized-order'):
        require(not require_current and value['subksp_array_present'] is False and
                value.get('operator_a') is None and value.get('operator_p') is None and
                'subksp_object_id' not in value and
                ((status == 'not-materialized-null' and code == 0 and type(value.get('local_subdomains')) is int and value['local_subdomains'] == 1) or
                 (status == 'not-materialized-order' and code == 58 and value.get('local_subdomains') is None)),
                'Cold success+NULL or exact ORDER was falsely promoted to a materialized sub-KSP')
        return None
    require(code == 0 and value['subksp_array_present'] is True and type(value.get('local_subdomains')) is int and value['local_subdomains'] == 1 and
            type(value.get('subksp_object_id')) is int and value['subksp_object_id'] > 0 and
            type(value.get('sub_a_set')) is bool and value['sub_a_set'] is value.get('sub_p_set'),
            'Invalid observed unique sub-KSP identity or operator-set witness')
    if status == 'sub-operators-unset':
        require(not require_current and value['sub_a_set'] is False and
                value.get('operator_a') is None and value.get('operator_p') is None,
                'An unset sub-KSP was used as a current operator')
        return None
    require(status == 'materialized' and value['parent_a_set'] is True and value['sub_a_set'] is True,
            'Missing materialized sub-KSP operators after actual setup')
    operators = []
    for key in ('operator_a', 'operator_p'):
        matrix = value[key]
        require(matrix.get('mat_type') == 'seqaij' and matrix.get('size') == [6, 6] and
                type(matrix.get('first')) is int and type(matrix.get('last')) is int and matrix['first'] == 0 and matrix['last'] == 6 and
                all(type(matrix.get(k)) is int and matrix[k] >= 0 for k in ('object_id', 'object_state', 'nonzero_state')) and matrix['object_id'] > 0,
                'Unknown actual bounded submatrix type, dimensions or public state')
        actual = {}
        require([r['row'] for r in matrix['rows']] == list(range(6)) and all(type(r['row']) is int for r in matrix['rows']), 'Incomplete submatrix stored rows')
        for row in matrix['rows']:
            require(row['columns'] == sorted(set(row['columns'])) and len(row['columns']) == len(row['values']) and
                    all(type(c) is int and 0 <= c < 6 for c in row['columns']) and all(finite(v) for v in row['values']),
                    'Invalid submatrix stored CSR')
            actual.update({(row['row'], c): v for c, v in zip(row['columns'], row['values'])})
        if expected is not None:
            require(set(actual) == set(expected) and all(bits_equal(v, expected[k]) for k, v in actual.items()),
                    'Current identity-subdomain full stored CSR differs from the independent parent closed matrix')
        operators.append(matrix)
    require(operators[0] == operators[1], 'The fixture sub-KSP A/P are not the same observed operator')
    return operators[1]


def check_solver_lifetime(item, rank, ranks, role, expected_submatrix=None):
    solve, original = item['solve'], item['matrix']
    phases = solve.get('reference_lifetime_phases', [])
    require([p.get('phase') for p in phases] == list(LIFETIME_PHASES), 'Missing or reordered actual reference-lifetime phases')
    expected_counts = [solve['factor_events_before']] * 3 + [solve['factor_events_after_setup']] + [solve['factor_events_after_solve']] * 2
    require(solve.get('reference_extraction_policy') == REFERENCE_POLICY and
            solve.get('reference_singleis_setter_accepted') is (role == 'reference'),
            'Missing explicit matched reference extraction policy or an extra candidate observer setter')
    for index, phase in enumerate(phases):
        value = phase['matrix']
        check_snapshot(value, rank, ranks, role)
        require(value['object_id'] == original['object_id'] and value['mapping_object_ids'] == original['mapping_object_ids'] and
                value['layout_addresses'] == original['layout_addresses'] and len(value['rows']) == len(original['rows']),
                'A solver observation changed matrix/layout identity or stored rows')
        require(all(a['row'] == b['row'] and a['columns'] == b['columns'] and len(a['values']) == len(b['values']) and
                    all(bits_equal(x, y) for x, y in zip(a['values'], b['values'])) for a, b in zip(value['rows'], original['rows'])),
                'A solver observation differs from the full stored numeric matrix')
        require(phase['factor_event_counts'] == expected_counts[index] and phase['local_work_vectors_alive'] is (index not in (0, 5)),
                'Reference-lifetime phase has wrong factor counts or local-vector window')
        require(phase.get('reference_singleis_setter_accepted') is (role == 'reference' and index >= 2),
                'Reference extraction setter acknowledgement has the wrong pre-setup timing')
        check_subdomain_operators(phase['subdomain_operators'], index >= 3, expected_submatrix if index >= 3 else None)
        for key in ('ksp_public_rhs', 'ksp_public_solution'):
            vector = phase[key]
            if vector is None:
                require(index < 4, 'Successful solve lost its public retained RHS/solution witness')
                continue
            require(all(type(vector.get(k)) is int and vector[k] > 0 for k in ('object_id', 'object_reference_count', 'layout_address')) and
                    all(type(vector.get(k)) is int and vector[k] >= 0 for k in ('mapping_object_id', 'mapping_address')),
                    'Invalid public vector identity/layout witness')
            require((vector['mapping_object_id'] == 0) is (vector['mapping_address'] == 0), 'Partial vector mapping identity')
            require(vector['shares_matrix_row_layout'] is (vector['layout_address'] == value['layout_addresses'][0]) and
                    vector['shares_matrix_column_layout'] is (vector['layout_address'] == value['layout_addresses'][1]),
                    'Process-local vector/layout relationship was not derived from observed addresses')
            for slot, key in enumerate(('shares_matrix_row_layout', 'shares_matrix_column_layout')):
                if vector[key]:
                    require(vector['mapping_object_id'] == value['mapping_object_ids'][slot] and
                            vector['mapping_address'] == value['mapping_addresses'][slot],
                            'A shared public layout disagrees with its mapping identity')
    return {'phases': list(LIFETIME_PHASES), 'metadata_refs_by_phase': [p['matrix']['metadata_refs'] for p in phases],
            'public_mat_refs_by_phase': [p['matrix']['object_reference_count'] for p in phases],
            'intermediate_refs_are_owner_observations_not_a_post_setup_baseline_claim': True}


def check_submatrix_transition(previous, current):
    if previous is None:
        return {'previous_operator': None, 'scope': 'first observed submatrix, no cross-object state order inferred'}
    same = previous['object_id'] == current['object_id']
    before = {(r['row'], c): v for r in previous['rows'] for c, v in zip(r['columns'], r['values'])}
    after = {(r['row'], c): v for r in current['rows'] for c, v in zip(r['columns'], r['values'])}
    changed = set(before) != set(after) or any(not bits_equal(v, after[k]) for k, v in before.items() if k in after)
    require(not same or not changed or current['object_state'] > previous['object_state'],
            'Reused submatrix changed stored graph/values without a newer public object state')
    return {'same_operator_id': same, 'stored_graph_or_values_changed': changed,
            'previous_object_state': previous['object_state'], 'current_object_state': current['object_state'],
            'scope': 'State ordering checked only for the same live operator identity'}


def combine_matrix(items, role, pattern, closed, ranks):
    actual = {}
    for rank, item in enumerate(items):
        value = item[role]['matrix']
        check_snapshot(value, rank, ranks, role)
        for row in value['rows']:
            for col, value in zip(row['columns'], row['values']):
                actual[row['row'], col] = value
    require(set(actual) == pattern, role + ': full stored graph (including zero entries) differs from independent model')
    require(all(bits_equal(value, closed[row][col]) for (row, col), value in actual.items()), role + ': stored values differ from exact dyadic closed matrix')
    return actual


def factor_counts(solve, symbolic_required):
    before, setup, after = [solve[key] for key in ('factor_events_before', 'factor_events_after_setup', 'factor_events_after_solve')]
    require(all(len(v) == 2 and all(type(n) is int and n >= 0 for n in v) for v in (before, setup, after)), 'Unknown actual factor counters')
    require(all(before[i] <= setup[i] <= after[i] for i in (0, 1)), 'Factor event counter regressed')
    delta = [after[i] - before[i] for i in (0, 1)]
    require(delta[1] > 0, 'Persistent PC did not execute actual numeric factor refresh')
    require(delta[0] > 0 if symbolic_required else delta[0] == 0,
            'Actual symbolic event does not match the explicit full-subdomain graph lifecycle')
    require(solve['symbolic_event'] == 'MatILUFactorSym' and solve['numeric_event'] == 'MatLUFactorNum' and
            (solve['sub_ksp_type'], solve['sub_pc_type'], solve['sub_factor_solver']) == ('preonly', 'ilu', 'petsc') and
            solve.get('sub_factor_levels') == 0 and solve.get('sub_reuse_preconditioner') is False and
            solve.get('sub_factor_inplace') is False, 'Actual factor/solver contract mismatch')
    return delta


def check_case(items, ranks, pattern, tangents, variant, symbolic_required):
    closed = closed_matrix(tangents, variant)
    systems = {}
    event_rows = {}
    for role in ('reference', 'candidate'):
        combine_matrix(items, role, pattern, closed, ranks)
        x, rhs = [], []
        event_rows[role] = []
        for rank, item in enumerate(items):
            solve = item[role]['solve']
            first, last = layout(ranks)[rank]
            require(all(len(solve[k]) == last - first for k in ('rhs', 'solution', 'residual_vector')), 'Vector layout incomplete')
            require(all(finite(v) for k in ('rhs', 'solution', 'residual_vector') for v in solve[k]), 'Nonfinite solve output')
            require(type(solve['reason']) is int and solve['reason'] > 0 and solve['iterations'] <= 30, 'Original fixed KSP contract failed')
            x.extend(solve['solution']); rhs.extend(solve['rhs'])
            event_rows[role].append(factor_counts(solve, symbolic_required))
            domains = check_domains(solve['asm_domains'], rank, ranks)
            require(domains and solve['asm_domains']['p_object_id'] == item[role]['matrix']['object_id'], 'Solver did not use the observed current matrix')
        expected_x = [(i + 1.) / 8. + variant / 16. for i in range(6)]
        expected_rhs = [sum(closed[i][j] * expected_x[j] for j in range(6)) for i in range(6)]
        require(all(bits_equal(a, b) for a, b in zip(rhs, expected_rhs)), 'RHS differs from independently derived closed field')
        require(max(abs(a - b) for a, b in zip(x, expected_x)) < 1.e-10, 'Solution differs from independent closed field')
        systems[role] = (x, rhs)
    bnorm = math.sqrt(sum(v * v for v in systems['reference'][1]))
    target = max(1.e-12, 1.e-11 * bnorm)
    four = {}
    for matrix_role in ('reference', 'candidate'):
        for solution_role in ('reference', 'candidate'):
            x, rhs = systems[solution_role]
            value = math.sqrt(sum((sum(closed[i][j] * x[j] for j in range(6)) - rhs[i]) ** 2 for i in range(6)))
            require(value <= target, 'Independent own/cross true residual exceeds original small-probe target')
            four[matrix_role + '_matrix_' + solution_role + '_solution'] = value
    return {'stored_entries': len(pattern), 'explicit_zero_entries': sum(closed[r][c] == 0 for r, c in pattern),
            'factor_event_deltas_per_rank': event_rows, 'four_true_residuals': four, 'true_target': target}


def check_domains(value, rank, ranks):
    require(value.get('pc_type') == 'asm' and type(value.get('pc_reference_count')) is int and value['pc_reference_count'] > 0 and
            type(value.get('pc_object_id')) is int and value['pc_object_id'] > 0 and
            value.get('reuse_preconditioner') is False,
            'Unknown direct PC witness or missing public PC references')
    require(type(value.get('has_a')) is bool and value['has_a'] == value.get('has_p'), 'Partially set consumer operators')
    if not value['has_a']:
        require(value.get('domains') is None, 'Unset consumer manufactured domain/operator evidence')
        return False
    first, last = layout(ranks)[rank]
    require(value.get('restrict') is True and value.get('local_subdomains') == 1 and
            value.get('domains') == [{'outer': list(range(6)), 'inner': list(range(first, last))}],
            'Actual independent ASM IS content copy differs from the explicit six-DOF fixture')
    return True


def check_handler(value, rank, ranks, changed, fresh):
    witness = value['pattern_handler']
    require(witness.get('registered') is True and witness.get('name') == 'direct_cpu_aij_pattern_change_v1' and
            witness.get('requested_consumers') == 2 and witness.get('plan_cleanup_error') == 0 and witness.get('domain_snapshot_error') == 0 and
            witness.get('distinct_second_consumer') is False and witness.get('second_domain_snapshot_error') == 0 and
            witness.get('second_before_domains') is None and witness.get('second_after_domains') is None,
            'Missing registered shared-handler or synchronous plan cleanup evidence')
    require(value['pattern_changed'] is changed, 'Reported graph-change output differs from the complete stored graph')
    require(witness['preflight_calls'] == witness['commit_calls'] == int(changed), 'Unexpected shared-handler preflight/commit call count')
    before, after = witness['before_domains'], witness['after_domains']
    set_before = check_domains(before, rank, ranks); set_after = check_domains(after, rank, ranks)
    require(set_before == set_after and before['pc_reference_count'] == after['pc_reference_count'] and
            before['pc_object_id'] == after['pc_object_id'], 'Consumer binding/ref lifetime changed unexpectedly')
    if set_before:
        require(before['domains'] == after['domains'], 'ASM domain contents changed during graph notification')
    summary = witness['summary']
    keys = ('pcs_seen', 'unique_pcs', 'operators_unset', 'unassociated', 'matched', 'invalidated', 'asm_domains_verified')
    require(all(type(summary.get(k)) is int and summary[k] >= 0 for k in keys), 'Unknown shared helper summary')
    if not changed:
        require(all(summary[k] == 0 for k in keys) and summary['singleis_reapplied'] is False, 'No-change callback unexpectedly invoked invalidation')
    else:
        require(summary['pcs_seen'] == 2 and summary['unique_pcs'] == 1, 'Duplicate pre/post consumer was not deduplicated')
        if fresh:
            require(set_before and before['p_object_id'] != value['candidate_before']['object_id'] and
                    summary['unassociated'] == 1 and summary['matched'] == summary['invalidated'] == 0 and
                    summary['operators_unset'] == 0 and summary['asm_domains_verified'] == 0 and summary['singleis_reapplied'] is False,
                    'Fresh matrix did not distinguish the old consumer binding')
        else:
            require(set_before and before['p_object_id'] == value['candidate_before']['object_id'] and
                    after['p_object_id'] == value['candidate_after_ensure']['object_id'] and
                    summary['matched'] == summary['invalidated'] == summary['asm_domains_verified'] == 1 and
                    summary['unassociated'] == summary['operators_unset'] == 0 and summary['singleis_reapplied'] is True,
                    'Associated warm graph change lacks actual shared direct-PC invalidation/domain witness')
    return {'preflight_calls': witness['preflight_calls'], 'commit_calls': witness['commit_calls'],
            'summary': summary, 'domain_contents_unchanged': True, 'singleis_scope': 'approved setter acknowledgement, not a getter observation'}


def check_multiple_unset_asms(witness):
    require(witness.get('distinct_second_consumer') is True and witness.get('requested_consumers') == 2 and
            witness.get('second_domain_snapshot_error') == 0 and
            witness.get('second_before_domains') == witness.get('second_after_domains'),
            'Missing precise second-ASM no-mutation witness')
    first, second = witness['before_domains'], witness['second_before_domains']
    require(first == witness['after_domains'] and not check_domains(first, 0, 1) and not check_domains(second, 0, 1) and
            first['pc_object_id'] != second['pc_object_id'],
            'Multiple-ASM rejection did not use two distinct actually unset consumers')
    return {'distinct_unset_asm_consumers': 2, 'second_consumer_unchanged': True}


def check_lifetime_files(directory, ranks):
    expected = []
    for rank, value in enumerate(ranks):
        calls = [(index + 1, case['name'], role, case[role]['solve']['reference_lifetime_phases'])
                 for index, case in enumerate(value['cases']) for role in ('reference', 'candidate')]
        calls += [(8, 'reference_changed_equal_cardinality_graph', 'reference',
                   value['reference_real_graph_change']['solve']['reference_lifetime_phases'])]
        for callback, name, role, phases in calls:
            for phase in phases:
                path = Path(directory) / ('lifetime-r%06d-c%03d-%s-%s.json' % (rank, callback, role, phase['phase']))
                item = read(path)
                require(item.get('schema_version') == 1 and item.get('kind') == 'rc_graph_lifecycle_phase_checkpoint' and
                        item.get('rank') == rank and item.get('ranks') == len(ranks) and item.get('callback') == callback and
                        item.get('case') == name and item.get('role') == role and item.get('phase') == phase['phase'] and
                        item.get('scope') == 'public-reference-lifetime-observation-only' and item.get('payload') == phase,
                        'Exclusive lifetime checkpoint disagrees with the final actual phase record')
                expected.append(path)
    require(sorted(Path(directory).glob('lifetime-*.json')) == sorted(expected), 'Missing, duplicate or unexpected lifetime checkpoint')
    return [fp(p) for p in sorted(expected)]


def check_final_cleanup_files(directory, ranks):
    pins = []
    for rank, value in enumerate(ranks):
        records = {}
        for phase in ('before-final-destroy', 'after-mat-destroy', 'after-mat-ksp-destroy'):
            path = Path(directory) / ('checkpoint-r%06d-c009-%s.json' % (rank, phase))
            record = read(path)
            require(record.get('schema_version') == 1 and record.get('kind') == 'rc_graph_lifecycle_checkpoint' and
                    record.get('rank') == rank and record.get('ranks') == len(ranks) and record.get('callback') == 9 and
                    record.get('case') == 'final_cleanup' and record.get('phase') == phase,
                    'Missing actual final Mat/KSP cleanup checkpoint')
            records[phase] = record['payload']; pins.append(fp(path))
        for role in ('reference', 'candidate'):
            check_snapshot(records['before-final-destroy'][role], rank, len(ranks), role)
            final = records['after-mat-ksp-destroy']
            require(final[role + '_refs'] == final[role + '_creation_baseline'] == value[role + '_baseline_refs'] == value[role + '_final_refs'],
                    'Actual Mat/KSP destruction did not return public references to the creation baseline')
            intermediate = records['after-mat-destroy'][role + '_refs']
            require(len(intermediate) == 6 and all(type(n) is int and n >= base for n, base in zip(intermediate, value[role + '_baseline_refs'])),
                    'Malformed intermediate Mat-destroy ownership observation')
    return pins


def check_products(directory, expected_ranks):
    paths = sorted(Path(directory).glob('rank-*.json'))
    require(len(paths) == expected_ranks, 'Rank result count differs from requested actual layout')
    ranks = [read(p) for p in paths]
    require([r.get('rank') for r in ranks] == list(range(expected_ranks)) and
            all(r.get('ranks') == expected_ranks and r.get('global_size') == 6 and r.get('passed') is True and
                r.get('scope') == SCOPE and r.get('kind') == 'rc_graph_lifecycle_rank' for r in ranks), 'Incomplete/unknown rank result')
    require(all(r.get('reference_extraction_policy') == REFERENCE_POLICY for r in ranks),
            'A legacy unhinted reference result cannot be promoted into the matched-extraction scope')
    pattern, previous = base_pattern(), None
    previous_submatrices = {(rank, role): None for rank in range(expected_ranks) for role in ('reference', 'candidate')}
    summaries = []
    for index, (name, tangents, variant, fresh) in enumerate(CASES):
        require(all(len(r['cases']) == len(CASES) for r in ranks), 'Case count mismatch')
        items = [r['cases'][index] for r in ranks]
        require(all((v['name'], tuple(v['tangents']), v['variant'], v['fresh']) == (name, tangents, variant, fresh) for v in items), 'Case parameters changed')
        if fresh:
            pattern = base_pattern()
        before_pattern = set(pattern)
        pattern = add_pattern(pattern, tangents)
        pattern_changed = pattern != before_pattern
        symbolic_required = previous is None or fresh or pattern != previous
        summary = check_case(items, expected_ranks, pattern, tangents, variant, symbolic_required)
        handlers, reference_lifetimes, submatrix_transitions = [], [], []
        closed = closed_matrix(tangents, variant)
        expected_submatrix = {(row, col): closed[row][col] for row, col in pattern}
        for rank, item in enumerate(items):
            before, after = item['candidate_before'], item['candidate_after_ensure']
            check_snapshot(before, rank, expected_ranks, 'candidate'); check_snapshot(after, rank, expected_ranks, 'candidate')
            reference_delta = check_ensure_references(before, after, pattern_changed)
            old = {(r['row'], c): v for r in before['rows'] for c, v in zip(r['columns'], r['values'])}
            new = {(r['row'], c): v for r in after['rows'] for c, v in zip(r['columns'], r['values'])}
            require(set(old) <= set(new) and all(bits_equal(v, new[k]) for k, v in old.items()) and
                    all(bits_equal(new[k], 0.) for k in set(new) - set(old)), 'Ensure changed existing numbers or added nonzero values')
            handler = check_handler(item, rank, expected_ranks, pattern_changed, fresh)
            handler['reference_delta_check'] = reference_delta
            handlers.append(handler)
            reference_lifetimes.append({role: check_solver_lifetime(item[role], rank, expected_ranks, role, expected_submatrix)
                                        for role in ('reference', 'candidate')})
            transitions = {}
            for role in ('reference', 'candidate'):
                phases = item[role]['solve']['reference_lifetime_phases']
                current = phases[3]['subdomain_operators']['operator_p']
                transitions[role] = check_submatrix_transition(previous_submatrices[rank, role], current)
                previous_submatrices[rank, role] = phases[4]['subdomain_operators']['operator_p']
            submatrix_transitions.append(transitions)
        summary['shared_handler_per_rank'] = handlers
        summary['public_reference_lifetime_per_rank'] = reference_lifetimes
        summary['public_submatrix_state_transitions_per_rank'] = submatrix_transitions
        summaries.append(dict(summary, name=name, symbolic_required=symbolic_required))
        previous = set(pattern)
    for rank in ranks:
        require(rank['candidate_real_graph_change_policy'] == 'strict-reject-before-mutation', 'Unsupported graph removal was silently accepted')
        require(rank['reference_baseline_refs'] == rank['reference_final_refs'] and rank['candidate_baseline_refs'] == rank['candidate_final_refs'], 'Post-cleanup public metadata reference leak')
        negatives = rank['negatives']
        require([v['name'] for v in negatives] == list(NEGATIVES), 'Missing or duplicate precise negatives')
        for value in negatives:
            require(value['passed'] is True and value['unchanged'] is True and value['before'] == value['after'] and
                    value['error_code'] == value['expected_error_code'] == 56 and value['required_token'] == NEGATIVES[value['name']] and
                    value['required_token'] in value['message'], 'Wrong/unknown negative failure or rejected-input mutation')
            require(value['before']['private_options_present'] is (value['name'] == 'private_options'), 'Private-options negative was not actually exercised')
            if value['name'] == 'unregistered_state_collision':
                require(value['matrix_communicator_size'] == 1 and value['before']['nonzero_state'] == 2 and value['after']['nonzero_state'] == 2 and
                        value['before']['first'] == 0 and value['before']['last'] == 6,
                        'The old measured 2-to-2 refusal fixture must be the explicit per-worker SELF SeqAIJ test')
                check_snapshot(value['before'], 0, 1, 'candidate')
            elif value['name'].startswith('unknown_consumer_') or value['name'].startswith('consumer_') or value['name'] == 'multiple_asm_unset':
                require(value['matrix_communicator_size'] == 1 and value['pattern_changed'] is False and value['factor_counts_error'] == 0 and
                        len(value['factor_counts_before']) == 2 and value['factor_counts_before'] == value['factor_counts_after'] and
                        value['pc_setup_count_error'] == 0 and value['pc_setup_count_before'] >= 0 and
                        value['pc_setup_count_before'] == value['pc_setup_count_after'],
                        'Unsupported consumer was not the explicit SELF fixture or performed factor work')
                check_snapshot(value['before'], 0, 1, 'candidate')
                witness = value['pattern_handler']
                require(witness['registered'] is True and witness['name'] == 'direct_cpu_aij_pattern_change_v1' and
                        witness['preflight_calls'] == 1 and witness['commit_calls'] == 0 and
                        witness['plan_cleanup_error'] == witness['domain_snapshot_error'] == 0 and
                        witness['before_domains'] == witness['after_domains'], 'Unsupported consumer escaped exact Prepare refusal/cleanup/no-mutation')
                consumer = witness['before_domains']
                if value['name'] == 'multiple_asm_unset':
                    check_multiple_unset_asms(witness)
                elif value['name'].startswith('unknown_consumer_'):
                    has_operators = value['name'].endswith('unassociated')
                    require(consumer['pc_type'] == 'shell' and consumer['has_a'] is consumer['has_p'] is has_operators and
                            (not has_operators or consumer['p_object_id'] != value['before']['object_id']),
                            'Unknown unset/unassociated consumer condition was not actually present')
                elif value['name'] == 'consumer_multi_domain':
                    require(consumer['pc_type'] == 'asm' and consumer['has_a'] and consumer['has_p'] and
                            consumer['local_subdomains'] == 2 and consumer['restrict'] is True and
                            consumer['domains'] == [{'outer': [0, 1, 2], 'inner': [0, 1, 2]}, {'outer': [3, 4, 5], 'inner': [3, 4, 5]}],
                            'Multi-domain unsupported condition was not actually present')
                else:
                    require(consumer['pc_type'] == 'ilu' and consumer['has_a'] and consumer['has_p'] and
                            consumer['p_object_id'] == value['before']['object_id'] and
                            consumer['reuse_preconditioner'] is (value['name'] == 'consumer_reuse_true') and
                            consumer['factor_inplace'] is (value['name'] == 'consumer_factor_inplace'),
                            'Reuse/in-place unsupported factor flag was not actually enabled')
                if value['name'] != 'multiple_asm_unset':
                    require(witness.get('distinct_second_consumer') is False and witness.get('second_domain_snapshot_error') == 0 and
                            witness.get('second_before_domains') is None and witness.get('second_after_domains') is None,
                            'A single-consumer negative added an unreviewed second consumer')
            else:
                require(value['matrix_communicator_size'] == expected_ranks, 'Negative matrix communicator changed')
    # Reference alone supports this nonmonotone path. Check its real changed
    # equal-cardinality graph and actual symbolic refresh; candidate is refused.
    changed = add_pattern(base_pattern(), (0., .125))
    ref_items = [{'reference': r['reference_real_graph_change']} for r in ranks]
    combine_matrix(ref_items, 'reference', changed, closed_matrix((0., .125), 2), expected_ranks)
    closed = closed_matrix((0., .125), 2)
    expected_submatrix = {(row, col): closed[row][col] for row, col in changed}
    final_submatrix_transitions = []
    for rank, item in enumerate(ref_items):
        factor_counts(item['reference']['solve'], True)
        check_solver_lifetime(item['reference'], rank, expected_ranks, 'reference', expected_submatrix)
        current = item['reference']['solve']['reference_lifetime_phases'][3]['subdomain_operators']['operator_p']
        final_submatrix_transitions.append(check_submatrix_transition(previous_submatrices[rank, 'reference'], current))
    require(len(changed) == len(previous) and changed != previous, 'Graph-history fixture is not equal-cardinality/different-column')
    lifetime_files = check_lifetime_files(directory, ranks)
    cleanup_files = check_final_cleanup_files(directory, ranks)
    return {'schema_version': 1, 'kind': 'rc_graph_lifecycle_independent_check', 'passed': True, 'scope': SCOPE,
            'ranks': expected_ranks, 'actual_empty_rank': expected_ranks == 4 and ranks[3]['first'] == ranks[3]['last'],
            'rank_files': [fp(p) for p in paths], 'cases': summaries, 'precise_negatives_per_rank': list(NEGATIVES),
            'reference_equal_cardinality_changed_graph_symbolic_refresh': True,
            'registered_shared_handler_preflight_commit_and_deduplicated_consumer_witness': True,
            'reference_extraction_policy': REFERENCE_POLICY,
            'same_original_symbolic_numeric_factor_requirements': True,
            'public_submatrix_full_stored_rows_checked': True,
            'final_reference_submatrix_state_transitions': final_submatrix_transitions,
            'public_reference_lifetime_phase_checkpoints': lifetime_files,
            'actual_final_mat_ksp_cleanup_checkpoints': cleanup_files,
            'ensure_reference_policy': 'nochange-exact; changed-only-distinct-row-and-column-layout-slots-delta-zero-or-one',
            'public_symmetry_known_semantics_and_eternal_preserved': True,
            'intermediate_post_setup_refs_are_not_assumed_to_be_creation_baseline': True,
            'candidate_external_graph_removal': 'explicitly unsupported and rejected without mutation',
            'public_reference_counts_returned_to_baseline': True,
            'stored_graph_including_explicit_zeros': True, 'pde_or_constraint_qualified': False, 'performance_qualified': False}


def unpack_history(words):
    require(isinstance(words, list) and len(words) == 13 and words[0] == 1 and
            all(type(n) is int and 0 <= n <= 65535 for n in words[1:]), 'Unknown checkpoint history format')
    def integer(offset):
        return sum(words[offset + i] << (16 * i) for i in range(4))
    owner, last, maximum = integer(1), integer(5), integer(9)
    require(maximum >= last, 'Malformed public history maximum')
    return {'owner_object_id': owner, 'last_nonzero_state': last, 'maximum_nonzero_state': maximum}


def refusal_record(text):
    lines = [line for line in text.splitlines() if line.startswith('BENCH rc_graph_state_refusal ')]
    require(len(lines) == 1, 'Need exactly one pinned candidate state-refusal record')
    fields = dict(re.findall(r'([A-Za-z_][A-Za-z_0-9]*)=([^\s]+)', lines[0]))
    require(fields.get('matrix') == 'candidate' and fields.get('reason') == 'RC_GRAPH_STATE_NOT_NEWER', 'Unknown refusal role/token')
    required = ('callback', 'before_nz_min', 'before_nz_max', 'replacement_nz_min', 'replacement_nz_max',
                'history_max_min', 'history_max_max', 'guard_unchanged', 'numeric_insert_started')
    require(all(re.fullmatch(r'-?\d+', fields.get(key, '')) for key in required), 'Missing/noninteger state-refusal fields')
    result = {key: int(fields[key]) for key in required}
    require(result['callback'] == 2 and result['guard_unchanged'] == 1 and result['numeric_insert_started'] == 0,
            'State diagnostic moved the accepted numerical path or refusal point')
    for name in ('before_nz', 'replacement_nz', 'history_max'):
        require(result[name + '_min'] == result[name + '_max'] and result[name + '_min'] >= 0,
                'P1 diagnostic requires exact nonnegative single-rank state values')
    require(result['replacement_nz_min'] <= max(result['before_nz_min'], result['history_max_min']), 'Printed states do not satisfy the unchanged refusal predicate')
    result.update(raw_line=lines[0], matrix=fields['matrix'], reason=fields['reason'])
    return result


def state_partial(directory, text):
    paths = sorted(Path(directory).glob('checkpoint-*.json'))
    expected = {(1, 'before-ensure'), (1, 'after-ensure'), (1, 'case-completed'), (2, 'before-ensure'), (2, 'ensure-failed')}
    checkpoints = {}
    require(len(paths) == len(expected), 'Incomplete or unexpected diagnostic checkpoints')
    for path in paths:
        value = read(path)
        require(value.get('kind') == 'rc_graph_lifecycle_checkpoint' and value.get('schema_version') == 1 and
                value.get('scope') == 'partial-diagnostic-evidence-only' and value.get('rank') == 0 and value.get('ranks') == 1,
                'Unknown partial checkpoint schema/layout')
        key = value['callback'], value['phase']
        require(key in expected and key not in checkpoints and value['case'] == CASES[key[0] - 1][0], 'Wrong checkpoint phase/case or duplicate')
        checkpoints[key] = value['payload']
    completed = checkpoints[1, 'case-completed']
    require((completed['name'], tuple(completed['tangents']), completed['variant'], completed['fresh']) == CASES[0], 'Completed partial callback changed its fixed mathematical parameters')
    case0 = check_case([completed], 1, base_pattern(), (0., 0.), 0, True)
    before_call = checkpoints[2, 'before-ensure']
    failed = checkpoints[2, 'ensure-failed']
    before, after = failed['before'], failed['after']
    check_snapshot(before, 0, 1, 'candidate'); check_snapshot(after, 0, 1, 'candidate')
    require(failed['error_code'] == 56 and 'RC_GRAPH_STATE_NOT_NEWER' in failed['message'] and
            failed['after_snapshot_error'] == 0 and failed['factor_counts_error'] == 0 and failed['original_failure_preserved'] is True,
            'Failure checkpoint does not preserve the precise original error')
    require(before == after and before == before_call['matrix'] and failed['completed_cases_before_failure'] == 1,
            'Refused Ensure mutated the public matrix/metadata or changed callback sequence')
    require(failed['factor_counts_before'] == failed['factor_counts_after'] == before_call['factor_event_counts'],
            'Refusal unexpectedly entered symbolic/numeric PC setup')
    observed_previous = before_call['previous_operator_observed_after_solve']
    check_snapshot(observed_previous, 0, 1, 'candidate')
    require(observed_previous == failed['previous_operator_observed_after_solve'] and before_call['pc_internal_cached_state'] is None,
            'Public operator observation must not be presented as private PC cache state')
    require(observed_previous['object_id'] == before['object_id'] and observed_previous['nonzero_state'] == before['nonzero_state'],
            'Unexpected graph change before the controlled activation callback')
    history = unpack_history(before['history_words'])
    diagnostic = refusal_record(text)
    require(history['owner_object_id'] == before['object_id'] and history['last_nonzero_state'] == before['nonzero_state'] and
            diagnostic['before_nz_min'] == before['nonzero_state'] and diagnostic['history_max_min'] == history['maximum_nonzero_state'],
            'Candidate diagnostic disagrees with independently read public operator/history values')
    require(not list(Path(directory).glob('rank-*.json')), 'A failed diagnostic cannot publish successful terminal rank results')
    return {'schema_version': 1, 'kind': 'rc_graph_state_refusal_partial_check', 'evidence_complete': True,
            'expected_original_failure_observed': True, 'original_run_passed': False, 'generic_lifecycle_qualified': False,
            'pde_or_constraint_qualified': False, 'performance_qualified': False, 'checkpoints': [fp(p) for p in paths],
            'completed_callback1_independent_check': case0, 'refusal': diagnostic, 'public_history': history,
            'before_refusal': before, 'previous_operator_observed_after_solve': observed_previous,
            'pc_internal_cached_state': None, 'pc_scope': 'No private PC cache read; factor events and public operator observations are separate evidence',
            'refused_matrix_metadata_refs_and_values_unchanged': True, 'factor_events_during_refusal': [0, 0]}


def run_plan(args):
    require(fp(args.plan)['sha256'] == args.plan_sha256, 'Plan SHA mismatch')
    planned = read(args.plan)
    require(planned.get('kind') == 'rc_graph_lifecycle_plan' and planned.get('scope') == SCOPE and planned.get('mode') == 'plan-only', 'Unknown plan')
    require(planned['ranks'] in (1, 2, 4) and 0 < planned['timeout_seconds'] <= 600, 'Changed small run contract')
    expected_policy = REFERENCE_POLICY if planned.get('purpose') == 'full-lifecycle' else 'legacy-unhinted-reference'
    require(planned.get('reference_extraction_policy') == expected_policy and
            planned['argv'][-2:] == ['-rc_lifecycle_reference_singleis', 'true' if planned.get('purpose') == 'full-lifecycle' else 'false'],
            'Missing explicit reference extraction-policy argv and identity')
    directory = controlled_path(planned['run_output'])
    require(not directory.exists(), 'Refusing to reuse any run directory')
    for pin in planned['pins']:
        check_pin(pin)
    built, build_pin = driver_identity(Path(planned['driver']['path']))
    require(same(build_pin, planned['build_receipt']) and entry.git_state(ROOT) == planned['source'], 'Plan/build/source identity mismatch')
    directory.mkdir(parents=True, exist_ok=False)
    products = directory / 'products'; products.mkdir()
    launch = directory / 'launch'; launch.mkdir()
    environment = os.environ.copy()
    environment['NS_EXO_PLATFORM_ENV'] = planned['platform_env']['path']
    environment['DDCONF_RUN_DIR'] = str(launch)
    require(planned.get('runtime_environment') == {'UCX_TLS': 'tcp,sm,self', 'OMP_NUM_THREADS': '1', 'OPENBLAS_NUM_THREADS': '1', 'MKL_NUM_THREADS': '1'} and
            planned.get('expected_actual_nodes') == 1, 'Changed small diagnostic runtime contract')
    environment.update(planned['runtime_environment'])
    execution = owned_command(planned['argv'], ROOT, directory / 'process.log', planned['timeout_seconds'], environment)
    result = {'schema_version': 1, 'kind': 'rc_graph_lifecycle_run', 'passed': False, 'scope': SCOPE,
              'purpose': planned.get('purpose', 'full-lifecycle'), 'reference_extraction_policy': expected_policy,
              'plan': fp(args.plan), 'execution': execution, 'performance_qualified': False}
    try:
        if planned.get('purpose') == 'state-refusal':
            require(planned['ranks'] == 1 and not execution['passed'] and execution['exit_code'] != 0, 'State diagnostic must preserve the original nonzero exit')
            partial = state_partial(products, (directory / 'process.log').read_text(encoding='utf-8', errors='replace'))
            save(directory / 'partial-check.json', partial)
            result['partial_check'] = fp(directory / 'partial-check.json')
            result['expected_original_failure_observed'] = partial['expected_original_failure_observed']
            raise ValueError('Original RC_GRAPH_STATE_NOT_NEWER failure retained; diagnostic evidence cannot qualify the lifecycle or turn exit into success')
        evidence_path = launch / 'launch-evidence.json'
        evidence = read(evidence_path)
        require(execution['passed'] and evidence.get('passed') is True and evidence.get('status') == 'passed' and
                evidence.get('actual_ranks') == planned['ranks'] and isinstance(evidence.get('hosts'), list) and evidence['hosts'], 'Launch/exit/layout evidence did not pass')
        rank_records = evidence.get('rank_records', [])
        require(len(evidence['hosts']) == 1 and len(rank_records) == planned['ranks'] and
                sorted(r.get('rank', -1) for r in rank_records) == list(range(planned['ranks'])) and
                all(r.get('host') == evidence['hosts'][0] and r.get('transport_environment', {}).get('values', {}).get('UCX_TLS') == 'tcp,sm,self' for r in rank_records),
                'Observed rank/node/TCP environment differs from the fixed numerical diagnostic plan')
        require(all(same(evidence.get('dependency', {}).get(k, {}), built['dependencies'][k]) for k in PETSC_KEYS), 'Actual child PETSc dependency differs from standalone build')
        require(evidence['dependency']['actual_libpetsc']['resolved_path'] == built['dependencies']['actual_libpetsc']['resolved_path'], 'Actual child PETSc path mismatch')
        checked = check_products(products, planned['ranks'])
        save(directory / 'independent-check.json', checked)
        for pin in planned['pins']:
            check_pin(pin)
        driver_identity(Path(planned['driver']['path']))
        require(entry.git_state(ROOT) == planned['source'], 'Source changed during the diagnostic')
        result.update(passed=True, launch_evidence=fp(evidence_path), independent_check=fp(directory / 'independent-check.json'))
    except Exception as exc:
        result['error'] = type(exc).__name__ + ': ' + str(exc)
    finally:
        try:
            for pin in planned['pins']:
                check_pin(pin)
            _, post_build_pin = driver_identity(Path(planned['driver']['path']))
            post_source = entry.git_state(ROOT)
            require(post_source == planned['source'] and same(post_build_pin, planned['build_receipt']), 'Source/build identity changed after execution')
            result['post_run_identity'] = {'all_planned_pins_unchanged': True, 'source': post_source, 'build_receipt': post_build_pin}
        except Exception as exc:
            result['post_run_identity'] = {'all_planned_pins_unchanged': False, 'error': type(exc).__name__ + ': ' + str(exc)}
            result['passed'] = False
        result['checkpoint_files'] = [fp(p) for p in sorted(products.glob('checkpoint-*.json'))]
        result['lifetime_checkpoint_files'] = [fp(p) for p in sorted(products.glob('lifetime-*.json'))]
    save(directory / 'result.json', result)
    return result


def parse_arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    command = sub.add_parser('build')
    command.add_argument('--candidate-root', type=Path, required=True)
    command.add_argument('--candidate-commit', required=True)
    command.add_argument('--candidate-header-sha256', required=True)
    command.add_argument('--pc-pattern-header-sha256', help='Exact shared fine_pattern_pc.hxx identity; required for new positive registered-handler plans')
    command.add_argument('--output', type=Path, required=True)
    command.add_argument('--timeout', type=int, default=180)
    command = sub.add_parser('plan')
    command.add_argument('--driver', type=Path, required=True)
    command.add_argument('--platform', choices=['szcs', 'dawn'], required=True)
    command.add_argument('--platform-env', type=Path, required=True)
    command.add_argument('--ranks', type=int, choices=[1, 2, 4], required=True)
    command.add_argument('--run-output', type=Path, required=True)
    command.add_argument('--output', type=Path, required=True)
    command.add_argument('--timeout', type=int, default=180)
    command.add_argument('--purpose', choices=['full-lifecycle', 'state-refusal'], default='full-lifecycle')
    command = sub.add_parser('run')
    command.add_argument('--plan', type=Path, required=True)
    command.add_argument('--plan-sha256', required=True)
    command = sub.add_parser('check')
    command.add_argument('--products', type=Path, required=True)
    command.add_argument('--ranks', type=int, choices=[1, 2, 4], required=True)
    command.add_argument('--output', type=Path, required=True)
    return parser.parse_args(argv)


def main(argv=None):
    args = parse_arguments(argv)
    try:
        if args.action == 'build':
            result = build(args)
        elif args.action == 'plan':
            result = plan(args)
        elif args.action == 'run':
            result = run_plan(args)
        else:
            result = check_products(args.products, args.ranks)
            save(args.output, result)
        print(json.dumps({'kind': result['kind'], 'passed': result.get('passed'), 'action': args.action}))
        return 0 if result.get('passed', args.action == 'plan') else 1
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as exc:
        print('rc-graph-lifecycle: ' + type(exc).__name__ + ': ' + str(exc), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
