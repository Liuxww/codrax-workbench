"""Real SDK ABI, with synthetic SYS captures and shared frame-window rules."""
from pathlib import Path
import copy
import pytest
from test_batch_api import batch, library, capture
from codrax_frame_matcher import match_versions


def span(events,start,end,name):
    events.extend([(start,'B|100|'+name),(end,'E')])


def run_case(batch,library,*,counter=None,callback=False,predecessor=True):
    inputs=copy.deepcopy(batch)
    row=dict(inputs['target_frames'][0],frame_id=41,start_ns=3000000000,end_ns=3080000000)
    inputs['target_frames']=[row]
    target=Path(row['trace_path'])
    baseline=inputs['baseline_root']/target.relative_to(inputs['target_root'])
    # Make the boundary lie outside the operation's existing one-second margin.
    tool=inputs['tool_dir']/'scope_catalog.py'
    tool.write_text(tool.read_text('utf-8').replace('start_us=900000,end_us=3000000',
                    'start_us=2800000,end_us=4000000'),encoding='utf-8')
    events=[]
    span(events,2000000000,2080000000,'Choreographer#doFrame 41')
    span(events,2001000000,2002000000,'BusinessPaint')
    capture(target,markers=events)
    events=[]
    if predecessor:span(events,0,5000000,'Choreographer#doFrame 900')
    if callback=='nested':span(events,90000000,120000000,'CallbackDispatch')
    if callback:span(events,100000000,100100000,'Choreographer#onVsync 901')
    span(events,2000000000,2005000000,'Choreographer#doFrame 901')
    span(events,2001000000,2002000000,'BusinessPaint')
    if counter is not None:
        span(events,2000100000,2000150000,f'jank_event_sync: jank_frames={counter}')
    capture(baseline,baseline=True,markers=events)
    diagnostics=[]
    result=match_versions(**inputs,workers=1,library_path=library,on_diagnostics=diagnostics.append)
    matched=result[(str(target.resolve()),'41')]
    assert matched['frame_id']=='901'
    assert diagnostics[0]['groups'][0]['frame_matching']['target_feature_policy']=='trace_counter_onvsync_previous_end/3'
    detail=diagnostics[0]['groups'][0]['rows'][0]
    return matched,detail


@pytest.mark.parametrize('counter',[3,8])
def test_counter_overrides_callback_and_predecessor(batch,library,counter):
    matched,detail=run_case(batch,library,counter=counter,callback=True)
    assert matched['start_ns']==3005000000-counter*16000000
    assert matched['end_ns']==3005000000
    assert matched['do_frame_start_ns']==3000000000
    assert detail['baseline_features']['matching_duration_ns']==counter*16000000
    assert detail['baseline_features']['duration_source']=='jank_frames'
    assert detail['baseline_features']['is_jank']==(counter>6)


@pytest.mark.parametrize('callback',[True,'nested'])
def test_callback_boundary_outside_operation_margin_is_preserved(batch,library,callback):
    matched,detail=run_case(batch,library,callback=callback)
    assert matched['start_ns']==1100000000
    assert matched['end_ns']==3005000000
    assert detail['baseline_features']['actual_duration_ns']==5000000
    assert detail['baseline_features']['frame_duration_ns']==1905000000
    assert detail['baseline_features']['matching_duration_ns']==1905000000
    assert detail['baseline_features']['duration_source']=='on_vsync'


@pytest.mark.parametrize('counter',[None,'invalid'])
def test_previous_end_outside_operation_margin_is_final_fallback(batch,library,counter):
    matched,detail=run_case(batch,library,counter=counter)
    assert matched['start_ns']==1005000000
    assert matched['end_ns']==3005000000
    assert detail['baseline_features']['matching_duration_ns']==2000000000
    assert detail['baseline_features']['duration_source']=='previous_do_frame_end'


def test_first_frame_has_unknown_window_without_using_doframe_cost(batch,library):
    matched,detail=run_case(batch,library,predecessor=False)
    assert matched['start_ns'] is None
    assert matched['window_status']=='unavailable'
    assert matched['do_frame_start_ns']==3000000000
    assert detail['baseline_features']['matching_duration_ns'] is None
    assert detail['baseline_features']['duration_source']=='unavailable'
    assert detail['target_features']['matching_duration_ns'] is None
