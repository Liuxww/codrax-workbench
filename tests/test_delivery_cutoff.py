"""A report cutoff finalizes only committed native units, never cancelled data."""
import json
import time
import pytest
from perfsage.output_branding import report_path
from perfsage.vnext import delivery_control as delivery


def test_policy_reserves_finalization_without_redefining_cancellation(monkeypatch):
    monkeypatch.setenv('CODRAX_DELIVERY_POLICY',json.dumps(dict(deadline=time.time()+10,reserve_seconds=20)))
    with pytest.raises(delivery.DeliveryCutoffReached):delivery.check_cutoff(delivery.delivery_policy())
    monkeypatch.delenv('CODRAX_DELIVERY_POLICY')
    assert delivery.delivery_policy()=={}


def configuration():
    from perfsage.vnext.configuration import load_configuration
    config=load_configuration()
    config.update(application_name='com.demo.app',workers=1)
    config['jank_detection']['mode']='frame_duration'
    for key in ('trace_streamer','llm','codrax','io_conversion'):config[key]={'enabled':False}
    return config


def inputs(tmp_path):
    from test_native_unit_sources_production import TRACE
    paths=[]
    for i in range(3):
        path=tmp_path/('input-%d.ftrace'%i)
        path.write_text(TRACE,encoding='utf-8');paths.append(str(path))
    return paths


def test_cutoff_publishes_committed_native_result_and_excludes_unprocessed_sources(tmp_path,monkeypatch):
    from perfsage.vnext import native_execution
    from perfsage.vnext.engine import create_run,analyze_run
    run=create_run(inputs(tmp_path),tmp_path/'runs',analysis_config=configuration(),workers=1)
    execute=native_execution._execute_jobs
    def first_then_cutoff(run,jobs,*args,**kwargs):
        assert len(jobs)==3
        execute(run,jobs[:1],*args,**kwargs)
        raise delivery.DeliveryCutoffReached('controlled cutoff after first durable unit')
    monkeypatch.setattr(native_execution,'_execute_jobs',first_then_cutoff)
    result=analyze_run(run,workers=1)
    assert result['status']=='partial'
    assert result['case_batch_execution']['completed']==1
    assert len(result['sources'])==3
    skipped=[row for row in result['sources'] if row.get('error_code')=='delivery_deadline']
    assert len(skipped)==2 and all(row['status']=='failed' for row in skipped)
    assert report_path(run).is_file() and (run/'analysis.json').is_file()
    order=json.loads((run/'native-unit-order.json').read_text(encoding='utf-8'))
    assert len(order['receipts'])==1
    first=order['receipts'][0]['unit_identity'];computed=[]
    monkeypatch.setattr(native_execution,'_execute_jobs',execute)
    from perfsage.vnext import completed_frames
    save=completed_frames.save
    def observe(root,request,*args,**kwargs):
        computed.append(request['unit_identity'])
        return save(root,request,*args,**kwargs)
    monkeypatch.setattr(completed_frames,'save',observe)
    resumed=analyze_run(run,workers=1,resume=True)
    assert resumed['status']=='succeeded' and first not in computed and len(computed)==2


def test_expired_cutoff_produces_diagnostic_report_without_fabricated_results(tmp_path,monkeypatch):
    from perfsage.vnext.engine import create_run,analyze_run
    from perfsage.vnext import engine
    run=create_run(inputs(tmp_path),tmp_path/'runs',analysis_config=configuration(),workers=1)
    monkeypatch.setenv('CODRAX_DELIVERY_POLICY',json.dumps(dict(deadline=time.time()-1,reserve_seconds=0)))
    def no_hash(source):raise AssertionError('expired delivery must not hash the remaining raw Trace files')
    monkeypatch.setattr(engine,'_source_snapshot_error',no_hash)
    result=analyze_run(run,workers=1)
    assert result['status']=='failed' and not result['findings']
    assert len(result['sources'])==3
    assert result['delivery']['unprocessed_sources']==3
    assert report_path(run).is_file()


