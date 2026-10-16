"""Dependency facts reach the common frame kernel inside the one native call."""
from perfsage.native_analysis import execute
from test_sys_native_facts import capture,sw


def run(tmp_path,rows,end,policy=None):
    path=capture(tmp_path/'dependencies.sys',[(t*1_000_000,k,tid,f) for t,k,tid,f in rows])
    return execute([dict(path=path,identity='source')],
        [dict(source=0,tid=1,start_ns=1_000_000_000,end_ns=1_000_000_000+end*1_000_000)],policy=policy)['results'][0]


def events():
    return [(0,'sched_switch',1,sw(0,1)),(1,'print',1,dict(buf='B|1|Choreographer#doFrame 42')),
        (2,'print',1,dict(buf='B|1|waitingWork')),(10,'sched_switch',1,sw(1,2,'S')),
        (11,'print',2,dict(buf='B|1|workerCompute')),(90,'print',2,dict(buf='E')),
        (91,'sched_wakeup',2,dict(pid=1,success=1)),(92,'sched_switch',2,sw(2,1,'S')),
        (99,'print',1,dict(buf='E')),(100,'print',1,dict(buf='E')),(101,'sched_switch',1,sw(1,0))]


def test_running_blocker_is_investigated_without_python_query_callbacks(tmp_path,monkeypatch):
    import perfsage.analysis.sleep_source as sleep
    import perfsage.trace_pipeline_vnext as pipeline
    def forbidden(*a,**k):raise AssertionError('dependency queries escaped to Python')
    monkeypatch.setattr(pipeline,'query_snapshot',forbidden)
    if hasattr(sleep,'investigate'):monkeypatch.setattr(sleep,'investigate',forbidden)
    result=run(tmp_path,events(),101)
    assert result['primary_conclusion']['mechanism']=='sleep_dependency'
    assert result['primary_conclusion']['status']=='supported'
    child=result['sleep_investigation']['top_blocker']['result']
    assert child['thread_id']==2
    assert child['primary_conclusion']['mechanism']=='function_load'
    assert child['primary_conclusion']['function']=='workerCompute'
    assert child['states_ns']['sleep']==0


def test_disjoint_waits_do_not_add_the_runnable_gap(tmp_path):
    rows=[(0,'sched_switch',1,sw(0,1)),(1,'print',1,dict(buf='B|1|frameWork')),
        (10,'sched_switch',1,sw(1,2,'S')),(11,'print',2,dict(buf='B|1|firstWork')),
        (20,'print',2,dict(buf='E')),(21,'sched_wakeup',2,dict(pid=1,success=1)),
        (22,'sched_switch',2,sw(2,1,'R')),(200,'sched_switch',1,sw(1,2,'S')),
        (201,'print',2,dict(buf='B|1|secondWork')),(210,'print',2,dict(buf='E')),
        (211,'sched_wakeup',2,dict(pid=1,success=1)),(212,'sched_switch',2,sw(2,1,'S')),
        (220,'print',1,dict(buf='E')),(221,'sched_switch',1,sw(1,0))]
    result=run(tmp_path,rows,221)
    child=result['sleep_investigation']['top_blocker']['result']
    assert child['states_ns']['runnable']==0
    assert child['states_ns']['running']<=22_000_000
    assert child['states_ns']['sleep']==0


def test_exhausted_dependency_budget_stays_insufficient(tmp_path):
    result=run(tmp_path,events(),101,dict(max_wakeup_nodes=0))
    assert result['primary_conclusion']['status']=='insufficient'
    assert result['primary_conclusion']['mechanism']=='synchronous_wait'


def test_repeated_windows_reuse_dependency_source_without_leaking_budget(tmp_path):
    path=capture(tmp_path/'repeat.sys',[(t*1_000_000,k,tid,f) for t,k,tid,f in events()])
    window=dict(source=0,tid=1,start_ns=1_000_000_000,end_ns=1_101_000_000)
    rows=execute([dict(path=path,identity='source')],[window,window])['results']
    assert rows[0]['primary_conclusion']==rows[1]['primary_conclusion']
    assert rows[0]['sleep_investigation']==rows[1]['sleep_investigation']
    assert rows[0]['dependency_remaining_nodes']==rows[1]['dependency_remaining_nodes']
