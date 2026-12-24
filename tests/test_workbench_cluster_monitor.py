from fastapi.testclient import TestClient
from perfsage.workbench.app import create_app


def test_cluster_requires_login_and_unconfigured_is_explicit(tmp_path):
    app=create_app(tmp_path,hosts=('testserver',),origins=('http://testserver',))
    app.state.auth.create_user('operator','synthetic-password-1234',admin=True)
    with TestClient(app) as client:
        assert client.get('/api/workbench/v1/cluster/nodes').status_code==401
        assert client.get('/api/workbench/v1/cluster/performance').status_code==401
        assert client.get('/api/workbench/v1/cluster/storage').status_code==401
        client.post('/api/workbench/v1/login',json=dict(username='operator',password='synthetic-password-1234'),headers={'Origin':'http://testserver'})
        data=client.get('/api/workbench/v1/cluster/nodes').json()
        assert data['configured'] is False and data['items']==[]
        performance=client.get('/api/workbench/v1/cluster/performance').json()
        assert performance['console']['scope']=='console_analysis_jobs' and performance['cluster'] is None
        assert not performance['workbench_agent']['enabled']
        assert performance['workbench_agent']['running_calls']==0
        assert client.get('/api/workbench/v1/cluster/nodes?limit=101').status_code==400


def test_cluster_cabinets_are_cached_and_do_not_scan_or_block_jobs(tmp_path,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from perfsage.workbench import maintenance
    storage=dict(traces=str(tmp_path/'missing'),results=str(tmp_path),
                 shared_traces_roots=[str(tmp_path),str(tmp_path/'other')],completed_frames_roots=[str(tmp_path)])
    app=create_app(tmp_path/'workspace',hosts=('testserver',),origins=('http://testserver',),storage=storage)
    app.state.auth.create_user('reader','synthetic-password-1234')
    entered,release=Event(),Event()
    calls=[]
    real=maintenance.filesystem_usage
    def slow(store,archives):
        calls.append(1)
        entered.set()
        assert release.wait(5)
        return real(store,archives)
    monkeypatch.setattr(maintenance,'filesystem_usage',slow)
    monkeypatch.setattr(maintenance,'inventory',lambda *_: (_ for _ in ()).throw(AssertionError('inventory scan')))
    url='/api/workbench/v1/cluster/storage'
    with TestClient(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
        client.post('/api/workbench/v1/login',json=dict(username='reader',password='synthetic-password-1234'),headers={'Origin':'http://testserver'})
        first=pool.submit(client.get,url)
        try:
            assert entered.wait(3)
            assert client.get(url).status_code==503
            assert client.get('/api/workbench/v1/cluster/performance').status_code==200
        finally:release.set()
        result=first.result().json()
        assert result==client.get(url).json() and len(calls)==1
        assert tmp_path.name not in str(result)
        disks=result['filesystems']
        assert disks['traces']==disks['shared_traces_roots:2']==dict(unavailable=True)
        assert all(disks[key]['total_bytes']>=disks[key]['free_bytes']>0 for key in
                   ('workspace','results','shared_traces_roots:1','completed_frames_roots:1'))


def test_cluster_backend_failure_does_not_disclose_connection_details(tmp_path):
    class Monitor:
        def snapshot(self,*args):raise RuntimeError('private-host password=secret')
    app=create_app(tmp_path,hosts=('testserver',),origins=('http://testserver',),cluster_monitor=Monitor())
    app.state.auth.create_user('operator','synthetic-password-1234',admin=True)
    with TestClient(app) as client:
        client.post('/api/workbench/v1/login',json=dict(username='operator',password='synthetic-password-1234'),headers={'Origin':'http://testserver'})
        response=client.get('/api/workbench/v1/cluster/nodes')
        assert response.status_code==503 and 'secret' not in response.text and 'private-host' not in response.text
