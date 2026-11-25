from types import SimpleNamespace

from perfsage.vnext import operation_frame_work, operation_radar_work, operation_sleep


def test_sleep_deep_scan_uses_frame_threshold_and_keeps_worker_exception(monkeypatch):
    requested = {}
    sources = {name: dict(source_id=name) for name in ('caller', 'worker', 'short', 'invalid')}

    def request(manifest, *_):
        source = manifest['sources'][0]['source_id']
        requested[source] = [scope['analysis_interval'] for scope in manifest['local_scopes']]
        return {}

    monkeypatch.setattr(operation_sleep, '_request', request)
    monkeypatch.setattr(operation_sleep.native_unit, 'implementation_identity', lambda: {})
    monkeypatch.setattr(operation_sleep.native_unit, 'execute', lambda *a, **k: {'analysis': {'findings': []}})
    plan = SimpleNamespace(sources=sources, source_inputs=None, operation_configuration={'jank_detection': {}})
    wake = dict(start_ns=0, state=3, waker_tid=7, detail_min_ns=500_000)
    waits = [
        ('caller', 1, dict(wake, end_ns=500_000)),
        ('worker', 7, dict(start_ns=0, end_ns=1_000_000, worker_scope=True, detail_min_ns=1_000_000)),
        ('short', 1, dict(wake, end_ns=499_999)),
        ('invalid', 1, dict(wake, end_ns=1_000_000, waker_tid=0)),
        ('invalid', 2, dict(wake, end_ns=1_000_000, state=4)),
    ]
    result = operation_sleep.investigate(plan, waits, lambda: None)
    assert requested == {'caller': [dict(start_ns=0, end_ns=500_000)], 'worker': [dict(start_ns=0, end_ns=1_000_000)]}
    assert set(result) == {('caller', 1, 0, 500_000), ('worker', 7, 0, 1_000_000)}


def test_radar_uses_same_frame_threshold_for_caller_and_render_thread(monkeypatch):
    wake = dict(start_ns=1_000_000, end_ns=3_000_000, waker_tid=7, waker_name='RenderThread')
    frame = dict(source_id='trace', thread_id=1, start_ns=30_000_000, frame_id=12, observation_id='target',
                 work={'radar_before_frame': {}})
    work = {'rows': [dict(focal=frame, candidates=[], stage_windows={'trace': (0, 40_000_000)},
                          observation_id='target', side='target', frame_id=12, decision='accepted',
                          execution_id='1', detail_min_ns=500_000)]}
    render = dict(wake, end_ns=4_000_000, render_work={'scheduler_ns': {'sleep_ns': 499_999}})
    render_at_boundary = dict(wake, end_ns=5_000_000, render_work={'scheduler_ns': {'sleep_ns': 500_000}})
    ledger = dict(frames=[dict(frame, identity='target')], findings=[
        dict(direction='target', records=[dict(target_frame='target', comparison={'wait_wakeups': [item]})
                                          for item in (render, render_at_boundary)])])
    monkeypatch.setattr(operation_radar_work, '_project',
                        lambda *a: {'scheduler': {'sleep_ns': 2_000_000}, 'wakeups': [wake], 'dependencies': []})
    requested = []
    monkeypatch.setattr(operation_sleep, 'investigate', lambda plan, waits, check: requested.extend(waits) or {})
    [result] = operation_radar_work.collect(SimpleNamespace(rows={'target': frame}, source_inputs=None), work, work['rows'],
                                            lambda: None, ledger=ledger)
    assert len(requested) == 2
    assert requested[0] == ('trace', 1, dict(wake, detail_min_ns=500_000))
    assert requested[1][:2] == ('trace', 7)
    assert requested[1][2] == dict(start_ns=1_000_000, end_ns=5_000_000, worker_scope=True, detail_min_ns=500_000)
    assert result['focal']['scheduler']['sleep_ns'] == 2_000_000
    assert result['focal']['wakeups'] == [wake]


def test_frame_threshold_is_one_percent_capped_at_one_millisecond():
    assert operation_frame_work.detail_window_min_ns(dict(start_ns=0, end_ns=50_000_000)) == 500_000
    assert operation_frame_work.detail_window_min_ns(dict(start_ns=0, end_ns=100_000_000)) == 1_000_000
    assert operation_frame_work.detail_window_min_ns(dict(start_ns=0, end_ns=200_000_000)) == 1_000_000
