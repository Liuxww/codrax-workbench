"""Fence inference chooses the busiest application in each complete Trace."""
import hashlib
import sqlite3

import pytest

from test_native_parallel_1_sources_scopes import _execute, _source, _make_official_export


def trace(path, *, system_name='Android.Anim', wechat_load=80_000_000):
    _make_official_export(path)
    with sqlite3.connect(path) as db:
        db.execute('DELETE FROM thread_state')
        db.execute('UPDATE process SET name=? WHERE pid=1000', ('com.tencent.mm',))
        db.execute('UPDATE thread SET name=? WHERE tid=1000', ('com.tencent.mm',))
        # WeChat runs mostly BEFORE this Fence window. The other application
        # has the longer doFrame and more CPU inside the window.
        db.execute('INSERT INTO thread_state VALUES(1,900000000,?,1000,0,?,NULL)',
                   (wechat_load, 'Running'))
        db.execute("UPDATE trace_range SET start_ts=900000000,end_ts=1200000000")
        for index, (tid, pid, name, load) in enumerate([
            (2000, 2000, 'com.example.other', 60_000_000),
            (3000, 3000, system_name, 200_000_000),
            # A worker with a package-looking comm is still not the app main.
            (4001, 4000, 'com.example.worker', 190_000_000),
        ], 2):
            db.execute('INSERT INTO process VALUES(?,?,?)', (index, pid, name))
            db.execute('INSERT INTO thread VALUES(?,?,?,?)', (index, tid, name, index))
            db.execute('INSERT INTO callstack VALUES(?,4294967295,?,1000000000,120000000,?,NULL,NULL,NULL)',
                       (20 + index, 'Choreographer#doFrame 43', index))
            db.execute('INSERT INTO thread_state VALUES(?,1000000000,?,?,0,?,NULL)',
                       (index, load, tid, 'Running'))
    return path


def analyse(tmp_path, path, *, rows=None):
    source = _source('s', path, format='openharmony_sys_export', platform='guest',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    if rows is None:
        rows = [dict(row=2, source_id='s', start_ms=1095, end_ms=1110,
                     application_name='应用显示名', platform='guest', refresh_hz=60)]
    return _execute(tmp_path, [source], kind='fence-gap', rows=rows)['analysis']


@pytest.mark.parametrize('system_name', ['Anim', 'Android.Anim', 'android.ui', 'android.display'])
def test_whole_trace_load_beats_window_load_and_system_callbacks(tmp_path, system_name):
    analysis = analyse(tmp_path, trace(tmp_path / 'apps.db', system_name=system_name))
    decision = analysis['window_calculations'][0]['frame_decision']
    selection = decision['application_selection']
    assert selection['method'] == 'trace_application_running_load'
    assert selection['load_scope'] == 'whole_trace'
    assert [(c['thread_id'], c['running_ns']) for c in selection['candidates']] == [
        (1000, 80_000_000), (2000, 60_000_000)]
    assert {f['thread_id'] for f in decision['candidate_frames']} == {1000}
    assert decision['representative']['thread_id'] == 1000


def test_explicit_tid_overrides_trace_load(tmp_path):
    rows = [dict(row=2, source_id='s', start_ms=1095, end_ms=1110,
                 application_name='com.example.other', platform='guest', refresh_hz=60, thread_id=2000)]
    decision = analyse(tmp_path, trace(tmp_path / 'explicit.db'), rows=rows)['window_calculations'][0]['frame_decision']
    assert decision['application_selection']['method'] == 'explicit_thread'
    assert {f['thread_id'] for f in decision['candidate_frames']} == {2000}


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'android', 'all'])
def test_aosp_platform_aliases_select_the_same_application(tmp_path, platform):
    rows = [dict(row=2, source_id='s', start_ms=1095, end_ms=1110,
                 application_name='应用显示名', platform=platform, refresh_hz=60)]
    decision = analyse(tmp_path, trace(tmp_path / 'platform.db'), rows=rows)['window_calculations'][0]['frame_decision']
    assert decision['application_selection']['selected_thread_id'] == 1000


def test_equal_load_has_stable_tid_order(tmp_path):
    decision = analyse(tmp_path, trace(tmp_path / 'tie.db', wechat_load=60_000_000))['window_calculations'][0]['frame_decision']
    assert decision['application_selection']['selected_thread_id'] == 1000


def test_missing_scheduler_is_recorded_without_using_frame_duration_as_load(tmp_path):
    path = trace(tmp_path / 'no-scheduler.db')
    with sqlite3.connect(path) as db:
        db.execute('DELETE FROM thread_state')
    selection = analyse(tmp_path, path)['window_calculations'][0]['frame_decision']['application_selection']
    assert selection['selected_thread_id'] == 1000
    assert all(c['running_ns'] == 0 and c['scheduler_observed'] is False for c in selection['candidates'])


