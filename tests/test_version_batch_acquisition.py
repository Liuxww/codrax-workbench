"""Real provider GETs exercise the existing batch owner, without new pools."""
import hashlib
import io
import json
import time
import zipfile
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Lock, Thread

import psutil
import pytest
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.source_preparation import prepare_sources
from perfsage.workbench import worker
from perfsage.workbench.version_source_lifecycle import VersionSourceLifecycle
from test_workbench_version_flow import service, group, run_prepare, TRACE
from test_workbench_version_local import local_tool
from test_workbench_version_paths import configure_paths
from test_native_parallel_1_sources_scopes import _execute


@pytest.fixture
def measured_provider():
    archive=io.BytesIO()
    with zipfile.ZipFile(archive,'w') as out:
        out.writestr('music.json',json.dumps([dict(test_case_name='music',execution_id='01',
            operation_name='scroll',start_us=1000000,end_us=1100000)]))
    state=dict(active=0,peak=0,calls=[],fail=False,delay=.25,events=[])
    lock=Lock()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            trace=self.path.endswith('.ftrace')
            with lock:
                state['calls'].append(self.path)
                if trace:
                    state['active']+=1;state['peak']=max(state['peak'],state['active'])
                    state['events'].append(('start',self.path,time.monotonic()))
                    if state.get('on_start'):state['on_start']()
            try:
                if trace:time.sleep(state['delay'])
                if trace and state['fail'] and self.path.endswith('b.ftrace'):
                    self.send_error(404);return
                payload=(TRACE if trace else archive.getvalue() if self.path.endswith('operations.zip')
                         else json.dumps({'8:1':{'42':'/data/music'}}).encode())
                self.send_response(200);self.send_header('Content-Length',str(len(payload)));self.end_headers()
                try:self.wfile.write(payload)
                except (BrokenPipeError,ConnectionResetError):pass
            finally:
                if trace:
                    with lock:
                        state['active']-=1;state['events'].append(('end',self.path,time.monotonic()))
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    try:yield state,'http://127.0.0.1:%d/files'%server.server_port
    finally:server.shutdown();server.server_close();thread.join()


def owner(tmp_path,local_tool,provider):
    state,url=provider;configure_paths(local_tool,url)
    script=Path(local_tool['script'])
    script.write_text(script.read_text().replace('capture/a.ftrace','capture/music_01/hitrace/a.ftrace')
        .replace('capture/b.ftrace','capture/music_01/hitrace/b.ftrace')
        .replace("path_prefix='capture/')","path_prefix='capture/',size="+str(len(TRACE))+
                 ",sha256="+repr(hashlib.sha256(TRACE).hexdigest())+")"))
    # Keep the existing Windows upload filenames below its legacy path limit.
    workspace=tmp_path.parent/('w'+hashlib.sha256(str(tmp_path).encode()).hexdigest()[:8])
    app,client,headers,base=service(workspace,local_tool)
    ack=client.post(base+'/version-import',headers=headers,
        json=dict(groups=[group(client,headers,base)],request_key='batch')).json()
    assert run_prepare(app,ack['job_id'])['status']=='completed'
    profile=load_configuration();profile['workers']=2
    with app.state.store.db(write=True) as db:
        db.execute('INSERT INTO profiles(id,name,config) VALUES(?,?,?)',('batch','batch',json.dumps(profile)))
    reply=client.post(base+'/jobs',headers=headers,json=dict(dataset_ids=[ack['id']],profile_id='batch',
        kind='trace',mode='frame_duration',request_key='analysis',test_case_names=['music']))
    assert reply.status_code==202,reply.text
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE jobs SET attempt=1,status='running',projection=? WHERE id=?",
                   (json.dumps(dict(allocated_workers=2)),reply.json()['id']))
        job=dict(db.execute('SELECT * FROM jobs WHERE id=?',(reply.json()['id'],)).fetchone())
    request=worker.validate_request(job);cancelled=[False]
    lifecycle=VersionSourceLifecycle(app.state.store,job,request,lambda:cancelled[0],lambda *a,**k:None)
    assert len(lifecycle.sources)==2
    assert not [x for x in state['calls'] if x.endswith('.ftrace')]
    return app,lifecycle,cancelled


def prepare(fn,run,sources,lifecycle,cancelled):
    return fn(run,'case',sources,max_trace_bytes=1024**2,event_names=[],
        trace_conversion=None,trace_streamer=None,cancelled=lambda:cancelled[0],lifecycle=lifecycle)


