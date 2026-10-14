from copy import deepcopy
import pytest
from perfsage.vnext import window_analysis as windows
from perfsage.vnext.window_pipeline import WindowRequest
from test_window_pipeline import trace_for, window_cases, row


@pytest.mark.parametrize('platform,marker',[
    ('aosp','Choreographer#doFrame 999'),
    ('harmony','H:OnVsyncEvent now:999')])
def test_dense_window_retains_long_frame_within_candidate_budget(platform,marker):
    raw=dict(thread_names={'1':'com.example.app'},functions={'1':[
        dict(name='Choreographer#doFrame %d'%i if platform=='aosp' else
                  'H:OnVsyncEvent now:%d'%i,start_ns=i*1_000_000,
             end_ns=i*1_000_000+100_000) for i in range(300)]})
    raw['functions']['1'].append(dict(name=marker,start_ns=300_000_000,end_ns=380_000_000))
    frames,truncated=windows._relevant_frames(raw,0,400_000_000,lookback_ns=50_000_000,
                                            frame_platform=platform)
    assert truncated and len(frames)==256
    decision=windows._window_frame_decision(frames,0,400_000_000,60)
    assert decision['kind']=='long_frame'
    assert decision['representative']['name']==marker


def test_window_inside_long_frame_queries_full_frame_and_shared_analyzer():
    raw=deepcopy(window_cases()['long'][0])
    raw['thread_names']['10']='com.example.app'
    raw['functions']['10']=[dict(id=1,parent_id=None,name='Choreographer#doFrame 1',
        start_ns=0,end_ns=100_000_000,marker_complete=True)]
    trace=trace_for(raw)
    selection=windows._select_window_scope(
        WindowRequest(row(80,90),'fence-gap','python','aosp',80_000_000,90_000_000,60,{}),trace)
    assert selection.frame_decision['kind']=='long_frame'
    assert selection.queries[0]['start_time_us']==0
    assert selection.queries[0]['end_time_us']==100_000
    called=[]
    def analyzer(observation,fact,**options):
        called.append((observation['start_ns'],observation['end_ns']))
        return windows.analyze_observation(observation,fact,**options)
    result=windows._analyze_one_trace('unused.trace',[row(80,90)],'fence-gap',{},'python',
        frame_platform='aosp',trace_loader=lambda *args:trace,frame_analyzer=analyzer)
    assert called[0]==(0,100_000_000)
    assert result[0]['details'] and result[0]['frame_decision']['kind']=='long_frame'
