from copy import deepcopy
import pytest

from perfsage.vnext.window_gap_scope import extend_busy_gap
from perfsage.vnext import window_analysis as windows
from perfsage.vnext.window_report import _window_finding
from test_window_pipeline import trace_for,row,window_cases


def decision():
    previous=dict(thread_id=10,platform='android',name='doFrame 1',start_ns=0,end_ns=2_000_000)
    current=dict(thread_id=10,platform='android',name='doFrame 2',do_frame_vsync_id=2,
                 start_ns=100_000_000,end_ns=103_000_000,relation='overlap')
    return dict(kind='short_frames',basis='frame_interval',representative=None,threshold_ns=33_333_334,
                refresh_period_ns=16_666_667,interval=dict(previous=previous,current=current,
                    start_ns=0,end_ns=100_000_000,interval_ns=100_000_000,observation_overlap_ns=90_000_000))


@pytest.mark.parametrize('states,functions,promoted',[
    ({'running':80_000_000,'sleep':18_000_000},[],True),
    ({'runnable':60_000_000,'sleep':38_000_000},[],True),
    ({'sleep':98_000_000},[],False),
    ({'sleep':98_000_000},[dict(name='binder transaction',start_ns=5_000_000,end_ns=90_000_000)],True),
])
def test_gap_uses_full_interval_but_keeps_drawing_identity(states,functions,promoted):
    original=decision();queries=[]
    def query(raw,requests,backend):
        queries.extend(requests);return [dict(states_ns=states,functions=functions)]
    refined=extend_busy_gap({},[],original,query,'python')
    assert queries[0]['frame_start_ns']==2_000_000 and queries[0]['frame_end_ns']==100_000_000
    if not promoted:
        assert refined is original;return
    assert refined['kind']=='long_frame'
    assert refined['representative']['do_frame_vsync_id']==2
    assert refined['drawing_duration_ns']==3_000_000
    assert refined['analysis_interval']['start_ns']==2_000_000
    assert refined['analysis_interval']['end_ns']==103_000_000


def test_busy_gap_goes_through_shared_deep_frame_analysis_and_report_identity():
    raw=deepcopy(window_cases()['long'][0])
    raw['thread_names']['10']='com.example.app';raw['thread_process_ids']={'10':10,'20':10}
    raw['states']['10']=[(0,110_000_000,'running',1,2,0)]
    raw['functions']['10']=[dict(id=1,parent_id=None,name='doFrame 1',start_ns=0,end_ns=2_000_000),
        dict(id=2,parent_id=None,name='BusinessTask',start_ns=3_000_000,end_ns=99_000_000),
        dict(id=3,parent_id=None,name='doFrame 2',start_ns=100_000_000,end_ns=103_000_000)]
    raw['thread_names']['20']='RenderThread'
    raw['functions']['20']=[dict(id=20,parent_id=None,name='DrawFrames 1',start_ns=3_000_000,end_ns=90_000_000),
        dict(id=21,parent_id=None,name='DrawFrames 2',start_ns=101_000_000,end_ns=102_000_000)]
    trace=trace_for(raw);trace.bounds.trace_last=110_000_000
    calls=[];facts=[]
    def analyzer(observation,fact,**kwargs):
        calls.append(observation)
        facts.append(fact)
        return [dict(status='supported',mechanism='function_load',function='BusinessTask',
                     candidate_impact_ns=90_000_000)],[],None
    window=dict(row(0,105),application_name='com.example.app')
    result,=windows._analyze_one_trace('unused.trace',[window],'fence-gap',{},'python',
        frame_platform='aosp',trace_loader=lambda *a:trace,frame_analyzer=analyzer)
    assert calls[0]['start_ns']==2_000_000 and calls[0]['end_ns']==103_000_000
    assert calls[0]['scope']['do_frame_vsync_id']==2
    render_calls=[call for call in calls if call['thread_id']==20]
    assert not render_calls  # Exact-ID renderer is investigated with its main frame.
    joint=facts[0]['android_frame_scope']
    assert joint['frame_vsync_id']==2 and joint['render_thread_id']==20
    assert (joint['render_start_ns'],joint['render_end_ns'])==(101_000_000,102_000_000)
    assert {fn['thread_id'] for fn in facts[0]['functions']}=={10,20}
    assert any(fn['name']=='BusinessTask' for fn in result['details'][0]['result']['functions'])
    finding,status=_window_finding(result)
    assert finding['top_function']=='doFrame 2'
    assert finding['start_ns']==2_000_000 and finding['end_ns']==103_000_000
    assert finding['window_evidence']['drawing_duration_ms']==3
    assert result['frame_ids']==['2']


def test_window_ending_in_gap_uses_next_same_thread_frame_identity():
    raw=deepcopy(window_cases()['long'][0])
    raw['thread_names']['10']='com.example.app';raw['thread_process_ids']={'10':10,'20':10}
    raw['states']['10']=[(0,110_000_000,'running',1,2,0)]
    raw['functions']['10']=[dict(id=1,parent_id=None,name='doFrame 1',start_ns=40_000_000,end_ns=42_000_000),
        dict(id=2,parent_id=None,name='BusinessTask',start_ns=43_000_000,end_ns=99_000_000),
        dict(id=3,parent_id=None,name='doFrame 2',start_ns=100_000_000,end_ns=103_000_000)]
    trace=trace_for(raw);trace.bounds.trace_last=110_000_000
    def analyzer(*args,**kwargs):return [dict(status='supported',mechanism='function_load',function='BusinessTask')],[],None
    result,=windows._analyze_one_trace('unused.trace',[dict(row(50,90),application_name='com.example.app')],
        'fence-gap',{},'python',frame_platform='aosp',trace_loader=lambda *a:trace,frame_analyzer=analyzer)
    assert result['frame_ids']==['2']
    assert result['frame_decision']['analysis_interval']['start_ns']==42_000_000
    assert result['frame_decision']['analysis_interval']['end_ns']==103_000_000


def test_long_frame_after_pure_sleep_uses_drawing_interval_only():
    selected=decision();selected.update(kind='long_frame',representative=selected['interval']['current'])
    result=extend_busy_gap({},[],selected,lambda *a:[dict(states_ns={'sleep':98_000_000},functions=[])],'python')
    assert result['analysis_interval']['start_ns']==100_000_000
    assert not result.get('gap_scope')
