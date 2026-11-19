import asyncio
import json
import time
from threading import Event
from types import SimpleNamespace

import pytest

from perfsage.workbench import codrax_inquiry as inquiry
from perfsage.workbench.inputs import _fingerprint
from test_codrax_inquiry import investigation, invoke, behavior, assert_exited
from test_workbench_app import service


@pytest.mark.parametrize('generic', [False, True])
def test_foreground_keeps_waiting_past_profile_timeout(investigation, generic):
    case = investigation
    behavior(case, 'progress', timeout=.05)
    response = invoke(case, '分析 1000-1040ms 区间内微信应用的性能问题') if generic else invoke(case)
    assert response.status_code == 200, response.text
    assert response.json()['provider'] == 'codrax'
    assert '尚不能确认' in response.json()['reply']
    with case['store'].db() as db:
        config = json.loads(db.execute('SELECT config FROM profiles WHERE id=?', (case['profile'],)).fetchone()[0])
    assert config['codrax']['timeout_seconds'] == .05  # Background policy is unchanged.
    assert not case['app'].state.codrax_dispatch._active


def test_active_process_exits_after_scheduled_call_budget(investigation, monkeypatch, tmp_path):
    case = investigation
    behavior(case, 'progress', timeout=.05)
    with case['store'].db() as db:
        job = dict(db.execute('SELECT * FROM jobs WHERE id=?', (case['job'],)).fetchone())
    endpoint = inquiry._endpoints(case['store'], job)[0]
    prepared = dict(investigation_scope=dict(application_name='微信', time_range=None),
        source=dict(path=str(case['trace']), fingerprint=_fingerprint(case['trace'].stat()),
                    source_identity=dict(kind='content_sha256', key='a'*64)))
    started = time.monotonic()
    advanced = []
    def clock():
        return started + (7200 if advanced else 0)
    def check_session():
        if case['record'].exists():
            advanced.append(True)
    monkeypatch.setattr(inquiry, 'time', SimpleNamespace(monotonic=clock))
    from perfsage.workbench.contracts import WorkbenchError
    with pytest.raises(WorkbenchError) as error:
        asyncio.run(inquiry._execute(endpoint, None, prepared, '分析性能', [], tmp_path,
                                    check_session, Event()))
    assert advanced and error.value.code=='codrax_timeout'
    call = json.loads(case['record'].read_text('utf-8').splitlines()[0])
    assert_exited(call['pid'])


def test_internal_explicit_timeout_still_cleans_up(investigation, tmp_path):
    from perfsage.workbench.contracts import WorkbenchError
    case = investigation
    behavior(case, 'slow')
    with case['store'].db() as db:
        job = dict(db.execute('SELECT * FROM jobs WHERE id=?', (case['job'],)).fetchone())
    endpoint = inquiry._endpoints(case['store'], job)[0]
    prepared = dict(investigation_scope=dict(application_name='微信', time_range=None),
        source=dict(path=str(case['trace']), fingerprint=_fingerprint(case['trace'].stat()),
                    source_identity=dict(kind='content_sha256', key='a'*64)))
    with pytest.raises(WorkbenchError) as error:
        asyncio.run(inquiry._execute(endpoint, .05, prepared, '分析性能', [], tmp_path, lambda: None, Event()))
    assert error.value.code == 'codrax_timeout'
    if case['record'].exists():
        call = json.loads(case['record'].read_text('utf-8').splitlines()[0])
        assert_exited(call['pid'], call['child'])
