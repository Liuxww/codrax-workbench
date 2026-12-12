"""Public radar threshold is optional, frozen, and detector-specific."""
from copy import deepcopy
import json

import pytest

from test_workbench_app import service


def test_threshold_validator_accepts_zero_but_rejects_non_integer_values():
    from perfsage.workbench.contracts import radar_frames_threshold,WorkbenchError
    assert radar_frames_threshold(0)==0
    assert radar_frames_threshold(6)==6
    assert radar_frames_threshold(9007199254740991)==9007199254740991
    for value in (True,False,-1,1.5,'2','',None,9007199254740992,float('inf'),float('nan')):
        with pytest.raises(WorkbenchError):radar_frames_threshold(value)


def setup_request(service):
    app,client,headers,project,_=service
    base='/api/workbench/v1/projects/'+project['id']
    upload=client.post(base+'/uploads',params={'name':'radar.ftrace'},content=(
        b'controlled-100 (100) [000] .... 1.000000: tracing_mark_write: B|100|Choreographer#doFrame 42\n'
        b'controlled-100 (100) [000] .... 1.020000: tracing_mark_write: E|100\n'),headers=headers).json()
    from perfsage.workbench.inputs import prepare_dataset
    prepare_dataset(app.state.store,upload['id'])
    profile=client.get(base+'/profiles').json()['items'][0]['id']
    value=dict(request_key='radar-zero',dataset_ids=[upload['id']],profile_id=profile,
               kind='trace',mode='jank_event_sync',frame_platform='aosp')
    return app,client,headers,base,value


def test_real_http_freezes_threshold_and_distinguishes_reuse_identity(service):
    from perfsage.workbench.worker import validate_request
    app,client,headers,base,value=setup_request(service)
    def post(**extra):return client.post(base+'/jobs',json=dict(value,**extra),headers=headers)
    first=post(radar_frames_gt=0);assert first.status_code==202,first.text
    job=first.json()['id']
    assert post(radar_frames_gt=0).json()['id']==job
    alias=post(request_key='same-zero',radar_frames_gt=0)
    assert alias.status_code==202 and alias.json()['id']==job and alias.json()['reused']
    changed=post(radar_frames_gt=2)
    assert changed.status_code==409
    other=post(request_key='custom-two',radar_frames_gt=2)
    assert other.status_code==202 and other.json()['id']!=job
    omitted=post(request_key='default-omit')
    assert omitted.status_code==202 and omitted.json()['id'] not in (job,other.json()['id'])
    unset=post(request_key='default-null',radar_frames_gt=None)
    assert unset.status_code==202 and unset.json()['id']==omitted.json()['id']
    with app.state.store.db() as db:
        frozen=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(job,)).fetchone()[0])
        empty=json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(omitted.json()['id'],)).fetchone()[0])
    assert frozen['radar_frames_gt']==0 and 'radar_frames_gt' not in empty
    assert validate_request(dict(kind='analysis',request=json.dumps(frozen)))['radar_frames_gt']==0
    old=deepcopy(frozen)
    with app.state.store.db(write=True) as db:
        db.execute('UPDATE profiles SET config=?,revision=revision+1 WHERE id=?',
                   (json.dumps({'workers':1,'jank_detection':{'mode':'jank_event_sync','jank_frames_gt':99}}),value['profile_id']))
    with app.state.store.db() as db:
        assert json.loads(db.execute('SELECT request FROM jobs WHERE id=?',(job,)).fetchone()[0])==old


def test_http_rejects_invalid_or_other_detector_threshold_without_queueing(service):
    app,client,headers,base,value=setup_request(service)
    for threshold in (True,-1,1.5,'2','',9007199254740992):
        response=client.post(base+'/jobs',json=dict(value,radar_frames_gt=threshold),headers=headers)
        assert response.status_code==422,(threshold,response.text)
    for fields in (
        {'kind':'startup'}, {'kind':'fence-gap'}, {'mode':'frame_duration'},
        {'mode':'frame_interval'}, {'mode':'present_fence'},
        {'windows':[dict(asset_id='irrelevant',application_name='controlled',start_ms=1,end_ms=2)]},
    ):
        response=client.post(base+'/jobs',json=dict(value,radar_frames_gt=2,**fields),headers=headers)
        assert response.status_code==422,(fields,response.text)
    with app.state.store.db() as db:
        assert db.execute("SELECT COUNT(*) FROM jobs WHERE kind='analysis'").fetchone()[0]==0


