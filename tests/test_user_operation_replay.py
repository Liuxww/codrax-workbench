"""Real native producer and checkpoint projection, with no secondary Trace read."""
import pytest

from perfsage.vnext.frame_card_records import prepare
from test_native_frame_matching_m02 import actual_m02_candidate, run_raw


@pytest.mark.parametrize('paired', [False, True])
def test_replay_preserves_callback_clock_and_operation_ownership(tmp_path, paired):
    frames = [(41, 1., .08, ('performResume:com.example.app.Home', 'RV Scroll')),
              (42, 1.1, .07, ('RV OnLayout', 'draw-VRI[Home]'))]
    populations = [('main', 'target', frames)]
    if paired:
        populations.append(('ref', 'baseline', [(21, 1., .01, ('RV Scroll',))]))
    outcome, manifest, _ = run_raw(tmp_path, populations, operations=True, frame_cards=True)
    records = prepare(outcome, manifest)['analysis']
    projections = records['user_operation_replays']
    assert {r['source_id'] for r in projections} == {p[0] for p in populations}
    assert len(projections) == len(populations)
    row = next(r for r in projections if r['side'] == 'target')
    assert row['platform'] == 'android'
    assert row['test_scene_name'] == 'case'
    assert row['atom_scene_operation'] == 'open'
    assert row['gestures'] == []
    assert [s.split(',')[0] for s in row['frames'].split(';') if s] == ['100000', '200000']
    assert {'performResume', 'scroll', 'list_layout', 'draw'} <= {e[1] for e in row['events']}
    assert all(e[2] == 'android' for e in row['events'])


def test_replay_only_accepts_named_cuj_and_discards_user_tags(tmp_path):
    frames = [(41, 1., .08, ('J<LAUNCHER_APP_LAUNCH_FROM_WIDGET::private>',
                              'J<NOTIFICATION_SHADE_QS_EXPAND_COLLAPSE>',
                              'J<NOTIFICATION_SHADE_EXPAND_COLLAPSE_EXTRA>',
                              'LauncherOverlayService', 'AppWidgetService', 'J<UNKNOWN>'))]
    outcome, manifest, _ = run_raw(tmp_path, [('main', 'target', frames)],
                                   operations=True, frame_cards=True)
    row, = prepare(outcome, manifest)['analysis']['user_operation_replays']
    assert [e[3]['scene'] for e in row['events'] if e[1] == 'system_interaction'] == [
        'LAUNCHER_APP_LAUNCH_FROM_WIDGET', 'NOTIFICATION_SHADE_QS_EXPAND_COLLAPSE']
    assert 'private' not in str(row)


def test_replay_systemui_async_track_does_not_need_application_pid(tmp_path, monkeypatch):
    import test_native_frame_matching_m02 as m02
    trace = m02._trace

    def write(path, frames):
        trace(path, frames)
        rows = path.read_text(encoding='utf8').splitlines(keepends=True)
        rows.extend([
            ' systemui-321 (321) [000] .... 1.001000000: print: S|321|J<SPLIT_SCREEN_RESIZE::private>|1\n',
            ' systemui-321 (321) [000] .... 1.011000000: print: F|321|J<SPLIT_SCREEN_RESIZE::private>|1\n',
        ])
        path.write_text(''.join(sorted(rows, key=lambda line: float(line.split('.... ')[1].split(':')[0]))),
                        encoding='utf8')

    monkeypatch.setattr(m02, '_trace', write)
    outcome, manifest, _ = run_raw(tmp_path, [('main', 'target', [(41, 1., .08, ('RV Scroll',))])],
                                   operations=True, frame_cards=True)
    row, = prepare(outcome, manifest)['analysis']['user_operation_replays']
    point, = [e for e in row['events'] if e[1] == 'system_interaction']
    assert point[2:5] == ['android', {'scene': 'SPLIT_SCREEN_RESIZE', 'duration_us': 10000}, 'context']


@pytest.mark.parametrize('platform,layer', [('android','android'), ('guest','guest'), ('harmony','harmony')])
def test_replay_input_and_session_markers_keep_layer_and_owner(tmp_path, monkeypatch, platform, layer):
    from perfsage import native_unit
    from test_operation_timeline import scan

    mode = 'H:WMS::WindowModeUpdate::ClientRecv::UpdateWindowMode id=97 mode=102 splitStyle=0 splitIndex=-1'
    drag = 'H:SceneSession::OnMoveDragCallback id:97 [-5, 200, 450, 600] reason:3'
    keys = 'H:KeyboardSession::SetSurfaceBounds id:51 [0, 101, 450, 300] reason:0'
    click = 'H:UserEvent InputTime:100 AcceptTime:160 InputType:ClickGesture'
    names = [mode, drag, keys, click, click.replace('AcceptTime', 'OverTime'),
             'H:RequestKeyboard[id:123][WId:97]', 'H:Scrollable friction animation start, start:10, end:0, vel:5, id:2, tag:private',
             mode+'private', drag.replace('450', '-1'), click+'Private']
    if platform != 'harmony':
        names = ['IC.showRequestFromApi', 'IC.showRequestFromIme', 'InsetsAnimation: ime',
                 'InsetsAnimation: statusBars', 'IC.hideRequestFromIme', 'IC.hideRequestFromApi']
        if platform == 'guest':
            names += [drag, keys, click, mode]
    marks = [(i*3+2,100,100,s) for i,s in enumerate(names)]
    marks.extend([(71,201,201,click),(74,201,201,mode),(77,201,201,'IC.showRequestFromIme')])
    args = dict(platform=platform, owners={layer:100})
    public = scan(tmp_path,marks,**args)['events']
    execute = native_unit.execute

    def replay(request, **kwargs):
        request['operation_timeline']['replay_interactions'] = 1
        return execute(request, **kwargs)

    monkeypatch.setattr(native_unit, 'execute', replay)
    assert scan(tmp_path,marks,**args)['events'] == public
    events = [e for e in public if e['kind']=='system_interaction']
    expected = ['WMS_FLOATING','WMS_DRAG_BOUNDS','WMS_KEYBOARD_BOUNDS','ACE_CLICK','IME_REQUEST_SHOW','ACE_FLING']
    if platform != 'harmony':
        expected = ['IME_REQUEST_SHOW','IME_ANIMATION','IME_REQUEST_HIDE']
        if platform == 'guest':
            expected += ['WMS_DRAG_BOUNDS','WMS_KEYBOARD_BOUNDS']
    assert [e['params']['scene'] for e in events] == expected
    assert all(e['layer']==('host' if platform=='guest' and e['params']['scene'].startswith('WMS_') else layer)
               for e in events)
    if platform != 'android':
        rect = next(e['params'] for e in events if e['params']['scene']=='WMS_DRAG_BOUNDS')
        assert rect['window_id']==97 and rect['rect']==[-5,200,450,600]
    assert 'private' not in str(events)


