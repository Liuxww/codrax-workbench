from perfsage.vnext.engine import _configuration
from perfsage.vnext.window_report import _window_finding, build_fence_window_payload
from perfsage.vnext.experience_impact import classify_experience
from perfsage.reporting import ReportRenderer
import json
import pytest
from test_sys_trace import write_sys
from test_vnext_window_inputs import _workbook


















def test_operation_first_frame_context_is_not_a_conclusion():
    first=dict(thread_id=1,start_ns=20_000_000,end_ns=25_000_000)
    raw=dict(functions={'1':[dict(name='ACTION_UP',start_ns=10_000_000,end_ns=11_000_000),
        dict(name='Choreographer#doFrame 1',start_ns=20_000_000,end_ns=25_000_000)]})
    note=classify_experience(raw,20_000_000,30_000_000,frames=[first],operation_name='点击播放')
    assert note['code']!='first_frame_after_operation'
    assert note['code']=='first_frame_after_event'
    assert note['conclusion']=='ACTION_UP点击事件后的第一帧'
    assert '点击播放' not in note['conclusion']
    raw['functions']['1'].insert(1,dict(name='Choreographer#doFrame 0',
        start_ns=15_000_000,end_ns=18_000_000))
    note=classify_experience(raw,20_000_000,30_000_000,frames=[first],operation_name='点击播放')
    assert note['code']!='first_frame_after_event'


@pytest.mark.parametrize('event',['ActivityStart','ActivityResume','ActivityPause','ActivityStop'])
def test_lifecycle_first_frame_uses_trace_event_without_operation(event):
    first=dict(thread_id=1,start_ns=20_000_000,end_ns=25_000_000)
    raw=dict(functions={'1':[dict(name=event,start_ns=10_000_000,end_ns=11_000_000)]})
    note=classify_experience(raw,20_000_000,30_000_000,frames=[first],operation_name='136')
    assert note['code']=='first_frame_after_event'
    assert note['conclusion']==event+'生命周期后的第一帧'
    assert '136' not in note['conclusion']














def _trace(tmp_path):
    path = tmp_path / 'two_frames.ftrace'
    path.write_text('\n'.join([
        'app-main-123 ( 123) [000] .... 100.010000: print: B|123|Choreographer#doFrame 1',
        'app-main-123 ( 123) [000] .... 100.030000: print: E|123',
        'app-main-123 ( 123) [000] .... 100.040000: print: B|123|Choreographer#doFrame 2',
        'app-main-123 ( 123) [000] .... 100.060000: print: E|123',
        'app-main-123 ( 123) [000] .... 100.100000: print: B|123|trace-tail',
        'app-main-123 ( 123) [000] .... 100.101000: print: E|123',
    ]) + '\n', encoding='utf-8')
    return path


def _row(path, start, end):
    return dict(row=2, local_trace=str(path), application_name='阅读器',
                start_ms=start, end_ms=end)
























def _short_frames_trace(tmp_path, *, swap):
    lines=[
        'app-main-123 ( 123) [000] .... 100.010000: print: B|123|Choreographer#doFrame 1',
        'app-main-123 ( 123) [000] .... 100.015000: print: E|123',
        'app-main-123 ( 123) [000] .... 100.030000: print: B|123|Choreographer#doFrame 2',
        'app-main-123 ( 123) [000] .... 100.035000: print: E|123',
        'RenderThread-124 ( 123) [001] .... 100.012000: print: B|123|DrawFrames 1',
        'RenderThread-124 ( 123) [001] .... 100.014000: print: E|123',
    ]
    if swap:
        lines.extend([
            'RenderThread-124 ( 123) [001] .... 100.033000: print: B|123|DrawFrames 2',
            'RenderThread-124 ( 123) [001] .... 100.036000: print: B|123|eglSwapBuffersWithDamageKHR',
            'RenderThread-124 ( 123) [001] .... 100.037000: print: E|123',
            'RenderThread-124 ( 123) [001] .... 100.038000: print: E|123',
        ])
    else:
        lines.extend([
            'RenderThread-124 ( 123) [001] .... 100.079000: print: B|123|DrawFrames 2',
            'RenderThread-124 ( 123) [001] .... 100.080000: print: B|123|eglSwapBuffersWithDamageKHR',
            'RenderThread-124 ( 123) [001] .... 100.081000: print: E|123',
            'RenderThread-124 ( 123) [001] .... 100.082000: print: E|123',
        ])
    lines.extend([
        'app-main-123 ( 123) [000] .... 100.100000: print: B|123|trace-tail',
        'app-main-123 ( 123) [000] .... 100.101000: print: E|123',
    ])
    path=tmp_path/'short_frames.ftrace'
    path.write_text('\n'.join(lines)+'\n',encoding='utf-8')
    return path






















