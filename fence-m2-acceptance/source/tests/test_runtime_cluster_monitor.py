from io import BytesIO
from perfsage.runtime.artifacts import LocalArtifactStore
from perfsage.runtime.cluster_monitor import ClusterMonitor
from perfsage.runtime.contracts import ResourceDemand,WorkUnit
from perfsage.runtime.database import SQLiteDatabase
from perfsage.runtime.repository import DurableTaskRepository


def test_node_status_uses_heartbeat_and_preserves_quarantined_capacity(tmp_path):
    repo=DurableTaskRepository(SQLiteDatabase(tmp_path/'cluster.sqlite'),clock=lambda:100).initialize()
    exercise_node_status(repo,tmp_path)


def exercise_node_status(repo,tmp_path):
    repo.clock=lambda:100
    repo.register_node('a',ResourceDemand(16,4096,8192));repo.register_node('b',ResourceDemand(8))
    assert ClusterMonitor(repo).snapshot()['items'][0]['status']=='unknown'
    repo.heartbeat_node('b')
    objects=LocalArtifactStore(tmp_path/'objects');ref=objects.put(BytesIO(b'{}'),schema_version='test/1',access_domain='project')
    task=repo.create_idempotent('one',ref);unit=WorkUnit(task.task_id,1,'one','plan/1','trace-analysis',(ref,))
    repo.register_unit(unit);repo.seal_plan(task.task_id,1,(unit.unit_id,))
    assert repo.claim(unit.unit_id,'owner','a',ResourceDemand(4,1024,2048)) is not None
    repo.heartbeat_node('a',dict(cpu_percent=20,network_rx_bps=4096))
    monitor=ClusterMonitor(repo);snap=monitor.snapshot()
    assert snap['summary']['online']==2 and snap['items'][0]['status']=='busy'
    assert snap['items'][0]['workers_reserved']==4 and snap['items'][0]['work'][0]['task_id']==task.task_id
    repo.clock=lambda:146
    offline=monitor.snapshot()['items'][0]
    assert offline['status']=='offline' and offline['workers_reserved']==4
    repo.quarantine_node('a');repo.heartbeat_node('a')
    assert monitor.snapshot()['items'][0]['status']=='quarantined'
    assert monitor.snapshot(limit=1)['next_cursor']=='a'
    assert monitor.snapshot(after='a',limit=1)['items'][0]['node_id']=='b'
    assert 'input_refs' not in str(snap) and 'request_ref' not in str(snap)


def test_unconfigured_monitor_does_not_create_a_database(monkeypatch):
    monkeypatch.delenv('PERFSAGE_CLUSTER_MONITOR_DSN',raising=False)
    from perfsage.runtime.cluster_monitor import from_environment
    assert from_environment() is None
