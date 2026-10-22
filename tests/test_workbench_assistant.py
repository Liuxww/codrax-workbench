import pytest
from perfsage.workbench.assistant import plan, validate_plan
from perfsage.workbench.contracts import WorkbenchError

JOB = 'job-' + 'a' * 32


def test_dialog_defaults_follow_explicit_platform_and_duration():
    value=validate_plan({'action':'submit_analysis'},'分析AOSP丢帧，帧长阈值50ms',{})
    assert value['parameters']['frame_platform']=='aosp'
    assert value['parameters']['duration_threshold_ms']==50


def test_explicit_single_trace_request_does_not_wait_for_model(model):
    context={'datasets':[{'id':'input'}],'attachments':[{'id':'input'}]}
    result=plan(model,'帮我分析这个trace的东湖丢帧问题',
                lambda *args:pytest.fail('explicit draft must not call model'),context)
    assert result['source']=='builtin'
    assert result['plan']=={'action':'submit_analysis','status':'','query':'','job_id':'',
                            'parameters':{'dataset_ids':['input'],'analysis_kind':'trace','frame_platform':'aosp'}}


@pytest.mark.parametrize('message',['为什么这个 Trace 分析慢','不要分析这个trace','分析这个trace并取消任务','分析这个trace'])
def test_ambiguous_or_non_action_attachment_request_still_uses_model(model,message):
    context={'datasets':[{'id':'one'},{'id':'two'}],'attachments':[{'id':'one'},{'id':'two'}]}
    seen=[]
    def call(*args):seen.append(args);return {'action':'chat','reply':'请明确需要分析的附件。'}
    assert plan(model,message,call,context)['source']=='model'
    assert len(seen)==1


def test_selected_attachments_can_form_a_comparison_but_not_invent_identities():
    context = {'datasets':[{'id':'data-target'},{'id':'data-baseline'}],
               'attachments':[{'id':'data-target'},{'id':'data-baseline'}]}
    result = plan({'llm':{'enabled':False}}, '对比这两份 AOSP 启动附件', context=context)
    assert result['plan']['action'] == 'submit_analysis'
    assert result['plan']['parameters'] == {'dataset_ids':['data-target','data-baseline'],
                                            'analysis_kind':'startup','frame_platform':'aosp'}
    with pytest.raises(ValueError):
        validate_plan({'action':'analysis','parameters':{'dataset_ids':['data-other']}}, '分析附件', context)
    with pytest.raises(ValueError):
        validate_plan({'action':'analysis','parameters':{'history_ids':['data-target']}}, '分析附件', context)
    assert plan({'llm':{'enabled':False}}, '取消这两份对比', context=context)['plan']['action']=='help'


@pytest.mark.parametrize('action',['archive','load-results'])
def test_result_transfer_requires_explicit_job(action):
    assert validate_plan({'action':action,'job_id':JOB}, action+' '+JOB)['job_id']==JOB
    with pytest.raises(ValueError):validate_plan({'action':action,'job_id':JOB}, '归档所有结果')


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


def test_named_shared_directory_analysis_is_grounded_and_never_calls_model():
    context={'roots':[{'id':'root-safe','label':'1.0.0.1'}]}
    message='分析1.0.0.1目录的global/trace/DH_ADB123/ABC123_20261009005342中的丢帧问题'
    result=plan({},message,lambda *args:pytest.fail('explicit directory invoked model'),context)
    assert result['plan']['action']=='import_directory'
    assert result['plan']['parameters']==dict(root_id='root-safe',relative_path='global/trace/DH_ADB123/ABC123_20261009005342',side='target',analysis_kind='trace')
    ambiguous={'roots':context['roots']+[{'id':'other','label':'1.0.0.1'}]}
    assert plan({},message,context=ambiguous)['plan']['action']=='chat'
    with pytest.raises(ValueError):
        plan({},'分析1.0.0.1目录的../private中的丢帧问题',context=context)