def test_excel_dataset_cannot_silently_apply_radar_override(service):
    app,client,headers,base,value=setup_request(service)
    with app.state.store.db(write=True) as db:
        db.execute("UPDATE assets SET kind='windows',name='windows.xlsx' WHERE dataset_id=?",(value['dataset_ids'][0],))
    response=client.post(base+'/jobs',json=dict(value,radar_frames_gt=2),headers=headers)
    assert response.status_code==422,response.text
    with app.state.store.db() as db:
        assert db.execute("SELECT COUNT(*) FROM jobs WHERE kind='analysis'").fetchone()[0]==0


@pytest.mark.parametrize('threshold',[None,0,2,6])
def test_worker_translates_only_explicit_override_without_mutating_profile(tmp_path,monkeypatch,threshold):
    from perfsage.workbench import worker
    from perfsage.workbench.storage import Store
    store=Store(tmp_path/'store').initialize()
    monkeypatch.setattr(worker,'execution_workspace',lambda *args:tmp_path)
    monkeypatch.setattr(worker,'frozen_inputs',lambda *args:[])
    monkeypatch.setattr(worker,'save_projection',lambda *args,**kwargs:None)
    monkeypatch.setattr(worker,'cancellation_requested',lambda *args:False)
    monkeypatch.setattr(worker.tasks,'submit_trace_task',lambda *args,**kwargs:kwargs['configuration'])
    profile={'jank_detection':{'mode':'frame_duration','jank_frames_gt':8},'workers':2}
    original=deepcopy(profile)
    request=dict(dataset_ids=[],configuration=profile,kind='trace',mode='jank_event_sync',frame_platform='auto')
    if threshold is not None:request['radar_frames_gt']=threshold
    config=worker.submit_analysis(store,{'id':'radar-job','project_id':'project','attempt':1,'engine_request_id':'radar','projection':'{}'},request)
    assert config['frame_platform']=='auto'
    assert profile==original
    if threshold is None:
        assert 'radar_frames_gt' not in config['jank_detection']
        assert config['jank_detection']['jank_frames_gt']==8
    else:
        assert config['jank_detection']['radar_frames_gt']==threshold
        assert config['jank_detection']['jank_frames_gt']==threshold


def test_worker_does_not_leak_profile_radar_override_to_another_detector(tmp_path,monkeypatch):
    from perfsage.workbench import worker
    from perfsage.workbench.storage import Store
    store=Store(tmp_path/'store').initialize()
    monkeypatch.setattr(worker,'execution_workspace',lambda *args:tmp_path)
    monkeypatch.setattr(worker,'frozen_inputs',lambda *args:[])
    monkeypatch.setattr(worker,'save_projection',lambda *args,**kwargs:None)
    monkeypatch.setattr(worker,'cancellation_requested',lambda *args:False)
    monkeypatch.setattr(worker.tasks,'submit_trace_task',lambda *args,**kwargs:kwargs['configuration'])
    profile={'jank_detection':{'mode':'jank_event_sync','jank_frames_gt':8,'radar_frames_gt':0},'workers':2}
    original=deepcopy(profile)
    config=worker.submit_analysis(store,{'id':'other-detector','project_id':'project','attempt':1,'engine_request_id':'other','projection':'{}'},
        dict(dataset_ids=[],configuration=profile,kind='trace',mode='frame_duration'))
    assert profile==original
    assert 'radar_frames_gt' not in config['jank_detection']
    assert config['jank_detection']['jank_frames_gt']==8
