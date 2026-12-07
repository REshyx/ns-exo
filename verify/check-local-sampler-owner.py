#!/usr/bin/env python3
"""Same-host sampler lifecycle controls. No scheduler or MPI is invoked."""
import contextlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
PLATFORM = ROOT / 'experiments/ddconf/platforms'
sys.path.insert(0, str(PLATFORM))
import launch
import local_sampler_owner as owner

LINUX = hasattr(os, 'sched_getaffinity') and Path('/proc/self/stat').exists()
FAKE_MPI = r'''
import os,pathlib,subprocess,sys
platform,output,seconds,code,world=sys.argv[1:]
children=[]
for rank in range(int(world)):
 env=dict(os.environ,PMI_RANK=str(rank),MPI_LOCALRANKID=str(rank),DDCONF_RUN_DIR=output)
 child=subprocess.Popen([sys.executable,str(pathlib.Path(platform)/'rank_wrapper.py'),'/bin/sh','-c','sleep '+seconds+'; exit '+code],env=env)
 children.append(child)
results=[child.wait()for child in children]
raise SystemExit(next((r for r in results if r),0))
'''


class Scope(unittest.TestCase):
    def test_only_same_host_single_node_Dawn_positive_duration(self):
        good = dict(allocated_hosts=['n1'])
        self.assertTrue(owner.eligible('dawn', good, 2., 'n1.example'))
        for platform, hosts, duration, host in [('szcs', ['n1'], 2., 'n1'), ('local', ['n1'], 2., 'n1'),
                ('dawn', ['n1', 'n2'], 2., 'n1'), ('dawn', ['n2'], 2., 'n1'), ('dawn', ['n1'], 0., 'n1')]:
            with self.subTest(platform=platform, hosts=hosts, duration=duration):
                self.assertFalse(owner.eligible(platform, dict(allocated_hosts=hosts), duration, host))

    def test_legacy_zero_duration_reader_unchanged(self):
        from rank_wrapper import atomic_json
        import socket
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root/'rank-placement').mkdir()
            atomic_json(root/'rank-placement/rank-000000.json',dict(schema_version=1,rank=0,host=socket.gethostname()))
            records, runtime = launch.collect_records(root,1,0,{},0)
            self.assertEqual(len(records),1); self.assertEqual(runtime,[])

    def test_valid_samples_with_incomplete_publication_still_rejected(self):
        from rank_wrapper import atomic_json
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory); (root/'rank-placement').mkdir()
            atomic_json(root/'rank-placement/rank-000000.json',dict(schema_version=1,rank=0,host='n1'))
            atomic_json(root/'runtime-affinity-n1-1.json',dict(schema_version=1,host='n1',publication_completed=False,
                ranks=[dict(rank=0,host='n1',samples=[dict(cpus=[0],topology=[dict(cpu=0,socket=0,core=0)])])]))
            with self.assertRaisesRegex(ValueError,'coverage/completion missing'):
                launch.collect_records(root,1,2,{},0)


