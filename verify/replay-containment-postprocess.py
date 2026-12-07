#!/usr/bin/env python3
"""Offline original-archive replay; no scheduler, MPI, netCDF input or payload IO."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'experiments/ddconf'))
import containment_postprocess as post


def require(value,message):
    if not value:raise ValueError(message)


class Archive:
    def __init__(self,index):
        self.index=Path(index).resolve();value=json.loads(self.index.read_bytes());self.rows={}
        require(value.get('kind')=='ns_exo_containment_postprocess_closed_original_archive' and value.get('job_id')=='2192018','Wrong original closed archive')
        for row in value['files']:
            require(row['path'] not in self.rows,'Duplicate original archive path')
            path=(self.index.parent/row['archive_path']).resolve()
            require(path.is_relative_to(self.index.parent),'Archive path escapes original directory')
            require(post.same(post.fp(path),row),'Archived original bytes differ: '+row['path']);self.rows[row['path']]=(path,row)
        self.value=value
    def locate(self,path):
        require(str(path) in self.rows,'Missing original proof/output: '+str(path));return self.rows[str(path)][0]
    def read(self,path):return json.loads(self.locate(path).read_bytes())
    def check(self,pin):require(post.same(post.fp(self.locate(pin['path'])),pin),'Original proof descriptor differs')


class Products:
    def __init__(self,archive,prefix):self.archive,self.prefix=archive,prefix
    def __truediv__(self,name):return self.archive.locate(self.prefix+'/'+name)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--archive-index',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    require(not args.output.exists(),'Fresh local replay output required');archive=Archive(args.archive_index)
    prefix='/home/share/nsls_chenrl/ns-exo-port-20261119/ddconf-containment-postprocess-dev-20261120/sdk-001/preparation-001'
    raw_prefix=prefix+'/execution/postprocess/products';ex=archive.read(prefix+'/execution/postprocess/execution.json');outer=archive.read(prefix+'/execution/controller-execution.json')
    query=archive.read(prefix+'/independent-monitor-2192018/native-000003.json');archive.check(query['stdout']);archive.check(query['stderr'])
    require(query['command'][-3:]==['-ll','-J','2192018'] and query['exit_code']==0 and query['error'] is None and
            query['owned_cleanup']['passed'] is True and query['owned_cleanup']['remaining_running']==[],'Original native query not closed')
    jobs=archive.read(query['stdout']['path'])['data']['successData'];require(len(jobs)==1,'Multiple native rows');job=jobs[0]
    require(job['jobId']=='2192018' and job['state']=='SUCCEEDED' and type(job['exitCode']) is int and job['exitCode']==job['jobExitCode']==0 and
            job['exclusive'] is False and job['jobWallClockLimit']==1800 and job['taskExecNodesCount']==1,'Original native terminal/resources differ')
    group=job['resGroups'][0];require(len(job['resGroups'])==1 and group['replica']==group['ntasksPerNode']==1 and int(group['nnodes'])==1 and
        group['resReq']['mem']==group['resAlloc']['mem']==2048 and group['resAlloc']['cpu']==1 and group['affinityRequest']==['core[count=1]'],'Actual shared-node resource shape differs')
    require(outer['passed'] is True and outer['source_small_proof_closure_passed'] is True and outer['native_job_id']==job['jobId'] and
            outer['host']==job['taskExecNodes']==group['nodeResUsages'][0]['execNode'],'Original outer/host closure failed')
    require(ex['passed'] is True and ex['source_input_library_closure_passed'] is True and ex['native_job_id']==job['jobId'] and
            ex['source']['commit']=='9b8a4ccc7ab3992180fb1d4c01124370167cab74' and ex['source']['tracked_clean'] is True and
            ex['driver']['sha256']=='614d316f4722e72aefb6b7cd9eae1c102cf0f5c79207d03cd2dd6a1d102aa566' and
            ex['build']['sha256']=='d83bb18ed1b27d5176822c6b51d0a1d874b94c13675b0ea62a5b08a747646243','Wrong original postprocessor source/build')
    archive.check(ex['driver']);archive.check(ex['build']);archive.check(ex['raw_result']);archive.check(ex['original_containment']);archive.check(outer['config'])
    config=archive.read(outer['config']['path']);source_index=archive.read(config['source_index']['path']);archive.check(config['source_index'])
    for pin in source_index['files']:archive.check(pin)
    build=archive.read(ex['build']['path'])
    for pin in build['source_files']+build['compiler_headers']:archive.check(pin)
    local_helper=post.fp(post.__file__);helper=[x for x in build['source_files'] if x['path'].endswith('/containment_postprocess.py')]
    require(len(helper)==1 and post.same(local_helper,helper[0]),'Offline stream checker is not the exact reviewed helper')
    require(ex['source_files_before']==build['source_files'] and ex['execution']['passed'] is True and ex['execution']['exit_code']==0 and
            ex['execution']['timeout_seconds']==900 and ex['execution']['cleanup']['passed'] is True and not ex['execution']['cleanup']['remaining_running'],
            'Original source/child/owned cleanup differs')
    require(len(ex['inputs_before'])==len(ex['inputs_after']) and all(post.same(a,b) and a['path']==b['path'] for a,b in zip(ex['inputs_before'],ex['inputs_after'])),
            'Original input-before/after hashes differ')
    for pin in ex['inputs_before'][1:]:archive.check(pin)
    original=archive.read(ex['original_containment']['path'])
    require(original['kind']=='ns_exo_global_containment_execution' and original['passed'] is True and original['source_input_library_closure_passed'] is True and
            original['source']['commit']==post.ORIGINAL_SOURCE and original['driver']['sha256']==post.ORIGINAL_DRIVER and
            post.same(original['inputs_before'][0],original['inputs_after'][0]) and post.same(ex['inputs_before'][0],original['inputs_before'][0]) and
            ex['inputs_before'][0]['sha256']==post.common.FINE_SHA and ex['inputs_before'][0]['bytes']==975748264,'Original fine geometry/input authority differs')
    archive.check(original['raw_result']);archive.check(original['membership']['proof'])
    require(original['membership']['proof']['sha256']==post.MEMBERSHIP_SHA and post.same(original['membership']['proof'],ex['inputs_before'][1]),'Original membership stream differs')
    contained=archive.read(original['raw_result']['path']);raw=archive.read(ex['raw_result']['path'])
    require(raw['kind']=='ns_exo_containment_postprocess_raw' and raw['passed'] is True and raw['fine_nodes']==7183990 and raw['fine_tetrahedra']==37563960 and
            raw['side_face_records_consumed']==3735240 and raw['coordinate_units_declared']=='cm' and raw['all_cell_records_consumed'] is True,'Original coverage differs')
    require(post.same(ex['actual_child_libnetcdf'],build['dependencies']['actual_libnetcdf']),'Actual recorded child netCDF differs from build')
    roles=archive.read(config['roles']['path']);archive.check(config['roles'])
    for pin in roles['authority']+[roles['role_file']]:archive.check(pin)
    expected={(x['id'],x['name'],{'inlet':1,'wall':2,'outlet':4}[x['role']]) for x in roles['roles']}
    require(len(expected)==61 and expected=={(x['id'],x['name'],x['role_bit']) for x in raw['sets']},'Complete original role registry differs')
    require(sum(x['face_records'] for x in raw['sets'])==3735240,'Original SideSet coverage incomplete')
    closure=archive.read(prefix+'/native-bootstrap-closure.json')
    require(closure['passed'] is True and closure['controller_exit_code']==0 and closure['profile']['sha256']==post.common.PROFILE_SHA,'Original profile closure differs')
    admission=archive.read(config['geometry_admission']['path']);archive.check(config['geometry_admission'])
    require(admission['passed'] is True and admission['checks']['geometry_passed'] is True and admission['source_exodus']['sha256']==post.common.FINE_SHA,
            'Original full geometry admission differs')
    member=archive.locate(original['membership']['proof']['path'])
    replay=post.check_output(Products(archive,raw_prefix),member,raw)
    require([x['nodes'] for x in raw['inclusive_groups']['all']['outside']]==[x['outside'] for x in contained['containment']],'Outside node totals no longer equal original membership')
    volume=raw['volume'];require(math.isfinite(volume['total_tetrahedral_cm3']) and abs(volume['total_tetrahedral_cm3']-10.158914367482149)<=1e-10 and
            abs(volume['sum_lumped_weights_cm3']-volume['total_tetrahedral_cm3'])<=1e-10*max(volume['total_tetrahedral_cm3'],1.),'Original total geometry volume/weight conservation differs')
    for stats in raw['inclusive_groups'].values():
        mass=[x['lumped_volume_cm3'] for x in stats['outside']]
        require(mass[0]>=mass[1]>=mass[2]>=0,'Outside lumped-volume sums not monotone')
    for stats in list(raw['inclusive_groups'].values())+[x['statistics'] for x in raw['exclusive_categories']]:
        require(abs(stats['lumped_volume_fraction']-stats['lumped_volume_cm3']/volume['total_tetrahedral_cm3'])<=1e-14,
                'Reported role fraction differs from original mass/total')
        require(all(abs(x['lumped_volume_fraction_of_domain']-x['lumped_volume_cm3']/volume['total_tetrahedral_cm3'])<=1e-14 for x in stats['outside']),
                'Reported outside fraction differs from original mass/total')
    report=dict(schema_version=1,kind='ns_exo_containment_postprocess_offline_terminal_replay',passed=True,job_id='2192018',
        archive_index=post.fp(args.archive_index),archived_paths=len(archive.rows),archived_bytes=archive.value['bytes'],original_native_terminal=query['stdout'],
        original_execution={k:v for k,v in archive.rows[prefix+'/execution/postprocess/execution.json'][1].items() if k!='archive_path'},
        original_raw_result=ex['raw_result'],fine_input_hash_authority=ex['inputs_before'][0],original_membership=original['membership']['proof'],
        independent_node_streams=replay,original_containment=ex['original_containment'],volume=volume,inclusive_groups=raw['inclusive_groups'],exclusive_categories=raw['exclusive_categories'],
        source=ex['source'],driver=ex['driver'],build=ex['build'],compiler_dependencies_checked=len(build['compiler_headers']),
        actual_recorded_libnetcdf=ex['actual_child_libnetcdf'],timing=raw['timing'],max_rss_bytes=raw['max_rss_bytes'],source_file=post.fp(__file__),
        scope='Offline original execution/provenance and all-node count/weight closure; no raw-coordinate/connectivity recomputation',
        labelled_boundary_scope=raw['boundary_definition'],exact_domain_difference_volume_measured=False,deep_interior_distance_measured=False,
        native_projected_point_identity_compared=False,pde_qualified=False,performance_qualified=False,new_native_queries=0,new_submissions=0,large_input_mesh_payload_read=False)
    post.save(args.output,report);print(json.dumps(dict(passed=True,report=post.fp(args.output),paths=len(archive.rows),nodes=7183990)))


if __name__=='__main__':main()
