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
from perfsage.vnext.frame_card_records import SCHEMA
from perfsage.vnext.frame_card_report import render_chunks
from perfsage.vnext.result_store import write_result
from perfsage.workbench import artifacts
from perfsage.workbench.storage import Store
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.online_view import online_view


def test_trace_label_preserves_only_explicit_version():
    frame = dict(vsync_id=3095, trace_url='file:///private/100%E7%89%88%E6%9C%AC_abc_ftrace-20261016.ftrace')
    assert artifacts._project(frame) == dict(vsync_id=3095, trace_url='', trace_version_label='100 版')
    frame['trace_url'] = 'file:///private/105版本/ftrace-20261016.ftrace'
    assert artifacts._project(frame) == dict(vsync_id=3095, trace_url='')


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
        assert compact.count(b'globalThis.PerfSageEvidenceSheet=') == 1
        assert b'data-share-row=' in compact and b'data-share-frame' in compact
        assert b'perfsage.sheet-closed' in compact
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
    keys = ['harmony','guest','unassigned']
    path.write_bytes(b''.join(render(k,dict(key=k,keys=keys,first=i==0,last=i==len(keys)-1))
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


def test_legacy_large_platform_reader_in_download_and_compact_view(tmp_path,monkeypatch):
    from perfsage.workbench import online_view as module
    path = tmp_path/'saved.html'
    keys = ['harmony','guest','unassigned']
    current = b''.join(render(k,dict(key=k,keys=keys,first=i==0,last=i==2))
                       for i,k in enumerate(keys))
    reader = (ReportRenderer().static_dir/'platform_payload.js').read_text('utf8').encode()
    assert current.count(reader) == 1
    old = current.replace(reader,module.LEGACY_READER)
    path.write_bytes(old)
    assert isinstance(module.full_report(path),FileResponse)
    monkeypatch.setattr(module,'PACK_BLOCK',8192)
    download = module.full_report(path,filename='download.html')
    assert 'download.html' in download.headers['content-disposition']
    assert 'accept-ranges' not in download.headers
    packed = body(download)
    assert module.PAYLOAD not in packed
    blocks = re.findall(rb'<template data-platform-payload>(.*?)</template>',packed,re.S)
    assert len(blocks)==len(keys)
    payloads = re.findall(re.escape(module.PAYLOAD)+rb'(.*?)</script>',old,re.S)
    for block,expected in zip(blocks,payloads):
        chunks = re.findall(rb'<script type="application/gzip">(.*?)</script>',block)
        assert len(chunks)>1
        assert b''.join(gzip.decompress(base64.b64decode(c)) for c in chunks)==expected
    store = Store(tmp_path)
    for key in keys:
        def read(**params):
            return online_view(store,path,request(app_platform=key,payload='stream',**params),artifacts.ONLINE_REPORT_HEADERS)
        compact = body(read())
        assert compact.count(b'function createChunkParser(') == 1
        assert compact.count(b'<template data-platform-report=') == 1
        assert module.LEGACY_READER not in compact
        assert module.PAYLOAD not in compact and b'"frame_key":' not in compact
        payload = read(view=token(compact),part='platform-payload')
        assert payload.headers['x-report-part']=='platform'
        assert payload.headers['content-encoding']=='gzip'
        assert body(payload)==payloads[keys.index(key)]
        with pytest.raises(WorkbenchError,match='artifact_changed'):
            read(view='stale',part='platform-payload')
        assert json.loads(body(read(view=token(compact),part='codrax-frame-evidence-0')))['label']==key+'0'
    assert path.read_bytes() == old
    path.write_bytes(current)
    assert body(module.full_report(path))==packed
    path.write_bytes(render('single'))
    assert isinstance(module.full_report(path),FileResponse)


def platform_report(tmp_path,counts,*,has_baseline=True,complete=True,kind='jank'):
    platforms={}
    for key,(target,baseline) in counts.items():
        comparison=dict(target_frame_count=target,baseline_frame_count=baseline,
            frame_count_delta=target-(baseline or 0),frame_count_delta_ratio=0,
            count_comparison_available=complete)
        platforms[key]=dict(detected_frame_count=100,
            overview=dict(version_comparison=comparison,operation_comparison=dict(status='available',rows=[])),
            frame_page_overview=dict(target_frame_count=target,matched_frame_count=0,
                unmatched_frame_count=target,match_ratio=0,unmatched_ratio=0))
    path=tmp_path/'analysis.json'
    write_result(path,dict(frame_card_schema=SCHEMA,status='succeeded',
        report_layout=dict(has_baseline=has_baseline,metric_kind=kind,pages=['overview','frame']),
        overview=platforms['harmony']['overview'],platform_reports=platforms,findings=[]))
    return ''.join(render_chunks(path))


@pytest.mark.parametrize('empty,other,label,peer,counts',[
    ('harmony','guest','鸿蒙','卓易通',(1,0)),
    ('guest','harmony','卓易通','鸿蒙',(0,1))])
def test_empty_platform_only_offers_switch_in_saved_and_online_views(tmp_path,empty,other,label,peer,counts):
    html=platform_report(tmp_path,{empty:(0,0),other:counts})
    path=tmp_path/'report.html'
    path.write_text(html,encoding='utf-8')
    store=Store(tmp_path)
    for key in (empty,other):
        response=online_view(store,path,request(app_platform=key),artifacts.ONLINE_REPORT_HEADERS)
        compact=body(response).decode()
        assert compact.count('<template data-platform-report=')==1
        for document in (html,compact):
            section=document.split(f'<template data-platform-report="{key}">')[1]
            main=section.split('<main class="page-container">')[1].split('</main>')[0]
            if key==empty:
                assert re.sub('<[^>]+>','',main).strip()==f'{label}无丢帧数据，请查看{peer}。'
                assert f'data-app-platform="{other}"' in main
                payload=json.loads(section.split('data-platform-payload>')[1].split('</script>')[0])
                assert payload['overview']['version_comparison']['target_frame_count']==0
                assert 'operation_comparison' not in payload['overview']
            else:
                assert 'id="page-overview"' in main and 'id="page-frame"' in main


@pytest.mark.parametrize('counts,options,prompts',[
    ({'harmony':(0,0),'guest':(0,0)},{},2),
    ({'harmony':(0,0),'guest':(0,None)},{},1),
    ({'harmony':(0,None)},dict(has_baseline=False),1),
    ({'harmony':(0,0)},dict(complete=False),0),
    ({'harmony':(0,None)},{},0),
    ({'harmony':(0,0)},dict(kind='startup'),0)])
def test_platform_prompt_requires_confirmed_zero_without_dead_end_link(tmp_path,counts,options,prompts):
    html=platform_report(tmp_path,counts,**options)
    assert html.count('<p class="empty-jank-platform">')==prompts
    assert html.count('id="page-overview"')==len(counts)-prompts
    assert '请查看卓易通' not in html and '请查看鸿蒙' not in html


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
