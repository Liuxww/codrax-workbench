"""Linear cleanup discovery keeps publication, ownership and fresh alias proofs."""
from pathlib import Path
import os

import pytest

from perfsage.result_retention import ProtectedPaths, existing_working_targets, working_targets
from perfsage.workbench import result_cleanup, result_cleanup_plan
from perfsage.workbench.contracts import WorkbenchError
from test_workbench_cleanup_efficiency import idle_runs
from test_workbench_result_cleanup import published, store


def test_existing_discovery_preserves_target_names_order_and_recreated_work(tmp_path):
    for name in ('compact-indices', 'checkpoint-2.json', 'directory.part'):
        (tmp_path/name).mkdir()
    for name in ('analysis-cache.sqlite-wal', 'checkpoint-1.json', 'a.part', 'b.tmp', 'analysis.json', 'report.html'):
        (tmp_path/name).write_text('saved')
    expected=[p for p in working_targets(tmp_path) if p.exists() or p.is_symlink()]
    assert existing_working_targets(tmp_path)==expected
    (tmp_path/'native-facts').mkdir()
    assert tmp_path/'native-facts' in existing_working_targets(tmp_path)
    assert tmp_path/'analysis.json' not in existing_working_targets(tmp_path)


def test_ancestor_index_matches_existing_path_semantics_not_string_prefix(tmp_path):
    protected=[tmp_path/'cache'/'inside'/'input.sys', tmp_path/'cache-other'/'file',
               tmp_path/'UPPER'/'Mixed.txt']
    index=ProtectedPaths(protected)
    for target in (tmp_path,tmp_path/'cache',tmp_path/'cache-other',tmp_path/'cache-o',
                   tmp_path/'cache'/'inside',tmp_path/'upper',tmp_path/'cache'/'input'):
        assert index.blocks(target)==any(target==p or target in p.parents for p in protected)
    assert tuple(index)==tuple(p.absolute() for p in protected)


def test_discovery_retains_platform_path_case_semantics(tmp_path):
    (tmp_path/'COMPACT-INDICES').mkdir()
    for name in ('ANALYSIS-CACHE.SQLITE-WAL','CHECKPOINT-UPPER.JSON','UPPER.PART'):
        (tmp_path/name).write_text('work')
    expected=[p for p in working_targets(tmp_path) if p.exists() or p.is_symlink()]
    assert existing_working_targets(tmp_path)==expected


def test_snapshot_is_same_connection_fresh_on_commit_and_rebuilt_on_reconnect(store,monkeypatch):
    run=published(store);real=result_cleanup_plan._registered_paths;reads=[]
    def read(db):
        assert not db.in_transaction
        reads.append(1);value=real(db)
        assert not db.in_transaction
        return value
    monkeypatch.setattr(result_cleanup_plan,'_registered_paths',read)
    with store.db() as db:
        snapshot=result_cleanup_plan.ProtectedPathSnapshot(db)
        first=snapshot.read();assert snapshot.read() is first and len(reads)==1
        with store.db(write=True) as writer:
            writer.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side) VALUES(?,?,?,?,?,?,?)',
                ('new','fixture-p1','p1','source',str(run/'compact-indices/input.sys'),1,'target'))
        current=snapshot.read()
        assert current is not first and current.blocks(run/'compact-indices') and len(reads)==2
        assert not db.in_transaction
    with store.db() as db:
        assert result_cleanup_plan.ProtectedPathSnapshot(db).read().blocks(run/'compact-indices')
        assert len(reads)==3  # data_version numbers from different connections are never compared.


def test_commit_during_index_read_retries_and_keeps_new_input(store,monkeypatch):
    run=published(store);read=result_cleanup_plan._registered_paths;calls=[]
    def changed(db):
        value=read(db);calls.append(1)
        if len(calls)==1:
            with store.db(write=True) as writer:
                writer.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side) VALUES(?,?,?,?,?,?,?)',
                    ('during','fixture-p1','p1','source',str(run/'compact-indices/input.sys'),1,'target'))
        return value
    monkeypatch.setattr(result_cleanup_plan,'_registered_paths',changed)
    with store.db() as db:
        assert result_cleanup_plan.ProtectedPathSnapshot(db).read().blocks(run/'compact-indices')
    assert len(calls)==2


