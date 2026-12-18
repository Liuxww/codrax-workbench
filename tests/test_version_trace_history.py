"""Midnight housekeeping against a real WAL catalog and private downloads."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from perfsage.workbench import version_trace_history as history
from perfsage.workbench import version_trace_retention as retention
from perfsage.workbench import version_trace_files as files


class History(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        with self.db() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE datasets(id,project_id,status,request);
                CREATE TABLE jobs(id,kind,dataset_id,request,status,updated,explicit_resume,
                                  pid,start_identity,engine_run_id,created,projection);
                CREATE TABLE assets(storage_path);
                CREATE TABLE artifacts(path,media_type,state);
                CREATE TABLE input_capacity_reservations(part_path);
                CREATE TABLE attempts(job_id,number);
                INSERT INTO datasets VALUES('d','p','ready','{"version_groups":[{}]}');
                INSERT INTO jobs VALUES('j','analysis',NULL,'{"dataset_ids":["d"]}',
                                        'completed',0,0,NULL,NULL,NULL,1,'{}');
            """)
        self.directory = files.cache_directory(self,'p','d')
        self.unit = self.directory / files.unit_name('j','old')
        self.object = self.unit / ('a'*24)
        self.object.mkdir(parents=True)
        self.raw = self.file('b'*64+'.sys',8)

    @contextmanager
    def db(self,write=False,**kwargs):
        db = sqlite3.connect(self.root/'catalog.db')
        db.row_factory = sqlite3.Row
        try:
            with db:
                if write:
                    db.execute('BEGIN IMMEDIATE')
                yield db
        finally:
            db.close()

    def runtime_storage(self):
        return dict(traces=str(self.root/'traces'))

    def file(self,name,days):
        path = self.object / name
        path.write_bytes(b'trace')
        past = time.time() - days*86400
        os.utime(path,(past,past))
        return path

    def test_latest_write_and_partial_expiry(self):
        recent = self.file('c'*64+'.trace',3)
        partial = self.file('tmp_abc.part',2)
        history.sweep_history(self)
        self.assertTrue(self.raw.exists() and recent.exists())
        self.assertFalse(partial.exists())
        recent.unlink()
        history.sweep_history(self)
        self.assertFalse(self.unit.exists())

    def test_part_only_and_fresh_files(self):
        self.raw.unlink()
        part = self.file('tmp_1.part',.8)
        history.sweep_history(self)
        self.assertTrue(part.exists())
        self.file(part.name,1.1)
        history.sweep_history(self)
        self.assertFalse(self.unit.exists())

    def test_active_and_waiting_recovery_protect_whole_dataset(self):
        for status in ('queued','running','recovery_required','stopping','accepted','unknown'):
            with self.db(True) as db:
                db.execute('UPDATE jobs SET status=?',(status,))
            history.sweep_history(self)
            self.assertTrue(self.raw.exists(),status)
        with self.db(True) as db:
            db.execute("UPDATE jobs SET status='failed',explicit_resume=1")
        history.sweep_history(self)
        self.assertTrue(self.raw.exists())
        with self.db(True) as db:
            db.execute("UPDATE jobs SET explicit_resume=0,updated=?",(time.time(),))
        history.sweep_history(self)
        self.assertTrue(self.raw.exists())

    def test_catalog_changed_between_scan_and_delete(self):
        inspect = history._inspect
        def resume(*args):
            plan = inspect(*args)
            with self.db(True) as db:
                db.execute("UPDATE jobs SET status='queued',explicit_resume=1")
            return plan
        with patch.object(history,'_inspect',side_effect=resume) as hook:
            history.sweep_history(self)
            hook.assert_called_once()
        self.assertTrue(self.raw.exists())

    def test_lock_open_reader_and_registered_alias(self):
        with retention.gate(self,'j').hold():
            history.sweep_history(self)
        self.assertTrue(self.raw.exists())
        with self.raw.open('rb'):
            history.sweep_history(self)
        self.assertTrue(self.raw.exists())
        with self.db(True) as db:
            db.execute('INSERT INTO assets VALUES(?)',(str(self.raw),))
        history.sweep_history(self)
        self.assertTrue(self.raw.exists())

    def test_tracked_units_and_unrecognized_contents_stay(self):
        retention.remember(self,dict(id='j',attempt=1),'d','old',self.unit)
        history.sweep_history(self)
        self.assertTrue(self.raw.exists())
        retention.forget(self,'j','d',self.unit.name)
        self.file('notes.txt',15)
        history.sweep_history(self)
        self.assertTrue(self.raw.exists())

    def test_single_midnight_run_survives_restart(self):
        for clock,expected in [('23:59',None),('00:00','2026-12-18'),('00:01',None)]:
            now = time.strptime('2026-12-18 '+clock,'%Y-%m-%d %H:%M')
            with patch.object(retention.time,'localtime',return_value=now):
                self.assertEqual(retention.midnight_date(),expected)
        with patch.object(retention,'midnight_date',return_value='2026-12-18'):
            retention.nightly_cleanup(self,'2026-12-18')
            self.assertFalse(self.unit.exists())
            self.object.mkdir(parents=True)
            self.file(self.raw.name,10)
            retention.nightly_cleanup(self,'2026-12-18')
            self.assertTrue(self.raw.exists())
        with patch.object(retention,'midnight_date',return_value='2026-12-19'):
            retention.nightly_cleanup(self,'2026-12-19')
            self.assertFalse(self.unit.exists())

    def test_recent_mutation_prevents_cleanup(self):
        inspect = history._inspect
        def modify(*args):
            plan = inspect(*args)
            self.raw.write_bytes(b'new')
            return plan
        with patch.object(history,'_inspect',side_effect=modify):
            history.sweep_history(self)
        self.assertEqual(self.raw.read_bytes(),b'new')

    def test_active_lease_and_live_worker(self):
        with self.db(True) as db:
            db.execute("UPDATE jobs SET pid=123,start_identity='live'")
        with patch.object(history,'process_alive',return_value=True) as alive:
            history.sweep_history(self)
            alive.assert_called_once()
        self.assertTrue(self.raw.exists())
        with self.db(True) as db:
            db.execute("UPDATE jobs SET pid=NULL,engine_run_id='live'")
        with patch.object(history,'require_engine_stopped',side_effect=TimeoutError) as check:
            history.sweep_history(self)
            check.assert_called_once()
        self.assertTrue(self.raw.exists())

    def test_hard_link_protects_entire_unit(self):
        os.link(self.raw,self.root/'other')
        history.sweep_history(self)
        self.assertTrue(self.raw.exists())

    def test_dispatcher_midnight_independent_of_idle_interval(self):
        from perfsage.workbench.result_cleanup import ResultCleanup
        cleanup = ResultCleanup(self)
        cleanup.next_check = float('inf')
        self.addCleanup(cleanup.close)
        with patch.object(retention,'nightly_cleanup') as run:
            with patch.object(retention,'midnight_date',return_value=None):
                cleanup.tick()
                run.assert_not_called()
            with patch.object(retention,'midnight_date',return_value='2026-12-18'):
                cleanup.tick()
                cleanup.trace_thread.join(2)
                cleanup.tick()
                run.assert_called_once()

    def test_other_job_waiting_on_same_dataset(self):
        with self.db(True) as db:
            db.execute("""INSERT INTO jobs VALUES('other','analysis',NULL,'{"dataset_ids":["d"]}',
                          'recovery_required',0,0,NULL,NULL,NULL,2,'{}')""")
        history.sweep_history(self)
        self.assertTrue(self.raw.exists())

    def test_no_related_job_keeps_unverified_files(self):
        with self.db(True) as db:
            db.execute('DELETE FROM jobs')
        with self.assertLogs(history.LOG,level='INFO') as logs:
            history.sweep_history(self)
        self.assertIn('untracked_units=1',logs.output[0])
        self.assertTrue(self.raw.exists())
