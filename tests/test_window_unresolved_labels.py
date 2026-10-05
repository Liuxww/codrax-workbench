from copy import deepcopy
from perfsage.analysis.results import _hypothesis_title
from perfsage.vnext.window_projection import project_frame_detail
from perfsage.vnext.window_report import build_fence_window_payload
from perfsage.vnext.window_fallback import apply_fallbacks
from perfsage.vnext.configuration import load_configuration
from test_window_pipeline import output_cases


def test_no_application_frame_label_survives_final_report_and_fallback(tmp_path):
    result=output_cases(tmp_path)['no_frames'][0]
    result['window']['application_name']='app'
    assert result['conclusion']=='未找到应用帧'
    apply_fallbacks([result],load_configuration(),tmp_path)
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[result]))
    assert payload['frame']['items'][0]['target']['root_cause']=='未找到应用帧'
    assert result['findings']==[]


def test_observed_blocker_missing_root_keeps_relation_without_confirmation(tmp_path):
    hypothesis=dict(mechanism='synchronous_wait',status='insufficient',
        sleep_detail=dict(blocked_function='postAndWait',blocker_thread_name='RenderThread',
                          contribution_ns=20000000,root_cause=None),reason='missing blocker function evidence')
    title='postAndWait被RenderThread阻塞，阻塞线程根因待确认'
    assert _hypothesis_title(hypothesis)==title
    result=deepcopy(output_cases(tmp_path)['long'][0])
    result['window']['application_name']='app'
    detail=result['details'][0]
    projected=project_frame_detail(detail['frame'],detail['result'],hypothesis,{},lambda *args:None)
    assert projected['conclusion']==title and projected['evidence_status']=='insufficient'
    result.update(details=[projected],findings=[],interval_work=[],conclusion=title)
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[result]))
    assert payload['frame']['items'][0]['target']['root_cause']==title


def test_missing_caller_d_label_does_not_invent_lock_competition(tmp_path):
    hypothesis=dict(mechanism='lock_contention',status='candidate',
        reason='D状态增加，但没有可关联到D区间的caller证据')
    assert _hypothesis_title(hypothesis)=='D状态增加'
    projected=project_frame_detail({},dict(states_ns={'d':20000000}),hypothesis,{},lambda *args:None)
    assert projected['conclusion']=='D状态增加' and projected['evidence_status']=='candidate'
    assert _hypothesis_title(dict(hypothesis,status='supported',wait_detail=dict(caller='mutex_lock+0x12')))=='mutex_lock锁竞争'
    result=deepcopy(output_cases(tmp_path)['long'][0])
    result['window']['application_name']='app'
    detail=result['details'][0]
    projected=project_frame_detail(detail['frame'],detail['result'],hypothesis,{},lambda *args:None)
    result.update(details=[projected],findings=[],interval_work=[],conclusion='D状态增加')
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[result]))
    assert payload['frame']['items'][0]['target']['root_cause']=='D状态增加'
