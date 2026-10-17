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
