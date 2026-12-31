"""Cross-runtime grouping through the native catalogue and saved report."""
import json
import re
from contextlib import nullcontext
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext import window_tasks
from perfsage.vnext.native_execution import _request
from perfsage.vnext.result_store import ResultReader
from test_native_parallel_1_sources_scopes import _config, _source


def trace(path, lanes, *, host=False, atrace=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ['capturing trace... done\nTRACE:\n# tracer: nop\n'] if atrace else []
    if host:
        # No RS composition or Harmony callback is needed to recognize this host.
        lines += ['render_service-900 (900) [000] .... 0.700000000: print: B|900|work\n',
                  'render_service-900 (900) [000] .... 0.800000000: print: E\n']
    for i, (app, family, n) in enumerate(lanes):
        tid = (i + 1) * 100
        for j in range(max(1, n)):
            start = 1 + i + .2 * j
            duration = .08 if n else .008
            callback = (f'H:ReceiveVsync name:WM_Window vsyncId:{j+1}' if family == 'harmony'
                        else f'Choreographer#doFrame {j+1}')
            radar = ('H:JANK_FRAME_UNFILTERED: skipppedFrameTime=150(ms), windowName=app0, filterType=0'
                     if family == 'harmony' else 'jank_event_sync: jank_frames=8')
            events = [(0, callback), (.001, f'frameTimelineInfo(frameNumber={j+1}, vsyncId={j+1})'), (.002, None)]
            if n:
                events += [(.04, radar), (.042, None)]
            for offset, name in events + [(duration, None)]:
                buf = f'B|{tid}|{name}' if name else 'E'
                lines.append(f'{app}-{tid} ({tid}) [000] .... {start+offset:.9f}: print: {buf}\n')
    path.write_text(''.join(lines), encoding='utf8')
    return str(path)


@pytest.mark.parametrize('atrace,manual,expected', [(True,False,'aosp'),(False,False,'guest'),(True,True,'guest')])
def test_guest_single_capture_keeps_selection_without_host_evidence(tmp_path, atrace, manual, expected):
    path = trace(tmp_path/'one.ftrace', [('com.example.app','aosp',2)], atrace=atrace)
    source = _source('one', path, platform='all')
    config = dict(_config(), frame_platform='guest')
    if manual:
        config['frame_platform_by_side'] = dict(target='guest', baseline='aosp')
    manifest = dict(run_id='one',config=config,sources=[source],metrics=[],local_scopes=[])
    request = _request(manifest,'one','fp',native_unit.implementation_identity())
    request.update(input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))],frame_fact_window_ms=200,
                   final_frame_results=True,frame_cards_only=True,output_profile='report')
    analysis = native_unit.execute(request)['analysis']
    assert analysis['sources'][0]['analysis_platform'] == expected


@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('mode', ['jank_event_sync', 'frame_duration', 'frame_interval'])
def test_guest_selection_detects_android_without_admitting_harmony(tmp_path, mode, reverse):
    host = trace(tmp_path/'h/open_01/hitrace/h.ftrace',
                 [('com.photo.app','harmony',3), ('com.app.two','guest',2)], host=True, atrace=True)
    android = trace(tmp_path/'a/open_01/hitrace/a.ftrace', [('com.app.two','aosp',3)])
    target, baseline = (android, host) if reverse else (host, android)
    expected = dict(target='aosp', baseline='guest') if reverse else dict(target='guest', baseline='aosp')
    config = dict(_config(mode), frame_platform='guest', analysis_intensity='low')
    workspace = tmp_path/'workspace'
    task = window_tasks.submit_trace_task(workspace,'guest',[target],baseline=[baseline],configuration=config)
    result = window_tasks.execute_window_task(workspace,task['run_id'],execution_workers=1)
    assert result['status']=='completed'
    reader = ResultReader(Path(result['artifacts']['analysis.json']))
    analysis = reader.read(('sources','overview','platform_reports'))
    assert {s['side']:s['analysis_platform'] for s in analysis['sources']} == expected
    assert not analysis.get('platform_reports')
    html = Path(result['artifacts']['report.html']).read_text('utf8')
    assert '安卓为基线版本' not in html and '安卓为目标版本' not in html
    assert '查看应用和用例对应关系' not in html
    assert {g['android_side'] for g in analysis['overview']['android_comparison_groups']} == {
        'target' if reverse else 'baseline'}
    totals = analysis['overview']['version_comparison']
    offset = int(mode=='frame_interval')
    counts = (2-offset,3-offset)
    assert (totals['target_frame_count'], totals['baseline_frame_count']) == (counts[::-1] if reverse else counts)
    assert totals['frame_count_delta'] == (1 if reverse else -1)
    rows = [r for r in reader.iter_findings() if r['metric_kind']=='jank']
    assert {r['side'] for r in rows} == set(expected)
    for row in rows:
        assert row['scope']['application_environment'] == expected[row['side']]
        if row.get('frame_card'):
            assert row['frame_card']['target']['application_environment'] == expected[row['side']]