@pytest.mark.parametrize('platform,layer', [('harmony', 'harmony'), ('guest', 'host'), ('android', 'android')])
def test_replay_rs_draw_alpha(tmp_path, monkeypatch, platform, layer):
    from perfsage import native_unit
    from test_operation_timeline import scan
    execute = native_unit.execute

    def replay(request, **kwargs):
        request['operation_timeline']['replay_interactions'] = 1
        return execute(request, **kwargs)

    monkeypatch.setattr(native_unit, 'execute', replay)
    prefix = 'H:RSSurfaceRenderNodeDrawable::OnDraw[WindowScene_1sample](-1, 0, 20, 30), id:18446744073709551615, alpha:['
    fields = ['0]', '0.625]', '1e-1]', '1]', ']', '1.01]', '-0.1]', '0.5x]', '0.5', '+0.5]', ' 0.5]', 'nan]']
    marks = [(3*i+1, 100, 100, prefix+field) for i, field in enumerate(fields)]
    result = scan(tmp_path, marks, platform=platform, owners={layer: 100})
    draws = [e for e in result['events'] if e['kind'] == 'rs_draw']
    assert [e['params']['rect'][4] for e in draws] == ([] if platform == 'android' else [0, 625, 100, 1000])
    assert all(e['layer'] == layer and e['params']['node'] == '18446744073709551615' for e in draws)


@pytest.mark.parametrize('platform,layer,pid', [('harmony','harmony',100),('guest','guest',20),('aosp','android',20)])
def test_owner_only_replay_overlay_focus_and_activity(tmp_path, monkeypatch, platform, layer, pid):
    from perfsage import native_unit
    from test_operation_timeline import scan

    names = ['H:PlayDefaultModalIn Finished', 'H:PlayDefaultModalOut Finished',
             'H:[TextField:7] on focus', 'H:CloseKeyboard[targetId:7]',
             'H:Modal lifecycle onWillAppear', 'H:[TextField:8] on focus secret',
             'performNewIntent', 'performDestroy:org.sample.Home', 'performDestroy:org.sample.Home?secret',
             'H:TextPattern::ActTextOnClick id:31', 'View.onTouchListener#onTouch - EditText, eventId - -35',
             'View.onTouchListener#onTouch - private content, eventId - 7']
    marks = [(i*4+1,100,pid,name) for i,name in enumerate(names)]
    marks.extend([(60,101,pid,names[0]),(65,100,99,names[6]),(70,101,pid,names[6])])
    args = dict(platform=platform,owners={layer:pid})
    kinds = {'field_focus','custom_keyboard_close','modal_visible','modal_removed','activity_intent','activity_destroy',
             'text_click','touch_listener'}
    public = scan(tmp_path, marks, **args)['events']
    execute = native_unit.execute

    def replay(request, **kwargs):
        request['operation_timeline']['replay_interactions'] = 1
        return execute(request, **kwargs)

    monkeypatch.setattr(native_unit, 'execute', replay)
    rows = scan(tmp_path, marks, **args)['events']
    assert public == rows
    expected = [('modal_visible',{}),('modal_removed',{}),('field_focus',{'node_id':7}),
                ('custom_keyboard_close',{'node_id':7}),('text_click',{'node_id':31})] if platform=='harmony' else [
                    ('activity_intent',{}),('activity_destroy',{'component':'org.sample.Home'}),
                    ('touch_listener',{'component':'EditText','event_id':-35})]
    assert [(e['kind'],e['params']) for e in rows if e['kind'] in kinds] == expected


def test_harmony_route_leaves_are_shared_and_owner_scoped(tmp_path, monkeypatch):
    from perfsage import native_unit
    from perfsage.vnext.contracts import stable_id
    from test_operation_timeline import scan

    marks = [(1, 100, 100, 'H:load page: pages/Home?key=secret'),
             (5, 100, 100, 'H:Router Main Page: pages/Home'),
             (9, 100, 100, 'H:Router Page from pages/Home to pages/AlbumPage#secret'),
             (13, 100, 100, 'H:NavDestination Page from AlbumPage to PhotoGrid'),
             (17, 100, 100, 'H:NavDestination Page from PhotoGrid to private title'),
             (21, 101, 100, 'H:Router Main Page: OtherThread'),
             (25, 100, 200, 'H:Router Main Page: OtherOwner'),
             (29, 100, 100, 'H:Navigation Main Page: feature/pages/Home|M0539'),
             (33, 100, 100, 'H:NavDestination Page from null to feature/pages/Home, navDesitinationName: private'),
             (37, 100, 100, 'H:Router Page from NA to pages/Home(id:1)|M0539'),
             (41, 100, 100, 'H:NavDestination Page from pages/Home to undefined')]
    args = dict(platform='harmony', owners={'harmony': 100})
    public = scan(tmp_path, marks, **args)['events']
    execute = native_unit.execute

    def replay(request, **kwargs):
        request['operation_timeline']['replay_interactions'] = 1
        return execute(request, **kwargs)

    monkeypatch.setattr(native_unit, 'execute', replay)
    events = scan(tmp_path, marks, **args)['events']
    assert events == public
    home = stable_id('route', 'pages/Home')
    nested = stable_id('route', 'feature/pages/Home')
    assert [(e['kind'], e['params']) for e in events] == [
        ('route_load', {'component': 'Home', 'route_key': home}),
        ('router_main', {'component': 'Home', 'route_key': home}),
        ('router_page', {'from': 'Home', 'from_key': home, 'component': 'AlbumPage',
                         'route_key': stable_id('route', 'pages/AlbumPage')}),
        ('nav_destination', {'from': 'AlbumPage', 'component': 'PhotoGrid'}),
        ('unnamed_route', {}),
        ('navigation_main', {'component': 'Home', 'route_key': nested}),
        ('nav_destination', {'component': 'Home', 'route_key': nested}),
        ('router_page', {'component': 'Home', 'route_key': home}),
        ('unnamed_route', {})]
    assert all(token not in str(events) for token in ('secret', 'private', 'pages/'))


