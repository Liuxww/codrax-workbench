"""Run fenced answers through actual LangChain/MCP orchestration."""
import asyncio
from contextlib import asynccontextmanager

import pytest

from perfsage.workbench import agent_chat
from perfsage.workbench.report_query_session import ReportQuerySession
from test_agent_chat import fake_model, MODEL
from test_cause_inquiry import cause_frames
from test_vsync_inquiry import frames
from test_report_followups import reports
from test_workbench_app import service


def run_inquiry(cause_frames, fake_model, monkeypatch, repair):
    from langchain_core.tools import StructuredTool
    app, _, _, job, _ = cause_frames
    q = ReportQuerySession(app.state.store, lambda *args: None)
    received = []

    async def resources():
        return dict(selected_job_id=job, jobs=[dict(id=job)], authorized_trace_sources=[
            dict(asset_id='asset-b', path='G:/codrax_test/synthetic.sys', name='selected.sys', sha256='b' * 64)])

    async def read(*args, **kwargs):
        return q.read(*args, **kwargs)

    async def convert_hitrace_to_sqlite(trace_path: str):
        """Convert the authorized Trace."""
        return dict(sqlite_path='G:/codrax_test/source.db')

    async def query_metrics(sqlite_path: str, indicators: list, start_ms: float, end_ms: float, indicator_params: dict):
        """Query a selected HiTrace window."""
        received.append(dict(start_ms=start_ms, end_ms=end_ms, indicator_params=indicator_params))
        scope = indicator_params['cold_launch_hitrace_calltree']['_evidence_scope']
        marker = scope['event_roots'][0]
        return dict(hitrace_evidence=dict(schema='cause-event-evidence/1',
            scope={key: value for key, value in scope.items() if key != 'event_roots'},
            bindings=[dict(index=0, event_id='e1', start_ns=marker['start_ns'], end_ns=marker['end_ns'])],
            unbound=[], coverage='full', status='ready', events=[dict(event_id='e1', parent_id='e0',
                name='FlushLayoutTask > Measure', start_ns=marker['start_ns'], end_ns=marker['end_ns'],
                wall_overlap_ns=str(int(marker['end_ns']) - int(marker['start_ns'])))]))

    @asynccontextmanager
    async def tools(*args, **kwargs):
        yield [('perf', StructuredTool.from_function(coroutine=fn, name=fn.__name__), 20)
               for fn in (convert_hitrace_to_sqlite, query_metrics)]

    monkeypatch.setattr('perfsage.workbench.agent_mcp.tools_for_turn', tools)
    install, AI = fake_model
    indicator = 'cold_launch_hitrace_calltree'
    responses = [AI(content='', tool_calls=[dict(name=agent_chat.remote_tool_name('perf', 'convert_hitrace_to_sqlite'),
        id='convert', args=dict(trace_path='G:/codrax_test/synthetic.sys'))]),
        AI(content='', tool_calls=[dict(name=agent_chat.remote_tool_name('perf', 'query_metrics'), id='hitrace',
            args=dict(sqlite_path='G:/codrax_test/source.db', indicators=[indicator], start_ms=0, end_ms=1000000,
                indicator_params={indicator: dict(thread_id=999999, windows='[]')}))]),
        AI(content='{"status":"refined","event_ids":["e1"],"notes":[]}')]
    if repair:
        responses.insert(-1, AI(content='{"status":"refined","event_ids":["e999"],"notes":[],"root_cause":"IO"}'))
    install(responses)
    config = agent_chat.validate_config(dict(enabled=True, mcp_servers={'perf': dict(type='stdio',
        command='synthetic', args=[], read_only=True, allowed_tools=['query_metrics', 'convert_hitrace_to_sqlite'])}))

    async def run():
        return [event async for event in agent_chat.reply(config, MODEL, '进一步分析脏节点刷新及布局 的问题', [],
            'inquiry', dict(list_resources=resources, read_report=read, get_trace_source=lambda **kwargs: None), lambda: None)]

    try:
        selected = q.read(job, '定位', filters={'cause': '脏节点刷新及布局'})['observations'][0]
        events = asyncio.run(run())
    finally:
        q.close()
    assert len(received) == 1
    assert received[0]['start_ms'] == selected['start_ns'] / 1e6
    assert received[0]['end_ms'] == selected['end_ns'] / 1e6
    assert received[0]['indicator_params'][indicator]['thread_id'] == selected['thread_id']
    assert events[-1]['type'] == 'result' and 'vsync ID 999' in events[-1]['result']['reply']
    assert 'FlushLayoutTask > Measure' in events[-1]['result']['reply']
    assert not any(event['type'] == 'text' for event in events)
    assert sum(event.get('phase') == 'waiting_model' for event in events) == (4 if repair else 3)


@pytest.mark.parametrize('repair', [False, True])
def test_cause_fenced_answer_and_repair(cause_frames, fake_model, monkeypatch, repair):
    from perfsage.workbench.agent_evidence import EvidenceGate
    install, AI = fake_model
    snapshots = []
    instruction = EvidenceGate.instruction

    def capture(self, *, current=False):
        if current:
            snapshots.append((self.state, set(self.events)))
        return instruction(self, current=current)

    monkeypatch.setattr(EvidenceGate, 'instruction', capture)

    def fenced_model(responses):
        last = responses[-1]
        responses[-1] = last.model_copy(update={'content': '```json\n' + last.content + '\n```'})
        return install(responses)

    run_inquiry(cause_frames, (fenced_model, AI), monkeypatch, repair)
    if repair:
        assert snapshots and all(state == 'ready' and ids == {'e1'} for state, ids in snapshots)


@pytest.mark.parametrize('answer', [
    '',
    '视图创建是因为发生了大量IO，这段是未经核验的模型解释。',
    '{"status":"refined","event_ids":["e999"],"notes":[]}',
])
def test_invalid_final_model_answer_preserves_verified_mcp_facts(cause_frames, fake_model, monkeypatch, answer, caplog):
    from perfsage.workbench import agent_chat
    install, AI = fake_model
    results = []
    reply = agent_chat.reply

    async def capture(*args, **kwargs):
        async for event in reply(*args, **kwargs):
            if event['type'] == 'result':
                results.append(event['result'])
            yield event

    monkeypatch.setattr(agent_chat, 'reply', capture)

    def invalid_model(responses):
        responses[-1] = responses[-1].model_copy(update={'content': answer})
        return install(responses)

    # The harness asserts exactly four calls (including correction), one MCP
    # query, original cause, bound event text, and no public model preview.
    run_inquiry(cause_frames, (invalid_model, AI), monkeypatch, repair=True)
    assert 'agent_evidence_verified_summary' in caplog.text
    assert len(results) == 1
    assert '模型解释未通过校验' in results[0]['reply']
    assert not answer or answer not in results[0]['reply']
    assert 'e999' not in results[0]['reply']


def test_without_verified_evidence_invalid_model_still_fails(cause_frames, fake_model, monkeypatch, caplog):
    from perfsage.workbench.agent_evidence import EvidenceGate
    from perfsage.workbench.contracts import WorkbenchError
    monkeypatch.setattr(EvidenceGate, 'accept', lambda self, result: None)
    with pytest.raises(WorkbenchError) as caught:
        run_inquiry(cause_frames, fake_model, monkeypatch, repair=True)
    assert caught.value.code == 'invalid_agent_answer'
    assert 'agent_evidence_verified_summary' not in caplog.text
