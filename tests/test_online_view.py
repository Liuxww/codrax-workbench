"""Regression tests using the same renderer and reader as published Trace jobs."""
import asyncio
import base64
from contextlib import contextmanager
import gzip
import json
from pathlib import Path
import re
import sqlite3
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.responses import FileResponse

from perfsage.reporting import ReportRenderer
from perfsage.workbench import artifacts
from perfsage.workbench.storage import Store
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.online_view import online_view


def render(name, view=None):
    rows = [dict(frame_key=name+str(i),target=dict(function_name='draw'),
                 trace_evidence=dict(target=dict(detail='x'*5000,which=name),label=name+str(i)))
            for i in range(256)]
    data = dict(overview=dict(version_comparison=dict(target_frame_count=len(rows),baseline_frame_count=0)),
                report_layout=dict(has_baseline=False),
                frame=dict(overview=dict(target_frame_count=len(rows)),items=rows,baseline_items=rows))
    return ''.join(ReportRenderer().chunks(data,lazy_evidence=True,platform_view=view)).encode()


def request(encoding='gzip', **params):
    return SimpleNamespace(query_params=params, headers={'accept-encoding':encoding})


def body(response):
    async def read():
        return b''.join([chunk async for chunk in response.body_iterator])
    data = asyncio.run(read())
    if 'content-length' in response.headers:
        assert len(data) == int(response.headers['content-length'])
    if response.headers.get('content-encoding') == 'gzip':
        return gzip.decompress(data)
    return data


def token(html):
    return re.search(rb"const token='([a-f0-9]{64})'",html)[1].decode()


