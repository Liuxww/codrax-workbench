"""Progressive publication preserves the independent seal without a redundant read."""
import errno
import hashlib
import json
import os
from pathlib import Path
import sqlite3

import pytest

from perfsage.vnext.result_store import ResultReader, ResultReadBudgetExceeded, write_result
from perfsage.vnext.result_writer import write_frame_preview
from perfsage.workbench import artifacts, report_index, trace_links
from perfsage.workbench.contracts import WorkbenchError
from test_workbench_app import service
from test_workbench_artifacts import registered


def finding():
    event=dict(name='帧尾',thread_id=7,start_ns=10,end_ns=20)
    card=dict(target=dict(vsync_id=703,events=[event]),
              trace_evidence=dict(target=dict(events=[dict(event,chart='x'*262144)])))
    return dict(observation_id='o',source_id='s',thread_id=7,side='target',metric_kind='jank',
                start_ns=1,end_ns=30,result=dict(status='ready',events=[event]),frame_card=card,
                native_frame_explanations=[dict(root_cause='等待绘制',trace_markers=[event])])


@pytest.mark.parametrize('layout',['legacy','indexed','preview'])
def test_projection_skips_only_chart_evidence_before_pool_read(tmp_path,layout):
    path=tmp_path/'analysis.json'
    row=finding()
    data=dict(findings=[row,row])
    if layout=='legacy':path.write_text(json.dumps(data),encoding='utf8')
    elif layout=='preview':write_frame_preview(path,data)
    else:write_result(path,data)
    expected=finding()
    del expected['frame_card']['trace_evidence']
    del expected['result']['events']
    reader=ResultReader(path,max_indexed_bytes=16384)
    assert list(reader.iter_findings(result_fields=['status'],include_frame_trace=False))==[expected,expected]
    assert list(ResultReader(path).iter_findings())==[row,row]
    if layout!='legacy':
        with pytest.raises(ResultReadBudgetExceeded):
            list(ResultReader(path,max_indexed_bytes=16384).iter_findings())


def test_offline_index_excludes_chart_but_keeps_replay_and_cause_bindings(tmp_path,monkeypatch):
    paths={name:tmp_path/name for name in ('analysis.json','report.html')}
    write_result(paths['analysis.json'],dict(findings=[finding()]))
    paths['report.html'].write_text('<html>saved</html>',encoding='utf8')
    original=ResultReader._hydrate
    def checked(self,result,locations):
        assert all(path[1:3]!=['frame_card','trace_evidence'] for path in locations)
        return original(self,result,locations)
    monkeypatch.setattr(ResultReader,'_hydrate',checked)
    target=tmp_path/'index.sqlite'
    report_index.build(paths,{name:artifacts._digest(p) for name,p in paths.items()},destination=target)
    from contextlib import closing
    with closing(sqlite3.connect(target)) as db:
        assert db.execute("SELECT thread_id,vsync_id FROM entries WHERE observation_id='o'").fetchone()==(7,703)
        assert db.execute("SELECT title FROM causes WHERE title='等待绘制'").fetchone()
        assert db.execute('SELECT count(*) FROM cause_bindings').fetchone()[0]>=1


@pytest.mark.parametrize('project',[False,True])
def test_revision_hashes_while_copying_and_projecting(service,monkeypatch,project):
    store,result=registered(service)
    copies=[];reads=[]
    copy,digest=artifacts._copy_digest,artifacts._digest
    def record_copy(source,destination):
        copies.append(destination.name)
        return copy(source,destination)
    def record_digest(path):
        reads.append(path.name)
        return digest(path)
    monkeypatch.setattr(artifacts,'_copy_digest',record_copy)
    monkeypatch.setattr(artifacts,'_digest',record_digest)
    if project:
        monkeypatch.setattr(trace_links,'report_projection',lambda *a:(True,lambda data:data))
        monkeypatch.setattr(artifacts,'_report_chunks',lambda *a:iter(['<html>','新版\n</html>']))
    assert artifacts.publish_job(store,'job',result,attempt=1,progressive=True)
    assert copies==(['analysis.json'] if project else ['report.html','analysis.json'])
    assert reads.count('analysis.json')==1  # Independent end-of-index verification.
    assert 'report.html' not in reads and not any(n.startswith('publication-html-') for n in reads)
    with store.db() as db:
        files=db.execute("SELECT name,path,sha256 FROM artifacts WHERE job_id='job'").fetchall()
    assert len(files)==3
    for name,path,sha in files:
        payload=Path(path).read_bytes()
        assert hashlib.sha256(payload).hexdigest()==sha
        if name=='report.html' and project:assert payload=='<html>新版\n</html>'.encode()


@pytest.mark.parametrize('damaged',['analysis.json','report.html'])
def test_independent_index_verification_rejects_changed_copy(service,monkeypatch,damaged):
    store,result=registered(service)
    assert artifacts.publish_job(store,'job',result,attempt=1,progressive=True)
    def published():
        with store.db() as db:
            return dict(db.execute("SELECT name,path FROM artifacts WHERE job_id='job'").fetchall())
    prior=published()
    copy=artifacts._copy_digest
    def change_copy(source,destination):
        digest=copy(source,destination)
        if destination.name==damaged:
            destination.write_bytes(destination.read_bytes().replace(b'untrusted',b'forbidden').replace(b'img',b'svg'))
        return digest
    monkeypatch.setattr(artifacts,'_copy_digest',change_copy)
    with pytest.raises(WorkbenchError) as raised:
        artifacts.publish_job(store,'job',result,attempt=1,progressive=True)
    assert raised.value.code=='artifact_changed'
    assert published()==prior