def test_selected_app_without_window_frame_does_not_borrow_another_app(tmp_path):
    path = trace(tmp_path / 'outside.db')
    with sqlite3.connect(path) as db:
        db.execute('UPDATE callstack SET ts=900000000,dur=10000000 WHERE callid=1')
    decision = analyse(tmp_path, path)['window_calculations'][0]['frame_decision']
    assert decision['application_selection']['selected_thread_id'] == 1000
    assert decision['candidate_frames'] == []
    assert decision['frame_search_status'] == 'not_found'


def test_no_eligible_app_never_queries_system_callback(tmp_path):
    path = trace(tmp_path / 'system-only.db')
    with sqlite3.connect(path) as db:
        db.execute('DELETE FROM callstack WHERE callid IN (1,2)')
        db.execute('DELETE FROM thread WHERE tid IN (1000,2000)')
        db.execute('DELETE FROM process WHERE pid IN (1000,2000)')
    decision = analyse(tmp_path, path)['window_calculations'][0]['frame_decision']
    assert decision['application_selection']['candidates'] == []
    assert decision['candidate_frames'] == []


def test_busiest_app_without_any_frame_markers_still_owns_the_trace(tmp_path):
    path = trace(tmp_path / 'no-app-frame.db')
    with sqlite3.connect(path) as db:
        db.execute('DELETE FROM callstack WHERE callid=1')
    decision = analyse(tmp_path, path)['window_calculations'][0]['frame_decision']
    assert decision['application_selection']['selected_thread_id'] == 1000
    assert decision['candidate_frames'] == []


def test_buffer_reverse_cannot_replace_the_selected_application(tmp_path):
    from test_native_content_paths import guest_fence_trace
    path = guest_fence_trace(tmp_path / 'reverse.ftrace')
    original = path.read_text('utf8')
    extra = (
        'swapper-0 (0) [001] .... 0.800000000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.tencent.mm next_pid=500 next_prio=120\n'
        'com.tencent.mm-500 (500) [001] .... 0.810000000: print: B|500|Choreographer#doFrame 1\n'
        'com.tencent.mm-500 (500) [001] .... 0.820000000: print: E\n'
        'com.tencent.mm-500 (500) [001] .... 0.980000000: sched_switch: prev_comm=com.tencent.mm prev_pid=500 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120\n')
    path.write_text(extra + original, encoding='utf8')
    source = _source('s', path, platform='guest', sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row = dict(row=2, source_id='s', start_ms=1180, end_ms=1251,
               application_name='应用显示名', platform='guest', refresh_hz=30)
    decision = _execute(tmp_path, [source], kind='fence-gap', rows=[row])['analysis']['window_calculations'][0]['frame_decision']
    assert decision['application_selection']['selected_thread_id'] == 500
    assert decision['candidate_frames'] == []
    assert not decision.get('content_paths')


def test_each_source_uses_its_own_load_ranking(tmp_path):
    paths = [trace(tmp_path / 'a.db'), trace(tmp_path / 'b.db', wechat_load=20_000_000)]
    sources = [_source(str(i), path, format='openharmony_sys_export', platform='guest',
                       sha256=hashlib.sha256(path.read_bytes()).hexdigest()) for i, path in enumerate(paths)]
    rows = [dict(row=i + 2, source_id=str(i), start_ms=1095, end_ms=1110,
                 application_name='应用显示名', platform='guest', refresh_hz=60) for i in range(2)]
    windows = _execute(tmp_path, sources, kind='fence-gap', rows=rows)['analysis']['window_calculations']
    assert [w['frame_decision']['application_selection']['selected_thread_id'] for w in windows] == [1000, 2000]


def test_harmony_callbacks_also_exclude_aosp_system_threads(tmp_path):
    path = trace(tmp_path / 'harmony.db')
    with sqlite3.connect(path) as db:
        db.execute("UPDATE callstack SET name='OnVsyncEvent now:1000000000' WHERE name LIKE 'Choreographer%'")
    source = _source('s', path, format='openharmony_sys_export', platform='harmony',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    row = dict(row=2, source_id='s', start_ms=1095, end_ms=1110,
               application_name='应用显示名', platform='harmony', refresh_hz=60)
    decision = _execute(tmp_path, [source], kind='fence-gap', rows=[row])['analysis']['window_calculations'][0]['frame_decision']
    assert decision['application_selection']['selected_thread_id'] == 1000
    assert {f['thread_id'] for f in decision['candidate_frames']} == {1000}
