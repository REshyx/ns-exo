"""Check launcher arguments without starting MPI or a numerical solver."""
from pathlib import Path
import argparse
import ast
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

root=Path.cwd()
archive=root/'baseline/remaining-workflows-20261119'
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--candidate',type=Path,default=root)
args=parser.parse_args()
candidate=args.candidate.resolve()
catalog=json.loads((candidate/'recipes/centerline-presets.json').read_text())
overrides=['-dt','0.0123','-ts_max_steps','7','-ksp_max_it','19',
           '-bc_config','/audit/boundary-override.json','-inlet_scale','0.75',
           '-bench_coarse_weight','0.25','-coarse_factor_solver','mumps',
           '-coarse_ksp_type','gmres','-coarse_ksp_rtol','0.3',
           '-centerline_galerkin','false','-centerline_residual','false',
           '-centerline_full_pressure','false']
flag=re.compile(r'^-[A-Za-z]')
def pairs(tokens):
    result=[]
    for token in tokens:
        if flag.match(token):result.append([token])
        else:result[-1].append(token)
    return result
def effective(tokens):
    return {p[0]:p[1] if len(p)>1 else 'true' for p in pairs(tokens)}
def translate(tokens,directory):
    result=[]
    first=True
    for key,*values in pairs(tokens):
        if re.fullmatch(r'-inlet[1-4]_scale_file|-outlet_wk_(rp|rd|c|l)_file',key):continue
        if key=='-outlet_pressure_type':continue
        if key=='-inlet_scale' and directory.startswith('recipes/work5/') and first is False and values==['1.0']:
            continue
        if key=='-options_view' and values and values[0].startswith(':'):
            key,values='-options_view_file',[values[0][1:]]
        if key=='-centerline_weight':key='-bench_coarse_weight'
        if key=='-ts_max_reject':key='-ts_max_step_rejections'
        result.extend([key]+values)
        if key=='-mesh' and first:
            parent=directory.rsplit('/',1)[0] if directory.startswith('recipes/work5/') else directory
            result+=['-bc_config','$PROJECT/'+parent+'/boundary.json']
            first=False
        if key=='-centerline':result+=['-coarse_factor_solver','petsc_default']
    return result

records={}
for version in ('reference','candidate'):
    records[version]={}
    with tempfile.TemporaryDirectory(prefix='argv-',dir=str(archive)) as tmp:
        project=Path(tmp)
        (project/'recipes').mkdir()
        (project/'ns_fem').symlink_to('/bin/true')
        (project/'dawn-env.sh').write_text('export HYDRA_LAUNCHER=fork\n')
        capture=project/'args'
        startup=project/'capture.bash'
        startup.write_text('mpiexec() { if [[ "$3" != hostname ]]; then printf "%s\\0" "$@" > "$NSX_CAPTURE"; fi; }\n')
        for suite in catalog['suites']:
            relative=suite['directory']
            folder=project/relative
            folder.mkdir(parents=True)
            if version=='candidate':
                source=candidate/relative
                common=source.parent/'common.sh' if relative.startswith('recipes/work5/') else source/'common.sh'
                if relative.startswith('recipes/work5/'):
                    shutil.copy2(common,folder.parent/'common.sh')
                else:
                    shutil.copy2(common,folder/'common.sh')
                    shutil.copy2(candidate/'recipes/centerline-common.sh',project/'recipes/centerline-common.sh')
            else:
                original=relative.removeprefix('recipes/')
                source=archive/'reference'/original
                common=source.parent/'common.sh' if relative.startswith('recipes/work5/') else source/'common.sh'
                shutil.copy2(common,folder.parent/'common.sh' if relative.startswith('recipes/work5/') else folder/'common.sh')
                (folder.parent/'ns_exo_overlap_test' if relative.startswith('recipes/work5/') else folder/'ns_exo_overlap_test').symlink_to('/bin/true')
            for name in ['run.sh']+suite['jobs']:
                shutil.copy2(source/name,folder/name)
                os.chmod(folder/name,0o775)
            entries=[('direct-default','run.sh',[])]
            for name in suite['names']:
                for tail,extra in [('',[]),('+overrides',overrides)]:
                    entries.append((name+tail,'run.sh',[name,'24']+extra))
            for job in suite['jobs']:
                entries.extend([(job+':default',job,[]),(job+':separator-default',job,['--']),
                                (job+':separator-overrides',job,['--',suite['names'][-1]]+overrides)])
                entries.extend((job+':'+name+'+overrides',job,[name]+overrides) for name in suite['names'])
            env=dict(os.environ)
            for key in ('HV_EXE','HV_MESH'):env.pop(key,None)
            env.update(BASH_ENV=str(startup),NSX_CAPTURE=str(capture),
                       SLURM_JOB_ID='argv-audit',SLURM_JOB_NODELIST='argv-audit',
                       SLURM_NNODES='1',SLURM_NTASKS='24',SLURM_JOB_PARTITION='argv-audit')
            for name,entry,flags in entries:
                if capture.exists():capture.unlink()
                result=subprocess.run(['bash',entry]+flags,cwd=str(folder),env=env,
                                      stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
                if result.returncode or not capture.exists():
                    raise RuntimeError(relative+' '+name+'\n'+result.stdout.decode(errors='replace'))
                raw=capture.read_bytes().decode().split('\0')[:-1]
                assert raw[0]=='-n'
                if version=='candidate':assert raw[2]==str(project/'ns_fem'),raw[2]
                tokens=[re.sub(r'_np\d+_jargv-audit_\d{8}-\d{6}','_np'+raw[1]+'_jRUN',x.replace(str(project),'$PROJECT')) for x in raw[3:]]
                records[version][relative+':'+name]={'ranks':int(raw[1]),'options':tokens}

assert records['reference'].keys()==records['candidate'].keys()
for name,before in records['reference'].items():
    directory=name.split(':',1)[0]
    after=records['candidate'][name]
    expected=translate(before['options'],directory)
    if before['ranks']!=after['ranks'] or expected!=after['options']:
        raise ValueError(name+'\nexpected '+str(expected)+'\nactual '+str(after['options']))
    if name.endswith('+overrides') or name.endswith('separator-overrides'):
        values=effective(after['options'])
        for key,value in zip(overrides[::2],overrides[1::2]):assert values[key]==value,(name,key,values[key])
assert len(records['candidate'])==72,len(records['candidate'])
for name,data in records.items():
    (archive/('centerline-argv-'+name+'.json')).write_text(json.dumps(data,indent=2)+'\n')
output=io.StringIO()
writer=csv.writer(output,delimiter='\t',lineterminator='\n')
writer.writerow(['directory','name','pc','ksp','dt','steps','coarse_weight','coarse_factor_solver','centerline','mesh'])
for suite in catalog['suites']:
    for name in suite['names']:
        values=effective(records['candidate'][suite['directory']+':'+name]['options'])
        writer.writerow([suite['directory'],name]+[values.get(key,'') for key in
                        ('-pc_type','-ksp_type','-dt','-ts_max_steps','-bench_coarse_weight','-coarse_factor_solver','-centerline','-mesh')])
(candidate/'recipes/centerline-presets.tsv').write_text(output.getvalue())
print('PASS 18 names and 72 ordered launch comparisons, including defaults, job variants, leading -- and caller overrides')