def test_published_trace_and_download(tmp_path):
    path = tmp_path/'report.html'
    original = render('single')
    path.write_bytes(original)
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE jobs(id,project_id,request);
        INSERT INTO jobs VALUES ('j','p','{}');
        CREATE TABLE artifacts(id,job_id,name,state,media_type,path,sha256);
        INSERT INTO artifacts VALUES ('h','j','report.html','published','text/html','report','sha');
        INSERT INTO artifacts VALUES ('a','j','analysis.json','published','application/json','source','src');
        CREATE TABLE settings(key,value);
    """)
    receipt = [artifacts._online_projection_identity({},[]),'sha','src']
    db.execute('INSERT INTO settings VALUES(?,?)',(artifacts.ONLINE_REPORT_KEY+'j',json.dumps(receipt)))
    db.commit()
    row = db.execute("SELECT * FROM artifacts WHERE id='h'").fetchone()

    @contextmanager
    def connection():
        with db:
            yield db

    store = Store(tmp_path)
    store.db = connection
    with patch.object(artifacts,'verified_file',return_value=(path,())):
        def online(**params):
            return artifacts.artifact_response(store,row,'online',viewer=request(**params))

        response = online()
        assert response.headers['content-encoding'] == 'gzip'
        assert "connect-src 'none'" in response.headers['content-security-policy']
        assert response.headers['cache-control'] == 'private, no-store'
        compact = body(response)
        assert compact.count(b'perfsage.summary-return-visible') == 1
        assert b'perfsage.summary-return-visible' not in original
        assert compact.count('对此帧提问'.encode()) == 1
        assert b'id="codrax-frame-evidence-0"' not in compact
        assert b'"frame_key":"single255"' in compact
        for side in ['frame','baseline']:
            evidence = json.loads(body(online(part=f'codrax-{side}-evidence-1',view=token(compact))))
            assert evidence['label'] == 'single1'
            window = online(part=evidence['target']['_codrax_lazy_window'],view=token(compact))
            assert window.headers['x-report-part'] == 'gzip'
            assert json.loads(gzip.decompress(base64.b64decode(body(window))))['which'] == 'single'
            key=f'codrax-{side}-evidence-1'
            bundled=online(part=key,view=token(compact),bundle='1')
            assert bundled.headers['x-report-part']=='bundle'
            blocks=json.loads(body(bundled))
            ref=evidence['target']['_codrax_lazy_window']
            assert blocks[key]==evidence
            assert json.loads(gzip.decompress(base64.b64decode(blocks[ref])))['which']=='single'
        for operation in ['download','online']:
            original_response = artifacts.artifact_response(store,row,operation)
            assert isinstance(original_response,FileResponse)
            assert Path(original_response.path).read_bytes() == original
        with pytest.raises(WorkbenchError,match='not_found'):
            online(part='../analysis.json',view=token(compact))
        path.write_bytes(original+b' ')
        with pytest.raises(WorkbenchError,match='artifact_changed'):
            online(part='codrax-frame-evidence-0',view=token(compact))
    db.close()


def test_mixed_platform_ids_are_local(tmp_path):
    path = tmp_path/'report.html'
    keys = ['harmony','guest']
    path.write_bytes(b''.join(render(k,dict(key=k,keys=keys,first=i==0,last=i==1))
                              for i,k in enumerate(keys)))
    store = Store(tmp_path)
    for key in keys:
        def read(**params):
            return online_view(store,path,request('gzip;q=0',app_platform=key,**params),
                               artifacts.ONLINE_REPORT_HEADERS)
        response = read()
        assert 'content-encoding' not in response.headers
        html = body(response)
        assert html.count(b'<template data-platform-report=') == 1
        assert html.index(b'selectedSection.replaceWith') < html.index(b'perfsage.summary-return-visible')
        assert html.count(b'</template>') == html.count(b'<template ')
        assert html.count(b'data-app-platform="') >= 2
        assert f'"frame_key":"{key}0"'.encode() in html
        assert json.loads(body(read(view=token(html),part='codrax-frame-evidence-0')))['label'] == key+'0'
        name='codrax-frame-evidence-0'
        blocks=json.loads(body(read(view=token(html),part=name,bundle='1')))
        assert blocks[name]['label']==key+'0'
        ref=blocks[name]['target']['_codrax_lazy_window']
        assert json.loads(gzip.decompress(base64.b64decode(blocks[ref])))['which']==key
        with pytest.raises(WorkbenchError,match='not_found'):
            read(view=token(html),part=ref,extra=name,bundle='1')


def test_online_window_pair_is_scoped_to_saved_view(tmp_path):
    path=tmp_path/'paired.html'
    data=dict(overview=dict(version_comparison=dict(target_frame_count=1,baseline_frame_count=1,
                                                   frame_count_delta=0,frame_count_delta_ratio=0)),
              report_layout=dict(has_baseline=True),frame=dict(overview=dict(target_frame_count=1,matched_frame_count=1),
              items=[dict(frame_key='pair',target=dict(function_name='draw'),
                          trace_evidence={side:dict(label=side,detail='x'*6000) for side in ('target','baseline')})]))
    path.write_text(''.join(ReportRenderer().chunks(data,lazy_evidence=True)),encoding='utf8')
    store=Store(tmp_path)
    def read(**params):
        return online_view(store,path,request(**params),artifacts.ONLINE_REPORT_HEADERS)
    view=token(body(read()))
    first,second='codrax-trace-window-0','codrax-trace-window-1'
    result=json.loads(body(read(view=view,part=first,extra=second,bundle='1')))
    assert set(result)=={first,second}
    for name,side in zip((first,second),('target','baseline')):
        assert result[name].encode()==body(read(view=view,part=name))
        assert json.loads(gzip.decompress(base64.b64decode(result[name])))['label']==side
    with pytest.raises(WorkbenchError,match='not_found'):
        read(view=view,part=first,extra='codrax-trace-window-42',bundle='1')
    with pytest.raises(WorkbenchError,match='artifact_changed'):
        read(view='stale',part=first,extra=second,bundle='1')


def test_old_feedback_template_gets_chat_only_in_online_view(tmp_path):
    path = tmp_path/'saved.html'
    original = render('saved')
    old = re.sub(rb'[^\n]*data-chat-card="\$\{index\}"[^\n]*',b'',original)
    old = old.replace(b"chat?'perfsage.frame-chat':'perfsage.frame-feedback'",b"'perfsage.frame-feedback'")
    path.write_bytes(old)
    store = Store(tmp_path)
    html = body(online_view(store,path,request(frame_chat='1'),artifacts.ONLINE_REPORT_HEADERS))
    assert html.count('对此帧提问'.encode()) == 1
    assert b"type:'perfsage.frame-chat'" in html
    assert path.read_bytes() == old


def test_unknown_template_keeps_original(tmp_path):
    path = tmp_path/'legacy.html'
    path.write_bytes(b'<html>legacy</html>')
    store = Store(tmp_path)
    response = online_view(store,path,request(),artifacts.ONLINE_REPORT_HEADERS)
    assert isinstance(response,FileResponse) and response.path == path


def test_interleaved_reports_keep_separate_part_indexes(tmp_path):
    from perfsage.workbench import online_view as module
    store=Store(tmp_path)
    original=render('shared')
    paths=[tmp_path/f'{i}.html' for i in range(3)]
    for path in paths:path.write_bytes(original)
    with patch.object(module,'_parts',wraps=module._parts) as index:
        for _ in range(2):
            for path in paths:
                page=body(online_view(store,path,request(),artifacts.ONLINE_REPORT_HEADERS))
                response=online_view(store,path,request(view=token(page),part='codrax-frame-evidence-1'),
                                     artifacts.ONLINE_REPORT_HEADERS)
                assert json.loads(body(response))['label']=='shared1'
        assert index.call_count==3
