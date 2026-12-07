"""Pure metadata/layout/cost controls; no MPI, remote access or queue calls."""
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('reader_scale_preflight',HERE.parent/'experiments/ddconf/numerics/e5_reader_scale_preflight.py')
tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)


def save(path,value):
    with path.open('x',encoding='utf-8',newline='\n')as f:json.dump(value,f,allow_nan=False);f.write('\n')
    raw=path.read_bytes();return dict(path='/home/share/fixture/'+path.name,local_path=str(path),bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())


def fixture(root,P=512,previous=(128,256),bad=None):
    root.mkdir();source=dict(path='/home/share/fixture/source.e',bytes=99,sha256='a'*64);cache=dict(path='/home/share/fixture/topology.h5',bytes=100,sha256='b'*64)
    counts=dict(vertices=4,edges=6,faces=4,tetrahedra=1,boundary_faces=4);records=dict(E=15,I=4,L=32)
    def sorted_(role,ranks,input_):
        streams={kind:[dict(records=records[kind]if n==0 else 0,bytes=(records[kind]if n==0 else 0)*width,record_bytes=width,
            path='/home/share/fixture/'+kind+str(n),sha256='d'*64)for n in range(64)]for kind,width in tool.WIDTHS.items()}
        return dict(kind='ns_exo_mesh_stream_sorted',passed=True,contract='ddconf-mesh-stream-v1',role=role,format='hdf5'if role=='reader'else'raw-exodus'if role=='oracle'else'exodus',ranks=ranks,input=input_,counts=counts,records=records,streams=streams,bucket_bits=6,
            labels_registry={'labels':[{'name':'depth','default_value':-1}]},labels_registry_sha256='e'*64,
            geometry={k:True for k in('passed','face_incidence_1_or_2','boundary_covered_once','positive_volumes','finite_positive_boundary_area')})
    oracle=save(root/'oracle.json',sorted_('oracle',1,source));prewrite=save(root/'prewrite.json',sorted_('prewrite',1,source))
    generation=save(root/'generation.json',dict(source_exodus=source,cache=dict(cache,bytes=101)if bad=='cache-mismatch'else cache,
        execution=dict(producer=dict(probe_binary_sha256='c'*64))))
    prepared=save(root/'prepared.json',dict(kind='ns_exo_mesh_stream_prepared',passed=True,source_exodus=source,cache=cache,
        source_backend='indexed',stream_builtin_key_reuse=True,oracle_sorted=oracle,prewrite_sorted=prewrite,generation=generation))
    readers=[save(root/('reader-'+str(i)+'.json'),sorted_('reader',p,cache))for i,p in enumerate(previous)]
    tools={k:dict(path='/home/share/fixture/'+k,bytes=100,sha256='c'*64 if k=='cache_driver'else tool.PROFILE_SHA if k=='profile'else'f'*64)for k in
        ('campaign_script','validator_script','validator_driver','cache_script','cache_driver','submit_script','profile')}
    return dict(kind='ns_exo_reader_scale_preflight_request',schema_version=1,case='manufactured-metadata-only',python='/usr/bin/python3.9',
        target=dict(ranks=P,nodes=P//128,ranks_per_node=128,memory_mib_per_rank=3072),tools=tools,
        paths=dict(project='/home/share/fixture/project',output='/home/share/fixture/new-reader',scratch_root='/home/share/fixture',submission='/home/share/fixture/new-submission'),
        metadata=dict(prepared=prepared,oracle_sorted=oracle,prewrite_sorted=prewrite,generation=generation,previous_readers=readers),
        historical_retention=dict(bytes=10000,scope='synthetic historical only'),
        bounds=dict(reader_seconds=600,sort_seconds=300,comparison_seconds=180,admission_seconds=120,controller_seconds=1500,native_seconds=1800,
                    disk_limit_bytes=1024**4,buffer_mib=256,producer_buffer_mib=8))


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--observed-sorted',type=Path);a=p.parse_args();checks=[]
    def check(name,ok):
        if not ok:raise AssertionError(name)
        checks.append(name)
    def reject(name,fn,*values):
        try:fn(*values)
        except(ValueError,TypeError,KeyError,OSError):checks.append(name);return
        raise AssertionError('Accepted '+name)
    with tempfile.TemporaryDirectory()as temp:
        root=Path(temp)
        for P,old in((128,()),(256,(128,)),(512,(128,256))):
            r=fixture(root/str(P),P,old);out=tool.render(r);cmd=out['campaign_argv'];cost=out['cost_model'];R=5912
            check('generic-layout-'+str(P),out['resources']['nodes']==P//128 and cmd[cmd.index('--ranks')+1]==str(P))
            check('exact-expected-P-'+str(P),out['prospective_expected_reader_ranks']==[*old,P]and out['actual_previously_proven_reader_ranks']==list(old))
            check('no-new-P-qualification-'+str(P),out['ready_to_execute']is False and out['actual_four_node_proof']is False and out['new_reader_rank_admitted']is False)
            check('canonical-width-cost-'+str(P),cost['canonical_bytes_R']==R and cost['new_raw_files']==3*P)
            check('two-sided-comparison-'+str(P),cost['compare_actual_two_sided_read_bytes']==2*(len(old)+2)*R)
            check('sort-check-pass-IO-'+str(P),cost['successful_equivalent_bucket_model']['sort_logical_read_bytes']==4*R
                and cost['successful_equivalent_bucket_model']['sort_logical_write_bytes']==3*R)
            check('input-hash-read-accounting-'+str(P),cost['known_full_input_hash_reads_bytes']==2*99+4*100)
        r=fixture(root/'bad-cache',bad='cache-mismatch');reject('cache-generation-mismatch',tool.render,r)
        reject('new-P-already-in-previous',tool.render,fixture(root/'duplicate-current',128,(128,)))
        reject('duplicate-previous-P',tool.render,fixture(root/'duplicate-previous',512,(128,128)))
        r=fixture(root/'base')
        for name,change in(('four-node-wrong-rank',lambda x:x['target'].__setitem__('nodes',3)),
            ('per-node-memory-ceiling',lambda x:x['target'].__setitem__('memory_mib_per_rank',4096)),
            ('stage-budget-does-not-fit',lambda x:x['bounds'].__setitem__('controller_seconds',500)),
            ('native-budget-does-not-fit',lambda x:x['bounds'].__setitem__('native_seconds',1501)),
            ('wrong-reviewed-profile',lambda x:x['tools']['profile'].__setitem__('sha256','0'*64)),
            ('wrong-cache-binary',lambda x:x['tools']['cache_driver'].__setitem__('sha256','0'*64)),
            ('negative-disk-cap',lambda x:x['bounds'].__setitem__('disk_limit_bytes',-1)),
            ('unknown-buffer-contract',lambda x:x['bounds'].__setitem__('producer_buffer_mib',64)),
            ('unsafe-output-path',lambda x:x['paths'].__setitem__('output','/home/share/fixture/../old'))):
            bad=copy.deepcopy(r);change(bad);reject(name,tool.render,bad)
        forged=copy.deepcopy(r);forged['ready_to_execute']=True;forged['actual_four_node_proof']=True
        check('caller-bools-cannot-admit-512',tool.render(forged)['ready_to_execute']is False)
        c=tool.costs(tool.read(r['metadata']['oracle_sorted']),256,2,99,100,2**40,2**40)
        check('negative-headroom-remains-visible',c['unconditional_count_bound']['historical_cap_headroom_bytes']<0)
        check('worst-merge-pass-is-retained',tool.extra_passes(33,1)==1 and tool.extra_passes(1025,1)==2)
        config=root/'request.json'
        with config.open('x',encoding='utf-8',newline='\n')as f:json.dump(r,f)
        argv=[sys.executable,'-B',str(Path(tool.__file__).resolve()),'--request',str(config),'--output',str(root/'plan.json')]
        child=subprocess.run(argv,capture_output=True,timeout=30)
        check('actual-plan-CLI-no-scheduler',child.returncode==0 and json.loads((root/'plan.json').read_bytes())['new_scheduler_submissions']==0)
        again=subprocess.run(argv,capture_output=True,timeout=30);check('fresh-output-required',again.returncode!=0)
        if a.observed_sorted:
            raw=a.observed_sorted.read_bytes();ref=dict(path=str(a.observed_sorted),bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
            sorted_=tool.read(ref);c=tool.costs(sorted_,256,2,975748264,5650099066,671053059689,1024**4)
            check('actual-37M-canonical-R',c['canonical_bytes_R']==82552396960)
            check('actual-bucket-sort-3R',c['successful_equivalent_bucket_model']['sorter_peak_generated_bytes']==247657190880)
            check('actual-unconditional-5R-new-footprint',c['unconditional_count_bound']['incremental_raw_plus_sort_peak_bytes']==412761984800)
    with a.output.open('x',encoding='utf-8',newline='\n')as f:
        json.dump(dict(kind='ns_exo_reader_scale_metadata_controls',passed=True,count=len(checks),checks=checks,
            new_MPI_launches=0,new_scheduler_submissions=0,new_scheduler_queries=0),f,indent=2);f.write('\n')
    print(json.dumps(dict(passed=True,checks=len(checks))))


if __name__=='__main__':main()
