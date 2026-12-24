import json
import os
from pathlib import Path
import subprocess
import sys
import pytest


@pytest.fixture(autouse=True)
def isolate_environment_discovery(monkeypatch):
    monkeypatch.setattr("perfsage.workbench.codrax_status.discover_endpoint",lambda:None)

from perfsage.workbench.storage import Store,encode
from perfsage.workbench.codrax_status import snapshot,observe_processes
from perfsage.workbench.processes import process_identity


def setup(store, endpoint, active=True):
    config={'codrax':{'enabled':True,'executables':[endpoint]}}
    with store.db(write=True) as db:
        db.execute("INSERT INTO profiles(id,name,config) VALUES('profile','default',?)",(encode(config),))
        db.execute("INSERT INTO users(id,username,password_hash) VALUES('u','synthetic','unused')")
        db.execute("INSERT INTO projects(id,name,created) VALUES('p','synthetic',1)")
        if active:
            db.execute("INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,pid,start_identity,created,updated) VALUES('job','p','u','analysis','key','digest',?,'running',123,'identity',1,1)",(encode({'configuration':config}),))
    return config


def test_no_configuration_and_idle(tmp_path):
    store=Store(tmp_path).initialize()
    assert snapshot(store)['items']==[]
    path=tmp_path/'codrax';path.write_text('synthetic')
    setup(store,{'id':'slot-1','path':str(path),'args':[]},False)
    result=snapshot(store)
    assert result['items'][0]['status']=='idle'
    assert str(tmp_path) not in json.dumps(result)


def test_old_invalid_job_does_not_mark_current_configuration_incomplete(tmp_path):
    store=Store(tmp_path).initialize()
    setup(store,{'id':'slot-1','path':sys.executable,'args':[]})
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='completed',engine_run_id=?,request=?",(
            'a'*32,encode({'configuration':{'codrax':{'enabled':True}}})))
    result=snapshot(store)
    assert result['configuration_complete'] is True and result['items'][0]['status']=='idle'


def test_monitor_counts_multiple_calls_for_one_job(tmp_path):
    store=Store(tmp_path).initialize();path=tmp_path/'codrax';path.write_text('synthetic')
    setup(store,{'id':'slot-1','path':str(path),'args':[]})
    processes=[{'pid':i,'executable':str(path),'arguments':[str(path)],'cwd':str(tmp_path)} for i in (1,2)]
    slot=snapshot(store,lambda job:(processes,True))['items'][0]
    assert slot['job_ids']==['job'] and slot['running_calls']==2
    assert slot['status']=='busy' and slot['concurrency_per_run']==1


def test_dispatch_change_requires_csrf_and_preserves_active_job_status(tmp_path,monkeypatch):
    from fastapi.testclient import TestClient
    from perfsage.workbench.app import create_app
    app=create_app(tmp_path,hosts=('testserver',),origins=('http://testserver',))
    app.state.auth.create_user('operator','synthetic-password-1234')
    path=tmp_path/'codrax';path.write_text('synthetic')
    store=Store(tmp_path).initialize()
    setup(store,{'id':'slot-1','path':str(path),'args':[]})
    from perfsage.workbench import codrax_status
    monitor=codrax_status.snapshot
    processes=[dict(pid=1,executable=str(path),arguments=[str(path)],cwd=str(tmp_path))]
    monkeypatch.setattr(codrax_status,'snapshot',lambda store:monitor(store,lambda job:(processes,True)))
    with TestClient(app) as client:
        base='/api/workbench/v1/codrax/slots'
        headers={'Origin':'http://testserver'}
        login=client.post('/api/workbench/v1/login',json=dict(username='operator',password='synthetic-password-1234'),headers=headers)
        slot=client.get(base).json()['items'][0]
        url=f"{base}/{slot['id']}/dispatch"
        assert slot['dispatch_enabled'] is True
        assert client.put(url,json={'enabled':False},headers=headers).status_code==403
        headers['X-CSRF-Token']=login.json()['csrf']
        assert client.put(url,json={'enabled':'false'},headers=headers).status_code==400
        assert client.put(f'{base}/unknown/dispatch',json={'enabled':False},headers=headers).status_code==404
        assert client.put(url,json={'enabled':False},headers=headers).json()['dispatch_enabled'] is False
        slot=client.get(base).json()['items'][0]
        assert slot['dispatch_enabled'] is False
        assert slot['status']=='busy' and slot['running_calls']==1
        assert client.put(url,json={'enabled':True},headers=headers).json()['dispatch_enabled'] is True
        assert client.get(base).json()['items'][0]['dispatch_enabled'] is True


