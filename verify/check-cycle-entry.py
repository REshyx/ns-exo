#!/usr/bin/env python3
"""Public CLI/counter evidence controls; these do not qualify a real PC apply."""
import copy
import importlib.util
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('cycle_entry',ROOT/'experiments/ddconf/run.py');entry=importlib.util.module_from_spec(spec);spec.loader.exec_module(entry)
CYCLES=('ras','ras2','additive','pre-coarse','pre-coarse-post')
def arguments(cycle=None,method='ras',extra=None):
    argv=['run','--experiment','E7','--case','y30','--method',method,'--phase','linear','--platform','local','--ranks','4','--campaign','cycle-unit','--run-id','one']
    if cycle is not None:argv+=['--cycle',cycle]
    return entry.parse_arguments(argv+(extra or []))
def observations(cycle,ranks=4):
    local=cycle in ('ras','ras2');post=cycle in ('ras2','pre-coarse-post');matvec=2 if cycle=='pre-coarse-post'else int(cycle in('ras2','pre-coarse'))
    counts=dict(started=3,apply=3,local_pre=3,local_post=3*post,coarse=0 if local else 3,fine_residual_matmult=3*matvec,restriction=0 if local else 3,coarse_solve=0 if local else 3,prolongation=0 if local else 3)
    value={'cycle_config':[dict(cycle=cycle,local_factor_policy='reuse',coarse_present='0'if local else '1',eager_blocks='1')],'cycle':[],'cycle_rank':[]}
    for scope in ('solve','lifetime'):
        row=dict(cycle=cycle,scope=scope,solve='1',ranks=str(ranks),passed='1')
        value['cycle_rank'] += [dict(row,rank=str(rank),**{k:str(v)for k,v in counts.items()})for rank in range(ranks)]
        aggregate=dict(row)
        for k,v in counts.items():aggregate.update({k+'_min':str(v),k+'_max':str(v),k+'_sum':str(v*ranks)})
        value['cycle'].append(aggregate)
    return value

class Controls(unittest.TestCase):
    def test_default_path_unchanged(self):
        args=arguments();self.assertIsNone(args.cycle);self.assertEqual(args.composition,'multiplicative')
    def test_composition_family_is_explicit(self):
        for cycle in CYCLES:
            args=arguments(cycle);self.assertEqual(args.composition,'additive'if cycle=='additive'else'multiplicative')
        with self.assertRaises(SystemExit):arguments('pre-coarse',extra=['--composition','additive'])
    def test_structural_override_rejected(self):
        with self.assertRaises(entry.Invalid):entry.validate_extra(['-bench_cycle','ras2'])
    def test_all_five_complete_evidence_shapes(self):
        for cycle in CYCLES:
            with self.subTest(cycle=cycle):self.assertTrue(entry.accept_cycle_counts(observations(cycle),cycle,4)['passed'])
    def test_no_stats_unknown_or_wrong_rank_count_is_not_pass(self):
        for expected in (None,1,8):self.assertFalse(entry.accept_cycle_counts(observations('pre-coarse'),'pre-coarse',expected)['passed'])
        self.assertFalse(entry.accept_cycle_counts({},'pre-coarse',4)['passed'])
        self.assertFalse(entry.accept_cycle_counts(observations('pre-coarse'),'unknown',4)['passed'])
    def test_extra_or_missing_or_duplicate_rank_rejected(self):
        for mode in ('missing','duplicate','extra','scope'):
            value=observations('ras2')
            if mode=='missing':value['cycle_rank'].pop()
            if mode=='duplicate':value['cycle_rank'][-1]['rank']='0'
            if mode=='extra':value['cycle_rank'].append(copy.deepcopy(value['cycle_rank'][0]))
            if mode=='scope':value['cycle_rank'][-1]['scope']='diagnostic'
            with self.subTest(mode=mode):self.assertFalse(entry.accept_cycle_counts(value,'ras2',4)['passed'])
    def test_bad_measured_local_coarse_matvec_and_summary_rejected(self):
        for key in ('local_pre','local_post','coarse','fine_residual_matmult','restriction','coarse_solve','prolongation','started','passed'):
            value=observations('pre-coarse-post');value['cycle_rank'][0][key]='0'
            with self.subTest(key=key):self.assertFalse(entry.accept_cycle_counts(value,'pre-coarse-post',4)['passed'])
        value=observations('pre-coarse-post');value['cycle'][0]['apply_sum']='13'
        self.assertFalse(entry.accept_cycle_counts(value,'pre-coarse-post',4)['passed'])
    def test_semantic_bad_counter_not_accepted(self):
        for bad in ('NaN','-1','3.0',None,True,'1'*19):
            value=observations('ras');value['cycle_rank'][0]['apply']=bad
            with self.subTest(bad=bad):self.assertFalse(entry.accept_cycle_counts(value,'ras',4)['passed'])
    def test_unsupported_phase_and_coarse_mismatch_rejected_before_inputs(self):
        data=entry.read_json(ROOT/'experiments/ddconf/manifest.json')
        for cycle,method,phase in [('ras2','coarse-on','linear'),('additive','ras','linear'),('pre-coarse','parmmg','linear'),('ras','ras','transient')]:
            args=arguments(cycle,method);args.phase=phase
            with self.subTest(cycle=cycle,method=method,phase=phase),self.assertRaises(entry.Invalid):entry.solver_argv(ROOT,data,args,ROOT/'runs/unused-cycle-fixture')
    def test_valid_new_public_options_and_no_local_coarse_inputs(self):
        data=entry.read_json(ROOT/'experiments/ddconf/manifest.json')
        for cycle,method in [('ras','ras'),('ras2','ras'),('pre-coarse','coarse-on'),('additive','centerline'),('pre-coarse-post','centerline')]:
            args=arguments(cycle,method);options,closure,_=entry.solver_argv(ROOT,data,args,ROOT/'runs/unused-cycle-fixture')
            self.assertEqual(options[options.index('-bench_cycle')+1],cycle)
            if method=='ras':
                self.assertNotIn('-mesh_coarse',options);self.assertNotIn('-centerline',options)
                self.assertFalse(any('coarse' in path.name or path.suffix=='.graph'for path in closure))

if __name__=='__main__':unittest.main(verbosity=2)
