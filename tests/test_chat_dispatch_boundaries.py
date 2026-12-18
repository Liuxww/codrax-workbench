"""Existing console/report requests never acquire a Trace-investigation lane."""
import json

import pytest

from perfsage.workbench import agent_chat, codrax_inquiry, performance_inquiry
from perfsage.workbench.chat_router import route
from test_codrax_inquiry import investigation
from test_inquiry_lightweight import client
from test_workbench_app import service
from test_agent_chat import fake_model


TASKS = [
    '创建分析任务', '创建一个微信应用的性能分析任务', '新建CPU性能分析任务',
    '创建微信启动分析任务', '创建微信丢帧分析任务', '提交帧耗时分析任务',
    '分析微信的丢帧', '分析微信启动', '重新分析这个任务',
]
REPORTS = [
    '报告结果是什么', '详细解释报告中的CPU供给不足',
    '为什么报告判定为供给不足', '报告中这帧为什么判定为CPU供给不足',
    '解释报告中的根因来源于什么判定方式', '这个根因的判定依据是什么',
    '这个结论根据什么得出来的', '只根据报告解释根因的判定依据',
    '报告中建议“进一步调查”，这是什么意思',
    '解释报告中的“codrax agent”是什么意思',
    '报告中写读取原始Trace是什么意思',
    '为什么报告中建议核实CPU根因',
    '报告里的进一步调查建议怎么理解',
]


@pytest.mark.parametrize('message', TASKS + REPORTS)
@pytest.mark.parametrize('selected', [None, 'job-' + 'a' * 32])
def test_existing_task_and_report_intents_never_select_codrax(message, selected):
    assert not performance_inquiry.requested(message)
    assert not codrax_inquiry.requested(message)
    target = route(message, [], selected, ['attached-trace'], {}, inquiry_available=True)
    assert target == ('platform' if message in TASKS else 'inquiry')
    if message in REPORTS:
        assert not agent_chat.needs_investigation(message, ['attached-trace'], selected)
        from perfsage.workbench.agent_frame_scope import requested_cause
        assert requested_cause(message) is None


@pytest.mark.parametrize('message', [
    '分析166000-166500ms区间内com.amap.hmapp应用的性能问题',
    '分析启动器应用的性能问题',
    '分析微信的性能问题，不要创建新任务',
    '分析微信的性能问题，生成调查报告',
])
def test_unmatched_performance_still_uses_codrax(message):
    assert performance_inquiry.requested(message)
    assert route(message, [], None, [], {}, inquiry_available=False) == 'inquiry'


@pytest.mark.parametrize('message', [
    '用 codrax agent 核实报告中的判定依据',
    '深入调查这帧的实际阻塞原因',
    '深入分析 vsync ID 500 的供给不足根因',
    '重新分析 vsync ID 500 这一帧',
    '请用 codrax agent 核实报告中“进一步调查”是什么意思',
    '为什么报告中建议核实CPU根因，请用 codrax agent 重新取证',
])
def test_explicit_trace_investigation_still_uses_codrax(message):
    assert codrax_inquiry.requested(message)
    assert route(message, [], 'job-' + 'a' * 32, [], {}, inquiry_available=True) == 'inquiry'


@pytest.mark.parametrize('message,kind,application', [
    ('创建一个微信应用的性能分析任务', None, '微信'),
    ('创建微信丢帧分析任务', 'trace', '微信'),
    ('创建微信启动分析任务', 'startup', '微信'),
    ('创建一个启动器应用的性能分析任务', None, '启动器'),
])
@pytest.mark.parametrize('attachment_count', [0, 1, 2])
def test_creation_uses_existing_form_without_guessing_or_model(message, kind, application, attachment_count):
    from perfsage.workbench.assistant import plan
    def forbidden(*args, **kwargs):
        pytest.fail('clear creation request reached model instead of the existing form')
    datasets = [dict(id='data-' + str(i) * 32, name='input-' + str(i), files=[]) for i in range(attachment_count)]
    result = plan({}, message, call=forbidden, context=dict(datasets=datasets, attachments=datasets, jobs=[], roots=[], profiles=[]))
    assert result['source'] == 'builtin' and result['execution'] == 'review'
    command = result['plan'];parameters = command.get('parameters', {})
    assert parameters['application_name'] == application
    if attachment_count == 1:
        assert command['action'] == 'submit_analysis'
        assert parameters['dataset_ids'] == [datasets[0]['id']]
        assert parameters.get('analysis_kind') == kind
    else:
        assert command['action'] == 'analysis' and not parameters.get('dataset_ids')
        assert parameters.get('analysis_kind') == kind


