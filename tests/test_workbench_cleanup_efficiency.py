"""Cleanup scheduling and no-work traversal costs, using synthetic results only."""
from contextlib import contextmanager
from pathlib import Path
from threading import Event
import time

from test_workbench_scheduler import store,job
from test_workbench_result_cleanup import published,legacy
from perfsage.workbench.worker import execution_workspace
from perfsage.workbench import result_cleanup,result_cleanup_plan,deletion_safety


def idle_runs(store,count=103):
    workspace=execution_workspace(store,{'project_id':'p1'})
    runs=[]
    job(store,'template',status='completed',engine_run_id='template')
    with store.db(write=True) as db:
        template=dict(db.execute("SELECT * FROM jobs WHERE id='template'").fetchone())
        db.execute("DELETE FROM jobs WHERE id='template'")
        for n in range(count):
            name='idle%03d'%n;row=dict(template,id=name,request_key=name,engine_run_id=name,engine_request_id='request-'+name)
            db.execute('INSERT INTO jobs('+','.join(row)+') VALUES('+','.join('?' for _ in row)+')',tuple(row.values()))
            run=workspace/'e'/name;run.mkdir(parents=True)
            (run/'codrax-report.html').write_text('retained report')
            (run/'analysis.json').write_text('{}')
            (run/'import.json').write_text('{"schema":"perfsage-vnext-import/1","cache_scope":"run"}')
            (run/'native-unit-order.json').write_text('{"receipts":[]}')
            retained=run/'native-unit-checkpoints';retained.mkdir()
            for k in range(4):(retained/('%d.json'%k)).write_text('{"retained":true}')
            db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access) VALUES(?,?,?,?,?,?,?)',
                (name,name,'p1','report.html',str(run/'codrax-report.html'),'text/html','report'))
            runs.append(run)
    return runs


def test_103_idle_results_two_sweeps_do_not_walk_or_parse_retained_data(store,monkeypatch):
    runs=idle_runs(store)
    original_walk=deletion_safety.os.walk;original_read=Path.read_text;original_db=store.db
    counts=dict(walks=0,manifest_reads=0,db_sessions=0)
    def walk(*args,**kwargs):
        counts['walks']+=1
        return original_walk(*args,**kwargs)
    def read(path,*args,**kwargs):
        if path.name in ('import.json','native-unit-order.json'):counts['manifest_reads']+=1
        return original_read(path,*args,**kwargs)
    @contextmanager
    def db(*args,**kwargs):
        counts['db_sessions']+=1
        with original_db(*args,**kwargs) as value:yield value
    monkeypatch.setattr(deletion_safety.os,'walk',walk)
    monkeypatch.setattr(Path,'read_text',read)
    monkeypatch.setattr(store,'db',db)
    result_cleanup.cleanup_completed(store);result_cleanup.cleanup_completed(store)
    assert counts==dict(walks=0,manifest_reads=0,db_sessions=4)
    assert sum(len(list((run/'native-unit-checkpoints').iterdir())) for run in runs)==412
    assert all((run/'codrax-report.html').is_file() and (run/'analysis.json').is_file() for run in runs)
    # No permanent "clean" marker: newly recreated work must be discovered.
    target=runs[-1]/'compact-indices';target.mkdir();(target/'index.psidx').write_bytes(b'new work')
    result_cleanup.cleanup_completed(store)
    assert not target.exists() and counts['walks']>=2
    assert (runs[-1]/'native-unit-checkpoints/0.json').is_file()


def test_no_shared_candidates_never_reads_manifest(store,monkeypatch):
    run=published(store);plan=result_cleanup_plan.completed_run_plans(store)[0]
    read=Path.read_text
    def fail_manifest(path,*args,**kwargs):
        if path.name=='import.json':raise AssertionError('no shared work needs no manifest')
        return read(path,*args,**kwargs)
    monkeypatch.setattr(Path,'read_text',fail_manifest)
    assert result_cleanup_plan.shared_cache_plan(store,plan) is None


def test_shared_only_work_is_still_reclaimed(store):
    run,cache=legacy(store)
    import shutil
    shutil.rmtree(run/'compact-indices')
    result_cleanup.cleanup_completed(store)
    assert not cache.exists() and (run/'codrax-report.html').is_file()


def test_slow_sweep_cools_down_from_completion_even_on_failure(store,monkeypatch):
    entered=Event();release=Event();clock=[0];calls=[]
    monkeypatch.setattr(result_cleanup.time,'monotonic',lambda:clock[0])
    def sweep(store,**kwargs):
        calls.append(clock[0]);entered.set();assert release.wait(3)
        clock[0]=120
        raise OSError('synthetic retryable failure')
    monkeypatch.setattr(result_cleanup,'cleanup_completed',sweep)
    cleanup=result_cleanup.ResultCleanup(store);cleanup.tick();assert entered.wait(2)
    clock[0]=100;cleanup.tick();assert len(calls)==1
    release.set();cleanup.thread.join(timeout=3)
    assert not cleanup.thread.is_alive() and cleanup.next_check==180
    clock[0]=179;cleanup.tick();assert len(calls)==1
    clock[0]=180;cleanup.tick();cleanup.thread.join(timeout=3)
    assert len(calls)==2
    cleanup.close()


def test_shutdown_between_plans_does_not_start_another_cleanup(store,monkeypatch):
    run=published(store);plan=result_cleanup_plan.completed_run_plans(store)[0]
    stopping=[False];calls=[]
    monkeypatch.setattr(result_cleanup,'completed_run_plans',lambda store,job_id=None,**kwargs:[plan,plan] if job_id is None else [plan])
    def clean(*args,**kwargs):calls.append(args[0]);stopping[0]=True
    monkeypatch.setattr(result_cleanup,'clean_completed_run',clean)
    monkeypatch.setattr(result_cleanup,'_detach_verified_shared',lambda *args:(_ for _ in ()).throw(AssertionError('stopping')))
    result_cleanup.cleanup_completed(store,stopped=lambda:stopping[0])
    assert calls==[run] and (run/'compact-indices').is_dir()
