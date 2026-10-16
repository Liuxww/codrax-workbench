from perfsage.workbench import worker
from test_workbench_execution import service,prepared_request,create_job


def test_missing_window_reference_has_actionable_public_error(service,monkeypatch):
    request,_=prepared_request(service,'startup')
    job=create_job(service,'missing-window-reference',request)
    def fail(*args):raise ValueError('window_reference_ambiguous_or_unregistered')
    monkeypatch.setattr(worker,'submit_analysis',fail)
    worker.execute_job(service,job['id'],1)
    with service.db() as db:
        row=db.execute('SELECT status,error_code FROM jobs WHERE id=?',(job['id'],)).fetchone()
    assert row['status']=='failed'
    assert row['error_code']=='window_reference_ambiguous_or_unregistered'


def test_invalid_trace_task_completes_with_public_notice(service,monkeypatch):
    import json
    from perfsage.vnext import engine
    import test_workbench_execution as fixtures
    monkeypatch.setattr(fixtures,'synthetic_trace',lambda kind:b'# tracing_mark_write: no captured events\n')
    request,_=prepared_request(service,'trace')
    job=create_job(service,'invalid-trace',request)
    def forbidden(*args,**kwargs):raise AssertionError('production entered retired Python parser')
    monkeypatch.setattr(engine,'_snapshot_source',forbidden)
    worker.execute_job(service,job['id'],1)
    with service.db() as db:
        row=db.execute('SELECT status,error_code,projection FROM jobs WHERE id=?',(job['id'],)).fetchone()
        reports=db.execute("SELECT COUNT(*) FROM artifacts WHERE job_id=? AND name='report.html'",(job['id'],)).fetchone()[0]
    assert row['status']=='completed' and not row['error_code'] and reports==1
    notice=json.loads(row['projection'])['input_notice']
    assert notice['invalid_traces']==1 and '存在 1 份无效 Trace' in notice['message']
