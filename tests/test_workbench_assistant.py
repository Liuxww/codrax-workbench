import pytest
from perfsage.workbench.assistant import plan, validate_plan
from perfsage.workbench.contracts import WorkbenchError

JOB = 'job-' + 'a' * 32


@pytest.mark.parametrize('value', [
    {'action': 'execute', 'code': 'print(1)'},
    {'action': 'jobs', 'query': 'x' * 129},
    {'action': 'jobs', 'status': 'normal'},
    {'action': 'cancel', 'job_id': JOB},
    {'action': 'agents', 'status': 'running'},
    {'action': 'jobs', 'query': []},
])
def test_untrusted_actions_rejected(value):
    with pytest.raises(ValueError):validate_plan(value, 'show tasks')


def test_mutation_needs_explicit_job_and_no_inferred_target():
    assert validate_plan({'action': 'cancel'}, 'stop the current task')['action'] == 'help'
    assert validate_plan({'action': 'cancel', 'job_id': JOB}, 'stop ' + JOB)['job_id'] == JOB


def test_disabled_model_is_explicit_and_never_called():
    assert plan({}, 'show tasks', call=lambda *args: pytest.fail('model called'))['source'] == 'builtin'
    assert plan({}, '查看失败的任务')['plan']['status'] == 'failed'
    assert plan({}, '停止当前任务')['plan']['action'] == 'help'
    assert plan({}, '上传并提交分析')['plan']['action'] == 'help'


@pytest.fixture
def model(monkeypatch):
    monkeypatch.setenv('ASSISTANT_TEST_KEY', 'synthetic')
    return {'llm': {'enabled': True, 'timeout_seconds': 60, 'endpoints': [
        {'id': 'test', 'url': 'https://example.invalid/chat', 'model': 'test', 'api_key_env': 'ASSISTANT_TEST_KEY'}]}}


def test_model_plan_is_bounded_and_contains_no_execution(model):
    seen = []
    def call(endpoint, message, timeout):
        seen.append(timeout)
        return {'action': 'jobs', 'status': 'failed'}
    result = plan(model, 'show failures', call)
    assert seen == [20]
    assert result['plan']['status'] == 'failed'
    assert result['source'] == 'model'


@pytest.mark.parametrize('reply', [{'action': 'cancel', 'job_id': JOB}, {'action': 'jobs', 'url': 'file:///secret'}])
def test_invalid_model_output_never_becomes_an_operation(model, reply):
    with pytest.raises(WorkbenchError) as error:plan(model, 'show tasks', lambda *args: reply)
    assert error.value.code == 'assistant_unavailable'


def test_service_failure_is_sanitized(model):
    def fail(*args):raise RuntimeError('private-token')
    with pytest.raises(WorkbenchError) as error:plan(model, 'show tasks', fail)
    assert 'private-token' not in str(error.value)


@pytest.mark.parametrize('message', ['', 'x' * 257, 1])
def test_message_budget(message):
    with pytest.raises(WorkbenchError):plan({}, message)