def test_actual_tool_required_and_stop_request_does_not_release(tmp_path):
    store=Store(tmp_path).initialize();path=tmp_path/'codrax';path.write_text('synthetic')
    setup(store,{'id':'slot-1','path':str(path),'args':[]})
    assert snapshot(store,lambda job:([{ 'executable':sys.executable,'arguments':[sys.executable],'cwd':str(tmp_path)}],True))['items'][0]['status']=='idle'
    probe=lambda job:([{'executable':str(path),'arguments':[str(path)],'cwd':str(tmp_path)}],True)
    with store.db(write=True) as db:db.execute('UPDATE jobs SET cancel_requested=1')
    slot=snapshot(store,probe)['items'][0]
    assert slot['status']=='busy' and slot['job_ids']==['job']
    with store.db(write=True) as db:db.execute("UPDATE jobs SET status='cancelled'")
    assert snapshot(store,probe)['items'][0]['status']=='idle'


def test_unknown_does_not_become_idle_and_aliases_are_ambiguous(tmp_path):
    store=Store(tmp_path).initialize();path=tmp_path/'codrax';path.write_text('synthetic')
    config=setup(store,{'id':'slot-1','path':str(path),'args':[]})
    assert snapshot(store,lambda job:None)['items'][0]['status']=='unknown'
    assert snapshot(store,lambda job:([],False))['items'][0]['status']=='unknown'
    config['codrax']['executables'].append({'id':'slot-2','path':str(path),'args':[]})
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET request=?',(encode({'configuration':config}),))
    result=snapshot(store,lambda job:([{'executable':str(path),'arguments':[str(path)],'cwd':str(tmp_path)}],True))
    assert [row['status'] for row in result['items']]==['unknown','unknown']


def test_missing_disabled_and_malformed_config(tmp_path):
    store=Store(tmp_path).initialize();config=setup(store,{'id':'slot-1','path':str(tmp_path/'missing'),'args':[]},False)
    assert snapshot(store)['items'][0]['status']=='unavailable'
    config['codrax']['enabled']=False
    with store.db(write=True) as db:db.execute('UPDATE profiles SET config=?',(encode(config),))
    assert snapshot(store)['items'][0]['status']=='disabled'
    with store.db(write=True) as db:db.execute("UPDATE profiles SET config='invalid'")
    assert snapshot(store)['configuration_complete'] is False


def test_real_process_identity_and_interpreter_prefix(tmp_path):
    store=Store(tmp_path).initialize();script=tmp_path/'synthetic_slot.py';script.write_text('import time; time.sleep(30)')
    setup(store,{'id':'slot-python','path':sys.executable,'args':['-u',str(script)]})
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET pid=?,start_identity=?',(os.getpid(),process_identity(os.getpid())))
    assert snapshot(store)['items'][0]['status']=='idle'
    child=subprocess.Popen([sys.executable,'-u',str(script)])
    try:
        assert snapshot(store)['items'][0]['status']=='busy'
        assert observe_processes({'pid':os.getpid(),'start_identity':'wrong-identity'}) is None
    finally:child.terminate();child.wait(timeout=5)
    assert snapshot(store)['items'][0]['status']=='idle'


