#!/usr/bin/env python3
"""Synthetic protocol counterexamples only; never claims an actual cache gate."""
import argparse
import copy
import importlib.util
import json
import math
from pathlib import Path
import tempfile

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('coarse_cache_independent_checker',HERE/'check-coarse-cache-lifecycle.py')
tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)


def snapshot(values,graph,id=1):
    return dict(values=[x for row in values for x in row],stored=[int(x) for row in graph for x in row],object_id=id,state=2,nonzero_state=2,references=6 if id==1 else 3)


def solution(values,coarse=False):
    n=len(values);x=[(i+1.)/2 if coarse else 1.+i/10 for i in range(n)]
    rhs=[math.fsum(values[i][j]*x[j] for j in range(n)) for i in range(n)];bn=math.sqrt(math.fsum(v*v for v in rhs))
    result=dict(x=x,rhs=rhs,rhs_norm=bn,true_residual=0.,target=max(1e-13,1e-12*bn),x_inf_error=0.,reason='CONVERGED_ITS' if coarse else 'CONVERGED_RTOL')
    if coarse:result.update(check_rtol=1e-12,check_atol=1e-13)
    else:result.update(rtol=1e-12,atol=1e-13,iterations=1)
    return result


def metadata(fine,name,ids=None):
    ids=ids or list(range(101,107)); words=None
    if fine['nonzero_state'] > 2:
        pack=lambda n:[(n >> (16*i)) & 65535 for i in range(4)]
        words=[1]+pack(fine['object_id'])+pack(fine['nonzero_state'])*2
    return dict(scope='bounded_line_DMPlex_metadata_not_six_DOF_FEM',matrix_object_id=fine['object_id'],nonzero_state=fine['nonzero_state'],
                mat_type='seqaij',global_size=[6,6],local_size=[6,6],owned_rows=[0,6],owned_columns=[0,6],dm_type='plex',comm_congruent=True,
                ids=ids,refs=[2,3,3,2,2,2],fixed_block_sizes=[1,1],variable_blocks=[1]*6,row_indices=list(range(6)),column_indices=list(range(6)),
                mapping_block_sizes=[1,1],nullspace_constants=[0,0,1],nullspace_vector_counts=[0,0,0],vec_type='standard',name=name,prefix=name+'_',
                private_options=False,symmetry_eternal=False,no_off_proc_entries=False,no_off_proc_zero_rows=False,history_words=words)


def cleanup(md):
    return dict(creation_ids=list(md['ids']),creation_baseline_refs=[1]*6,after_matrix_destroy_refs=[1]*6,all_owner_handles_destroyed=True)


def observer(materialized):
    return dict(factor_observed=materialized,factor_scope='after_actual_solve_materialized' if materialized else 'operators_unset_unobserved',
                operator_flags=[materialized]*2,pc_failed_reason=0)


def preflight():
    return dict(schema_version=1,kind='ns_exo_coarse_cache_observer_preflight',scope='isolated_unset_coarse_getter_contract_only',passed=True,
                rank=0,ranks=1,ids=[0,6,7,8,None,None],observer=observer(False),pc_ids=[9,9],refs_before=[1,1,1],refs_after=[1,1,1],
                events_before=[0,0,0],events_after=[0,0,0],original_live_objects_used=False,owner_handles_destroyed=True)


