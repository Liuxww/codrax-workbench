import pytest

from perfsage.vnext.platform_scope import source_platform, select_platform_metrics, validate_side_platforms






def test_cross_platform_selection_is_source_local():
    config={'frame_platform_by_side':{'target':'guest','baseline':'aosp'}}
    sources=[{'source_id':'t','side':'target'},{'source_id':'b','side':'baseline'}]
    platforms={s['source_id']:source_platform(config,s) for s in sources}
    rows=[dict(source_id=s,metric_kind='jank',scope=dict(platform=p,application='test.app'))
          for s in ('t','b') for p in ('aosp','harmony')]
    kept,summary=select_platform_metrics(rows,source_platforms=platforms)
    assert len(kept)==2 and all(r['scope']['platform']=='aosp' for r in kept)
    assert summary['t']['selected_platform']=='guest'
    assert summary['b']['selected_platform']=='aosp'
    with pytest.raises(ValueError):validate_side_platforms({'target':'guest'})
    with pytest.raises(ValueError):validate_side_platforms({'target':'guest','baseline':'other'})


def test_natural_language_cross_platform_draft_order():
    from perfsage.workbench.assistant import requested_frame_platform, requested_side_platforms, validate_plan
    assert requested_side_platforms('对比卓易通和安卓应用的丢帧')==dict(target='guest',baseline='aosp')
    assert requested_side_platforms('比较AOSP和卓易通应用')==dict(target='aosp',baseline='guest')
    assert requested_side_platforms('对比卓易通（鸿蒙宿主）和安卓应用')==dict(target='guest',baseline='aosp')
    assert requested_side_platforms('卓易通应用丢帧分析') is None
    assert requested_frame_platform('丢帧分析，自动识别鸿蒙应用和卓易通应用') == 'auto'
    assert requested_frame_platform('丢帧分析，自动识别应用平台') == 'auto'
    assert requested_frame_platform('卓易通应用丢帧分析') == 'guest'
    draft = validate_plan({'action': 'submit_analysis'}, '丢帧分析，自动识别应用平台', {})
    assert draft['parameters']['frame_platform'] == 'auto'


@pytest.mark.parametrize('message', [
    '对比丢帧，目标版本是鸿蒙+卓易通应用，基线是安卓应用',
    '对比丢帧，目标版本是鸿蒙帧+卓易通帧，基线是安卓',
    '鸿蒙对比安卓，分析丢帧',
    '安卓对比鸿蒙，分析丢帧',
    '对比丢帧，目标是安卓应用，基线版本是卓易通和鸿蒙原生应用',
    '对比鸿蒙原生应用和卓易通应用与安卓基线的丢帧',
    '自动识别应用平台，对比卓易通和安卓应用的丢帧',
    '自动识别应用平台，对比这两份 Trace 的卓易通与安卓丢帧问题。',
])
def test_automatic_comparison_does_not_force_guest_side(message):
    from perfsage.workbench.assistant import plan, validate_plan

    edit = plan({},message,context=dict(semantic_intent=dict(intent='operation',draft_action='edit')))
    suggested = validate_plan(dict(action='submit_analysis',parameters=dict(
        frame_platform_by_side=dict(target='guest',baseline='aosp'))),message)
    for draft in (edit['plan'], suggested):
        assert draft['parameters']['frame_platform']=='auto'
        assert 'frame_platform_by_side' not in draft['parameters']
        assert 'application_name' not in draft['parameters']