def test_fresh_trace_run_skips_whole_run_source_validation(tmp_path,monkeypatch,caplog):
    from perfsage.vnext import engine
    run=engine.create_run(inputs(tmp_path),tmp_path/'runs',analysis_config=configuration(),workers=1)

    def unexpected_probe(row):
        pytest.fail('fresh run probed a source before native preparation')

    monkeypatch.setattr(engine,'_source_snapshot_error',unexpected_probe)
    assert engine.analyze_run(run)['status']=='succeeded'
    assert 'stage=source_validation' not in caplog.text


def test_resume_source_validation_is_bounded_and_honors_cancellation_and_cutoff(tmp_path,monkeypatch):
    from threading import Barrier
    from perfsage.vnext import engine
    sources=[dict(source_id=str(i)) for i in range(3)]
    manifest=dict(run_id='resume',sources=sources)
    first_pair=Barrier(2,timeout=5)
    checked=[]

    def probe(row):
        if row in sources[:2]:first_pair.wait()
        checked.append(row['source_id'])
        return 'source unavailable' if row is sources[1] else None

    monkeypatch.setattr(engine,'_source_snapshot_error',probe)
    assert not engine._resume_sources_available(tmp_path,manifest,2,None)
    assert sorted(checked)==['0','1','2']

    checked.clear()
    monkeypatch.setenv('CODRAX_DELIVERY_POLICY',json.dumps(dict(deadline=time.time()-1,reserve_seconds=0)))
    assert not engine._resume_sources_available(tmp_path,manifest,2,None)
    with pytest.raises(engine.AnalysisCancelled):
        engine._resume_sources_available(tmp_path,manifest,2,lambda:True)
    assert checked==[]


def test_memory_soft_limit_does_not_create_a_delivery_cutoff(tmp_path,monkeypatch):
    import perfsage.parse_admission as admission
    monkeypatch.setattr(admission,'settings',lambda *a,**k:dict(memory_bytes=100,root_pid=42))
    monkeypatch.setattr(admission,'memory_sample',lambda pid:(91,1000))
    check=delivery.computation_check(lambda:None,tmp_path,1,{})
    try:check();check.finish()
    finally:check.close()
    assert not (tmp_path/'cancel.request.json').exists()


def test_user_cancellation_takes_priority_over_delivery_cutoff(tmp_path,monkeypatch):
    from perfsage import native_unit
    def cancelled():raise native_unit.NativeUnitCancelled('user cancelled')
    check=delivery.computation_check(cancelled,tmp_path,1,dict(cutoff=0))
    with pytest.raises(native_unit.NativeUnitCancelled,match='user cancelled'):check()


@pytest.mark.parametrize('reason', ['memory_pressure', 'delivery_deadline'])
def test_startup_cutoff_before_first_commit_publishes_original_failure(tmp_path,monkeypatch,reason):
    from perfsage.vnext import mode_execution
    def cutoff(*args,**kwargs):
        raise delivery.DeliveryCutoffReached('controlled cutoff before first startup commit',reason=reason)
    monkeypatch.setattr(mode_execution,'_execute_jobs',cutoff)
    run=tmp_path/'startup'
    result=mode_execution.run_startup_inputs(inputs(tmp_path)[:1],run,
        configuration=configuration(),workers=1)
    assert result['status']=='FAIL' and result['execution_status']=='failed'
    assert not result['startups'] and not result['findings']
    assert result['errors'] and all(row['error_code']==reason for row in result['errors'])
    assert report_path(run).is_file() and (run/'analysis.json').is_file()