@pytest.mark.parametrize('path',[r'1.0.0.1\global\trace\case_1',r'\\1.0.0.1\global\trace\case_1',
                                '1.0.0.1/global/trace/case_1','//1.0.0.1/global/trace/case_1'])
def test_direct_shared_path_opens_analysis_draft_without_model(model,path):
    context={'roots':[{'id':'root-safe','label':'1.0.0.1'}]}
    message='分析 '+path+' 中的东湖丢帧问题，雷达'
    result=plan(model,message,lambda *args:pytest.fail('literal path must not invoke model'),context)
    parameters=result['plan']['parameters']
    assert result['source']=='builtin' and result['plan']['action']=='import_directory'
    assert parameters['relative_path'].replace('\\','/')==path.lstrip('\\/').replace('\\','/').split('/',1)[1]
    assert parameters['root_id']=='root-safe' and parameters['frame_platform']=='aosp'
    assert parameters['mode']=='jank_event_sync'


def test_bare_shared_path_and_unregistered_or_unsafe_sources():
    context={'roots':[{'id':'root-safe','label':'1.0.0.1'}]}
    assert plan({},r'1.0.0.1\global\trace\case_1',context=context)['plan']['action']=='import_directory'
    assert plan({},r'分析 2.0.0.1\global\trace',context=context)['plan']['action']=='chat'
    with pytest.raises(ValueError):plan({},r'分析 1.0.0.1\..\private',context=context)
    assert plan({},r'不要分析 1.0.0.1\global\trace',context=context)['plan']['action']!='import_directory'


@pytest.mark.parametrize('source',[
    '1.0.0.2服务器的ABC123_20261009005342',
    '1.0.0.2 服务器上的 “ABC123_20261009005342”',
    '1.0.0.2服务器中的global/trace/ABC123_20261009005342',
])
def test_server_source_wording_uses_registered_directory_without_inventing_app(model,source):
    context={'roots':[{'id':'root-safe','label':'1.0.0.2'}]}
    result=plan(model,'帮我分析'+source+'的丢帧问题',
                lambda *args:pytest.fail('server source must not call model'),context)
    assert result['source']=='builtin' and result['plan']['action']=='import_directory'
    assert result['plan']['parameters']==dict(root_id='root-safe',
        relative_path=('global/trace/' if 'global/' in source else '')+'ABC123_20261009005342',
        side='target',analysis_kind='trace')
    assert result['execution']=='review'


def test_server_source_preserves_explicit_app_and_platform():
    context={'roots':[{'id':'root-safe','label':'share','aliases':['1.0.0.2']}]}
    result=plan({},'分析1.0.0.2服务器的ABC123_20261009005342，应用名 com.example.app，东湖丢帧，雷达',context=context)
    assert result['plan']['action']=='import_directory'
    assert result['plan']['parameters']['application_name']=='com.example.app'
    assert result['plan']['parameters']['frame_platform']=='aosp'


def test_server_source_rejects_unknown_ambiguous_unsafe_and_negated_requests():
    message='帮我分析1.0.0.2服务器的ABC123_20261009005342的丢帧问题'
    root={'id':'root-safe','label':'1.0.0.2'}
    assert plan({},message,context={})['plan']['action']=='chat'
    ambiguous={'roots':[root,dict(root,id='other')]}
    assert plan({},message,context=ambiguous)['plan']['action']=='chat'
    context={'roots':[root]}
    for prefix in ('不要','取消','如何'):
        assert plan({},prefix+message,context=context)['plan']['action']!='import_directory'
    with pytest.raises(ValueError):
        plan({},'分析1.0.0.2服务器的../private的丢帧问题',context=context)
    multiple=message+'，以及1.0.0.2服务器的other的丢帧问题'
    assert plan({},multiple,context=context)['plan']['action']=='chat'