@pytest.mark.parametrize('runtime',['idle','running','unknown'])
def test_installed_unregistered_tool_is_visible_without_enabling(tmp_path,runtime):
    store=Store(tmp_path).initialize();path=str(tmp_path/'codrax')
    before=store.path.read_bytes()
    result=snapshot(store,discover=lambda:path,installed_probe=lambda endpoint:runtime)
    assert len(result['items'])==1
    slot=result['items'][0]
    assert slot['status']=='discovered' and slot['runtime_status']==runtime
    assert not slot['enabled'] and not slot['job_ids']
    assert str(tmp_path) not in json.dumps(result)
    assert store.path.read_bytes()==before


def test_discovered_registered_tool_is_not_duplicated(tmp_path):
    from perfsage.workbench.codrax_status import _path
    store=Store(tmp_path).initialize();path=tmp_path/'codrax';path.write_text('synthetic')
    setup(store,{'id':'existing-slot','path':str(path),'args':[]},False)
    result=snapshot(store,discover=lambda:_path(str(path)),installed_probe=lambda _:pytest.fail('registered slot is observed through its owner'))
    assert len(result['items'])==1 and result['items'][0]['name']=='existing-slot'


def test_fifteen_explicit_slots_do_not_add_unnumbered_environment_tool(tmp_path):
    store=Store(tmp_path).initialize();tool=tmp_path/'configured-codrax';tool.write_text('synthetic')
    config=setup(store,{'id':'Codrax 01','path':str(tool),'args':[]},False)
    config['codrax']['executables']=[{'id':'Codrax %02d'%index,'path':str(tool),'args':[]} for index in range(1,16)]
    with store.db(write=True) as db:db.execute('UPDATE profiles SET config=?',(encode(config),))
    result=snapshot(store,discover=lambda:pytest.fail('explicit slots must not discover another tool'),
                    installed_probe=lambda _:pytest.fail('must not probe external processes'))
    assert [item['name'] for item in result['items']]==['Codrax %02d'%index for index in range(1,16)]
    assert all(item['source']=='configuration' for item in result['items'])
    tool.unlink()
    assert len(snapshot(store,discover=lambda:pytest.fail('missing configured executable is not a discovery fallback'))['items'])==15


def test_installed_process_requires_exact_path_and_permission(monkeypatch,tmp_path):
    import psutil
    from perfsage.workbench.codrax_status import observe_installed,_path
    path=_path(str(tmp_path/'codrax.exe'))
    class Process:
        info={'name':'codrax.exe'}
        executable=str(tmp_path/'other'/'codrax.exe')
        def exe(self):
            if self.executable is None:raise psutil.AccessDenied(123)
            return self.executable
    process=Process()
    monkeypatch.setattr(psutil,'process_iter',lambda attrs:iter([process]))
    assert observe_installed(path)=='idle'
    process.executable=path
    assert observe_installed(path)=='running'
    process.executable=None
    assert observe_installed(path)=='unknown'


def test_multiple_slots_follow_each_owned_tool_process(tmp_path):
    store=Store(tmp_path).initialize()
    scripts=[]
    for name in ('first','second'):
        script=tmp_path/(name+'.py');script.write_text('import time; time.sleep(30)');scripts.append(script)
    config=setup(store,{'id':'first','path':sys.executable,'args':['-u',str(scripts[0])]})
    config['codrax']['executables'].append({'id':'second','path':sys.executable,'args':['-u',str(scripts[1])]})
    with store.db(write=True) as db:
        db.execute('UPDATE profiles SET config=?',(encode(config),))
        db.execute('UPDATE jobs SET request=?,pid=?,start_identity=?',(encode({'configuration':config}),os.getpid(),process_identity(os.getpid())))
    initial=snapshot(store)['items']
    assert len(initial)==2 and all(row['status']=='idle' for row in initial)
    identities={row['name']:row['id'] for row in initial}
    for index,name in enumerate(('first','second')):
        child=subprocess.Popen([sys.executable,'-u',str(scripts[index])])
        try:
            slots={row['name']:row for row in snapshot(store)['items']}
            assert slots[name]['status']=='busy' and slots[name]['job_ids']==['job']
            other='second' if name=='first' else 'first'
            assert slots[other]['status']=='idle' and not slots[other]['job_ids']
            assert {label:row['id'] for label,row in slots.items()}==identities
        finally:child.terminate();child.wait(timeout=5)
    assert all(row['status']=='idle' for row in snapshot(store)['items'])


