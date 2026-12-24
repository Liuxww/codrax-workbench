import json
import hashlib
import io
from zipfile import ZipFile
from pathlib import Path
from threading import Barrier,Event,Lock
import pytest
from test_workbench_version_paths import local_tool,download_server,configure_paths
from test_workbench_version_flow import service,group,run_prepare,TRACE
from perfsage.workbench import worker
from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
from perfsage.vnext.configuration import load_configuration


@pytest.mark.parametrize('same_case,resume,paired,cpu,downloads',[
    (False,False,False,2,2),(True,False,False,2,2),(False,'retained',False,2,2),
    (False,'immediate',False,2,2),(True,False,True,2,2),
    (True,False,False,1,4)])
def test_real_pipeline_bounds_case_prefetch_parallel_download_and_deletes_committed_raw(tmp_path,local_tool,download_server,monkeypatch,same_case,resume,paired,cpu,downloads):
    import test_workbench_version_paths
    if resume=='retained':
        monkeypatch.setenv('CODRAX_TRACE_RECOVERY_HOURS','72')
    elif resume=='immediate':
        monkeypatch.delenv('CODRAX_TRACE_RECOVERY_HOURS',raising=False)
    payload=TRACE.replace(b'demo-10',b'com.example.app-10').replace(b'|doFrame',b'|Choreographer#doFrame 123').replace(b'1.020001',b'1.080001')
    monkeypatch.setattr(test_workbench_version_paths,'TRACE',payload)
    state,url=download_server;configure_paths(local_tool,url)
    script=Path(local_tool['script'])
    tools=[script.parent/(name+'.py') for name in ('scope_catalog','io_file_map')]
    for tool in tools:
        tool.write_text("from pathlib import Path\np=Path(__file__).with_suffix('.calls')\np.write_text(str(int(p.read_text())+1) if p.exists() else '1')\n"+tool.read_text())
    second='music' if same_case else 'camera'
    catalog=io.BytesIO()
    with ZipFile(catalog,'w') as archive:
        for case in sorted({'music',second}):
            archive.writestr(case+'.json',json.dumps([dict(test_case_name=case,execution_id='01',
                operation_name='scroll',start_us=1000000,end_us=1100000)]))
    state['payload']=catalog.getvalue()
    external=cpu==1 and downloads==4
    catalog_script=script.read_text().replace('capture/a.ftrace','capture/music_01/hitrace/a.ftrace').replace(
        'capture/b.ftrace','capture/'+second+'_01/hitrace/b.ftrace')
    if not external:
        catalog_script=catalog_script.replace("path_prefix='capture/')","path_prefix='capture/',size="+str(len(payload))+",sha256="+repr(hashlib.sha256(payload).hexdigest())+")")
    script.write_text(catalog_script)
    app,client,headers,base=service(tmp_path.parent/('vp'+str(int(same_case))+str(resume)[0]+str(int(paired))+
                                  '-'+str(cpu)+'-'+str(downloads)),local_tool)
    storage={}
    if external:
        disks=tmp_path.parent/('io-'+hashlib.sha256(str(tmp_path).encode()).hexdigest()[:8])
        storage=dict(traces=str(disks/'t'),results=str(disks/'r'),
                     checkpoints=str(disks/'c'),writers_per_disk=1)
        app.state.store.configure_storage(storage)
    ack=client.post(base+'/version-import',headers=headers,json=dict(groups=[group(client,headers,base)],request_key='pipeline')).json()
    assert run_prepare(app,ack['job_id'])['status']=='completed'
    datasets=[ack['id']]
    if paired:
        baseline=client.post(base+'/version-import',headers=headers,json=dict(groups=[group(client,headers,base,'baseline')],request_key='baseline')).json()
        assert run_prepare(app,baseline['job_id'])['status']=='completed'
        datasets.append(baseline['id'])
    calls={tool:(int(tool.with_suffix('.calls').read_text()) if tool.with_suffix('.calls').exists() else 0) for tool in tools}
    assert calls[tools[1]]==0
    assert not any(path.endswith('.ftrace') for path in state['calls'])
    # After preparation, registration/import must never hash an analysis input.
    from perfsage.vnext import window_tasks,importer
    # Bind generated evidence digest readers before instrumenting Trace import.
    import perfsage.vnext.version_summary
    import perfsage.vnext.operation_agent_summary
    import perfsage.vnext.operation_forecast
    import perfsage.vnext.summary_framewise
    import perfsage.vnext.summary_codrax
    from perfsage.workbench import artifacts
    registrations=[]
    publish=artifacts.publish_job
    def register(*args,**kwargs):
        registrations.append(kwargs.get('progressive',False))
        return publish(*args,**kwargs)
    monkeypatch.setattr(artifacts,'publish_job',register)
    original_digest=importer.digest
    def code_digest_only(path,*args,**kwargs):
        assert Path(path).suffix=='.py','registered analysis input was rehashed: '+str(path)
        return original_digest(path,*args,**kwargs)
    monkeypatch.setattr(window_tasks,'digest',code_digest_only)
    monkeypatch.setattr(importer,'digest',code_digest_only)
    profile=load_configuration();profile.update(workers=2,backend='python')
    # This legacy transport fixture is ftrace. SYS-only window preparation is
    # exercised by test_version_trace_files with the configured native library.
    profile['frame_fact_window_ms']=None
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('pipeline-profile','test',json.dumps(profile)))
    roles={value:('target' if index==0 else 'baseline') for index,value in enumerate(datasets)}
    reply=client.post(base+'/jobs',headers=headers,json=dict(dataset_ids=datasets,dataset_roles=roles,profile_id='pipeline-profile',
        kind='trace',mode='frame_duration',analysis_intensity='low',test_case_names=sorted({'music',second}),request_key='execute'))
    assert reply.status_code==202,reply.text
    identity=reply.json()['id']
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET attempt=1,status='running',projection=? WHERE id=?",
                   (json.dumps({'allocated_workers':cpu,'allocated_download_workers':downloads,
                                **({'runtime_storage':dict(storage,control=str(app.state.store.root))} if storage else {})}),identity))
    barrier=Barrier(2);release=Event();lock=Lock();active=0;peak=0;released=[]
    original_acquire=VersionSourceLifecycle._acquire
    original_release=VersionSourceLifecycle.release
    def acquire(self,row,provider,check):
        nonlocal active,peak
        with lock:active+=1;peak=max(active,peak)
        try:
            if self.job['attempt']==1:barrier.wait(timeout=20)
            result=original_acquire(self,row,provider,check)
            if not same_case and row['test_case_name']=='camera':
                assert release.wait(30),'second case must not block first case publication/cleanup'
                if resume and self.job['attempt']==1:raise RuntimeError('synthetic second case failure after first checkpoint')
            return result
        finally:
            with lock:active-=1
    def cleanup(self,sources):
        paths=[Path(row['path']) for row in sources]
        original_release(self,sources)
        released.extend(Path(row['path']) for row in sources if row.get('acquired_ref'))
        assert not any(path.exists() for path in paths)
        assert all(row.get('io_map_deferred') for row in sources if row.get('acquired_ref'))
        release.set()
    monkeypatch.setattr(VersionSourceLifecycle,'_acquire',acquire)
    monkeypatch.setattr(VersionSourceLifecycle,'release',cleanup)
    worker.execute_job(app.state.store,identity,1)
    if resume:
        with app.state.store.db(write=True) as db:
            assert db.execute('SELECT status FROM jobs WHERE id=?',(identity,)).fetchone()[0]=='failed'
            db.execute("UPDATE jobs SET attempt=2,status='running',explicit_resume=1 WHERE id=?",(identity,))
        worker.execute_job(app.state.store,identity,2)
    with app.state.store.db() as db:
        job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(identity,)).fetchone())
        assets=db.execute("SELECT available,storage_path FROM assets WHERE project_id=? AND kind='trace'",(job['project_id'],)).fetchall()
        reports=db.execute("SELECT path FROM artifacts WHERE job_id=? AND name='report.html'",(identity,)).fetchall()
    assert job['status']=='completed',job
    assert registrations==[False]
    count=4 if paired else 2
    assert peak==2 and len(set(released))==count
    assert not assets  # Analysis Trace completion is no longer an assets-table write.
    assert not any(path.exists() for path in set(released))
    assert len(reports)==1 and Path(reports[0]['path']).is_file()
    if external:
        from perfsage.stage_cache_vnext import _native_path
        assert Path(reports[0]['path']).is_relative_to(disks/'r')
        assert all(path.is_relative_to(Path(_native_path(disks/'t'))) for path in released)
    analysis=json.loads((Path(reports[0]['path']).parent/'analysis.json').read_text(encoding='utf-8'))
    assert analysis['coverage']['invalid_traces']==0,analysis['coverage']
    assert len(analysis['sources'])==count
    assert all(source['status']=='observed' for source in analysis['sources'])
    assert {source['side'] for source in analysis['sources']}==({'target','baseline'} if paired else {'target'})
    assert 'operation_frame_observations' not in analysis
    assert {tool:(int(tool.with_suffix('.calls').read_text()) if tool.with_suffix('.calls').exists() else 0) for tool in tools}==calls
    assert len(analysis['findings'])>=2
    downloads_seen=[path for path in state['calls'] if path.endswith('.ftrace')]
    if resume=='immediate':
        # Only the failed batch needs another transfer. The committed case
        # recovers from its completed frame results even after raw cleanup.
        assert sorted(downloads_seen)==['/files/capture/camera_01/hitrace/b.ftrace']*2+[
            '/files/capture/music_01/hitrace/a.ftrace']
    else:
        assert len(downloads_seen)==count
    if paired or external:
        verify_released_frame(app.state.store,job,analysis,state,'baseline' if paired else 'target',monkeypatch)


