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
    assert requested_side_platforms('卓易通应用丢帧分析') is None
    assert requested_frame_platform('丢帧分析，自动识别鸿蒙应用和卓易通应用') == 'auto'
    assert requested_frame_platform('丢帧分析，自动识别应用平台') == 'auto'
    assert requested_frame_platform('卓易通应用丢帧分析') == 'guest'
    draft = validate_plan({'action': 'submit_analysis'}, '丢帧分析，自动识别应用平台', {})
    assert draft['parameters']['frame_platform'] == 'auto'


@pytest.mark.parametrize('capture_kind, applications, expected', [
    ('sys', ('guest',), {'com.guest.app': 'guest'}),
    ('sys', ('harmony',), {'com.harmony.app': 'harmony'}),
    ('sys', ('guest', 'harmony'), {'com.guest.app': 'guest', 'com.harmony.app': 'harmony'}),
    ('text', ('guest', 'harmony'), {'com.guest.app': 'guest', 'com.harmony.app': 'harmony'}),
    ('text', ('guest',), {'com.guest.app': 'unknown'}),
    ('hitrace', ('guest',), {'com.guest.app': 'guest'}),
    ('android', ('guest',), {'com.guest.app': 'aosp'}),
])
def test_native_auto_application_platform(tmp_path, capture_kind, applications, expected):
    from perfsage import native_unit
    from perfsage.vnext.native_execution import _request
    from test_native_parallel_1_sources_scopes import _config, _source
    from test_sys_native_facts import capture

    names = {100: 'com.guest.app', 200: 'com.harmony.app'}
    markers = {
        'guest': (100, 'Choreographer#doFrame 1'),
        'harmony': (200, 'H:ReceiveVsync name:WM_Window vsyncId:2'),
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
    if capture_kind == 'hitrace':
        request.update(frame_fact_window_ms=200)
        windowed = native_unit.execute(request)['analysis']
        assert windowed['sources'][0]['application_platform_detection']['selected'] == 'guest'
        assert windowed['frame_count_summary'][0]['application_environment'] == 'guest'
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
        assert '卓易通应用 · com.guest.app' in report
        assert '鸿蒙应用 · com.harmony.app' in report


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




