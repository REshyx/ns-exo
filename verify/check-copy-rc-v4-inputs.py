#!/usr/bin/env python3
"""Tiny real-file copy/refusal tests; never touch project data or MPI."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import time
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
s = importlib.util.spec_from_file_location('copy_input_controls', ROOT / 'experiments/ddconf/copy_rc_v4_inputs.py')
copy = importlib.util.module_from_spec(s); s.loader.exec_module(copy)


def main():
    p = argparse.ArgumentParser(); p.add_argument('--output', type=Path, required=True); args = p.parse_args()
    checks = []
    def accept(name, ok):
        assert ok, name; checks.append({'name': name, 'passed': True})
    with tempfile.TemporaryDirectory(prefix='rc-input-copy-controls-') as temporary:
        d = Path(temporary); payload = bytes(range(256)) * 256
        source = d / 'source.bin'; source.write_bytes(payload); initial = copy.metadata(source)
        def asset(name):
            return {'name': name, 'source': str(source), 'target': str(d / (name + '.bin')), 'bytes': len(payload), 'sha256': hashlib.sha256(payload).hexdigest()}
        a = asset('good'); result = copy.copy_one(a, d / 'good.partial', 4096, time.monotonic()+10)
        accept('stream_copy_and_target_readback', result['passed'] and Path(a['target']).read_bytes()==payload)
        accept('independent_inode_and_single_link', result['target_after']['inode'] != initial['inode'] and result['target_after']['nlink']==1)
        accept('original_inode_nlink_mtime_ctime_unchanged', copy.unchanged(initial,copy.metadata(source)))
        accept('only_original_single_read_plus_new_target_readback', result['source_payload_bytes_read']==len(payload) and result['target_readback']['payload_bytes_read']==len(payload))
        accept('successful_private_name_removed', not (d/'good.partial').exists())
        accept('actual_atomic_backend_explicit', result['atomic_publication']['backend'] in ('renameat2_RENAME_NOREPLACE','own_verified_stage_link_noreplace'))
        denied = copy.copy_one(a,d/'denied.partial',4096,time.monotonic()+10)
        accept('existing_target_requires_explicit_receipt', not denied['passed'] and 'explicit' in denied['error'] and not (d/'denied.partial').exists())
        reused = copy.copy_one(a,d/'reuse.partial',4096,time.monotonic()+10,reuse=result)
        accept('explicit_completed_item_reuse_checks_target_only', reused['passed'] and reused['source_payload_bytes_read']==0 and reused['reused_completed_target'])
        b = asset('bad-sha'); b['sha256']='0'*64
        bad = copy.copy_one(b,d/'bad-sha.partial',4096,time.monotonic()+10)
        accept('bad_SHA_never_published', not bad['passed'] and not Path(b['target']).exists() and (d/'bad-sha.partial').exists())
        c = asset('interrupted')
        def interrupt(*_): raise InterruptedError('synthetic data-copy interrupt')
        stopped = copy.copy_one(c,d/'interrupted.partial',4096,time.monotonic()+10,interrupt)
        accept('interrupted_partial_preserved_without_final', not stopped['passed'] and 0<(d/'interrupted.partial').stat().st_size<len(payload) and not Path(c['target']).exists())
        again = copy.copy_one(c,d/'interrupted.partial',4096,time.monotonic()+10)
        accept('failed_partial_not_resumed_or_overwritten', not again['passed'] and 'Fresh private' in again['error'])
        expired = copy.copy_one(asset('expired'),d/'expired.partial',4096,time.monotonic()-1)
        accept('expired_deadline_before_data_read', not expired['passed'] and not (d/'expired.partial').exists())
        race = asset('race'); original_publish = copy.publish_new
        def racing(stage,target):
            target.write_bytes(b'preserve-other-writer'); return original_publish(stage,target)
        with mock.patch.object(copy,'publish_new',racing): r=copy.copy_one(race,d/'race.partial',4096,time.monotonic()+10)
        accept('atomic_publication_EEXIST_preserves_other_file', not r['passed'] and Path(race['target']).read_bytes()==b'preserve-other-writer' and (d/'race.partial').exists())
        alias = asset('alias'); os.link(source,alias['target'])
        forged = dict(result,source=str(source),target=alias['target'],target_after=copy.metadata(alias['target']))
        alias_result = copy.copy_one(alias,d/'alias.partial',4096,time.monotonic()+10,reuse=forged)
        accept('original_inode_alias_is_rejected_even_with_content_receipt', not alias_result['passed'] and 'aliases original' in alias_result['error'])
        changed = asset('changed'); old_stream=copy.stream_copy
        def mutate(*argv):
            r=old_stream(*argv);source.write_bytes(b'changed'+payload[7:]);return r
        with mock.patch.object(copy,'stream_copy',mutate): r=copy.copy_one(changed,d/'changed.partial',4096,time.monotonic()+10)
        accept('source_metadata_mutation_detected_before_publish', not r['passed'] and 'changed during copy' in r['error'] and not Path(changed['target']).exists())
        source.write_bytes(payload)
        times=asset('private-times');original_metadata=copy.metadata;seen=[0]
        def delayed_metadata(path):
            value=original_metadata(path)
            if Path(path).name=='private-times.partial':
                seen[0]+=1
                if seen[0]>=2:value.update(mtime_ns=value['mtime_ns']+1000,ctime_ns=value['ctime_ns']+1000)
            return value
        with mock.patch.object(copy,'metadata',delayed_metadata):r=copy.copy_one(times,d/'private-times.partial',4096,time.monotonic()+10)
        accept('private_timestamp_drift_requires_same_fd_and_SHA',r['passed'] and bool(r['target_readback']['observed_time_drift']) and r['target_readback']['sha256']==times['sha256'])
        victim=d/'fd-victim.bin';victim.write_bytes(payload);counts=[0]
        def swapped_path(path):
            value=original_metadata(path)
            if Path(path)==victim:
                counts[0]+=1
                if counts[0]>=2:value['inode']+=1
            return value
        with mock.patch.object(copy,'metadata',swapped_path):
            try:copy.digest(victim,4096,private_target=True)
            except ValueError as error:accept('private_path_swap_still_rejected','descriptor' in str(error))
            else:raise AssertionError('private path replacement accepted')
        accept('test_data_only_under_new_temporary_directory', all(str(d) in row['source'] for row in [a,b,c,race,alias,changed]))
    value={'schema_version':1,'kind':'rc_v4_copy_tiny_controls','passed':True,'checks':checks,'actual_publication_backend':result['atomic_publication'],
           'new_MPI':0,'native_queries':0,'submissions':0,
           'scope':'New tiny temporary files only; no original project payload, qualification or scheduler action'}
    copy.save(args.output,value);print('PASS',len(checks),'tiny copy/refusal controls')


if __name__=='__main__': main()
