#!/usr/bin/env python3
"""Read-only closure of the fixed containment job; never query or submit.

Large input SHA values are taken from the original allocation's before/after
observations and the frozen staging authority, not re-created on a login node.
Only at most 48 distinct original sample coordinates are read through NetCDF.
"""
import argparse
from collections import Counter
import ctypes
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import struct
import time


def require(value,message):
    if not value:raise ValueError(message)


def read(path):return json.loads(Path(path).read_text())


def fp(path):
    path=Path(path).absolute();h=hashlib.sha256()
    with path.open('rb') as stream:
        while True:
            data=stream.read(1024*1024)
            if not data:break
            h.update(data)
    return dict(path=str(path),resolved_path=str(path.resolve()),bytes=path.stat().st_size,sha256=h.hexdigest())


def same(a,b):return a['bytes']==b['bytes'] and a['sha256']==b['sha256']


def sample_coordinates(path,library,samples):
    lib=ctypes.CDLL(library);integer=ctypes.c_int;size=ctypes.c_size_t
    lib.nc_open.argtypes=[ctypes.c_char_p,integer,ctypes.POINTER(integer)]
    lib.nc_inq_varid.argtypes=[integer,ctypes.c_char_p,ctypes.POINTER(integer)]
    lib.nc_get_var1_double.argtypes=[integer,integer,ctypes.POINTER(size),ctypes.POINTER(ctypes.c_double)]
    lib.nc_close.argtypes=[integer]
    def check(code):require(code==0,'Bounded independent NetCDF sample read failed: '+str(code))
    handle=integer();check(lib.nc_open(str(path).encode(),0,ctypes.byref(handle)));closed=False
    unique={}
    for row in samples:
        node=row['node_id_one_based'];xyz=row['xyz']
        if node in unique:
            require(all(struct.pack('<d',a)==struct.pack('<d',b) for a,b in zip(unique[node],xyz)),
                    'Conflicting duplicate original-node sample')
        unique[node]=xyz
    require(len(unique)<=48,'Sample read exceeds bounded scope')
    try:
        variables=[];x=integer();split=lib.nc_inq_varid(handle,b'coordx',ctypes.byref(x))==0
        for name in ([b'coordx',b'coordy',b'coordz'] if split else [b'coord']):
            var=integer();check(lib.nc_inq_varid(handle,name,ctypes.byref(var)));variables.append(var)
        for node,expected in unique.items():
            for axis in range(3):
                index=(size*1)(node-1) if split else (size*2)(axis,node-1)
                value=ctypes.c_double();check(lib.nc_get_var1_double(handle,variables[axis] if split else variables[0],index,ctypes.byref(value)))
                require(struct.pack('<d',value.value)==struct.pack('<d',expected[axis]),'Original node/sample coordinate differs')
        check(lib.nc_close(handle));closed=True
    finally:
        if not closed:lib.nc_close(handle)
    return dict(passed=True,distinct_original_node_ids=sorted(unique),coordinate_scalars_read=3*len(unique),
                method='Raw NetCDF C nc_get_var1_double, independent bounded ctypes reader; no scaling',reader_closed=True,
                full_large_payload_rehashed=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--preparation',type=Path,required=True)
    parser.add_argument('--native-query',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();require(not args.output.exists(),'Fresh independent audit output required')
    p=args.preparation.resolve();query=read(args.native_query);native_path=Path(query['stdout']['path'])
    require(query['exit_code']==0 and query['error'] is None and query['owned_cleanup']['passed'] is True and
            query['command'][-3:]==['-ll','-J','2191760'] and same(fp(native_path),query['stdout']),'Original own-job native query not closed')
    jobs=read(native_path)['data']['successData'];require(len(jobs)==1,'Native job count mismatch');job=jobs[0]
    require(job['jobId']=='2191760' and job['state']=='SUCCEEDED' and job['exitCode']==job['jobExitCode']==0,'Original native not successful')
    require(job['exclusive'] is True and job['jobWallClockLimit']==2400 and job['taskExecNodesCount']==1,'Wrong actual native resource scope')
    groups=job['resGroups'];require(len(groups)==1,'Wrong resource group count');group=groups[0]
    require(group['replica']==group['ntasksPerNode']==1 and int(group['nnodes'])==1 and
            group['resReq']['mem']==group['resAlloc']['mem']==2048 and group['resAlloc']['cpu']==1 and
            group['affinityRequest']==['core[count=1]'] and job['hasResourceAffinityReq'] is True,'Actual resources differ')
    if 'affResource' in group['resReq']:require(group['resReq']['affResource']==dict(core=1),'Known native core request contradicts')
    outer=read(p/'execution/controller-execution.json');execution=read(p/'execution/diagnostic/execution.json')
    require(outer['passed'] is True and outer['outer_small_identity_closure_passed'] is True and outer['native_job_id']==job['jobId'], 'Original outer execution failed')
    require(execution['passed'] is True and execution['source_input_library_closure_passed'] is True and execution['native_job_id']==job['jobId'],'Original diagnostic failed')
    require(outer['host']==job['taskExecNodes']==group['nodeResUsages'][0]['execNode'],'Actual diagnostic/native hosts differ')
    bind=outer['binding'];require(bind['actual_after']==[bind['bound_cpu']] and bind['bound_cpu'] in bind['allowed_before'],'Invalid original single-CPU binding')
    require(execution['execution']['passed'] is True and execution['execution']['exit_code']==0 and
            execution['execution']['timeout_seconds']==1500 and execution['execution']['cleanup']['passed'] is True and
            not execution['execution']['cleanup']['remaining_running'],'Original child/cleanup failed')
    closure=read(p/'native-bootstrap-closure.json');require(closure['passed'] is True and closure['controller_exit_code']==0,'Original profile closure failed')
    spec=importlib.util.spec_from_file_location('original_outer',p/'native-controller.py');outer_module=importlib.util.module_from_spec(spec);spec.loader.exec_module(outer_module)
    config=read(p/'config.json');runner,plan=outer_module.preflight(config)
    require(same(fp(p/'config.json'),outer['config']),'Original config proof changed')
    for before,after,authority in zip(execution['inputs_before'],execution['inputs_after'],plan['inputs']):
        require(same(before,after) and same(before,authority) and before['path']==after['path']==authority['path'],'Original native input hashes differ from authority')
    require(len(execution['inputs_before'])==len(execution['inputs_after'])==len(plan['inputs'])==2,'Input closure missing')
    require(execution['source_files_before']==runner.source_pins(),'Actual source closure differs')
    require(same(fp(config['driver']['path']),execution['driver']) and same(fp(config['build']['path']),execution['build']),'Actual driver/build differs')
    raw_path=p/'execution/diagnostic/products/result.json';require(same(fp(raw_path),execution['raw_result']),'Raw result identity differs')
    raw=read(raw_path);require(raw['passed'] is True and raw['kind']=='ns_exo_global_tet_containment_raw' and
        raw['fine_node_records']==7183990 and raw['coarse_tetrahedra']==156679 and raw['fine_elements_header_only']==37563960 and
        raw['all_coarse_cells_indexed'] is True and raw['all_pairs'] is False and raw['reader_handles_closed'] is True and
        raw['coordinate_units_declared']=='cm' and raw['tolerances']==[1e-10,1e-8,1e-6] and
        raw['native_projection_point_identity_compared'] is False and raw['pde_qualified'] is False and raw['performance_qualified'] is False,'Raw scope/coverage mismatch')
    counts=Counter();membership=p/'execution/diagnostic/products/membership.bin'
    with membership.open('rb') as stream:
        while True:
            data=stream.read(1024*1024)
            if not data:break
            counts.update(data)
    require(set(counts)<={0,4,6,7} and sum(counts.values())==7183990,'Invalid or incomplete original-node membership')
    require(same(fp(membership),execution['membership']['proof']),'Original membership identity differs')
    samples=[]
    with membership.open('rb') as stream:
        for t,row in enumerate(raw['containment']):
            inside=sum(n for mask,n in counts.items() if mask&(1<<t))
            require(row['barycentric_tolerance']==raw['tolerances'][t] and row['inside']==inside and row['outside']==7183990-inside,'Independent counts disagree')
            for sample in row['outside_samples']:
                node=sample['node_id_one_based'];require(isinstance(node,int) and 1<=node<=7183990 and len(sample['xyz'])==3 and all(math.isfinite(x) for x in sample['xyz']),'Invalid original-node sample')
                stream.seek(node-1);mask=stream.read(1)[0]
                require(mask==sample['membership_mask'] and not mask&(1<<t),'Outside sample differs from complete membership')
                samples.append(sample)
    require(raw['containment'][0]['inside']<=raw['containment'][1]['inside']<=raw['containment'][2]['inside'],'Nonmonotone global counts')
    library=fp(raw['actual_netcdf']['dladdr_path'])
    require(same(library,execution['actual_child_libnetcdf']) and same(library,runner.driver_identity(Path(config['driver']['path']))['dependencies']['actual_libnetcdf']),'Actual netCDF closure differs')
    work=raw['work'];require(0<=work['exact_pairs']<=work['predicate_pairs']<=2000000000 and work['bbox_pairs']==work['predicate_pairs'],'Work budget/counter mismatch')
    require(all(math.isfinite(x) and x>=0 for x in raw['timing'].values()) and 0<raw['max_rss_bytes']<2048*1024*1024,'Invalid original cost observations')
    sample_check=sample_coordinates(Path(plan['inputs'][0]['path']),library['path'],samples)
    value=dict(schema_version=1,kind='ns_exo_global_containment_independent_terminal_audit',passed=True,job_id=job['jobId'],
        scope='Original global raw vertex containment and execution closure only; no PDE or projected-point identity claim',
        native_terminal=fp(native_path),native_query=fp(args.native_query),source=execution['source'],source_index=fp(p/'source-index.json'),
        original_outer=fp(p/'execution/controller-execution.json'),original_execution=fp(p/'execution/diagnostic/execution.json'),
        original_raw=fp(raw_path),membership=fp(membership),profile_closure=fp(p/'native-bootstrap-closure.json'),
        counts_by_mask={str(k):counts[k] for k in (0,4,6,7)},containment=raw['containment'],work=work,timing=raw['timing'],max_rss_bytes=raw['max_rss_bytes'],
        actual_child_libnetcdf=library,sample_coordinate_check=sample_check,resources=config['resources'],host=outer['host'],binding=bind,
        input_hash_scope='Original actual-allocation before/after complete SHA matched frozen staging authority; post-audit stat only',
        post_audit_large_payload_rehashed=False,pde_qualified=False,performance_qualified=False,actual_native_queries=0,actual_submissions=0,
        auditor=fp(__file__),observed_ns=time.time_ns())
    with args.output.open('x') as stream:json.dump(value,stream,indent=2,allow_nan=False);stream.write('\n')
    print(json.dumps(dict(passed=True,audit=fp(args.output),counts_by_mask=value['counts_by_mask'],sample_coordinate_check=sample_check)))


if __name__=='__main__':main()
