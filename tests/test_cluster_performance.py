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