@pytest.mark.parametrize('host', [True,False])
def test_guest_selection_does_not_assume_the_other_side_is_different(tmp_path, host):
    sources = []
    for side in ('target','baseline'):
        path = trace(tmp_path/f'{side}.ftrace', [('com.example.app','aosp',2)], host=host)
        sources.append(_source(side, path, side=side, platform='all'))
    manifest = dict(run_id='same',config=dict(_config(),frame_platform='guest'),
                    sources=sources,metrics=[],local_scopes=[])
    request = _request(manifest,'same','fp',native_unit.implementation_identity())
    request['input_assets'] = [dict(s,cache_directory=str(tmp_path/'facts'/s['side'])) for s in sources]
    analysis = native_unit.execute(request)['analysis']
    assert {s['analysis_platform'] for s in analysis['sources']} == {'guest' if host else 'aosp'}
    assert not analysis.get('android_comparison_groups')


@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('mode', ['jank_event_sync', 'frame_duration', 'frame_interval'])
def test_mixed_host_and_android_published_by_application_and_case(tmp_path, mode, reverse):
    host = [trace(tmp_path/'h/open_01/hitrace/h.ftrace',
                  [('com.app.one','harmony',3),('com.app.two','guest',2)], host=True),
            trace(tmp_path/'h/read_01/hitrace/g.ftrace',[('com.app.one','guest',2)], host=True)]
    android = [trace(tmp_path/'a/open_01/hitrace/a.ftrace',
                     [('com.app.one','aosp',2),('com.app.two','aosp',3)], atrace=True),
               trace(tmp_path/'a/read_01/hitrace/b.ftrace',[('com.app.one','aosp',2)])]
    target, baseline = (android,host) if reverse else (host,android)
    config = dict(_config(mode),frame_platform='auto',analysis_intensity='low')
    workspace = tmp_path/'workspace'
    task = window_tasks.submit_trace_task(workspace,'mixed',target,baseline=baseline,configuration=config)
    result = window_tasks.execute_window_task(workspace,task['run_id'],execution_workers=1)
    assert result['status']=='completed'
    reader=ResultReader(Path(result['artifacts']['analysis.json']))
    analysis=reader.read(('platform_reports','sources','overview'))
    assert {s['application_platform_detection']['selected'] for s in analysis['sources']}=={'all','guest','aosp'}
    per_lane = int(mode=='frame_interval')
    expected={'harmony':(3-per_lane,2-per_lane),'guest':(4-2*per_lane,5-2*per_lane)}
    if reverse:
        expected={key:pair[::-1] for key,pair in expected.items()}
    html=Path(result['artifacts']['report.html']).read_text('utf8')
    assert '安卓为基线版本' not in html and '安卓为目标版本' not in html
    assert '查看应用和用例对应关系' not in html
    payloads={key:json.loads(value) for key,value in re.findall(
        r'<template data-platform-report="([^"]+)">.*?<script type="application/json" data-platform-payload>(.*?)</script>',
        html,re.S)}
    assert set(analysis['platform_reports'])==set(payloads)==set(expected)
    for key,(t,b) in expected.items():
        for page in (analysis['platform_reports'][key],payloads[key]):
            totals=page['overview']['version_comparison']
            assert (totals['target_frame_count'],totals['baseline_frame_count'],totals['frame_count_delta'])==(t,b,t-b)
    assert payloads['harmony']['frame']['overview']['matched_frame_count']==0
    for row in reader.iter_findings():
        if row['side']==('target' if reverse else 'baseline') and row['metric_kind']=='jank':
            assert row['scope']['application_environment']=='aosp'
            if row.get('frame_card'):
                assert row['frame_card']['target']['application_environment']=='aosp'


