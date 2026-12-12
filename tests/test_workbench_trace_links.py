import hashlib
import json
import time
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import pytest

from test_workbench_app import service
from test_workbench_artifacts import registered
from test_workbench_deployment import config
from perfsage.workbench.artifacts import publish_job
from perfsage.workbench.contracts import WorkbenchError
from perfsage.workbench.deployment import load_deployment
from perfsage.workbench.shared_directories import configure as configure_shared_directories
from perfsage.workbench.storage import encode
from perfsage.workbench.trace_links import report_projection,save_download_links,save_window_download_links
from perfsage.workbench.version_path_downloads import path_download_url


PREFIX='https://viewer.example/#!/?url='


def test_obs_encoding_depends_on_where_the_viewer_reads_the_locator(service):
    store,_=registered(service)
    locator='obs://traces/数据/操作 1%20a#b&+.sys'
    escaped=quote(locator,safe=':/%')
    ascii_obs='obs://traces/case 1%20a#b&+.sys'
    links={'local':locator,'ascii':ascii_obs,'other':'https://files.example/数据.sys'}
    payload=dict(trace_url='local',baseline_trace_url='local',base_trace_url='local')
    with store.db(write=True) as db:
        db.execute("INSERT INTO settings VALUES('trace-download-links:job',?)",(encode(links),))
    for prefix,query in [('https://viewer.example/open?url=',True),
                         ('https://viewer.example/?mode=1&url=',True),
                         (PREFIX,False),('https://viewer.example/?mode=1#!/?url=',False),
                         ('https://viewer.example/open/',False)]:
        with store.db(write=True) as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('trace-open-url-prefix',?)",(encode(prefix),))
        _,project=report_projection(store,'job')
        urls=set(project(payload).values())
        if query:
            assert len(urls)==1
            assert parse_qs(urlsplit(urls.pop()).query)['url']==[escaped]
        else:
            assert urls=={prefix+escaped}
        assert project({'trace_url':'ascii'})['trace_url']==prefix+quote(ascii_obs,safe=':/%')
        assert project({'trace_url':'other'})['trace_url']==prefix+links['other']


def test_legacy_obs_report_refreshes_download_and_online_once(service,monkeypatch):
    from perfsage.workbench import artifacts
    from perfsage.workbench.contracts import request_digest
    from perfsage.vnext.window_report import render_fence_window_report
    store,result=registered(service)
    prefix='https://viewer.example/open?url='
    local='file:///cache/trace.sys'
    locator='obs://traces/数据/操作.sys'
    links={local:locator}
    window=dict(row=2,local_trace='',trace_url=local,application_name='demo',
                start_ms=1,end_ms=30,test_case_name='',operation_name='')
    payload=dict(kind='fence-gap',trace_count=1,windows=[dict(window=window,status='analyzed',
        frame_count=2,frame_ids=['17','18'],frame_decision=dict(representative=None),details=[])])
    Path(result['artifacts']['analysis.json']).write_text(encode(payload),encoding='utf-8')
    sealed=Path(result['artifacts']['report.html'])
    window['trace_url']=prefix+quote(locator,safe=':/%')
    sealed.write_text(render_fence_window_report(payload),encoding='utf-8')
    original=sealed.read_bytes()
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET request=? WHERE id='job'",(encode(dict(kind='fence-gap')),))
    assert publish_job(store,'job',result,attempt=1)
    # Reproduce the exact pre-upgrade receipt, with unchanged viewer settings and source.
    old_id=request_digest(('workbench-online-report/1','fence-gap',[prefix,{},links,{},True],None))
    with store.db(write=True) as db:
        rows={r['name']:r for r in db.execute("SELECT * FROM artifacts WHERE job_id='job'")}
        receipt=[old_id,rows['report.html']['sha256'],rows['analysis.json']['sha256']]
        db.executemany("INSERT OR REPLACE INTO settings VALUES(?,?)",[
            ('trace-open-url-prefix',encode(prefix)),('trace-download-links:job',encode(links)),
            (artifacts.ONLINE_REPORT_KEY+'job',encode(receipt))])
    route='/api/workbench/v1/artifacts/'+rows['report.html']['id']
    download=service[1].get(route+'/download')
    assert download.status_code==200
    assert 'attachment; filename="codrax-report.html"' in download.headers['content-disposition']
    assert int(download.headers['content-length'])==len(download.content)
    assert prefix+quote(quote(locator,safe=':/%'),safe=':/') in download.text
    def unexpected(*args,**kwargs):raise AssertionError('projection should have been cached')
    monkeypatch.setattr(artifacts,'_report_chunks',unexpected)
    online=service[1].get(route+'/online')
    assert online.status_code==200 and online.content==download.content
    assert 'sandbox allow-scripts' in online.headers['content-security-policy']
    assert sealed.read_bytes()==original
    Path(result['artifacts']['analysis.json']).unlink()
    assert service[1].get(route+'/download').content==original


