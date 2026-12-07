#!/usr/bin/env python3
"""SideSet/volume postprocessing of the closed membership; no native submit."""
import argparse
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import shlex
import shutil
import struct
import subprocess

import global_containment as common

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
ORIGINAL_SOURCE='2f25af228b826767ff72f2d5606ce8741e98e712'
ORIGINAL_DRIVER='11e2b4e0bde07aa266e6503ad31e9e51c230a682c1561219fa424708d956938a'
MEMBERSHIP_SHA='e3000e207c31c618b57953f4dde2146bf3ddb9efc148fc829f17add4b1e09e58'


def require(value,message):
    if not value:raise ValueError(message)


fp=common.fingerprint
read=common.read
save=common.save
same=common.same


def source_pins():
    return [fp(p) for p in [Path(__file__),HERE/'containment_postprocess.cxx',HERE/'global_containment.py',
            HERE/'runtime_probe_processes.py',HERE/'runtime_probe_common.py',ROOT/'verify/check-containment-postprocess.py']]


def source_identity():
    state=common.git_state(ROOT);require(state['tracked_clean'],'Commit actual postprocessor source first')
    for pin in source_pins():
        relative=Path(pin['path']).relative_to(ROOT).as_posix()
        blob=subprocess.check_output(['git','show',state['commit']+':'+relative],cwd=ROOT)
        require(len(blob)==pin['bytes'] and hashlib.sha256(blob).hexdigest()==pin['sha256'],'Actual postprocessor source differs from Git')
    return state


def text_link(path):
    """Support a Git symlink stored as a text file by a Windows checkout."""
    path=path.resolve(strict=True);chain=[]
    for _ in range(4):
        require(path.stat().st_size<=262144,'Bounded boundary authority required');chain.append(fp(path));text=path.read_text()
        if '\n' not in text.strip() and ',' not in text and text.strip().endswith('.csv'):
            target=path.parent/text.strip();require(target.is_file(),'CSV text-link target missing');path=target.resolve(strict=True)
        else:return path,chain
    raise ValueError('Boundary CSV text-link chain too long')


def role_records(boundary):
    value=read(boundary);require(value['mesh_length_unit']=='cm','Original cm BC authority required')
    rows=[]
    for key,role in [('inlets','inlet'),('walls','wall')]:
        for item in value[key]:rows.append(dict(id=item['id'],name=item['side_set'],role=role))
    path,chain=text_link(Path(boundary).parent/value['outlet']['parameters'])
    for item in csv.DictReader(io.StringIO(path.read_text())):rows.append(dict(id=int(item['face_set_id']),name=item['side_set'],role='outlet'))
    require(all(type(x['id']) is int and x['id']>0 and isinstance(x['name'],str) and x['name'] and
                not any(ord(c)<32 for c in x['name']) for x in rows),'Invalid explicit boundary ID/name')
    require(len(rows)<=256 and len({x['id'] for x in rows})==len({x['name'] for x in rows})==len(rows),'Duplicate explicit boundary registry')
    require({x['role'] for x in rows}=={'inlet','wall','outlet'},'All three physical roles required')
    return sorted(rows,key=lambda x:x['id']),[fp(boundary)]+chain


def make_roles(args):
    require(not args.output.exists(),'Fresh role mapping directory required');rows,authority=role_records(args.boundary)
    args.output.mkdir(parents=True);text='NS_EXO_BOUNDARY_ROLES_V1\n'+''.join(str(x['id'])+' '+x['role']+' '+json.dumps(x['name'],ensure_ascii=False)+'\n' for x in rows)
    (args.output/'roles.txt').write_bytes(text.encode())
    value=dict(schema_version=1,kind='ns_exo_containment_explicit_boundary_roles',passed=True,coordinate_units='cm',
               roles=rows,authority=authority,role_file=fp(args.output/'roles.txt'),scope='Original BC names and IDs, all raw SideSets must match exactly')
    save(args.output/'roles.json',value);return value