def test_catalog_continuously_changing_is_bounded_not_stale_permission(store,monkeypatch):
    published(store);read=result_cleanup_plan._registered_paths;calls=[]
    def changed(db):
        value=read(db);calls.append(1)
        with store.db(write=True) as writer:writer.execute("UPDATE jobs SET attempt=attempt+1 WHERE id='done'")
        return value
    monkeypatch.setattr(result_cleanup_plan,'_registered_paths',changed)
    with store.db() as db:
        with pytest.raises(WorkbenchError):result_cleanup_plan.ProtectedPathSnapshot(db).read()
    assert len(calls)==3


def test_snapshot_rejects_an_explicit_read_transaction(store):
    published(store)
    with store.db() as db:
        db.execute('BEGIN')
        with pytest.raises(WorkbenchError):result_cleanup_plan.ProtectedPathSnapshot(db).read()
        db.rollback()


def test_input_registered_between_two_run_cleanups_is_not_removed(store,monkeypatch):
    runs=idle_runs(store,2)
    for run in runs:
        (run/'compact-indices').mkdir();(run/'compact-indices/index.psidx').write_bytes(b'work')
    real=result_cleanup.clean_completed_run;calls=[]
    def clean(*args,**kwargs):
        value=real(*args,**kwargs);calls.append(args[0])
        if len(calls)==1:
            with store.db(write=True) as db:
                db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side) VALUES(?,?,?,?,?,?,?)',
                    ('new','fixture-p1','p1','source',str(runs[1]/'compact-indices/index.psidx'),4,'target'))
        return value
    monkeypatch.setattr(result_cleanup,'clean_completed_run',clean)
    result_cleanup.cleanup_completed(store)
    assert not (runs[0]/'compact-indices').exists()
    assert (runs[1]/'compact-indices/index.psidx').read_bytes()==b'work'
    assert all((run/'analysis.json').exists() and (run/'codrax-report.html').exists() for run in runs)


def test_resumed_owner_after_sweep_plan_still_blocks_cleaning(store,monkeypatch):
    run=published(store);read=result_cleanup.completed_run_plans
    def plans(store,job_id=None,**kwargs):
        value=read(store,job_id,**kwargs)
        if job_id is None:
            with store.db(write=True) as db:db.execute("UPDATE jobs SET status='recovery_required' WHERE id='done'")
        return value
    monkeypatch.setattr(result_cleanup,'completed_run_plans',plans)
    result_cleanup.cleanup_completed(store)
    assert (run/'compact-indices/index.psidx').exists()


def test_many_cold_results_do_not_reload_global_paths_per_run(store,monkeypatch):
    runs=idle_runs(store,20)
    for run in runs:
        (run/'compact-indices').mkdir();(run/'compact-indices/index.psidx').write_bytes(b'work')
    original=result_cleanup_plan._registered_paths;reads=[]
    def read(db):reads.append(1);return original(db)
    monkeypatch.setattr(result_cleanup_plan,'_registered_paths',read)
    result_cleanup.cleanup_completed(store)
    assert len(reads)==2  # Initial plan + first same-connection proof, not one full alias load per run.
    assert all(not (run/'compact-indices').exists() for run in runs)


def test_idle_results_discovery_uses_directory_enumeration_not_hundreds_of_stats(store,monkeypatch):
    runs=idle_runs(store,100);original=os.stat;stats=[]
    def stat(*args,**kwargs):stats.append(1);return original(*args,**kwargs)
    monkeypatch.setattr(os,'stat',stat)
    result_cleanup.cleanup_completed(store)
    assert len(stats)<1000  # Previous implementation needed >30,000 for these 100 idle runs.
    assert all((run/'native-unit-checkpoints/0.json').exists() for run in runs)