@pytest.mark.parametrize('selection', ['guest','auto'])
@pytest.mark.parametrize('reverse',[False,True])
def test_unmatched_android_stays_visible_without_a_regression(tmp_path,reverse,selection):
    host=trace(tmp_path/'h/open_01/hitrace/h.ftrace',
               [('com.photo.app','harmony',1),('com.short.video','guest',1)],host=True)
    android=trace(tmp_path/'a/open_01/hitrace/a.ftrace',[('com.music.app','aosp',2)])
    target,baseline=(android,host) if reverse else (host,android)
    workspace=tmp_path/'workspace'
    task=window_tasks.submit_trace_task(workspace,'foreign',[target],baseline=[baseline],
        configuration=dict(_config(),frame_platform=selection,analysis_intensity='low'))
    result=window_tasks.execute_window_task(workspace,task['run_id'],execution_workers=1)
    assert result['status']=='completed'
    reader=ResultReader(Path(result['artifacts']['analysis.json']))
    analysis=reader.read(('platform_reports','overview'))
    if selection=='guest':
        overview=analysis['overview']
        version=overview['version_comparison']
        assert (version['target_frame_count'],version['baseline_frame_count'])==((2,1) if reverse else (1,2))
        assert version['frame_count_delta'] is version['frame_count_delta_ratio'] is None
        assert not version['count_comparison_available'] and not overview['operation_comparison']['rows']
        assert {g['status'] for g in overview['android_comparison_groups']}=={'missing_android','missing_host_application'}
        return
    pages=analysis['platform_reports']
    assert set(pages)=={'unassigned','harmony','guest'}
    for name,n in [('harmony',1),('guest',1),('unassigned',2)]:
        overview=pages[name]['overview']
        version=overview['version_comparison']
        expected=(n,0) if reverse==(name=='unassigned') else (0,n)
        assert (version['target_frame_count'],version['baseline_frame_count'])==expected
        assert version['unpaired_side']==('baseline' if expected[0] else 'target')
        assert version['frame_count_delta'] is version['frame_count_delta_ratio'] is None
        assert not version['count_comparison_available'] and not overview['operation_comparison']['rows']
    html=Path(result['artifacts']['report.html']).read_text('utf8')
    assert '安卓 · 未对应' in html and '查看应用和用例对应关系' in html


@pytest.mark.parametrize('reverse',[False,True])
def test_other_executions_are_not_added_to_the_matched_application(tmp_path,reverse):
    host=[trace(tmp_path/f'h/open_{execution}/hitrace/h.ftrace',[('com.photo.app','harmony',1)],host=True)
          for execution in ('01','02')]
    android=[trace(tmp_path/f'a/open_{execution}/hitrace/a.ftrace',[('com.photo.app','aosp',1)])
             for execution in ('01','03')]
    target,baseline=(android,host) if reverse else (host,android)
    workspace=tmp_path/'workspace'
    task=window_tasks.submit_trace_task(workspace,'different-executions',target,baseline=baseline,
        configuration=dict(_config(),frame_platform='auto',analysis_intensity='low'))
    result=window_tasks.execute_window_task(workspace,task['run_id'],execution_workers=1)
    assert result['status']=='completed'
    pages=ResultReader(Path(result['artifacts']['analysis.json'])).read(('platform_reports',))['platform_reports']
    assert set(pages)=={'harmony','unassigned'}
    assert [(r['test_case_execution_id'],r['status']) for r in
            pages['unassigned']['overview']['android_comparison_groups']]==[('03','missing_execution')]
    overview=pages['harmony']['overview']
    assert {r['test_case_execution_id']:r['status'] for r in
            overview['android_comparison_groups']}=={'01':'paired','02':'missing_execution'}
    assert overview['version_comparison']['frame_count_delta'] is None