def test_diagnostic_report_can_be_registered_without_promoting_failed_status(service):
    from test_workbench_artifacts import registered
    from perfsage.workbench.artifacts import publish_job
    from perfsage.workbench.report_index import NAME as INDEX_NAME
    store,result=registered(service)
    result['status']='failed'
    assert publish_job(store,'job',result,attempt=1,outcome_status='failed',outcome_progress={})
    with store.db() as db:
        assert db.execute("SELECT status FROM jobs WHERE id='job'").fetchone()[0]=='failed'
        artifacts=db.execute("SELECT name,access FROM artifacts WHERE job_id='job'").fetchall()
        assert {(row['name'],row['access']) for row in artifacts}=={
            ('report.html','report'),('analysis.json','report'),(INDEX_NAME,'internal')}
        assert len(artifacts)==3
        assert db.execute("SELECT COUNT(*) FROM report_indexes").fetchone()[0]==1


def test_many_windows_use_streamed_native_transport_with_a_small_copy_limit(tmp_path,monkeypatch):
    from perfsage import native_unit
    from perfsage.vnext.mode_execution import run_rows
    from test_native_unit_sources_production import TRACE
    trace=tmp_path/'windows.ftrace';trace.write_text(TRACE,encoding='utf-8')
    rows=[dict(row=i+1,trace=str(trace),application_name='com.demo.app',start_ms=1000,end_ms=1200,
        operation_name='controlled') for i in range(24)]
    monkeypatch.setattr(native_unit,'_MAX_RESULT_BYTES',32768)
    def whole_result(*a,**k):raise AssertionError('window result must not use whole-buffer transport')
    monkeypatch.setattr(native_unit,'execute',whole_result)
    monkeypatch.setattr(native_unit,'reduce',whole_result)
    batches=[]
    result=run_rows(rows,tmp_path/'mode',kind='fence-gap',configuration=configuration(),workers=1,
                    on_batch=lambda path,windows:batches.extend(windows))
    assert len(result['windows'])==len(rows) and len(batches)==len(rows)
    assert (tmp_path/'mode'/'result.json').stat().st_size>32768


def test_missing_window_trace_does_not_discard_other_window_results(tmp_path):
    from perfsage.vnext.mode_execution import run_rows
    from test_native_unit_sources_production import TRACE
    trace=tmp_path/'good.ftrace';trace.write_text(TRACE,encoding='utf-8')
    rows=[dict(row=i+1,trace=str(path),application_name='com.demo.app',start_ms=1000,end_ms=1200)
          for i,path in enumerate((trace,tmp_path/'missing.ftrace'))]
    result=run_rows(rows,tmp_path/'mixed',kind='fence-gap',configuration=configuration(),workers=1,allow_partial=True)
    assert len(result['windows'])==2
    assert result['windows'][1]['status']=='failed'
    assert report_path(tmp_path/'mixed').is_file()


def test_owned_result_is_released_before_materializing_full_callback(tmp_path,monkeypatch):
    from contextlib import nullcontext
    from perfsage import native_unit
    from perfsage.vnext import codrax_runner,native_execution
    from test_native_result_stream import owned_request
    request,_=owned_request(tmp_path);owners=[];callbacks=[]
    execute=native_unit.execute_owned
    def observe(*args,**kwargs):
        owner=execute(*args,**kwargs);owners.append(owner);return owner
    monkeypatch.setattr(native_unit,'execute_owned',observe)
    monkeypatch.setattr(codrax_runner,'_execute',lambda *a,**k:dict(result=dict(status='unknown',conclusions=[])))
    config=request['manifest']['config']
    config['codrax'].update(executables=[dict(id='fake',path='unused')],timeout_seconds=1)
    job=dict(request=request,batch=dict(sources=request['manifest']['sources']))
    def callback(job,outcome):
        assert owners and all(not owner._handle.value for owner in owners)
        assert outcome['analysis']['findings']
        callbacks.append(outcome)
    native_execution._execute_jobs(tmp_path,[job],config,2,nullcontext,lambda:False,
        resume=False,checkpoint_stream=True,on_unit=callback)
    assert len(callbacks)==1


from test_workbench_app import service
