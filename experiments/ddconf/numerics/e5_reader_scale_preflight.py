"""Metadata-only reader scale/cost preview; never launches MPI or a scheduler.

Existing sorted metadata can be reused. Every new P still needs an actual
reader, canonical sort, exhaustive comparison and fresh P-specific admission.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path, PurePosixPath
import re
import sys

WIDTHS={'E':104,'I':128,'L':120}
GiB=1024**3
PROFILE_SHA='a0c1b98c91187aaa24785ccb28c02143dee0826a1ce5e15f584ca988a4ba2948'


def require(ok,message):
    if not ok:raise ValueError(message)


def read(ref):
    require(isinstance(ref,dict)and type(ref.get('bytes'))is int and 0<ref['bytes']<=16*1024**2
            and re.fullmatch('[0-9a-f]{64}',str(ref.get('sha256',''))),'Bounded metadata fingerprint required')
    path=Path(ref.get('local_path',ref['path']))
    require(path.is_file()and not path.is_symlink(),'Expected a local regular metadata file')
    before=path.stat()
    with path.open('rb')as stream:raw=stream.read(min(before.st_size,16*1024**2)+1)
    after=path.stat()
    require(len(raw)==before.st_size==ref['bytes']and hashlib.sha256(raw).hexdigest()==ref['sha256']
            and(before.st_ino,before.st_size,before.st_mtime_ns)==(after.st_ino,after.st_size,after.st_mtime_ns),'Metadata fingerprint changed')
    def pairs(items):
        out={}
        for k,v in items:
            require(k not in out,'Repeated JSON key');out[k]=v
        return out
    def real(token):
        value=float(token);require(math.isfinite(value),'Nonfinite metadata');return value
    return json.loads(raw,object_pairs_hook=pairs,parse_float=real,
        parse_constant=lambda x:(_ for _ in()).throw(ValueError('Nonfinite metadata')))


def same(a,b):return all(a[k]==b[k]for k in('bytes','sha256'))


def remote(path):
    require(isinstance(path,str)and path.startswith('/home/share/')and not any(c in path for c in'\n\r\t\x00\\')
            and '..'not in PurePosixPath(path).parts,'Explicit absolute DTFS path required')
    return path


def layout(ranks,nodes,ppn,memory_mib):
    require(all(type(x)is int and x>0 for x in(ranks,nodes,ppn,memory_mib))and ranks<=1024
            and ppn==128 and ranks==nodes*ppn,'Reader layout must be P=N*128, 1..1024 ranks')
    require(ppn*memory_mib<=450000,'Per-node request exceeds the existing SZ ordinary-memory ceiling')
    return dict(ranks=ranks,nodes=nodes,ranks_per_node=ppn,cores_per_rank=1,memory_mib_per_rank=memory_mib,
        memory_mib_per_node=ppn*memory_mib,total_reserved_memory_mib=ranks*memory_mib,exclusive=True,
        UCX_TLS='tcp,sm,self',sort_workers=1)


def physical(sorted_):
    require(sorted_.get('kind')=='ns_exo_mesh_stream_sorted'and sorted_.get('passed')is True
            and sorted_.get('contract')=='ddconf-mesh-stream-v1','Passed original sorted metadata required')
    counts,records=sorted_['counts'],sorted_['records']
    require(all(type(counts[k])is int and counts[k]>0 for k in('vertices','edges','faces','tetrahedra','boundary_faces'))
            and all(type(records[k])is int and records[k]>0 for k in WIDTHS),'Positive integer physical counts required')
    require(records['E']==sum(counts[k]for k in('vertices','edges','faces','tetrahedra'))
            and records['I']==4*counts['tetrahedra']==2*counts['faces']-counts['boundary_faces']
            and records['L']>=2*records['E'],'TET4 physical count equations differ')
    require(type(sorted_['bucket_bits'])is int and 0<=sorted_['bucket_bits']<=6,'Unsupported bucket policy')
    total=0
    for kind,width in WIDTHS.items():
        buckets=sorted_['streams'][kind]
        require(len(buckets)==1<<sorted_['bucket_bits']and sum(x['records']for x in buckets)==records[kind],
                'Incomplete canonical bucket list')
        for item in buckets:
            require(type(item['records'])is int and item['records']>=0 and item['record_bytes']==width
                    and item['bytes']==width*item['records'],'Canonical width/length differs')
            total+=item['bytes']
    require(all(sorted_['geometry'].get(k)is True for k in
        ('passed','face_incidence_1_or_2','boundary_covered_once','positive_volumes','finite_positive_boundary_area')),
        'Original geometry checks are incomplete')
    return total


def extra_passes(records,capacity):
    runs=(records+capacity-1)//capacity;passes=0
    while runs>32:
        runs=(runs+31)//32;passes+=1
    return passes


def costs(sorted_,buffer_mib,previous_count,source_bytes,cache_bytes,retained_bytes,cap_bytes):
    R=physical(sorted_)
    require(type(buffer_mib)is int and 1<=buffer_mib<=4096 and type(previous_count)is int and previous_count>=0,
            'Invalid external-sort/previous-reader budget')
    observed_extra=unconditional_extra=0;max_runs={}
    for kind,width in WIDTHS.items():
        capacity=max(1,buffer_mib*1024**2//width)
        observed_extra+=sum(x['bytes']*extra_passes(x['records'],capacity)for x in sorted_['streams'][kind])
        unconditional_extra+=sorted_['records'][kind]*width*extra_passes(sorted_['records'][kind],capacity)
        max_runs[kind]=max(((x['records']+capacity-1)//capacity for x in sorted_['streams'][kind]),default=0)
    pairs=previous_count+2 # oracle/prewrite plus every listed old/new reader
    # Sort: raw->partitions, partitions->initial runs, runs->canonical, then
    # complete geometry read. SHA is updated in those reads/writes. Successful
    # private cleanup unlinks files; it does not hash all private files again.
    sort_read=4*R+observed_extra;sort_write=3*R+observed_extra
    return dict(canonical_bytes_R=R,record_widths=WIDTHS,records=sorted_['records'],counts=sorted_['counts'],
        reader_new_raw_write_bytes=R,
        successful_equivalent_bucket_model=dict(basis='Only if new physical records equal the archived canonical set',
            max_initial_runs_per_bucket=max_runs,additional_retained_merge_bytes=observed_extra,
            sorter_peak_generated_bytes=3*R+observed_extra,incremental_raw_plus_sort_peak_bytes=4*R+observed_extra,
            aggregate_peak_from_historical_retention=retained_bytes+4*R+observed_extra,
            historical_cap_headroom_bytes=cap_bytes-retained_bytes-4*R-observed_extra,
            sort_logical_read_bytes=sort_read,sort_logical_write_bytes=sort_write),
        unconditional_count_bound=dict(basis='All records of each kind may route to one bucket before equality is proven',
            additional_retained_merge_bytes=unconditional_extra,sorter_peak_generated_bytes=3*R+unconditional_extra,
            incremental_raw_plus_sort_peak_bytes=4*R+unconditional_extra,
            aggregate_peak_from_historical_retention=retained_bytes+4*R+unconditional_extra,
            historical_cap_headroom_bytes=cap_bytes-retained_bytes-4*R-unconditional_extra),
        exhaustive_compare_pairs=pairs,bytes_compared_counter=pairs*R,compare_actual_two_sided_read_bytes=2*pairs*R,
        known_full_input_hash_reads_bytes=2*source_bytes+4*cache_bytes,
        known_core_logical_IO_bytes=R+sort_read+sort_write+2*pairs*R+2*source_bytes+4*cache_bytes,
        retained_after_success_bytes=2*R,
        exclusions=['Collective HDF5 data/metadata reads are not inferred from the file extent.',
                    'Extra source/build/library hashes, metadata/stat traffic, page-cache effects and failure files are not included.',
                    'Historical retained bytes are not a current live inventory or a filesystem quota.',
                    'No disk file is deleted by this preview. Only a future successful sorter may clean its own private runs.'])


def render(request):
    require(request['kind']=='ns_exo_reader_scale_preflight_request'and request['schema_version']==1,'Unknown request schema')
    target=request['target'];resources=layout(target['ranks'],target['nodes'],target['ranks_per_node'],target['memory_mib_per_rank'])
    refs=request['metadata'];prepared,oracle,prewrite,generation=(read(refs[k])for k in('prepared','oracle_sorted','prewrite_sorted','generation'))
    require(prepared.get('kind')=='ns_exo_mesh_stream_prepared'and prepared.get('passed')is True,'Passed prepared baseline required')
    for k in('oracle_sorted','prewrite_sorted','generation'):
        require(same(prepared[k],refs[k])and prepared[k]['path']==refs[k]['path'],'Prepared metadata address/identity differs')
    require(oracle['role']=='oracle'and prewrite['role']=='prewrite'and same(oracle['input'],prepared['source_exodus'])
            and same(prewrite['input'],prepared['source_exodus'])and same(generation['cache'],prepared['cache'])
            and same(generation['source_exodus'],prepared['source_exodus']),'Prepared source/cache roles differ')
    R=physical(oracle);require(physical(prewrite)==R,'Canonical source/prewrite sizes differ')
    require(all(prewrite[k]==oracle[k]for k in('records','counts','bucket_bits','labels_registry','labels_registry_sha256')),
            'Prewrite physical canonical metadata differs from oracle')
    previous=[]
    for ref in refs['previous_readers']:
        row=read(ref)
        require(row['role']=='reader'and row['format']=='hdf5'and same(row['input'],prepared['cache'])and physical(row)==R,
                'Previous reader belongs to another input or contract')
        require(all(row[k]==oracle[k]for k in('records','counts','bucket_bits','labels_registry','labels_registry_sha256')),
                'Previous physical canonical metadata differs')
        previous.append(row['ranks'])
    expected=sorted(previous+[target['ranks']])
    require(all(type(p)is int and p>0 for p in expected)and len(expected)==len(set(expected)),
            'Each previous/new actual reader P must be unique; refuse before any MPI/data writes')
    tools=request['tools'];paths=request['paths'];bounds=request['bounds']
    require(set(tools)=={'campaign_script','validator_script','validator_driver','cache_script','cache_driver','submit_script','profile'},
            'Complete explicit immutable tool roles are required')
    for value in paths.values():remote(value)
    for ref in tools.values():
        remote(ref['path']);require(type(ref.get('bytes'))is int and ref['bytes']>0 and re.fullmatch('[0-9a-f]{64}',str(ref.get('sha256',''))),'Tool fingerprint required')
    require(tools['profile']['sha256']==PROFILE_SHA and request['python']=='/usr/bin/python3.9','Retain the reviewed fixed NEON profile and Python3.9 entry')
    require(generation['execution']['producer']['probe_binary_sha256']==tools['cache_driver']['sha256'],
            'Selected cache binary differs from immutable generation producer')
    require(type(bounds['disk_limit_bytes'])is int and 0<bounds['disk_limit_bytes']<=2**63-1
            and type(request['historical_retention']['bytes'])is int and request['historical_retention']['bytes']>=0,
            'Positive disk cap and explicit historical retained bytes required')
    for key in('reader_seconds','sort_seconds','comparison_seconds','admission_seconds','controller_seconds','native_seconds'):
        require(type(bounds[key])is int and bounds[key]>0,'Positive finite stage/native budget required')
    require(bounds['admission_seconds']==120 and bounds['controller_seconds']>=sum(bounds[k]for k in
        ('reader_seconds','sort_seconds','comparison_seconds','admission_seconds'))+60
        and bounds['native_seconds']>=bounds['controller_seconds']+120,'Finite outer/stage ceilings do not fit')
    require(bounds['producer_buffer_mib']==8 and bounds['buffer_mib']==256 and oracle['bucket_bits']==6,
            'Keep the already tested 8MiB producer /256MiB sort /64-bucket contract')
    memory_per_node=resources['memory_mib_per_node'];P=target['ranks'];out=PurePosixPath(paths['output'])
    command=[request['python'],'-B',tools['campaign_script']['path'],'reader','--prepared',refs['prepared']['path'],
        '--output',str(out),'--oracle-script',tools['validator_script']['path'],'--oracle-driver',tools['validator_driver']['path'],
        '--cache-script',tools['cache_script']['path'],'--cache-driver',tools['cache_driver']['path'],
        '--scratch-root',paths['scratch_root'],'--disk-limit-bytes',str(bounds['disk_limit_bytes']),
        '--reader-rank-max-bytes',str(8*GiB),'--producer-buffer-mib','8','--buffer-mib','256','--bucket-bits','6',
        '--ranks',str(P),'--requested-memory-mib',str(memory_per_node),'--total-seconds',str(bounds['controller_seconds']),
        '--reader-seconds',str(bounds['reader_seconds']),'--sort-seconds',str(bounds['sort_seconds']),
        '--comparison-seconds',str(bounds['comparison_seconds']),'--progress-seconds','30']
    for ref in refs['previous_readers']:command+=['--previous-reader',ref['path']]
    command+=['--allocation-receipt',paths['submission']+'/submission.json','--run']
    model=costs(oracle,256,len(previous),prepared['source_exodus']['bytes'],prepared['cache']['bytes'],
                request['historical_retention']['bytes'],bounds['disk_limit_bytes'])
    model['new_raw_files']=3*P
    return dict(kind='ns_exo_reader_scale_metadata_preflight',schema_version=1,passed=True,
        scope='Metadata-only cost/argv derivation. No full campaign preflight, native allocation, MPI, new admission or PDE.',
        case=request['case'],resources=resources,bounds=bounds,paths=paths,tools=tools,metadata=refs,
        actual_previously_proven_reader_ranks=previous,prospective_expected_reader_ranks=expected,
        historical_retention=request['historical_retention'],cost_model=model,campaign_argv=command,
        source_backend_inherited=prepared['source_backend'],builtin_key_reuse_inherited=prepared['stream_builtin_key_reuse'],
        reader_additional_buffer_bound_bytes_per_rank=4*8*1024**2,default_individual_label_index_cap_bytes=512*1024**2,
        ready_to_execute=False,actual_four_node_proof=False,new_reader_rank_admitted=False,
        formal_PDE_plan_supports_512=False,
        prerequisites=['Review an actual four-host/512-rank tiny load->sort->full-byte-compare/admit terminal, not this printed P.',
            'Recheck frozen tools/profile and live retained footprint before a new patient reader; all failures remain retained.',
            'A new 512 reader admission is geometry only. Fresh same-source P512 main mesh/capacity and strict runtime witnesses are separate.',
            'Current formal/capacity SDKs and the original 24-row audit intentionally accept only128/256; use a separately reviewed future extension.'],
        new_MPI_launches=0,new_scheduler_submissions=0,new_scheduler_queries=0)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--request',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
    a=p.parse_args();require(not a.output.exists(),'Fresh output required')
    before=a.request.stat();require(0<before.st_size<=16*1024**2,'Bounded request required')
    with a.request.open('rb')as stream:raw=stream.read(before.st_size+1)
    require(len(raw)==before.st_size,'Request changed during initial read')
    ref=dict(path=str(a.request),bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
    try:result=render(read(ref))
    except(ValueError,KeyError,TypeError,OSError)as error:
        result=dict(kind='ns_exo_reader_scale_metadata_preflight',schema_version=1,passed=False,error=str(error),ready_to_execute=False,
                    new_MPI_launches=0,new_scheduler_submissions=0,new_scheduler_queries=0)
    result['request']=ref
    with a.output.open('x',encoding='utf-8',newline='\n')as f:json.dump(result,f,indent=2,allow_nan=False);f.write('\n')
    print(json.dumps(dict(passed=result['passed'],ready_to_execute=False,new_MPI_launches=0)))
    return 0 if result['passed']else 1


if __name__=='__main__':sys.exit(main())
