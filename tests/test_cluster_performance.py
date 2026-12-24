from io import BytesIO
from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.cluster_monitor import ClusterMonitor
from perfsage.runtime.contracts import ResourceDemand,WorkUnit
from perfsage.runtime.database import SQLiteDatabase
from perfsage.runtime.repository import DurableTaskRepository
from perfsage.workbench.storage import Store
from perfsage.workbench.analysis_performance import snapshot


def test_unit_commit_throughput_is_deduplicated_and_windowed(tmp_path):
    repo=DurableTaskRepository(SQLiteDatabase(tmp_path/'runtime.sqlite'),clock=lambda:100).initialize()
    exercise_unit_throughput(repo,tmp_path)


def exercise_unit_throughput(repo,tmp_path):
    repo.clock=lambda:100
    repo.register_node('node',ResourceDemand(4))
    objects=LocalArtifactStore(tmp_path/'objects');ref=objects.put(BytesIO(b'{}'),schema_version='test/1',access_domain='project')
    task=repo.create_idempotent('task',ref);unit=WorkUnit(task.task_id,1,'case','plan/1','trace-analysis',(ref,))
    repo.register_unit(unit);repo.seal_plan(task.task_id,1,(unit.unit_id,))
    lease=repo.claim(unit.unit_id,'owner','node',ResourceDemand())
    repo.clock=lambda:120;repo.commit_unit_if_current(lease,1,(ref,))
    repo.clock=lambda:130;repo.commit_unit_if_current(lease,1,(ref,))
    result=ClusterMonitor(repo).performance()
    assert result['stages'][0]['completed']==1 and result['stages'][0]['average_seconds']==20
    assert result['stages'][0]['per_minute']==.2 and result['trace_per_hour'] is None
    repo.clock=lambda:500
    assert ClusterMonitor(repo).performance()['stages']==[]


def test_console_efficiency_counts_final_attempt_once_and_includes_retry_time(tmp_path):
    store=Store(tmp_path).initialize()
    with store.db(write=True) as db:
        db.execute("INSERT INTO users(id,username,password_hash) VALUES('u','u','unused')")
        db.execute("INSERT INTO projects(id,name,created) VALUES('p','p',0)")
        for identity,status,attempt,kind in [('done','completed',2,'analysis'),('gap','partial',1,'analysis'),('failed','failed',1,'analysis'),('input','completed',1,'prepare')]:
            db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,attempt,created,updated) '
                'VALUES(?,?,?,?,?,?,?,?,?,?,?)',(identity,'p','u',kind,identity,identity,'{}',status,attempt,0,1000))
        for identity,job,number,start,finish in [('a','done',1,100,120),('e','gap',1,970,990),('b','done',2,900,960),('c','failed',1,980,990),('d','input',1,970,980)]:
            db.execute('INSERT INTO attempts(id,job_id,number,status,started,finished) VALUES(?,?,?,?,?,?)',
                (identity,job,number,'completed',start,finish))
    result=snapshot(store,now=1000)
    assert result['completed']==2 and result['failed']==1 and result['jobs_per_hour']==2
    assert result['average_execution_seconds']==50 and result['trace_per_hour'] is None
    assert result['last_completed_execution'] is None
    quiet=snapshot(store,now=5000)
    assert quiet['jobs_per_hour']==0 and quiet['average_execution_seconds'] is None
    assert quiet['last_completed_execution']=={'finished_at':990,'execution_seconds':20}


def test_only_active_analysis_reads_attempt_telemetry(tmp_path,monkeypatch):
    from perfsage.workbench import analysis_performance
    store=Store(tmp_path).initialize()
    statuses=['preparing','running','stopping','queued','accepted','ready','failed','completed']
    with store.db(write=True) as db:
        db.execute("INSERT INTO users(id,username,password_hash) VALUES('u','u','unused')")
        db.execute("INSERT INTO projects(id,name,created) VALUES('p','p',0)")
        for i,status in enumerate(statuses+['running']):
            db.execute('INSERT INTO jobs(id,project_id,creator,kind,request_key,request_digest,request,status,attempt,created,updated) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?,?)',(str(i),'p','u','analysis' if i<len(statuses) else 'prepare',
                       str(i),'digest','{"private":"secret"}',status,2,i,1000))
    reads=[]
    def read(root,job,attempt):
        reads.append((job,attempt))
        return dict(execution_progress=dict(stage='parse',finished=3,total=10,current_file='secret'),
                    resources=dict(elapsed_seconds=23,rss_bytes=128),input_errors=['secret'])
    monkeypatch.setattr(analysis_performance,'read_progress',read)
    data=snapshot(store)
    assert data['running']==data['waiting']==3
    assert reads==[('0',2),('1',2),('2',2)]
    assert data['active_jobs'][1]['finished']==3 and data['active_jobs'][1]['rss_bytes']==128
    assert 'secret' not in str(data)
    from perfsage.workbench.agent_activity import observe_model_calls
    from perfsage.model_pool import role_activity
    with observe_model_calls(store.root,'1',2,dict(enabled=True)) as settings:
        with role_activity(settings,'operation'),role_activity(settings,'operation'),role_activity(settings,'version'):
            rows=snapshot(store)['active_jobs']
            assert rows[0]['agent_calls'] is None
            assert rows[1]['agent_calls']==dict(main=0,operation=2,version=1)
        assert snapshot(store)['active_jobs'][1]['agent_calls']==dict(main=0,operation=0,version=0)


def test_agent_activity_across_processes_and_cancel(tmp_path):
    import asyncio
    import subprocess
    import sys
    import pytest
    from perfsage.workbench.agent_activity import observe_model_calls, read_model_calls
    from perfsage.model_pool import role_activity
    with observe_model_calls(tmp_path,'job',3,dict(enabled=True)) as settings:
        with pytest.raises(asyncio.CancelledError),role_activity(settings,'main'):
            code=("import sys;from perfsage.workbench.agent_activity import read_model_calls;"
                  "assert read_model_calls(sys.argv[1],'job',3)==dict(main=1,operation=0,version=0)")
            subprocess.run([sys.executable,'-B','-c',code,str(tmp_path)],check=True)
            assert read_model_calls(tmp_path,'job',2) is None
            raise asyncio.CancelledError
        assert read_model_calls(tmp_path,'job',3)==dict(main=0,operation=0,version=0)
    # Unavailable telemetry must not prevent an admitted call.
    unavailable=tmp_path/'file'
    unavailable.touch()
    with observe_model_calls(unavailable,'job',1,dict(enabled=True)) as settings:
        with role_activity(settings,'main'):
            assert read_model_calls(unavailable,'job',1) is None