def fixture(name,dependencies=1):
    galerkin,post=tool.CASES[name];unique=2 if post==2 else 1
    row=dict(schema_version=1,kind='ns_exo_coarse_cache_lifecycle_raw',scope='synthetic_cache_api_not_geometry_or_PDE',extraction_policy='explicit_initial_singleis_then_owner_commit_v1',metadata_policy='external_synthetic_DMPlex_bs1_owner_v1',ownership_policy='separate_product_calibration_then_natural_commit_v1',observer_policy='after_solve_factor_or_explicit_unset_unobserved_v1',numeric_only_external_hint_setters=0,case=name,rank=0,ranks=1,fine_owned=[0,6],galerkin=galerkin,post_mode=post,expected_unsupported=(post==2),passed=True,owning_handles_destroyed=True,final_fine_references=1,fine_handle_destroyed=True)
    row['E']=snapshot(tool.E,[[bool(x) for x in line] for line in tool.E],2)
    base=[1,unique,unique+1];cn=[1,unique,base[2]+unique+int(galerkin)];w=[1+int(galerkin),2*unique,cn[2]+unique+int(galerkin)];wn=[w[0],w[1],w[2]+unique+int(galerkin)]
    phases=[('cold',False,0,base),('cold_numeric',False,1,cn),('warm',True,1,w),('warm_numeric',True,2,wn)]
    for phase,numeric,variant,events in phases:
        if post==2 and phase!='cold':continue
        fine,graph=tool.model(numeric,variant);coarse,cgraph=tool.projected(fine,graph,galerkin)
        replaced=numeric and galerkin;aid=11 if replaced else 5;factor=12 if replaced else 9
        numeric_step=phase in ('cold_numeric','warm_numeric');state=2+int(numeric_step and galerkin)
        ids=[aid,6,7,8,factor,state]
        config=dict(ksp_type='preonly',pc_type='lu',solver='mumps',prefix='coarse_',reuse=False,inplace=False,zero_pivot=2e-13)
        operators=[snapshot(fine,graph,(200 if numeric else 100)+i) for i in range(unique)]
        for operator in operators:operator['state']=2+int(numeric_step)
        local=dict(factor_pc_ids=[20+i for i in range(unique)],factor_ids=[(40 if numeric else 30)+i for i in range(unique)],factor_states=[2+int(numeric_step)]*unique,operators=operators,configuration=[dict(ksp_type='preonly',pc_type='ilu',solver='petsc',levels=1,reuse=False,inplace=False) for _ in range(unique)])
        # Public HeaderReplace can migrate ObjectId across the graph union.
        # Only a numeric-only pair retains its live object identity.
        fs=snapshot(fine,graph,51 if numeric else 1);fs['state']=2+[x[0] for x in phases].index(phase);fs['references']=6-dependencies if numeric and galerkin else 6;fs['nonzero_state']=4 if numeric else 2
        cs=snapshot(coarse,cgraph,aid);cs['state']=state
        row[phase]=dict(fine=fs,fine_metadata=metadata(fs,name),coarse=cs,ids=ids,coarse_observer=observer(True),coarse_configuration=config,local_factors=local,events=events,coarse_probe_events_before=list(events),coarse_probe_events_after=list(events),solve=solution(fine),coarse_solve=solution(coarse,True))
    def rejection(original,fresh,token):
        if fresh:
            fine,graph=tool.model(False);before=snapshot(fine,graph,99);before['references']=1
        else:before=copy.deepcopy(original['fine'])
        refs=[original['fine']['references'],before['references'],1,original['coarse']['references']]
        md=metadata(before,name+'_fresh',list(range(201,207))) if fresh else copy.deepcopy(original['fine_metadata'])
        return dict(code=56,message=token,before=copy.deepcopy(before),after=copy.deepcopy(before),metadata_before=md,metadata_after=copy.deepcopy(md),old_metadata_after=copy.deepcopy(original['fine_metadata']),old_fine_after=copy.deepcopy(original['fine']),old_coarse_after=copy.deepcopy(original['coarse']),ids_before=list(original['ids']),ids_after=list(original['ids']),events_before=list(original['events']),events_after=list(original['events']),refs_before=list(refs),refs_after=list(refs),preflight=1,commit=0,cleanup=1)
    row['metadata_owner_cleanup']=cleanup(row['cold']['fine_metadata'])
    if post==2:
        row['graph_refusal']=rejection(row['cold'],False,'RC_PATTERN_CENTERLINE_DISTINCT_POST_UNSUPPORTED')
        return row
    row['events_after_notifications']=list(row['cold_numeric']['events']);row['notifications']=[]
    cn_record=row['cold_numeric'];row['ownership_calibration']=None
    if galerkin:
        cs=copy.deepcopy(cn_record['coarse']);cs.update(object_id=1000,references=1)
        row['ownership_calibration']=dict(scope='separate_backend_product_reference_calibration_not_notification',product_type='PtAP',algorithm='synthetic-scalable',probe_algorithm='synthetic-scalable',
            operands=[cn_record['fine']['object_id'],row['E']['object_id'],0],probe_operands=[cn_record['fine']['object_id'],row['E']['object_id'],0],live_product_id=cn_record['coarse']['object_id'],probe_product_id=1000,
            probe_product_references=1,probe_destroyed=True,outside_formal_event_stage=True,fine_refs=[6,6+dependencies,6],E_refs=[3,4,3],fine_reference_dependency_count=dependencies,
            fine_before=copy.deepcopy(cn_record['fine']),fine_after=copy.deepcopy(cn_record['fine']),E_before=copy.deepcopy(row['E']),E_after=copy.deepcopy(row['E']),
            coarse_before=copy.deepcopy(cn_record['coarse']),coarse_after=copy.deepcopy(cn_record['coarse']),probe=cs,
            metadata_before=copy.deepcopy(cn_record['fine_metadata']),metadata_after=copy.deepcopy(cn_record['fine_metadata']),ids_before=list(cn_record['ids']),ids_after=list(cn_record['ids']),
            configuration_before=copy.deepcopy(cn_record['coarse_configuration']),configuration_after=copy.deepcopy(cn_record['coarse_configuration']),
            coarse_ksp_operands_before=[cn_record['coarse']['object_id']]*2,coarse_ksp_operands_after=[cn_record['coarse']['object_id']]*2,
            events_before=list(cn_record['events']),events_after=list(cn_record['events']))
    for i in range(2):
        ids=list(row['cold_numeric']['ids']);ids[0]=0 if galerkin else ids[0]
        if galerkin:ids[4:]=[None,None]
        before=copy.deepcopy(cn_record['fine'] if i==0 else row['notifications'][0]['fine_after']);after=copy.deepcopy(before)
        after.update(object_id=50+i,state=4+i,nonzero_state=3+i,references=6-dependencies if galerkin else 6)
        for indices in ([0,5],[1,4])[:i+1]:
            for a in indices:
                for b in indices:after['stored'][a*tool.N+b]=1
        md_before=metadata(before,name);md_after=metadata(after,name)
        row['notifications'].append(dict(turn=i+1,ids=ids,coarse_observer=observer(not galerkin),notification=dict(preflight=1,commit=1,cleanup=1,outer_invalidated=1,inner_post_unique=unique,inner_post_invalidated=unique,asm_domains=unique,singleis_setter=True,product_matched=galerkin and i==0,product_dropped=galerkin and i==0,rebuild_pending=galerkin,physical_retained=not galerkin),
            fine_before=before,fine_after=after,metadata_before=md_before,metadata_after=md_after,metadata_owner_refs_before=list(md_before['refs']),metadata_owner_refs_after=list(md_after['refs']),
            calibrated_fine_dependency_release=dependencies if galerkin and i==0 else 0,old_coarse_references=3 if i==0 or not galerkin else 0,
            coarse_ksp_operators_set=[not galerkin]*2,coarse_ksp_operands_after=[0,0] if galerkin else [cn_record['ids'][0]]*2,extra_main_product_holds=0))
    row['fresh_warm_rejection']=rejection(row['warm_numeric'],True,'RC_PATTERN_CENTERLINE_FUTURE_FINE_P_REQUIRED') if galerkin else None
    row['fresh_metadata_owner_cleanup']=cleanup(row['fresh_warm_rejection']['metadata_before']) if galerkin else None
    return row


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    checks=[]
    def valid(name,row):
        try:tool.check_row(row)
        except (ValueError,KeyError,TypeError):checks.append(dict(name=name,passed=False))
        else:checks.append(dict(name=name,passed=True))
    def bad(name,mutate,case='ptap_shared'):
        row=fixture(case);mutate(row)
        try:tool.check_row(row)
        except (ValueError,KeyError,TypeError):checks.append(dict(name=name,passed=True))
        else:checks.append(dict(name=name,passed=False))
    for name in tool.CASES:valid('synthetic_'+name,fixture(name))
    valid('synthetic_backend_two_fine_dependency_references',fixture('ptap_shared',dependencies=2))
    bad('wrong_fine_numeric',lambda r:r['warm']['fine']['values'].__setitem__(5,.7))
    bad('missing_fine_structural_corner',lambda r:r['warm']['fine']['stored'].__setitem__(5,0))
    bad('stale_coarse_operator',lambda r:r['warm'].__setitem__('coarse',copy.deepcopy(r['cold']['coarse'])))
    bad('stored_zero_extra_cold_corner',lambda r:r['cold']['coarse']['stored'].__setitem__(2,1))
    bad('stale_coarse_factor_identity',lambda r:r['warm']['ids'].__setitem__(4,r['cold']['ids'][4]))
    bad('coarse_ksp_recreated',lambda r:r['warm']['ids'].__setitem__(1,123))
    bad('coarse_vector_recreated',lambda r:r['warm']['ids'].__setitem__(2,123))
    bad('lost_nondefault_public_option',lambda r:r['warm']['coarse_configuration'].__setitem__('zero_pivot',1e-12))
    bad('missing_symbolic_event',lambda r:r['warm']['events'].__setitem__(0,r['cold']['events'][0]))
    bad('missing_ilu_event',lambda r:r['warm']['events'].__setitem__(1,r['cold']['events'][1]))
    bad('stale_local_factor',lambda r:r['warm']['local_factors']['factor_ids'].__setitem__(0,r['cold']['local_factors']['factor_ids'][0]))
    bad('stale_local_submatrix',lambda r:r['warm']['local_factors']['operators'].__setitem__(0,copy.deepcopy(r['cold']['local_factors']['operators'][0])))
    bad('unrelated_refusal_reason',lambda r:r['fresh_warm_rejection'].__setitem__('message','some startup error'))
    bad('negative_old_graph_changed',lambda r:r['fresh_warm_rejection']['old_fine_after']['stored'].__setitem__(5,0))
    bad('negative_reference_leak',lambda r:r['fresh_warm_rejection']['refs_after'].__setitem__(0,7))
    bad('missing_pending_notification',lambda r:r['notifications'].pop())
    bad('pending_product_not_dropped',lambda r:r['notifications'][1]['ids'].__setitem__(0,5))
    bad('wrong_alias_dedup',lambda r:r['notifications'][0]['notification'].__setitem__('inner_post_unique',2),'ptap_alias')
    bad('physical_coarse_recreated',lambda r:r['warm']['ids'].__setitem__(0,11),'physical_shared')
    bad('numeric_only_output_instead_of_vectors',lambda r:r['warm']['solve'].pop('x'))
    bad('printed_success_but_bad_actual_x',lambda r:r['warm']['solve']['x'].__setitem__(0,3.))
    bad('coarse_printed_success_but_stale_factor_x',lambda r:r['warm']['coarse_solve']['x'].__setitem__(0,2.))
    bad('arbitrary_ITS_outer_success',lambda r:r['warm']['solve'].__setitem__('reason','CONVERGED_ITS'))
    bad('nonfinite_value',lambda r:r['warm']['fine']['values'].__setitem__(0,float('nan')))
    bad('bool_as_stored_index',lambda r:r['warm']['fine']['stored'].__setitem__(0,True))
    bad('cleanup_cycle',lambda r:r.__setitem__('final_fine_references',2))
    bad('missing_cold_numeric',lambda r:r.pop('cold_numeric'))
    bad('missing_warm_numeric',lambda r:r.pop('warm_numeric'))
    bad('cold_numeric_stale_fine_factor_state',lambda r:r['cold_numeric']['local_factors']['factor_states'].__setitem__(0,r['cold']['local_factors']['factor_states'][0]))
    bad('warm_numeric_stale_fine_factor_state',lambda r:r['warm_numeric']['local_factors']['factor_states'].__setitem__(0,r['warm']['local_factors']['factor_states'][0]))
    bad('warm_numeric_stale_submatrix_state',lambda r:r['warm_numeric']['local_factors']['operators'][0].__setitem__('state',r['warm']['local_factors']['operators'][0]['state']))
    bad('cold_numeric_stale_coarse_factor_state',lambda r:r['cold_numeric']['ids'].__setitem__(5,r['cold']['ids'][5]))
    bad('warm_numeric_stale_coarse_factor_state',lambda r:r['warm_numeric']['ids'].__setitem__(5,r['warm']['ids'][5]))
    bad('warm_numeric_recreates_factor',lambda r:r['warm_numeric']['local_factors']['factor_ids'].__setitem__(0,123))
    bad('numeric_only_wrong_closed_values',lambda r:r['warm_numeric']['fine']['values'].__setitem__(0,r['warm']['fine']['values'][0]))
    bad('numeric_only_added_symbolic',lambda r:r['warm_numeric']['events'].__setitem__(0,r['warm']['events'][0]+1))
    bad('unobserved_submatrix_metadata',lambda r:r['warm_numeric']['local_factors']['operators'][0].__setitem__('object_id',0))
    bad('physical_numeric_changed_coarse_state',lambda r:r['warm_numeric']['ids'].__setitem__(5,r['warm']['ids'][5]+1),'physical_shared')
    bad('distinct_post_wrong_refusal',lambda r:r['graph_refusal'].__setitem__('message','OTHER_SUP'),'ptap_independent_post')
    bad('distinct_post_commit_ran',lambda r:r['graph_refusal'].__setitem__('commit',1),'ptap_independent_post')
    bad('distinct_post_falsely_supported',lambda r:r.__setitem__('expected_unsupported',False),'ptap_independent_post')
    bad('distinct_post_fake_warm',lambda r:r.__setitem__('warm',copy.deepcopy(r['cold'])),'ptap_independent_post')
    bad('legacy_unhinted_extraction_policy',lambda r:r.__setitem__('extraction_policy','legacy_unhinted'))
    bad('numeric_only_compensating_setter',lambda r:r.__setitem__('numeric_only_external_hint_setters',1))
    bad('cold_numeric_replaces_fine_object',lambda r:r['cold_numeric']['fine'].__setitem__('object_id',99))
    bad('warm_numeric_replaces_fine_object',lambda r:r['warm_numeric']['fine'].__setitem__('object_id',99))
    bad('legacy_missing_metadata_factory',lambda r:r.pop('metadata_policy'))
    bad('legacy_missing_ownership_policy',lambda r:r.pop('ownership_policy'))
    bad('missing_DMPlex_metadata',lambda r:r['cold']['fine_metadata'].__setitem__('dm_type',''))
    bad('odd_local_rows_copied_bs2',lambda r:r['cold']['fine_metadata'].__setitem__('fixed_block_sizes',[2,2]))
    bad('VBS_does_not_cover_actual_rows',lambda r:r['cold']['fine_metadata']['variable_blocks'].pop())
    bad('nonowned_row_map',lambda r:r['cold']['fine_metadata']['row_indices'].__setitem__(0,5))
    bad('missing_full_column_map',lambda r:r['cold']['fine_metadata']['column_indices'].pop())
    bad('aliased_distinct_map_owners',lambda r:r['cold']['fine_metadata']['ids'].__setitem__(2,r['cold']['fine_metadata']['ids'][1]))
    bad('constant_is_not_SPD_kernel',lambda r:r['cold']['fine_metadata']['nullspace_constants'].__setitem__(0,1))
    bad('unrecorded_private_options',lambda r:r['cold']['fine_metadata'].__setitem__('private_options',True))
    bad('unreviewed_eternal_symmetry',lambda r:r['cold']['fine_metadata'].__setitem__('symmetry_eternal',True))
    bad('wrong_named_option_prefix',lambda r:r['cold']['fine_metadata'].__setitem__('prefix','other_'))
    bad('metadata_snapshot_different_Mat',lambda r:r['cold']['fine_metadata'].__setitem__('matrix_object_id',999))
    bad('initial_cold_has_foreign_history',lambda r:r['cold']['fine_metadata'].__setitem__('history_words',copy.deepcopy(r['warm']['fine_metadata']['history_words'])))
    bad('new_history_wrong_owner',lambda r:r['warm']['fine_metadata']['history_words'].__setitem__(1,999))
    bad('new_history_wrong_state',lambda r:r['warm']['fine_metadata']['history_words'].__setitem__(5,999))
    bad('numeric_only_changes_metadata_refs',lambda r:r['cold_numeric']['fine_metadata']['refs'].__setitem__(0,99))
    bad('missing_fresh_metadata',lambda r:r['fresh_warm_rejection'].pop('metadata_before'))
    bad('negative_metadata_changed',lambda r:r['fresh_warm_rejection']['metadata_after']['refs'].__setitem__(0,99))
    bad('owner_DM_not_back_at_baseline',lambda r:r['metadata_owner_cleanup']['after_matrix_destroy_refs'].__setitem__(0,2))
    bad('owner_L2G_not_back_at_baseline',lambda r:r['metadata_owner_cleanup']['after_matrix_destroy_refs'].__setitem__(1,2))
    bad('fresh_owner_not_back_at_baseline',lambda r:r['fresh_metadata_owner_cleanup']['after_matrix_destroy_refs'].__setitem__(2,2))
    bad('owner_handles_not_destroyed',lambda r:r['metadata_owner_cleanup'].__setitem__('all_owner_handles_destroyed',False))
    bad('fine_handle_not_destroyed',lambda r:r.__setitem__('fine_handle_destroyed',False))
    bad('missing_backend_calibration',lambda r:r.__setitem__('ownership_calibration',None))
    bad('calibration_different_algorithm',lambda r:r['ownership_calibration'].__setitem__('probe_algorithm','other'))
    bad('calibration_different_fine_operand',lambda r:r['ownership_calibration']['probe_operands'].__setitem__(0,999))
    bad('calibration_changed_original_fine',lambda r:r['ownership_calibration']['fine_after']['values'].__setitem__(0,99.))
    bad('calibration_reference_not_restored',lambda r:r['ownership_calibration']['fine_refs'].__setitem__(2,7))
    bad('calibration_claims_wrong_dependency_count',lambda r:r['ownership_calibration'].__setitem__('fine_reference_dependency_count',2))
    bad('calibration_overlaps_formal_events',lambda r:r['ownership_calibration'].__setitem__('outside_formal_event_stage',False))
    bad('calibration_changes_live_factor',lambda r:r['ownership_calibration']['ids_after'].__setitem__(4,999))
    bad('normal_line_extra_product_hold',lambda r:r['notifications'][0].__setitem__('extra_main_product_holds',1))
    bad('normal_drop_assumes_wrong_reference_count',lambda r:r['notifications'][0].__setitem__('calibrated_fine_dependency_release',2))
    bad('pending_line_drops_extra_reference',lambda r:r['notifications'][1]['fine_after'].__setitem__('references',4))
    bad('natural_drop_not_coarse_operands_unset',lambda r:r['notifications'][0].__setitem__('coarse_ksp_operators_set',[True,True]))
    bad('natural_drop_fake_zero_operand',lambda r:r['notifications'][0]['coarse_ksp_operands_after'].__setitem__(0,5))
    bad('history_missing_after_union',lambda r:r['notifications'][0]['metadata_after'].__setitem__('history_words',None))
    bad('union_changed_DM_owner',lambda r:r['notifications'][0]['metadata_after']['ids'].__setitem__(0,999))
    bad('union_leaked_nonmap_metadata',lambda r:r['notifications'][0]['metadata_after']['refs'].__setitem__(3,99))
    bad('union_unbounded_L2G_reference_drift',lambda r:r['notifications'][0]['metadata_after']['refs'].__setitem__(1,99))
    bad('legacy_unsafe_observer',lambda r:r.pop('observer_policy'))
    bad('pending_copies_old_factor_identity',lambda r:r['notifications'][0]['ids'].__setitem__(4,r['cold_numeric']['ids'][4]))
    bad('pending_invents_zero_factor_state',lambda r:r['notifications'][1]['ids'].__setitem__(5,0))
    bad('pending_claims_factor_materialized',lambda r:r['notifications'][0]['coarse_observer'].__setitem__('factor_observed',True))
    bad('pending_wrong_operator_flags',lambda r:r['notifications'][0]['coarse_observer'].__setitem__('operator_flags',[True,False]))
    bad('warm_observer_still_unknown',lambda r:r['warm']['coarse_observer'].__setitem__('factor_observed',False))
    bad('materialized_PC_failed',lambda r:r['cold']['coarse_observer'].__setitem__('pc_failed_reason',1))
    bad('physical_invents_unset_factor',lambda r:r['notifications'][0].__setitem__('coarse_observer',observer(False)),'physical_shared')

    tool.observer_preflight(preflight(),0,1);checks.append(dict(name='synthetic_isolated_unset_getter_preflight',passed=True))
    for name,change in [
        ('preflight_copies_factor_id',lambda v:v['ids'].__setitem__(4,100)),
        ('preflight_factor_event',lambda v:v['events_after'].__setitem__(2,1)),
        ('preflight_touches_original_live_cl',lambda v:v.__setitem__('original_live_objects_used',True)),
        ('preflight_owner_reference_leak',lambda v:v['refs_after'].__setitem__(0,2)),
        ('preflight_PC_lazily_recreated',lambda v:v['pc_ids'].__setitem__(1,100)),
        ('preflight_owner_handle_leaked',lambda v:v.__setitem__('owner_handles_destroyed',False)),
    ]:
        value=preflight();change(value)
        try:tool.observer_preflight(value,0,1)
        except (ValueError,KeyError,TypeError):checks.append(dict(name=name,passed=True))
        else:checks.append(dict(name=name,passed=False))

    def checkpoint_case(name,change=None):
        with tempfile.TemporaryDirectory(prefix='coarse-cache-synthetic-') as temporary:
            directory=Path(temporary)
            (directory/'rank-000000-observer-preflight.json').write_text(json.dumps(preflight()),encoding='utf-8')
            for case in tool.CASES:
                row=fixture(case)
                (directory/('rank-000000-'+case+'-result.json')).write_text(json.dumps(row),encoding='utf-8')
                for phase,payload in tool.checkpoints(row).items():
                    value=dict(kind='ns_exo_coarse_cache_lifecycle_checkpoint',scope='partial_cache_observation_not_admission',rank=0,ranks=1,case=case,phase=phase,payload=payload)
                    (directory/('rank-000000-'+case+'-'+phase+'.json')).write_text(json.dumps(value),encoding='utf-8')
            if change:change(directory)
            try:tool.check(directory,1)
            except (ValueError,KeyError,TypeError,OSError):checks.append(dict(name=name,passed=change is not None))
            else:checks.append(dict(name=name,passed=change is None))
    checkpoint_case('synthetic_complete_phase_files')
    checkpoint_case('missing_numeric_checkpoint',lambda d:(d/'rank-000000-ptap_shared-warm_numeric.json').unlink())
    checkpoint_case('missing_ownership_calibration_checkpoint',lambda d:(d/'rank-000000-ptap_shared-ownership_calibration.json').unlink())
    checkpoint_case('missing_independent_getter_preflight',lambda d:(d/'rank-000000-observer-preflight.json').unlink())
    def empty_payload(directory):
        path=directory/'rank-000000-ptap_shared-warm_numeric.json';value=json.loads(path.read_text());value['payload']={};path.write_text(json.dumps(value),encoding='utf-8')
    checkpoint_case('empty_numeric_checkpoint',empty_payload)
    result=dict(schema_version=1,kind='ns_exo_coarse_cache_checker_controls',passed=all(x['passed'] for x in checks),checks=checks,actual_compute_execution=False,scope='synthetic protocol and dense-oracle counterexamples only; not native/cache/PDE qualification')
    assert not args.output.exists();args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_bytes((json.dumps(result,indent=2)+'\n').encode())
    print(json.dumps(dict(passed=result['passed'],checks=len(checks))));return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
