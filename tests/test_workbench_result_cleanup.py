import json
from pathlib import Path
import sqlite3
import pytest
from test_workbench_scheduler import store,job
from perfsage.workbench.worker import execution_workspace
from perfsage.workbench.result_cleanup_plan import completed_run_plans,shared_cache_plan


def published(store,status='completed',scope='run'):
    job(store,'done',status=status,engine_run_id='run')
    workspace=execution_workspace(store,{'project_id':'p1'});run=workspace/'e'/'run';run.mkdir(parents=True)
    (run/'codrax-report.html').write_text('synthetic report')
    (run/'analysis.json').write_text('{"status":"completed"}')
    (run/'import.json').write_text(json.dumps(dict(schema='perfsage-vnext-import/1',cache_scope=scope)))
    cache=run/'compact-indices';cache.mkdir();(cache/'index.psidx').write_bytes(b'synthetic index')
    with store.db(write=True) as db:
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access) VALUES(?,?,?,?,?,?,?)',
            ('report','done','p1','report.html',str(run/'codrax-report.html'),'text/html','report'))
    return run


def legacy(store):
    run=published(store,scope='shared');parent=run.parent
    cache=parent/'stage-cache';cache.mkdir();(cache/'parsed.db').write_bytes(b'synthetic cached facts')
    with sqlite3.connect(str(parent/'catalog.sqlite')) as db:
        db.execute('CREATE TABLE run(run_id TEXT,status TEXT)')
        db.execute("INSERT INTO run VALUES('run','completed')")
    return run,cache


@pytest.mark.parametrize('status',['partial','failed','cancelled','running','recovery_required','queued'])
def test_unfinished_registration_retains_all_work(store,status):
    run=published(store,status=status)
    assert completed_run_plans(store)==[]
    assert (run/'compact-indices/index.psidx').exists()


def test_exemption_protects_completed_run_and_shared_cache(store):
    from perfsage.workbench.result_cleanup import cleanup_completed
    run,cache=legacy(store)
    plan=completed_run_plans(store)[0]
    with store.db(write=True) as db:
        db.execute("INSERT INTO settings VALUES('cleanup-exempt:jobs:done','true')")
    assert completed_run_plans(store)==[] and completed_run_plans(store,'done')==[]
    assert shared_cache_plan(store,plan) is None
    cleanup_completed(store)
    assert (run/'compact-indices/index.psidx').exists() and (cache/'parsed.db').exists()


def test_owned_plan_is_read_only_and_bounded(store):
    run=published(store)
    plans=completed_run_plans(store);assert len(plans)==1
    assert plans[0]['run']==run and plans[0]['targets']==[run/'compact-indices']
    assert (run/'compact-indices/index.psidx').read_bytes()==b'synthetic index'
    assert shared_cache_plan(store,plans[0]) is None


def test_registered_input_inside_cache_is_protected(store):
    run=published(store)
    with store.db(write=True) as db:
        db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side) VALUES(?,?,?,?,?,?,?)',
            ('input','fixture-p1','p1','input',str(run/'compact-indices/index.psidx'),15,'target'))
    assert completed_run_plans(store)[0]['targets']==[]


def test_same_run_unfinished_consumer_blocks_owned_cleanup(store):
    run=published(store)
    job(store,'unfinished',status='partial',engine_run_id='run')
    assert completed_run_plans(store)==[]


def test_shared_cache_only_planned_after_every_consumer_completes(store):
    run,cache=legacy(store)
    plan=shared_cache_plan(store,completed_run_plans(store)[0])
    assert plan['targets']==[cache]
    assert (cache/'parsed.db').exists()  # Planning never unlinks or renames.
    job(store,'unfinished',status='partial',engine_run_id='other')
    assert shared_cache_plan(store,completed_run_plans(store)[0]) is None


def test_pending_continuation_blocks_owned_and_shared_cleanup(store):
    from perfsage.workbench.result_cleanup import cleanup_completed
    run,cache=legacy(store)
    frames=run/'completed-frames';frames.mkdir()
    plan=completed_run_plans(store)[0]
    (run/'native-continuation-pending.json').write_text('{}')
    assert completed_run_plans(store)==[]
    assert shared_cache_plan(store,plan) is None
    cleanup_completed(store)
    assert frames.is_dir() and cache.is_dir()


@pytest.mark.parametrize('state',['partial','running','failed','cancelled','imported'])
def test_catalogued_incomplete_consumer_blocks_shared_plan(store,state):
    run,cache=legacy(store)
    with sqlite3.connect(str(run.parent/'catalog.sqlite')) as db:db.execute('INSERT INTO run VALUES(?,?)',('unknown',state))
    assert shared_cache_plan(store,completed_run_plans(store)[0]) is None
    assert (cache/'parsed.db').exists()


def test_engine_lease_and_missing_result_prevent_shared_plan(store):
    run,cache=legacy(store)
    with sqlite3.connect(str(run.parent.parent/'catalog.sqlite')) as db:
        db.execute('CREATE TABLE window_task(run_id TEXT,status TEXT,cancel_requested INTEGER,lease_until REAL)')
        db.execute("INSERT INTO window_task VALUES('other','running',0,1)")
    assert shared_cache_plan(store,completed_run_plans(store)[0]) is None
    with sqlite3.connect(str(run.parent.parent/'catalog.sqlite')) as db:db.execute('DELETE FROM window_task')
    (run/'analysis.json').unlink()
    assert completed_run_plans(store)==[]


