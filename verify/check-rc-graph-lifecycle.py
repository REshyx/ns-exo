#!/usr/bin/env python3
"""Bounded oracle/contract checks. No PETSc, compiler, MPI or scheduler calls."""
import copy
import importlib.util
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'experiments/ddconf'))
spec = importlib.util.spec_from_file_location('rc_graph_lifecycle', ROOT / 'experiments/ddconf/rc_graph_lifecycle.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)

assertions = 0


def check(value):
    global assertions
    assert value
    assertions += 1


def rejected(function, fragment):
    global assertions
    try:
        function()
    except ValueError as exc:
        assert fragment in str(exc), (fragment, str(exc))
        assertions += 1
    else:
        raise AssertionError('Invalid evidence was accepted')


# Fixed literal values exercise a closed matrix independent of the reference
# insertion code. The two different outlet graphs have equal cardinality.
matrix = probe.closed_matrix((.5, .25), 1)
check(matrix[0] == [9.0625, -.25, .875, 0., -.5, .25])
check(matrix[2] == [.875, -.25, 12.75, -.25, -1., -.5])
check(matrix[5] == [.25, 0., -.5, 0., -.25, 14.5])
base = probe.base_pattern()
a = probe.add_pattern(base, (.5, 0.))
b = probe.add_pattern(base, (0., .5))
both = probe.add_pattern(a, (0., .5))
check(len(base) == 16 and len(a) == len(b) == 22 and len(both) == 26)
check(a != b and (0, 4) in a - b and (0, 5) in b - a)
check(probe.add_pattern(both, (0., 0.)) == both)
check(probe.layout(4) == [(0, 2), (2, 4), (4, 6), (6, 6)])
check(probe.bits_equal(0., 0.) and not probe.bits_equal(-0., 0.))
check(not probe.bits_equal(float('nan'), 0.))

words = [1, 0xBA98, 0xFEDC, 0x5678, 0x1234, 2, 0, 1, 0, 3, 0, 1, 0]
history = probe.unpack_history(words)
check(history == {'owner_object_id': 0x12345678FEDCBA98, 'last_nonzero_state': 0x100000002, 'maximum_nonzero_state': 0x100000003})
rejected(lambda: probe.unpack_history([2] + words[1:]), 'Unknown')
rejected(lambda: probe.unpack_history([1, 65536] + words[2:]), 'Unknown')
rejected(lambda: probe.unpack_history(words[:9] + [1, 0, 0, 0]), 'maximum')
line = ('BENCH rc_graph_state_refusal callback=2 matrix=candidate reason=RC_GRAPH_STATE_NOT_NEWER '
        'before_nz_min=17 before_nz_max=17 replacement_nz_min=1 replacement_nz_max=1 '
        'history_max_min=17 history_max_max=17 guard_unchanged=1 numeric_insert_started=0')
check(probe.refusal_record(line)['replacement_nz_min'] == 1)
rejected(lambda: probe.refusal_record(line + '\n' + line), 'exactly one')
rejected(lambda: probe.refusal_record(line.replace('guard_unchanged=1', 'guard_unchanged=0')), 'refusal point')
rejected(lambda: probe.refusal_record(line.replace('matrix=candidate', 'matrix=reference')), 'role')
rejected(lambda: probe.refusal_record(line.replace('before_nz_max=17', 'before_nz_max=18')), 'single-rank')
rejected(lambda: probe.refusal_record(line.replace('replacement_nz_min=1 replacement_nz_max=1', 'replacement_nz_min=18 replacement_nz_max=18')), 'predicate')
rejected(lambda: probe.refusal_record(line.replace('history_max_min=17 ', '')), 'Missing')

factor = {'factor_events_before': [7, 11], 'factor_events_after_setup': [7, 11],
          'factor_events_after_solve': [8, 12], 'symbolic_event': 'MatILUFactorSym',
          'numeric_event': 'MatLUFactorNum', 'sub_ksp_type': 'preonly',
          'sub_pc_type': 'ilu', 'sub_factor_solver': 'petsc', 'sub_factor_levels': 0,
          'sub_reuse_preconditioner': False, 'sub_factor_inplace': False}
check(probe.factor_counts(factor, True) == [1, 1])
same = dict(factor, factor_events_after_solve=[7, 12])
check(probe.factor_counts(same, False) == [0, 1])
rejected(lambda: probe.factor_counts(same, True), 'symbolic')
rejected(lambda: probe.factor_counts(factor, False), 'symbolic')
rejected(lambda: probe.factor_counts(dict(factor, factor_events_after_solve=[8, 11]), True), 'numeric')
rejected(lambda: probe.factor_counts(dict(factor, factor_events_after_setup=[6, 11]), True), 'regressed')
rejected(lambda: probe.factor_counts(dict(factor, symbolic_event='guessed-symbolic'), True), 'contract')

snapshot = {'metadata_exact': True, 'first': 6, 'last': 6, 'fixed_block_sizes': [2, 2],
            'variable_block_sizes': [], 'vector_type': 'standard', 'name': 'candidate',
            'prefix': 'candidate_', 'mat_type': 'mpiaij', 'metadata_refs': [2] * 6, 'rows': []}
snapshot.update(private_options_present=False, private_options_address=0)
snapshot['object_reference_count'] = 3
snapshot.update(object_id=10, object_state=20, nonzero_state=2, mapping_objects_distinct=True,
                mapping_object_ids=[101, 102], mapping_addresses=[1001, 1002], layout_addresses=[2001, 2002])
snapshot['symmetry_metadata'] = {key: {'known': False, 'value': None} for key in probe.SYMMETRY_PROPERTIES}
snapshot['symmetry_metadata']['eternal'] = False
probe.check_snapshot(snapshot, 3, 4, 'candidate'); assertions += 1
rejected(lambda: probe.check_snapshot(dict(snapshot, first=5), 3, 4, 'candidate'), 'ownership')
rejected(lambda: probe.check_snapshot(dict(snapshot, metadata_refs=[2] * 5), 3, 4, 'candidate'), 'references')
rejected(lambda: probe.check_snapshot(dict(snapshot, variable_block_sizes=[2]), 3, 4, 'candidate'), 'blocks')
rejected(lambda: probe.check_snapshot(dict(snapshot, mat_type='aijcusparse'), 3, 4, 'candidate'), 'matrix type')
nonempty = dict(snapshot, first=0, last=2, variable_block_sizes=[2], rows=[
    {'row': 0, 'columns': [0, 1], 'values': [8., -.25]},
    {'row': 1, 'columns': [0, 1], 'values': [-.25, 9.]}])
probe.check_snapshot(nonempty, 0, 4, 'candidate'); assertions += 1
bad = copy.deepcopy(nonempty); bad['rows'][0]['columns'] = [0, 0]
rejected(lambda: probe.check_snapshot(bad, 0, 4, 'candidate'), 'columns')
bad = copy.deepcopy(nonempty); bad['rows'][0]['values'][0] = float('inf')
rejected(lambda: probe.check_snapshot(bad, 0, 4, 'candidate'), 'Nonfinite')
bad = copy.deepcopy(nonempty); bad['symmetry_metadata']['symmetric']['value'] = False
rejected(lambda: probe.check_snapshot(bad, 0, 4, 'candidate'), 'known false')
bad = copy.deepcopy(nonempty); bad['mapping_object_ids'][1] = bad['mapping_object_ids'][0]
rejected(lambda: probe.check_snapshot(bad, 0, 4, 'candidate'), 'distinct public mapping')
changed = copy.deepcopy(nonempty); changed['metadata_refs'][1:3] = [3, 3]
check(probe.check_ensure_references(nonempty, changed, True)['metadata_ref_deltas'] == [0, 1, 1, 0, 0, 0])
check(probe.check_ensure_references(nonempty, copy.deepcopy(nonempty), False)['metadata_ref_deltas'] == [0] * 6)
rejected(lambda: probe.check_ensure_references(nonempty, changed, False), 'ownership window')
for slot, delta in [(0, 1), (1, 2), (2, -1), (3, 1), (4, 1), (5, 1)]:
    bad = copy.deepcopy(nonempty); bad['metadata_refs'][slot] += delta
    rejected(lambda: probe.check_ensure_references(nonempty, bad, True), 'ownership window')
bad = copy.deepcopy(nonempty); bad['object_reference_count'] += 1
rejected(lambda: probe.check_ensure_references(nonempty, bad, True), 'Mat reference')
bad = copy.deepcopy(nonempty); bad['mapping_object_ids'][0] += 50
rejected(lambda: probe.check_ensure_references(nonempty, bad, True), 'mapping identities')
bad = copy.deepcopy(nonempty); bad['symmetry_metadata']['symmetric'] = {'known': True, 'value': False}
rejected(lambda: probe.check_ensure_references(nonempty, bad, True), 'known-symmetry classification')
bad = copy.deepcopy(nonempty); bad['symmetry_metadata']['eternal'] = True
rejected(lambda: probe.check_ensure_references(nonempty, bad, True), 'eternal-symmetry')

public_rhs = {'object_id': 50, 'object_reference_count': 2, 'layout_address': 2001,
              'mapping_object_id': 101, 'mapping_address': 1001,
              'shares_matrix_row_layout': True, 'shares_matrix_column_layout': False}
public_solution = dict(public_rhs, object_id=51, layout_address=2002, mapping_object_id=102, mapping_address=1002,
                       shares_matrix_row_layout=False, shares_matrix_column_layout=True)
lifetime_solve = copy.deepcopy(factor)
full_operator = {'object_id': 71, 'object_state': 3, 'nonzero_state': 2, 'mat_type': 'seqaij',
                 'size': [6, 6], 'first': 0, 'last': 6,
                 'rows': [{'row': row, 'columns': [c for r, c in sorted(base) if r == row],
                           'values': [probe.closed_matrix((0., 0.), 0)[row][c] for r, c in sorted(base) if r == row]}
                          for row in range(6)]}
subdomain = {'pc_type': 'asm', 'parent_a_set': True, 'parent_p_set': True,
             'get_sub_ksp_error': 0, 'get_sub_ksp_message': '', 'first_local_requested': False,
             'subksp_array_present': True, 'status': 'materialized', 'local_subdomains': 1,
             'subksp_object_id': 30, 'sub_a_set': True, 'sub_p_set': True,
             'operator_a': copy.deepcopy(full_operator), 'operator_p': copy.deepcopy(full_operator)}
cold_null = {'pc_type': 'asm', 'parent_a_set': False, 'parent_p_set': False,
             'get_sub_ksp_error': 0, 'get_sub_ksp_message': '', 'first_local_requested': False,
             'subksp_array_present': False, 'status': 'not-materialized-null', 'local_subdomains': 1,
             'operator_a': None, 'operator_p': None}
lifetime_solve.update(reference_extraction_policy=probe.REFERENCE_POLICY, reference_singleis_setter_accepted=False)
lifetime_solve['reference_lifetime_phases'] = [
    {'phase': phase, 'matrix': copy.deepcopy(nonempty), 'local_work_vectors_alive': index not in (0, 5),
     'factor_event_counts': ([7, 11] if index < 4 else [8, 12]),
     'reference_singleis_setter_accepted': False,
     'subdomain_operators': copy.deepcopy(cold_null if index < 3 else subdomain),
     'ksp_public_rhs': None if index < 4 else copy.deepcopy(public_rhs),
     'ksp_public_solution': None if index < 4 else copy.deepcopy(public_solution)}
    for index, phase in enumerate(probe.LIFETIME_PHASES)]
lifetime = {'matrix': nonempty, 'solve': lifetime_solve}
check(probe.check_solver_lifetime(lifetime, 0, 4, 'candidate')['phases'] == list(probe.LIFETIME_PHASES))
bad = copy.deepcopy(lifetime); bad['solve']['reference_lifetime_phases'].reverse()
rejected(lambda: probe.check_solver_lifetime(bad, 0, 4, 'candidate'), 'reordered')
bad = copy.deepcopy(lifetime); bad['solve']['reference_lifetime_phases'][5]['ksp_public_rhs'] = None
rejected(lambda: probe.check_solver_lifetime(bad, 0, 4, 'candidate'), 'retained RHS')
bad = copy.deepcopy(lifetime); bad['solve']['reference_lifetime_phases'][4]['ksp_public_rhs']['shares_matrix_row_layout'] = False
rejected(lambda: probe.check_solver_lifetime(bad, 0, 4, 'candidate'), 'not derived')
bad = copy.deepcopy(lifetime); bad['solve']['reference_lifetime_phases'][4]['ksp_public_rhs']['mapping_object_id'] = 999
rejected(lambda: probe.check_solver_lifetime(bad, 0, 4, 'candidate'), 'mapping identity')
bad = copy.deepcopy(lifetime); bad['solve']['reference_lifetime_phases'][3]['matrix']['rows'][0]['values'][0] += 1
rejected(lambda: probe.check_solver_lifetime(bad, 0, 4, 'candidate'), 'stored numeric matrix')
bad = copy.deepcopy(lifetime); bad['solve']['reference_lifetime_phases'][3]['factor_event_counts'] = [8, 12]
rejected(lambda: probe.check_solver_lifetime(bad, 0, 4, 'candidate'), 'factor counts')
check(probe.check_subdomain_operators(cold_null, False) is None)
cold_order = dict(cold_null, get_sub_ksp_error=58, get_sub_ksp_message='Must call setup first',
                  status='not-materialized-order', local_subdomains=None)
check(probe.check_subdomain_operators(cold_order, False) is None)
rejected(lambda: probe.check_subdomain_operators(cold_null, True), 'falsely promoted')
rejected(lambda: probe.check_subdomain_operators(cold_order, True), 'falsely promoted')
rejected(lambda: probe.check_subdomain_operators(dict(cold_null, get_sub_ksp_error=73), False), 'Unknown GetSubKSP')
rejected(lambda: probe.check_subdomain_operators(dict(cold_null, first_local_requested=True), False), 'added first-local collective')
expected = {(r, c): probe.closed_matrix((0., 0.), 0)[r][c] for r, c in base}
check(probe.check_subdomain_operators(subdomain, True, expected)['object_id'] == 71)
bad = copy.deepcopy(subdomain); bad['operator_a']['rows'][0]['values'][0] += .5; bad['operator_p'] = copy.deepcopy(bad['operator_a'])
rejected(lambda: probe.check_subdomain_operators(bad, True, expected), 'independent parent closed matrix')
bad = copy.deepcopy(subdomain); bad['operator_a']['rows'].pop()
rejected(lambda: probe.check_subdomain_operators(bad, True), 'Incomplete submatrix')
bad = copy.deepcopy(subdomain); bad['operator_a']['object_state'] += 1
rejected(lambda: probe.check_subdomain_operators(bad, True), 'same observed operator')
new_operator = copy.deepcopy(full_operator); new_operator['rows'][0]['values'][0] += .5; new_operator['object_state'] += 1
check(probe.check_submatrix_transition(full_operator, new_operator)['stored_graph_or_values_changed'])
new_operator['object_state'] -= 1
rejected(lambda: probe.check_submatrix_transition(full_operator, new_operator), 'without a newer public object state')
new_operator['object_id'] += 1
check(probe.check_submatrix_transition(full_operator, new_operator)['same_operator_id'] is False)
bad = copy.deepcopy(lifetime); bad['solve']['reference_singleis_setter_accepted'] = True
rejected(lambda: probe.check_solver_lifetime(bad, 0, 4, 'candidate'), 'extra candidate observer setter')
reference_lifetime = copy.deepcopy(lifetime)
reference_lifetime['matrix'].update(name='reference', prefix='reference_')
reference_lifetime['solve']['reference_singleis_setter_accepted'] = True
for index, phase in enumerate(reference_lifetime['solve']['reference_lifetime_phases']):
    phase['matrix'].update(name='reference', prefix='reference_')
    phase['reference_singleis_setter_accepted'] = index >= 2
check(probe.check_solver_lifetime(reference_lifetime, 0, 4, 'reference')['phases'] == list(probe.LIFETIME_PHASES))
bad = copy.deepcopy(reference_lifetime); bad['solve']['reference_lifetime_phases'][2]['reference_singleis_setter_accepted'] = False
rejected(lambda: probe.check_solver_lifetime(bad, 0, 4, 'reference'), 'wrong pre-setup timing')
rejected(lambda: probe.check_subdomain_operators(dict(cold_null, local_subdomains=-1), False), 'falsely promoted')
zero_subdomain = copy.deepcopy(subdomain)
zero_subdomain['operator_a']['rows'][0]['columns'].append(2); zero_subdomain['operator_a']['rows'][0]['values'].append(0.)
zero_subdomain['operator_p'] = copy.deepcopy(zero_subdomain['operator_a'])
zero_expected = dict(expected); zero_expected[0, 2] = 0.
check(probe.check_subdomain_operators(zero_subdomain, True, zero_expected)['rows'][0]['values'][-1] == 0.)
rejected(lambda: probe.check_subdomain_operators(subdomain, True, zero_expected), 'independent parent closed matrix')
unset_subdomain = dict(subdomain, status='sub-operators-unset', sub_a_set=False, sub_p_set=False, operator_a=None, operator_p=None)
check(probe.check_subdomain_operators(unset_subdomain, False) is None)
rejected(lambda: probe.check_subdomain_operators(unset_subdomain, True), 'unset sub-KSP')

with tempfile.TemporaryDirectory() as name:
    directory = Path(name)
    pin_file = directory / 'input'
    pin_file.write_bytes(b'pin')
    pin = probe.fp(pin_file)
    probe.check_pin(pin); assertions += 1
    pin_file.write_bytes(b'changed')
    rejected(lambda: probe.check_pin(pin), 'Changed pinned')
    json_file = directory / 'data.json'
    json_file.write_text('{"passed":true,"passed":false}', encoding='utf-8')
    rejected(lambda: probe.read(json_file), 'Duplicate')
    json_file.write_text('{"value":NaN}', encoding='utf-8')
    rejected(lambda: probe.read(json_file), 'Nonfinite')
    output = directory / 'exclusive.json'
    probe.save(output, {'passed': False}); assertions += 1
    try:
        probe.save(output, {'passed': True})
    except FileExistsError:
        assertions += 1
    else:
        raise AssertionError('Overwrote failed evidence')

args = probe.parse_arguments(['plan', '--driver', '/driver', '--platform', 'szcs', '--platform-env', '/env',
                              '--ranks', '4', '--run-output', '/run', '--output', '/plan'])
check(args.ranks == 4 and args.timeout == 180 and args.action == 'plan' and args.purpose == 'full-lifecycle')
args = probe.parse_arguments(['plan', '--driver', '/driver', '--platform', 'szcs', '--platform-env', '/env',
                              '--ranks', '1', '--run-output', '/run', '--output', '/plan', '--purpose', 'state-refusal'])
check(args.purpose == 'state-refusal' and args.ranks == 1)
check(set(probe.NEGATIVES) == {'unregistered_state_collision', 'unknown_consumer_unset', 'unknown_consumer_unassociated',
                             'consumer_reuse_true', 'consumer_factor_inplace', 'consumer_multi_domain',
                             'multiple_asm_unset',
                             'private_options', 'unknown_mat_option', 'unknown_history_type', 'invalid_history_schema', 'external_graph_removal'})

# The protocol must prove copied domain contents and actual shared callbacks;
# equal addresses and a residual would not establish these conditions.
domains = {'pc_type': 'asm', 'pc_object_id': 500, 'pc_reference_count': 1, 'has_a': True, 'has_p': True,
           'reuse_preconditioner': False,
           'restrict': True, 'local_subdomains': 1, 'domains': [{'outer': list(range(6)), 'inner': list(range(6))}],
           'a_object_id': 10, 'p_object_id': 10}
after_domains = copy.deepcopy(domains); after_domains.update(a_object_id=11, p_object_id=11)
handler = {'registered': True, 'name': 'direct_cpu_aij_pattern_change_v1', 'requested_consumers': 2,
           'preflight_calls': 1, 'commit_calls': 1, 'plan_cleanup_error': 0, 'domain_snapshot_error': 0,
           'before_domains': domains, 'after_domains': after_domains,
           'distinct_second_consumer': False, 'second_domain_snapshot_error': 0,
           'second_before_domains': None, 'second_after_domains': None,
           'summary': {'pcs_seen': 2, 'unique_pcs': 1, 'operators_unset': 0, 'unassociated': 0,
                       'matched': 1, 'invalidated': 1, 'asm_domains_verified': 1, 'singleis_reapplied': True}}
item = {'pattern_changed': True, 'candidate_before': {'object_id': 10, 'nonzero_state': 2},
        'candidate_after_ensure': {'object_id': 11, 'nonzero_state': 2}, 'pattern_handler': handler}
check(probe.check_handler(item, 0, 1, True, False)['commit_calls'] == 1)
bad = copy.deepcopy(item); bad['pattern_handler']['commit_calls'] = 0
rejected(lambda: probe.check_handler(bad, 0, 1, True, False), 'call count')
bad = copy.deepcopy(item); bad['pattern_handler']['summary']['unique_pcs'] = 2
rejected(lambda: probe.check_handler(bad, 0, 1, True, False), 'deduplicated')
bad = copy.deepcopy(item); bad['pattern_handler']['after_domains']['domains'][0]['inner'][0] = 5
rejected(lambda: probe.check_handler(bad, 0, 1, True, False), 'content')
bad = copy.deepcopy(item); bad['pattern_handler']['summary']['invalidated'] = 0
rejected(lambda: probe.check_handler(bad, 0, 1, True, False), 'invalidation')
empty_domains = copy.deepcopy(domains); empty_domains['domains'][0]['inner'] = []
check(probe.check_domains(empty_domains, 3, 4))
rejected(lambda: probe.check_domains(empty_domains, 0, 4), 'content')
bad = dict(factor, sub_factor_levels=1)
rejected(lambda: probe.factor_counts(bad, True), 'contract')
args = probe.parse_arguments(['build', '--candidate-root', '/candidate', '--candidate-commit', 'a'*40,
                              '--candidate-header-sha256', 'b'*64, '--pc-pattern-header-sha256', 'c'*64, '--output', '/build'])
check(args.pc_pattern_header_sha256 == 'c'*64)
unset_first = {'pc_type': 'asm', 'pc_object_id': 501, 'pc_reference_count': 1, 'has_a': False, 'has_p': False,
               'reuse_preconditioner': False, 'domains': None}
unset_second = dict(unset_first, pc_object_id=502)
multiple = {'requested_consumers': 2, 'distinct_second_consumer': True, 'second_domain_snapshot_error': 0,
            'before_domains': unset_first, 'after_domains': copy.deepcopy(unset_first),
            'second_before_domains': unset_second, 'second_after_domains': copy.deepcopy(unset_second)}
check(probe.check_multiple_unset_asms(multiple)['distinct_unset_asm_consumers'] == 2)
bad = copy.deepcopy(multiple); bad['second_before_domains']['pc_object_id'] = 501; bad['second_after_domains']['pc_object_id'] = 501
rejected(lambda: probe.check_multiple_unset_asms(bad), 'two distinct')
bad = copy.deepcopy(multiple); bad['second_after_domains']['pc_reference_count'] += 1
rejected(lambda: probe.check_multiple_unset_asms(bad), 'second-ASM no-mutation')
bad = copy.deepcopy(multiple); bad['second_before_domains']['has_a'] = True; bad['second_after_domains']['has_a'] = True
rejected(lambda: probe.check_multiple_unset_asms(bad), 'Partially set')
bad = copy.deepcopy(item); bad['pattern_handler']['distinct_second_consumer'] = True
rejected(lambda: probe.check_handler(bad, 0, 1, True, False), 'shared-handler')
print('PASS %d bounded contract/oracle assertions; zero compiler/MPI/observer/query/submit calls' % assertions)
