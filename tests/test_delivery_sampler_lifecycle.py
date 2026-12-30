"""Removing delivery USS sampling preserves completion and checkpoint recovery."""
import json
import time

import pytest


@pytest.mark.parametrize('periodic_uss',[10,90,114])
def test_run_completes_without_delivery_memory_cutoff(tmp_path,monkeypatch,periodic_uss):
    from perfsage.vnext import delivery_control as delivery,native_execution
    from perfsage.vnext.engine import create_run,analyze_run
    import perfsage.parse_admission as admission
    from test_delivery_cutoff import configuration,inputs
    run=create_run(inputs(tmp_path),tmp_path/'runs',analysis_config=configuration(),workers=1)
    monkeypatch.setenv('CODRAX_DELIVERY_POLICY',json.dumps(dict(deadline=time.time()+3600,reserve_seconds=30)))
    checks=[];samples=[]
    monkeypatch.setattr(admission,'settings',lambda *args,**kwargs:dict(memory_bytes=100,root_pid=42))
    def sample(pid):
        samples.append(pid)
        return periodic_uss,1000
    monkeypatch.setattr(admission,'memory_sample',sample)
    factory=delivery.computation_check
    def create(*args,**kwargs):
        checker=factory(*args,**kwargs);checks.append(checker);return checker
    monkeypatch.setattr(delivery,'computation_check',create)
    execute=native_execution._execute_jobs
    def completed(*args,**kwargs):
        references=execute(*args,**kwargs)
        checks[0]()
        return references
    monkeypatch.setattr(native_execution,'_execute_jobs',completed)
    compose=native_execution.compose_frame_report;entered=[]
    def verified(*args,**kwargs):
        checker=checks[0]
        assert checker.closed
        entered.append(True)
        return compose(*args,**kwargs)
    monkeypatch.setattr(native_execution,'compose_frame_report',verified)
    result=analyze_run(run,workers=1)
    assert entered and samples==[]
    assert result['case_batch_execution']['completed']==3
    assert result['delivery']['stop_reason'] is None
    assert not (run/'cancel.request.json').exists()


def test_observer_is_fresh_on_resume_and_keeps_committed_units(tmp_path,monkeypatch):
    import os
    from perfsage.vnext import delivery_control as delivery,native_execution
    from perfsage.vnext.engine import create_run,analyze_run
    import perfsage.parse_admission as admission
    from test_delivery_cutoff import configuration,inputs
    run=create_run(inputs(tmp_path),tmp_path/'runs',analysis_config=configuration(),workers=1)
    monkeypatch.setattr(admission,'settings',lambda *args,**kwargs:dict(memory_bytes=2**40,root_pid=os.getpid()))
    monkeypatch.setattr(admission,'memory_sample',lambda pid:(0,2**40))
    checks=[];factory=delivery.computation_check
    def create(*args,**kwargs):
        checker=factory(*args,**kwargs);checks.append(checker);return checker
    monkeypatch.setattr(delivery,'computation_check',create)
    execute=native_execution._execute_jobs
    def first_then_cutoff(root,jobs,*args,**kwargs):
        execute(root,jobs[:1],*args,**kwargs)
        raise delivery.DeliveryCutoffReached('controlled stop after a durable unit')
    monkeypatch.setattr(native_execution,'_execute_jobs',first_then_cutoff)
    partial=analyze_run(run,workers=1)
    assert partial['status']=='partial' and checks[0].closed
    first=json.loads((run/'native-unit-order.json').read_text())['receipts'][0]['unit_identity']
    monkeypatch.setattr(native_execution,'_execute_jobs',execute)
    computed=[];from perfsage.vnext import completed_frames
    save=completed_frames.save
    def observe(root,request,*args,**kwargs):
        computed.append(request['unit_identity']);return save(root,request,*args,**kwargs)
    monkeypatch.setattr(completed_frames,'save',observe)
    result=analyze_run(run,workers=1,resume=True)
    assert result['status']=='succeeded' and first not in computed and len(computed)==2
    assert len(checks)==2 and checks[0] is not checks[1]
    assert all(checker.closed for checker in checks)