@pytest.mark.parametrize('kind',['fence-gap','startup','trace'])
def test_only_fence_windows_preserve_supplied_viewer_urls(service,kind):
    store,_=registered(service)
    viewer='https://excel.example/view?one=1&two=2'
    download='https://files.example/trace.sys'
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET request=? WHERE id='job'",(encode(dict(kind=kind)),))
        db.execute("INSERT OR REPLACE INTO settings VALUES('trace-open-url-prefix',?)",(encode(PREFIX),))
    save_window_download_links(store,'job',[dict(trace=download,trace_url=viewer)])
    payload=dict(windows=[dict(window=dict(trace_url=viewer))])
    shown=report_projection(store,'job')[1](payload)
    assert shown['windows'][0]['window']['trace_url']==(viewer if kind=='fence-gap' else PREFIX+download)
    assert payload['windows'][0]['window']['trace_url']==viewer


@pytest.mark.parametrize('prefix',['',PREFIX])
@pytest.mark.parametrize('operation',['online','download'])
@pytest.mark.parametrize('explicit_viewer',[True,False])
def test_fence_excel_viewer_survives_report_delivery(service,tmp_path,prefix,operation,explicit_viewer):
    import re
    store,result=registered(service)
    viewer='https://excel.example/view?one=1&two=2' if explicit_viewer else ''
    shared_prefix='https://shared-viewer.example/?path=lab/'
    shared=tmp_path/'mount'/'file.sys'
    configure_shared_directories(store,[dict(id='lab',label='Lab',path=str(shared.parent),
        trace_open_url_prefix=shared_prefix)])
    window=dict(row=2,local_trace=str(shared),trace_url=viewer,
                application_name='demo',start_ms=1,end_ms=30,test_case_name='',operation_name='')
    payload=dict(kind='fence-gap',trace_count=1,windows=[dict(window=window,status='analyzed',
        frame_count=2,frame_ids=['17','18'],frame_decision=dict(representative=None),details=[])])
    Path(result['artifacts']['analysis.json']).write_text(encode(payload),encoding='utf-8')
    from perfsage.vnext.window_report import render_fence_window_report
    Path(result['artifacts']['report.html']).write_text(render_fence_window_report(payload),encoding='utf-8')
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET request=? WHERE id='job'",(encode(dict(kind='fence-gap')),))
        db.execute("INSERT OR REPLACE INTO settings VALUES('trace-open-url-prefix',?)",(encode(prefix),))
    save_download_links(store,dict(id='job',project_id=service[3]['id']),dict(dataset_ids=[]),
        [dict(path=str(shared),kind='trace',root_id='mounted-lab',relative_path=shared.name)])
    save_window_download_links(store,'job',[dict(trace='https://files.example/trace.sys',trace_url=viewer)])
    publish_job(store,'job',result,attempt=1)
    with store.db() as db:
        artifact=db.execute("SELECT id FROM artifacts WHERE name='report.html'").fetchone()[0]
    response=service[1].get('/api/workbench/v1/artifacts/'+artifact+'/'+operation)
    assert response.status_code==200
    data=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',response.text,re.S).group(1))
    assert data['frame']['items'][0]['target']['trace_url']==(viewer or shared_prefix+shared.name)


@pytest.mark.parametrize('prefix',['',PREFIX,'http://viewer.example/open?trace='])
def test_deployment_accepts_optional_viewer_prefix(tmp_path,prefix):
    assert load_deployment(config(tmp_path,trace_open_url_prefix=prefix),8765)['trace_open_url_prefix']==prefix
    assert 'trace_open_url_prefix' not in load_deployment(config(tmp_path),8765)


