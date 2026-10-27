import json
import pytest
from perfsage.workbench.deployment import load_deployment
from perfsage.workbench.contracts import WorkbenchError


def test_deployment_accepts_explicit_unlimited_task_duration(tmp_path):
    settings=load_deployment(config(tmp_path,limits=dict(task_timeout_seconds=None)),8765)
    assert settings['limits']['task_timeout_seconds'] is None


@pytest.mark.parametrize('key,value',[
    ('task_timeout_seconds',0),('task_timeout_seconds',-1),('task_timeout_seconds',False),
    ('task_timeout_seconds','none'),('task_timeout_seconds',1.5),('workers',None),
    ('max_tree_rss_bytes',None),
])
def test_unlimited_task_duration_does_not_relax_other_limit_validation(tmp_path,key,value):
    with pytest.raises(WorkbenchError,match='invalid_deployment_limits'):
        load_deployment(config(tmp_path,limits={key:value}),8765)


def config(tmp_path,**extra):
    path=tmp_path/'deployment.json'
    value=dict(schema='workbench-deployment/1',allowed_hosts=['perf.example.internal'],allowed_origins=['https://perf.example.internal'],secure_cookies=True)
    value.update(extra);path.write_text(json.dumps(value),encoding='utf-8');return path


def test_explicit_https_boundary_does_not_configure_network(tmp_path):
    settings=load_deployment(config(tmp_path,limits={'max_tasks':1}),8765)
    assert settings['secure'] and settings['hosts']==('perf.example.internal',)
    assert 'bind' not in settings


def test_central_codrax_settings_are_optional_and_pass_to_startup(tmp_path):
    assert 'codrax' not in load_deployment(config(tmp_path),8765)
    endpoints={'enabled':True,'executables':[{'id':'one','path':'/opt/tools/codrax'}]}
    assert load_deployment(config(tmp_path,codrax=endpoints),8765)['codrax']==endpoints
    with pytest.raises(WorkbenchError):load_deployment(config(tmp_path,codrax=[]),8765)


def test_assistant_file_settings_are_optional_and_explicit(tmp_path,monkeypatch):
    assert 'assistant_model' not in load_deployment(config(tmp_path),8765)
    assert load_deployment(config(tmp_path,assistant_model={'enabled':False}),8765)['assistant_model']=={'enabled':False}
    monkeypatch.setenv('SYNTHETIC_ASSISTANT_KEY','synthetic')
    model={'enabled':True,'timeout_seconds':15,'endpoints':[{
        'id':'dialogue','url':'https://model.invalid/v1/chat/completions','model':'synthetic','api_key_env':'SYNTHETIC_ASSISTANT_KEY'}]}
    assert load_deployment(config(tmp_path,assistant_model=model),8765)['assistant_model']==model
    model['endpoints'][0].pop('api_key_env')
    model['endpoints'][0]['api_key']='synthetic-file-key'
    assert load_deployment(config(tmp_path,assistant_model=model),8765)['assistant_model']==model
    model['endpoints'][0]['url']='http://7.12.34.56:8000/v1/chat/completions'
    assert load_deployment(config(tmp_path,assistant_model=model),8765)['assistant_model']==model


@pytest.mark.parametrize('model',[None,{}, {'enabled':'yes'}, {'enabled':True,'timeout_seconds':21,'endpoints':[]},
    {'enabled':True,'endpoints':[{'id':'test','url':'http://model.invalid','model':'test','api_key_env':'MISSING_SYNTHETIC_KEY'}]}])
def test_invalid_assistant_file_settings_fail_at_startup(tmp_path,model):
    with pytest.raises(WorkbenchError) as error:load_deployment(config(tmp_path,assistant_model=model),8765)
    assert error.value.code=='invalid_assistant_config'


@pytest.mark.parametrize('extra',[{'allowed_hosts':['*']},{'allowed_origins':['http://perf.example.internal']},{'secure_cookies':False},{'limits':{'workers':True}},{'bind':'0.0.0.0'}])
def test_untrusted_deployment_settings_rejected(tmp_path,extra):
    with pytest.raises(WorkbenchError):load_deployment(config(tmp_path,**extra),8765)


