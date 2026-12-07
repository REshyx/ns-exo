#!/usr/bin/env python3
"""Independent bounded dense oracle for the exact tiny cache-API raw records.

No PETSc import, MPI, mesh generation or native query. A successful output still
requires the separately pinned actual build/native/source closure for admission.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path

N, C = 6, 3
E = [[1., 0., 0.], [.5, .5, 0.], [0., 1., 0.], [0., .5, .5], [0., 0., 1.], [0., 0., 1.]]
CASES = {'ptap_shared': (True, 0), 'ptap_alias': (True, 1), 'ptap_independent_post': (True, 2), 'physical_shared': (False, 0)}
LEGAL_FINE = {'CONVERGED_RTOL', 'CONVERGED_ATOL', 'CONVERGED_RTOL_NORMAL', 'CONVERGED_ATOL_NORMAL', 'CONVERGED_HAPPY_BREAKDOWN'}


def require(value, message):
    if not value: raise ValueError(message)


def read(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, 'Duplicate JSON key')
            result[key] = value
        return result
    return json.loads(path.read_text(encoding='utf-8'), object_pairs_hook=unique,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError('Nonfinite JSON: ' + value)))


def fp(path):
    data = path.read_bytes()
    return dict(path=str(path.resolve()), bytes=len(data), sha256=hashlib.sha256(data).hexdigest())


def close(a, b):
    return type(a) in (int, float) and math.isfinite(a) and math.isclose(a, b, rel_tol=1e-12, abs_tol=2e-13)


def model(numeric, variant=0):
    values = [[0.] * N for _ in range(N)]
    present = [[False] * N for _ in range(N)]
    for i in range(N):
        for j in range(max(0, i - 1), min(N, i + 2)):
            values[i][j] = 4. + i / 4 + variant / 8 if i == j else -.125
            present[i][j] = True
    if numeric:
        for indices, weights, tangent in [([0, 5], [1., .75], .4), ([1, 4], [.5, 1.], .2)]:
            for i, row in enumerate(indices):
                for j, col in enumerate(indices):
                    values[row][col] += tangent * weights[i] * weights[j]
                    present[row][col] = True
    return values, present


def projected(fine, present, galerkin):
    if not galerkin:
        return [[2. + i if i == j else 0. for j in range(C)] for i in range(C)], [[i == j for j in range(C)] for i in range(C)]
    values = [[math.fsum(E[a][i] * fine[a][b] * E[b][j] for a in range(N) for b in range(N)) for j in range(C)] for i in range(C)]
    graph = [[any(E[a][i] != 0 and present[a][b] and E[b][j] != 0 for a in range(N) for b in range(N)) for j in range(C)] for i in range(C)]
    return values, graph


def matrix(value, expected, graph, metadata=True):
    flattened = [item for row in expected for item in row]
    mask = [int(item) for row in graph for item in row]
    require(value.get('stored') == mask and all(type(v) is int for v in value['stored']) and len(value.get('values', [])) == len(flattened), 'Full stored graph (including explicit zeros) differs')
    require(all(close(a, b) for a, b in zip(value['values'], flattened)), 'Independent dense matrix differs')
    if metadata:
        require(type(value.get('object_id')) is int and value['object_id'] > 0 and
                all(type(value.get(key)) is int and value[key] >= 0 for key in ('state', 'nonzero_state')) and
                type(value.get('references')) is int and value['references'] > 0, 'Actual public matrix identities/states/references missing')


def metadata(value, fine=None):
    require(isinstance(value,dict), 'Complete metadata object is required')
    require(value.get('scope') == 'bounded_line_DMPlex_metadata_not_six_DOF_FEM' and
            value.get('mat_type') in ('seqaij','mpiaij') and value.get('dm_type') == 'plex' and
            value.get('comm_congruent') is True and value.get('global_size') == [N,N], 'Exact synthetic DMPlex/real-AIJ metadata is missing')
    first,last=value['owned_rows']; m=last-first
    require(type(first) is type(last) is int and 0 <= first <= last <= N and value.get('owned_columns') == [first,last] and
            value.get('local_size') == [m,m] and value.get('fixed_block_sizes') == [1,1] and
            value.get('variable_blocks') == [1]*m and all(type(v) is int for v in value['variable_blocks']) and
            value.get('row_indices') == list(range(first,last)) and value.get('column_indices') == list(range(N)) and
            value.get('mapping_block_sizes') == [1,1], 'Actual local bs1/VBS/owned-row/global-column layout differs')
    require(len(value.get('ids',[])) == len(value.get('refs',[])) == 6 and len(set(value['ids'])) == 6 and
            all(type(v) is int and v > 0 for v in value['ids']+value['refs']), 'All six distinct metadata owners and references must be observed')
    require(value.get('nullspace_constants') == [0,0,1] and value.get('nullspace_vector_counts') == [0,0,0] and
            all(type(v) is int for v in value['nullspace_constants']+value['nullspace_vector_counts']) and
            value.get('vec_type') == 'standard' and isinstance(value.get('name'),str) and value['name'] and
            value.get('prefix') == value['name']+'_' and all(value.get(key) is False for key in
            ('private_options','symmetry_eternal','no_off_proc_entries','no_off_proc_zero_rows')), 'Matrix options/name/vector/nullspace metadata differs')
    require(type(value.get('matrix_object_id')) is int and value['matrix_object_id'] > 0 and
            type(value.get('nonzero_state')) is int and value['nonzero_state'] >= 0, 'Actual metadata Mat identity/state missing')
    if fine is not None:
        require(value['matrix_object_id'] == fine['object_id'] and value['nonzero_state'] == fine['nonzero_state'], 'Metadata and matrix snapshot concern different live objects')
    history=value.get('history_words')
    if history is not None:
        require(isinstance(history,list) and len(history) == 13 and history[0] == 1 and
                all(type(v) is int and 0 <= v <= 65535 for v in history), 'Malformed GENERAL13 public history record')
        unpack=lambda start:sum(history[start+i] << (16*i) for i in range(4))
        require(unpack(1) == value['matrix_object_id'] and unpack(5) == value['nonzero_state'] and
                unpack(9) >= unpack(5), 'Typed history does not bind the current public Mat identity/nonzero state')


def same_metadata(before, after, allow_l2g_window=False):
    metadata(before); metadata(after)
    excluded={'matrix_object_id','nonzero_state','history_words','refs'}
    require({k:v for k,v in before.items() if k not in excluded} == {k:v for k,v in after.items() if k not in excluded}, 'Header replacement changed preserved metadata identity/configuration')
    for i,(a,b) in enumerate(zip(before['refs'],after['refs'])):
        require(b in (a,a+1) if allow_l2g_window and i in (1,2) else b == a,
                'Metadata reference drift outside the reviewed temporary L2G window')


def owner_cleanup(value, observed):
    require(isinstance(value,dict) and value.get('creation_ids') == observed['ids'] and
            isinstance(value.get('creation_baseline_refs'),list) and len(value['creation_baseline_refs']) == 6 and
            all(type(v) is int and v > 0 for v in value['creation_baseline_refs']) and
            value.get('after_matrix_destroy_refs') == value['creation_baseline_refs'] and
            value.get('all_owner_handles_destroyed') is True, 'Every external metadata owner must return to its own creation baseline after all matrix/PC/KSP destruction')


def ownership_calibration(value, original, transfer):
    require(isinstance(value,dict), 'Complete backend calibration object is required')
    require(value.get('scope') == 'separate_backend_product_reference_calibration_not_notification' and
            value.get('product_type') == 'PtAP' and isinstance(value.get('algorithm'),str) and value['algorithm'] and value.get('probe_algorithm') == value['algorithm'] and
            value.get('operands') == [original['fine']['object_id'],transfer['object_id'],0] and
            value.get('probe_operands') == value['operands'] and
            value.get('live_product_id') == original['coarse']['object_id'] and
            value.get('probe_product_id') == value['probe']['object_id'] and value['probe_product_id'] != value['live_product_id'] and
            value.get('probe_product_references') == 1 and value.get('probe_destroyed') is True and
            value.get('outside_formal_event_stage') is True, 'Independent matched-backend calibration proof is missing')
    for key,expected in [('fine',original['fine']),('E',transfer),('coarse',original['coarse'])]:
        require(value[key+'_before'] == value[key+'_after'] == expected, 'Calibration changed an original fine/E/coarse snapshot or reference count')
    require(value['probe']['stored'] == original['coarse']['stored'] and value['probe']['values'] == original['coarse']['values'], 'Calibration does not have the live product graph/values')
    for key,baseline in [('fine_refs',original['fine']['references']),('E_refs',transfer['references'])]:
        refs=value[key]
        require(isinstance(refs,list) and len(refs) == 3 and all(type(v) is int and v > 0 for v in refs) and
                refs[0] == refs[2] == baseline and refs[1] > refs[0], 'Calibration operand dependency creation/destruction did not restore the exact baseline')
    release=value['fine_refs'][1]-value['fine_refs'][0]
    require(type(value.get('fine_reference_dependency_count')) is int and value['fine_reference_dependency_count'] == release and
            value['ids_before'] == value['ids_after'] == original['ids'] and
            value['configuration_before'] == value['configuration_after'] == original['coarse_configuration'] and
            value['coarse_ksp_operands_before'] == value['coarse_ksp_operands_after'] == [original['coarse']['object_id']]*2 and
            value['metadata_before'] == value['metadata_after'] == original['fine_metadata'] and
            value['events_before'] == value['events_after'] == original['events'], 'Calibration changed actual coarse/KSP/metadata/event state')
    return release


def coarse_observer(value, ids, materialized):
    require(isinstance(value,dict) and isinstance(ids,list) and len(ids) == 6 and
            value.get('factor_observed') is materialized and value.get('factor_scope') ==
            ('after_actual_solve_materialized' if materialized else 'operators_unset_unobserved') and
            value.get('operator_flags') == [materialized]*2 and all(type(v) is bool for v in value['operator_flags']) and
            type(value.get('pc_failed_reason')) is int, 'Explicit materialized-versus-unset observer state is missing')
    if materialized:
        require(all(type(v) is int and v > 0 for v in ids) and value['pc_failed_reason'] == 0,
                'Actual completed-solve factor identity/state or no-failure reason is missing')
    else:
        require(ids[0] == 0 and all(type(v) is int and v > 0 for v in ids[1:4]) and ids[4:] == [None,None],
                'Unset factor fields must be explicitly unobserved nulls, never old factor IDs or manufactured zero states')


def observer_preflight(value, rank, ranks):
    require(value.get('schema_version') == 1 and value.get('kind') == 'ns_exo_coarse_cache_observer_preflight' and
            value.get('scope') == 'isolated_unset_coarse_getter_contract_only' and value.get('passed') is True and
            value.get('rank') == rank and value.get('ranks') == ranks and value.get('original_live_objects_used') is False and
            value.get('owner_handles_destroyed') is True, 'Independent getter preflight is missing or has altered scope')
    coarse_observer(value['observer'],value['ids'],False)
    require(isinstance(value.get('pc_ids'),list) and len(value['pc_ids']) == 2 and
            all(type(v) is int and v > 0 for v in value['pc_ids']) and value['pc_ids'][0] == value['pc_ids'][1] and
            isinstance(value.get('refs_before'),list) and len(value['refs_before']) == 3 and all(type(v) is int and v > 0 for v in value['refs_before']) and
            value['refs_before'] == value.get('refs_after') and isinstance(value.get('events_before'),list) and
            len(value['events_before']) == 3 and all(type(v) is int and v >= 0 for v in value['events_before']) and
            value['events_before'] == value.get('events_after'), 'Independent getter preflight changed PC/owner identities/references or factor events')


def solve(value, actual_matrix, closed, coarse=False):
    size = len(closed)
    expected_x = [(i + 1.) / 2 if coarse else 1. + i / 10 for i in range(size)]
    x, rhs = value.get('x'), value.get('rhs')
    require(isinstance(x, list) and isinstance(rhs, list) and len(x) == len(rhs) == size and
            all(type(a) in (int, float) and math.isfinite(a) for a in x + rhs), 'Complete finite actual vector records required')
    reference_rhs = [math.fsum(closed[i][j] * expected_x[j] for j in range(size)) for i in range(size)]
    require(all(close(a, b) for a, b in zip(rhs, reference_rhs)), 'RHS differs from independent closed vector')
    values = actual_matrix['values']
    residual = [math.fsum(values[i * size + j] * x[j] for j in range(size)) - rhs[i] for i in range(size)]
    rn, bn = math.sqrt(math.fsum(a*a for a in residual)), math.sqrt(math.fsum(a*a for a in rhs))
    target = max(1e-13, 1e-12 * bn)
    keys = ('check_rtol', 'check_atol') if coarse else ('rtol', 'atol')
    require(value.get(keys[0]) == 1e-12 and value.get(keys[1]) == 1e-13 and close(value.get('target'), target), 'Declared tiny target changed')
    require(value.get('reason') in (LEGAL_FINE | {'CONVERGED_ITS'} if coarse else LEGAL_FINE), 'Illegal reason for the declared outer/direct solver')
    if not coarse: require(type(value.get('iterations')) is int and 0 < value['iterations'] <= 50, 'Actual fine iteration count missing/out of bounds')
    require(rn <= target and close(value.get('rhs_norm'), bn) and type(value.get('true_residual')) in (int, float) and
            math.isfinite(value['true_residual']) and value['true_residual'] <= target and type(value.get('x_inf_error')) in (int,float) and math.isfinite(value['x_inf_error']) and value['x_inf_error'] < 1e-10 and
            max(abs(a-b) for a, b in zip(x, expected_x)) < 1e-10, 'Independent original-target true residual/solution failed')
    return dict(independent_true_residual=rn, target=target, reason=value['reason'])


def observation(item, galerkin, numeric, variant, unique):
    fine, graph = model(numeric, variant); coarse, cgraph = projected(fine, graph, galerkin)
    matrix(item['fine'], fine, graph); matrix(item['coarse'], coarse, cgraph)
    metadata(item['fine_metadata'],item['fine'])
    require((item['fine_metadata']['history_words'] is not None) is numeric, 'Cold/new graph history state differs from the declared phase')
    ids = item['ids']
    coarse_observer(item['coarse_observer'],ids,True)
    require(len(ids) == 6 and all(type(v) is int and v > 0 for v in ids), 'Incomplete coarse object/factor/state records')
    require(item['coarse']['object_id'] == ids[0], 'Coarse snapshot and owner IDs disagree')
    config = item['coarse_configuration']
    require(config.get('ksp_type') == 'preonly' and config.get('pc_type') == 'lu' and config.get('solver') == 'mumps' and
            config.get('prefix') == 'coarse_' and config.get('reuse') is False and config.get('inplace') is False and config.get('zero_pivot') == 2e-13,
            'Configured public coarse solver was not retained')
    local = item['local_factors']
    require(all(len(local[key]) == unique for key in ('factor_pc_ids','factor_ids','factor_states','operators','configuration')) and
            len(set(local['factor_pc_ids'])) == len(set(local['factor_ids'])) == unique and
            all(type(v) is int and v > 0 for key in ('factor_pc_ids','factor_ids','factor_states') for v in local[key]), 'Actual local factor identities/states incomplete')
    for operator, config in zip(local['operators'], local['configuration']):
        matrix(operator, fine, graph)
        require(config == dict(ksp_type='preonly', pc_type='ilu', solver='petsc', levels=1, reuse=False, inplace=False) and type(config['levels']) is int,
                'Actual local solver configuration differs')
    require(isinstance(item.get('events'),list) and len(item['events']) == 3 and all(type(v) is int and v >= 0 for v in item['events']), 'Actual factor event vector missing/malformed')
    require(item['coarse_probe_events_before'] == item['coarse_probe_events_after'] == item['events'], 'Closed coarse factor action unexpectedly refactored')
    return [solve(item['solve'],item['fine'],fine), solve(item['coarse_solve'],item['coarse'],coarse,coarse=True)]


def numeric_refresh(before, after, galerkin):
    require(before['fine']['object_id'] == after['fine']['object_id'], 'Numeric-only fine object identity changed')
    require(before['ids'][:5] == after['ids'][:5] and before['coarse_configuration'] == after['coarse_configuration'], 'Numeric-only coarse owners/settings were replaced')
    require((after['ids'][5] > before['ids'][5]) if galerkin else before['ids'] == after['ids'], 'Coarse numeric factor state did not advance or physical factor was changed')
    a,b = before['local_factors'],after['local_factors']
    require(a['factor_pc_ids'] == b['factor_pc_ids'] and a['factor_ids'] == b['factor_ids'] and
            all(y > x for x,y in zip(a['factor_states'],b['factor_states'])), 'Numeric-only local factor refresh was not observed under preserved identities')
    for left,right in zip(a['operators'],b['operators']):
        require(left['object_id'] == right['object_id'] and right['state'] > left['state'] and left['stored'] == right['stored'], 'REUSE submatrix data/state/identity did not match the numeric update')
    require(before['fine']['stored'] == after['fine']['stored'] and before['coarse']['stored'] == after['coarse']['stored'], 'Numeric-only path changed stored graph')
    require(before['fine_metadata'] == after['fine_metadata'], 'Numeric-only path changed any metadata identity/configuration/reference/history')
    delta = [y-x for x,y in zip(before['events'],after['events'])]
    require(delta[0] == delta[1] == 0 and delta[2] > 0, 'Numeric-only symbolic/numeric event behavior differs')
    return dict(total_lu_numeric_event_delta=delta[2], fine_factor_state_advances=[y-x for x,y in zip(a['factor_states'],b['factor_states'])],
                coarse_factor_state_advance=after['ids'][5]-before['ids'][5],
                scope='per-rank current-stage MatLUFactorNum includes fine ILU and coarse LU; not an MPI sum or independent per-owner event count')


def refusal(negative, original, token):
    require(type(negative.get('code')) is int and negative['code'] == 56 and token in negative['message'] and
            all(type(negative.get(key)) is int for key in ('preflight','commit','cleanup')) and
            negative['preflight'] == negative['cleanup'] == 1 and negative['commit'] == 0, 'Refusal lacks the exact reviewed preflight cause')
    require(negative['before'] == negative['after'] and negative['old_fine_after'] == original['fine'] and negative['old_coarse_after'] == original['coarse'] and
            negative['ids_before'] == negative['ids_after'] == original['ids'] and negative['events_before'] == negative['events_after'] == original['events'] and
            negative['refs_before'] == negative['refs_after'], 'Rejected transition changed existing state or factors')
    metadata(negative['metadata_before'],negative['before']); metadata(negative['metadata_after'],negative['after'])
    require(negative['metadata_before'] == negative['metadata_after'] and negative['old_metadata_after'] == original['fine_metadata'], 'Rejected transition changed existing metadata/owner/history')
    refs=negative['refs_before']
    require(len(refs) == 4 and all(type(v) is int and v > 0 for v in refs) and refs[0] == original['fine']['references'] and
            refs[1] == negative['before']['references'] and refs[3] == original['coarse']['references'], 'Refusal reference records missing/inconsistent')


def check_row(row):
    name=row.get('case')
    require(name in CASES and row.get('schema_version') == 1 and row.get('kind') == 'ns_exo_coarse_cache_lifecycle_raw' and
            row.get('scope') == 'synthetic_cache_api_not_geometry_or_PDE' and row.get('passed') is True, 'Unknown/incomplete cache result')
    require(row.get('extraction_policy') == 'explicit_initial_singleis_then_owner_commit_v1' and
            type(row.get('numeric_only_external_hint_setters')) is int and row['numeric_only_external_hint_setters'] == 0,
            'Fixed SingleIS extraction policy or no-compensating-setter contract missing')
    require(row.get('metadata_policy') == 'external_synthetic_DMPlex_bs1_owner_v1' and
            row.get('ownership_policy') == 'separate_product_calibration_then_natural_commit_v1', 'Reviewed metadata/ownership protocol markers are required')
    require(row.get('observer_policy') == 'after_solve_factor_or_explicit_unset_unobserved_v1', 'Explicit safe factor-getter protocol is required')
    galerkin,post=CASES[name];unique=2 if post == 2 else 1
    require(row.get('galerkin') is galerkin and row.get('post_mode') == post and row.get('expected_unsupported') is (post == 2), 'Declared supported/unsupported case changed')
    matrix(row['E'], E, [[a != 0 for a in v] for v in E])
    solutions=observation(row['cold'],galerkin,False,0,unique)
    require(row['cold']['fine_metadata']['owned_rows'] == row.get('fine_owned') and row['cold']['fine_metadata']['name'] == name, 'Raw rank-owned interval or case metadata name differs')
    if post == 2:
        require(not any(key in row for key in ('cold_numeric','notifications','warm','warm_numeric','fresh_warm_rejection')), 'Unsupported independent post cannot be presented as a supported warm case')
        require(row['graph_refusal']['before'] == row['cold']['fine'], 'Distinct-post rejection does not concern the active fine matrix')
        refusal(row['graph_refusal'],row['cold'],'RC_PATTERN_CENTERLINE_DISTINCT_POST_UNSUPPORTED')
        summary=dict(case=name,expected_unsupported=True,scope='exact distinct-post preflight rejection only',solutions=solutions)
    else:
        for phase,numeric,variant in [('cold_numeric',False,1),('warm',True,1),('warm_numeric',True,2)]:
            solutions += observation(row[phase],galerkin,numeric,variant,unique)
        cold,cold_numeric,warm,warm_numeric=(row[key] for key in ('cold','cold_numeric','warm','warm_numeric'))
        release=ownership_calibration(row['ownership_calibration'],cold_numeric,row['E']) if galerkin else 0
        if not galerkin:require(row['ownership_calibration'] is None, 'Physical independent coarse path cannot borrow a PtAP calibration')
        value_checks=[numeric_refresh(cold,cold_numeric,galerkin),numeric_refresh(warm,warm_numeric,galerkin)]
        require(cold_numeric['ids'][1:4] == warm['ids'][1:4] and cold_numeric['coarse_configuration'] == warm['coarse_configuration'], 'Graph rebuild lost coarse owners/config')
        require(cold_numeric['local_factors']['factor_pc_ids'] == warm['local_factors']['factor_pc_ids'] and
                all(a != b for a,b in zip(cold_numeric['local_factors']['factor_ids'],warm['local_factors']['factor_ids'])), 'Fine factor symbolic caches did not rebuild')
        notifications=row.get('notifications',[])
        require(len(notifications) == 2 and [v['turn'] for v in notifications] == [1,2], 'Both true graph changes, including pending, required')
        for number,value in enumerate(notifications):
            stat=value['notification']
            require(all(type(stat.get(key)) is int for key in ('preflight','commit','cleanup','outer_invalidated','inner_post_unique','inner_post_invalidated','asm_domains')) and
                    stat['preflight'] == stat['commit'] == stat['cleanup'] == 1 and stat['outer_invalidated'] == 1 and
                    stat['inner_post_unique'] == stat['inner_post_invalidated'] == stat['asm_domains'] == unique and stat['singleis_setter'] is True, 'Actual notification consumers/dedup differ')
            coarse_observer(value['coarse_observer'],value['ids'],not galerkin)
            require(value['ids'][1:4] == cold_numeric['ids'][1:4] and value['ids'][0] == (0 if galerkin else cold_numeric['ids'][0]) and
                    (value['ids'][4:] == [None,None] if galerkin else value['ids'][4:] == cold_numeric['ids'][4:]), 'Notification lost coarse KSP/vector owners or invented an unset factor identity')
            require(stat['product_matched'] is (galerkin and number == 0) and stat['product_dropped'] is (galerkin and number == 0) and
                    stat['rebuild_pending'] is galerkin and stat['physical_retained'] is (not galerkin), 'Wrong drop/pending/physical branch')
            before,after=value['fine_before'],value['fine_after'];md_before,md_after=value['metadata_before'],value['metadata_after']
            expected_before=cold_numeric['fine'] if number == 0 else notifications[0]['fine_after']
            require(before == expected_before and after['values'] == before['values'] and
                    all(type(after.get(k)) is int and after[k] >= 0 for k in ('object_id','state','nonzero_state','references')) and
                    after['object_id'] > 0 and after['references'] > 0, 'Natural notification snapshots do not form the actual unchanged-value sequence')
            expected_graph=list(before['stored'])
            for indices in ([0,5],[1,4])[:number+1]:
                for i in indices:
                    for j in indices:expected_graph[i*N+j]=1
            require(after['stored'] == expected_graph and all(type(v) is int for v in after['stored']), 'Graph change differs from the exact active-stencil zero union')
            actual_release=release if galerkin and number == 0 else 0
            require(type(value.get('calibrated_fine_dependency_release')) is int and value['calibrated_fine_dependency_release'] == actual_release and
                    before['references']-after['references'] == actual_release and value.get('extra_main_product_holds') == 0 and
                    type(value.get('extra_main_product_holds')) is int, 'Natural product destruction must release exactly the independently measured dependencies, with no main-line observation hold')
            metadata(md_before,before);metadata(md_after,after);same_metadata(md_before,md_after,allow_l2g_window=True)
            require(md_before == (cold_numeric['fine_metadata'] if number == 0 else notifications[0]['metadata_after']) and
                    md_after['history_words'] is not None and value['metadata_owner_refs_before'] == md_before['refs'] and
                    value['metadata_owner_refs_after'] == md_after['refs'], 'Notification external-owner/history sequence is incomplete')
            require(value['coarse_ksp_operators_set'] == [not galerkin]*2 and all(type(v) is bool for v in value['coarse_ksp_operators_set']) and
                    value['coarse_ksp_operands_after'] == ([0,0] if galerkin else [cold_numeric['ids'][0]]*2) and
                    type(value['old_coarse_references']) is int and
                    (value['old_coarse_references'] > 0 if number == 0 or not galerkin else value['old_coarse_references'] == 0), 'Both actual coarse KSP operands/drop/pending states must be observed')
        same_metadata(cold_numeric['fine_metadata'],warm['fine_metadata'],allow_l2g_window=True)
        require(row['events_after_notifications'] == cold_numeric['events'], 'Notification performed factors')
        delta=[a-b for a,b in zip(warm['events'],cold_numeric['events'])]
        require(len(delta) == 3 and all(type(v) is int and v >= 0 for v in delta) and delta[1] >= unique and delta[2] > 0, 'Actual symbolic/numeric events missing')
        if galerkin:
            require(cold_numeric['ids'][0] != warm['ids'][0] and cold_numeric['ids'][4] != warm['ids'][4] and delta[0] >= 1, 'Actual INITIAL/coarse symbolic rebuild missing')
            refusal(row['fresh_warm_rejection'],warm_numeric,'RC_PATTERN_CENTERLINE_FUTURE_FINE_P_REQUIRED')
            owner_cleanup(row['fresh_metadata_owner_cleanup'],row['fresh_warm_rejection']['metadata_before'])
        else:require(cold_numeric['ids'] == warm['ids'] and delta[0] == 0 and row['fresh_warm_rejection'] is None, 'Physical coarse identity/factor lost')
        if not galerkin:require(row['fresh_metadata_owner_cleanup'] is None, 'Physical case has no fresh-warm product refusal/owner')
        summary=dict(case=name,expected_unsupported=False,factor_event_delta_total=dict(lu_symbolic=delta[0],ilu_symbolic=delta[1],lu_numeric=delta[2]),
                     factor_event_scope='per-rank current-stage MatLUFactorNum combines fine ILU and coarse LU; not an MPI sum or split per-consumer counts',numeric_only_checks=value_checks,solutions=solutions)
    summary['refusal_reference_scope']=['active_fine','target_fine','coarse_ksp','coarse_matrix']
    require(row.get('final_fine_references') == 1 and row.get('owning_handles_destroyed') is True and row.get('fine_handle_destroyed') is True, 'Final cleanup left reference cycles or an undestroyed fine matrix')
    owner_cleanup(row['metadata_owner_cleanup'],row['cold']['fine_metadata'])
    return summary


def checkpoints(row):
    phases={'cold':row['cold']}
    if row['expected_unsupported']: phases['distinct_post_refusal']=row['graph_refusal']
    else:
        phases.update(cold_numeric=row['cold_numeric'],warm=row['warm'],warm_numeric=row['warm_numeric'])
        if row['galerkin']:phases['ownership_calibration']=row['ownership_calibration']
        for phase,value in zip(('first_graph','pending_graph'),row['notifications']):
            phases[phase]={key:item for key,item in value.items() if key != 'turn'}
    if row['galerkin'] and not row['expected_unsupported']: phases['fresh_warm_refusal']=row['fresh_warm_rejection']
    return phases


def check(directory, ranks):
    paths = sorted(directory.glob('rank-*-result.json'))
    require(len(paths) == 4*ranks, 'Every rank/case final result required; startup/nonzero alone is not an expected failure')
    rows = [read(path) for path in paths]
    require({(r.get('rank'), r.get('case')) for r in rows} == {(rank, name) for rank in range(ranks) for name in CASES}, 'Missing/duplicate actual rank/case')
    results, proofs = [], [fp(path) for path in paths]
    preflight=[]
    for rank in range(ranks):
        path=directory/('rank-%06d-observer-preflight.json'%rank);value=read(path);observer_preflight(value,rank,ranks)
        preflight.append(value);proofs.append(fp(path))
    for row in rows:
        require(type(row.get('ranks')) is int and row['ranks'] == ranks and type(row.get('rank')) is int, 'Observed MPI shape differs')
        results.append(dict(rank=row['rank'], **check_row(row)))
        for phase, expected in checkpoints(row).items():
            path = directory / ('rank-%06d-%s-%s.json' % (row['rank'], row['case'], phase)); value = read(path)
            require(value.get('kind') == 'ns_exo_coarse_cache_lifecycle_checkpoint' and value.get('scope') == 'partial_cache_observation_not_admission' and
                    value.get('rank') == row['rank'] and value.get('ranks') == ranks and value.get('case') == row['case'] and value.get('phase') == phase,
                    'Missing/mismatched exclusive phase checkpoint')
            require(value.get('payload') == expected, 'Complete exclusive checkpoint and completed record differ')
            proofs.append(fp(path))
    for name in CASES:
        intervals = sorted(row['fine_owned'] for row in rows if row['case'] == name)
        require(intervals[0][0] == 0 and intervals[-1][1] == N and all(a[1] == b[0] for a,b in zip(intervals, intervals[1:])), 'Actual fine owned-row coverage is incomplete')
    return dict(schema_version=1, kind='ns_exo_coarse_cache_independent_check', passed=True,
                scope='synthetic_centerline_cache_api_lifecycle_only', ranks=ranks, cases=results, raw_files=proofs,
                observer_preflight=preflight,
                pde_qualified=False, performance_qualified=False, actual_build_and_native_closure_still_required=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, required=True); parser.add_argument('--ranks', type=int, choices=(1,2,4), required=True)
    parser.add_argument('--output', type=Path, required=True); args = parser.parse_args()
    require(not args.output.exists(), 'Fresh independent output required')
    try: value = check(args.directory, args.ranks)
    except (ValueError, OSError, TypeError, KeyError) as error:
        value = dict(schema_version=1, kind='ns_exo_coarse_cache_independent_check', passed=False, error=type(error).__name__+': '+str(error), pde_qualified=False, performance_qualified=False)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes((json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False)+'\n').encode())
    print(json.dumps(dict(passed=value['passed'], scope=value.get('scope'))))
    return 0 if value['passed'] else 1


if __name__ == '__main__': raise SystemExit(main())
