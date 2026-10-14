from perfsage.vnext import window_analysis as windows
from perfsage.vnext.engine import _configuration
from perfsage.vnext.window_report import build_fence_window_payload


def test_preceding_work_outside_lookback_is_queried_and_appended(tmp_path):
    path=tmp_path/'gap.ftrace'
    path.write_text('\n'.join([
        'com.example.app-10 ( 10) [000] .... 100.010000: print: B|10|Choreographer#doFrame 641501',
        'com.example.app-10 ( 10) [000] .... 100.014000: print: E|10',
        'com.example.app-10 ( 10) [000] .... 100.030000: print: B|10|OtherApplicationWork',
        'com.example.app-10 ( 10) [000] .... 100.130000: print: E|10',
        'com.example.app-10 ( 10) [000] .... 100.160000: print: B|10|Choreographer#doFrame 641508',
        'com.example.app-10 ( 10) [000] .... 100.210000: print: E|10',
    ])+'\n',encoding='utf-8')
    config=_configuration(None);config['_workspace']=str(tmp_path)
    calls=[]
    def analyzer(observation,fact,**kwargs):
        calls.append((observation['start_ns'],observation['end_ns'],fact))
        return ([dict(status='supported',mechanism='function_load',function='OriginalPaint' if
            observation['start_ns']==100160000000 else 'OtherApplicationWork')],[],None)
    result=windows._analyze_one_trace(path,[dict(row=2,local_trace=str(path),application_name='com.example.app',
        start_ms=100180,end_ms=100200)],'fence-gap',config,'python',frame_analyzer=analyzer)
    row=result[0];pre=row['pre_frame_analysis']
    assert row['details'][0]['conclusion']=='OriginalPaint高负载'
    assert (pre['start_ns'],pre['end_ns'])==(100014000000,100160000000)
    assert any(item['name']=='OtherApplicationWork' for item in calls[-1][2]['functions'])
    assert pre['previous_frame'].endswith('641501')
    payload=build_fence_window_payload(dict(windows=result,trace_count=1))
    target=payload['frame']['items'][0]['target']
    assert target['analysis_results'][0]['root_cause']=='OriginalPaint高负载'
    assert any(item['root_cause']=='帧前工作：OtherApplicationWork高负载' for item in target['analysis_results'][1:])
    assert any(event['name']=='OtherApplicationWork' for track in row['interval_trace_evidence']['target']['tracks']
               for event in track['events'])


def test_no_predecessor_or_already_covered_gap_does_not_invent_query():
    from perfsage.vnext.window_pre_frame import investigate_pre_frame
    def forbidden(*args,**kwargs):raise AssertionError('already covered gap')
    assert investigate_pre_frame({},dict(end_ns=10),dict(start_ns=20),10,
        facts_query=forbidden,frame_analyzer=forbidden,chart_projector=forbidden,policy={},backend='python') is None
