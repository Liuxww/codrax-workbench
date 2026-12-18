"""Private version download cleanup with real directories, locks and SQLite."""
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import time
import unittest
from unittest.mock import patch

from perfsage.workbench import version_trace_files as files
from perfsage.workbench import version_trace_retention as retention


class VersionTraceRecovery(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.db = sqlite3.connect(':memory:')
        self.db.row_factory = sqlite3.Row
        self.addCleanup(self.db.close)
        self.db.execute('CREATE TABLE jobs(id,status,attempt,updated,project_id,request,cancel_requested,'
                        'explicit_resume,pid,start_identity,engine_run_id)')
        self.db.execute('INSERT INTO jobs VALUES(?,?,?,?,?,?,0,0,NULL,NULL,NULL)',
                        ('job','running',1,time.time(),'project',json.dumps(dict(dataset_ids=['target','base']))))
        self.store = SimpleNamespace(root=self.root,db=lambda:self.db,
                                     runtime_storage=lambda:dict(traces=str(self.root/'disk')))
        self.job = dict(id='job',attempt=1,project_id='project')
        env = patch.dict(os.environ,CODRAX_TRACE_RECOVERY_HOURS='72',CODRAX_TRACE_MIN_FREE_BYTES='0')
        env.start()
        self.addCleanup(env.stop)

    def admit(self, unit='first', dataset='target', job=None):
        entry = dict(dataset=dict(id=dataset,project_id='project'),source=dict(acquisition_identity='src'),
                     request=dict(limits=dict(max_files=10)))
        files.admit(self.store,job or self.job,[entry],unit_id=unit)
        obj = files.object_directory(self.store,entry)
        obj.mkdir(exist_ok=True)
        (obj/'raw.sys').write_bytes(b'test')
        return entry, obj.parent

    def test_completed_replay_and_unused_prefetch(self):
        _, first = self.admit()
        _, second = self.admit('prefetch','base')
        (second/'unfinished.part').touch()
        _, other = self.admit(job=dict(self.job,id='other'))
        shared = first.parent/'legacy.trace'
        shared.touch()
        self.db.execute("UPDATE jobs SET status='completed',attempt=2")
        retention.reconcile(self.store,job=self.job)
        self.assertTrue(first.exists())
        retention.reconcile(self.store,job=dict(self.job,attempt=2))
        self.assertFalse(first.exists() or second.exists())
        self.assertTrue(other.exists() and shared.exists())
        retention.reconcile(self.store)

    def test_preserve_recovery_and_active_owner(self):
        _, path = self.admit()
        for status in ('running','queued','recovery_required','failed','partial','cancelled'):
            self.db.execute('UPDATE jobs SET status=?',(status,))
            retention.reconcile(self.store)
            self.assertTrue(path.exists())
        self.db.execute('UPDATE jobs SET updated=0')
        with retention.gate(self.store,'job').hold():
            retention.reconcile(self.store)
            self.assertTrue(path.exists())
        retention.reconcile(self.store)
        self.assertFalse(path.exists())

    def test_default_releases_terminal_downloads_without_grace_period(self):
        os.environ.pop('CODRAX_TRACE_RECOVERY_HOURS')
        for status in ('failed','partial','cancelled'):
            _, path = self.admit(status)
            self.db.execute("UPDATE jobs SET status='running'")
            retention.reconcile(self.store,job=self.job)
            self.assertTrue(path.exists())
            self.db.execute('UPDATE jobs SET status=?',(status,))
            retention.reconcile(self.store,job=self.job)
            self.assertFalse(path.exists())

    def test_normal_release_and_retry(self):
        entry, path = self.admit()
        with patch.object(Path,'unlink',side_effect=PermissionError('busy')):
            with self.assertRaises(PermissionError):
                files.release(self.store,self.job,[entry])
        self.assertTrue(path.exists())
        files.release(self.store,self.job,[entry])
        self.assertFalse(path.exists())
        self.assertFalse(list(self.root.rglob('*.json')))

    def test_reject_link_and_changed_root(self):
        _, path = self.admit()
        self.db.execute("UPDATE jobs SET status='completed'")
        original = self.store.runtime_storage
        self.store.runtime_storage = lambda:{}
        with self.assertLogs(retention.LOG,level='ERROR'):
            retention.reconcile(self.store)
        self.store.runtime_storage = original
        target = self.root/'private'
        target.touch()
        try:
            (path/'alias').symlink_to(target)
        except OSError:
            self.skipTest('symlinks unavailable')
        with self.assertLogs(retention.LOG,level='ERROR'):
            retention.reconcile(self.store)
        self.assertTrue(target.exists() and path.exists())

    def test_watermark_before_open_and_unknown_stream(self):
        os.environ['CODRAX_TRACE_MIN_FREE_BYTES']='100'
        with patch.object(files.shutil,'disk_usage',return_value=SimpleNamespace(free=105)):
            with self.assertRaises(files.WorkbenchError):
                files.TraceFileSink(self.root,dict(size=6),{})
            sink = files.TraceFileSink(self.root,dict(size=0),{})
            try:
                with self.assertRaises(files.WorkbenchError):
                    sink.write(b'123456')
            finally:
                sink.abort()
        self.assertFalse(list(self.root.glob('*.part')))

    def test_pre_upgrade_batch_restores_only_exact_identity(self):
        from perfsage.vnext.contracts import stable_id
        sources = [dict(acquisition_ref='a',source_id='source')]
        objects = {'a':dict(dataset=dict(id='target'))}
        unit = stable_id('version-unit-inputs',['source'])
        _, path = self.admit(unit)
        retention.forget(self.store,'job','target',path.name)
        self.db.execute("UPDATE jobs SET status='completed'")
        for key in ('wrong','source'):
            sources[0]['source_id'] = key
            retention.remember_existing(self.store,self.job,objects,sources,self.store.runtime_storage())
            retention.reconcile(self.store)
            self.assertEqual(path.exists(),key=='wrong')

    def test_concurrent_admission_and_idle_retry(self):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as pool:
            units = list(pool.map(self.admit,map(str,range(32))))
        self.db.execute("UPDATE jobs SET status='completed'")
        retention.reconcile(self.store,stopped=lambda:True)
        self.assertTrue(all(path.exists() for _,path in units))
        with patch.object(Path,'unlink',side_effect=PermissionError('busy')):
            with self.assertLogs(retention.LOG,level='ERROR'):
                retention.reconcile(self.store)
        retention.reconcile(self.store)
        self.assertFalse(any(path.exists() for _,path in units))

    def test_disable_expiry_and_protect_recovery_required(self):
        _, path = self.admit()
        self.db.execute("UPDATE jobs SET status='failed',updated=0")
        os.environ['CODRAX_TRACE_RECOVERY_HOURS']='-1'
        retention.reconcile(self.store)
        self.assertTrue(path.exists())
        os.environ['CODRAX_TRACE_RECOVERY_HOURS']='0'
        self.db.execute("UPDATE jobs SET status='recovery_required'")
        retention.reconcile(self.store)
        self.assertTrue(path.exists())
        self.db.execute("UPDATE jobs SET status='failed'")
        retention.reconcile(self.store)
        self.assertFalse(path.exists())

    def lifecycle(self):
        from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
        with patch.object(VersionSourceLifecycle,'_plan'):
            owner = VersionSourceLifecycle(self.store,dict(self.job,projection='{}'),dict(configuration={}),
                                           lambda:False,lambda *a,**kw:None)
        self.addCleanup(owner.close)
        owner.trace_storage = self.store.runtime_storage()
        source = dict(source_id='source',acquisition_ref='a',side='target',acquisition_identity='abc')
        owner.objects['a'] = dict(dataset=dict(id='target',project_id='project'),source=source,
                                  request=dict(limits=dict(max_files=2)),group={},item=dict(name='x.sys',size=3))
        return owner,source

    def test_worker_replay_bypasses_acquire_and_cleans_on_close(self):
        from perfsage.vnext.contracts import stable_id
        owner,source = self.lifecycle()
        unit = stable_id('version-unit-inputs',['source'])
        _, path = self.admit(unit)
        retention.forget(self.store,'job','target',path.name)
        with owner.prefetch([dict(batch=dict(sources=[source]))],1,lambda:None,lambda job:False):
            self.assertTrue(path.exists())
        self.db.execute("UPDATE jobs SET status='completed'")
        owner.close()
        self.assertFalse(path.exists())

    def test_worker_transfers_and_releases_before_completion(self):
        from perfsage.vnext.source_preparation import release_sources
        owner,source = self.lifecycle()
        def transfer(provider,group,item,sink,cancelled):
            sink.write(b'abc')
        with patch.object(owner,'validate',return_value=None), patch.object(owner,'_scan',
                side_effect=lambda path,*args,**kwargs:dict(path=path,size_bytes=3)), patch(
                'perfsage.workbench.version_transfer.transfer_into',side_effect=transfer):
            sources = owner.acquire([source],lambda:None)
        raw = Path(sources[0]['path'])
        self.assertTrue(raw.exists())
        release_sources(self.root,dict(unit_id='analysis',sources=sources,manifest={},
                                       committed=True,release_safe=True),owner)
        self.assertFalse(raw.exists())
        self.assertEqual((owner.download_bytes,owner.released_bytes),(3,3))

    def test_bad_receipt_does_not_block_other_units(self):
        _, bad = self.admit('broken')
        _, good = self.admit('valid')
        retention._receipt(self.store,'job','target',bad.name).write_text('{')
        self.db.execute("UPDATE jobs SET status='completed'")
        with self.assertLogs(retention.LOG,level='WARNING'):
            retention.reconcile(self.store)
        self.assertTrue(bad.exists())
        self.assertFalse(good.exists())