def build(args):
    state=source_identity();before=source_pins();target=args.output.absolute();require(not target.exists(),'Fresh postprocessor build required');target.mkdir(parents=True)
    prefix=args.netcdf_prefix.resolve(strict=True);require((prefix/'include/netcdf.h').is_file(),'Explicit installed netCDF header required')
    compiler=shutil.which(os.environ.get('CXX','g++'));require(compiler,'Single actual compiler executable required')
    binary=target/'containment_postprocess';argv=[compiler,'-std=c++17','-O2','-fno-fast-math','-ffp-contract=off','-Wall','-Wextra',
        '-I'+str(prefix/'include'),'-MD','-MF',str(target/'actual.d'),str(HERE/'containment_postprocess.cxx'),
        '-L'+str(prefix/'lib'),'-Wl,-rpath,'+str(prefix/'lib'),'-lnetcdf','-ldl','-o',str(binary)]
    execution=common.owned(argv,ROOT,target/'build.log',180)
    value=dict(schema_version=1,kind='ns_exo_containment_postprocess_build',passed=False,source=state,source_files=before,
               command=execution,actual_compiler=fp(compiler),pde_qualified=False)
    try:
        require(execution['passed'],'Original postprocessor compilation/cleanup failed')
        deps=(target/'actual.d').read_text().replace('\\\n',' ');require(': ' in deps,'Actual compiler dependency record missing')
        value.update(binary=fp(binary),compiler_headers=[fp(p) for p in sorted(set(shlex.split(deps.split(': ',1)[1])))],dependencies=common.linked_netcdf(binary))
        version=subprocess.run([compiler,'--version'],capture_output=True,text=True,timeout=15);require(version.returncode==0,'Compiler version missing');value['compiler_version_stdout']=version.stdout
        require(source_pins()==before and source_identity()==state,'Postprocessor source changed during compilation');value['passed']=True
    except Exception as exc:value['error']=type(exc).__name__+': '+str(exc)
    save(target/'build.json',value);return value


def identity(driver):
    driver=driver.resolve(strict=True);value=read(driver.parent/'build.json')
    require(value.get('kind')=='ns_exo_containment_postprocess_build' and value['passed'] is True and
            same(fp(driver),value['binary']) and value['source']==source_identity() and value['source_files']==source_pins(),'Unreviewed postprocessor identity')
    for pin in value['compiler_headers']:require(same(fp(pin['path']),pin),'Postprocessor compiler dependency changed')
    require(same(common.linked_netcdf(driver)['actual_libnetcdf'],value['dependencies']['actual_libnetcdf']),'Postprocessor loader changed')
    return value


def original(execution_path):
    execution=read(execution_path)
    require(execution.get('kind')=='ns_exo_global_containment_execution' and execution['passed'] is True and
            execution['source_input_library_closure_passed'] is True and execution['source']['commit']==ORIGINAL_SOURCE and
            execution['driver']['sha256']==ORIGINAL_DRIVER,'Closed original containment provenance required')
    require(same(fp(execution['raw_result']['path']),execution['raw_result']),'Original containment result changed')
    raw=read(execution['raw_result']['path']);require(raw['passed'] is True and raw['tolerances']==[1e-10,1e-8,1e-6] and raw['coordinate_units_declared']=='cm','Original containment scope differs')
    require(same(execution['inputs_before'][0],execution['inputs_after'][0]),'Original fine closure failed')
    return execution,raw