def test_provider_batch_overlap_order_native_equivalence_and_exactly_once(tmp_path,local_tool,measured_provider):
    state,_=measured_provider
    app,lifecycle,cancelled=owner(tmp_path,local_tool,measured_provider)
    # Reproduce the old singleton call protocol using the actual owner/downloader.
    class SingletonOwner:
        def acquire(self,sources,check):
            return [lifecycle.acquire([source],check)[0] for source in sources]
    results=[]
    try:
        for label,owner_ in [('old',SingletonOwner()),('batch',lifecycle)]:
            state.update(peak=0,calls=[],events=[])
            process=psutil.Process();rss_before=process.memory_info().rss;peak_rss=[rss_before];done=Event()
            def sample():
                while not done.wait(.005):peak_rss[0]=max(peak_rss[0],process.memory_info().rss)
            monitor=Thread(target=sample);monitor.start();started=time.perf_counter()
            try:assets,acquired=prepare(prepare_sources,tmp_path/label,lifecycle.sources,owner_,cancelled)
            finally:
                wall=time.perf_counter()-started;done.set();monitor.join()
            calls=[x for x in state['calls'] if x.endswith('.ftrace')]
            assert len(calls)==2 and set(Counter(calls).values())=={1}
            assert all(x.endswith('.ftrace') for x in state['calls']) # metadata is not downloaded again
            assert [x['source_id'] for x in assets]==[x['source_id'] for x in lifecycle.sources]
            assert [Path(x['path']).read_bytes() for x in assets]==[TRACE,TRACE]
            analysis=_execute(tmp_path/('native-'+label),lifecycle.sources,input_assets=assets)['analysis']
            results.append(dict(label=label,peak=state['peak'],wall_s=wall,
                rss_peak=peak_rss[0],rss_peak_delta=peak_rss[0]-rss_before,analysis=analysis))
            lifecycle.release(acquired)
        assert results[0]['peak']==1 and results[1]['peak']==2
        assert results[0]['analysis']==results[1]['analysis']
        print('batch acquisition evidence',json.dumps([{k:r[k] for k in ('label','peak','wall_s','rss_peak','rss_peak_delta')} for r in results]))
    finally:lifecycle.close()


def test_source_failure_retains_valid_sibling_and_retry_downloads_only_missing(tmp_path,local_tool,measured_provider):
    state,_=measured_provider;app,lifecycle,cancelled=owner(tmp_path,local_tool,measured_provider)
    try:
        state.update(fail=True,calls=[])
        assets,acquired=prepare(prepare_sources,tmp_path/'failed',lifecycle.sources,lifecycle,cancelled)
        assert len(assets)==2 and assets[0]['status']=='observed' and assets[1]['status']=='failed'
        assert assets[1]['error_code']=='object_unavailable'
        state.update(fail=False,calls=[])
        retry,_=prepare(prepare_sources,tmp_path/'retry',lifecycle.sources,lifecycle,cancelled)
        assert all(x['status']=='observed' for x in retry)
        assert len([x for x in state['calls'] if x.endswith('.ftrace')])==1
        assert state['calls'][0].endswith('b.ftrace')
    finally:lifecycle.close()


def test_cancel_before_batch_starts_no_download_and_resume_preserves_sources(tmp_path,local_tool,measured_provider):
    from perfsage import native_unit
    state,_=measured_provider;app,lifecycle,cancelled=owner(tmp_path,local_tool,measured_provider)
    try:
        state['calls']=[];cancelled[0]=True
        with pytest.raises(native_unit.NativeUnitCancelled):
            prepare(prepare_sources,tmp_path/'cancelled',lifecycle.sources,lifecycle,cancelled)
        assert not state['calls']
        cancelled[0]=False
        assets,_=prepare(prepare_sources,tmp_path/'resume',lifecycle.sources,lifecycle,cancelled)
        assert len(assets)==2 and all(x['status']=='observed' for x in assets)
        assert len(state['calls'])==2
    finally:lifecycle.close()


def test_inflight_cancellation_cleans_partial_download_and_fresh_owner_can_resume(tmp_path,local_tool,measured_provider):
    from perfsage import native_unit
    from perfsage.workbench.contracts import WorkbenchError
    state,_=measured_provider;app,lifecycle,cancelled=owner(tmp_path,local_tool,measured_provider)
    state['on_start']=lambda:cancelled.__setitem__(0,True)
    try:
        with pytest.raises((native_unit.NativeUnitCancelled,WorkbenchError)) as caught:
            prepare(prepare_sources,tmp_path/'cancelled',lifecycle.sources,lifecycle,cancelled)
        if isinstance(caught.value,WorkbenchError):assert caught.value.code=='cancelled'
    finally:lifecycle.close()
    assert not list(app.state.store.root.rglob('*.part'))
    assert not list(app.state.store.root.rglob('*.capacity.json'))
    cancelled[0]=False;state.update(on_start=None,calls=[])
    resumed=VersionSourceLifecycle(app.state.store,lifecycle.job,lifecycle.request,
        lambda:cancelled[0],lambda *a,**k:None)
    try:
        assets,_=prepare(prepare_sources,tmp_path/'resumed',resumed.sources,resumed,cancelled)
        assert len(assets)==2 and all(row['status']=='observed' for row in assets)
        assert len(state['calls'])==2
    finally:resumed.close()
