"""Actual DLL phase logs, including counts; no Python/native callback substitute."""
import copy
from contextlib import nullcontext
import pytest
from perfsage import native_unit
from test_native_unit_error_context import request


def test_real_native_execute_reports_phase_start_and_actual_scope_counts(tmp_path,capfd):
    data=request(tmp_path);before=copy.deepcopy(data)
    result=native_unit.execute(data)
    assert data==before and result['analysis']['findings']
    output=capfd.readouterr().err
    assert 'phase=load_sources status=started' in output
    assert 'phase=operation_detail_demand status=started' in output
    assert 'phase=measure_scopes status=started' in output
    assert 'phase_scope=unit phase_index=7 phase_total=12' in output
    assert 'step=trace_loading finished=1 total=1 count_unit=traces' in output
    assert 'step=scope_measurement finished=' in output
    assert 'step=scope_investigation finished=' in output
    assert 'step=frame_operation_binding' in output
    assert 'progress_known=false' in output
    assert 'heartbeat' not in output


def test_native_failure_keeps_stage_error_and_emits_failed_phase(tmp_path,capfd):
    data=request(tmp_path);data['manifest']['config']['jank_detection']=7
    with pytest.raises(native_unit.NativeUnitRejected,match='native unit stage=plan_scopes'):
        native_unit.execute(data)
    output=capfd.readouterr().err
    assert 'phase=plan_scopes status=started' in output
    assert 'phase=plan_scopes status=failed' in output


def test_real_job_batch_and_checkpoint_replay_log_unit_and_trace_totals(tmp_path,caplog,monkeypatch):
    from perfsage.vnext import native_execution as execution
    jobs=[]
    for index in range(3):
        directory=tmp_path/str(index);directory.mkdir()
        data=request(directory)
        data['unit_identity']='unit-'+str(index)
        data['manifest']['sources'][0]['source_id']='source-'+str(index)
        jobs.append(dict(request=data,batch=dict(sources=data['manifest']['sources'])))
    run=tmp_path/'run';run.mkdir()
    config=jobs[0]['request']['manifest']['config']
    refs=execution._execute_jobs(run,jobs,config,2,nullcontext,lambda:False,resume=False,checkpoint_stream=True)
    assert len(refs)==3
    assert 'completed_units=3 total_units=3 completed_traces=3 total_traces=3 active_units=0 failed_units=0' in caplog.text
    caplog.clear()
    def forbidden(*args,**kwargs):raise AssertionError('replay must not recompute')
    monkeypatch.setattr(execution,'_save_native_checkpoint',forbidden)
    replay=execution._execute_jobs(run,jobs,config,2,nullcontext,lambda:False,resume=True,checkpoint_stream=True)
    assert replay==refs
    assert 'completed_units=3 total_units=3 completed_traces=3 total_traces=3 active_units=0 failed_units=0' in caplog.text