def check_output(products,member,raw):
    """Independent streaming Python/math.fsum reduction of original output bytes."""
    nodes=raw['fine_nodes'];labels=products/'boundary-role-mask.bin';weights=products/'p1-lumped-volume-f64le.bin'
    require(labels.stat().st_size==nodes and weights.stat().st_size==8*nodes and member.stat().st_size==nodes,'Incomplete per-node output streams')
    require(raw['tolerances']==[1e-10,1e-8,1e-6] and len(raw['exclusive_categories'])==8,'Unknown postprocessor category/tolerance protocol')
    counts=[0]*8;outside=[[0]*3 for _ in range(8)];partials=[[] for _ in range(8)];outside_parts=[[[] for _ in range(3)] for _ in range(8)];zero=0
    with labels.open('rb') as lf,weights.open('rb') as wf,member.open('rb') as mf:
        while True:
            bits=lf.read(65536)
            if not bits:break
            membership=mf.read(len(bits));packed=wf.read(len(bits)*8);require(len(membership)==len(bits) and len(packed)==8*len(bits),'Incomplete parallel node streams')
            buckets=[[] for _ in range(8)];outs=[[[] for _ in range(3)] for _ in range(8)]
            for label,m,w in zip(bits,membership,struct.iter_unpack('<d',packed)):
                weight=w[0];require(label<8 and m in (0,4,6,7) and math.isfinite(weight) and weight>=0,'Invalid node output')
                counts[label]+=1;buckets[label].append(weight);zero+=weight==0
                for t in range(3):
                    if not m&(1<<t):outside[label][t]+=1;outs[label][t].append(weight)
            for label in range(8):
                partials[label].append(math.fsum(buckets[label]))
                for t in range(3):outside_parts[label][t].append(math.fsum(outs[label][t]))
    require(sum(counts)==nodes,'Node partition incomplete');total=raw['volume']['total_tetrahedral_cm3']
    close=lambda a,b:abs(a-b)<=2e-13*max(abs(a),abs(b),1.)
    for label,row in enumerate(raw['exclusive_categories']):
        require(row['role_mask']==label,'Role ordering differs');stats=row['statistics']
        require(stats['nodes']==counts[label] and close(stats['lumped_volume_cm3'],math.fsum(partials[label])),'Independent node label/weight sum differs')
        for t in range(3):require(stats['outside'][t]['nodes']==outside[label][t] and close(stats['outside'][t]['lumped_volume_cm3'],math.fsum(outside_parts[label][t])),'Independent outside weight/count differs')
    selectors={'all':list(range(8)),'labelled_boundary':list(range(1,8)),'internal_unlabelled':[0]}
    for name,bits in [('inlet',1),('wall',2),('outlet',4),('inlet_and_wall',3),('inlet_and_outlet',5),('wall_and_outlet',6),('inlet_and_wall_and_outlet',7)]:
        selectors[name]=[label for label in range(8) if label&bits==bits]
    require(set(raw['inclusive_groups'])==set(selectors),'Missing/unknown inclusive group')
    for name,selected in selectors.items():
        stats=raw['inclusive_groups'][name]
        require(stats['nodes']==sum(counts[k] for k in selected) and close(stats['lumped_volume_cm3'],math.fsum(math.fsum(partials[k]) for k in selected)),
                'Independent inclusive role total differs')
        for t in range(3):
            require(stats['outside'][t]['nodes']==sum(outside[k][t] for k in selected) and
                    close(stats['outside'][t]['lumped_volume_cm3'],math.fsum(math.fsum(outside_parts[k][t]) for k in selected)),
                    'Independent inclusive outside role total differs')
    require(close(math.fsum(math.fsum(x) for x in partials),raw['volume']['sum_lumped_weights_cm3']) and zero==raw['volume']['zero_weight_nodes'],'Independent weight total differs')
    require(raw['reader_handles_closed'] is True and raw['all_cell_records_consumed'] is True and
            raw['exact_domain_difference_volume_measured'] is False and raw['native_projected_point_identity_compared'] is False,'Incorrect postprocessor scope')
    return dict(passed=True,node_counts_by_exclusive_role=counts,zero_weight_nodes=zero,
                independent_total_lumped_cm3=math.fsum(math.fsum(x) for x in partials),
                boundary_role_mask=fp(labels),lumped_weights_f64le=fp(weights),method='Streaming Python integer counts and math.fsum of all original binary64 weights')


