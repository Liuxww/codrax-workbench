from perfsage.workbench import worker
import pytest
from perfsage.workbench.contracts import duration_threshold


def test_threshold_has_no_upper_limit():
    assert duration_threshold(2500)==2500
    assert duration_threshold(1000000)==1000000


@pytest.mark.parametrize('value',[0,33.2,float('inf'),float('nan'),True])
def test_threshold_still_validates(value):
    with pytest.raises(Exception):duration_threshold(value)


def test_modal_threshold_reaches_shared_detector_without_mutating_profile(monkeypatch,tmp_path):
    from perfsage.workbench.storage import Store
    store=Store(tmp_path/'store').initialize()
    monkeypatch.setattr(worker,'execution_workspace',lambda *args:tmp_path)
    monkeypatch.setattr(worker,'frozen_inputs',lambda *args:[])
    monkeypatch.setattr(worker,'save_projection',lambda *args,**kwargs:None)
    monkeypatch.setattr(worker,'cancellation_requested',lambda *args:False)
    monkeypatch.setattr(worker.tasks,'submit_trace_task',lambda *args,**kwargs:kwargs['configuration'])
    profile={'jank_detection':{'mode':'frame_duration','frame_duration_ms':33.3},'workers':2}
    config=worker.submit_analysis(store,{'id':'job-test','attempt':1,'engine_request_id':'test','projection':'{}'},dict(dataset_ids=[],configuration=profile,kind='trace',mode='frame_duration',duration_threshold_ms=50))
    assert config['jank_detection']['frame_duration_ms']==50
    assert profile['jank_detection']['frame_duration_ms']==33.3