@pytest.mark.parametrize('host',['10.2.3.4','172.16.2.3:8080','192.168.1.2'])
def test_explicit_private_ip_http_deployment(tmp_path,host):
    path=config(tmp_path,allowed_hosts=[host],allowed_origins=['http://'+host],secure_cookies=False,allow_intranet_http=True)
    result=load_deployment(path,8765)
    assert not result['secure'] and result['hosts']==(host,)


@pytest.mark.parametrize('host',['8.8.8.8','169.254.1.2','192.0.2.4','company.internal','10.2.3.4:bad'])
def test_http_requires_literal_private_ip_and_valid_port(tmp_path,host):
    with pytest.raises(WorkbenchError):load_deployment(config(tmp_path,allowed_hosts=[host],allowed_origins=['http://'+host],secure_cookies=False,allow_intranet_http=True),8765)


def test_intranet_http_flag_is_explicit_and_not_combined_with_secure_cookie(tmp_path):
    for flag in ('yes',1,None):
        with pytest.raises(WorkbenchError):load_deployment(config(tmp_path,allow_intranet_http=flag),8765)
    with pytest.raises(WorkbenchError):load_deployment(config(tmp_path,allow_intranet_http=True),8765)


@pytest.mark.parametrize('host',['7.12.34.56','100.64.1.2:8080'])
def test_non_rfc_company_requires_explicit_opt_in(tmp_path,host):
    values=dict(allowed_hosts=[host],allowed_origins=['http://'+host],secure_cookies=False,allow_intranet_http=True)
    with pytest.raises(WorkbenchError):load_deployment(config(tmp_path,**values),8765)
    assert load_deployment(config(tmp_path,allow_company_http=True,**values),8765)['hosts']==(host,)
    for flag in ('yes',1,None):
        with pytest.raises(WorkbenchError):load_deployment(config(tmp_path,allow_company_http=flag,**values),8765)
    values['allow_intranet_http']=False
    with pytest.raises(WorkbenchError):load_deployment(config(tmp_path,allow_company_http=True,**values),8765)


@pytest.mark.parametrize('host',['0.1.2.3','127.0.0.1','169.254.1.2','224.0.0.1','240.1.2.3','company.internal','7.1.2.3:0','[::1]'])
def test_company_override_is_not_an_arbitrary_http_origin(tmp_path,host):
    with pytest.raises(WorkbenchError):load_deployment(config(tmp_path,allowed_hosts=[host],allowed_origins=['http://'+host],secure_cookies=False,allow_intranet_http=True,allow_company_http=True),8765)


def test_private_http_login_cookie_origin_and_host_are_consistent(tmp_path):
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    settings=load_deployment(config(tmp_path,allowed_hosts=['10.2.3.4:8080'],allowed_origins=['http://10.2.3.4:8080'],secure_cookies=False,allow_intranet_http=True),8765)
    app=create_app(tmp_path/'shared',**settings)
    app.state.auth.create_user('operator','synthetic-http-password')
    client=TestClient(app,base_url='http://10.2.3.4:8080')
    login=client.post('/api/workbench/v1/login',json={'username':'operator','password':'synthetic-http-password'},headers={'Origin':'http://10.2.3.4:8080'})
    assert login.status_code==200
    cookie=login.headers['set-cookie'].lower()
    assert 'secure' not in cookie and 'httponly' in cookie and 'samesite=strict' in cookie
    headers={'Origin':'http://10.2.3.4:8080','X-CSRF-Token':login.json()['csrf']}
    assert client.post('/api/workbench/v1/projects',json={'name':'HTTP project'},headers=headers).status_code==200
    assert client.get('/api/workbench/v1/projects').status_code==200
    assert client.get('/api/workbench/v1/projects',headers={'Host':'evil.example'}).status_code==400
    headers['Origin']='http://10.2.3.5:8080'
    assert client.post('/api/workbench/v1/projects',json={'name':'bad'},headers=headers).status_code==403
