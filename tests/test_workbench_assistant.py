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


@pytest.mark.parametrize('key', ['synthetic-file-key', ''])
def test_file_key_reaches_request_without_environment(monkeypatch, key):
    import json
    from perfsage.workbench import assistant
    endpoint = {'id': 'file', 'url': 'http://model.invalid/chat', 'model': 'test', 'api_key': key,
                'api_key_env': 'ABSENT_ASSISTANT_KEY'}
    monkeypatch.delenv('ABSENT_ASSISTANT_KEY', raising=False)
    settings = assistant.validate_model_settings({'enabled': True, 'endpoints': [endpoint]})
    requests = []
    class Response:
        def __enter__(self):return self
        def __exit__(self, *args):pass
        def read(self, size):
            return json.dumps({'choices': [{'message': {'content': '{"action":"jobs"}'}}]}).encode()
    def open_request(request, timeout):
        requests.append(request)
        return Response()
    monkeypatch.setattr(assistant, 'urlopen', open_request)
    result = plan({'llm': settings}, '查看任务')
    assert result['source'] == 'model'
    assert requests[0].get_header('Authorization') == ('Bearer ' + key if key else None)
    assert key == '' or key not in json.dumps(result)


@pytest.mark.parametrize('key', [None, 123, 'secret\nheader'])
def test_invalid_file_key_is_sanitized(key):
    from perfsage.workbench.assistant import validate_model_settings
    with pytest.raises(WorkbenchError) as error:
        validate_model_settings({'enabled': True, 'endpoints': [
            {'id': 'file', 'url': 'http://model.invalid/chat', 'model': 'test', 'api_key': key}]})
    assert 'secret' not in str(error.value)


@pytest.mark.parametrize('message', ['', 'x' * 257, 1])
def test_message_budget(message):
    with pytest.raises(WorkbenchError):plan({}, message)
