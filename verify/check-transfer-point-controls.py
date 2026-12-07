"""Pure small synthetic protocol controls, not compute/solver qualification."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('point_comparison',ROOT/'experiments/ddconf/numerics/transfer_point_compare.py')
tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args();assert not args.output.exists();checks=[]
    def check(name,value):assert value,name;checks.append(dict(name=name,passed=True))
    def reject(name,function):
        try:function()
        except (ValueError,OSError,KeyError,struct.error):checks.append(dict(name=name,passed=True));return
        raise AssertionError(name)
    row=tool.RECORD.pack(0.,0.,0.,0.,0,0,15,7,7,0,0,0)
    check('fixed48',len(row)==48)
    check('four-free-three-zero',tool.values(tool.decode(row,0,2))[:3]==[1,4,3])
    pressure=tool.RECORD.pack(0.,0.,0.,0.,0,0,8,0,0,0,0,0)
    check('fine-constrained-components-are-not-zero-rows',tool.values(tool.decode(pressure,0,1))[:3]==[1,1,0])
    for name,index,value in [('reserved',46,1),('nonfree-zero',40,8),('unknown-flags',45,32),('overlapping-zero-reason',43,1),('wrong-query-flag',36,1),('zero-reason-missing',42,0)]:
        changed=bytearray(row);changed[index]=value;reject(name,lambda changed=bytes(changed):tool.decode(changed,0,2))
    for name,value in [('negative-zero',-0.),('nan',float('nan')),('infinity',float('inf'))]:
        changed=bytearray(row);struct.pack_into('<d',changed,0,value);reject(name,lambda changed=bytes(changed):tool.decode(changed,0,2))
    changed=bytearray(row);struct.pack_into('<d',changed,24,.1);reject('false-projected',lambda:tool.decode(bytes(changed),0,2))
    repair=tool.RECORD.pack(1.,0.,0.,0.,0,1,15,0,0,0,0,7)
    check('actual-remote-repair-contract',tool.values(tool.decode(repair,1,2))[3:8]==[True,True,1,True,False])
    with tempfile.TemporaryDirectory()as directory:
        p=Path(directory)
        # Force a >32-way external merge without allowing duplicate point keys.
        chunks=[]
        for i in range(65):
            path=p/('input%03d.bin'%i);path.write_bytes(tool.RECORD.pack(float(i),0.,0.,0.,0,0,8,0,0,0,0,0));chunks.append(path)
        check('bounded-multipass-full-record-merge',tool.canonical(chunks,p/'canonical.bin')==65)
        duplicate=p/'duplicate.bin';duplicate.write_bytes(row+row)
        reject('duplicate-exact-coordinate-key',lambda:tool.canonical([duplicate],p/'duplicate-canonical.bin'))
        partial=p/'partial.bin';partial.write_bytes(row[:-1]);reject('partial-record',lambda:list(tool.blocks(partial)))
        jsonp=p/'duplicate.json';jsonp.write_bytes(b'{"value":1,"value":2}');reject('duplicate-json-key',lambda:tool.read(jsonp))
        jsonp=p/'nonfinite.json';jsonp.write_bytes(b'{"value":1e999}');reject('nonfinite-json',lambda:tool.read(jsonp))
        oversize=p/'oversize';oversize.write_bytes(b'x'*1025);reject('pre-read-file-bound',lambda:tool.fingerprint(oversize,1024))
        # Original raw coordinates are full precision; input duplicates refuse.
        mesh=p/'input.e';mesh.write_bytes(b'synthetic descriptor only; not a compute mesh')
        original=p/'original.json';tool.save(original,dict(schema_version=1,kind='ns_exo_transfer_original_coordinates',mesh=tool.fingerprint(mesh),coordinates=[[0.,0.,0.],[0.,0.,0.]]))
        reject('duplicate-original-coordinate',lambda:tool.original_coordinates(original,p/'canonical.bin'))
        raw=p/'rank-streams';raw.mkdir();total=dict(zip(tool.NAMES,[2,8,3,1,1,1,1,0,0]))
        for rank,data in enumerate([row,repair]):
            local=dict(zip(tool.NAMES,tool.values(tool.decode(data,rank,2))));stem='rank-%06d'%rank;(raw/(stem+'.bin')).write_bytes(data)
            tool.save(raw/(stem+'.json'),dict(schema_version=1,kind='ns_exo_transfer_point_rank',passed=True,contract=tool.CONTRACT,rank=rank,ranks=2,field_components=[3,1],record_bytes=48,stream=stem+'.bin',stream_bytes=48,byte_caps={'rank':1024,'total':2048},counts=local,global_counts=total,global_exact_zero_rows=3,owned_rows=[rank*4,rank*4+4],diagnostic_wall_seconds=.1,diagnostic_cpu_seconds=.1,diagnostic_payload_per_wall_Bps=480,process_since_start_hwm_bytes=4096))
        prefix=p/'csr';matrix=struct.pack('>4i',1211216,8,4,5)+struct.pack('>8i',0,0,0,1,1,1,1,1)+struct.pack('>5i',3,0,1,2,3)+struct.pack('>5d',1,1,1,1,1);Path(str(prefix)+'-P.bin').write_bytes(matrix)
        for name,vals in [('x',[0]*4+[1]*4),('y',[0]*8),('z',[0]*8),('component',[0,1,2,3]*2)]:Path(str(prefix)+'-nonaffine-'+name+'.bin').write_bytes(struct.pack('>2i',1211214,8)+struct.pack('>8d',*vals))
        original2=p/'original2.json';tool.save(original2,dict(schema_version=1,kind='ns_exo_transfer_original_coordinates',mesh=tool.fingerprint(mesh),coordinates=[[0.,0.,0.],[1.,0.,0.]]))
        log=p/'log';log.write_text('BENCH transfer_assembly owned_vertices=2 snapped_vertices=0\nBENCH transfer_remote moved_vertices=1 queries=1 repaired=1 unresolved=0\nBENCH transfer_point_export owned_vertices=2 free_rows=8 zero_rows=3 projected_vertices=0 queries=1 repaired=1 passed=1\nDDCONF_E2 zero_rows=3 fine_dofs=8 passed=1\n')
        result=tool.collect(SimpleNamespace(output=p/'collected',directory=raw,ranks=2,max_total_bytes=2048,sort_records=1,log=log,csr_prefix=prefix,original_coordinates=original2))
        check('synthetic-full-collector-CSR-constraint-zero-BENCH-contract',result['passed'] and result['independent_CSR']['passed'] and result['counts']['zero_rows']==3)
        comparison=tool.compare(SimpleNamespace(reference=p/'collected/result.json',actual=p/'collected/result.json',output=p/'comparison.json',max_total_bytes=2048))
        check('stream-comparator-completes-without-physical-claims',comparison['passed'] and comparison['identical_projected_and_zero_sets'])
    report=dict(kind='ns_exo_transfer_point_synthetic_controls',passed=True,checks=checks,scope='Fabricated bounded protocol/source controls only; no PETSc/MPI/CPU/PDE qualification',new_MPI=0,new_scheduler_queries=0,new_submissions=0,sources=[tool.fingerprint(Path(__file__)),tool.fingerprint(Path(tool.__file__))])
    tool.save(args.output,report);print(json.dumps(dict(passed=True,controls=len(checks))))


if __name__=='__main__':main()