def test_excel_window_keeps_frame_identity_for_mechanism_slots():
    row=dict(window=dict(row=2,local_trace='sample.ftrace',application_name='app',
                         start_ms=1,end_ms=30),status='analyzed',frame_count=1,
             frame_decision=dict(representative=dict(thread_id=4,start_ns=1_000_000,
                 end_ns=30_000_000,name='Choreographer#doFrame 17',
                 platform='android',do_frame_vsync_id=17)),
             details=[dict(evidence_status='supported',hypothesis=dict(status='supported',
                 mechanism='function_load',function='work'),result=dict(functions=[]))])
    finding,_=_window_finding(row)
    assert finding['scope']['platform']=='android'
    assert finding['scope']['do_frame_vsync_id']==17


@pytest.mark.parametrize('window_frame_ids',[None,['99','100']])
@pytest.mark.parametrize('kind,representative,candidates,expected',[
    ('long_frame',dict(frame_identity='18'),
     [dict(frame_identity='17'),dict(frame_identity='18')],['18']),
    ('long_frame',dict(do_frame_vsync_id=18),
     [dict(frame_identity='17'),dict(frame_identity='18')],[18]),
    ('long_frame',{},[dict(frame_identity='17')],[]),
    ('short_frames',None,[dict(frame_identity='18'),dict(frame_identity='17'),
                          dict(frame_identity='18'),{}],['18','17']),
    ('short_frames',None,[dict(frame_identity=None,do_frame_vsync_id=0),
                          dict(do_frame_vsync_id=18)],[0,18]),
    ('short_frames',None,[],[]),
])
def test_window_frame_display_uses_only_native_selected_frames(kind,representative,candidates,expected,window_frame_ids):
    from copy import deepcopy
    if representative is not None:
        representative=dict(thread_id=4,start_ns=1_000_000,end_ns=30_000_000,
            name='Choreographer#doFrame',platform='android',**representative)
    row=dict(window=dict(row=2,local_trace='sample.ftrace',application_name='app',
        start_ms=1,end_ms=30),status='analyzed',frame_count=len(candidates),
        frame_ids=window_frame_ids,frame_decision=dict(kind=kind,representative=representative,
            frame_platform='android',candidate_frames=candidates),details=[])
    before=deepcopy(row)
    finding,_=_window_finding(row)
    assert finding['window_evidence']['frame_ids']==expected
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[row]))
    target=payload['frame']['items'][0]['target']
    assert target['vsync_id']==('、'.join(map(str,expected)) if expected else None)
    assert target['frame_display_name']==('、'.join('doFrame '+str(value) for value in expected)
                                          if expected else '未找到应用帧')
    assert row==before