def test_identical_executables_use_actual_invocation_binding(tmp_path):
    from perfsage.codrax_runtime import running
    from perfsage.workbench.worker import execution_workspace
    store=Store(tmp_path).initialize();script=tmp_path/'tool.py';script.write_text('import time; time.sleep(30)')
    first={'id':'first','path':sys.executable,'args':['-u',str(script)]}
    second=dict(first,id='second')
    config=setup(store,first);config['codrax']['executables'].append(second)
    run='a'*32
    with store.db(write=True) as db:
        db.execute('UPDATE profiles SET config=?',(encode(config),))
        db.execute('UPDATE jobs SET request=?,pid=?,start_identity=?,engine_run_id=?',(encode({'configuration':config}),os.getpid(),process_identity(os.getpid()),run))
        job=dict(db.execute('SELECT * FROM jobs').fetchone())
    directory=execution_workspace(store,job)/'e'/run/'codrax'/'observation'
    directory.mkdir(parents=True)
    child=subprocess.Popen([sys.executable,'-u',str(script)])
    try:
        with running(directory,second,child.pid):
            slots={row['name']:row for row in snapshot(store)['items']}
            assert slots['second']['status']=='busy' and slots['second']['job_ids']==['job']
            assert slots['first']['status']=='idle'
            child.terminate();child.wait(timeout=5)
        assert not (directory/'codrax-runtime.json').exists()
        assert all(row['status']=='idle' for row in snapshot(store)['items'])
    finally:
        if child.poll() is None:child.terminate();child.wait(timeout=5)


def test_dated_run_uses_frozen_results_root_for_invocation_bindings(tmp_path):
    from perfsage.codrax_runtime import running
    from perfsage.workbench.worker import execution_run

    store=Store(tmp_path/'service').initialize()
    config=setup(store,{'id':'first','path':sys.executable,'args':[]})
    second=dict(config['codrax']['executables'][0],id='second')
    config['codrax']['executables'].append(second)
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET request=?,projection=?,engine_run_id=?',(
            encode({'configuration':config}),encode({'runtime_storage':{'results':str(tmp_path/'results')}}),
            'run-20261209_120000_123456abcdef'))
        job=dict(db.execute('SELECT * FROM jobs').fetchone())
    directory=execution_run(store,job)/'codrax'/'observation'
    directory.mkdir(parents=True)
    with running(directory,second,os.getpid()):
        processes=[dict(pid=os.getpid(),start_identity=process_identity(os.getpid()),arguments=[])]
        slots={row['name']:row for row in snapshot(store,lambda job:(processes,True))['items']}
        assert slots['second']['status']=='busy' and slots['second']['job_ids']==['job']
        assert slots['first']['status']=='idle'


def test_attempt_receipt_identifies_live_child_outside_engine_results(tmp_path,monkeypatch):
    from perfsage.codrax_runtime import running
    from perfsage.workbench.job_progress import progress_directory

    store=Store(tmp_path/'service').initialize()
    config=setup(store,{'id':'first','path':sys.executable,'args':[]})
    second=dict(config['codrax']['executables'][0],id='second')
    config['codrax']['executables'].append(second)
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET request=?,attempt=2,pid=?,start_identity=?',(
            encode({'configuration':config}),os.getpid(),process_identity(os.getpid())))
    control=progress_directory(store.root,'job',2)/'codrax'
    monkeypatch.setenv('PERFSAGE_CODRAX_INVOCATIONS_DIR',str(control))
    child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'])
    try:
        with running(tmp_path/'external-results'/'startup-followup'/'retry',second,child.pid):
            slots={row['name']:row for row in snapshot(store)['items']}
            assert slots['second']['status']=='busy' and slots['second']['job_ids']==['job']
            assert slots['first']['status']!='busy'
        assert list(control.iterdir())==[]
    finally:
        child.terminate()
        child.wait(timeout=5)
    assert all(row['status']=='idle' for row in snapshot(store)['items'])


