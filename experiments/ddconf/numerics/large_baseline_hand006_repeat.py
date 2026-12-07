#!/usr/bin/env python3
"""Append one ordinary baseline P256 hand repeat to the exact closed 33 plan.

Metadata only; the original immutable formal SDK003 performs prepare/run/finalize.
"""
import argparse
import copy
import hashlib
import json
import math
from pathlib import Path, PurePosixPath

PARENT_SHA = '87279ce2e5a5e728ff0be8c1cbbbdeab08f7a6f9e4ddf3fdab6eb462c926b5be'
PARENT_BYTES = 75444
COHORT = '4c6568e0f26e07753e51864671a60892e298b376'
SDK_INDEX = '87bcac75820c391d678796246b552a2ec8e6e25b7175efaef37e4e92b06b0fab'
NEW = 'linear-p256-hand-006'
PRIOR = 'linear-p256-hand-004'


def require(value,message):
    if not value:
        raise ValueError(message)


def fingerprint(path):
    path = Path(path)
    before = path.stat()
    require(path.is_file() and 0 < before.st_size <= 32*1024**2,'Bounded original metadata required')
    with path.open('rb') as stream:
        data = stream.read(before.st_size+1)
    after = path.stat()
    require(len(data) == before.st_size and
            (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns) ==
            (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns),'Metadata changed during read')
    return dict(path=str(path.resolve()),bytes=len(data),sha256=hashlib.sha256(data).hexdigest())


def read(path):
    row = fingerprint(path)
    with Path(path).open('rb') as stream:
        data = stream.read(row['bytes']+1)
    require(len(data) == row['bytes'] and hashlib.sha256(data).hexdigest() == row['sha256'],'Metadata changed')
    def pairs(items):
        result = {}
        for key,value in items:
            require(key not in result,'Duplicate JSON key')
            result[key] = value
        return result
    def real(token):
        value = float(token)
        require(math.isfinite(value),'Nonfinite JSON number')
        return value
    def constant(token):
        raise ValueError('Nonfinite JSON constant')
    return json.loads(data,object_pairs_hook=pairs,parse_float=real,parse_constant=constant)


def revision(plan,parent_final,refs):
    require(set(refs) == {'parent_plan','accepted_parent_final','formal_source_index'},'Exact small proof set required')
    require(refs['parent_plan'].get('sha256') == PARENT_SHA and refs['parent_plan'].get('bytes') == PARENT_BYTES and
            refs['formal_source_index'].get('sha256') == SDK_INDEX,'Exact33 plan and original SDK003 required')
    require(plan.get('kind') == 'ns_exo_large_run_audit_plan' and plan.get('schema_version') == 1 and
            plan.get('expected_cohort',{}).get('source_commit') == COHORT and
            plan.get('runtime_contract',{}).get('mode') == 'require_performance' and len(plan['runs']) == 33,
            'Original baseline strict33 plan required')
    ids = [row['id'] for row in plan['runs']]
    require(len(set(ids)) == 33 and NEW not in ids and PRIOR in ids and
            'linear-p256-hand-005' in ids and 'linear-p256-centerline-006' in ids,'New repeat must preserve both existing retries')
    require(parent_final.get('kind') == 'ns_exo_final_solver_final' and
            all(parent_final.get(key) is True for key in ('passed','performance_qualified','runtime_contract_passed','numerical_and_original_evidence_acceptance')) and
            parent_final['selected_run']['plan_id'] == PRIOR,'Actual accepted same-P/method hand004 required')
    original = next(row for row in plan['runs'] if row['id'] == PRIOR)
    require(original['expected'] == dict(case='fine1-red1-cache',method='hand',phase='linear',profile='controlled',role='formal',ranks=256,threads_per_rank=1),
            'Original ordinary hand004 labels differ')
    result = copy.deepcopy(plan)
    row = copy.deepcopy(original)
    directory = PurePosixPath(row['directory']).with_name(NEW)
    row.update(id=NEW,directory=str(directory),plan_origin='root_approved_additional_default2_baseline_repeat',
               runtime_observation_policy=dict(schema_version=1,kind='ns_exo_runtime_observation_policy',
                   policy_id='baseline-p256-hand-006-default2-v1',seconds=2,strict_linear_prerequisite=PRIOR,pool_with_default_2s=True))
    row['runtime_evidence'] = dict(execution_path=str(directory.parent/'runtime-evidence'/NEW/'runtime-execution.json'),status='not_observed_by_repeat_revision')
    result['runs'].append(row)
    result['baseline_hand006_default2_repeat'] = dict(schema_version=1,kind='ns_exo_baseline_default2_repeat_revision',passed=True,
        metadata_only=True,run_id=NEW,strict_linear_prerequisite=PRIOR,inputs=copy.deepcopy(refs),generator=fingerprint(__file__),
        requested_main_runtime_audit_seconds=2,delivery='Original immutable SDK003 bootstrap/public path; no explicit10s policy or new launcher.',
        observed_main_runtime_audit_seconds=None,original_failures_and_10s_observation_preserved=True,future_run_accepted=False,
        performance_qualified=False,new_MPI=0,new_submissions=0,new_queries=0,
        timing_scope='Require actual2s launcher and complete original strict acceptance before inclusion with baseline2s measurements.')
    require(result['runs'][:-1] == plan['runs'] and all(result[key] == value for key,value in plan.items() if key != 'runs'),'Original33 content changed')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--refs',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    require(not args.output.exists(),'Fresh output required')
    refs = read(args.refs)
    require(set(refs) == {'parent_plan','accepted_parent_final','formal_source_index'},'Exact small proof set required')
    for row in refs.values():
        actual = fingerprint(row['path'])
        require(all(actual[key] == row[key] for key in ('bytes','sha256')),'Original metadata identity differs')
    result = revision(read(refs['parent_plan']['path']),read(refs['accepted_parent_final']['path']),refs)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(result,stream,indent=2,ensure_ascii=False,allow_nan=False)
        stream.write('\n')
    print(json.dumps(dict(passed=True,rows=34,run_id=NEW,output=fingerprint(args.output),new_MPI=0,new_submissions=0,new_queries=0)))


if __name__ == '__main__':
    main()