@pytest.mark.parametrize('platform,layer', [('aosp', 'android'), ('guest', 'guest')])
def test_activity_replay_class_identity_and_first_draw(tmp_path, monkeypatch, platform, layer):
    from perfsage import native_unit
    from test_operation_timeline import scan

    names = ['performCreate:org.sample/.Home', 'performStart:org.sample/.Home',
             'activityResume:org.sample/.Home', 'draw-VRI[Home]', 'draw-VRI[Home]',
             'performPause:org.sample/.Home', 'performRestart:org.sample/.Reader',
             'performNewIntent:org.sample/.Reader', 'performResume:org.sample/.Reader',
             'performStop:org.sample/.Home', 'performDestroy:org.sample/.Home', 'draw-VRI[Reader]',
             'performResume:org.sample.Reader', 'performPause:org.sample.Reader', 'draw-VRI[Reader]',
             'performResume:org.sample.Reader', 'performStop:org.sample.Reader', 'draw-VRI[Reader]',
             'performCreate:org.sample/.Reader?secret', 'performDestroy:org.sample/.Reader#secret']
    marks = [(i * 3 + 1, 100, 20, name) for i, name in enumerate(names)]
    marks.extend([(70, 101, 20, names[0]), (73, 100, 99, names[0]), (76, 100, 20, 'H:Navigation Main Page: Host')])
    execute = native_unit.execute

    def replay(request, **kwargs):
        request['operation_timeline']['replay_interactions'] = 1
        return execute(request, **kwargs)

    monkeypatch.setattr(native_unit, 'execute', replay)
    events = scan(tmp_path, marks, platform=platform, owners={layer: 20})['events']
    home = {'component': 'org.sample.Home', 'package': 'org.sample'}
    reader = {'component': 'org.sample.Reader', 'package': 'org.sample'}
    assert [(e['kind'], e['params']) for e in events if e['params'].get('package')] == [
        ('activity_create', home), ('performStart', home), ('activityResume', home), ('performPause', home),
        ('activity_restart', reader), ('activity_intent', reader), ('performResume', reader),
        ('performStop', home), ('activity_destroy', home)]
    assert [e['params'] for e in events if e['kind'] == 'draw'] == [
        {'activity_draw': 1}, {}, {'activity_draw': 1}, {}, {}]
    assert all(token not in str(events) for token in ('secret', 'Host', '_vri'))


@pytest.mark.parametrize('platform,layer', [('aosp', 'android'), ('guest', 'guest')])
def test_replay_view_types_require_owner_inflation(tmp_path, monkeypatch, platform, layer):
    import test_native_frame_matching_m02 as m02
    trace = m02._trace

    def write(path, frames):
        trace(path, frames)
        rows = path.read_text(encoding='utf8').splitlines(keepends=True)
        markers = ['performCreate:org.sample.EntryActivity', '', 'org.sample.OutsideView', '',
                   'inflate', 'org.sample.FancyImageView', '', 'org.sample.FancyImageView', '',
                   'private data Button', '', 'androidx.compose.ui.platform.ComposeView', '', '',
                   'H:Router Page from NA to pages/HostPage', '']
        for index, name in enumerate(markers):
            body = 'B|100|' + name if name else 'E|100'
            rows.append(f'com.example.app-100 (100) [000] .... {1.002+index*.0001:.9f}: print: {body}\n')
        path.write_text(''.join(sorted(rows, key=lambda line: float(line.split('.... ')[1].split(':')[0]))),
                        encoding='utf8')

    monkeypatch.setattr(m02, '_trace', write)
    outcome, manifest, _ = run_raw(tmp_path, [('main', 'target', [(41, 1., .08, ('RV Scroll',))])],
                                   operations=True, frame_cards=True, overrides={'frame_platform': platform})
    row, = prepare(outcome, manifest)['analysis']['user_operation_replays']
    assert [e[1:5] for e in row['events'] if e[1] in {'activity_create', 'view_type', 'router_page'}] == [
        ['activity_create', layer, {'component': 'org.sample.EntryActivity'}, 'owner'],
        ['view_type', layer, {'component': 'FancyImageView'}, 'owner'],
        ['view_type', layer, {'component': 'ComposeView'}, 'owner']]
    assert any(e[1] == 'compose' for e in row['events'])


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_media_tracks_require_output_evidence_on_owner_threads(tmp_path, monkeypatch, platform):
    import test_native_frame_matching_m02 as m02
    trace = m02._trace

    def write(path, frames):
        trace(path, frames)
        text = path.read_text(encoding='utf8')
        if platform == 'harmony':
            text = text.replace('Choreographer#doFrame ', 'H:ReceiveVsync name:WM_app vsyncId:')
        rows = text.splitlines(keepends=True)
        for i, (thread, pid, marker) in enumerate([
            ('VideoOutput', 100, 'onFrameAvailable - SurfaceView[private]'),
            ('RenderThread', 100, 'onFrameAvailable - SurfaceView[private]'),
            ('CameraPreview', 100, 'eglSwapBuffers'),
            ('MapRender', 100, 'eglSwapBuffersWithDamageKHR'),
            ('VideoOutput', 200, 'onFrameAvailable - SurfaceView[private]'),
            ('CameraManager', 100, 'transact[android.hardware.ICameraService:2]'),
            ('Worker', 100, 'canEnhanceWebView'),
        ]):
            name = 'H:NativeWindowFlushBuffer|M12' if platform == 'harmony' else marker
            for j, body in enumerate([f'B|{pid}|{name}', 'E']):
                rows.append(f'{thread}-{300+i} ({pid}) [000] .... {1.01+i*.003+j*.001:.9f}: print: {body}\n')
        path.write_text(''.join(sorted(rows, key=lambda line: float(line.split('.... ')[1].split(':')[0]))),
                        encoding='utf8')

    monkeypatch.setattr(m02, '_trace', write)
    markers = ('H:AudioRenderer::Write', 'H:WebPattern::OnVisibleAreaChange, webId: 4, isVisible: 1',
               'H:int OHOS::CameraStandard::PreviewOutputListenerManager::OnFrameStarted()',
               'H:int OHOS::CameraStandard::PreviewOutputListenerManager::OnFrameEnded(int)',
               'H:AudioRenderer::Enqueue dataLength:0 bufLength:128') if platform == 'harmony' else (
                   'aaWrNow', 'AwContents.onDraw', 'MediaCodec::renderOutputBufferAndRelease#native',
                   'H:AudioRenderer::Write', 'H:WebPattern::OnVisibleAreaChange, webId: 4, isVisible: 1')
    outcome, manifest, _ = run_raw(tmp_path, [('main', 'target', [(41, 1., .08, markers)])],
                                   operations=True, frame_cards=True, overrides={'frame_platform': platform})
    row, = prepare(outcome, manifest)['analysis']['user_operation_replays']
    tracks = row['media_tracks']
    expected = {'video_output': 300, 'preview_output': 302, 'map_output': 303, 'audio_write': 100}
    expected.update({'web_visible': 100, 'preview_start': 100, 'preview_end': 100} if platform == 'harmony'
                    else {'web_draw': 100, 'video_render': 100})
    assert len(tracks) == len(expected)
    assert {kind: tid for kind, tid, samples in tracks} == expected
    assert all(len(samples) == 1 and samples[0][1] > 0 for _, _, samples in tracks)
    assert 'private' not in str(tracks)


