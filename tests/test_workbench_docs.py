"""Swagger uses the existing service boundary and leaves application CSP intact."""
from fastapi.testclient import TestClient
from perfsage.workbench.app import create_app


def test_swagger_and_openapi_are_available_without_weakening_the_workbench(tmp_path):
    app=create_app(tmp_path,hosts=('testserver',),origins=('http://testserver',))
    with TestClient(app) as client:
        docs=client.get('/docs')
        assert docs.status_code==200
        assert 'SwaggerUIBundle' in docs.text and "url: '/openapi.json'" in docs.text
        policy=docs.headers['content-security-policy']
        assert 'https://cdn.jsdelivr.net' in policy and "'unsafe-inline'" in policy
        schema=client.get('/openapi.json')
        assert schema.status_code==200
        assert schema.json()['info']['title']=='codrax API'
        paths=schema.json()['paths']
        for route in ('/api/workbench/v1/login','/api/workbench/v1/projects/{project}/datasets',
                      '/api/workbench/v1/projects/{project}/jobs','/api/workbench/v1/jobs/{job_id}/artifacts'):
            assert route in paths
        login=paths['/api/workbench/v1/login']['post']['requestBody']
        assert login['required'] is True
        credentials=login['content']['application/json']['schema']
        assert set(credentials['required'])=={'username','password'}
        assert credentials['properties']['password']['format']=='password'
        assert client.get('/api/workbench/v1/projects').status_code==401
        assert client.get('/redoc').status_code==404
        page=client.get('/')
        assert page.status_code==200
        assert 'cdn.jsdelivr.net' not in page.headers['content-security-policy']
        assert "'unsafe-inline'" not in page.headers['content-security-policy']
        assert client.get('/docs',headers={'Host':'untrusted.example'}).status_code==400


def test_documented_login_sets_session_and_returns_csrf(tmp_path):
    app=create_app(tmp_path,hosts=('testserver',),origins=('http://testserver',))
    app.state.auth.create_user('swagger-user','synthetic-password-1234')
    with TestClient(app) as client:
        headers={'Origin':'http://testserver'}
        invalid=client.post('/api/workbench/v1/login',json={'username':'swagger-user'},headers=headers)
        assert invalid.status_code==422 and invalid.json()['error_code']=='missing_fields'
        response=client.post('/api/workbench/v1/login',json={
            'username':'swagger-user','password':'synthetic-password-1234'},headers=headers)
        assert response.status_code==200,response.text
        assert response.json()['csrf'] and response.json()['user']['username']=='swagger-user'
        assert client.cookies.get('perfsage_session')
        assert client.get('/api/workbench/v1/session').json()['csrf']==response.json()['csrf']