@pytest.mark.parametrize('prefix',[None,False,{},'javascript:alert(1)','file:///trace','https://','https://viewer.example/ bad','https://user:pass@viewer.example','https://[bad'])
def test_invalid_prefix_fails_at_startup(tmp_path,prefix):
    with pytest.raises(WorkbenchError) as error:
        load_deployment(config(tmp_path,trace_open_url_prefix=prefix),8765)
    assert error.value.code=='invalid_trace_open_url_prefix'
    with pytest.raises(WorkbenchError) as error:
        load_deployment(config(tmp_path,shared_directories=[
            dict(id='lab',label='Lab',path=str(tmp_path/'mount'),trace_open_url_prefix=prefix)]),8765)
    assert error.value.code=='invalid_trace_open_url_prefix'


def test_download_provenance_covers_version_plan_links_zip_and_baseline(service,tmp_path):
    store,_=registered(service)
    app,_,_,project,_=service
    with store.db() as db:creator=db.execute("SELECT creator FROM jobs WHERE id='job'").fetchone()[0]
    item=dict(id='v',kind='trace',file_path='capture/case/a b.sys')
    key=encode(['selection','v'])
    direct=dict(base_url='https://files.example/root/')
    frozen=dict(download_links=[dict(url='https://files.example/one.sys?token=x&part=2'),dict(url='https://files.example/archive.zip')],
        link_completed={'0':'one','1':'archive'},version_completed={key:'version'},
        version_groups=[dict(selection_id='selection',items=[item])])
    entries=[dict(asset_id='one',path=str(tmp_path/'one.sys'),name='one.sys'),
             dict(asset_id='version',path=str(tmp_path/'baseline.sys'),name='a b.sys'),
             dict(asset_id='asset-'+hashlib.sha256(b'archive\0folder/member.sys').hexdigest()[:32],
                  path=str(tmp_path/'member.sys'),name='folder/member.sys')]
    shared_prefix='https://shared-viewer.example/?path=lab/'
    configure_shared_directories(store,[dict(id='lab',label='Lab',path=str(tmp_path/'mount'),
        trace_open_url_prefix=shared_prefix)])
    selection=tmp_path/'mount'/'release'/'day'/'case 数据'
    shared=selection/'hitrace'/'a#b%&+.sys'
    entries.append(dict(path=str(shared),kind='trace',root_id='mounted-lab',
        relative_path=str(shared.relative_to(tmp_path/'mount')),selection_root=str(selection)))
    planned=[dict(path=str(tmp_path/'planned.sys'),acquisition_ref=encode(['data',key]))]
    with store.db(write=True) as db:
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',
                   ('data',project['id'],creator,'ready',encode(frozen),time.time()))
        db.execute("INSERT OR REPLACE INTO settings VALUES('version-provider',?)",(encode(dict(download=direct)),))
        db.execute("INSERT OR REPLACE INTO settings VALUES('trace-open-url-prefix',?)",(encode(PREFIX),))
    save_download_links(store,dict(id='job',project_id=project['id']),dict(dataset_ids=['data']),entries,planned)
    _,project_links=report_projection(store,'job')
    version_url=item['file_path']
    payload=dict(trace_url=Path(entries[0]['path']).as_uri(),baseline_match=dict(trace_url=Path(entries[1]['path']).as_uri()),
                 comparison=dict(trace_url=shared.as_uri(),baseline_trace_url=str(tmp_path/'planned.sys')),
                 items=[dict(trace_url=Path(planned[0]['path']).as_uri()),dict(trace_url=Path(entries[2]['path']).as_uri()),
                        dict(trace_url='https://files.example/excel.sys?x=1&y=2'),dict(trace_url='file:///local.sys')],
                 root_cause='unchanged',count=4)
    result=project_links(payload)
    assert result['trace_url']==PREFIX+frozen['download_links'][0]['url']
    assert result['baseline_match']['trace_url']==PREFIX+version_url
    assert result['comparison']==dict(trace_url=shared_prefix+'case%20%E6%95%B0%E6%8D%AE/hitrace/a%23b%25%26%2B.sys',
        baseline_trace_url=PREFIX+version_url)
    assert result['items'][0]['trace_url']==PREFIX+version_url
    assert result['items'][1]['trace_url']==PREFIX+'https://files.example/archive.zip'
    assert result['items'][2]['trace_url']==PREFIX+'https://files.example/excel.sys?x=1&y=2'
    assert result['items'][3]==payload['items'][3]
    assert result['root_cause']=='unchanged' and result['count']==4
    assert payload['trace_url'].startswith('file:')
    save_window_download_links(store,'job',[dict(trace='https://files.example/excel.sys?raw=1',trace_url='https://old-viewer.example/open')])
    assert report_projection(store,'job')[1](dict(trace_url='https://old-viewer.example/open'))['trace_url']==PREFIX+'https://files.example/excel.sys?raw=1'
    with store.db(write=True) as db:db.execute("DELETE FROM settings WHERE key='trace-open-url-prefix'")
    assert report_projection(store,'job')[1](payload)['comparison']['trace_url']==result['comparison']['trace_url']
    configure_shared_directories(store,[])
    assert report_projection(store,'job')[1](payload)==payload