def test_legacy_camera_context_needs_repeated_requests_and_exact_surface_package(tmp_path, monkeypatch):
    from perfsage import native_unit
    from test_operation_timeline import scan
    execute = native_unit.execute

    def replay(request, **kwargs):
        request['operation_timeline']['replay_interactions'] = 1
        return execute(request, **kwargs)

    monkeypatch.setattr(native_unit, 'execute', replay)
    events = [(1, 100, 100, 'Choreographer#doFrame'),
              (4, 101, 200, 'camera3->process_capture_request'),
              (7, 102, 300, 'SurfaceView - org.sample/.CameraActivity: 1'),
              (9, 101, 200, 'camera3->process_capture_request'),
              (11, 102, 300, 'SurfaceView - org.sample.extra/.CameraActivity: 1'),
              (13, 102, 300, 'SurfaceView - org.sample/.VideoActivity: 1'),
              (15, 102, 300, 'SurfaceView - org.sample/.CameraActivity: 1')]
    receipt = scan(tmp_path, events, platform='android', owners={'android': 100})
    assert receipt['frames'][0]['frame_id'] is None
    assert receipt['frames'][0]['offset_us'] == 1
    track, = receipt['media_tracks']
    assert track[:2] == ['preview_candidate', 0]
    point, = track[2]
    assert point[0] == 15 and point[3] == 102


def test_smooth_operation_still_has_a_replay(tmp_path):
    frames = [(21, 1., .01, ('RV Scroll',)), (22, 1.1, .01, ('RV OnLayout',))]
    outcome, manifest, _ = run_raw(tmp_path, [('smooth', 'target', frames)],
                                   operations=True, frame_cards=True)
    records = prepare(outcome, manifest)['analysis']
    assert not records['findings']
    row, = records['user_operation_replays']
    assert row['frames'].count(';') == 2


def test_replay_survives_checkpoint_and_offline_report(tmp_path):
    from contextlib import nullcontext
    import json
    from perfsage.vnext import completed_frames
    from perfsage.vnext.frame_card_report import compose, render_chunks
    from perfsage.vnext.result_store import write_result

    populations = [('main', 'target', [(41, 1., .08, ('RV Scroll',))]),
                   ('ref', 'baseline', [(21, 1., .01, ('RV Scroll',))])]
    outcome, manifest, request = run_raw(tmp_path, populations, operations=True, frame_cards=True)
    prepared = prepare(outcome, manifest)
    ref = completed_frames.save(tmp_path, request, prepared, nullcontext, lambda: False)
    result = compose(manifest, [ref], 'batch', request['implementation'], cancelled=lambda: False)
    path = tmp_path / 'analysis.json'
    try:
        write_result(path, result)
    finally:
        result['findings'].close()
    html = ''.join(render_chunks(path))
    data = json.JSONDecoder().raw_decode(html.split('const REPORT_DATA = ', 1)[1])[0]
    saved = json.loads(path.read_bytes())['user_operation_replays']
    assert saved == prepared['analysis']['user_operation_replays']
    assert all('page_evidence' in row for row in saved)
    assert any('page_comparison' in row for row in saved)
    # The checkpoint retains the investigation population. The public replay
    # must carry all other fields, including the physical comparison binding.
    assert data['frame']['user_operation_replays'] == [
        {k: v for k, v in row.items() if k != 'preceding_work'} for row in saved]
    assert data['frame']['items'][0]['replay_clock']['source_id'] == 'main'
    assert 'globalThis.PerfSageReplay=' in html


@pytest.mark.parametrize('package,expected', [('com.example.app', True), ('com.unrelated.app', False)])
def test_pre_operation_launch_requires_application_evidence(tmp_path, monkeypatch, package, expected):
    import test_native_frame_matching_m02 as harness

    original = harness._trace

    def with_touch(path, frames):
        trace = original(path, frames)
        calls = [(0.5, 'H:DispatchTouchEvent id:0, pointX=50 pointY=71 type=0'),
                 (0.55, 'H:DispatchTouchEvent id:0, pointX=50 pointY=71 type=1'),
                 (0.56, 'H:startSceneFromIcon bundleName:' + package)]
        before = ''.join(f'launcher-202 (202) [000] .... {ts:.9f}: print: B|202|{name}\n'
                         f'launcher-202 (202) [000] .... {ts+.001:.9f}: print: E\n'
                         for ts, name in calls)
        path.write_text(before + path.read_text('utf8'), 'utf8')
        return trace

    monkeypatch.setattr(harness, '_trace', with_touch)
    frames = [(21, 1., .08, ('RV Scroll',))]
    outcome, manifest, _ = run_raw(tmp_path, [('gesture', 'target', frames)], operations=True,
                                   frame_cards=True, overrides={'frame_platform': 'guest'})
    row, = prepare(outcome, manifest)['analysis']['user_operation_replays']
    assert row['start_ns'] == 900000000
    assert row['frames'].startswith('100000,')
    assert bool(row['gestures']) == expected
    if expected:
        assert row['context_launch_us'] == -340000
        assert row['gestures'][0][2][0] == [-400000, 50, 71]
        assert row['prelude_start_us'] <= -400000
    else:
        assert 'prelude_start_us' not in row


@pytest.mark.parametrize('status,association,visible', [
    ('observed', 'unique_do_frame_ending_in_present_gap', True),
    ('candidate', 'unique_do_frame_ending_in_present_gap', False),
    ('observed', 'ambiguous', False),
])
def test_display_gap_needs_observation_and_unique_callback(status, association, visible):
    from types import SimpleNamespace
    from perfsage.vnext.frame_card_report import SavedFrameCards

    scope = dict(detector='present_fence', presentation_status=status, frame_association=association,
                 previous_fence_signal_ns=1000000, next_fence_signal_ns=7000000, do_frame_start_ns=1200000)
    reader = SimpleNamespace(finding_at=lambda _: dict(frame_card={}, scope=scope))
    clock = SavedFrameCards(reader, positions=[0])[0]['replay_clock']
    assert clock['callback_us'] == 1200
    assert clock.get('display_gap_us') == ([1000, 7000] if visible else None)


def test_short_swipe_retains_boundaries_only_for_exact_app_channel(tmp_path):
    def publish(channel, action):
        return f'publishMotionEvent(inputChannel=aa3 {channel} (server), action={action})'

    # The fixture comm is exactly 15 bytes. Require its actual package witness.
    names = ['launching: org.com.example.app', publish('PointerEventDispatcher0', '0'),
             publish('org.com.example.app.other/Other', '1')]
    names.extend(publish('org.com.example.app/Main', action) for action in ('0','2','2','1'))
    outcome, manifest, _ = run_raw(tmp_path, [('main','target',[(41,1.,.08,tuple(names))])],
                                   operations=True, frame_cards=True)
    row, = prepare(outcome, manifest)['analysis']['user_operation_replays']
    events = [e[3] for e in row['events'] if e[1]=='input_dispatch']
    assert [e['action'] for e in events if e.get('app_channel')] == ['0','2','1']
    assert 'channel_package' not in str(events)