def test_shared_registered_output_is_protected(store):
    run,cache=legacy(store)
    with store.db(write=True) as db:
        db.execute('INSERT INTO artifacts(id,job_id,project_id,name,path,media_type,access) VALUES(?,?,?,?,?,?,?)',
            ('evidence','done','p1','evidence.json',str(cache/'parsed.db'),'application/json','report'))
    assert shared_cache_plan(store,completed_run_plans(store)[0]) is None


def test_shared_manifest_input_and_uncatalogued_run_are_protected(store):
    run,cache=legacy(store)
    value=json.loads((run/'import.json').read_text());value['sources']=[{'path':str(cache/'parsed.db')}]
    (run/'import.json').write_text(json.dumps(value))
    assert shared_cache_plan(store,completed_run_plans(store)[0]) is None
    value['sources']=[];(run/'import.json').write_text(json.dumps(value))
    unknown=run.parent/'not-registered';unknown.mkdir();(unknown/'import.json').write_text(json.dumps(value))
    assert shared_cache_plan(store,completed_run_plans(store)[0]) is None


def test_completed_run_cleanup_preserves_results_and_registered_source(store):
    from perfsage.workbench.result_cleanup import cleanup_completed
    run=published(store)
    source=store.project_dir('p1')/'uploads'/'original.ftrace';source.parent.mkdir(parents=True);source.write_bytes(b'original')
    with store.db(write=True) as db:
        db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side) VALUES(?,?,?,?,?,?,?)',
            ('source','fixture-p1','p1','original.ftrace',str(source),8,'target'))
    cleanup_completed(store)
    assert not (run/'compact-indices').exists()
    assert (run/'codrax-report.html').is_file() and (run/'analysis.json').is_file() and (run/'import.json').is_file()
    assert source.read_bytes()==b'original'


def test_verified_shared_cleanup_only_removes_unused_derived_bytes(store):
    from perfsage.workbench.result_cleanup import cleanup_completed
    run,cache=legacy(store)
    cleanup_completed(store)
    assert not cache.exists() and not (run/'compact-indices').exists()
    assert (run/'analysis.json').is_file() and (run/'codrax-report.html').is_file()
    assert (run.parent/'catalog.sqlite').is_file()
    cleanup_completed(store)
    with store.db() as db:
        assert db.execute("SELECT COUNT(*) FROM audit WHERE action='results.derived_work_detached'").fetchone()[0]==1


def test_partial_consumer_keeps_shared_work_but_not_other_completed_run_work(store):
    from perfsage.workbench.result_cleanup import cleanup_completed
    run,cache=legacy(store);job(store,'unfinished',status='partial',engine_run_id='other')
    cleanup_completed(store)
    assert (cache/'parsed.db').is_file() and not (run/'compact-indices').exists()


def test_stale_plan_is_rechecked_before_any_shared_detach(store,monkeypatch):
    from perfsage.workbench import result_cleanup
    run,cache=legacy(store)
    plan=completed_run_plans(store)[0];assert shared_cache_plan(store,plan)
    job(store,'arrived',status='queued',engine_run_id='new')
    result_cleanup._detach_verified_shared(store,plan)
    assert (cache/'parsed.db').exists()


def test_submission_between_shared_planning_and_locked_commit_preserves_cache(store,monkeypatch):
    from perfsage.workbench import result_cleanup
    run,cache=legacy(store);plan=completed_run_plans(store)[0]
    original=result_cleanup.shared_cache_plan;calls=[]
    def arrive(store,plan):
        result=original(store,plan);calls.append(result)
        if len(calls)==1:job(store,'arrived',status='queued',engine_run_id='new')
        return result
    monkeypatch.setattr(result_cleanup,'shared_cache_plan',arrive)
    result_cleanup._detach_verified_shared(store,plan)
    assert len(calls)==2 and calls[0] and calls[1] is None
    assert (cache/'parsed.db').exists()


def test_detached_cleanup_failure_is_retried_without_losing_reports(store,monkeypatch):
    from perfsage.workbench import result_cleanup
    run,cache=legacy(store)
    unlink=Path.unlink
    def fail(path,*args,**kwargs):
        if 'result-retention' in path.parts and path.name=='parsed.db':raise PermissionError('synthetic')
        return unlink(path,*args,**kwargs)
    monkeypatch.setattr(Path,'unlink',fail)
    result_cleanup.cleanup_completed(store)
    assert not cache.exists() and list((store.root/'tmp/result-retention').rglob('parsed.db'))
    assert (run/'codrax-report.html').exists()
    monkeypatch.setattr(Path,'unlink',unlink)
    result_cleanup.cleanup_completed(store)
    assert not list((store.root/'tmp/result-retention').iterdir())


def test_maintenance_runs_off_dispatch_thread(store,monkeypatch):
    from threading import Event
    from perfsage.workbench import result_cleanup
    entered=Event();release=Event();calls=[]
    def blocked(store,**kwargs):calls.append(store);entered.set();release.wait(5)
    monkeypatch.setattr(result_cleanup,'cleanup_completed',blocked)
    cleanup=result_cleanup.ResultCleanup(store);cleanup.tick()
    assert entered.wait(2)
    cleanup.tick();assert calls==[store]
    release.set();cleanup.thread.join(timeout=2)
    cleanup.close();cleanup.next_check=0;cleanup.tick();assert calls==[store]
