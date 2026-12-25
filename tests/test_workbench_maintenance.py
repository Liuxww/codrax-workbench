"""Exercise maintenance HTTP routes using real WAL transactions and disposable files."""
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from perfsage.workbench import maintenance,storage
from perfsage.workbench.auth import Auth
from perfsage.workbench.contracts import API_PREFIX,WorkbenchError
from perfsage.workbench.job_progress import progress_directory
from perfsage.workbench.result_archives import ResultArchives
from perfsage.workbench.version_trace_retention import gate
from perfsage.workbench.worker import execution_run

DAY=86400
JOB='job-'+'a'*32


class Maintenance(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name).resolve()
        self.store=storage.Store(self.root/'workspace')
        self.store.root.mkdir()
        with self.store.db(write=True) as db:
            for statement in storage.TABLES:db.execute(statement)
            db.execute('CREATE TABLE result_archives(job_id TEXT PRIMARY KEY,state TEXT,object_key TEXT,manifest TEXT,finished_bytes INTEGER DEFAULT 0,total_bytes INTEGER DEFAULT 0,error_code TEXT,updated REAL)')
            db.execute('CREATE TABLE input_capacity_reservations(part_path TEXT)')
            db.execute('CREATE TABLE input_capacity_paths(path TEXT,disk_bytes INTEGER)')
            db.execute("INSERT INTO users(id,username,password_hash,admin) VALUES('user','user','test',1)")
            db.execute("INSERT INTO users(id,username,password_hash) VALUES('guest','guest','test')")
            db.execute("INSERT INTO projects(id,name,created) VALUES('project','sample',0)")
            db.execute("""INSERT INTO jobs(id,creator,project_id,kind,request_key,request_digest,
                       request,status,engine_run_id,created,updated,attempt)
                       VALUES(?,'user','project','analysis','key','digest','{}','failed','run',0,0,1)""",(JOB,))
            db.execute("INSERT INTO attempts(id,job_id,number,status,started) VALUES('attempt',?,1,'failed',0)",(JOB,))
        self.job=dict(id=JOB,project_id='project',engine_run_id='run')
        self.run=execution_run(self.store,self.job)
        self.log=self.file(self.store.root/'logs'/(JOB+'-1.log'))
        self.metric=self.file(progress_directory(self.store.root,JOB,1)/'codrax-metrics'/('codrax-progress-'+'a'*24+'.json'))
        self.tmp=self.file(self.run/'tmp'/'work')
        self.raw=self.file(self.run/'analysis.json')
        app=FastAPI()
        @app.exception_handler(WorkbenchError)
        async def error(request,exc):
            return JSONResponse({'code':exc.code},status_code=exc.status)
        def user(request,mutation):
            if mutation and request.headers.get('x-csrf-token')!='valid':raise WorkbenchError('csrf',403)
            return dict(id='user' if request.headers.get('role')=='admin' else 'guest',revision=1)
        maintenance.register_maintenance(app,self.store,Auth(self.store),user,None)
        self.client=TestClient(app,headers={'role':'admin','X-CSRF-Token':'valid'})
        self.addCleanup(self.client.close)
        self.url=API_PREFIX+'/maintenance/cleanup'

    def test_prepared_dataset_age_and_status(self):
        now=time.time()
        with self.store.db(write=True) as db:
            db.executemany("""INSERT INTO datasets(id,project_id,creator,status,request,created)
                VALUES(?,'project','user',?,'{}',?)""",[
                ('old','completed',now-31*DAY),('boundary','ready',now-30*DAY),
                ('pending','preparing',0),('registered','registered',0),
                ('failed','failed',0),('cancelled','cancelled',0),('retry','deletion_failed',0),
                ('deleted','deleted',0),('recent','failed',now)])
        url=self.url+'?categories=prepared_datasets'
        with patch('time.time',return_value=now):
            assert self.client.post(url).json()['categories']['prepared_datasets']['candidate_datasets']==6
            result=self.client.post(url+'&dry_run=false').json()
            assert result['categories']['prepared_datasets']['removed_datasets']==6
            assert self.client.post(url).json()['categories']['prepared_datasets']['candidate_datasets']==0
        with self.store.db() as db:
            assert {r[0] for r in db.execute("SELECT id FROM datasets WHERE status!='deleted'")}=={'boundary','recent'}

    def file(self,path,days=31):
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_bytes(b'abc')
        stamp=time.time()-days*DAY
        os.utime(path,(stamp,stamp))
        return path

    def test_cancelled_retention_preview_and_manual_cleanup(self):
        with self.store.db(write=True) as db:
            db.execute("UPDATE jobs SET status='cancelled',updated=?",(time.time()-10*DAY,))
        self.assertEqual(self.client.post(self.url+'?dry_run=false').json()['removed_files'],0)
        with self.store.db(write=True) as db:
            db.execute("UPDATE jobs SET updated=0")
        url=self.url+'?categories=cancelled_jobs'
        preview=self.client.post(url).json()
        self.assertEqual(preview['candidate_bytes'],12,preview)
        self.assertTrue(self.raw.exists())
        result=self.client.post(url+'&dry_run=false').json()
        self.assertEqual(result['removed_bytes'],12,result)
        self.assertEqual(result['categories']['cancelled_jobs']['removed_jobs'],1)
        self.assertFalse(any(p.exists() for p in (self.metric,self.log,self.run)))
        with self.store.db() as db:
            self.assertIsNone(db.execute('SELECT id FROM jobs').fetchone())
        self.assertEqual(self.client.post(url+'&dry_run=false').json()['removed_files'],0)

    def test_cancelled_nightly_uses_current_attempt_finish(self):
        from perfsage.workbench.version_trace_retention import nightly_cleanup
        with self.store.db(write=True) as db:
            db.execute("UPDATE jobs SET status='cancelled'")
            db.execute("UPDATE attempts SET status='cancelled',finished=?",(time.time(),))
        with patch('perfsage.workbench.version_trace_retention.midnight_date',return_value='2026-12-17'):
            nightly_cleanup(self.store,'2026-12-17')
        self.assertTrue(self.raw.exists())
        with self.store.db(write=True) as db:
            db.execute("UPDATE attempts SET finished=?",(time.time()-15*DAY,))
        with patch('perfsage.workbench.version_trace_retention.midnight_date',return_value='2026-12-18'):
            nightly_cleanup(self.store,'2026-12-18')
        self.assertFalse(self.run.exists())

    def test_cancelled_boundary_and_retry(self):
        url=self.url+'?categories=cancelled_jobs&dry_run=false'
        now=int(time.time())
        with self.store.db(write=True) as db:
            db.execute("UPDATE jobs SET status='cancelled',updated=?",(now-14*DAY,))
        with patch('perfsage.workbench.maintenance.time.time',return_value=now):
            self.assertEqual(self.client.post(url).json()['removed_files'],0)
        with patch('perfsage.workbench.job_deletion.shutil.rmtree',side_effect=PermissionError('busy')):
            self.assertEqual(self.client.post(url).json()['errors'],{'cancelled_jobs':1})
        self.assertTrue(self.raw.exists())
        self.assertEqual(self.client.post(url).json()['categories']['cancelled_jobs']['removed_jobs'],1)

    def test_docs_auth_and_default_preview(self):
        spec=self.client.get('/openapi.json').json()['paths'][self.url]['post']
        self.assertIn('X-CSRF-Token',{p['name'] for p in spec['parameters']})
        for headers in ({'role':'guest'},{'X-CSRF-Token':'bad'}):
            self.assertEqual(self.client.post(self.url,headers=headers).status_code,403)
        self.assertEqual(self.client.post(self.url+'?categories=oops').status_code,422)
        for response in (self.client.get(API_PREFIX+'/maintenance/storage'),self.client.post(self.url)):
            self.assertEqual(response.status_code,200,response.text)
            result=response.json()
            self.assertEqual(result['errors'],{})
            self.assertEqual(result['candidate_bytes'],9,result)
            self.assertTrue(result['dry_run'])
            self.assertTrue(self.log.exists() and self.metric.exists() and self.tmp.exists())

    def test_selective_cleanup_idempotent_and_audited(self):
        reply=self.client.post(self.url+'?dry_run=false&categories=worker_logs').json()
        self.assertEqual(reply['removed_bytes'],3,reply)
        self.assertFalse(self.log.exists())
        self.assertTrue(self.metric.exists() and self.tmp.exists())
        result=self.client.post(self.url+'?dry_run=false').json()
        self.assertEqual(result['removed_files'],2,result)
        self.assertTrue(self.raw.exists())
        self.assertEqual(self.client.post(self.url+'?dry_run=false').json()['removed_bytes'],0)
        with self.store.db() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM audit WHERE action='maintenance.cleanup_completed'").fetchone()[0],3)

    def test_active_recovery_and_registered_alias(self):
        for status in ('running','queued','recovery_required'):
            with self.store.db(write=True) as db:db.execute('UPDATE jobs SET status=?',(status,))
            self.assertEqual(self.client.post(self.url+'?dry_run=false').json()['removed_bytes'],0)
        with self.store.db(write=True) as db:
            db.execute("UPDATE jobs SET status='failed'")
            db.execute("INSERT INTO artifacts VALUES('alias',?,'project','log',?,'text/plain','internal','x','published')",
                       (JOB,str(self.log)))
        with gate(self.store,JOB).hold():
            self.assertEqual(self.client.post(self.url+'?dry_run=false').json()['removed_bytes'],0)
        self.file(self.run/'native-continuation-pending.json')
        self.file(self.metric,1)
        self.assertEqual(self.client.post(self.url+'?dry_run=false').json()['removed_bytes'],0)
        self.assertTrue(self.log.exists() and self.metric.exists() and self.tmp.exists())

    def test_archive_after_verified_copy(self):
        destination=self.root/'archive'
        destination.mkdir()
        archives=ResultArchives(self.store,str(destination))
        self.addCleanup(archives.pool.shutdown)
        report=self.file(self.run/'report.html')
        with self.store.db(write=True) as db:
            db.execute("UPDATE jobs SET status='completed'")
            db.execute("INSERT INTO artifacts VALUES('html',?,'project','report.html',?,'text/html','internal',?,'published')",
                       (JOB,str(report),hashlib.sha256(report.read_bytes()).hexdigest()))
            db.execute("INSERT INTO settings VALUES(?,'true')",('cleanup-exempt:jobs:'+JOB,))
        protected=maintenance.run_cleanup(self.store,archives,categories=['archive'],dry_run=False)
        assert protected['categories']['archive']['skipped']['cleanup_exempt']==1 and report.exists()
        with self.store.db(write=True) as db:
            db.execute("DELETE FROM settings WHERE key=?",('cleanup-exempt:jobs:'+JOB,))
        preview=maintenance.run_cleanup(self.store,archives,categories=['archive'])
        self.assertEqual(preview['candidate_files'],1,preview)
        self.assertTrue(report.exists())
        result=maintenance.run_cleanup(self.store,archives,dry_run=False,categories=['archive'])
        self.assertEqual(result['removed_files'],1,result)
        self.assertFalse(report.exists())
        self.assertTrue(self.raw.exists())
        self.assertEqual(len(list(destination.rglob('*.zip'))),1)

    def test_completed_work_preview_then_clean(self):
        report=self.file(self.run/'report.html')
        with self.store.db(write=True) as db:
            db.execute("UPDATE jobs SET status='completed'")
            db.execute("INSERT INTO artifacts VALUES('html',?,'project','report.html',?,'text/html','internal',?,'published')",
                       (JOB,str(report),hashlib.sha256(report.read_bytes()).hexdigest()))
        for preview in (True,False):
            result=maintenance.run_cleanup(self.store,dry_run=preview,categories=['completed_work'])
            self.assertEqual(result['candidate_files'],1,result)
            self.assertEqual(self.tmp.exists(),preview)
            self.assertTrue(report.exists() and self.raw.exists())
            self.assertEqual((self.run/'result-retention.json').exists(),not preview)

    def test_midnight_and_manual_do_not_share_date_stamp(self):
        from perfsage.workbench import version_trace_retention as retention
        with patch.object(retention,'midnight_date',return_value='2026-12-18'):
            self.client.post(self.url+'?dry_run=false&categories=worker_logs')
            retention.nightly_cleanup(self.store,'2026-12-18')
            self.assertFalse(self.metric.exists() or self.tmp.exists())
            self.file(self.log)
            retention.nightly_cleanup(self.store,'2026-12-18')
            self.assertTrue(self.log.exists())
            self.assertEqual(self.client.post(self.url+'?dry_run=false').json()['removed_bytes'],3)

    def test_manual_does_not_overlap_nightly(self):
        from perfsage.vnext.task_publication import PublicationGate
        with PublicationGate(self.store.root/'version-trace-recovery','nightly').hold():
            self.assertEqual(self.client.post(self.url+'?dry_run=false').status_code,409)
        self.assertTrue(self.tmp.exists() and self.log.exists())

    def test_busy_cancelled_dataset_does_not_block_other_categories(self):
        from perfsage.vnext.task_publication import PublicationGate
        with self.store.db(write=True) as db:
            db.execute("INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES('held','project','user','ready','{}',0)")
            db.execute("UPDATE jobs SET status='cancelled',request=?",
                       ('{"dataset_ids":["held"]}',))
        with PublicationGate(self.store.root/'dataset-deletions','held').hold():
            with patch('perfsage.vnext.task_publication.sleep',side_effect=AssertionError('maintenance waited')):
                result=self.client.post(self.url+'?categories=cancelled_jobs,prepared_datasets&dry_run=false').json()
                self.assertEqual(result['categories']['cancelled_jobs']['skipped'],{'busy':1})
                self.assertEqual(result['categories']['prepared_datasets']['skipped'],{'busy':1})
            self.assertEqual(self.client.post(self.url+'?categories=worker_logs').status_code,200)
        self.assertTrue(self.log.exists() and self.tmp.exists())
        self.assertEqual(self.client.post(self.url+'?categories=cancelled_jobs').json()['categories']['cancelled_jobs']['candidate_jobs'],1)

    def test_bulk_preview_only_walks_deletion_targets(self):
        project=self.store.project_dir('project')
        assets=[self.file(project/'uploads'/str(i)) for i in range(12)]
        other=self.file(project/'unrelated'/'keep')
        with self.store.db(write=True) as db:
            db.execute("INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES('bulk','project','user','ready','{}',0)")
            db.executemany("""INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side)
                VALUES(?,'bulk','project',?,?,3,'target')""",[(p.name,p.name,str(p)) for p in assets])
            db.execute("UPDATE jobs SET status='cancelled',dataset_id='bulk'")
        for category,count in [('cancelled_jobs',16),('prepared_datasets',12)]:
            with patch('os.walk',wraps=os.walk) as walk:
                result=self.client.post(self.url+'?categories='+category).json()
            self.assertEqual(result['candidate_files'],count,result)
            self.assertEqual(result['candidate_bytes'],count*3)
            self.assertFalse(any(c.args[0]==project for c in walk.call_args_list))
        self.assertTrue(other.exists() and all(p.exists() for p in assets))

    @unittest.skipIf(os.name=='nt','Linux symlinks')
    def test_reject_link_in_target_and_in_parent(self):
        from perfsage.workbench.deletion_safety import safe_path,safe_target
        project=self.store.project_dir('project')
        (project/'link').symlink_to(self.root)
        with self.assertRaises(WorkbenchError):safe_path(project/'link'/'uploads',self.store.root)
        with self.assertRaises(WorkbenchError):safe_target(project,self.store.root)

    def test_timeout_after_acquiring_gate_is_not_contention(self):
        with patch.object(maintenance,'run_cleanup',side_effect=TimeoutError('slow filesystem')):
            reply=self.client.post(self.url)
            self.assertEqual(reply.status_code,504,reply.text)
            self.assertEqual(reply.json()['code'],'maintenance_timeout')
        self.assertEqual(self.client.post(self.url).status_code,200)

    def test_upload_recovery_respects_persistent_reservations(self):
        root=self.store.project_dir('project')/'uploads'
        stale=self.file(root/'stale.part',2)
        keep=self.file(root/'active.part',2)
        with self.store.db(write=True) as db:
            db.execute('DROP TABLE input_capacity_reservations')
            db.execute('CREATE TABLE input_capacity_reservations(part_path,project_id,destination,owner_pid,owner_identity,persistent,cleanup_path,cleanup_requested,external_owner)')
            db.execute('CREATE TABLE input_capacity_refs(path)')
            for path,persistent in ((stale,0),(keep,1)):
                db.execute("INSERT INTO input_capacity_reservations VALUES(?,'project',NULL,NULL,NULL,?,NULL,0,0)",
                           (str(path),persistent))
        for preview in (True,False):
            result=maintenance.run_cleanup(self.store,dry_run=preview,categories=['uploads'])
            self.assertEqual(result['candidate_files'],1,result)
            self.assertEqual(stale.exists(),preview)
            self.assertTrue(keep.exists())

    @unittest.skipUnless(os.name=='nt','Windows sharing semantics')
    def test_windows_checks_only_candidates_and_preserves_busy_group(self):
        with patch('psutil.process_iter',side_effect=AssertionError('system process scan')):
            report=maintenance.Report(['worker_logs'],True)
            other=self.file(self.root/'another.log')
            with self.log.open('rb'):
                self.assertFalse(report.plan('worker_logs',[other,self.log]))
            self.assertEqual(report.result()['candidate_files'],0)
            self.assertEqual(report.result()['skipped'],1)
            self.assertFalse(report.plan('worker_logs',[other,self.log]))
            self.assertEqual(report.result()['candidate_files'],2)

    def test_busy_file_and_delete_failure_are_not_counted(self):
        with self.log.open('rb'):
            result=maintenance.run_cleanup(self.store,dry_run=False,categories=['worker_logs'])
            self.assertEqual(result['removed_bytes'],0)
            self.assertEqual(result['categories']['worker_logs']['skipped']['open_file'],1)
        with patch.object(Path,'unlink',side_effect=PermissionError('busy')),self.assertLogs(maintenance.LOG,level='ERROR'):
            result=maintenance.run_cleanup(self.store,dry_run=False,categories=['worker_logs'])
        self.assertEqual(result['removed_bytes'],0)
        self.assertEqual(result['errors']['worker_logs'],1)
        self.assertTrue(self.log.exists())

    def test_failed_archive_keeps_local_report(self):
        destination=self.root/'archive'
        destination.mkdir()
        archives=ResultArchives(self.store,str(destination))
        self.addCleanup(archives.pool.shutdown)
        report=self.file(self.run/'report.html')
        with self.store.db(write=True) as db:
            db.execute("UPDATE jobs SET status='completed'")
            db.execute("INSERT INTO artifacts VALUES('html',?,'project','report.html',?,'text/html','internal','mismatch','published')",
                       (JOB,str(report)))
        with self.assertLogs('perfsage.workbench.result_archives',level='ERROR'):
            result=maintenance.run_cleanup(self.store,archives,dry_run=False,categories=['archive'])
        self.assertEqual(result['removed_files'],0)
        self.assertEqual(result['errors']['archive'],1)
        self.assertTrue(report.exists())
        self.assertFalse(list(destination.rglob('*.zip')))

    def test_trace_preview_keeps_files_and_receipts(self):
        from perfsage.workbench import version_trace_files as files
        entry=dict(dataset=dict(id='d',project_id='project'),source=dict(acquisition_identity='s'),
                   request=dict(limits=dict(max_files=10)))
        with self.store.db(write=True) as db:
            db.execute("""UPDATE jobs SET request='{"dataset_ids":["d"]}',status='completed'""")
        files.admit(self.store,dict(self.job,attempt=1),[entry],unit_id='unit')
        path=self.file(files.object_directory(self.store,entry)/('b'*64+'.sys'))
        with self.store.db(write=True) as db:
            db.execute("INSERT INTO settings VALUES('cleanup-exempt:datasets:d','true')")
        protected=maintenance.run_cleanup(self.store,dry_run=False,categories=['traces'])
        assert protected['categories']['traces']['skipped']['cleanup_exempt']==1 and path.exists()
        with self.store.db(write=True) as db:
            db.execute("DELETE FROM settings WHERE key='cleanup-exempt:datasets:d'")
        for preview in (True,False):
            result=maintenance.run_cleanup(self.store,dry_run=preview,categories=['traces'])
            self.assertEqual(result['candidate_files'],1,result)
            self.assertEqual(path.exists(),preview)
            self.assertEqual(bool(list((self.store.root/'version-trace-recovery').glob('*/*.json'))),preview)