@pytest.mark.parametrize('platform,layer', [('guest','guest'),('aosp','android')])
def test_dispatch_channel_matching_is_shared(tmp_path, monkeypatch, platform, layer):
    from perfsage import native_unit
    from test_operation_timeline import scan
    marks = [(i*5, 200, 200, 'publishMotionEvent(inputChannel=ab '+name+' (server), action=ACTION_MOVE)')
             for i,name in enumerate(['org.sample/Home','org.sample.more/View','PointerEventDispatcher0'],1)]
    args = dict(platform=platform, owners={layer:100})
    public = scan(tmp_path,marks,**args)['events']
    execute = native_unit.execute

    def replay(request, **kwargs):
        request['operation_timeline']['replay_interactions'] = 1
        return execute(request, **kwargs)

    monkeypatch.setattr(native_unit, 'execute', replay)
    rows = scan(tmp_path, marks, **args)['events']
    assert rows == public
    assert [e['params'].get('app_channel') for e in rows] == [1,None,None]
    assert all(e['scope']=='context' and e['layer']==layer for e in rows)


@pytest.mark.parametrize('platform,layer', [('harmony','harmony'),('android','android'),('guest','guest')])
def test_replay_foreground_requires_correlated_window_evidence(tmp_path, monkeypatch, platform, layer):
    from perfsage import native_unit
    from test_operation_timeline import scan

    execute = native_unit.execute

    def replay(request, **kwargs):
        request['operation_timeline']['replay_interactions'] = 1
        return execute(request, **kwargs)

    monkeypatch.setattr(native_unit, 'execute', replay)
    focus = 'H:RSUniDirtyOcclusionUtil::IsParticipateInOcclusion:[sample0] isFocus:'
    draw = 'H:RSSurfaceRenderNodeDrawable::OnDraw[sample0](0, 0, 20, 30)'
    surface = draw + f', id:{(100 << 32) + 1}, alpha:[1]'
    marks = [(1, 100, 100, 'performResume:org.sample.Home'),
             (3, 100, 100, 'draw-VRI[PrivateWindow]'),
             (5, 101, 100, 'draw-VRI[Home]'),
             (7, 100, 100, 'draw-VRI[Home]'),
             (9, 100, 100, 'draw-VRI[Home]'),
             (11, 200, 200, focus+'[0] isParticipateInOcclusion:[1]'),
             (13, 200, 200, surface),
             (15, 200, 200, focus+'[1] isParticipateInOcclusion:[0]'),
             (17, 200, 200, draw+' occlusion skip, id:5, alpha:1'),
             (19, 200, 200, draw+', id:1, alpha:[1]'),
             (21, 200, 200, surface.replace('alpha:[1]', 'alpha:[0]')),
             (23, 200, 200, surface)]
    events = scan(tmp_path, marks, platform=platform, owners={layer:100})['events']
    assert 'PrivateWindow' not in str(events)
    assert [e['offset_ns'] for e in events if e['params'].get('activity_draw')] == (
        [] if platform=='harmony' else [7000])
    assert [e['offset_ns'] for e in events if e['params'].get('scene')=='AppWindow'] == (
        [23000] if platform=='harmony' else [])


@pytest.mark.parametrize('platform,layer',[('aosp','android'),('guest','guest'),('harmony','harmony')])
def test_dispatcher_focus_preserves_gain_and_loss_without_titles(tmp_path, monkeypatch, platform, layer):
    from perfsage import native_unit
    from test_operation_timeline import scan

    execute = native_unit.execute

    def replay(request, **kwargs):
        request['operation_timeline']['replay_interactions'] = 1
        return execute(request, **kwargs)

    monkeypatch.setattr(native_unit, 'execute', replay)
    def focus(channel, state):
        return 'publishFocusEvent(inputChannel='+channel+', hasFocus='+state+')'

    marks = [(1,200,10,focus('ba12 org.demo/SecretPage (server)','true, inTouchMode=true')),
             (3,200,10,focus('ba12 org.demo/SecretPage','false')),
             (5,200,10,focus('ba12 org.next/.Window','true')),
             (7,200,10,focus('gesture monitor','true')),
             (9,200,10,focus('ba12 org.demo/SecretPage','unknown')),
             (11,200,10,focus('ba12 org.demo/Secret Page','true')),
             (13,200,10,'H:'+focus('ba12 org.demo/SecretPage','true'))]
    events = scan(tmp_path,marks,platform=platform,owners={layer:100})['events']
    found = [e for e in events if e['kind']=='input_focus']
    assert [(e['layer'],e['params']) for e in found] == ([] if platform=='harmony' else [
        (layer,{'package':'org.demo','state':'true','window_key':1}),
        (layer,{'package':'org.demo','state':'false','window_key':1}),
        (layer,{'package':'org.next','state':'true','window_key':2})])
    assert 'SecretPage' not in str(events)


def test_two_focused_processes_share_one_operation_without_changing_profiles(tmp_path, monkeypatch):
    import test_native_frame_matching_m02 as m02
    trace = m02._trace

    def write(path, frames):
        trace(path, frames)
        lines = path.read_text(encoding='utf8').splitlines(keepends=True)
        def mark(t, label, tid, body):
            lines.append(f'{label}-{tid} ({tid}) [001] .... {t:.9f}: print: {body}\n')
        for tid, label in [(321, 'org.other'), (432, 'org.hidden')]:
            mark(1.08, label, tid, f'B|{tid}|Choreographer#doFrame {tid}')
            mark(1.09, label, tid, 'E')
        for i, (token, pkg) in enumerate([('aa1','com.example.app'), ('ab2','org.other')]):
            stamp = 1.01 + .06*i
            mark(stamp, 'dispatcher', 600, f'B|600|publishFocusEvent(inputChannel={token} {pkg}/Main, hasFocus=true)')
            mark(stamp+.0001, 'dispatcher', 600, 'E')
        path.write_text(''.join(sorted(lines, key=lambda line: float(line.split('.... ')[1].split(':')[0]))), encoding='utf8')

    monkeypatch.setattr(m02, '_trace', write)
    frames = [(41,1.,.04,()), (42,1.11,.06,())]
    outcome, manifest, _ = run_raw(tmp_path, [('main','target',frames)], operations=True, frame_cards=True)
    rows = prepare(outcome, manifest)['analysis']['user_operation_replays']
    assert {r['thread_id'] for r in rows} == {100,321}
    other, = [r for r in rows if r['thread_id']==321]
    assert other['application_identity']['name']=='org.other'
    assert other['frames']=='180000,10000;'
    assert other['operation_index']==rows[0]['operation_index']
    assert 'org.hidden' not in str(rows)


