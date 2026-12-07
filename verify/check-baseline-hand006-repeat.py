"""Bounded synthetic source/metadata controls; no new calculation accepted."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('ordinary_hand_repeat',ROOT/'experiments/ddconf/numerics/large_baseline_hand006_repeat.py')
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    checks = []
    def check(name,value):
        assert value,name
        checks.append(dict(name=name,passed=True))
    def reject(name,call):
        try:
            call()
        except (ValueError,KeyError,TypeError):
            checks.append(dict(name=name,passed=True))
            return
        raise AssertionError(name)
    expected = dict(case='fine1-red1-cache',method='hand',phase='linear',profile='controlled',role='formal',ranks=256,threads_per_rank=1)
    names = [tool.PRIOR,'linear-p256-hand-005','linear-p256-centerline-006']+['preserved-%02d'%n for n in range(30)]
    plan = dict(kind='ns_exo_large_run_audit_plan',schema_version=1,expected_cohort=dict(source_commit=tool.COHORT),runtime_contract=dict(mode='require_performance'),
                runs=[dict(id=n,directory='/synthetic/campaign/'+n,expected=expected) for n in names],original_marker={'preserved':True})
    parent = dict(kind='ns_exo_final_solver_final',passed=True,performance_qualified=True,runtime_contract_passed=True,numerical_and_original_evidence_acceptance=True,selected_run=dict(plan_id=tool.PRIOR))
    refs = dict(parent_plan=dict(path='/synthetic/plan',bytes=tool.PARENT_BYTES,sha256=tool.PARENT_SHA),accepted_parent_final=dict(path='/synthetic/final',bytes=1,sha256='1'*64),formal_source_index=dict(path='/synthetic/index',bytes=215272,sha256=tool.SDK_INDEX))
    result = tool.revision(plan,parent,refs)
    check('preserves-all33-fields-and-rows',result['runs'][:33] == plan['runs'] and result['original_marker'] == plan['original_marker'])
    check('new34th-ordinary-default2',result['runs'][-1]['id'] == tool.NEW and result['runs'][-1]['runtime_observation_policy']['seconds'] == 2 and result['runs'][-1]['runtime_observation_policy']['pool_with_default_2s'] is True)
    check('no-future-acceptance-or-observation',result['baseline_hand006_default2_repeat']['future_run_accepted'] is False and result['baseline_hand006_default2_repeat']['observed_main_runtime_audit_seconds'] is None)
    for key in ('passed','performance_qualified','runtime_contract_passed','numerical_and_original_evidence_acceptance'):
        changed = copy.deepcopy(parent);changed[key] = False
        reject('reject-failed-parent-'+key,lambda changed=changed:tool.revision(plan,changed,refs))
    for name,key,value in [('wrong-parent-plan','parent_plan','0'*64),('wrong-SDK','formal_source_index','0'*64)]:
        changed = copy.deepcopy(refs);changed[key]['sha256'] = value
        reject(name,lambda changed=changed:tool.revision(plan,parent,changed))
    changed = copy.deepcopy(plan);changed['runs'][-1]['id'] = tool.NEW
    reject('reject-occupied-ID',lambda:tool.revision(changed,parent,refs))
    changed = copy.deepcopy(parent);changed['selected_run']['plan_id'] = 'linear-p128-hand-004'
    reject('reject-crossed-P-parent',lambda:tool.revision(plan,changed,refs))
    with tempfile.TemporaryDirectory() as directory:
        for index,data in enumerate([b'{"x":1e999}',b'{"x":1,"x":2}',b'{"x":NaN}',b'']):
            p = Path(directory)/str(index);p.write_bytes(data)
            reject('strict-small-json-%d'%index,lambda p=p:tool.read(p))
    with args.output.open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(dict(passed=True,checks=checks,scope='Synthetic metadata only; actual original prerequisites remain required',new_MPI=0,new_submissions=0,new_queries=0),stream,indent=2)
        stream.write('\n')
    print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__ == '__main__':
    main()
