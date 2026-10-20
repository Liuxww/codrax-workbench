from perfsage.vnext import tasks,window_tasks


def test_completed_engine_ignores_late_cancellation(tmp_path):
    trace=tmp_path/'trace.ftrace';trace.write_text('# synthetic',encoding='utf8')
    workspace=tmp_path/'engine'
    result=tasks.submit_trace_task(workspace,'completed',[str(trace)],configuration={})
    with window_tasks._catalog(workspace).db() as db:
        db.execute("UPDATE window_task SET status='completed' WHERE run_id=?",(result['run_id'],))
    cancelled=tasks.cancel_task(workspace,result['run_id'])
    assert cancelled['status']=='completed' and cancelled['cancel_requested'] is False
