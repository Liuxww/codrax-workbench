"""Report reads remain auditable during contention and reuse the publication path."""
import asyncio
from contextlib import closing
import sqlite3

import pytest

from perfsage.workbench import artifacts
from perfsage.workbench.report_audit import ReportAudit
from perfsage.workbench.storage import Store
from test_workbench_app import service
from test_workbench_artifacts import registered


def test_busy_audit_is_durable_and_replayed_once_after_interrupted_ack(tmp_path):
    store=Store(tmp_path).initialize()
    writer=ReportAudit(store)
    writer.record('u','direct','p')
    assert not writer.path.exists()
    with store.db(write=True):
        writer.record(None,'first','p')
        writer.record('u','second','p')
    writer.close()
    with closing(sqlite3.connect(str(writer.path))) as queue:
        queue.execute("""CREATE TRIGGER interrupt BEFORE DELETE ON pending
                         BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
        with pytest.raises(sqlite3.IntegrityError,match='interrupted'):
            ReportAudit(store).flush()
        queue.execute('DROP TRIGGER interrupt')
        with store.db(write=True):
            writer.record('u','third','p')
        writer.close()
        with queue:
            queue.executemany("INSERT INTO pending(actor,artifact,project,created) VALUES('u',?,'p',1)",
                              [(str(i),) for i in range(257)])
        ReportAudit(store).flush()
        assert queue.execute('SELECT count(*) FROM pending').fetchone()[0]==0
    with store.db() as db:
        rows=db.execute("SELECT actor,object_id,project_id FROM audit WHERE action='artifact.online' ORDER BY id").fetchall()
    assert [tuple(r) for r in rows[:4]]==[('u','direct','p'),(None,'first','p'),('u','second','p'),('u','third','p')]
    assert [r['object_id'] for r in rows[4:]]==[str(i) for i in range(257)]


def test_warmup_reuses_published_inputs_and_survives_restart(service,monkeypatch):
    store,result=registered(service)
    assert artifacts.publish_job(store,'job',result,attempt=1)
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='completed' WHERE id='job'")
        report=db.execute("SELECT id FROM artifacts WHERE name='report.html'").fetchone()[0]
    renders=[]
    def render(*args,**kwargs):
        renders.append(1)
        yield '<p>projected</p>'
    monkeypatch.setattr(artifacts,'_report_chunks',render)
    asyncio.run(artifacts.warm_recent_reports(store))
    assert len(renders)==1
    asyncio.run(artifacts.warm_recent_reports(Store(store.root)))
    with store.db() as db:
        assert not db.execute("SELECT 1 FROM audit WHERE action='artifact.online'").fetchone()
    route='/api/workbench/v1/artifacts/'+report
    client=service[1]
    client.cookies.clear()
    with store.db(write=True):
        assert client.get(route+'/online?viewer=compact').text=='<p>projected</p>'
    assert len(renders)==1
    ReportAudit(store).flush()
    with store.db() as db:
        assert db.execute("SELECT count(*) FROM audit WHERE action='artifact.online' AND object_id=?",(report,)).fetchone()[0]==1
    assert client.get(route+'/download').content==b'<script>untrusted()</script>'