@pytest.mark.parametrize('selection,viewer_path',[
    ('release/day/case','case/hitrace/sample.sys'),
    ('.','mount/release/day/case/hitrace/sample.sys'),
])
def test_shared_link_uses_registered_input_for_a_reused_historical_report(service,tmp_path,monkeypatch,selection,viewer_path):
    from perfsage.workbench.inputs import prepare_dataset

    store,result=registered(service)
    mount=tmp_path/'mount'
    source=mount/'release'/'day'/'case'/'hitrace'/'sample.sys'
    source.parent.mkdir(parents=True)
    source.write_bytes(b'synthetic trace')
    prefix='https://shared-viewer.example/open?path=lab/'
    configure_shared_directories(store,[dict(id='lab',label='Lab',path=str(mount),
        trace_open_url_prefix=prefix)])
    with store.db(write=True) as db:
        db.execute("INSERT INTO datasets(id,project_id,creator,status,request,created) "
            "SELECT 'data',project_id,creator,'queued',?,created FROM jobs WHERE id='job'",
            (encode(dict(sources=[dict(root_id='mounted-lab',relative_path=selection)])),))
        db.execute("INSERT INTO settings VALUES('trace-download-links:job',?)",
            (encode({source.as_uri():dict(root_id='mounted-lab',relative_path=str(source.relative_to(mount)))}),))
        db.execute("UPDATE jobs SET engine_request_id='original-request',request=? WHERE id='job'",
            (encode(dict(kind='trace',dataset_ids=['data'])),))
        db.execute("INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,projection,created,updated) "
            "SELECT 'reused',project_id,creator,kind,'reused','reused','{}','running',?,created,updated FROM jobs WHERE id='job'",
            (encode(dict(reused_engine_request_id='original-request')),))
        db.execute("UPDATE jobs SET engine_run_id='run',attempt=1 WHERE id='reused'")

    manifest=prepare_dataset(store,'data')
    assert [Path(entry['selection_root']) for entry in manifest['entries']]==[mount/selection]
    payload=dict(trace_url=source.as_uri())
    viewer=prefix+viewer_path
    for job_id in ('job','reused'):
        enabled,project=report_projection(store,job_id)
        assert enabled
        assert project(payload)['trace_url']==viewer

    from perfsage.vnext import frame_explanation_assets,report
    monkeypatch.setattr(frame_explanation_assets,'prepare',lambda *args,**kwargs:None)
    def render(_source,*,projection,**kwargs):
        yield '<html>'+projection(payload)['trace_url']+'</html>'
    monkeypatch.setattr(report,'render_saved_chunks',render)
    original=Path(result['artifacts']['report.html'])
    original_html=original.read_text(encoding='utf-8')
    assert publish_job(store,'reused',result,attempt=1)
    with store.db() as db:
        copied=Path(db.execute("SELECT path FROM artifacts WHERE job_id='reused' AND name='report.html'").fetchone()[0])
    assert copied!=original
    assert viewer in copied.read_text(encoding='utf-8')
    assert original.read_text(encoding='utf-8')==original_html