@pytest.mark.parametrize('message,selected,action', [
    ('查看正在运行的任务', None, 'jobs'),
    ('查看正在运行的任务', 'job-' + 'a' * 32, 'jobs'),
    ('打开报告', 'job-' + 'a' * 32, 'reports'),
    ('打开报告', None, 'chat'),
])
def test_clear_navigation_uses_builtins_and_never_guesses_task(message, selected, action):
    from perfsage.workbench.assistant import plan
    def forbidden(*args, **kwargs):
        pytest.fail('clear navigation reached the model')
    result = plan({}, message, call=forbidden, context=dict(jobs=[], datasets=[], attachments=[], roots=[], profiles=[], selected_job_id=selected))
    assert result['source'] == 'builtin' and result['plan']['action'] == action
    if action == 'jobs':
        assert result['plan']['status'] == 'running' and not result['plan']['job_id']
    if action == 'reports':
        assert result['plan']['job_id'] == selected
    if action == 'chat':
        assert '选择' in result['plan']['reply']


def test_report_advice_reaches_actual_report_graph_not_frame_clarification(service, fake_model, monkeypatch):
    from test_report_followups import publish
    app, browser, headers, project = client(service)
    job, _ = publish(app.state.store, project, 'e', '<p>布局耗时23.34ms，影响12帧。</p>')
    def forbidden(*args, **kwargs):
        pytest.fail('report advice started raw Trace or an isolated worker')
    monkeypatch.setattr(codrax_inquiry, '_execute', forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_trace_sources.trace_grants', forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_process.reply', forbidden)
    install, AI = fake_model
    install([
        AI(content='', tool_calls=[dict(name='read_report', args=dict(job_id=job, question='布局耗时'), id='report')]),
        AI(content='报告显示布局耗时23.34ms，影响12帧；进一步调查属于待补证据，本轮未执行。[1]'),
    ])
    response = browser.post('/api/workbench/v1/chat?stream=false', headers=headers,
        json=dict(message='报告里的进一步调查建议怎么理解', selected_job_id=job))
    assert response.status_code == 200, response.text
    result = response.json()
    assert '23.34ms' in result['reply'] and '请指定一条根因' not in result['reply']
    assert [row['tool'] for row in result['tool_calls']] == ['list_resources', 'read_report', 'read_report']


@pytest.mark.parametrize('stream', [False, True])
def test_http_task_and_report_turns_never_launch_codrax(investigation, service, monkeypatch, stream):
    case = investigation
    app, browser, headers, _ = client(service)
    monkeypatch.setattr(agent_chat, 'available', lambda: True)
    calls = []

    def forbidden(*args, **kwargs):
        pytest.fail('ordinary console/report request started raw Trace preparation or an external worker')

    monkeypatch.setattr(codrax_inquiry, '_execute', forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_trace_sources.trace_grants', forbidden)
    monkeypatch.setattr('perfsage.workbench.agent_process.reply', forbidden)

    def plan(config, message, **kwargs):
        calls.append('task')
        return dict(plan=dict(action='analysis', parameters={}), execution='review')

    async def report(config, model, message, history, mode, handlers, check_session, **kwargs):
        assert config['mcp_servers'] == {}
        assert set(handlers) == {'list_resources', 'read_report'}
        # The mock answers from the fixture's saved finding. Generic questions
        # about what a report means need not match any full-text index terms.
        result = await handlers['read_report'](case['job'], '供给不足')
        assert result['status'] == 'ready', result
        assert result['job_id'] == case['job'] and result['sha256']
        assert any('供给不足' in row['text'] for row in result['excerpts'])
        calls.append('report')
        yield dict(type='result', result=dict(provider='langchain', reply='已有报告结论为供给不足；未保存的判定依据仍为未知。'))

    monkeypatch.setattr('perfsage.workbench.assistant.plan', plan)
    monkeypatch.setattr(agent_chat, 'reply', report)
    with case['store'].db() as db:
        before = [tuple(row) for row in db.execute('SELECT * FROM jobs')]
        dataset = db.execute('SELECT dataset_id FROM jobs WHERE id=?', (case['job'],)).fetchone()[0]
    for message in TASKS + REPORTS:
        previous_calls = len(calls)
        response = browser.post('/api/workbench/v1/chat?stream=' + str(stream).lower(), headers=headers,
            json=dict(message=message, selected_job_id=case['job'], attachment_ids=[dataset], profile_id=case['profile'],
                history=[dict(role='user', content='用 codrax agent 深入调查 vsync ID 500')]))
        assert response.status_code == 200, (message, response.text)
        result = (next(event['result'] for event in map(json.loads, response.text.splitlines()) if event['type'] == 'result')
                  if stream else response.json())
        assert calls[-1] == ('task' if message in TASKS else 'report'), message
        assert len(calls) == previous_calls + 1, message
        assert result['plan']['action'] == 'analysis' if message in TASKS else result['provider'] == 'langchain'
        assert not case['record'].exists()
    assert len(calls) == len(TASKS + REPORTS)
    with case['store'].db() as db:
        assert before == [tuple(row) for row in db.execute('SELECT * FROM jobs')]
