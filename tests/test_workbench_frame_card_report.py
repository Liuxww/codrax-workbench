"""Online and downloaded reports consume final cards without legacy replay."""
import base64
import gzip
import json
from pathlib import Path
import re
import time

import pytest

from test_workbench_app import service
from test_workbench_artifacts import registered
from perfsage.vnext.frame_card_records import SCHEMA
from perfsage.vnext.result_store import write_result
from perfsage.workbench.artifacts import publish_job
from perfsage.workbench.report_snapshots import prune_snapshots
from perfsage.workbench.storage import Store


@pytest.mark.parametrize('prefix',['','https://viewer.example/open?trace='])
def test_open_thumbnail_keeps_the_displayed_revision_during_publication(service,prefix,monkeypatch):
    store,status=registered(service)
    client=service[1]
    source=Path(status['artifacts']['analysis.json'])
    with store.db(write=True) as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES('trace-open-url-prefix',?)",(json.dumps(prefix),))

    def publish(label,final=False):
        card=dict(frame_key=label,app_name='app',test_scene_name='case',atom_scene_operation='op',
                  target=dict(function_name='draw',frame_duration_ms=60),
                  drawing_timeline=dict(series_id='op',positions=[1300000]),
                  trace_evidence=dict(target=dict(label=label,detail='x'*6000)))
        write_result(source,dict(frame_card_schema=SCHEMA,status='succeeded',
            report_layout=dict(pages=['overview','frame'],has_baseline=False,metric_kind='jank'),
            overview=dict(version_comparison=dict(target_frame_count=1,baseline_frame_count=0),
                          operation_comparison=dict(status='available',rows=[])),
            frame_page_overview=dict(target_frame_count=1),
            drawing_series=dict(op=dict(target='1300000,60000,1;',baseline='1200000,5000;',
                intervals=[dict(target=[[0,2000000,1,1,False]],baseline=[[0,2000000,1,0,False]])])),
            findings=[dict(observation_id=label,side='target',frame_card=card)]))
        assert publish_job(store,'job',status,attempt=1,progressive=True,
                           outcome_status='completed' if final else None)

    publish('preview')
    with store.db() as db:
        report,original=db.execute("SELECT id,path FROM artifacts WHERE name='report.html'").fetchone()
    url='/api/workbench/v1/artifacts/'+report+'/online?viewer=compact'

    def page(label):
        response=client.get(url)
        assert response.status_code==200
        data=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',response.text,re.S)[1])
        item=data['frame']['items'][0]
        assert item['frame_key']==label and item['drawing_timeline']['series_id']=='op'
        assert item['trace_evidence']['target']['_codrax_lazy_window']=='codrax-trace-window-0'
        return re.search(r"const token='([a-f0-9]{64})'",response.text)[1]

    first=page('preview')
    publish('updated',final=True)
    second=page('updated')
    assert first!=second
    # The dispatcher owns cleanup and has a different Store from the Web process.
    dispatcher=Store(store.root)
    with dispatcher.db() as db:
        prune_snapshots(dispatcher,db)
    assert Path(original).is_file()
    for view,label in [(first,'preview'),(second,'updated')]:
        response=client.get(url+'&view='+view+'&part=codrax-trace-window-0')
        assert response.status_code==200,response.text
        assert json.loads(gzip.decompress(base64.b64decode(response.content)))['label']==label
    old=url+'&view='+first+'&part=codrax-trace-window-0'
    assert client.get(old+'&app_platform=guest').status_code==409
    assert client.get(old.replace(first,'a'*64)).status_code==409
    with store.db(write=True) as db:
        db.execute("UPDATE settings SET value=? WHERE key='trace-open-url-prefix'",(json.dumps('https://new/'),))
    assert client.get(old).status_code==409
    with store.db(write=True) as db:
        db.execute("UPDATE settings SET value=? WHERE key='trace-open-url-prefix'",(json.dumps(prefix),))
    later=time.time()+31*60
    monkeypatch.setattr(time,'time',lambda:later)
    with dispatcher.db() as db:
        prune_snapshots(dispatcher,db)
    assert not Path(original).parent.exists()
    assert client.get(old).status_code==409