def test_online_and_download_html_share_the_link_projection(service,monkeypatch):
    store,result=registered(service)
    from perfsage.vnext import report,frame_explanation_assets
    monkeypatch.setattr(frame_explanation_assets,'prepare',lambda source,**kwargs:None)
    observed=[]
    def render(source,*,projection,**kwargs):
        data=projection(dict(trace_url='https://files.example/excel.sys?a=1&b=2',local_trace='F:/private/file.sys',
                             baseline_traces=[dict(trace_url='https://files.example/'+name) for name in ('one','two')]))
        observed.append(data)
        yield '<html>'+data['trace_url']+'</html>'
    monkeypatch.setattr(report,'render_saved_chunks',render)
    with store.db(write=True) as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES('trace-open-url-prefix',?)",(encode(PREFIX),))
    publish_job(store,'job',result,attempt=1)
    with store.db() as db:
        artifact=db.execute("SELECT id FROM artifacts WHERE name='report.html'").fetchone()[0]
    client=service[1];url='/api/workbench/v1/artifacts/'+artifact
    online=client.get(url+'/online');download=client.get(url+'/download')
    assert online.status_code==download.status_code==200
    assert online.text==download.text=='<html>'+PREFIX+'https://files.example/excel.sys?a=1&b=2</html>'
    assert 'attachment' in download.headers['content-disposition']
    assert 'sandbox allow-scripts' in online.headers['content-security-policy']
    assert all(row['local_trace']=='' for row in observed)
    assert len(observed)==1  # The online response reuses the sealed projection.
    assert [item['trace_url'] for item in observed[0]['baseline_traces']]==[
        PREFIX+'https://files.example/'+name for name in ('one','two')]
    from pathlib import Path
    assert Path(result['artifacts']['report.html']).read_text(encoding='utf-8')==download.text
    from perfsage.workbench import trace_links,report_index
    def unexpected(*args,**kwargs):raise AssertionError('download must only read the published HTML')
    monkeypatch.setattr(report,'render_saved_chunks',unexpected)
    monkeypatch.setattr(trace_links,'report_projection',unexpected)
    Path(result['artifacts']['analysis.json']).unlink()
    again=client.get(url+'/download',headers={'Range':'bytes=0-15'})
    assert again.status_code==206
    assert again.content==download.content[:16]
    with store.db() as db:
        paths={r['name']:Path(r['path']) for r in db.execute("SELECT name,path FROM artifacts WHERE job_id='job'")}
        receipt=json.loads(db.execute('SELECT identities FROM report_indexes').fetchone()[0])
    assert receipt['report.html']==report_index.file_identity(paths['report.html'])


@pytest.mark.parametrize('direct',[{},dict(base_url='https://download-proxy.example/root/')])
@pytest.mark.parametrize('filename,locator,viewer_locator',[
    ('original.sys',r'\\server\share\case 123\hitrace\original.sys',r'\\server\share\case 123\hitrace\original.sys'),
    ('original.sys','obs://traces/case 123/a#b%20c&+.sys','obs://traces/case%20123/a%23b%20c%26%2B.sys'),
    ('original.zip','obs://traces/case 123/original.sys','obs://traces/case%20123/original.sys'),
])
def test_version_viewer_prefers_original_path_without_using_download_proxy(service,tmp_path,direct,filename,locator,viewer_locator):
    store,_=registered(service);project=service[3]
    key=encode(['selection','v'])
    file_path=f'capture/case/{filename}'
    frozen=dict(version_groups=[dict(selection_id='selection',items=[dict(id='v',kind='trace',
        file_path=file_path,trace_path=locator)])],version_completed={key:'version'})
    with store.db(write=True) as db:
        creator=db.execute("SELECT creator FROM jobs WHERE id='job'").fetchone()[0]
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',
                   ('data',project['id'],creator,'ready',encode(frozen),time.time()))
        db.execute("INSERT OR REPLACE INTO settings VALUES('version-provider',?)",(encode(dict(download=direct)),))
        db.execute("INSERT OR REPLACE INTO settings VALUES('trace-open-url-prefix',?)",(encode(PREFIX),))
    local=tmp_path/'local-cache.sys'
    save_download_links(store,dict(id='job',project_id=project['id']),dict(dataset_ids=['data']),
                        [dict(asset_id='version',path=str(local),name='local-cache.sys')],
                        [dict(path=str(tmp_path/'planned.sys'),acquisition_ref=encode(['data',key]))])
    result=report_projection(store,'job')[1](dict(trace_url=local.as_uri(),
        baseline_trace_url=str(local),base_trace_url=(tmp_path/'planned.sys').as_uri()))
    assert set(result.values())=={PREFIX+viewer_locator}

    if direct:
        with store.db(write=True) as db:
            db.execute("UPDATE jobs SET request=? WHERE id='job'",(encode(dict(dataset_ids=['data'])),))
            db.execute("INSERT OR REPLACE INTO settings VALUES('trace-download-links:job',?)",
                       (encode({local.as_uri():path_download_url(direct,file_path)}),))
        # A previously published report upgrades at read time; no transfer or analysis.
        assert report_projection(store,'job')[1](dict(trace_url=local.as_uri()))['trace_url']==PREFIX+viewer_locator
