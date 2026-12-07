"""Synthetic parser/refusal controls; no calculation or qualification."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import tempfile

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('closed_bdf2',ROOT/'experiments/ddconf/numerics/closed_bdf2_work_by_step.py')
tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)


def fixture():
 lines=['BENCH ready setup_s=20','0 TS dt 0.001 time 0.','[timing t=0.000s +0.000s] TS step=0 t=0.']
 solve=0
 for step in range(1,4):
  for sub in range(2 if step==1 else 1):
   solve+=1
   begin=step-1+sub*.25+.1;end=begin+.1
   lines+=['0 SNES Function norm 1.0',f'[timing t={begin:.3f}s +0.100s] IJacobian begin',f'[timing t={end:.3f}s +0.100s] IJacobian 0.099s',
    'BENCH coarse_factor wall_s=0.01',f'BENCH linear composition=multiplicative solve={solve} iterations=1 reason=CONVERGED_RTOL rhs_norm=1 estimated_residual=1e-5 true_residual=1e-5 true_relative=1e-5 target=0.0001 passed=1 wall_s=0.1',
    '1 SNES Function norm 1e-7','Nonlinear solve converged due to CONVERGED_FNORM_ABS iterations 1']
  lines += [f'{step} TS dt 0.001 time {step*.001}',f'[timing t={step:.3f}s +1.000s] TS step={step} t={step*.001}']
 lines+=['BENCH transient reason=CONVERGED_ITS accepted=3 rejected=0 newton_iterations=4 linear_iterations=4 time=0.003 solution_norm=1 wall_s=3.01']
 return '\n'.join(lines)


def main():
 p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--actual-report',type=Path);a=p.parse_args();checks=[]
 def check(name,value):
  assert value,name
  checks.append(dict(name=name,passed=True))
 def reject(name,call):
  try:call()
  except(ValueError,KeyError,TypeError):checks.append(dict(name=name,passed=True));return
  raise AssertionError(name)
 options={'-ksp_rtol':'1e-4','-ksp_atol':'1e-6'};text=fixture();v=tool.parse_log(text,options)
 check('two-startup-SNES-inside-first-accepted-step',[len(s['snes_calls'])for s in v['accepted_steps']]==[2,1,1])
 check('four-SNES-are-three-accepted-steps',len(v['snes_calls'])==4 and len(v['accepted_steps'])==3 and [s['newton_iterations']for s in v['accepted_steps']]==[2,1,1])
 check('ready-outside-TS-and-first-Jacobian-inside-step1',v['ready']['setup_seconds']==20 and v['TSSolve_seconds']==3.01 and v['first_IJacobian']['accepted_step']==1)
 check('no-fabricated-full-KSP-or-SNES-timers',all(k['full_KSPSolve_seconds']is None for k in v['ksp_solves'])and all(s['whole_SNESSolve_seconds']is None for s in v['snes_calls']))
 check('short-SNES-bound-retained',tool.parse_log(text.replace('1 SNES Function norm 1e-7','1 SNES Function norm < 1.e-11'),options)['snes_calls'][0]['norms'][-1]['printed_function_norm_upper_bound']==1e-11)
 bad=[('printed-pass-cannot-hide-bad-trueR',text.replace('true_residual=1e-5','true_residual=1e-2',1)),('forged-target',text.replace('target=0.0001','target=0.01',1)),
 ('duplicate-solve-ID',text.replace('solve=2','solve=1')),('one-rejected-step',text.replace('rejected=0','rejected=1')),('wrong-accepted-total',text.replace('accepted=3','accepted=4')),
 ('wrong-linear-total',text.replace('linear_iterations=4','linear_iterations=5')),('wrong-Newton-total',text.replace('newton_iterations=4','newton_iterations=5')),
 ('missing-SNES-reason',text.replace('Nonlinear solve converged due to CONVERGED_FNORM_ABS iterations 1','',1)),
 ('failed-SNES-reason',text.replace('CONVERGED_FNORM_ABS','DIVERGED_MAX_IT',1)),('missing-callback-end',text.replace('[timing t=0.200s +0.100s] IJacobian 0.099s','',1)),
 ('wrong-physical-endpoint',text.replace('TS step=3 t=0.003','TS step=3 t=0.0031')),('missing-TS-step',text.replace('[timing t=2.000s +1.000s] TS step=2 t=0.002',''))]
 for name,data in bad:reject(name,lambda data=data:tool.parse_log(data,options))
 base=dict(job_id='a',ranks=128,method='hand',comparison_group='same',TSSolve_seconds=6,accepted_steps=v['accepted_steps'])
 other=dict(base,job_id='b',ranks=256,TSSolve_seconds=3)
 check('same-method-version-pair',tool.compare_runs([base,other])[0]['TSSolve_time_ratio_p128_over_p256']==2)
 check('different-method-not-paired',tool.compare_runs([base,dict(other,method='centerline')])==[])
 mixed=tool.compare_runs([base,dict(other,comparison_group='different-build')])[0]
 check('cross-build-ratio-null-not-pooled',not mixed['same_build_profile_inputs_runtime_contract']and mixed['TSSolve_time_ratio_p128_over_p256']is None and mixed['steps']==[])
 changed=copy.deepcopy(other);changed['accepted_steps'][0]['ksp_solves'][0]['iterations']=2
 check('unequal-work-not-normalized-away',tool.compare_runs([base,changed])[0]['steps'][0]['iteration_work_matches']is False)
 with tempfile.TemporaryDirectory()as d:
  root=Path(d);f=root/'record';f.write_text('{}',encoding='utf-8');ref=tool.fp(f);idx=root/'index.json';idx.write_text(json.dumps([dict(remote_path='/closed/original',archive_path=str(f),bytes=ref['bytes'],sha256=ref['sha256'])]),encoding='utf-8')
  index=tool.fp(idx);originals=tool.Originals([index]);check('closed-only-original-resolution',originals.json('/closed/original')=={})
  reject('no-live-path-fallback',lambda:originals.local(str(f)))
  f.write_text('{"changed":1}',encoding='utf-8');reject('closed-content-drift',lambda:tool.Originals([index]))
  reject('changed-after-initial-validation',lambda:originals.json('/closed/original'))
  for i,b in enumerate([b'{"x":1e999}',b'{"x":NaN}',b'{"x":1,"x":2}']):
   q=root/str(i);q.write_bytes(b);reject('strict-json-'+str(i),lambda q=q:tool.read(q))
 if a.actual_report:
  report=tool.read(a.actual_report)
  check('actual-two-independent-exact-reference-matches',len(report['existing_report_checks'])==2 and all(r['all_existing_fields_exactly_equal']for r in report['existing_report_checks']))
  check('actual-28-KSP-targets',[len(r['ksp_solves'])for r in report['runs']]==[14,14]and all(k['true_target_passed']for r in report['runs']for k in r['ksp_solves']))
  check('actual-no-cross-method-performance-ratio',report['same_method_cross_P_pairs']==[])
 tool.save(a.output,dict(passed=True,checks=checks,new_MPI=0,new_queries=0,scope='Synthetic parser/version-pairing refusals and closed-original report checks; no new runtime/PDE acceptance'))
 print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':main()
