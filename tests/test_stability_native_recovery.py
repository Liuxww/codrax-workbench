"""Actual native outcome/checkpoint/publication failures, then explicit recovery."""
import errno
import hashlib
import json
import os
from contextlib import nullcontext
from pathlib import Path

import pytest

from perfsage import native_unit
from perfsage.vnext import native_execution
from perfsage.workbench import worker
from perfsage.workbench.job_authority import request_resume,begin_attempt
from test_workbench_execution import service,prepared_request,create_job
from test_native_parallel_1_sources_scopes import FACT_TRACE,_source
from test_native_version_acceptance import _configuration
from test_stability_control_plane import evidence


def actual_implementation():
    value=native_unit.implementation_identity()
    if os.environ.get('PERFSAGE_NATIVE_LIBRARY'):
        assert value['artifact_sha256']==hashlib.sha256(Path(os.environ['PERFSAGE_NATIVE_LIBRARY']).read_bytes()).hexdigest()
    return value


def test_actual_native_checkpoint_rejects_corruption_then_restores(tmp_path):
    source=_source('stability-source',FACT_TRACE,sha256=hashlib.sha256(FACT_TRACE.read_bytes()).hexdigest())
    manifest=dict(run_id='stability-checkpoint',config=_configuration(),sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=native_execution._request(manifest,'stability-unit','stability-fingerprint',actual_implementation())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    outcome=native_unit.execute(request)
    target=tmp_path/'checkpoint'
    reference=native_execution._save_outcome(target,request,outcome,nullcontext,lambda:False)
    path=Path(reference['path']);original=path.read_bytes()
    path.write_bytes(original+b'corruption')
    with pytest.raises(native_unit.NativeUnitRejected):native_execution._resume_state(reference)
    path.write_bytes(original)
    resumed=native_execution._saved(target,request,resume=True)
    assert resumed==reference
    assert native_execution._load_outcome(resumed)['analysis']==outcome['analysis']
    evidence(tmp_path,actual_native=True,checkpoint_bytes=len(original),corruption_rejected=True,restored_identity_equal=True)


@pytest.mark.parametrize('fault',['memory','disk'])
def test_native_done_publication_fault_rolls_back_and_explicit_resume_publishes(service,monkeypatch,fault,tmp_path,offline_summary_model):
    from perfsage.workbench import job_authority
    actual_implementation()
    request,_=prepared_request(service,'trace')
    request['analysis_intensity']='low'
    selected=create_job(service,'publish-'+fault,request)
    real_outcome=job_authority.record_worker_outcome
    calls=[];injected=[]
    # Production checkpoints may stream or retain the outcome; observe all
    # execution entries rather than assuming the old bytes-returning path.
    for entry in ('execute','execute_checkpoint','execute_owned'):
        real_native=getattr(native_unit,entry)
        def actual_native(message,*args,_native=real_native,**kwargs):
            calls.append(message['unit_identity']);return _native(message,*args,**kwargs)
        monkeypatch.setattr(native_unit,entry,actual_native)
    def fail_commit(db,job_id,attempt,status,*args,**kwargs):
        if job_id==selected['id'] and status in ('completed','partial') and not injected:
            # Artifact INSERTs already occurred inside the real SQLite writer.
            assert db.execute('SELECT COUNT(*) FROM artifacts WHERE job_id=?',(job_id,)).fetchone()[0]>0
            injected.append(status)
            if fault=='memory':raise MemoryError('controlled publication allocation failure')
            raise OSError(errno.ENOSPC,'controlled publication disk-full failure')
        return real_outcome(db,job_id,attempt,status,*args,**kwargs)
    monkeypatch.setattr(job_authority,'record_worker_outcome',fail_commit)
    worker.execute_job(service,selected['id'],1,summary_model=offline_summary_model)
    assert injected and calls
    with service.db() as db:
        failed=dict(db.execute('SELECT * FROM jobs WHERE id=?',(selected['id'],)).fetchone())
        assert failed['status']=='failed'
        assert db.execute('SELECT COUNT(*) FROM artifacts WHERE job_id=?',(selected['id'],)).fetchone()[0]==0
    assert failed['engine_run_id']
    workspace=worker.execution_workspace(service,failed)
    from perfsage.vnext import tasks
    engine=tasks.task_status(workspace,failed['engine_run_id'])
    assert engine['status']=='completed' and Path(engine['artifacts']['report.html']).is_file()
    before=len(calls)
    with service.db(write=True) as db:
        assert request_resume(db,selected['id'],1,'failed','u')
        attempt=begin_attempt(db,selected['id'],1,authorized=worker.authorized,workers=1,parse_admission={})
    assert attempt==2
    worker.execute_job(service,selected['id'],attempt,summary_model=offline_summary_model)
    with service.db() as db:
        saved=dict(db.execute('SELECT * FROM jobs WHERE id=?',(selected['id'],)).fetchone())
        artifacts=[dict(row) for row in db.execute('SELECT name,path FROM artifacts WHERE job_id=?',(selected['id'],))]
    assert saved['status']=='completed' and saved['attempt']==2
    assert len(calls)==before,'explicit resume recomputed already completed native units'
    assert {'analysis.json','report.html'}<={row['name'] for row in artifacts}
    assert all(Path(row['path']).is_file() for row in artifacts)
    # The SQLite writer is immediately reusable after the failed and restored commits.
    with service.db(write=True) as db:db.execute("INSERT INTO settings(key,value) VALUES('post-recovery','ok')")
    evidence(tmp_path,actual_native_calls=before,publication_fault=fault,failed_status=failed['status'],
             failed_error_code=failed['error_code'],partial_artifacts=0,resumed_status=saved['status'],
             extra_native_calls=len(calls)-before,artifacts=[row['name'] for row in artifacts],writer_reusable=True)


# Keep this input-only witness below Windows MAX_PATH while retaining the
# original long-path failure receipt as a separate compatibility limitation.
from test_workbench_version_flow import internal_tool
def test_failed_source_sibling_recovery_short_workspace(tmp_path,internal_tool):
    from test_version_acquisition_retry import test_failed_trace_preparation_retains_valid_sibling_and_failure_manifest as witness
    witness(tmp_path.parent/'i',internal_tool)
    evidence(tmp_path,valid_sibling_retained=True,failed_source_retried=True,native_execution=False,short_owned_workspace=True)