@pytest.mark.parametrize('platform,layer', [('guest','guest'),('aosp','android')])
def test_replay_window_keys_are_local_and_match_dispatch_without_exporting_channels(tmp_path, monkeypatch, platform, layer):
    from perfsage import native_unit
    from test_operation_timeline import scan
    execute = native_unit.execute

    def replay(request, **kwargs):
        request['operation_timeline']['replay_interactions'] = 1
        return execute(request, **kwargs)

    monkeypatch.setattr(native_unit, 'execute', replay)
    names = ['publishFocusEvent(inputChannel=aa1 org.sample/Private, hasFocus=true)',
             'publishMotionEvent(inputChannel=aa1 org.sample/Private (server), action=DOWN)',
             'publishMotionEvent(inputChannel=bb2 org.sample/Private (server), action=MOVE)',
             'publishMotionEvent(inputChannel=aa1 org.sample/Private, action=UP)']
    ev = scan(tmp_path, [(i*5,200,200,n) for i,n in enumerate(names,1)], platform=platform,owners={layer:100})['events']
    assert [e['params']['window_key'] for e in ev]==[1,1,2,1]
    assert 'Private' not in str(ev) and 'aa1' not in str(ev)


def test_harmony_projection_retains_node_motion_page_and_focus_context(tmp_path):
    from test_native_cleanup_matching_sync import execute
    from test_operation_frame_owner import producer
    focus='H:RSUniDirtyOcclusionUtil::IsParticipateInOcclusion:[sample0] isFocus:[1]'
    draw=f'H:RSSurfaceRenderNodeDrawable::OnDraw[sample0](0, 0, 20, 30), id:{(100<<32)+1}, alpha:[1]'
    calls=[(100,'H:load page: pages/HalfPage60?token=private',.71,.711),
           (100,focus,.72,.721),(100,draw,.73,.731),
           (100,'H:onPageShow',.94,.941),
           (100,'H:ScrollBy, offset:-18.625000, id:301, tag:Scroll|I39',.95,.951),
           (100,'H:scale from (1.0, 1.0) to (0.8, 0.9), id:301, tag:Image|I39',.96,.961),
           (100,'H:translate from (0.0, 0.0) to (-16.0, 4.5), id:301, tag:Image|I39',.97,.971),
           (100,focus,1.04,1.041),(100,draw,1.05,1.051),(100,focus,1.06,1.061),(100,draw,1.07,1.071)]
    result=execute(tmp_path,producer('org.sample',platform='harmony'),None,selected_platform='harmony',
                   application_name='',frame_cards=True,target_calls=calls)
    row,=result['analysis']['user_operation_replays']
    kind, layer, route = row['page_context'][0][1:4]
    assert (kind, layer) == ('route_load', 'harmony')
    assert route == dict(component='HalfPage60', route_key=route['route_key'])
    assert route['route_key'].startswith('route-') and 'pages/' not in route['route_key']
    assert 'private' not in str(row)
    assert row['focus_context'][0][3]['node']==str((100<<32)+1)
    assert all(e[0]>=0 for e in row['events'])
    assert len({e[3]['focus_line'] for e in row['events'] if e[1]=='surface_focus'})==2
    events={e[1]:e[3] for e in row['events']}
    assert events['scroll_by']==dict(offset=-18.625,node_id=301)
    assert events['scale']['producer']==events['translate']['producer']
    assert events['translate']['to']==[-16,4.5]


@pytest.mark.parametrize('platform',['aosp','guest'])
def test_replay_keeps_dispatch_motion_coordinates_and_window_identity(tmp_path, platform):
    from test_native_cleanup_matching_sync import execute
    from test_operation_frame_owner import producer
    names=['publishFocusEvent(inputChannel=a1 org.sample/Main, hasFocus=true)']
    names.extend(f'publishMotionEvent(inputChannel=a1 org.sample/Main (server), action={action}, x=12.5, y={y})'
                 for action,y in [(0,96),(2,80),(2,53),(1,16)])
    result=execute(tmp_path,producer('org.sample'),None,selected_platform=platform,application_name='',
                   frame_cards=True,target_calls=[(100,s,.91+i*.01,.911+i*.01) for i,s in enumerate(names)])
    row,=result['analysis']['user_operation_replays']
    focus,=[e[3] for e in row['events'] if e[1]=='input_focus']
    dispatch=[e[3] for e in row['events'] if e[1]=='input_dispatch']
    assert [p['y'] for p in dispatch]==[96,80,53,16]
    assert all(p['x']==12.5 and p['app_channel'] and p['window_key']==focus['window_key'] for p in dispatch)
    assert 'channel_package' not in str(row) and '_guest_channel' not in str(row)


@pytest.mark.parametrize('platform',['aosp','guest'])
def test_replay_motion_xy_all_input_stages(tmp_path, platform):
    from test_native_cleanup_matching_sync import execute
    from test_operation_frame_owner import producer
    names = [
        'notifyMotion(id=11, action=DOWN, x=0, y=251.5)',
        'notifyMotion(id=12, action=MOVE,x=1,y=151)',
        'publishMotionEvent(inputChannel=a1 org.sample/Main (server), action=DOWN,x=0,y=251.5)',
        'deliverInputEvent(eventId=11, action=DOWN, x=-2.5, y=200)',
        'deliverInputEvent(eventId=12, action=MOVE, x=10, y=150)',
        'deliverInputEvent(eventId=13, action=MOVE, x=12, y=80)',
        'deliverInputEvent(eventId=14, action=UP, index=3, y=bad)',
    ]
    result=execute(tmp_path,producer('org.sample',input_event=False),None,selected_platform=platform,application_name='',
                   frame_cards=True,target_calls=[(100,s,.91+i*.01,.911+i*.01) for i,s in enumerate(names)])
    row,=result['analysis']['user_operation_replays']
    points=[(kind,p.get('x'),p.get('y')) for _,kind,_,p,*_ in row['events'] if kind.startswith('input_')]
    assert points == [('input_notify',0,251.5),('input_notify',1,151),('input_dispatch',0,251.5),
                      ('input_delivery',-2.5,200),('input_delivery',10,150),('input_delivery',12,80),
                      ('input_delivery',None,None)]
    assert not row['gestures']


def test_previous_input_focus_is_state_only_and_does_not_expand_the_operation(tmp_path, monkeypatch):
    import test_native_frame_matching_m02 as m02
    trace = m02._trace

    def write(path, frames):
        trace(path, frames)
        lines = path.read_text(encoding='utf8').splitlines(keepends=True)
        lines.extend([' dispatcher-600 (600) [001] .... 0.850000000: print: B|600|publishFocusEvent(inputChannel=42a com.example.app/Main, hasFocus=true)\n',
                      ' dispatcher-600 (600) [001] .... 0.850010000: print: E\n'])
        path.write_text(''.join(sorted(lines, key=lambda line: float(line.split('.... ')[1].split(':')[0]))), encoding='utf8')

    monkeypatch.setattr(m02, '_trace', write)
    outcome, manifest, _ = run_raw(tmp_path, [('main','target',[(41,1.,.08,())])], operations=True, frame_cards=True)
    row, = prepare(outcome, manifest)['analysis']['user_operation_replays']
    assert row['focus_context'][0][0:3]==[-50000,'input_focus','android']
    assert row['focus_context'][0][3]['package']=='com.example.app'
    assert not any(e[1]=='input_focus' for e in row['events'])
    assert 'prelude_start_us' not in row and row['frames']=='100000,80000;'


