"""Two admission lanes: real dispatcher selection, synthetic process launch only."""
import json
import pytest
from perfsage.workbench.analysis_queues import classify,available
from perfsage.workbench.worker_capacity import analysis_trace_count,worker_demand
from perfsage.workbench.scheduler import Scheduler
from perfsage.workbench.storage import encode
from test_workbench_scheduler import store,job


def dataset(store,count,version=False):
    frozen={}
    manifest={'complete':True,'entries':[{'kind':'trace','asset_id':str(i)} for i in range(count)]}
    if version:
        frozen={'version_groups':[{'selection_id':'target-1','items':[
            {'kind':'trace','id':str(i)} for i in range(count)]}]}
        manifest={}
    with store.db(write=True) as db:
        db.execute('UPDATE datasets SET request=?,manifest=? WHERE id=?',
                   (encode(frozen),encode(manifest),'fixture-p1'))


@pytest.mark.parametrize('count,lane',[(7,'small'),(8,'bulk'),(9,'bulk')])
@pytest.mark.parametrize('version',[False,True])
def test_threshold_counts_frozen_trace_inputs(store,count,lane,version):
    dataset(store,count,version)
    request={'dataset_ids':['fixture-p1']}
    assert classify(store,request,4)==(lane,count)


def test_count_keeps_dataset_namespace_and_unknown_is_bulk(store):
    dataset(store,3)
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET manifest=(SELECT manifest FROM datasets WHERE id='fixture-p1') WHERE id='fixture-p2'")
    assert analysis_trace_count(store,{'dataset_ids':['fixture-p1','fixture-p2']})==6
    with store.db(write=True) as db:db.execute("UPDATE datasets SET manifest='{}' WHERE id='fixture-p1'")
    assert classify(store,{'dataset_ids':['fixture-p1']},4)==('bulk',None)


def test_single_deferred_trace_does_not_reserve_entire_small_lane(store):
    dataset(store,1,version=True)
    assert worker_demand(store,{'engine_run_id':None},{'dataset_ids':['fixture-p1']},32)==1


def harness(store,monkeypatch,workers):
    scheduler=Scheduler(store,{'workers':workers})
    scheduler.started=True
    monkeypatch.setattr(scheduler,'_poll',lambda:None)
    monkeypatch.setattr(scheduler.result_cleanup,'tick',lambda:None)
    monkeypatch.setattr('perfsage.workbench.version_lifecycle.cleanup_finished',lambda store:None)
    launched=[]
    def launch(row,workers):
        launched.append((row['id'],workers))
        with store.db(write=True) as db:db.execute("UPDATE jobs SET status='running' WHERE id=?",(row['id'],))
        scheduler.active[row['id']]={'kind':'analysis','workers':workers}
    monkeypatch.setattr(scheduler,'_launch',launch)
    return scheduler,launched


def enqueue(store,name,count):
    # Each queued job has an independent frozen dataset, even when IDs overlap.
    with store.db(write=True) as db:
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,manifest,created) VALUES(?,?,?,?,?,?,?)',
                   (name+'-data','p1','u1','ready','{}',encode({'complete':True,'entries':[
                       {'kind':'trace','asset_id':str(i)} for i in range(count)]}),0))
    job(store,name,request=encode({'dataset_ids':[name+'-data'],'configuration':{'workers':4},'kind':'trace'}))


def test_small_arrival_starts_while_bulk_still_running(store,monkeypatch):
    scheduler,launched=harness(store,monkeypatch,4)
    enqueue(store,'bulk',20);scheduler.tick()
    assert launched==[('bulk',3)]
    enqueue(store,'bulk2',20);enqueue(store,'small',1);scheduler.tick()
    assert launched==[('bulk',3),('small',1)]
    assert sum(item['workers'] for item in scheduler.active.values())==4


@pytest.mark.parametrize('workers,bulk_grant,small_reserve',[(10,9,1),(24,21,3),(32,28,4)])
def test_bulk_uses_ninety_percent_and_late_small_jobs_use_reserve(
        store,monkeypatch,workers,bulk_grant,small_reserve):
    scheduler,launched=harness(store,monkeypatch,workers)
    enqueue(store,'bulk',2*workers);scheduler.tick()
    assert launched==[('bulk',bulk_grant)]
    enqueue(store,'bulk2',2*workers)
    for i in range(small_reserve):enqueue(store,'small'+str(i),1)
    scheduler.tick()
    assert launched==[('bulk',bulk_grant)]+[('small'+str(i),1) for i in range(small_reserve)]
    assert sum(item['workers'] for item in scheduler.active.values())==workers


@pytest.mark.parametrize('workers,bulk_grant',[(2,1),(4,3),(9,8),(10,9),(11,9),(20,18),(21,18),(24,21),(32,28)])
def test_ten_percent_reserve_rounds_up_to_whole_workers(workers,bulk_grant):
    assert available('bulk',workers,{'bulk':0})==bulk_grant
    assert available('bulk',workers,{'bulk':bulk_grant})==0


def test_small_queue_cannot_starve_bulk(store,monkeypatch):
    scheduler,launched=harness(store,monkeypatch,4)
    enqueue(store,'bulk',20)
    for i in range(6):enqueue(store,'small'+str(i),1)
    scheduler.tick()
    assert [name for name,_ in launched]==['small0','small1','small2','bulk']
    assert launched[-1]==('bulk',1)


def test_one_worker_alternates_when_both_queues_wait(store,monkeypatch):
    scheduler,launched=harness(store,monkeypatch,1)
    enqueue(store,'bulk',10);enqueue(store,'small',1);scheduler.tick()
    assert launched==[('small',1)]
    scheduler.active.clear()
    with store.db(write=True) as db:db.execute("UPDATE jobs SET status='completed' WHERE id='small'")
    enqueue(store,'small2',1);scheduler.tick()
    assert launched[-1]==('bulk',1)


def test_lane_limits_never_overgrant():
    for workers in range(2,33):
        assert available('small',workers,{'small':0})==workers-1
        assert 1<=available('bulk',workers,{'bulk':0})<workers
        assert available('bulk',workers,{'bulk':workers})==0


def test_launch_persists_queue_and_exact_worker_grant(store,monkeypatch):
    dataset(store,10)
    job(store,'launch')
    class Tree:
        pid=123
        identity='synthetic-owned'
        def __init__(self,*args,**kwargs):pass
        def release(self,token):pass
    monkeypatch.setattr('perfsage.workbench.scheduler.ProcessTree',Tree)
    scheduler=Scheduler(store,{'workers':4})
    with store.db() as db:row=db.execute("SELECT * FROM jobs WHERE id='launch'").fetchone()
    scheduler._launch(row,3)
    with store.db() as db:
        row=db.execute("SELECT projection,status,attempt FROM jobs WHERE id='launch'").fetchone()
    projection=json.loads(row['projection'])
    assert row['status']=='running' and row['attempt']==1
    assert projection['allocated_workers']==3
    assert projection['analysis_queue']=='bulk'
    assert projection['analysis_trace_count']==10
    assert projection['analysis_queue_threshold']==8