@pytest.mark.parametrize('prefix',['','https://viewer.example/open?trace='])
def test_online_final_cards_keep_counts_conclusions_and_link_projection(service,monkeypatch,prefix):
    store,status=registered(service)
    source=Path(status['artifacts']['analysis.json'])
    card=dict(frame_key='completed-frame',app_name='app',test_scene_name='case',
        atom_scene_operation='op',local_trace='F:/private/input.sys',
        target=dict(function_name='Choreographer#doFrame 42',frame_display_name='42',frame_duration_ms=40,root_cause='函数高负载',
            trace_url='https://files.example/trace.sys',analysis_results=[dict(
                root_cause='函数高负载',evidence='已保存的本帧证据',status='supported')]),
        baseline_match=dict(matched=False,not_applicable=True))
    value=dict(schema='perfsage-vnext-analysis/1',frame_card_schema=SCHEMA,status='succeeded',
        sources=[],report_layout=dict(pages=['overview','frame'],has_baseline=True,metric_kind='jank'),
        overview=dict(version_comparison=dict(target_frame_count=1,baseline_frame_count=2,
            frame_count_delta=-1,count_comparison_available=False),
            core_issues=[],root_cause_distribution=[],application_distribution=[],issue_list=[],
            agent_version_summary=dict(status='succeeded',html='<h1>STORED_VERSION_SUMMARY</h1>'),
            operation_comparison=dict(status='available',count_comparison_available=False,rows=[dict(
                app_name='app',test_scene_name='case',atom_scene_operation='op',target_count=1,baseline_count=0,
                frame_count_delta=1,agent_analysis=dict(status='succeeded',conclusion='summary not in table',
                    html='<h1>回答</h1><p>'+'完整操作分析'*400+'</p><p>OPERATION_ANSWER_TAIL</p>'))])),
        frame_page_overview=dict(target_frame_count=1,comparison_enabled=True,matched_frame_count=0,
            match_ratio=0,unmatched_frame_count=1,unmatched_ratio=100),
        baseline_frame_cards_available=True,
        findings=[dict(observation_id='completed-frame',side='target',frame_card=card),
            dict(observation_id='unpaired-baseline',side='baseline',metric_kind='jank',count=2,frame_card=dict(card,
                frame_key='unpaired-baseline',target=dict(card['target'],
                    trace_url='https://files.example/baseline.sys'))),
            dict(observation_id='paired-reference',side='baseline',metric_kind='jank_reference',count=1,
                frame_card=dict(card,frame_key='paired-reference'))])
    write_result(source,value)
    from perfsage.vnext.frame_card_report import render_chunks
    Path(status['artifacts']['report.html']).write_text(''.join(render_chunks(source)),encoding='utf8')
    # Downloads retain publication-time links. Online views use current settings.
    published_prefix='https://published.example/open?trace=' if prefix else ''
    with store.db(write=True) as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES('trace-open-url-prefix',?)",(json.dumps(published_prefix),))
    publish_job(store,'job',status,attempt=1)
    with store.db(write=True) as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES('trace-open-url-prefix',?)",(json.dumps(prefix),))
        identity=db.execute("SELECT id FROM artifacts WHERE name='report.html'").fetchone()[0]
    from perfsage.vnext import external_report,frame_explanation_assets
    def no_replay(*args,**kwargs):raise AssertionError('final cards must not enter legacy projection')
    for operation in ('online','download'):
        if operation=='download':monkeypatch.setattr(external_report,'project_report',no_replay)
        response=service[1].get('/api/workbench/v1/artifacts/'+identity+'/'+operation)
        assert response.status_code==200,response.text
        assert 'STORED_VERSION_SUMMARY' in response.text
        assert 'sandbox="allow-scripts"' in response.text
        assert 'id="operationAnalysisDialog"' in response.text and 'id="operationAnalysisAnswer"' in response.text
        data=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',response.text,re.S)[1])
        assert data['overview']['version_comparison']['target_frame_count']==1
        assert sum(row['baseline_count'] for row in data['overview']['root_cause_distribution'])==2
        assert data['overview']['operation_comparison']['rows'][0]['agent_analysis']['html'].endswith('<p>OPERATION_ANSWER_TAIL</p>')
        assert data['frame']['overview']['target_frame_count']==1
        assert len(data['frame']['items'])==1
        shown=data['frame']['items'][0]
        assert data['frame']['baseline_items_available'] is True
        assert len(data['frame']['baseline_items'])==1
        baseline=data['frame']['baseline_items'][0]
        assert baseline['frame_key']=='unpaired-baseline'
        assert baseline['frame_count']==2
        assert shown['target']['analysis_results'][0]['evidence']=='已保存的本帧证据'
        expected_prefix=prefix if operation=='online' else published_prefix
        assert shown['target']['trace_url']==expected_prefix+'https://files.example/trace.sys'
        assert baseline['target']['trace_url']==expected_prefix+'https://files.example/baseline.sys'
        if operation=='online' or published_prefix:
            assert shown['local_trace']==''
            assert baseline['local_trace']==''
    assert not frame_explanation_assets.asset_path(source).exists()


def test_fence_online_and_download_keep_saved_overview_summary(service):
    from perfsage.vnext.window_report import render_fence_window_report
    store,status=registered(service)
    value=dict(kind='fence-gap',status='succeeded',windows=[],trace_count=0,
        overview=dict(agent_version_summary=dict(status='succeeded',html='<h1>HTTP_FENCE_SUMMARY</h1>')))
    Path(status['artifacts']['analysis.json']).write_text(json.dumps(value),encoding='utf-8')
    Path(status['artifacts']['report.html']).write_text(render_fence_window_report(value),encoding='utf-8')
    with store.db(write=True) as db:db.execute("UPDATE jobs SET request=? WHERE id='job'",(json.dumps(dict(kind='fence-gap')),))
    publish_job(store,'job',status,attempt=1)
    with store.db() as db:identity=db.execute("SELECT id FROM artifacts WHERE name='report.html'").fetchone()[0]
    for operation in ('online','download'):
        response=service[1].get('/api/workbench/v1/artifacts/'+identity+'/'+operation)
        assert response.status_code==200,response.text
        assert 'HTTP_FENCE_SUMMARY' in response.text
        assert '窗口 Fence 丢帧总结' in response.text
        assert 'sandbox="allow-scripts"' in response.text