@pytest.mark.parametrize('capture_kind, applications, expected', [
    ('sys', ('guest',), {'com.guest.app': 'guest'}),
    ('sys', ('harmony',), {'com.harmony.app': 'harmony'}),
    ('sys', ('guest', 'harmony'), {'com.guest.app': 'guest', 'com.harmony.app': 'harmony'}),
    ('text', ('guest', 'harmony'), {'com.guest.app': 'guest', 'com.harmony.app': 'harmony'}),
    ('text', ('sceneboard',), {'ohos.sceneboard': 'harmony'}),
    ('text', ('guest',), {'com.guest.app': 'unknown'}),
    ('hitrace', ('guest',), {'com.guest.app': 'guest'}),
    ('android', ('guest',), {'com.guest.app': 'aosp'}),
])
def test_native_auto_application_platform(tmp_path, capture_kind, applications, expected):
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from test_native_parallel_1_sources_scopes import _config, _source
    from test_sys_native_facts import capture

    names = {100: 'com.guest.app', 200: 'com.harmony.app', 300: 'ohos.sceneboard'}
    markers = {
        'guest': (100, 'Choreographer#doFrame 1'),
        'harmony': (200, 'H:ReceiveVsync name:WM_Window vsyncId:2'),
        'sceneboard': (300, 'H:ReceiveVsync name:WM_Window vsyncId:3'),
    }
    events = []
    for offset, application in enumerate(applications):
        pid, marker = markers[application]
        start = 1_000_000_000 + offset * 100_000_000
        radar = ('jank_event_sync: jank_frames=8' if application == 'guest' else
                 'H:JANK_FRAME_UNFILTERED: skipppedFrameTime=150(ms), windowName=app0, filterType=0')
        events.extend([(start, 'print', pid, {'buf': f'B|{pid}|{marker}'}),
                       (start + 40_000_000, 'print', pid, {'buf': f'B|{pid}|{radar}'}),
                       (start + 41_000_000, 'print', pid, {'buf': f'E|{pid}'}),
                       (start + 70_000_000, 'print', pid, {'buf': f'E|{pid}'})])
    if capture_kind == 'sys':
        path = capture(tmp_path / 'apps.sys', events, names=names, processes={tid: tid for tid in names})
    else:
        path = tmp_path / 'apps.ftrace'
        host = ('render_service-900 (900) [000] .... 0.300000000: print: B|900|H:RSMainThread::DoComposition\n'
                'render_service-900 (900) [000] .... 0.310000000: print: E|900\n'
                if capture_kind == 'hitrace' else '')
        path.write_text(host + ''.join(f"{names[tid]}-{tid} ({tid}) [000] .... "
            f"{stamp / 1e9:.9f}: print: {fields['buf']}\n" for stamp, _, tid, fields in events),
            encoding='utf-8')
    source = _source('apps', path, platform='aosp' if capture_kind == 'android' else 'all',
                     format='openharmony_sys' if capture_kind == 'sys' else 'text_ftrace')
    config = _config()
    config['frame_platform'] = 'auto'
    manifest = dict(run_id='app-platform', config=config, sources=[source], metrics=[], local_scopes=[])
    request = _request(manifest, 'app-platform', 'fp', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    result = native_unit.execute(request)
    actual = {row['scope']['application']: row['scope']['application_environment']
              for row in result['analysis']['findings'] if row.get('metric_kind') == 'jank'}
    assert actual == expected
    if applications == ('sceneboard',):
        assert result['analysis']['sources'][0]['application_platform_detection']['selected'] == 'harmony'
    assert {row['scope']['application']:row['scope']['report_platform']
            for row in result['analysis']['findings'] if row.get('metric_kind')=='jank'} == {
        app:'harmony' if environment=='harmony' else 'guest' for app,environment in expected.items()}
    if capture_kind == 'hitrace' or (capture_kind == 'text' and applications == ('guest', 'harmony')):
        request.update(frame_fact_window_ms=200)
        windowed = native_unit.execute(request)['analysis']
        source = windowed['sources'][0]
        assert source['application_platform_detection']['selected'] == ('guest' if capture_kind == 'hitrace' else 'all')
        assert source['priority_semantics'] == 'higher_number_is_higher'
        assert {row['application_environment'] for row in windowed['frame_count_summary']} == set(expected.values())
    if capture_kind == 'sys' and applications == ('guest', 'harmony'):
        from perfsage.vnext.legacy_report_adapter import _aggregate_applications
        report = _aggregate_applications(result['analysis']['metrics'],
                                         result['analysis']['findings'], 'jank', {})
        assert {row['app_name'] for row in report} == {
            '卓易通应用 · com.guest.app', '鸿蒙应用 · com.harmony.app'}
        windows = [dict(row=2, source_id='apps', application_name='com.guest.app', start_ms=2000, end_ms=2075),
                   dict(row=3, source_id='apps', application_name='com.harmony.app', start_ms=2100, end_ms=2170)]
        fence_request = _request(manifest, 'app-platform-window', 'fp', native_unit.implementation_identity(),
                                 kind='fence-gap', rows=windows)
        fence_request['input_assets'] = request['input_assets']
        resolved = native_unit.execute(fence_request)['analysis']['window_calculations']
        assert [row['frame_decision']['application_environment'] for row in resolved] == ['guest', 'harmony']
        radar_config = _config('jank_event_sync')
        radar_config['frame_platform'] = 'auto'
        radar_request = _request(dict(manifest, config=radar_config), 'app-platform-radar', 'fp',
                                 native_unit.implementation_identity())
        radar_request['input_assets'] = request['input_assets']
        radar = native_unit.execute(radar_request)['analysis']['metrics']
        assert {row['scope']['application_environment'] for row in radar} == {'guest', 'harmony'}
    if capture_kind == 'text' and applications == ('guest', 'harmony'):
        from pathlib import Path
        from perfsage.vnext import window_tasks
        workspace = tmp_path / 'workspace'
        config['analysis_intensity'] = 'low'
        config['jank_detection']['mode'] = 'jank_event_sync'
        task = window_tasks.submit_trace_task(workspace, 'app-platform-report', [str(path)], configuration=config)
        published = window_tasks.execute_window_task(workspace, task['run_id'], execution_workers=1)
        assert published['status'] == 'completed'
        report = Path(published['artifacts']['report.html']).read_text(encoding='utf-8')
        import json
        import re
        payloads={key:json.loads(payload) for key,payload in re.findall(
            r'<template data-platform-report="([^"]+)">.*?<script type="application/json" data-platform-payload>(.*?)</script>',
            report,re.S)}
        assert set(payloads)=={'harmony','guest'}
        for key,app in [('guest','com.guest.app'),('harmony','com.harmony.app')]:
            data=payloads[key]
            assert data['overview']['version_comparison']['target_frame_count']==1
            assert [row['app_name'] for row in data['overview']['application_distribution']]==[app]
            assert [card['app_name'] for card in data['frame']['items']]==[app]
        assert report.count('class="brand-mark"')==1


@pytest.mark.parametrize('mode', ['frame_duration', 'jank_event_sync', 'frame_interval'])
def test_auto_keeps_sceneboard_and_render_service_frames(tmp_path, mode):
    from collections import Counter
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from test_native_parallel_1_sources_scopes import _config, _source
    from test_sys_native_facts import capture

    names = {100:'com.example.app', 101:'android.anim', 102:'ll.splashscreen', 103:'Animator-Render',
             200:'render_service', 300:'ohos.sceneboard', 400:'system_server', 401:'looks.like.app',
             500:'shell_assistant',600:'com.rs.lookalike',700:'x.sceneboard',800:'com.launcher'}
    processes = {tid:tid for tid in names}
    processes.update({101:100,102:100,103:100,401:400})
    harmony_threads = {200,300,401,500,600,700,800}
    events = []
    for tid in names:
        for frame_id, start in [(1,1_000_000_000),(2,1_200_000_000)]:
            harmony = tid in harmony_threads
            receiver = 'rs' if tid in (200,600) else 'WM_Window'
            marker = (f'H:ReceiveVsync name:{receiver} now:{start} vsyncId:{frame_id}' if harmony
                      else f'Choreographer#doFrame {frame_id}')
            radar = ('H:JANK_FRAME_UNFILTERED: skipppedFrameTime=150(ms), windowName=app0, filterType=0'
                     if harmony else 'jank_event_sync: jank_frames=8')
            events.append((start,'print',tid,{'buf':f'B|{processes[tid]}|{marker}'}))
            if tid==200:
                events.extend([(start+1_000_000,'print',tid,{'buf':'B|200|H:RSMainThread::DoComposition'}),
                               (start+39_000_000,'print',tid,{'buf':'E'})])
            if not harmony:
                events.extend([(start+1_000_000,'print',tid,{'buf':f'B|{processes[tid]}|frameTimelineInfo(frameNumber={frame_id}, vsyncId={frame_id})'}),
                               (start+2_000_000,'print',tid,{'buf':'E'})])
            events.extend([(start+40_000_000,'print',tid,{'buf':f'B|{processes[tid]}|{radar}'}),
                           (start+41_000_000,'print',tid,{'buf':'E'}),
                           (start+(70_000_000 if harmony else 90_000_000),'print',tid,{'buf':'E'})])
    path=capture(tmp_path/'filter.sys', sorted(events,key=lambda event:event[0]), names=names, processes=processes)
    source=_source('filter',path,platform='all',format='openharmony_sys')
    config=dict(_config(mode), frame_platform='auto')
    manifest=dict(run_id='filter',config=config,sources=[source],metrics=[],local_scopes=[])
    request=_request(manifest,'filter','fp',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    analysis=native_unit.execute(request)['analysis']
    count=1 if mode=='frame_interval' else 2
    assert analysis['detected_frame_counts_by_platform']=={'harmony':4,'guest':2}
    assert Counter((row['locations'][0]['thread_id'],row['scope']['report_platform'])
                   for row in analysis['metrics'] if row['metric_kind']=='jank') == {
                       (100,'guest'):count,(200,'harmony'):count,(300,'harmony'):count}
    if mode=='frame_duration':
        from pathlib import Path
        from perfsage.vnext import window_tasks
        from perfsage.vnext.result_store import ResultReader
        config['jank_detection']['frame_duration_ms']=80
        config['analysis_intensity']='low'
        workspace=tmp_path/'workspace'
        task=window_tasks.submit_trace_task(workspace,'filtered-tabs',[str(path)],configuration=config)
        done=window_tasks.execute_window_task(workspace,task['run_id'],execution_workers=1)
        assert done['status']=='completed'
        groups=ResultReader(Path(done['artifacts']['analysis.json'])).read(('platform_reports',))['platform_reports']
        assert {key:(report['detected_frame_count'],report['overview']['version_comparison']['target_frame_count'])
                for key,report in groups.items()}=={'harmony':(4,0),'guest':(2,2)}


def test_auto_frame_matching_stays_within_runtime_on_the_same_thread(tmp_path):
    from test_native_frame_matching_parity import _native, _trace

    target, baseline = tmp_path/'target.ftrace', tmp_path/'baseline.ftrace'
    _trace(target, [(10, 1., .08, ('BusinessPaint',))])
    _trace(baseline, [(20, 1., .08, ('BusinessPaint',))])
    baseline.write_text(baseline.read_text('utf8').replace(
        'Choreographer#doFrame 20', 'H:ReceiveVsync name:WM_Window vsyncId:20'), encoding='utf8')
    result = _native(tmp_path,target,baseline,raw=True,config_overrides={'frame_platform':'auto'})['analysis']
    findings = [row for row in result['findings'] if row.get('metric_kind')=='jank']
    # Android contributes to the corresponding Harmony app's count, while
    # the physical runtimes remain separate even at identical timestamps.
    assert {(row['side'],row['scope']['report_platform'],row['scope']['application_environment'])
            for row in findings} == {('target','harmony','aosp'),('baseline','harmony','harmony')}
    assert result['android_comparison_groups'][0]['android_side']=='target'
    assert all(not (row.get('comparison') or {}).get('baseline_observation_ids')
               for row in findings if row['side']=='target')


def test_native_auto_startup_uses_guest_focus_endpoint(tmp_path):
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from test_native_parallel_1_sources_scopes import _config, _source
    from test_sys_native_facts import capture

    events = []
    for start, marker in ((10, 'bindApplication'), (20, 'activityStart'), (30, 'activityResume'),
                          (60, 'MSG_WINDOW_FOCUS_CHANGED')):
        events.extend([(start, 'print', 100, {'buf': 'B|100|' + marker}),
                       (start + 1, 'print', 100, {'buf': 'E|100'})])
    path = capture(tmp_path / 'startup.sys', events, names={100: 'com.guest.app'}, processes={100: 100})
    source = _source('apps', path, platform='all', format='openharmony_sys')
    config = _config()
    config['frame_platform'] = 'auto'
    manifest = dict(run_id='auto-startup', config=config, sources=[source], metrics=[], local_scopes=[])
    request = _request(manifest, 'auto-startup', 'fp', native_unit.implementation_identity(), kind='startup')
    request.update(planning_mode='startup_ranges',
                   input_assets=[dict(source, cache_directory=str(tmp_path / 'facts'))])
    rows = native_unit.execute(request)['analysis']['startup_ranges']
    assert len(rows) == 1
    assert rows[0]['preanalysis']['first_frame_endpoint']['kind'] == 'application_window_focus'
    assert rows[0]['preanalysis']['application_environment'] == 'guest'


def test_native_auto_harmony_startup_from_lifecycle(tmp_path):
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from test_native_parallel_1_sources_scopes import FIXTURES, _config, _source

    path = tmp_path / 'startup.ftrace'
    original = (FIXTURES / 'startup-harmony.ftrace').read_text(encoding='utf-8')
    path.write_text(original.replace('JsUIAbility::', 'virtual void OHOS::AbilityRuntime::JsUIAbility::'),
                    encoding='utf-8')
    source = _source('apps', path, platform='all')
    config = _config()
    config['frame_platform'] = 'auto'
    manifest = dict(run_id='auto-harmony-startup', config=config, sources=[source], metrics=[], local_scopes=[])
    request = _request(manifest, 'auto-harmony-startup', 'fp', native_unit.implementation_identity(), kind='startup')
    request.update(planning_mode='startup_ranges',
                   input_assets=[dict(source, cache_directory=str(tmp_path / 'facts'))])
    result = native_unit.execute(request)
    assert result['analysis']['sources'][0]['application_platform_detection']['selected'] == 'harmony'
    assert result['analysis']['startup_ranges']
    assert all(row['preanalysis']['startup_platform'] == 'harmony'
               for row in result['analysis']['startup_ranges'])