@pytest.mark.parametrize('platform', ['harmony','guest','aosp'])
@pytest.mark.parametrize('name', ['com.tencent.mqq','com.immomo.momo','homs.vassistant'])
def test_exact_package_at_comm_limit(tmp_path, platform, name):
    from test_native_cleanup_matching_sync import execute
    from test_operation_frame_owner import producer
    result=execute(tmp_path,producer(name,platform='harmony' if platform=='harmony' else 'aosp'),None,
                   selected_platform=platform,application_name='',frame_cards=True)
    row,=result['analysis']['user_operation_replays']
    assert row['application_identity']==dict(name=name,observed=name,basis='verified_package')


@pytest.mark.parametrize('platform,marker', [
    ('harmony','H:Create[WindowScene][self:6730][org.demo.reader]|I39'),
    ('aosp','launching: org.demo.reader'),
    ('guest','publishFocusEvent(inputChannel=a1 org.demo.reader/Main, hasFocus=true)'),
])
def test_independent_package_witness_at_comm_limit(tmp_path, platform, marker):
    from test_native_cleanup_matching_sync import execute
    from test_operation_frame_owner import producer
    name='org.demo.reader'
    result=execute(tmp_path,producer(name,platform='harmony' if platform=='harmony' else 'aosp'),None,
                   selected_platform=platform,application_name='',frame_cards=True,target_calls=[(100,marker,1.01,1.02)])
    row,=result['analysis']['user_operation_replays']
    assert row['application_identity']==dict(name=name,observed=name,basis='verified_package')


def test_exact_oh_bundle_field_is_independent_of_bare_comm(tmp_path, monkeypatch):
    from perfsage import native_unit
    from test_native_cleanup_matching_sync import execute
    from test_operation_frame_owner import producer
    original=native_unit.execute

    def attach(request, **kwargs):
        if 'manifest' in request:
            request['manifest']['sources'][0]['bundle_name']='org.demo.reader'
        return original(request, **kwargs)

    monkeypatch.setattr(native_unit,'execute',attach)
    result=execute(tmp_path,producer('org.demo.reader',platform='harmony'),None,selected_platform='harmony',
                   application_name='',frame_cards=True)
    row,=result['analysis']['user_operation_replays']
    assert row['application_identity']==dict(name='org.demo.reader',observed='org.demo.reader',basis='verified_package')


def test_guest_preceding_owner_resume_is_context_without_an_extra_gesture(tmp_path):
    from test_native_cleanup_matching_sync import execute
    from test_operation_frame_owner import producer
    result=execute(tmp_path,producer('com.example.app'),None,selected_platform='guest',application_name='',
                   frame_cards=True,target_calls=[(100,'performResume:org.com.example.app/.Reader',.71,.72)])
    row,=result['analysis']['user_operation_replays']
    assert row['page_context'][0][3]['component']=='org.com.example.app.Reader'
    assert row['application_identity']==dict(name='org.com.example.app',observed='com.example.app',basis='guest_component')
    assert not any(e[1]=='performResume' for e in row['events'])
    assert not row['gestures']


def test_guest_activity_resume_uses_only_guest_focus_candidate(tmp_path):
    frames=[(21,1.,.08,('publishFocusEvent(inputChannel=a1 org.com.example.app/Main, hasFocus=true)',
                        'H:[Window]startSceneFromIcon bundleName:bad.com.example.app',
                        'activityResume:org.com.example.app.feature.Reader'))]
    outcome,manifest,_=run_raw(tmp_path,[('main','target',frames)],operations=True,frame_cards=True,
                               overrides={'frame_platform':'guest'})
    row,=prepare(outcome,manifest)['analysis']['user_operation_replays']
    assert row['application_identity']==dict(name='org.com.example.app',observed='com.example.app',basis='guest_component')


@pytest.mark.parametrize('marker', [
    'H:[a92abc,0,0]#HandleStateTransition, 20020047_com.tencent.wechat_[100]|I62',
    'H:SetApplicationStatus: com.tencent.wechat_[100], state: 2|I62',
    'H:OnProcessCreated: com.tencent.wechat_100|I62',
    'H:ThreadQosChangeLocked, uid[200], pid[100], processName[com.tencent.wechat], qos[9]',
    'H:RSJankStats::SetReportEventResponse receive notification: SCROLL, com.tencent.wechat, /ets/pages/Main, 1789, EXPLICIT_ANIMATOR, uid7',
    'H:Create[WindowScene][self:6730][com.tencent.wechat]|I39',
    'H:OnAttachToMainTree[id:38][self:6730][type:1][name:com.tencent.wechat]|I39',
    'H:SourceTextModule::Evaluate, entryPoint:com.tencent.wechat/phone/ets/Application/AbilityStage,isLazy:false|M47',
    'H:EXACT_PREREAD:HandleProcessStartComplete, bundleName: com.tencent.wechat, pid:100|I62',
])
def test_replay_harmony_bundle_without_icon(tmp_path, marker):
    from test_native_cleanup_matching_sync import execute
    from test_operation_frame_owner import producer
    result=execute(tmp_path,producer('.tencent.wechat',platform='harmony'),None,selected_platform='harmony',
                   application_name='',frame_cards=True,target_calls=[(100,marker,.94,.95)])
    row,=result['analysis']['user_operation_replays']
    assert row['application_identity']==dict(name='com.tencent.wechat',observed='.tencent.wechat',basis='framework_suffix')
    assert marker not in str(row)
    assert not any(e[1]=='surface_focus' for e in row['events'])


@pytest.mark.parametrize('collision', [False,True])
def test_replay_harmony_excludes_another_pid_and_rejects_suffix_collision(tmp_path, collision):
    from test_native_cleanup_matching_sync import execute
    from test_operation_frame_owner import producer
    calls=[(100,'H:OnProcessCreated: com.tencent.wechat_101',.94,.95),
           (100,'H:DrawToRSCanvas file://com.tencent.wechat/secret',.96,.97)]
    if collision:
        calls.extend([(100,'H:Create[WindowScene][self:1][com.tencent.wechat]',.98,.981),
                      (100,'H:Create[WindowScene][self:2][org.tencent.wechat]',.99,.991)])
    result=execute(tmp_path,producer('.tencent.wechat',platform='harmony'),None,selected_platform='harmony',
                   application_name='',frame_cards=True,target_calls=calls)
    row,=result['analysis']['user_operation_replays']
    assert row['application_identity']['basis']==('ambiguous' if collision else 'short_name')


