import time
from test_workbench_scheduler import store,job,get_job
from perfsage.workbench.storage import encode
from perfsage.workbench.scheduler import Scheduler


def preparation(store,name,project='p1',creator='u1',relative=None,root='shared'):
    with store.db(write=True) as db:
        db.execute('INSERT OR IGNORE INTO import_roots(id,project_id,path,label) VALUES(?,?,?,?)',
                   (root,project,str(store.root/'source'),root))
        request=dict(sources=[dict(root_id=root,relative_path=relative)] if relative is not None
                     else [dict(asset_id='asset-'+name)])
        db.execute('INSERT INTO datasets(id,project_id,creator,status,request,created) VALUES(?,?,?,?,?,?)',
                   (name,project,creator,'accepted',encode(request),time.time()))
    job(store,name,project,creator,kind='prepare',dataset_id=name,request='{}')
    return name


def test_busy_directory_does_not_block_other_path_or_file_upload(store):
    scheduler=Scheduler(store,dict(workers=4))
    preparation(store,'busy',relative='case/a')
    preparation(store,'same',creator='u2',relative='case/./a')
    preparation(store,'other',creator='u2',relative='case/b')
    preparation(store,'file',project='p2',creator='u2')
    with store.db(write=True) as db:db.execute("UPDATE jobs SET status='preparing' WHERE id='busy'")
    scheduler.active['busy']=dict(kind='prepare',workers=0)
    assert [row['id'] for row in scheduler._queue('prepare')]==['other','file']
    scheduler.active.clear()
    with store.db(write=True) as db:db.execute("UPDATE jobs SET status='completed' WHERE id='busy'")
    assert [row['id'] for row in scheduler._queue('prepare')]==['same','other','file']


def test_same_path_aliases_queue_fifo_across_projects(store):
    preparation(store,'first',relative='case/a')
    preparation(store,'second',project='p2',creator='u2',root='alias',relative='case/a')
    preparation(store,'independent',relative='case/b')
    assert [row['id'] for row in Scheduler(store)._queue('prepare')]==['first','independent']


def test_live_recovery_keeps_path_busy_and_memory_admission_is_bounded(store,monkeypatch):
    preparation(store,'lost',relative='case/a')
    preparation(store,'same',relative='case/a')
    preparation(store,'file')
    with store.db(write=True) as db:
        db.execute("UPDATE jobs SET status='recovery_required',pid=123,start_identity='live' WHERE id='lost'")
    monkeypatch.setattr('perfsage.workbench.scheduler.process_alive',lambda *args:True)
    assert Scheduler(store,dict(workers=1,prepare_workers=1,max_tree_rss_bytes=100))._queue('prepare')==[]
    scheduler=Scheduler(store,dict(workers=2,prepare_workers=2,max_tree_rss_bytes=100))
    assert [row['id'] for row in scheduler._queue('prepare')]==['file']
    scheduler.observed_memory=100
    assert scheduler._queue('prepare')==[]


def test_tick_launches_independent_preparations_without_waiting_for_shared_tools(store,monkeypatch):
    preparation(store,'directory',relative='case/a')
    preparation(store,'same',creator='u2',relative='case/a')
    preparation(store,'file',project='p2',creator='u2')
    preparation(store,'other',relative='case/b')
    scheduler=Scheduler(store,dict(workers=4));scheduler.started=True
    monkeypatch.setattr(scheduler,'_poll',lambda:None)
    monkeypatch.setattr(scheduler.result_cleanup,'tick',lambda:None)
    launched=[]
    def launch(row,workers=None):
        launched.append(row['id'])
        with store.db(write=True) as db:db.execute("UPDATE jobs SET status='preparing' WHERE id=?",(row['id'],))
        scheduler.active[row['id']]=dict(kind='prepare',workers=workers)
    monkeypatch.setattr(scheduler,'_launch',launch)
    scheduler.tick()
    assert set(launched)=={'directory','file','other'}
    assert get_job(store,'same')['status']=='queued'


def test_file_upload_never_invokes_operation_or_inode_tools(monkeypatch):
    from perfsage.workbench.prepared_metadata import prepare
    from perfsage.vnext import local_tools
    monkeypatch.setattr(local_tools,'collect',lambda *args:(_ for _ in ()).throw(AssertionError('unexpected tool')))
    manifest=dict(entries=[dict(asset_id='file',kind='trace',path='upload.ftrace')])
    assert prepare(None,None,dict(sources=[dict(asset_id='file')]),manifest,lambda:False) is manifest


def test_prepare_and_analysis_have_independent_bounded_grants(store,monkeypatch):
    preparation(store,'directory',relative='case/a')
    job(store,'analysis')
    with store.db(write=True) as db:
        db.execute("UPDATE datasets SET manifest=? WHERE id='fixture-p1'",
            (encode(dict(complete=True,entries=[dict(kind='trace',asset_id=str(i),path=str(i)) for i in range(16)])),))
    scheduler=Scheduler(store,dict(workers=4,prepare_workers=8));scheduler.started=True
    monkeypatch.setattr(scheduler,'_poll',lambda:None)
    monkeypatch.setattr(scheduler.result_cleanup,'tick',lambda:None)
    launched={}
    def launch(row,workers=None):
        launched[row['id']]=workers
        with store.db(write=True) as db:
            db.execute("UPDATE jobs SET status='running' WHERE id=?",(row['id'],))
        scheduler.active[row['id']]=dict(kind=row['kind'],workers=workers)
    monkeypatch.setattr(scheduler,'_launch',launch)
    scheduler.tick()
    assert launched['directory']==8
    assert launched['analysis']==3  # Existing bulk lane leaves one for small jobs.
    preparation(store,'next',relative='case/b')
    assert scheduler._queue('prepare')==[]


def test_analysis_and_live_recovery_do_not_consume_prepare_budget(store,monkeypatch):
    preparation(store,'directory',relative='case/a')
    job(store,'lost',status='recovery_required',pid=123,start_identity='live',
        projection=encode(dict(allocated_workers=4)))
    monkeypatch.setattr('perfsage.workbench.scheduler.process_alive',lambda *args:True)
    scheduler=Scheduler(store,dict(workers=4,prepare_workers=8))
    scheduler.active['active']=dict(kind='analysis',workers=4)
    assert [row['id'] for row in scheduler._queue('prepare')]==['directory']


def test_prepare_budget_default_override_and_validation():
    import pytest
    from perfsage.workbench.contracts import runtime_limits
    assert runtime_limits()['prepare_workers']==8
    assert runtime_limits(dict(prepare_workers=16))['prepare_workers']==16
    for value in (0,-1,True,None,1.5):
        with pytest.raises(ValueError,match='prepare_workers'):
            runtime_limits(dict(prepare_workers=value))
