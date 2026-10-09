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
    assert seen == [60]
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


def test_dialogue_and_context_are_plain_data(model):
    seen=[]
    def call(endpoint,message,timeout,context):
        seen.append(context);return {'action':'chat','reply':'可以从数据接入页上传 Excel。'}
    result=plan(model,'如何上传？',call,history=[{'role':'user','content':'我准备了一份Excel'}])
    assert result['plan']=={'action':'chat','reply':'可以从数据接入页上传 Excel。'}
    assert seen[0]['conversation'][0]['content']=='我准备了一份Excel'
    with pytest.raises(ValueError):validate_plan({'action':'chat','reply':'已停止','job_id':JOB},'你好')
    with pytest.raises(WorkbenchError):plan(model,'你好',call,history=[{'role':'user','content':'api_key:private'}])


@pytest.mark.parametrize('status,expected',[(401,'鉴权'),(429,'限流'),(404,'端点')])
def test_http_diagnostics_are_specific_and_sanitized(model,status,expected):
    from urllib.error import HTTPError
    def call(*args):raise HTTPError('http://private-token',status,'private-token',{},None)
    with pytest.raises(WorkbenchError) as error:plan(model,'你好',call)
    assert expected in str(error.value) and 'private-token' not in str(error.value)


@pytest.mark.parametrize('content', ['{"action":"jobs"}', '```json\n{"action":"jobs","query":null,"status":null}\n```', '```JSON{"action":"jobs"}```'])
@pytest.mark.parametrize('key', ['synthetic-file-key', ''])
def test_file_key_reaches_request_without_environment(monkeypatch, key, content):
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
            return json.dumps({'choices': [{'message': {'content': content}}]}).encode()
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


def test_past_execution_is_not_current_running_status(model):
    result = plan(model, '帮我找一下今天早上的运行的分析任务', lambda *args: {'action': 'jobs'})['plan']
    assert result == dict(action='jobs', status='', query='', job_id='', period='today_morning', kind='analysis', time_basis='started')
    assert validate_plan({'action': 'jobs'}, '查看今天提交的任务')['time_basis'] == 'created'


@pytest.mark.parametrize('reply', [dict(action='jobs', period='tomorrow'), dict(action='jobs', kind='code'), dict(action='agents', period='today')])
def test_invalid_time_filters_rejected(reply):
    with pytest.raises(ValueError):validate_plan(reply, '查看今天的任务')


@pytest.mark.parametrize('action', ['datasets','profiles','roots','resources','audit','accounts','password','account','logout','refresh','more_jobs','more_datasets','submit_analysis','import_directory','model_info'])
def test_registered_controls_are_data_only(action):
    assert validate_plan({'action':action}, '测试操作')['action'] == action


def test_open_task_must_be_explicitly_referenced():
    context={'selected_job_id':JOB,'jobs':[{'id':JOB}]}
    assert validate_plan({'action':'reports'},'下载这个报告',context)['job_id']==JOB
    assert validate_plan({'action':'cancel'},'停止这个任务',context)['job_id']==JOB
    assert validate_plan({'action':'cancel'},'停止任务',context)['target_required']
    with pytest.raises(ValueError):validate_plan({'action':'cancel','job_id':JOB},'停止任务',context)
    assert validate_plan({'action':'resume','job_id':JOB},JOB[-8:]+'恢复',context)['job_id']==JOB


def test_only_explicit_known_form_resources_and_history_can_be_selected():
    context={'datasets':[{'id':'dataset-a'}],'profiles':[{'id':'profile-a','name':'默认分析'}]}
    message='使用 dataset-a 和默认分析，历史 history-a'
    value={'action':'analysis','parameters':{'dataset_ids':['dataset-a'],'profile_id':'profile-a','history_ids':['history-a'],'mode':'present_fence'}}
    assert validate_plan(value,message,context)['parameters']==value['parameters']
    with pytest.raises(ValueError):validate_plan(value,'帮我分析',context)
    with pytest.raises(ValueError):validate_plan({'action':'analysis','parameters':{'code':'anything'}},message,context)
    with pytest.raises(ValueError):validate_plan({'action':'directory','parameters':{'relative_path':'../private'}},'../private',context)


def test_context_is_supplied_to_model_but_not_returned(model):
    context={'jobs':[{'id':JOB}],'selected_job_id':JOB}
    seen=[]
    def call(endpoint,message,timeout,resources):
        seen.append(resources);return {'action':'job'}
    result=plan(model,'查看这个任务',call,context)
    assert seen==[context] and result['plan']['job_id']==JOB
    assert 'context' not in result


def test_account_target_and_credentials_never_go_to_model(model):
    context={'accounts':[{'id':'usr-synthetic','username':'synthetic','enabled':1}]}
    result=validate_plan({'action':'disable_account','parameters':{'account_id':'usr-synthetic'}},'禁用 synthetic',context)
    assert result['parameters']['account_id']=='usr-synthetic'
    with pytest.raises(ValueError):validate_plan({'action':'disable_account','parameters':{'account_id':'usr-synthetic'}},'禁用其他用户',context)
    with pytest.raises(WorkbenchError) as error:
        plan(model,'密码：private-credential',lambda *args:pytest.fail('credential reached model'))
    assert error.value.code=='assistant_sensitive_input'


def test_optional_empty_parameters_preserve_current_form_and_history():
    assert 'parameters' not in validate_plan({'action':'submit_analysis','parameters':None},'按当前表单提交分析')
    result=validate_plan({'action':'submit_analysis','parameters':{'dataset_ids':[],'profile_id':None,'history_ids':[]}},'按当前表单提交分析')
    assert 'parameters' not in result
    assert validate_plan({'action':'analysis','parameters':{'history_ids':[]}},'不使用历史')['parameters']=={'history_ids':[]}


def test_deepseek_operation_selection_disables_thinking_and_rejects_truncation(monkeypatch):
    import json
    from perfsage.workbench import assistant
    endpoint={'id':'test','url':'http://model.invalid/chat','model':'deepseek-flash','api_key':''}
    seen=[]
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,size):return json.dumps({'choices':[{'finish_reason':'length','message':{'content':'{"action":"jobs"}'}}]}).encode()
    def open_request(request,timeout):seen.append(json.loads(request.data));return Response()
    monkeypatch.setattr(assistant,'urlopen',open_request)
    with pytest.raises(WorkbenchError) as error:plan({'llm':{'enabled':True,'endpoints':[endpoint]}},'查看任务')
    assert '截断' in str(error.value)
    assert seen[0]['thinking']=={'type':'disabled'} and seen[0]['response_format']=={'type':'json_object'}
