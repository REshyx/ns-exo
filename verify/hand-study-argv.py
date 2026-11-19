"""Exercise study argument forwarding with a recording MPI stub, never a solver."""
from pathlib import Path
import argparse
import csv
import json
import os
import subprocess
import sys
import tempfile

root=Path.cwd()
archive=root/'baseline/remaining-workflows-20261119'
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--candidate',type=Path,default=root)
args=parser.parse_args()
candidate=args.candidate.resolve()
def effective(tokens):
    result={}
    i=0
    while i<len(tokens):
        key=tokens[i]
        if i+1<len(tokens) and not tokens[i+1].startswith('-'):
            result[key]=tokens[i+1];i+=2
        else:result[key]='true';i+=1
    return result

commands=[]
with tempfile.TemporaryDirectory(prefix='study-argv-',dir=str(archive)) as tmp:
    tmp=Path(tmp)
    petsc=tmp/'petsc'
    (petsc/'stub/lib/petsc/conf').mkdir(parents=True)
    (petsc/'stub/lib/petsc/conf/petscvariables').write_text('')
    (petsc/'stub/bin').mkdir()
    capture=tmp/'commands.jsonl'
    mpi=petsc/'stub/bin/mpiexec'
    mpi.write_text('''#!/bin/bash
exec "$BENCH_PYTHON" - "$@" <<'PY'
import json,os,sys
with open(os.environ['NSX_CAPTURE'],'a') as f:
    f.write(json.dumps({'argv':sys.argv[1:],'suite':os.environ['BENCH_SUITE']})+'\\n')
PY
''')
    mpi.chmod(0o775)
    entries=[]
    for extra in ([],['-dt','0.0123','-ksp_max_it','19']):
        entries.append(('paired',['bash','recipes/work7/hand-study/paired-3d.job','0.1135']+extra,{},['parmmg','hand']))
        for case in ('y30','y65'):
            entries.append((case,['bash','recipes/work7/hand-study/bifurcation.job',case]+extra,{},['asm','coarse-off','coarse-off-matched','coarse-on','centerline']))
    for case in ('y30','y65'):
        for variant in ('asm','coarse-off','coarse-off-matched','coarse-on','centerline'):
            entries.append((case+'-'+variant,['bash','recipes/work7/hand-study/run.sh','bifurcation',case,'-ts_max_steps','17','-dt','0.002'],
                            {'STUDY_VARIANT':variant,'BENCH_PHASE':'transient'},[variant]))
    for index,(label,command,extra_env,variants) in enumerate(entries):
        if capture.exists():capture.unlink()
        env=dict(os.environ)
        for key in ('BASH_ENV','STUDY_VARIANT','BENCH_PHASE','BENCH_PROJECT','BENCH_BC_CONFIG'):
            env.pop(key,None)
        output=tmp/('output-'+str(index))
        env.update(NS_EXO_PETSC_DIR=str(petsc),NS_EXO_PETSC_ARCH='stub',
                   BENCH_PYTHON=sys.executable,BENCH_EXE='/bin/true',BENCH_SUITE=str(output),
                   NSX_CAPTURE=str(capture),SLURM_NTASKS='4',SLURM_JOB_ID='argv-only',
                   **extra_env)
        result=subprocess.run(command,cwd=str(candidate),env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        if result.returncode:raise RuntimeError(label+'\n'+result.stdout.decode(errors='replace'))
        rows=[json.loads(line) for line in capture.read_text().splitlines()]
        assert [Path(r['suite']).name for r in rows]==variants,label
        csv_rows=list(csv.DictReader((output/'summary.csv').open()))
        assert [r['variant'] for r in csv_rows]==variants,label
        assert all(r['status']=='incomplete' for r in csv_rows),'A recording stub must never become numerical success'
        shared=[]
        for row,variant in zip(rows,variants):
            argv=row['argv']
            assert argv[:2]==['-n','4']
            values=effective(argv[3:])
            expected_method='hand' if variant.startswith('coarse-') else variant
            assert Path(row['suite']).joinpath(expected_method+'.log').exists()
            assert values['-bench_phase']==('transient' if extra_env else 'linear')
            assert values['-bc_config'].endswith('/boundary.json')
            if label.startswith('paired'):
                assert values['-mesh'].endswith('/clipAndRemesh_petsc_cm.e')
                if variant=='parmmg':assert values['-mesh_coarsen_hsiz']=='0.1135'
            else:
                assert values['-mesh'].endswith('/fine.e')
                if variant.startswith('coarse-'):assert values['-mesh_coarse'].endswith('/'+variant+'.e')
            if '-dt' in command:assert values['-dt']==command[command.index('-dt')+1]
            if '-ksp_max_it' in command:assert values['-ksp_max_it']=='19'
            if extra_env:assert values['-ts_max_steps']=='17'
            shared.append({k:v for k,v in values.items() if k not in (
                '-mesh_coarse','-mesh_coarse_repart','-centerline','-centerline_full_pressure',
                '-parmmg_coarsen_levels','-mesh_coarsen_hsiz','-mesh_coarsen_hmin_frac',
                '-dm_plex_metric_num_iterations','-dm_plex_metric_nobalancing',
                '-bench_coarse_weight','-log_view')})
        assert all(r==shared[0] for r in shared),label
        commands.extend(rows)
(archive/'study-argv.json').write_text(json.dumps(commands,indent=2)+'\n')
assert len(commands)==34,len(commands)
print('PASS paired entry, Y30/Y65 five-variant entries and all single-variant transient forwarding: 34 recorded commands; no MPI solver started')
