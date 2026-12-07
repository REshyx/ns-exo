"""Finite local arithmetic, archive identity and zero-case controls."""
import argparse
import copy
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'experiments/ddconf/numerics'))
spec=importlib.util.spec_from_file_location('ray',ROOT/'experiments/ddconf/numerics/coarse_correction_residual_ray.py')
tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)


def fixture(root, change=None):
    root.mkdir();raw=root/'raw';(raw/'observations').mkdir(parents=True)
    native=dict(data=dict(successData=[dict(jobId=2193608,state='SUCCEEDED',exitCode=0,jobExitCode=0)]))
    if change:change(native['data']['successData'][0])
    n=raw/'observations/terminal.stdout';n.write_text(json.dumps(native),encoding='utf-8')
    ref=tool.fe.fp(n);index={'observations/terminal.stdout':dict(ref,path='/native/original')}
    empty=raw/'empty';empty.write_bytes(b'');index['empty']=dict(tool.fe.fp(empty),path='/native/empty')
    (raw/'closed-index.json').write_text(json.dumps(index),encoding='utf-8')
    tar=root/'archive.tar.gz';tar.write_bytes(b'fixture archive bytes')
    receipt=root/'receipt.json';receipt.write_text(json.dumps(dict(original_count=2,native=dict(job=tool.JOB,files=2,archive=tool.fe.fp(tar)))),encoding='utf-8')
    return raw,receipt,tar,'observations/terminal.stdout',30


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--actual-report',type=Path)
    a=p.parse_args();checks=[]
    def check(name,ok):
        if not ok:raise AssertionError(name)
        checks.append(name)
    def reject(name,call):
        try:call()
        except (OSError,ValueError,KeyError,TypeError,ArithmeticError):checks.append(name);return
        raise AssertionError('Accepted '+name)
    r=[1.,0.];q=[4.,0.];c=tool.coefficients(r,q)
    check('overshoot-exact-coefficients', c['r_dot_Jc']==4 and c['Jc_squared']==16 and c['direction_cosine']==1.)
    check('unconstrained-and-bounded-quarter',c['unconstrained_minimum_weight']==c['unit_interval_minimum_weight']==.25)
    check('unit-worsening-is-retained',tool.evaluate(r,q,c,1)['direct_r_minus_alpha_Jc_norm']==3 and c['unit_increases_squared_residual'])
    check('quarter-is-exact-zero',tool.evaluate(r,q,c,.25)['direct_r_minus_alpha_Jc_norm']==0)
    for name,x,y,expected in (
        ('negative-direction',[1.],[-2.],(-.5,0.)),
        ('upper-interval-clamp',[1.],[.25],(4.,1.)),
        ('orthogonal',[1.,0.],[0.,1.],(0.,0.))):
        coef=tool.coefficients(x,y)
        check(name,(coef['unconstrained_minimum_weight'],coef['unit_interval_minimum_weight'])==expected)
    for name,x,y,status in (
        ('zero-direction',[1.],[0.],'zero_Jc'),('zero-residual',[0.],[1.],'zero_residual'),('both-zero',[0.],[0.],'zero_residual')):
        coef=tool.coefficients(x,y);value=tool.evaluate(x,y,coef,0.)
        check(name,coef['direction_cosine']is None and coef['cosine_status']==status and value['quadratic_verified'])
    z=tool.coefficients([1.],[0.]);check('zero-Jc-nonunique-not-fake-weight',z['unconstrained_minimum_weight']is None and z['unit_interval_minimum_weight']==0 and z['unit_interval_status']=='all_weights_tied_canonical_zero')
    z=tool.coefficients([0.],[1.]);check('zero-ratio-denominator-preserved',tool.evaluate([0.],[1.],z,1)['residual_ratio']['value']is None and tool.evaluate([0.],[1.],z,1)['residual_ratio']['status']=='zero_denominator')
    bad=dict(c);bad['r_dot_Jc']+=1
    reject('forged-quadratic-coefficient',lambda:tool.evaluate(r,q,bad,1))
    reject('wrong-vector-size',lambda:tool.coefficients([1.],[1.,2.]))
    reject('empty-ray',lambda:tool.coefficients([],[]))
    reject('nonfinite-input',lambda:tool.coefficients([1.],[float('nan')]))
    reject('overflow-is-not-zero',lambda:tool.coefficients([1.e200],[1.e200]))
    reject('underflow-is-not-zero-direction',lambda:tool.coefficients([1.],[1.e-200]))
    reject('nonfinite-weight',lambda:tool.evaluate(r,q,c,float('inf')))
    J=[((0,2.),(1,1.)),((0,-1.),(1,3.))];ras=[.25,-.5];b=[2.,-1.]
    stored,_=tool.fe.residual(J,b,ras);correction=[.7,-.2]
    scan=tool.scan(J,b,ras,stored,correction)
    check('independent-direct-and-quadratic-all-probes',all(p['quadratic_verified']and p['true_updated_vs_saved_ray_verified']for p in scan['probes'].values()))
    check('direct-matrix-vector-coefficients',math.isclose(scan['coefficients']['Jc_squared'],1.2**2+(-1.3)**2,rel_tol=2.e-15))
    check('finite-grid-has-original-unit',set(scan['probes'])=={'zero','quarter','half','three_quarters','unit','unconstrained_minimum','unit_interval_minimum'})
    null=tool.scan([((0,0.),)],[1.],[0.],[1.],[2.])
    check('nonzero-nullspace-c-residual-flat',null['coefficients']['direction_norm']==0 and 'unconstrained_minimum'not in null['probes']and all(p['direct_r_minus_alpha_Jc_norm']==1 for p in null['probes'].values()))
    with tempfile.TemporaryDirectory()as directory:
        root=Path(directory);args=fixture(root/'ok');archive=tool.Archive(*args)
        check('native-original-and-zero-byte-file',archive.native['job_id']==tool.JOB and archive.observed[str(args[0]/'empty')]['bytes']==0)
        ref=archive.index['observations/terminal.stdout'];good=dict(ref,path='observations/terminal.stdout')
        check('same-index-content-pinned',bool(archive.pinned(good)))
        bad=dict(good,sha256='0'*64);reject('manifest-index-cross-hash',lambda:archive.pinned(bad))
        reject('foreign-unindexed-input',lambda:archive.pinned(dict(good,path='foreign')))
        reject('parent-path-escape',lambda:archive.member('../outside'))
        reject('absolute-path-escape',lambda:archive.member('/outside'))
        (args[0]/'empty').write_bytes(b'changed')
        reject('post-read-drift-rejected',archive.after)
        for name,change in (
            ('wrong-job',lambda n:n.update(jobId=1)),('failed-state',lambda n:n.update(state='FAILED')),
            ('nonzero-job-exit',lambda n:n.update(jobExitCode=1)),('boolean-exit',lambda n:n.update(exitCode=False))):
            f=fixture(root/name,change);reject(name,lambda f=f:tool.Archive(*f))
        f=fixture(root/'wrong-tar');f[2].write_bytes(b'other archive')
        reject('archive-bytes-SHA-required',lambda:tool.Archive(*f))
        f=fixture(root/'bad-count');value=json.loads(f[1].read_bytes());value['original_count']=3;f[1].write_text(json.dumps(value),encoding='utf-8')
        reject('receipt-count-bound',lambda:tool.Archive(*f))
        f=fixture(root/'bad-index');path=f[0]/'closed-index.json';value=json.loads(path.read_bytes());value['empty']['bytes']=False;path.write_text(json.dumps(value),encoding='utf-8')
        reject('boolean-index-size',lambda:tool.Archive(*f))
        f=fixture(root/'CLI');out=root/'CLI-failure'
        command=[sys.executable,'-B',str(Path(tool.__file__).resolve()),'--archive-root',str(f[0]),
            '--closed-receipt',str(f[1]),'--archive-tar',str(f[2]),'--native-member',f[3],'--output',str(out)]
        for n in range(4):command+=['--config',str(root/('missing-'+str(n)+'.json'))]
        child=subprocess.run(command,capture_output=True,timeout=15);failure=json.loads((out/'analysis.json').read_bytes())
        check('CLI-refusal-is-fresh-recorded-failure',child.returncode==1 and failure['passed']is False and failure['new_PDE']==0)
        old=hashlib.sha256((out/'analysis.json').read_bytes()).hexdigest()
        again=subprocess.run(command,capture_output=True,timeout=15)
        check('CLI-existing-output-never-overwritten',again.returncode!=0 and hashlib.sha256((out/'analysis.json').read_bytes()).hexdigest()==old)
    if a.actual_report:
        report=tool.fe.strict_json(a.actual_report.read_bytes());require=tool.require
        check('actual-native-index-four-snapshots',report['passed']and report['original_count']==333 and report['native']['state']=='SUCCEEDED' and {(r['case'],r['expected']['step'])for r in report['rows']}==tool.CASES)
        methods=[m for r in report['rows']for m in r['methods']]
        check('actual-all-eight-unit-counterexamples-retained',len(methods)==8 and all(m['probes']['unit']['residual_ratio']['value']>1 for m in methods))
        check('actual-positive-1D-small-weight',all(0<m['coefficients']['unit_interval_minimum_weight']<.01 for m in methods if m['method']=='centerline'))
        check('actual-negative-3D-direction-and-zero-clamp',all(m['coefficients']['r_dot_Jc']<0 and m['coefficients']['unit_interval_minimum_weight']==0 for m in methods if m['method']=='hand'))
        check('actual-all-probes-independent-equations',all(p['quadratic_verified']and p['true_updated_vs_saved_ray_verified']for m in methods for p in m['probes'].values()))
        check('actual-unit-physical-error-drop-preserved',all(m['probes']['unit']['physical_error_modes']['axial']<m['probes']['zero']['physical_error_modes']['axial'] and m['probes']['unit']['physical_error_modes']['pressure_segment_mean']<m['probes']['zero']['physical_error_modes']['pressure_segment_mean'] for m in methods))
        check('actual-no-new-acceptance-or-PDE',report['new_MPI']==report['new_PDE']==report['new_scheduler_queries']==0 and not report['new_numerical_acceptance']and not report['performance_qualified'])
    with a.output.open('x',encoding='utf-8',newline='\n')as f:
        json.dump(dict(passed=True,count=len(checks),checks=checks,new_MPI=0,new_PDE=0),f,indent=2);f.write('\n')
    print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':
    main()