def test_excel_scope_and_original_url_flow_to_report():
    url='https://example.invalid/trace.sys?token=sample'
    row=dict(window=dict(row=2,local_trace='sample.sys',trace_url=url,
        application_name='应用',test_case_name='启动用例',operation_name='点击图标',
        start_ms=1,end_ms=30),status='analyzed',frame_count=2,frame_ids=['17','18'],
        frame_decision=dict(representative=None),details=[],
        experience_impact=dict(code='first_frame_after_operation',conclusion='点击图标后的第一帧'))
    finding,_=_window_finding(row)
    assert finding['scope']['test_case']=='启动用例'
    assert finding['scope']['operation']=='点击图标'
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[row]))
    assert payload['report_layout']['pages']==[
        'overview','root-cause','application','test-case','operation','frame']
    assert payload['frame']['items'][0]['target']['trace_url']==url
    assert payload['frame']['items'][0]['interval_label']=='1～30 ms'
    assert payload['frame']['items'][0]['target']['vsync_id']=='17、18'
    target=payload['frame']['items'][0]['target']
    assert 'experience_note' not in target
    assert not any(result['root_cause']=='点击图标后的第一帧'
                   for result in target['analysis_results'])
    html=ReportRenderer().render(payload)
    assert url in html
    assert json.dumps('点击图标后的第一帧',ensure_ascii=True)[1:-1] not in html
    row['experience_impact']=dict(code='first_frame_after_event',status='contextual',
        conclusion='ActivityResume生命周期后的第一帧',evidence='同线程 ActivityResume')
    payload=build_fence_window_payload(dict(kind='fence-gap',trace_count=1,windows=[row]))
    assert any(item['root_cause']=='ActivityResume生命周期后的第一帧'
               for item in payload['frame']['items'][0]['target']['analysis_results'])


@pytest.mark.parametrize('with_fallback',[False,True])
def test_short_frame_report_rejects_old_gap_and_single_frame_causes(with_fallback):
    result={'functions':[dict(name='H:ffrt::wait',start_ns=5_000_000,
        end_ns=19_000_000,complete=True,marker_complete=True,
        states_ns={'sleep':11_000_000})]}
    row=dict(window=dict(row=3,local_trace='sample.sys',application_name='app',
                         start_ms=5,end_ms=20),status='analyzed',frame_count=3,
             frame_decision=dict(kind='short_frames',representative=None),details=[],
             submission_gap_analysis=dict(gap=dict(start_ns=5_000_000,end_ns=20_000_000),
                 details=[dict(thread_id=7,thread_name='app',platform='openharmony',
                    impact_ms=11,conclusion='FFRT 等待',result=result,
                    hypothesis=dict(status='supported',mechanism='scheduler_wait'))]))
    if with_fallback:
        row['fallback']=dict(source='llm',evidence_status='supported',conclusion='函数高负载')
    finding,status=_window_finding(row)
    assert finding['thread_id']==0
    assert finding['result']=={}  # no selected long frame: no per-frame scheduler card
    assert finding['hypotheses'][0]['summary']=='原因未明确'
    assert status=='insufficient'
    assert finding['scope']['platform'] is None
    assert finding['start_ns']==5_000_000




def test_long_frame_schedule_comes_from_selected_frame_not_render_cause():
    selected=dict(thread_id=123,start_ns=10_000_000,end_ns=80_000_000,
        name='Choreographer#doFrame 17',platform='android')
    main_fact=dict(states_ns={'running':30_000_000})
    render_fact=dict(states_ns={'sleep':60_000_000})
    row=dict(window=dict(row=2,local_trace='sample.ftrace',application_name='app',
        start_ms=10,end_ms=80),status='analyzed',frame_count=1,
        frame_decision=dict(kind='long_frame',basis='frame_duration',representative=selected,
            interval=dict(start_ns=10_000_000,end_ns=80_000_000)),
        details=[dict(frame=dict(thread_id=124,start_ns=10_000_000,role='render_thread'),
            evidence_status='supported',hypothesis=dict(status='supported',
                mechanism='function_load',function='RenderWork'),result=render_fact),
            dict(frame=selected,evidence_status='insufficient',hypothesis={},result=main_fact)])
    finding,_=_window_finding(row)
    assert finding['hypotheses'][0]['function']=='RenderWork'
    assert finding['thread_id']==123
    assert finding['result'] is main_fact
































