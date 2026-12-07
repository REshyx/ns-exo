"""Finite offline scans of r-alpha*Jc from the closed2193608 small experiment.

No solver, PETSc installation, MPI, queue, source edit or numerical acceptance
is invoked. The existing FE readback validates every physical row and unit
correction. This module independently checks the residual-ray quadratic.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import struct
import sys
import time

import coarse_correction_readback as fe

require = fe.require
JOB = '2193608'
CASES = {(case, step) for case in ('y30', 'y65') for step in (0, 2)}
EPS = math.ulp(1.)


def finite(x):
    require(type(x) in (int, float) and math.isfinite(x), 'Finite real arithmetic required')
    return float(x)


def dot(x, y):
    require(len(x) == len(y), 'Dot-product dimensions differ')
    terms = [finite(a*b) for a,b in zip(x,y)]
    return finite(math.fsum(terms))


def coefficients(r, q):
    require(len(r) == len(q) and r, 'Nonempty matching residual/direction required')
    R, Q = fe.norm(r), fe.norm(q)
    rr, rq, qq = dot(r,r), dot(r,q), dot(q,q)
    require(not (R and not rr) and not (Q and not qq), 'Squared-norm underflow: explicitly rescale these inputs')
    cosine = finite(rq/R/Q) if R and Q else None
    clamped = False
    if cosine is not None and abs(cosine) > 1:
        require(abs(cosine) <= 1+256*EPS, 'Cauchy bound violated')
        cosine = max(-1., min(1., cosine));clamped = True
    free = finite(rq/qq) if qq else None
    bounded = min(1., max(0., free)) if free is not None else 0.
    return dict(residual_norm=R, direction_norm=Q, r_squared=rr, r_dot_Jc=rq, Jc_squared=qq,
        direction_cosine=cosine, cosine_roundoff_clamped=clamped,
        cosine_status='finite' if cosine is not None else 'zero_residual' if not R else 'zero_Jc',
        direction_over_residual=fe.ratio(Q,R),
        unconstrained_minimum_weight=free,
        unconstrained_status='unique' if qq else 'zero_Jc_all_weights_tied',
        unit_interval_minimum_weight=bounded,
        unit_interval_status='unique' if qq else 'all_weights_tied_canonical_zero',
        objective_slope_at_zero=-2*rq,
        positive_weight_initial_descent=rq > 0,
        unit_squared_change=qq-2*rq,
        unit_increases_squared_residual=qq-2*rq > 0)


def evaluate(r, q, coeff, alpha):
    alpha = finite(alpha)
    vector = [finite(x-alpha*y) for x,y in zip(r,q)]
    norm = fe.norm(vector);square = dot(vector,vector)
    polynomial = finite(math.fsum((coeff['r_squared'], -2*alpha*coeff['r_dot_Jc'], alpha*alpha*coeff['Jc_squared'])))
    magnitude = finite(coeff['r_squared']+2*abs(alpha*coeff['r_dot_Jc'])+alpha*alpha*coeff['Jc_squared'])
    envelope = 256*EPS*max(magnitude, square, 1.e-300)
    defect = polynomial-square
    require(abs(defect) <= envelope and polynomial >= -envelope, 'Direct residual and analytic quadratic differ')
    return dict(weight=alpha, direct_r_minus_alpha_Jc_norm=norm, direct_squared_norm=square,
        analytic_squared_norm_raw=polynomial, analytic_norm=math.sqrt(max(0.,polynomial)),
        analytic_roundoff_negative=polynomial < 0, quadratic_defect=defect,
        quadratic_roundoff_envelope=envelope, quadratic_verified=True,
        residual_ratio=fe.ratio(norm,coeff['residual_norm']))


def scan(matrix, b, ras, r, c, physical=None, tick=lambda:None):
    size = len(matrix)
    require(size > 0 and all(len(v) == size for v in (b,ras,r,c)), 'Snapshot and ray-vector sizes differ')
    negq, qroundoff = fe.residual(matrix, [0.]*size, c)
    q = [-v for v in negq]
    coeff = coefficients(r,q)
    before, _ = fe.residual(matrix,b,ras)
    mismatch = fe.norm(x-y for x,y in zip(before,r))
    labels = [('zero',0.), ('quarter',.25), ('half',.5), ('three_quarters',.75), ('unit',1.)]
    if coeff['unconstrained_minimum_weight'] is not None:
        labels.append(('unconstrained_minimum',coeff['unconstrained_minimum_weight']))
    labels.append(('unit_interval_minimum',coeff['unit_interval_minimum_weight']))
    probes = {}
    for label, alpha in labels:
        tick();probe = evaluate(r,q,coeff,alpha)
        updated = [finite(x+alpha*y) for x,y in zip(ras,c)]
        true_r, true_roundoff = fe.residual(matrix,b,updated)
        direct = [x-alpha*y for x,y in zip(r,q)]
        difference = fe.norm(x-y for x,y in zip(true_r,direct))
        # Separate roundoff for forming RAS+alpha*c from matvec summation.
        formation = fe.norm(4*EPS*math.fsum(abs(a)*(abs(ras[j])+abs(alpha)*abs(c[j])) for j,a in row) for row in matrix)
        subtract = fe.norm(8*EPS*(abs(x)+abs(alpha*y)) for x,y in zip(r,q))
        envelope = mismatch+true_roundoff+abs(alpha)*qroundoff+formation+subtract
        require(difference <= envelope, 'Independent b-J*(RAS+alpha*c) differs from stored residual ray')
        probe.update(true_updated_solution_residual_norm=fe.norm(true_r),
            true_updated_vs_saved_ray_vector_difference=difference,
            true_updated_vs_saved_ray_roundoff_envelope=envelope,
            true_updated_vs_saved_ray_verified=True)
        if physical is not None:
            probe['physical_error_modes'] = physical(alpha)
        probes[label] = probe
    opt = probes['unit_interval_minimum']['direct_r_minus_alpha_Jc_norm']
    require(opt <= min(p['direct_r_minus_alpha_Jc_norm'] for name,p in probes.items() if 0 <= p['weight'] <= 1)
            +64*EPS*max(coeff['residual_norm'],coeff['direction_norm'],1.e-300), 'Clamped analytic minimizer is not minimal on the finite scan')
    return dict(coefficients=coeff, probes=probes,
        original_stored_vs_recomputed_RAS_residual_difference=mismatch,
        formula='||r-alpha Jc||_2^2 = r.r -2 alpha r.Jc +alpha^2 (Jc).(Jc)',
        zero_direction_note='When Jc=0 all residual weights tie; the bounded representative is0, unconstrained weight stays null.')


class Archive(fe.Inputs):
    def __init__(self, root, receipt, archive_tar, native_member, seconds):
        super().__init__(seconds)
        self.root = Path(root).resolve()
        self.index = fe.strict_json(self.read(self.root/'closed-index.json'))
        require(isinstance(self.index,dict) and 1 <= len(self.index) <= 1000, 'Bounded original archive index required')
        self.receipt = fe.strict_json(self.read(receipt))
        require(self.receipt['native']['job'] == JOB and type(self.receipt['original_count']) is int
                and type(self.receipt['native']['files']) is int and self.receipt['original_count'] == len(self.index)
                == self.receipt['native']['files'], 'Receipt/index original count or job differs')
        tar_ref = self.receipt['native']['archive']
        self.read(archive_tar,tar_ref)
        for name, ref in self.index.items():
            require(isinstance(ref,dict) and type(ref.get('bytes')) is int and 0 <= ref['bytes'] <= fe.MAX_FILE
                    and fe.SHA.fullmatch(str(ref.get('sha256',''))) and isinstance(ref.get('path'),str),
                    'Complete bounded original index descriptor required')
            self.read(self.member(name),ref)
        native = fe.strict_json(self.read(self.member(native_member),self.index[native_member]))['data']['successData']
        require(len(native) == 1 and str(native[0]['jobId']) == JOB and native[0]['state'] == 'SUCCEEDED'
                and type(native[0]['exitCode']) is int and type(native[0]['jobExitCode']) is int
                and native[0]['exitCode'] == native[0]['jobExitCode'] == 0, 'Original closed native dual-zero required')
        self.native = dict(member=native_member, original=self.index[native_member], state=native[0]['state'], job_id=JOB)

    def read(self, path, ref=None):
        path = Path(path)
        if path.is_file() and path.stat().st_size == 0:
            self.tick();before = path.stat()
            require(not path.is_symlink(), 'Original must be regular')
            with path.open('rb') as f:data = f.read(1)
            after = path.stat()
            require(not data and (before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns) ==
                    (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns), 'Empty original changed')
            actual = dict(path=str(path),bytes=0,sha256=hashlib.sha256(data).hexdigest())
            require(ref is None or all(actual[k] == ref[k] for k in ('bytes','sha256')), 'Empty original identity differs')
            require(self.observed.setdefault(str(path),actual) == actual, 'Previously empty original changed')
            return data
        return super().read(path,ref)

    def member(self, name):
        require(isinstance(name,str) and '\\' not in name, 'Explicit portable archive member required')
        parts = PurePosixPath(name)
        require(not parts.is_absolute() and parts.parts and '..' not in parts.parts, 'Unsafe archive member')
        p = self.root
        for part in parts.parts:
            p = p/part
            require(not p.is_symlink(), 'Symlink in original archive path')
        return p

    def pinned(self, ref):
        require(isinstance(ref,dict) and ref.get('path') in self.index, 'Input is not a named original archive member')
        indexed = self.index[ref['path']]
        require(all(ref[k] == indexed[k] for k in ('bytes','sha256')), 'Manifest and closed archive identity differ')
        return self.read(self.member(ref['path']),ref)


def scalar_modes(value):
    return {k:v for k,v in value.items() if k != 'segments'}


def analyse(config, inputs):
    require(config.get('input_scope') == 'archived_replay', 'Only explicit closed snapshots are in scope')
    case = PurePosixPath(config['files']['mesh']['path']).parent.name
    step = config['expected']['step']
    require((case,step) in CASES and {m['method'] for m in config['corrections']} == {'centerline','hand'},
            'The closed four snapshots and both coarse readers are required')
    mapped = {}
    def capture(row):
        mapped.setdefault(row['method'],[]).append(row)
    # Keep all existing physical-map, constraint, geometry, source-log and unit
    # correction checks. No success predicate is replaced by minimization.
    physical = fe.analyse(config,inputs,capture)
    state = fe.snapshot(inputs.pinned(config['files']['snapshot']))
    reference,ras,r = fe.shared_vectors(inputs.pinned(config['files']['shared']),len(state['rhs']))
    segments = fe.graph(inputs.pinned(config['files']['graph']))
    methods = []
    for method in config['corrections']:
        name = method['method'];raw = fe.Binary(inputs.pinned(method['files']['solution']));c=raw.vec();raw.done()
        maps = mapped[name];n = physical['geometry']['vertices']
        pressure = {row['node']:row for row in maps if row['component'] == 3}
        require(set(pressure) == set(range(n)), 'Validated pressure map must cover every geometry vertex')
        coords = [(pressure[j]['x'],pressure[j]['y'],pressure[j]['z']) for j in range(n)]
        weights = [pressure[j]['lumped_volume'] for j in range(n)]
        assignments = [pressure[j]['segment'] for j in range(n)]
        rows = {(row['node'],row['component']):row['row'] for row in maps}
        require(sorted(rows.values()) == list(range(len(c))), 'Validated physical map lost a global row')
        def modes(alpha):
            error=[x-y-alpha*z for x,y,z in zip(reference,ras,c)]
            return scalar_modes(fe.modes(error,coords,weights,physical['geometry']['volume'],assignments,segments,rows))
        ray = scan(state['matrix'],state['rhs'],ras,r,c,modes,inputs.tick)
        prior = next(m for m in physical['methods'] if m['method'] == name)
        for label,old in (('zero',prior['before']),('unit',prior['after'])):
            for key,value in scalar_modes(old).items():
                got = ray['probes'][label]['physical_error_modes'][key]
                require(abs(got-value) <= 64*EPS*max(abs(value),abs(got),1.e-300), 'Unit physical readback differs from original checked arithmetic')
        methods.append(dict(method=name,solution=method['files']['solution'],mapping=prior['mapping'],
            original_unit_physical_ratios=prior['after_over_before'],original_unit_residual=prior['true_residual'],**ray))
    return dict(case=case,expected=config['expected'],geometry=physical['geometry'],units=physical['units'],
        input_files=config['files'],shared_reference=physical['shared_reference'],methods=methods,
        original_FE_unit_checks_passed=physical['passed'],
        same_shared_vectors_for_both_methods=True)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive-root',type=Path,required=True);p.add_argument('--closed-receipt',type=Path,required=True)
    p.add_argument('--archive-tar',type=Path,required=True);p.add_argument('--native-member',required=True)
    p.add_argument('--config',type=Path,action='append',required=True);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--timeout-seconds',type=int,default=180);a=p.parse_args()
    require(not a.output.exists(),'Fresh offline output required');a.output.mkdir(parents=True)
    inputs = None
    try:
        require(len(a.config) == 4, 'Four explicit closed snapshot manifests required')
        inputs = Archive(a.archive_root,a.closed_receipt,a.archive_tar,a.native_member,a.timeout_seconds)
        rows = [analyse(fe.strict_json(inputs.read(path)),inputs) for path in a.config]
        require({(r['case'],r['expected']['step']) for r in rows} == CASES, 'Missing/duplicate closed snapshot')
        inputs.after()
        result = dict(kind='ns_exo_closed_coarse_correction_residual_ray',schema_version=1,passed=True,job=JOB,
            scope='Single saved post-RAS vector and coarse direction per snapshot; finite offline line scan, not GMRES or a new PDE run',
            native=inputs.native,original_count=len(inputs.index),archive_index=inputs.observed[str(inputs.root/'closed-index.json')],
            closed_receipt=inputs.observed[str(a.closed_receipt)],archive_tar=inputs.observed[str(a.archive_tar)],
            configurations=[inputs.observed[str(path)] for path in a.config],
            rows=rows,source=fe.fp(__file__),FE_readback_source=fe.fp(fe.__file__),
            limitations=[
                'alpha is a retrospective one-dimensional residual minimizer from stored J/r/c. It does not rerun or propose a replacement for GMRES/PC behavior.',
                'Physical errors are the same geometric lumped-mass nodal measures relative to the tight saved linear reference, not continuum error.',
                'Algebraic Euclidean residual and field-specific physical error use different metrics and units. Reduction of one does not imply reduction of the other.',
                'r is the stored residual. Its finite-precision difference from b-J*RAS and each direct b-J*(RAS+alpha*c) are retained separately.',
                'No gauge, tolerance, unit conversion, original acceptance, source, coarse operator or native result is changed.',
                'Negative unconstrained weights and zero-direction/zero-residual cases remain explicit; no failed direction is omitted.'
            ],new_MPI=0,new_PDE=0,new_scheduler_queries=0,new_submissions=0,performance_qualified=False,
            new_numerical_acceptance=False)
    except (OSError,ValueError,TypeError,KeyError,ArithmeticError,struct.error,UnicodeError) as error:
        result=dict(kind='ns_exo_closed_coarse_correction_residual_ray',schema_version=1,passed=False,error=str(error),
            new_MPI=0,new_PDE=0,new_scheduler_queries=0,new_submissions=0,new_numerical_acceptance=False)
    if inputs is not None:
        result['readback']=dict(wall_seconds=time.monotonic()-inputs.start,process_CPU_seconds=time.process_time()-inputs.cpu,
            read_bytes=inputs.read_bytes,observed_inputs=list(inputs.observed.values()))
    with (a.output/'analysis.json').open('x',encoding='utf-8',newline='\n') as f:
        json.dump(result,f,indent=2,allow_nan=False);f.write('\n')
    print(json.dumps(dict(passed=result['passed'],output=fe.fp(a.output/'analysis.json'),new_MPI=0,new_PDE=0)))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
