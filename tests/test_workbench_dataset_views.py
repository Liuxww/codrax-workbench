import json
import sqlite3
from contextlib import contextmanager

import pytest

from perfsage.workbench.dataset_views import manifest_summary,public_dataset
from perfsage.workbench.storage import Store
from test_workbench_version_deferred import register
from test_workbench_version_flow import group, internal_tool, service


@pytest.mark.parametrize('deferred,entries,units,expected', [
    (True, [], [{'members': [{}, {}]}, {'members': [{}]}], 3),
    (True, [{'kind': 'trace', 'path': 'partial.sys', 'asset_id': 'a'}],
     [{'members': [{}, {}]}, {'members': [{}]}], 3),
    (True, [], [], 0),
    (False, [{'kind': 'trace', 'path': 'capture.sys', 'asset_id': 'a'}, {'kind': 'inode'}],
     [{'members': [{}, {}]}], 1),
])
def test_trace_count_uses_frozen_members_only_for_deferred_versions(deferred, entries, units, expected):
    request = dict(version_groups=[dict(product_id='p', version_id='v', items=[])],
                   version_execution_units=dict(units=units))
    if deferred:
        request['version_download_mode'] = 'on_analysis'
    with sqlite3.connect(':memory:') as db:
        db.row_factory = sqlite3.Row
        db.executescript('''
            CREATE TABLE assets(id TEXT, name TEXT, side TEXT, kind TEXT,
                                available INTEGER, dataset_id TEXT);
            CREATE TABLE jobs(id TEXT, dataset_id TEXT, kind TEXT, created REAL);
        ''')
        row = dict(id='dataset', request=json.dumps(request),
                   manifest_summary=manifest_summary(dict(entries=entries)))
        assert public_dataset(db, row)['trace_count'] == expected


@pytest.mark.parametrize('same_execution', [False, True])
def test_dataset_lists_count_registered_traces_without_downloading(tmp_path, internal_tool, same_execution):
    state, config = internal_tool
    state.update(pages=True, same_execution=same_execution)
    app, client, headers, base = service(tmp_path, config)
    dataset = register(client, headers, base, [group(client, headers, base)])
    for url in (base + '/datasets', '/api/workbench/v1/datasets'):
        reply = client.get(url)
        assert reply.status_code == 200, reply.text
        value = next(row for row in reply.json()['items'] if row['id'] == dataset)
        assert value['trace_count'] == 2
        assert value['download_on_analysis']
    assert not any(call['action'] == 'download' for call in state['calls'])
    with app.state.store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM assets').fetchone()[0] == 0


def test_legacy_dataset_list_backfills_with_no_manifest_reads(tmp_path, monkeypatch):
    app, client, _, base=service(tmp_path,None)
    store=app.state.store
    project=base.rsplit('/',1)[1]
    manifest=dict(entries=[dict(path='Music_123/hitrace/local.sys',kind='trace',asset_id='a')],
                  candidates=[dict(unused='x'*1024*1024)],
                  prepared_metadata=dict(comparison_capabilities={'operations':1},warnings=[{'code':'example'}]))
    with store.db(write=True) as db:
        db.execute('DROP TABLE dataset_manifest_summaries')
        db.execute('PRAGMA user_version=8')
        db.execute("INSERT INTO datasets(id,project_id,status,request,manifest,created) "
                   "VALUES('legacy',?,'ready','{}',?,1)",(project,json.dumps(manifest)))
    Store(tmp_path).initialize()

    original=store.db

    def authorize(action,table,column,*_):
        return sqlite3.SQLITE_DENY if action==sqlite3.SQLITE_READ and (table,column)==('datasets','manifest') else sqlite3.SQLITE_OK

    @contextmanager
    def without_manifest(*args,**kwargs):
        with original(*args,**kwargs) as db:
            db.set_authorizer(authorize)
            yield db

    monkeypatch.setattr(store,'db',without_manifest)
    for path in (base+'/datasets','/api/workbench/v1/datasets'):
        response=client.get(path)
        item=response.json()['items'][0]
        assert item['trace_count']==1 and item['test_cases']==['Music']
        assert item['comparison_capabilities']=={'operations':1}
        assert item['preparation_warnings']==[{'code':'example'}]
        assert 'manifest' not in item and 'manifest_summary' not in item
        poll=client.get(path+'?poll=true',headers={'If-None-Match':response.headers['etag']})
        assert poll.status_code==304 and poll.content==b''
    with original(write=True) as db:
        db.execute("UPDATE datasets SET status='deleted' WHERE id='legacy'")
    updated=client.get('/api/workbench/v1/datasets?poll=true',headers={'If-None-Match':response.headers['etag']})
    assert updated.status_code==200 and updated.json()['items']==[]


def test_jobs_etag_reflects_updates_in_both_list_routes(tmp_path):
    app,client,_,base=service(tmp_path,None)
    with app.state.store.db(write=True) as db:
        db.execute("INSERT INTO jobs(id,project_id,kind,request_key,request_digest,request,status,created,updated) "
                   "VALUES('job',?,'analysis','key','digest','{}','completed',1,1)",(base.rsplit('/',1)[1],))
    paths=[base+'/jobs','/api/workbench/v1/jobs?status=completed']
    etags={}
    for path in paths:
        response=client.get(path)
        etags[path]=response.headers['etag']
        unchanged=client.get(path,headers={'If-None-Match':'W/'+etags[path]})
        assert unchanged.status_code==304 and unchanged.content==b''
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='cancelled',updated=2 WHERE id='job'")
    for path in paths:
        response=client.get(path,headers={'If-None-Match':etags[path]})
        assert response.status_code==200 and response.headers['etag']!=etags[path]
