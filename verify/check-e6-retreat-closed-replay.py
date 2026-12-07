#!/usr/bin/env python3
"""Do not promote the failed retreat native or discard its calibration failure."""
import argparse
import copy
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'experiments/ddconf/numerics'))
import e6_retreat_closed_replay as closed


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();checks=[]
    native=dict(jobId='2193525',state='FAILED',exitCode=10001,jobExitCode=1)
    result=dict(native_job_id='2193525',passed=False,inputs_unchanged=True,source_unchanged=True,
        libraries_unchanged=True,libraries_before={'observed':'same'},libraries_after={'observed':'same'},
        pde_executed=False,performance_qualified=False,rows=[dict(label='025',generation_passed=True,
        fe_support_observed=True,passed=False,error='ValueError: Original quarter point-support calibration differs;retain actual failure',
        empty_columns=3,fully_empty_interior_points=[]),
        *[dict(label=label,generation_passed=True,fe_support_observed=True,passed=True,empty_columns=0) for label in ('050','100')]])
    closure=dict(passed=False,original_run_exit_code=1,closure_passed=True)
    closed.original_failed_state(native,result,closure);checks.append('Synthetic failed overall plus separately completed actual-row schema')
    for where,key,value in [('native','jobId','different'),('native','state','SUCCEEDED'),('native','exitCode',0),
            ('native','jobExitCode',0),('result','passed',True),('result','inputs_unchanged',False),
            ('result','source_unchanged',False),('result','libraries_unchanged',False),
            ('result','libraries_after',{'different':1}),('result','pde_executed',True),
            ('result','performance_qualified',True),('closure','passed',True),
            ('closure','original_run_exit_code',0),('closure','closure_passed',False)]:
        n,r,c=copy.deepcopy(native),copy.deepcopy(result),copy.deepcopy(closure)
        {'native':n,'result':r,'closure':c}[where][key]=value
        try:closed.original_failed_state(n,r,c)
        except ValueError:checks.append('Rejected '+where+'.'+key)
        else:raise AssertionError('Accepted '+where+'.'+key)
    for key,value in [('passed',True),('empty_columns',4),('fully_empty_interior_points',[22]),('error','ignored')]:
        altered=copy.deepcopy(result);altered['rows'][0][key]=value
        try:closed.original_failed_state(native,altered,closure)
        except ValueError:checks.append('Original quarter failure retained: '+key)
        else:raise AssertionError('Accepted overwritten quarter '+key)
    for label in (1,2):
        altered=copy.deepcopy(result);altered['rows'][label]['fe_support_observed']=False
        try:closed.original_failed_state(native,altered,closure)
        except ValueError:checks.append('Missing measured FE '+str(label))
        else:raise AssertionError('Accepted unmeasured FE')
    with args.output.open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(dict(kind='ns_exo_e6_retreat_closed_schema_controls',passed=True,checks=checks,
            synthetic_schema_only=True,numerical_gate_changed=False,actual_retreat_run_replayed=False),stream,indent=2);stream.write('\n')
    print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':main()