@pytest.mark.parametrize('window',[None,200])
@pytest.mark.parametrize('scenario',['normal','paired','ambiguous','different','wrong_step','wrong_action'])
def test_catalogue_routing_and_business_progress(tmp_path, window, scenario):
    app='com.app.one'
    lanes=[(app,'harmony',0 if scenario=='normal' else 2)]
    if scenario=='ambiguous':
        lanes.append((app,'guest',1))
    h=trace(tmp_path/'h.ftrace',lanes,host=True)
    a=trace(tmp_path/'a.ftrace',[('com.other.app' if scenario=='different' else app,'aosp',1)])
    sources=[_source('h',h,platform='all',execution_id='01'),
             _source('a',a,side='baseline',platform='all',execution_id='01')]
    scopes=[dict(source_id=s['source_id'],side=s['side'],application_name=app,
                 test_case_name=s['test_case_name'],test_case_execution_id='01',
                 operation_index=2 if i and scenario=='wrong_step' else 1,
                 operation_name='scroll' if i and scenario=='wrong_action' else 'open',
                 start_us=950000,end_us=2500000,time_domain='trace') for i,s in enumerate(sources)]
    config=dict(_config(),frame_platform='auto')
    manifest=dict(run_id='business',config=config,sources=sources,metrics=[],local_scopes=scopes)
    request=_request(manifest,'business','fp',native_unit.implementation_identity())
    request['input_assets']=[dict(s,cache_directory=str(tmp_path/'facts'/s['source_id'])) for s in sources]
    if window:request['frame_fact_window_ms']=window
    result=native_unit.execute(request)['analysis']
    expected='unassigned' if scenario in ('ambiguous','different') else 'harmony'
    prior=[m for m in result['metrics'] if m.get('side')=='baseline' and m['metric_kind']=='jank']
    assert [m['scope']['report_platform'] for m in prior]==[expected]
    if window:
        assert [r['report_platform'] for r in result['frame_count_summary'] if r['side']=='baseline']==[expected]
    if expected=='harmony':
        profiles=result['operation_frame_profiles']
        assert len(profiles)==2
        assert {r['business_correspondence'] for r in profiles}=={
            'same_execution_step_and_action' if scenario in ('normal','paired') else 'unconfirmed'}
        assert not any((f.get('comparison') or {}).get('baseline_observation_ids') for f in result['findings'])
        assert not any((f.get('frame_attribution_difference') or {}).get('status')=='new_frame'
                       for f in result['findings'])


@pytest.mark.parametrize('reverse',[False,True])
def test_only_corresponding_occurrences_of_a_repeated_action_are_compared(tmp_path,reverse):
    from perfsage.vnext import completed_frames
    from perfsage.vnext.frame_card_records import prepare
    from perfsage.vnext.frame_card_report import compose

    app='com.lab.reader'
    paths=[trace(tmp_path/'h.ftrace',[(app,'harmony',2)],host=True),
           trace(tmp_path/'a.ftrace',[(app,'aosp',2)])]
    if reverse:paths.reverse()
    sources=[_source(side,path,side=side,platform='all',execution_id='01')
             for side,path in zip(('target','baseline'),paths)]
    # The second 'open' takes place at different test steps, despite
    # identical callback timing and the same application and action.
    operations=[dict(source_id=s['source_id'],side=s['side'],application_name=app,
        test_case_name=s['test_case_name'],test_case_execution_id='01',
        operation_index=index,operation_name='open',start_us=start,
        end_us=start+150000,time_domain='trace')
        for i,s in enumerate(sources) for index,start in [(1,950000),(2+i,1150000)]]
    manifest=dict(run_id='steps',config=dict(_config(),frame_platform='auto'),sources=sources,
                  metrics=[],local_scopes=operations,comparison_context={})
    request=_request(manifest,'steps','step-fp',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,frame_fact_window_ms=200,
        input_assets=[dict(s,cache_directory=str(tmp_path/'facts'/s['source_id'])) for s in sources])
    outcome=prepare(native_unit.execute(request),request['manifest'])
    ref=completed_frames.save(tmp_path,request,outcome,nullcontext,lambda:False)
    report=compose(request['manifest'],[ref],'step-fp',request['implementation'],cancelled=lambda:False)
    try:
        page=report['platform_reports']['harmony']
        overview=page['overview']
        assert [p['operation_index'] for p in overview['business_step_pairs']]==['1']
        assert page['frame_page_overview']['matched_frame_count']==0
        assert overview['version_comparison']['target_frame_count']==2
        assert overview['version_comparison']['baseline_frame_count']==2
        assert {(r['scope']['application'],str(r['scope']['test_case_execution_id']),str(r['scope']['operation_index']))
                for r in report['findings'].summary_records(platform='harmony')}=={(app,'01',i) for i in ('1','2','3')}
        assert [(r['atom_scene_operation'],r['target_count'],r['baseline_count'])
                for r in overview['operation_comparison']['rows']]==[('open',1,1)]
        assert not overview['operation_comparison']['count_comparison_available']
    finally:
        report['findings'].close()