@pytest.mark.parametrize('level',['medium','high'])
def test_framewise_task_uses_live_slot_despite_disabled_legacy_dispatch(tmp_path,monkeypatch,level):
    from perfsage.analysis_execution_policy import deterministic_configuration
    from perfsage.codrax_runtime import running
    from perfsage.workbench.job_progress import progress_directory

    store=Store(tmp_path/'service').initialize()
    config=setup(store,dict(id='slot-0',path=sys.executable,args=['--request','{request_prompt}']))
    endpoints=config['codrax']['executables']
    endpoints.extend(dict(endpoints[0],id=f'slot-{i}') for i in range(1,36))
    frozen=deterministic_configuration(config,kind='trace',analysis_intensity=level)
    assert not frozen['codrax']['enabled']
    with store.db(write=True) as db:
        db.execute('UPDATE profiles SET config=?',(encode(config),))
        db.execute('UPDATE jobs SET request=?,attempt=2,pid=?,start_identity=?,engine_run_id=?',(
            encode(dict(configuration=frozen)),os.getpid(),process_identity(os.getpid()),'a'*32))
    monkeypatch.setattr('perfsage.workbench.worker.execution_run',lambda *_:pytest.fail('unexpected results lookup'))
    assert all(s['status']=='idle' for s in snapshot(store)['items'])
    control=progress_directory(store.root,'job',2)/'codrax'
    monkeypatch.setenv('PERFSAGE_CODRAX_INVOCATIONS_DIR',str(control))
    child=subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'])
    try:
        with running(tmp_path,endpoints[31],child.pid):
            items=snapshot(store)['items']
            assert len(items)==36
            assert [(s['name'],s['running_calls'],s['job_ids']) for s in items if s['status']=='busy']==[
                ('slot-31',1,['job'])]
            assert sum(s['status']=='idle' for s in items)==35
    finally:
        child.terminate()
        child.wait(timeout=5)
    assert all(s['status']=='idle' and s['running_calls']==0 and not s['job_ids'] for s in snapshot(store)['items'])


def test_low_intensity_task_does_not_probe_framewise_slots(tmp_path):
    from perfsage.analysis_execution_policy import deterministic_configuration

    store=Store(tmp_path).initialize()
    config=setup(store,dict(id='slot',path=sys.executable))
    frozen=deterministic_configuration(config,kind='trace',analysis_intensity='low')
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET request=?',(encode(dict(configuration=frozen)),))
    slot=snapshot(store,probe=lambda _:pytest.fail('unexpected process probe'))['items'][0]
    assert slot['status']=='idle' and slot['running_calls']==0


def test_telemetry_is_cleaned_on_error_and_cannot_change_analysis(tmp_path,monkeypatch):
    from perfsage.codrax_runtime import running
    with pytest.raises(RuntimeError):
        with running(tmp_path,{'id':'slot'},os.getpid()):
            assert (tmp_path/'codrax-runtime.json').exists()
            raise RuntimeError('synthetic error')
    assert not (tmp_path/'codrax-runtime.json').exists()
    def unavailable(*args,**kwargs):raise PermissionError('synthetic denied')
    monkeypatch.setattr(Path,'write_text',unavailable)
    with running(tmp_path,{'id':'slot'},os.getpid()):pass