def run(args):
    require(0<args.timeout_seconds<=1800,'Finite postprocessor timeout1..1800 required')
    orig,contained=original(args.containment_execution);fine=Path(orig['inputs_before'][0]['path']);member=Path(orig['membership']['proof']['path'])
    if contained['fine_node_records']>100000 or fine.stat().st_size>64*1024*1024:require(os.environ.get('CCS_JOB_ID'),'Large postprocessing only in native allocation')
    build=identity(args.driver);roles=read(args.roles);require(roles['kind']=='ns_exo_containment_explicit_boundary_roles' and roles['passed'] is True,'Explicit original BC role authority required')
    for pin in roles['authority']+[roles['role_file']]:require(same(fp(pin['path']),pin),'Explicit role authority changed')
    output=args.output.absolute();require(not output.exists(),'Fresh postprocessor execution required');output.mkdir(parents=True)
    before=[fp(fine),fp(member),fp(args.containment_execution),fp(args.roles),fp(roles['role_file']['path'])]
    before += [fp(x['path']) for x in roles['authority']]+[fp(orig['raw_result']['path'])]
    source_before=source_pins();value=dict(schema_version=1,kind='ns_exo_containment_postprocess_execution',passed=False,source=build['source'],
        build=fp(args.driver.parent/'build.json'),driver=fp(args.driver),original_containment=fp(args.containment_execution),inputs_before=before,
        source_files_before=source_before,native_job_id=os.environ.get('CCS_JOB_ID'),pde_qualified=False,performance_qualified=False)
    try:
        require(same(before[0],orig['inputs_before'][0]) and same(before[1],orig['membership']['proof']),'Original fine/membership bytes changed')
        argv=[str(args.driver.resolve()),'--fine',str(fine),'--membership',str(member),'--roles',roles['role_file']['path'],
              '--output',str(output/'products'),'--coordinate-units','cm','--expected-nodes',str(contained['fine_node_records']),
              '--expected-cells',str(contained['fine_elements_header_only']),'--max-work-bytes','536870912','--chunk-cells','65536']
        value['execution']=common.owned(argv,ROOT,output/'process.log',args.timeout_seconds)
        require(value['execution']['passed'],'Original postprocessor/cleanup failed');raw=read(output/'products/result.json')
        require(raw['kind']=='ns_exo_containment_postprocess_raw' and raw['passed'] is True and raw['fine_nodes']==contained['fine_node_records'] and raw['fine_tetrahedra']==contained['fine_elements_header_only'],'Raw postprocessor coverage differs')
        library=fp(raw['actual_netcdf']['dladdr_path']);require(same(library,build['dependencies']['actual_libnetcdf']),'Actual child netCDF differs')
        value.update(raw_result=fp(output/'products/result.json'),actual_child_libnetcdf=library,independent_node_stream_check=check_output(output/'products',member,raw))
        require([x['nodes'] for x in raw['inclusive_groups']['all']['outside']]==[x['outside'] for x in contained['containment']],'Original containment counts changed')
        value['passed']=True
    except Exception as exc:value['error']=type(exc).__name__+': '+str(exc)
    finally:
        try:
            after=[fp(Path(x['path'])) for x in before];value['inputs_after']=after
            require(all(same(a,b) for a,b in zip(before,after)) and source_before==source_pins(),'Postprocessor inputs/source changed');identity(args.driver)
            value['source_input_library_closure_passed']=True
        except Exception as exc:value.update(passed=False,source_input_library_closure_passed=False,closure_error=type(exc).__name__+': '+str(exc))
        save(output/'execution.json',value)
    return value


def main():
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
    q=sub.add_parser('roles');q.add_argument('--boundary',type=Path,required=True);q.add_argument('--output',type=Path,required=True)
    q=sub.add_parser('build');q.add_argument('--netcdf-prefix',type=Path,required=True);q.add_argument('--output',type=Path,required=True)
    q=sub.add_parser('run');q.add_argument('--driver',type=Path,required=True);q.add_argument('--containment-execution',type=Path,required=True)
    q.add_argument('--roles',type=Path,required=True);q.add_argument('--output',type=Path,required=True);q.add_argument('--timeout-seconds',type=int,required=True)
    args=p.parse_args();value={'roles':make_roles,'build':build,'run':run}[args.action](args)
    print(json.dumps(dict(action=args.action,passed=value['passed'])));return 0 if value['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
