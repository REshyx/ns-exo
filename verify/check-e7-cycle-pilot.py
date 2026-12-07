#!/usr/bin/env python3
"""Finite eight-run policy and independent SELF proof parser controls, no MPI."""
import copy
import importlib.util
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
def module(name,path):
    spec=importlib.util.spec_from_file_location(name,path);value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value
pilot=module('cycle_pilot',ROOT/'experiments/ddconf/numerics/e7_cycle_pilot.py')
entry=module('cycle_public',ROOT/'experiments/ddconf/run.py')
def dependencies():
    return {name:dict(path='/shared/'+name,observed_ldd_path='/shared/'+name,bytes=10,sha256=pilot.PETSC if name.startswith('libpetsc')else'a'*64,source='ldd')for name in ('libpetsc.so','libmpi.so')}
def plan():
    root=Path('/fixture/app');libs=dependencies()
    return dict(kind='ns_exo_e7_cycle_pilot_preparation',passed=True,limits=pilot.LIMITS,source=dict(commit=pilot.SOURCE,clean=True),project=str(root),campaign='cycle-fixture',python='/fixture/python',rows=pilot.rows(root,'cycle-fixture','/fixture/python'),performance_qualified=False,timings_pool_with_SZ=False,new_MPI=0,libraries=libs,dependency_policy=pilot.library_policy(libs),action_driver=dict(path='/fixture/action',bytes=10,sha256=pilot.ACTION),action_libraries=libs,action_dependency_policy=pilot.library_policy(libs))
def unit_text(mode=None):
    J=[[4,1,0,1],[-1,3,1,0],[0,-1,3,1],[1,0,-1,3]]
    B=[[1/J[i][i]if i==j else 0.0 for j in range(4)]for i in range(4)]
    lines=[]
    for cycle in ('ras','ras2'):
        count=dict(started=4,apply=4,local_pre=4,local_post=4 if cycle=='ras2'else 0,coarse=0,fine_residual_matmult=4 if cycle=='ras2'else 0,restriction=0,coarse_solve=0,prolongation=0)
        if mode=='three-actions':count={k:(3 if v==4 else v)for k,v in count.items()}
        def emit(kind,row):lines.append(kind+' '+' '.join(k+'='+str(v)for k,v in row.items()))
        emit('BENCH cycle_config',dict(cycle=cycle,local_factor_policy='reuse',coarse_present=0,eager_blocks=1))
        for scope in ('solve','lifetime'):
            common=dict(cycle=cycle,scope=scope,solve=1,ranks=1,passed=1)
            emit('BENCH cycle_rank',dict(common,rank=0,**count))
            aggregate=dict(common)
            for k,v in count.items():aggregate.update({k+'_min':v,k+'_max':v,k+'_sum':v})
            emit('BENCH cycle',aggregate)
        emit('BENCH cycle_action_unit',dict(cycle=cycle,dimension=4,passed=1))
        for phase in ('bound','setup_done'):
            emit('BENCH cycle_unit_operators',dict(cycle=cycle,phase=phase,after_A=1,after_P=1,rows=4,cols=4,J_id=12 if cycle=='ras'else 47,A_id=12 if cycle=='ras'else 47,P_id=12 if cycle=='ras'else 47,bound_same_J=1,dm_compute_explicitly_disabled=1))
        for i in range(4):
            for j in range(4):
                expected=B[i][j]if cycle=='ras'else 2*B[i][j]-sum(B[i][a]*J[a][b]*B[b][j]for a in range(4)for b in range(4))
                actual=2*B[i][j]if mode=='2B'and cycle=='ras2'else expected
                if mode=='missing'and cycle=='ras2'and i==j==3:continue
                emit('UNIT',dict(cycle=cycle,row=i,column=j,B=B[i][j],J=J[i][j],expected=expected,actual=actual))
    return '\n'.join(lines)+'\n'

class Controls(unittest.TestCase):
    def test_eight_fixed_rows_and_work_groups(self):
        value=plan();pilot.validate_plan(value);self.assertEqual(len(value['rows']),8)
        self.assertEqual([r['cycle']for r in value['rows']],['ras','ras2','additive','pre-coarse','pre-coarse-post','additive','pre-coarse','pre-coarse-post'])
        self.assertEqual(sum(r['method']=='ras'for r in value['rows']),2)
        for row in value['rows']:
            self.assertEqual(row['argv'][row['argv'].index('--timeout')+1],'120');self.assertIn('--frozen-export',row['argv'])
    def test_no_missing_extra_reorder_or_hidden_physics(self):
        for mode in ('missing','extra','order','override'):
            value=copy.deepcopy(plan())
            if mode=='missing':value['rows'].pop()
            if mode=='extra':value['rows'].append(value['rows'][0])
            if mode=='order':value['rows'].reverse()
            if mode=='override':value['rows'][0]['argv']+=['--','-ksp_rtol','.1']
            with self.subTest(mode=mode),self.assertRaises(ValueError):pilot.validate_plan(value)
    def test_exact_new_source_driver_and_budget_not_old_build(self):
        for mode in ('source','driver','budget','dirty'):
            value=copy.deepcopy(plan())
            if mode=='source':value['source']['commit']='8256b5b437e8d7264873ec7c9696a386649cb120'
            if mode=='driver':value['action_driver']['sha256']='f'*64
            if mode=='budget':value['limits']=dict(value['limits'],controller_seconds=99999)
            if mode=='dirty':value['source']['clean']=False
            with self.subTest(mode=mode),self.assertRaises(ValueError):pilot.validate_plan(value)
    def test_finite_allocation_budget(self):
        self.assertLess(8*(145+15)+60+180+120+60,pilot.LIMITS['controller_seconds'])
        self.assertLess(pilot.LIMITS['controller_seconds'],pilot.LIMITS['native_seconds'])
    def test_valid_independent_nontrivial_local_action_parser(self):
        value=pilot.unit_check(unit_text(),entry);self.assertTrue(value['passed'])
        self.assertGreater(value['checks'][1]['difference_from_B'],1.e-6)
        self.assertGreater(value['checks'][1]['difference_from_2B'],1.e-6)
    def test_fake_2B_missing_entry_or_incorrect_action_count_rejected(self):
        for mode in ('2B','missing','three-actions'):
            with self.subTest(mode=mode),self.assertRaises(ValueError):pilot.unit_check(unit_text(mode),entry)
    def test_nonfinite_unit_value_rejected(self):
        text=unit_text().replace('actual=0.25','actual=nan',1)
        with self.assertRaises(ValueError):pilot.unit_check(text,entry)
    def test_operator_witnesses_missing_placeholder_or_changed_are_rejected(self):
        for bad in ('missing','placeholder','id'):
            text=unit_text()
            if bad=='missing':text='\n'.join(line for line in text.splitlines()if not line.startswith('BENCH cycle_unit_operators'))
            if bad=='placeholder':text=text.replace('rows=4','rows=-1',1)
            if bad=='id':text=text.replace('A_id=12','A_id=13',1)
            with self.subTest(bad=bad),self.assertRaises(ValueError):pilot.unit_check(text,entry)
    def test_no_performance_or_execution_qualification_in_preparation(self):
        for key in ('performance_qualified','timings_pool_with_SZ','new_MPI'):
            value=plan();value[key]=True
            with self.subTest(key=key),self.assertRaises(ValueError):pilot.validate_plan(value)
if __name__=='__main__':unittest.main(verbosity=2)
