#!/usr/bin/env python3
"""Re-read original v6 small runs; no scheduler query or current PDE admission."""
import argparse
import hashlib
import json
from pathlib import Path
import re


def fp(path):
    path=Path(path);data=path.read_bytes()
    return dict(path=str(path.resolve()),bytes=len(data),sha256=hashlib.sha256(data).hexdigest())


def require(value,message):
    if not value:raise ValueError(message)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--audit',type=Path,required=True);p.add_argument('--original-directory',type=Path,required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    audit=json.loads(args.audit.read_bytes());index_path=args.original_directory/'index.json';index=json.loads(index_path.read_bytes())
    require(index['kind']=='ns_exo_parmmg_original_evidence_index' and index['files']==len(index['entries']),'Exact original-export index required')
    lookup={}
    for entry in index['entries']:
        path=(args.original_directory/entry['relative_path']).resolve()
        require(path.is_relative_to(args.original_directory.resolve()),'Unsafe original archive path')
        actual=fp(path);require(all(actual[k]==entry[k] for k in ('bytes','sha256')),'Original bytes changed')
        require(entry['path'] not in lookup,'Duplicate original path');lookup[entry['path']]=path
    def read(ref,json_value=True):
        path=lookup[ref['path']];require(all(fp(path)[k]==ref[k] for k in ('bytes','sha256')),'Original descriptor mismatch')
        return json.loads(path.read_bytes()) if json_value else path.read_text(encoding='utf-8')
    selected=[r for r in audit['rows'] if r.get('method')=='parmmg']
    require(len(selected)==6 and {(r['case'],r['repeat']) for r in selected}=={(c,i) for c in ('y30','y65') for i in (1,2,3)},'Exactly six v6 ParMMG repeats required')
    rows=[]
    for old in selected:
        a=old['artifacts'];run,result=read(a['run.json']),read(a['result.json']);log=read(a['solve.log'],False);options=read(a['options.txt'],False);command=read(a['command.json'])
        require(isinstance(command,list) and run['command']==command and run['process_exit']==0 and result['passed'] is True and
                run['role']=='formal' and run['method']=='parmmg' and run['phase']=='linear' and run['profile']=='controlled' and
                run['source']['commit']==run['source_after']['commit']=='ac1b9875d6f0697d6f706abc9c97a7ea791a97e5' and
                run['source']['clean'] is True and run['source_after']['clean'] is True and run['request']['ranks']==4,'Original v6 run/source scope changed')
        require(old['binary_sha256']=='225cb6b2f95aa4d99a7f760ed4a9fe3f0ff7468b7c8d4f2ea01e20ef41ccb379' and
                run['dependencies']['actual_libpetsc']['sha256']=='48cd4c9e53dd07ab7ce12f45778f8401d704bd65349b492e5fff6288fa0c4502','Original binary/PETSc differs')
        intended={'-parmmg_coarsen_levels':'1','-mesh_coarsen_hsiz':'0.23','-mesh_coarsen_hmin_frac':'0.8',
                  '-dm_plex_metric_num_iterations':'1','-dm_plex_metric_nobalancing':'true','-mesh_fine_overlap':'1','-mesh_coarse_overlap':'1'}
        for flag,value in intended.items():
            require(command.count(flag)==1 and command[command.index(flag)+1]==value,'Original argv policy differs')
            require(re.search(r'^'+re.escape(flag)+r'\s+'+re.escape(value)+r' # \(source: command line\)\s*$',options,re.M),'Effective options differ')
        require(re.search(r'^\s*hmin_frac 0\.8 no_surf off\s*$',log,re.M),'Actual no_surf print differs')
        matches=re.findall(r'^BENCH mesh fine_cells=(\d+) fine_dofs=(\d+) coarse_cells=(\d+) coarse_dofs=(\d+) fine_layout=(\S+)$',log,re.M)
        require(len(matches)==1,'Exactly one actual mesh record required')
        counts=dict(zip(('fine_cells','fine_dofs','coarse_cells','coarse_dofs'),map(int,matches[0][:4])))
        require(all(counts[k]==old[k] for k in counts),'Original counts do not match existing audit')
        generated=re.findall(r'^  parmmg level 1 result: (\d+) cells$',log,re.M)
        require(generated==[str(counts['coarse_cells'])],'Actual generated coarse cells differ')
        require('no further recut' in log,'Actual overlap policy not recorded')
        require(not any(token in log for token in ('PARMMG_INTERFACE_SNAPSHOT','required_faces_before=','partition_faces_before=')),'Unexpected new interface diagnostic in historical data')
        libraries=[]
        for line in run['dependencies']['ldd']['output'].splitlines():
            if re.match(r'\s*lib(?:parmmg|mmg3d)\.',line):libraries.append(line.strip().split(' (',1)[0])
        rows.append(dict(run_id=old['run_id'],case=old['case'],repeat=old['repeat'],ranks=4,**counts,
            raw_counts_and_policy_reparsed=True,source_commit=run['source']['commit'],binary_sha256=old['binary_sha256'],
            actual_libpetsc=run['dependencies']['actual_libpetsc'],historical_other_library_ldd_paths=libraries,
            historical_parmmg_and_mmg_library_sha256='not_captured_in_original_dependency_files',
            actual_niter=1,actual_nobalancing=True,actual_no_surf=False,
            old_formal_numerical_acceptance=result['passed'],current_PDE_qualification=False,
            generated_coarse_geometry_fingerprint=None,interface_entity_counts=None,required_entity_counts=None,
            originals={k:a[k] for k in ('run.json','result.json','solve.log','options.txt','command.json','launch-evidence.json','petsc.log')}))
    result=dict(schema_version=1,kind='ns_exo_parmmg_v6_original_interface_evidence_audit',passed=True,
        scope='Read original small-v6 counts/policy/provenance and state interface evidence gaps',parent_audit=fp(args.audit),original_index=fp(index_path),
        original_paths_verified=index['files'],original_bytes_verified=sum(x['bytes'] for x in index['entries']),
        job_id='2181690',source_commit='ac1b9875d6f0697d6f706abc9c97a7ea791a97e5',rows=rows,
        pde_qualified=False,performance_qualified=False,new_MPI=0,new_native_queries=0,
        limitations=['All six runs have P4;there is no same-source cross-P coarse-work curve.',
          'No original before/after coarse mesh or required/partition marker snapshot is available.',
          'Original old stabilization implementation is historical;this audit does not admit it as the current numerical cohort.',
          'Current source/library fingerprints cannot be backdated into missing historical ParMMG library hashes.',
          'No patient ParMMG result is supplied by the current37M RAS/hand/1D cohort.'])
    with args.output.open('x',encoding='utf-8') as f:json.dump(result,f,indent=2);f.write('\n')
    print(json.dumps(dict(passed=True,runs=len(rows),verified_paths=index['files'],interface_counts='not_observed')))


if __name__=='__main__':main()
