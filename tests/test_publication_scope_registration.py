"""Real SQLite evidence publication using saved plain/indexed result files."""
import hashlib
import json
import time
from pathlib import Path

import pytest

from test_workbench_app import service
from test_workbench_artifacts import registered
from test_publication_scope_stream import fixture
from perfsage.vnext.result_store import ResultReader,read_result,write_result
from perfsage.workbench.artifacts import publish_job,_scope_index
from perfsage.workbench.storage import encode


def setup(service,kind,indexed):
    store,result=registered(service)
    root=Path(result['artifacts']['analysis.json']).parent
    paths=[str(root/'target.sys'),str(root/'base.sys'),str(root/'missing.sys')]
    for path in paths:Path(path).write_bytes(b'controlled saved observation')
    value=json.loads(json.dumps(fixture(),ensure_ascii=False).replace('/saved/目标 capture.sys',paths[0].replace('\\','\\\\')).replace('/saved/base.sys',paths[1].replace('\\','\\\\')))
    path=root/('analysis.json' if kind=='trace' else 'result.json')
    if indexed:write_result(path,value)
    else:path.write_text(json.dumps(value,ensure_ascii=False),encoding='utf8')
    if kind!='trace':result['artifacts']={'report.html':str(root/'report.html'),'result.json':str(path)}
    entries=[dict(path=path,kind='trace',asset_id='asset-'+str(i),name='capture-'+str(i),side='target' if i!=1 else 'baseline') for i,path in enumerate(paths)]
    with store.db(write=True) as db:
        job=dict(db.execute("SELECT * FROM jobs WHERE id='job'").fetchone())
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,manifest,created) VALUES(?,?,?,?,?,?,?)',
            ('dataset',job['project_id'],job['creator'],'ready','{}',encode({'entries':entries}),time.time()))
        for entry in entries:
            db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side) VALUES(?,?,?,?,?,?,?)',
                (entry['asset_id'],'dataset',job['project_id'],entry['name'],entry['path'],28,entry['side']))
        db.execute("UPDATE jobs SET request=? WHERE id='job'",(encode(dict(kind=kind,dataset_ids=['dataset'])),))
        db.execute("INSERT INTO attempts(id,job_id,number,status,started) VALUES('attempt','job',1,'running',1)")
    return store,result,path,entries


@pytest.mark.parametrize('kind',['trace','fence-gap','startup'])
@pytest.mark.parametrize('indexed',[False,True])
def test_publication_matches_expanded_oracle_once_and_does_not_mutate_saved_result(service,kind,indexed,monkeypatch):
    store,result,path,entries=setup(service,kind,indexed)
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    expected=_scope_index(read_result(path),{row['path'] for row in entries})
    original=ResultReader.iter_scope_descriptors;calls=[]
    def projected(reader):
        calls.append(True);yield from original(reader)
    monkeypatch.setattr(ResultReader,'iter_scope_descriptors',projected)
    monkeypatch.setattr(ResultReader,'read',lambda *a,**k:pytest.fail('publication whole-result load'))
    assert publish_job(store,'job',result,attempt=1)
    assert publish_job(store,'job',result,attempt=1)
    assert calls==[True],'existing evidence must bypass further result scope traversal'
    with store.db() as db:
        saved=[dict(row) for row in db.execute("SELECT asset_id,scope FROM evidence WHERE job_id='job' ORDER BY rowid")]
    wanted=[]
    for entry in entries:
        for row in expected[entry['path']] or [dict(range_status='not_registered')]:
            wanted.append(dict(asset_id=entry['asset_id'],scope=dict(row,capture_id=entry['asset_id'],side=entry['side'])))
    assert [dict(row,scope=json.loads(row['scope'])) for row in saved]==wanted
    assert hashlib.sha256(path.read_bytes()).hexdigest()==digest


@pytest.mark.parametrize('failure',['memory','cancel'])
def test_real_writer_rolls_back_or_revalidates_after_scope_read(service,monkeypatch,failure):
    from perfsage.workbench import job_authority
    store,result,path,entries=setup(service,'trace',True)
    if failure=='memory':
        original=job_authority.record_worker_outcome
        def fault(db,*args,**kwargs):
            assert db.execute("SELECT COUNT(*) FROM evidence WHERE job_id='job'").fetchone()[0]>0
            raise MemoryError('controlled evidence publication failure')
        monkeypatch.setattr(job_authority,'record_worker_outcome',fault)
        with pytest.raises(MemoryError):publish_job(store,'job',result,attempt=1,outcome_status='completed')
    else:
        original=ResultReader.iter_scope_descriptors
        def cancel(reader):
            for position,row in enumerate(original(reader)):
                if not position:
                    with store.db(write=True) as db:job_authority.request_cancel(db,'job',expected_attempt=1)
                yield row
        monkeypatch.setattr(ResultReader,'iter_scope_descriptors',cancel)
        assert not publish_job(store,'job',result,attempt=1,outcome_status='completed')
    with store.db() as db:
        assert db.execute("SELECT COUNT(*) FROM artifacts WHERE job_id='job'").fetchone()[0]==0
        assert db.execute("SELECT COUNT(*) FROM evidence WHERE job_id='job'").fetchone()[0]==0
        assert db.execute("SELECT status FROM jobs WHERE id='job'").fetchone()[0]=='running'
    if failure=='memory':
        monkeypatch.setattr(job_authority,'record_worker_outcome',original)
        assert publish_job(store,'job',result,attempt=1,outcome_status='completed')
        with store.db() as db:assert db.execute("SELECT status FROM jobs WHERE id='job'").fetchone()[0]=='completed'