def verify_released_frame(store,job,analysis,state,side,monkeypatch):
    import asyncio
    import time
    from perfsage.workbench.codrax_dispatch import CodraxDispatch
    from perfsage.workbench.frame_trace_queries import TraceScope
    from perfsage.workbench.report_query_session import ReportQuerySession
    from perfsage.workbench.version_trace_files import trace_project_directory
    from perfsage.workbench.contracts import WorkbenchError
    import test_workbench_version_paths

    frame=next(row for row in analysis['findings'] if row['side']==side)
    obs=frame['observation_id']
    temporary=trace_project_directory(store,job['project_id'])/'tmp'
    permissions=set()
    revoked=False
    def authorize(project,capability):
        assert project==job['project_id']
        if revoked and capability=='raw_trace.read':
            raise WorkbenchError('forbidden',403)
        permissions.add(capability)
    dispatch=CodraxDispatch(store.root/'codrax-capacity')
    session=ReportQuerySession(store,authorize,job['id'],bind_trace=True)
    scope=TraceScope()
    def measure():
        return scope.query(store,authorize,lambda:None,dispatch,job,
            session,'查原始帧',1,time.monotonic()+60,'query_trace',[obs],'核实调度',allow_intervals=False,
            thread_id=None,start_ns=None,end_ns=None,sql='SELECT name FROM slices')
    def query():
        return asyncio.run(measure())
    try:
        scope.admit(session.read(job['id'],'查原始帧',filters=dict(observation_id=obs,after=-1)))
        before=len(state['calls'])
        result=query()
        assert 'doFrame 123' in result.get('selection',''),result
        assert result['window']['side']==side and result['window']['source_id']==frame['source_id']
        assert {'report.read','raw_trace.read'}<=permissions
        assert not list(temporary.glob('frame-source-*'))
        assert query()==result
        revoked=True
        with pytest.raises(WorkbenchError,match='forbidden'):query()
        scope.thread_view.clear()
        with pytest.raises(WorkbenchError,match='forbidden'):query()
        assert len(state['calls'])==before+1
        revoked=False
        if side=='target':
            async def cancel_download():
                state['body_delay']=0.5
                task=asyncio.create_task(measure())
                while len(state['calls'])==before+1 and not task.done():
                    await asyncio.sleep(.01)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):await task
                state.pop('body_delay')
            asyncio.run(cancel_download())
            assert not list(temporary.glob('frame-source-*'))
        monkeypatch.setattr(test_workbench_version_paths,'TRACE',test_workbench_version_paths.TRACE.replace(b'123',b'456'))
        assert query()['status']=='version_content_changed'
        assert not list(temporary.glob('frame-source-*'))
        state['failure']='.ftrace'
        assert query()['status']=='object_unavailable'
        assert not list(temporary.glob('frame-source-*'))
        with store.db() as db:
            assert not db.execute("SELECT 1 FROM assets WHERE kind='trace'").fetchone()
    finally:
        session.close()
