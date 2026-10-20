"""Ownership proof remains race-safe without holding the service writer."""
from threading import Event

import pytest

from test_workbench_result_cleanup import store,legacy
from test_workbench_write_transaction_boundaries import _while_paused
from perfsage.workbench import result_cleanup
from perfsage.workbench.result_cleanup_plan import completed_run_plans


@pytest.mark.parametrize('change',[None,'resume','input'])
def test_shared_proof_is_outside_writer_and_registration_changes_abort(store,monkeypatch,change):
    run,cache=legacy(store);plan=completed_run_plans(store)[0]
    entered,resume=Event(),Event();original=result_cleanup.shared_cache_plan;calls=0
    def slow(*args):
        nonlocal calls
        calls+=1;result=original(*args)
        if calls==2:
            entered.set();assert resume.wait(8)
        return result
    monkeypatch.setattr(result_cleanup,'shared_cache_plan',slow)
    def alter():
        with store.db(write=True) as db:
            if change=='resume':db.execute("UPDATE jobs SET status='queued' WHERE id='done'")
            elif change=='input':
                db.execute('INSERT INTO assets(id,dataset_id,project_id,name,storage_path,size,side) VALUES(?,?,?,?,?,?,?)',
                           ('new','fixture-p1','p1','protected',str(cache/'parsed.db'),1,'target'))
    _while_paused(store,lambda:result_cleanup._detach_verified_shared(store,plan),entered,resume,alter)
    assert cache.exists()==bool(change)
