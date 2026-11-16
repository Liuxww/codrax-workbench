"""Production orchestration checks; native calls here are explicit doubles."""
from contextlib import contextmanager, nullcontext
from threading import local

from perfsage import native_unit
from perfsage.vnext import native_execution as execution, io_writers, frame_card_records, completed_frames
from test_native_execution_n01 import _job, _outcome


def test_projection_uses_one_compute_slot_outside_disk_writer_and_write_uses_zero(tmp_path,monkeypatch,caplog):
    job=_job();job['request'].update(final_frame_results=True,frame_cards_only=True)
    sources=job['batch']['sources']
    sources[:]=[dict(sources[0],source_id='s'+str(i),path='trace'+str(i)+'.ftrace') for i in range(4)]
    state=local();phases=[]
    @contextmanager
    def writer(*args):
        assert not getattr(state,'disk',False)
        state.disk=True
        try:yield
        finally:state.disk=False
    def calculate(request,**kwargs):
        assert request['execution_slots']==4
        result=_outcome(request)
        result['_native_marker_learning']={}
        return result
    def project(outcome,manifest):
        assert not getattr(state,'disk',False),'projection must not occupy a disk writer turn'
        phases.append('project')
        return outcome
    def save(*args):
        assert state.disk
        phases.append('save')
        return {'schema':'test-reference'}
    monkeypatch.setattr(io_writers,'disk_writer',writer)
    monkeypatch.setattr(native_unit,'require_marker_learning_transport',lambda:None)
    monkeypatch.setattr(native_unit,'execute',calculate)
    monkeypatch.setattr(execution,'prepare_sources',lambda *a,**k:(
        [dict(source_id=row['source_id'],path='local',format='text_ftrace') for row in sources],[]))
    monkeypatch.setattr(execution,'release_sources',lambda *a,**k:None)
    monkeypatch.setattr(frame_card_records,'prepare',project)
    monkeypatch.setattr(completed_frames,'save',save)
    config=dict(budgets=dict(max_trace_bytes=1024))
    result=execution._execute_jobs(tmp_path,[job],config,4,nullcontext,lambda:False,
                                  resume=False,marker_profiles=lambda *a:None)
    assert result and phases==['project','save']
    lines=[r.getMessage() for r in caplog.records if 'stage=unit_phase status=completed' in r.getMessage()]
    assert any('phase=frame_card_projection ' in line and 'workers=1 ' in line for line in lines)
    assert any('phase=completed_frames_write ' in line and 'workers=0 ' in line for line in lines)
