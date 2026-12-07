#!/usr/bin/env python3
"""Pure-metadata refusal controls; no compiler, MPI, scheduler or PDE calls."""
import argparse
import copy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'experiments/ddconf'))
import coarse_cache_lifecycle as tool


def main():
    parser = argparse.ArgumentParser(description=__doc__); parser.add_argument('--output', type=Path, required=True); args = parser.parse_args()
    value = dict(kind='ns_exo_coarse_cache_plan', scope=tool.SCOPE, mode='plan-only', ranks=4, platform='szcs',
                 runtime_environment=tool.RUNTIME.copy(), expected_actual_nodes=1, timeout_seconds=180, controller_timeout_seconds=780,
                 native_timeout_seconds=900, cohort=copy.deepcopy(tool.COHORT), platform_env={'sha256':tool.COHORT['profile_sha256']},
                 expected_cases=list(tool.checker().CASES), extraction_policy='explicit_initial_singleis_then_owner_commit_v1',
                 driver={'path':'/synthetic/build/coarse_cache_lifecycle'}, run_output='/synthetic/run', pde_qualified=False, performance_qualified=False)
    value['argv'] = ['bash',str(tool.ROOT / 'experiments/ddconf/platforms/launch.sh'),'szcs','4',value['driver']['path'],
                     '-skip_petscrc','-qual_output_dir',str(Path(value['run_output']) / 'products')]
    checks=[]
    tool.plan_contract(value); checks.append(dict(name='synthetic_exact_plan_policy',passed=True))
    def bad(name,mutation):
        row=copy.deepcopy(value); mutation(row)
        try:tool.plan_contract(row)
        except (ValueError,TypeError,KeyError):checks.append(dict(name=name,passed=True))
        else:checks.append(dict(name=name,passed=False))
    bad('unreviewed_source',lambda v:v['cohort'].__setitem__('source_commit','0'*40))
    bad('wrong_numeric_sources',lambda v:v['cohort'].__setitem__('numerical_sources_sha256','0'*64))
    bad('wrong_build',lambda v:v['cohort'].__setitem__('build_sha256','0'*64))
    bad('wrong_profile',lambda v:v['platform_env'].__setitem__('sha256','0'*64))
    bad('wrong_owner',lambda v:v['cohort'].__setitem__('owner_sha256','0'*64))
    bad('unbounded_child',lambda v:v.__setitem__('timeout_seconds',0))
    bad('extended_child',lambda v:v.__setitem__('timeout_seconds',181))
    bad('extended_controller',lambda v:v.__setitem__('controller_timeout_seconds',781))
    bad('extended_native',lambda v:v.__setitem__('native_timeout_seconds',901))
    bad('bool_rank',lambda v:v.__setitem__('ranks',True))
    bad('unsupported_large_rank',lambda v:v.__setitem__('ranks',128))
    bad('different_transport',lambda v:v['runtime_environment'].__setitem__('UCX_TLS','all'))
    bad('multiple_nodes',lambda v:v.__setitem__('expected_actual_nodes',2))
    bad('missing_distinct_post_negative',lambda v:v['expected_cases'].remove('ptap_independent_post'))
    bad('legacy_extraction',lambda v:v.__setitem__('extraction_policy','legacy-unhinted'))
    bad('unrecorded_extra_argv',lambda v:v['argv'].extend(['-ksp_rtol','1e-2']))
    bad('no_skip_petscrc',lambda v:v['argv'].remove('-skip_petscrc'))
    bad('wrong_output',lambda v:v['argv'].__setitem__(-1,'/other'))
    bad('pde_scope_overclaim',lambda v:v.__setitem__('pde_qualified',True))
    bad('performance_scope_overclaim',lambda v:v.__setitem__('performance_qualified',True))
    deps={key:{'path':'/synthetic/'+key,'bytes':1,'sha256':'a'*64} for key in tool.common.PETSC_KEYS}
    deps['actual_libpetsc']['resolved_path']='/synthetic/actual-lib.so'
    evidence=dict(passed=True,status='passed',actual_ranks=4,binding_check={'passed':True},transport_environment_check={'passed':True},
                  hosts=['synthetic-host'],rank_records=[dict(rank=r,host='synthetic-host',transport_environment={'values':{'UCX_TLS':'tcp,sm,self'}}) for r in range(4)],dependency=deps)
    tool.validate_launch(evidence,value,{'dependencies':deps});checks.append(dict(name='synthetic_complete_launch_policy',passed=True))
    for name,mutation in [
        ('failed_launch',lambda v:v.__setitem__('passed',False)),
        ('failed_binding',lambda v:v['binding_check'].__setitem__('passed',False)),
        ('missing_rank',lambda v:v['rank_records'].pop()),
        ('duplicate_rank',lambda v:v['rank_records'][3].__setitem__('rank',0)),
        ('wrong_actual_tcp',lambda v:v['rank_records'][3]['transport_environment']['values'].__setitem__('UCX_TLS','all')),
        ('wrong_actual_lib',lambda v:v['dependency']['actual_libpetsc'].__setitem__('sha256','b'*64)),
        ('wrong_actual_lib_path',lambda v:v['dependency']['actual_libpetsc'].__setitem__('resolved_path','/other')),
    ]:
        row=copy.deepcopy(evidence);mutation(row)
        try:tool.validate_launch(row,value,{'dependencies':deps})
        except (ValueError,TypeError,KeyError):checks.append(dict(name=name,passed=True))
        else:checks.append(dict(name=name,passed=False))
    result=dict(schema_version=1,kind='ns_exo_coarse_cache_controller_controls',passed=all(row['passed'] for row in checks),checks=checks,
                scope='synthetic protocol controls only; no actual candidate/build/probe/native acceptance',actual_compile=False,actual_MPI=False)
    tool.save(args.output,result);print(json.dumps(dict(passed=result['passed'],checks=len(checks))))
    return 0 if result['passed'] else 1


if __name__ == '__main__':raise SystemExit(main())
