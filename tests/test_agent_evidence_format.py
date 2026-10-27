"""Presentation wrappers must not change evidence identity validation."""
import pytest

from test_agent_evidence import bound
from perfsage.workbench.contracts import WorkbenchError


@pytest.mark.parametrize('language', ['json', 'JSON', ''])
def test_complete_json_fence_keeps_verified_evidence(bound, language):
    gate, payload = bound
    gate.accept(payload)
    text = '```' + language + '\n{"status":"refined","event_ids":["e2"],"notes":[]}\n```'
    assert '组件构建' in gate.render(text)


@pytest.mark.parametrize('text', [
    '```json\n{"status":"refined","event_ids":["e999"],"notes":[]}\n```',
    '```json\n{"status":"refined","event_ids":["e2"],"notes":[],"root_cause":"IO"}\n```',
    '说明\n```json\n{"status":"refined","event_ids":["e2"],"notes":[]}\n```',
    '```json\n{"status":"refined","event_ids":["e2"],"notes":[]}\n```\n新结论',
    '```json\n{"status":"refined","event_ids":["e2"],"notes":[]\n```',
])
def test_fence_never_allows_invented_or_malformed_answer(bound, text):
    gate, payload = bound
    gate.accept(payload)
    with pytest.raises(WorkbenchError) as caught:
        gate.render(text)
    assert caught.value.code == 'invalid_agent_answer'


def test_repair_context_lists_only_current_verified_ids(bound):
    gate, payload = bound
    gate.accept(payload)
    assert '"event_ids": ["e1", "e2"]' in gate.instruction(current=True)
    assert '"state": "ready"' in gate.instruction(current=True)
    assert '"state"' not in gate.instruction()


@pytest.mark.parametrize('text,reason', [
    ('private-model-text', 'answer_schema'),
    ('{"status":"refined","event_ids":["e999"],"notes":[]}', 'unknown_event_ids'),
    ('{"status":"refined","event_ids":["e2","e2"],"notes":[]}', 'duplicate_event_ids'),
    ('{"status":"conflict","event_ids":[],"notes":[]}', 'answer_evidence_state'),
])
def test_rejection_logs_safe_reason_without_model_text(bound, caplog, text, reason):
    gate, payload = bound
    gate.accept(payload)
    with pytest.raises(WorkbenchError):
        gate.render(text)
    assert 'reason=' + reason in caplog.text
    assert 'evidence_state=ready verified_events=2' in caplog.text
    assert text not in caplog.text


def test_server_summary_projects_only_verified_facts(bound):
    import json
    gate, payload = bound
    assert json.loads(gate.verified_summary()) == dict(status='insufficient', event_ids=[], notes=[])
    gate.accept(payload)
    answer = json.loads(gate.verified_summary())
    assert answer == dict(status='refined', event_ids=['e1', 'e2'], notes=[])
    text = gate.render(gate.verified_summary())
    assert '组件构建' in text and '脏节点刷新及布局 [1]' in text
    payload['hitrace_evidence']['unbound'] = [dict(reason='ambiguous')]
    gate.accept(payload)
    assert json.loads(gate.verified_summary()) == dict(status='conflict', event_ids=[], notes=[])
    assert '映射存在冲突' in gate.render(gate.verified_summary())


def test_server_summary_bounds_fact_display_without_mutating_evidence(bound):
    import json
    gate, payload = bound
    for index in range(3, 11):
        payload['hitrace_evidence']['events'].append(dict(event_id='e' + str(index), parent_id='e1',
            name='child-' + str(index), start_ns='200', end_ns=str(700 + index), wall_overlap_ns=str(500 + index)))
    gate.accept(payload)
    selected = json.loads(gate.verified_summary())['event_ids']
    assert selected == ['e1', 'e10', 'e9', 'e8', 'e7', 'e6']
    assert len(gate.events) == 10
    gate.render(gate.verified_summary())
