"""Only budget reservation is ordered; slow plan assembly must not block peers."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from perfsage import native_unit
from perfsage.vnext import native_tools


def test_slow_materialization_does_not_hold_the_next_budget_reservation(tmp_path, monkeypatch):
    slow = Event()
    later = Event()
    cancelled = Event()
    reservations = []

    def materialize(unit):
        if unit == '0':
            slow.set()
            assert later.wait(3), 'slow plan assembly held ordered admission'
        else:
            assert slow.wait(3)
            later.set()
        return dict(plan_identity='plan-' + unit, codrax=[], io={'records': []})

    def native(action, outcome, cancelled, **fields):
        unit = outcome['unit_identity']
        if action == 'prepare':
            return {'unit_identity': unit}
        if action in ('reserve', 'plan'):
            assert fields['state'].get('spent', 0) == len(reservations)
            reservations.append(unit)
            response = dict(state={'spent': len(reservations)}, reservation={'unit_identity': unit})
            if action == 'plan':
                response['plan'] = materialize(unit)
            return response
        if action == 'materialize':
            return materialize(unit)
        assert action == 'apply'
        return outcome

    monkeypatch.setattr(native_tools, '_native', native)
    session = native_tools.ToolSession(tmp_path, codrax={}, io_conversion={}, cancelled=cancelled.is_set)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(session.run, 0, {'unit_identity': '0'}, [])
        assert slow.wait(3)
        second = pool.submit(session.run, 1, {'unit_identity': '1'}, [])
        try:
            assert first.result(timeout=5) == {'unit_identity': '0'}
            assert second.result(timeout=5) == {'unit_identity': '1'}
        finally:
            cancelled.set()
            with session.condition:
                session.condition.notify_all()
    assert reservations == ['0', '1']
    assert session.state == {'spent': 2}


def test_cancel_while_waiting_does_not_commit_prepared_reservation(tmp_path, monkeypatch):
    prepared = Event()
    cancelled = Event()
    calls = []

    def native(action, outcome, check, **fields):
        calls.append(action)
        assert action == 'prepare'
        prepared.set()
        return {'unit_identity': 'later'}

    monkeypatch.setattr(native_tools, '_native', native)
    session = native_tools.ToolSession(tmp_path, codrax={}, io_conversion={}, cancelled=cancelled.is_set)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(session.run, 1, {'unit_identity': 'later'}, [])
        assert prepared.wait(3)
        cancelled.set()
        with session.condition:
            session.condition.notify_all()
        with pytest.raises(native_unit.NativeUnitCancelled):
            future.result(timeout=3)
    assert calls == ['prepare']
    assert session.state == {}
    assert not session.admission.exists()


def test_native_split_plan_matches_legacy_plan_state_and_replay(tmp_path):
    from copy import deepcopy
    from test_native_tool_boundary import unresolved

    original = unresolved(tmp_path)
    state = {}
    for index in range(40):
        outcome = deepcopy(original)
        unit = 'unit-' + str(index)
        outcome['unit_identity'] = outcome['receipt']['unit_identity'] = unit
        for metric in outcome['analysis']['metrics']:
            metric['metric_id'] = 'metric-' + str(index)
        for finding in outcome['analysis']['findings']:
            finding.update(metric_id='metric-' + str(index), observation_id='obs-' + str(index))
        for candidate in outcome['receipt']['payload']['candidate_facts']['records']:
            candidate.update(metric_id='metric-' + str(index), observation_id='obs-' + str(index))
        expected = native_tools._native('plan', outcome, lambda: False, state=state)
        prepared = native_tools._native('prepare', outcome, lambda: False)
        assert not set(prepared) & {'findings', 'io', 'preanalysis'}
        actual = native_tools._native('reserve', outcome, lambda: False, prepared=prepared, state=state)
        plan = native_tools._native('materialize', outcome, lambda: False, reservation=actual['reservation'])
        assert actual['state'] == expected['state']
        assert plan == expected['plan']
        state = actual['state']
        assert native_tools._native('reserve', outcome, lambda: False, prepared=prepared, state=state) == actual
    assert state['admitted'] == 4


def test_owned_split_plan_apply_and_checkpoint_match_full_transport(tmp_path):
    from contextlib import nullcontext
    from test_native_result_stream import owned_request,without_probe_timings
    from test_native_tool_boundary import reply
    from perfsage.vnext.native_checkpoints import _load_outcome, _save_native_checkpoint, durable_outcome

    request, original = owned_request(tmp_path)
    expected = native_tools._native('plan', original, lambda: False, state={})
    expected_result = native_tools._native('apply', original, lambda: False,
                                         plan=expected['plan'], replies=reply(expected['plan']))
    with native_unit.execute_owned(request) as owned:
        prepared = native_tools._native('prepare', owned, lambda: False)
        reserved = native_tools._native('reserve', owned, lambda: False, prepared=prepared, state={})
        plan = native_tools._native('materialize', owned, lambda: False, reservation=reserved['reservation'])
        assert without_probe_timings(plan) == without_probe_timings(expected['plan']) and reserved['state'] == expected['state']
        native_tools._native('apply', owned, lambda: False, plan=plan, replies=reply(plan))
        reference, _ = _save_native_checkpoint(tmp_path / 'saved', request, nullcontext,
                                              lambda: False, producer=owned.write_checkpoint)
        assert without_probe_timings(_load_outcome(reference)) == without_probe_timings(durable_outcome(expected_result))


def test_materialization_failure_replays_committed_budget_once(tmp_path, monkeypatch):
    import json
    from test_native_tool_boundary import unresolved
    from perfsage.vnext import codrax_runner

    outcome = unresolved(tmp_path)
    real = native_tools._native
    config = dict(enabled=True, executables=[{'id': 'fake', 'path': 'unused'}], timeout_seconds=1)
    monkeypatch.setattr(codrax_runner, '_execute', lambda *args, **kwargs:
                        {'result': {'status': 'unknown', 'conclusions': []}})
    session = native_tools.ToolSession(tmp_path / 'tools', codrax=config, io_conversion={}, cancelled=lambda: False)

    def broken(action, *args, **kwargs):
        if action == 'materialize':raise OSError('plan materialization failure')
        return real(action, *args, **kwargs)

    monkeypatch.setattr(native_tools, '_native', broken)
    with pytest.raises(OSError, match='materialization failure'):
        session.run(0, outcome, [])
    saved = json.loads(session.admission.read_text())
    assert saved['admitted'] == 1
    monkeypatch.setattr(native_tools, '_native', real)
    recovered = native_tools.ToolSession(tmp_path / 'tools', codrax=config, io_conversion={}, cancelled=lambda: False)
    recovered.run(0, outcome, [])
    assert json.loads(session.admission.read_text()) == saved


def test_old_library_cannot_silently_use_sequential_tool_plan(monkeypatch):
    class Library:
        pass
    monkeypatch.setattr(native_unit, 'available_library', lambda: Library())
    with pytest.raises(native_unit.NativeUnitUnavailable, match='配套构建'):
        native_unit.require_tool_pipeline()


@pytest.mark.parametrize('count', [8, 32])
def test_batch_materializes_concurrently_but_reserves_in_original_order(tmp_path, monkeypatch, count):
    from threading import Lock

    full = Event()
    cancelled = Event()
    lock = Lock()
    entered = []
    reserved = []

    def native(action, outcome, check, **fields):
        unit = outcome['unit_identity']
        if action == 'prepare':return {'unit_identity': unit}
        if action == 'reserve':
            assert fields['state'].get('spent', 0) == len(reserved)
            reserved.append(unit)
            return dict(state={'spent': len(reserved)}, reservation={'unit_identity': unit})
        if action == 'materialize':
            with lock:
                entered.append(unit)
                if len(entered) == count:full.set()
            assert full.wait(5), 'request materialization remained serialized'
            return dict(plan_identity='plan-' + unit, codrax=[], io={'records': []})
        assert action == 'apply'
        return outcome

    monkeypatch.setattr(native_tools, '_native', native)
    session = native_tools.ToolSession(tmp_path, codrax={}, io_conversion={}, cancelled=cancelled.is_set)
    with ThreadPoolExecutor(max_workers=count) as pool:
        futures = [pool.submit(session.run, i, {'unit_identity': str(i)}, []) for i in range(count)]
        try:
            results = [future.result(timeout=10) for future in futures]
        finally:
            cancelled.set()
            with session.condition:session.condition.notify_all()
    assert results == [{'unit_identity': str(i)} for i in range(count)]
    assert reserved == [str(i) for i in range(count)]
    assert len(entered) == count


def test_control_phases_keep_rss_diagnostics_without_full_process_uss_scan(tmp_path, monkeypatch):
    import psutil
    from test_native_tool_boundary import unresolved

    outcome = unresolved(tmp_path)
    real_process = psutil.Process
    full_scans = []
    rss_samples = []

    class Process:
        def __init__(self, pid):
            self.process = real_process(pid)
            self.pid = pid
        def memory_info(self):
            value = self.process.memory_info()
            rss_samples.append(value.rss)
            return value
        def memory_full_info(self):
            full_scans.append(True)
            return self.process.memory_full_info()

    monkeypatch.setattr(psutil, 'Process', Process)
    prepared = native_tools._native('prepare', outcome, lambda: False)
    reserved = native_tools._native('reserve', outcome, lambda: False, prepared=prepared, state={})
    assert reserved['state']['admitted'] == 1
    assert rss_samples and all(value > 0 for value in rss_samples)
    assert full_scans == [], 'metadata-only budget operations scanned the entire process working set'