def test_endpoint_speed_uses_completed_calls_in_window_and_owner_identity(tmp_path,monkeypatch):
    from perfsage.codrax_runtime import progress_path
    from perfsage.workbench.worker import execution_workspace
    from perfsage.workbench import codrax_status
    store=Store(tmp_path).initialize();tool=tmp_path/'codrax';tool.write_text('synthetic')
    setup(store,{'id':'slot','path':str(tool),'args':[]})
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET engine_run_id=?',('a'*32,))
        job=dict(db.execute('SELECT * FROM jobs').fetchone())
    directory=execution_workspace(store,job)/'e'/('a'*32)/'codrax';directory.mkdir(parents=True)
    path=progress_path(directory,'slot')
    value=dict(schema=1,endpoint_id='slot',owner={'pid':123,'start_identity':'identity'},
               started_at=70,updated_at=95,successful=3,failed=2,recent=[[80,1],[90,2]])
    path.write_text(json.dumps(value))
    monkeypatch.setattr(codrax_status.time,'time',lambda:100)
    probe=lambda job:([{'executable':str(tool),'arguments':[str(tool)],'cwd':str(tmp_path)}],True)
    metrics=snapshot(store,probe)['items'][0]['performance']
    assert metrics==dict(successful=3,failed=2,sample_seconds=30,throughput_per_minute=6,source='live')
    other=dict(value,endpoint_id='other-slot',successful=1,failed=0,recent=[[90,1]])
    progress_path(directory,'other-slot').write_text(json.dumps(other))
    assert codrax_status.endpoint_progress(store,job,'other-slot',100)['throughput_per_minute']==2
    assert codrax_status.endpoint_progress(store,job,'slot',100)['throughput_per_minute']==6
    monkeypatch.setattr(codrax_status.time,'time',lambda:160)
    assert snapshot(store,probe)['items'][0]['performance']['throughput_per_minute']==0
    value['owner']['start_identity']='stale';path.write_text(json.dumps(value))
    assert snapshot(store,probe)['items'][0]['performance'] is None
    value['owner']['start_identity']='identity';path.write_text(json.dumps(value))
    assert snapshot(store,lambda job:([],True))['items'][0]['performance']['throughput_per_minute']==0
    monkeypatch.setattr(codrax_status.time,'time',lambda:100)
    gap=snapshot(store,lambda job:([],True))['items'][0]
    assert gap['status']=='idle' and gap['performance']['throughput_per_minute']==6
    value.update(successful=0,failed=1,recent=[]);path.write_text(json.dumps(value))
    assert snapshot(store,probe)['items'][0]['performance']['throughput_per_minute']==0
    value.update(successful=3,failed=2,recent=[[80,1],[90,2]]);path.write_text(json.dumps(value))
    with store.db(write=True) as db:db.execute("UPDATE jobs SET status='completed',updated=100")
    monkeypatch.setattr(codrax_status.time,'time',lambda:1000)
    last=snapshot(store,lambda job:pytest.fail('completed process probed'))['items'][0]
    assert last['status']=='idle' and last['performance']['source']=='last_run'
    assert last['performance']['throughput_per_minute']==7.2
    assert last['performance']['measured_at']==100