@unittest.skipUnless(LINUX,'Linux process lifecycle controls')
class Lifecycle(unittest.TestCase):
    def invoke(self, directory, seconds, code='0', world=1, sampling=2.):
        command=[sys.executable,'-B','-c',FAKE_MPI,str(PLATFORM),str(directory),str(seconds),str(code),str(world)]
        environment={owner.ENVIRONMENT:owner.MODE,'DDCONF_RUN_DIR':str(directory),
                     'DDCONF_SCHEDULER_JOB_ID':'fixture-only','PYTHONDONTWRITEBYTECODE':'1'}
        evidence={}
        with patch.dict(os.environ,environment):
            rc, proof=owner.run(command,directory,__import__('socket').gethostname(),world,sampling,evidence)
        return rc,proof,evidence

    def assert_closed(self,directory,proof,world=1):
        self.assertTrue(proof['passed'],proof.get('error'))
        self.assertTrue(proof['MPI_local_cleanup']['passed'])
        self.assertTrue(all(r['returncode']==0 and r['cleanup']['passed']for r in proof['samplers']))
        records,runtime=launch.collect_records(directory,world,2.,{},0)
        self.assertEqual({r['rank']for r in runtime},set(range(world)))
        for path in directory.glob('runtime-affinity-*.json'):
            value=json.loads(path.read_bytes());self.assertTrue(value['publication_completed'])
            self.assertEqual(value['producer']['mode'],owner.MODE)
            self.assertEqual(value['producer']['ppid'],os.getpid())
        for record in records:
            self.assertEqual(record['runtime_monitor']['owner'],owner.MODE)
            # The wrapper and binary use one PID; no solver proxy was added.
            entries=[r for r in runtime if r['rank']==record['rank']]
            self.assertTrue(entries)
            self.assertTrue(all(r['pid']==record['pid']and r['process_start_ticks']==record['process_start_ticks']
                                and r['executable']==record['executable']for r in entries))

    def test_short_process_closes_default_2s_early_without_fixed_sleep(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);rc,proof,evidence=self.invoke(root,.45)
            self.assertEqual(rc,0);self.assert_closed(root,proof)
            self.assertLess(proof['closure_seconds_after_MPI'],1.)
            self.assertLess(evidence['finished_ns'],proof['ended_ns'])
            final=[json.loads(p.read_bytes())for p in root.glob('runtime-affinity-*.json')]
            self.assertTrue(all(r['completion_reason']=='observed_executable_lifetimes_ended'for r in final))
            for envelope in final:
                for r in envelope['ranks']:
                    self.assertGreaterEqual(r['identity_end_observation']['first_not_same_identity_ns'],r['samples'][-1]['time_ns'])

    def test_normal_process_preserves_window_and_finishes_after_sampler(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);rc,proof,evidence=self.invoke(root,2.5)
            self.assertEqual(rc,0);self.assert_closed(root,proof)
            self.assertTrue(all(r['reaped_ns']>=r['started_ns']for r in proof['samplers']))
            final=[json.loads(p.read_bytes())for p in root.glob('runtime-affinity-*.json')]
            self.assertTrue(all(r['finished_ns']<evidence['finished_ns']for r in final))

    def test_nonzero_executable_status_is_not_hidden_by_valid_samples(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);rc,proof,evidence=self.invoke(root,.45,'7')
            self.assertEqual(rc,7);self.assertEqual(evidence['launcher_exit'],7)
            self.assert_closed(root,proof)

    def test_four_rank_short_processes_complete_all_observed_windows(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);rc,proof,evidence=self.invoke(root,.6,world=4)
            self.assertEqual(rc,0);self.assert_closed(root,proof,4)

    def test_fast_unobserved_exit_is_not_invented_as_success(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            with patch.dict(os.environ,{owner.ENVIRONMENT:owner.MODE}):
                rc,proof,evidence=(*owner.run(['/bin/true'],root,__import__('socket').gethostname(),1,2.,{}),{})
            self.assertEqual(rc,0);self.assertFalse(proof['passed'])

    def test_wrong_start_ticks_cannot_produce_samples(self):
        from rank_wrapper import atomic_json,process_context
        import socket
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);(root/'rank-placement').mkdir();host=socket.gethostname()
            # This live Python is the claimed executable but has a deliberately
            # wrong lifetime identity; sampler must finish with zero samples.
            atomic_json(root/'rank-placement/rank-000000.json',dict(rank=0,host=host,pid=os.getpid(),
                process_start_ticks=1,executable=str(Path(sys.executable).resolve()),process_context=process_context()))
            subprocess.run([sys.executable,'-B',str(PLATFORM/'runtime_affinity.py'),str(root),host,'.1','1'],check=True,timeout=5)
            value=json.loads((root/('runtime-affinity-'+host+'-1.json')).read_bytes())
            self.assertTrue(value['publication_completed']);self.assertEqual(value['ranks'],[])

    def test_sampler_failure_retains_stderr_and_is_not_a_success(self):
        original=subprocess.Popen
        def fail_sampler(argv,*args,**kwargs):
            if len(argv)>1 and Path(argv[1]).name=='runtime_affinity.py':
                argv=[sys.executable,'-c','import sys;sys.stderr.write("sampler failure fixture\\n");raise SystemExit(9)']
            return original(argv,*args,**kwargs)
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            with patch.object(owner.subprocess,'Popen',side_effect=fail_sampler):
                rc,proof,evidence=self.invoke(root,.45)
            self.assertEqual(rc,0);self.assertFalse(proof['passed'])
            self.assertIn('sampler failed',proof['error'])
            self.assertTrue(all(r['returncode']==9 and 'sampler failure fixture' in Path(r['stderr']).read_text()
                                and r['cleanup']['passed']for r in proof['samplers']))

    def test_bad_discovery_record_cleans_the_owned_launcher(self):
        code='import pathlib,time,sys;p=pathlib.Path(sys.argv[1])/"rank-placement";p.mkdir();(p/"rank-000000.json").write_text("{\\"wrong\\":1}");time.sleep(5)'
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            with patch.dict(os.environ,{owner.ENVIRONMENT:owner.MODE}):
                rc,proof=owner.run([sys.executable,'-c',code,str(root)],root,__import__('socket').gethostname(),1,2.,{})
            self.assertNotEqual(rc,0);self.assertFalse(proof['passed'])
            self.assertTrue(proof['MPI_local_cleanup']['passed'])
            self.assertIn('identity/window differs',proof['error'])

    def test_forwarded_SIGTERM_does_not_leave_owned_children(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);script=root/'driver.py';result=root/'out.json'
            script.write_text('import sys,os,json,pathlib\nsys.path.insert(0,'+repr(str(PLATFORM))+')\nimport local_sampler_owner as m\n'
                'os.environ[m.ENVIRONMENT]=m.MODE\nos.environ["DDCONF_SCHEDULER_JOB_ID"]="fixture-only"\n'
                'rc,p=m.run('+repr([sys.executable,'-B','-c',FAKE_MPI,str(PLATFORM),str(root),'10','0','1'])+','
                'pathlib.Path('+repr(str(root))+'),__import__("socket").gethostname(),1,2.,{})\n'
                'pathlib.Path('+repr(str(result))+').write_text(json.dumps({"rc":rc,"proof":p}))\n')
            child=subprocess.Popen([sys.executable,'-B',str(script)],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
            observer=owner.owned_class()(child.pid)
            deadline=time.monotonic()+5
            try:
                while not list((root/'rank-placement').glob('rank-*.json')) and child.poll()is None and time.monotonic()<deadline:
                    observer.snapshot();time.sleep(.02)
                observer.snapshot()
                self.assertIsNone(child.poll());child.send_signal(signal.SIGTERM)
                stdout,stderr=child.communicate(timeout=8)
            finally:
                stopped=observer.stop(child)
            self.assertTrue(stopped['passed'])
            self.assertEqual(child.returncode,0,stderr.decode())
            value=json.loads(result.read_bytes());self.assertNotEqual(value['rc'],0)
            self.assertFalse(value['proof']['passed']);self.assertEqual(value['proof']['signals_forwarded'],[signal.SIGTERM])
            self.assertTrue(value['proof']['MPI_local_cleanup']['passed'])
            self.assertTrue(all(r['cleanup']['passed']for r in value['proof']['samplers']))


if __name__=='__main__':
    unittest.main(verbosity=2)
