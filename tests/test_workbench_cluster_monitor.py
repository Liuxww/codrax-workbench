from fastapi.testclient import TestClient
from perfsage.workbench.app import create_app


def test_cluster_requires_login_and_unconfigured_is_explicit(tmp_path):
    app=create_app(tmp_path,hosts=('testserver',),origins=('http://testserver',))
    app.state.auth.create_user('operator','synthetic-password-1234',admin=True)
    with TestClient(app) as client:
        assert client.get('/api/workbench/v1/cluster/nodes').status_code==401
        assert client.get('/api/workbench/v1/cluster/performance').status_code==401
        client.post('/api/workbench/v1/login',json=dict(username='operator',password='synthetic-password-1234'),headers={'Origin':'http://testserver'})
        data=client.get('/api/workbench/v1/cluster/nodes').json()
        assert data['configured'] is False and data['items']==[]
        performance=client.get('/api/workbench/v1/cluster/performance').json()
        assert performance['console']['scope']=='console_analysis_jobs' and performance['cluster'] is None
        assert client.get('/api/workbench/v1/cluster/nodes?limit=101').status_code==400


def test_cluster_backend_failure_does_not_disclose_connection_details(tmp_path):
    class Monitor:
        def snapshot(self,*args):raise RuntimeError('private-host password=secret')
    app=create_app(tmp_path,hosts=('testserver',),origins=('http://testserver',),cluster_monitor=Monitor())
    app.state.auth.create_user('operator','synthetic-password-1234',admin=True)
    with TestClient(app) as client:
        client.post('/api/workbench/v1/login',json=dict(username='operator',password='synthetic-password-1234'),headers={'Origin':'http://testserver'})
        response=client.get('/api/workbench/v1/cluster/nodes')
        assert response.status_code==503 and 'secret' not in response.text and 'private-host' not in response.text
