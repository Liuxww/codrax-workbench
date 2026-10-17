from perfsage.vnext import llm_runner
import json


def _row(number):
    return dict(window=dict(row=number,start_ms=100,end_ms=120,
        local_trace='capture.ftrace',application_name='播放器'),
        status='analyzed',findings=[],frame_decision=dict(kind='long_frame',representative=dict(
            name='Choreographer#doFrame 7',thread_id=12,start_ns=100_000_000,
            end_ns=120_000_000)),details=[])




def test_unresolved_fence_window_is_not_presented_as_proven_cause():
    from perfsage.vnext.window_report import _window_finding
    row=_row(2);row['conclusion']='送显间隔仍待定位'
    finding,status=_window_finding(row)
    assert status=='insufficient'
    assert finding['hypotheses'][0]['summary']=='长帧原因待确认'