@pytest.mark.parametrize('outcome,projection',[
    ('completed',None),('partial','same'),('completed','different'),
])
def test_terminal_snapshot_shares_only_identical_files(service,monkeypatch,outcome,projection):
    from perfsage.vnext.artifact_io import write_json,write_text_chunks
    store,result=registered(service)
    result['status']=outcome
    engine={name:Path(path) for name,path in result['artifacts'].items()}
    engine['report.html'].write_bytes(b'<html><p>saved untrusted report</p></html>')
    expected={name:path.read_bytes() for name,path in engine.items()}
    if projection:
        if projection=='different':
            # Same length as the engine HTML; only the content distinguishes them.
            expected['report.html']=expected['report.html'].replace(b'untrusted',b'published')
        monkeypatch.setattr(trace_links,'report_projection',lambda *args:(True,lambda value:value))
        monkeypatch.setattr(artifacts,'_report_chunks',lambda *args:iter([expected['report.html'].decode()]))
    assert artifacts.publish_job(store,'job',result,attempt=1,progressive=True,outcome_status=outcome)
    with store.db() as db:
        job=dict(db.execute("SELECT * FROM jobs WHERE id='job'").fetchone())
        rows={row['name']:dict(row) for row in db.execute("SELECT * FROM artifacts WHERE job_id='job'")}
        receipt=json.loads(db.execute('SELECT identities FROM report_indexes').fetchone()[0])
    paths={name:Path(row['path']) for name,row in rows.items()}
    assert report_index.seal(paths)==receipt
    assert paths['analysis.json'].samefile(engine['analysis.json'])
    assert paths['report.html'].samefile(engine['report.html'])==(projection!='different')
    assert b'untrusted' in engine['report.html'].read_bytes()
    for name,data in expected.items():
        assert rows[name]['sha256']==hashlib.sha256(data).hexdigest()
    # A resume publishes new engine generations without changing this revision.
    write_text_chunks(engine['report.html'],lambda:iter(['next generation']))
    write_json(engine['analysis.json'],{'findings':[]})
    for name,data in expected.items():
        assert paths[name].read_bytes()==data and not paths[name].samefile(engine[name])
    assert report_index.query_published(store,job,rows['report.html'],'saved')['status']=='ready'
    url='/api/workbench/v1/artifacts/'+rows['report.html']['id']
    assert service[1].get(url+'/download').content==expected['report.html']


@pytest.mark.parametrize('outcome',['completed','partial'])
def test_partial_progress_skips_index_until_terminal_and_drops_previous_seal(service,monkeypatch,outcome):
    store,result=registered(service)
    assert artifacts.publish_job(store,'job',result,attempt=1,progressive=True)
    result['status']='partial'
    with monkeypatch.context() as patch:
        patch.setattr(report_index,'build',lambda *a,**kw:pytest.fail('preview created an index'))
        assert artifacts.publish_job(store,'job',result,attempt=1,progressive=True)
    with store.db() as db:
        assert not db.execute('SELECT 1 FROM report_indexes').fetchone()
        assert {r[0] for r in db.execute("SELECT name FROM artifacts WHERE job_id='job'")}=={'analysis.json','report.html'}
    result['status']=outcome
    assert artifacts.publish_job(store,'job',result,attempt=1,progressive=True,outcome_status=outcome)
    with store.db() as db:
        assert db.execute('SELECT count(*) FROM report_indexes').fetchone()[0]==1


def test_terminal_index_rechecks_linked_content_after_metadata_change(service):
    store,result=registered(service)
    assert artifacts.publish_job(store,'job',result,attempt=1,progressive=True,outcome_status='completed')
    with store.db() as db:
        job=dict(db.execute("SELECT * FROM jobs WHERE id='job'").fetchone())
        report=dict(db.execute("SELECT * FROM artifacts WHERE name='report.html'").fetchone())
    source=Path(result['artifacts']['report.html'])
    assert source.samefile(report['path'])
    stamp=source.stat()
    os.utime(source,ns=(stamp.st_atime_ns,stamp.st_mtime_ns+2_000_000_000))
    report_index.query_published(store,job,report,'saved')
    with store.db() as db:
        saved=json.loads(db.execute('SELECT identities FROM report_indexes').fetchone()[0])
    assert saved['report.html']==report_index.file_identity(source)
    source.write_bytes(source.read_bytes().replace(b'untrusted',b'corrupted'))
    os.utime(source,ns=(stamp.st_atime_ns,stamp.st_mtime_ns+4_000_000_000))
    with pytest.raises(WorkbenchError,match='artifact_changed'):
        report_index.query_published(store,job,report,'saved')


def test_terminal_snapshot_copies_on_cross_device_link(service,monkeypatch):
    store,result=registered(service)
    attempted=[]
    def cross_device(source,target):
        attempted.append(source.name)
        raise OSError(errno.EXDEV,'cross-device link')
    monkeypatch.setattr(os,'link',cross_device)
    assert artifacts.publish_job(store,'job',result,attempt=1,progressive=True,outcome_status='completed')
    assert set(attempted)=={'analysis.json','report.html'}
    with store.db() as db:
        paths={name:Path(path) for name,path in db.execute("SELECT name,path FROM artifacts WHERE job_id='job'")}
    for name,source in result['artifacts'].items():
        assert not paths[name].samefile(source)
        assert paths[name].read_bytes()==Path(source).read_bytes()