@pytest.mark.parametrize('message',['分析 1.0.0.1 版本的鸿蒙丢帧，雷达','分析版本号：1.0.0.1 的鸿蒙丢帧，雷达'])
def test_literal_version_enters_analysis_flow_without_model(model,message):
    result=plan(model,message,lambda *args:pytest.fail('literal version must not invoke model'),{})
    assert result['plan']['action']=='import_version' and result['source']=='builtin'
    assert result['plan']['parameters']==dict(version_name='1.0.0.1',analysis_kind='trace',frame_platform='harmony',mode='jank_event_sync')


def test_version_analysis_defaults_and_literal_selection_boundary():
    result=plan({},'分析产品 QQ音乐 的版本 1.2.3 安卓启动 1s到2s')['plan']
    assert result['action']=='import_version'
    assert result['parameters']['product_name']=='QQ音乐'
    assert result['parameters']['analysis_kind']=='startup'
    assert result['parameters']['time_range']==dict(start_ms=1000,end_ms=2000,
        start_ns='1000000000',end_ns='2000000000',time_basis='trace-auto')
    assert plan({},'如何分析 1.2.3版本')['plan']['action']!='import_version'
    with pytest.raises(ValueError):validate_plan({'action':'import_version','parameters':{'version_name':'invented'}},'分析1.2.3版本')


def test_disabled_model_is_explicit_and_never_called():
    assert plan({}, 'show tasks', call=lambda *args: pytest.fail('model called'))['source'] == 'builtin'
    assert plan({}, '查看失败的任务')['plan']['status'] == 'failed'
    assert plan({}, '停止当前任务')['plan']['action'] == 'help'
    assert plan({}, '上传并提交分析')['plan']['action'] == 'upload'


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


@pytest.mark.parametrize('message', ['', 'x' * 4097, 1])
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
    assert seen==[] and result['plan']['job_id']==JOB
    assert result['execution']=='auto' and result['source']=='builtin'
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


@pytest.mark.parametrize('term',['东湖丢帧','aosp丢帧','AOSP 丢帧','双框架丢帧','安卓丢帧'])
def test_business_frame_aliases_select_aosp_for_builtin_and_model(term,model):
    context={'attachments':[{'id':'dataset-alias'}],'datasets':[{'id':'dataset-alias'}]}
    result=plan(model,'帮我分析这个trace的'+term,lambda *args:pytest.fail('unambiguous attachment invoked model'),context)
    assert result['plan']['parameters']['frame_platform']=='aosp'
    assert result['plan']['parameters']['analysis_kind']=='trace'
    assert 'mode' not in result['plan']['parameters']
    assert validate_plan({'action':'analysis','parameters':{'frame_platform':'all'}},'分析'+term)['parameters']['frame_platform']=='aosp'


def test_frame_alias_does_not_reinterpret_startup_or_ambiguous_platforms():
    from perfsage.workbench.assistant import requested_frame_platform
    assert requested_frame_platform('分析东湖应用启动') is None
    assert requested_frame_platform('分析鸿蒙丢帧')=='harmony'
    assert requested_frame_platform('分析东湖丢帧和鸿蒙丢帧') is None


@pytest.mark.parametrize('text',['分析从1.2s到3.4s的东湖丢帧','分析1.2秒至3.4秒','分析 1.2s ~ 3.4s'])
def test_explicit_seconds_select_window_analysis(text):
    result=validate_plan({'action':'analysis'},text)['parameters']
    assert result['time_range']==dict(start_ms=1200.0,end_ms=3400.0,
        start_ns='1200000000',end_ns='3400000000',time_basis='trace-auto')
    assert result['analysis_kind']=='fence-gap'


def test_startup_seconds_preserve_startup_and_reject_invalid_ranges():
    assert validate_plan({'action':'analysis'},'分析1s到8s的应用启动')['parameters']['analysis_kind']=='startup'
    for text in ('分析2s到1s','分析1s到1s','分析1s到2s和3s到4s'):
        with pytest.raises(ValueError):validate_plan({'action':'analysis'},text)
    assert 'parameters' not in validate_plan({'action':'analysis'},'分析耗时2s的帧')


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
