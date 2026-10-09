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