@pytest.mark.parametrize('descriptor,component,expected',[
    ({},'org.com.example.app/.Reader','guest_component'),
    ({'application':'org.com.example.app','guest_process_names':{'100':'org.com.example.app'}},'org.shared.Reader','guest_process'),
    ({'guest_process_names':{'100':'org.com.example.app'}},'org.shared.sdk.Reader','guest_process'),
    ({'application':'org.com.example.app'},'org.com.example.app.feature.Reader','guest_component'),
    ({'application':'org.com.example.app'},'org.com.example.application.Reader','short_name'),
    ({'guest_process_names':{'101':'org.com.example.app'}},'org.shared.sdk.Reader','short_name'),
    ({'guest_process_names':{'100':'org.other.reader'}},'org.shared.sdk.Reader','short_name'),
])
def test_guest_process_mapping_and_component_corroboration(tmp_path, monkeypatch, descriptor, component, expected):
    from perfsage import native_unit
    execute = native_unit.execute

    def supply(request, **kwargs):
        if 'manifest' in request:
            request['manifest']['sources'][0].update(descriptor)
        return execute(request, **kwargs)

    monkeypatch.setattr(native_unit,'execute',supply)
    frames=[(21,1.,.08,('performResume:'+component,))]
    outcome, manifest, _ = run_raw(tmp_path,[('main','target',frames)],operations=True,frame_cards=True,
                                   overrides={'frame_platform':'guest'})
    row, = prepare(outcome,manifest)['analysis']['user_operation_replays']
    assert row['application_identity']['basis']==expected
    if expected!='short_name':
        assert row['application_identity']['name']=='org.com.example.app'
    assert not any(e[1]=='input_focus' for e in row['events'])


@pytest.mark.parametrize("platform,logical", [("guest", 707), ("guest", 5021), ("aosp", 100)])
def test_auto_window_package_beats_stale_pid_map_and_matches_baseline(tmp_path, monkeypatch, platform, logical):
    import test_native_cleanup_matching_sync as fixture
    from test_operation_frame_owner import producer, owner
    from test_native_cleanup_matching_sync import match_for
    from perfsage import native_unit
    package = "org.shop.client.reader"
    component = package + "/org.shared.Reader"
    write, execute = fixture.write_trace, native_unit.execute

    def trace(path, *args, **kwargs):
        write(path, *args, **kwargs)
        if path.stem == "target":
            path.write_text(path.read_text("utf8").replace("B|100|", f"B|{logical}|"), "utf8")

    def stale(request, **kwargs):
        if "manifest" in request:
            request["manifest"]["sources"][0]["guest_process_names"] = {str(logical): "bad.shop.client.reader"}
        return execute(request, **kwargs)

    monkeypatch.setattr(fixture, "write_trace", trace)
    monkeypatch.setattr(native_unit, "execute", stale)
    out = fixture.execute(tmp_path, producer(package[-15:]), producer(package, 300),
                          application_name="", selected_platform=platform, frame_cards=True,
                          target_calls=[(100, f"receiveMessage(inputChannel=ae03 {component}, seq=0x3, type=FOCUS)", .94, .95),
                                        (100, "DrawFrames setSurfaceName " + component, .96, .97)])
    assert owner(out)["application"] == package
    assert match_for(out, 101)[1]["correspondence_use"] == "matched"
    analysis = prepare(out, dict(run_id="matching-sync"))["analysis"]
    lane, = analysis["operation_alignment"]
    assert lane["target"]["application"] == lane["baseline"]["application"] == package
    identity = next(row["application_identity"] for row in analysis["user_operation_replays"] if row["side"] == "target")
    assert identity == dict(basis="window_owner", name=package, observed=package[-15:])


@pytest.mark.parametrize('scenario,expected', [
    ('page', 'window_owner'), ('main', 'window_owner'),
    ('conflict', 'conflict'), ('foreign_pid', 'short_name'),
    ('host', 'short_name'), ('surface_only', 'short_name'),
    ('server', 'short_name'), ('foreign_tgid', 'short_name'),
])
def test_automatic_window_identity_is_process_scoped(tmp_path, monkeypatch, scenario, expected):
    import test_native_cleanup_matching_sync as fixture
    from test_operation_frame_owner import producer
    from perfsage import native_unit

    pkg = 'net.example.storefront'
    page = 'notifyContentCapture(START) for {' + pkg + '/org.sdk.Home}'
    draw = 'DrawFrames setSurfaceName ' + pkg + '/org.sdk.Home'
    rx = 'receiveMessage(inputChannel=ad45 ' + pkg + '/org.sdk.Home, seq=0x3, type=FOCUS)'
    marker = {'server': 'publishFocusEvent(inputChannel=ad45 ' + pkg + '/org.sdk.Home, hasFocus=true)',
              'surface_only': draw, 'host': 'H:' + rx}.get(scenario, page)
    signals = [marker]
    if scenario == 'main':
        signals.append(rx)
    if scenario == 'conflict':
        signals.append(rx.replace('net.example', 'org.example'))
    write, execute = fixture.write_trace, native_unit.execute

    def trace(path, *args, **kwargs):
        write(path, *args, **kwargs)
        text = path.read_text('utf8').replace('B|100|', 'B|709|')
        if scenario == 'foreign_pid':
            text = text.replace('B|709|notifyContentCapture', 'B|901|notifyContentCapture')
        if scenario == 'foreign_tgid':
            text = ''.join(line.replace('-100 (100)', '-101 (101)') if '0.94' in line or '0.95' in line
                           else line for line in text.splitlines(True))
        path.write_text(text, 'utf8')

    def stale(request, **kwargs):
        if 'manifest' in request and scenario == 'conflict':
            request['manifest']['sources'][0]['guest_process_names'] = {'709': pkg}
        return execute(request, **kwargs)

    monkeypatch.setattr(fixture, 'write_trace', trace)
    monkeypatch.setattr(native_unit, 'execute', stale)
    out = fixture.execute(tmp_path, producer('main' if scenario == 'main' else pkg[-15:]), None,
                          selected_platform='guest', application_name='', frame_cards=True,
                          target_calls=[(100, m, .94+.02*i, .95+.02*i) for i,m in enumerate(signals)])
    row, = prepare(out, dict(run_id='matching-sync'))['analysis']['user_operation_replays']
    identity = row['application_identity']
    assert identity['basis'] == expected
    assert identity['name'] == (pkg if expected == 'window_owner' else '' if expected == 'conflict' else pkg[-15:])
    assert not any(e[1]=='input_focus' and e[3].get('package')==pkg for e in row['events'] if scenario != 'server')