def test_child_identity_and_retained_metrics_survive_result_cleanup(tmp_path,monkeypatch):
    from perfsage.codrax_runtime import EndpointProgress,retained_progress_path
    from perfsage.workbench.worker import execution_workspace
    from perfsage.workbench.codrax_status import endpoint_progress
    from perfsage.result_retention import clean_completed_run
    store=Store(tmp_path/'store').initialize();setup(store,{'id':'slot','path':sys.executable,'args':[]})
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET engine_run_id=?',('a'*32,))
        job=dict(db.execute('SELECT * FROM jobs').fetchone())
    run=execution_workspace(store,job)/'e'/('a'*32)
    directory=run/'codrax';directory.mkdir(parents=True)
    progress=EndpointProgress(directory,'slot')
    progress.ancestors=[{'pid':job['pid'],'start_identity':job['start_identity']}]
    assert progress.owner!=progress.ancestors[0]
    progress.finished('succeeded')
    path=retained_progress_path(directory,'slot')
    assert path.stat().st_size<8192
    metric=endpoint_progress(store,job,'slot',__import__('time').time())
    assert metric['successful']==1
    (run/'report.html').write_text('synthetic');(run/'analysis.json').write_text('{}')
    receipt=clean_completed_run(run,'completed')
    assert receipt['status']=='completed' and not directory.exists() and path.exists()
    job['status']='completed'
    assert endpoint_progress(store,job,'slot',__import__('time').time()+1000)['successful']==1
    invalid=json.loads(path.read_text());invalid['ancestors'][0]['start_identity']='wrong'
    path.write_text(json.dumps(invalid))
    assert endpoint_progress(store,job,'slot',__import__('time').time()+1000) is None


def test_no_completed_invocation_has_no_measured_speed(tmp_path):
    from perfsage.codrax_runtime import progress_path
    from perfsage.workbench.worker import execution_workspace
    from perfsage.workbench.codrax_status import endpoint_progress
    store=Store(tmp_path/'store').initialize();setup(store,{'id':'slot','path':sys.executable,'args':[]})
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET engine_run_id=?',('a'*32,))
        job=dict(db.execute('SELECT * FROM jobs').fetchone())
    directory=execution_workspace(store,job)/'e'/('a'*32)/'codrax';directory.mkdir(parents=True)
    value=dict(schema=1,endpoint_id='slot',owner={'pid':123,'start_identity':'identity'},
               started_at=70,updated_at=95,successful=0,failed=0,recent=[])
    progress_path(directory,'slot').write_text(json.dumps(value))
    assert endpoint_progress(store,job,'slot',100)['throughput_per_minute'] is None


def test_progress_is_bounded_and_excludes_failure_cancel_and_cache(tmp_path,monkeypatch):
    from perfsage import codrax_runtime
    clock=[100.0];monkeypatch.setattr(codrax_runtime.time,'time',lambda:clock[0])
    progress=codrax_runtime.EndpointProgress(tmp_path,'slot')
    for number in range(100):
        clock[0]+=1;progress.finished('succeeded')
    progress.finished('failed');progress.finished('cancelled')
    value=json.loads(progress.path.read_text())
    assert value['successful']==100 and value['failed']==1 and len(value['recent'])==61
    assert value['owner']['pid']==os.getpid()
    def denied(*args,**kwargs):raise PermissionError('synthetic')
    monkeypatch.setattr(Path,'write_text',denied)
    progress.finished('succeeded')  # Monitoring cannot fail an analysis call.


@pytest.mark.parametrize('change',[{'successful':True},{'recent':[[90,10]]},
    {'started_at':float('nan')},{'recent':[[90,1],[80,1]]}])
def test_malformed_speed_record_stays_unknown(tmp_path,change):
    from perfsage.codrax_runtime import progress_path
    from perfsage.workbench.worker import execution_workspace
    from perfsage.workbench.codrax_status import endpoint_progress
    store=Store(tmp_path).initialize();setup(store,{'id':'slot','path':sys.executable,'args':[]})
    with store.db(write=True) as db:
        db.execute('UPDATE jobs SET engine_run_id=?',('a'*32,))
        job=dict(db.execute('SELECT * FROM jobs').fetchone())
    directory=execution_workspace(store,job)/'e'/('a'*32)/'codrax';directory.mkdir(parents=True)
    value=dict(schema=1,endpoint_id='slot',owner={'pid':123,'start_identity':'identity'},
               started_at=70,updated_at=95,successful=3,failed=0,recent=[[90,3]])
    value.update(change);progress_path(directory,'slot').write_text(json.dumps(value))
    assert endpoint_progress(store,job,'slot',100) is None
