"""Saved conclusion witnesses and pipeline context survive window projection."""
from copy import deepcopy

from perfsage.vnext.legacy_report_adapter import _marked_frame_trace_window, _project_frame_trace
from perfsage.vnext.native_preview_projection import merge_preview_marks
from perfsage.vnext.window_preview import project_window_preview


def sample():
    view=dict(start_ns=100_000_000,end_ns=120_000_000,duration_ms=20,
        main_thread_key='10',tracks=[dict(thread_key='10',thread_name='app',thread_role='main',kind='slice',events=[
            dict(id='function:1',name='doFrame',start_ms=0,end_ms=20,depth=0,parent_event_id=None),
            dict(id='function:2',name='measure',start_ms=5,end_ms=10,depth=1,parent_event_id='function:1')])],
        relations=[],evidence_events=[])
    finding=dict(thread_id=10,start_ns=view['start_ns'],end_ns=view['end_ns'],result=dict(
        functions=[dict(name='measure',source_call_ids=[2],calls=1)],frame_trace_window=view))
    hypothesis=dict(status='supported',mechanism='function_load',function='measure')
    return view,finding,hypothesis


def test_native_aggregate_calls_bind_by_saved_id_not_name():
    view,finding,hypothesis=sample()
    view['tracks'][0]['events'].append(dict(id='function:99',name='measure',start_ms=11,end_ms=15,depth=1))
    view['tracks'].append(dict(thread_key='99',kind='slice',events=[
        dict(id='function:99:2',name='measure',start_ms=5,end_ms=10,depth=0)]))
    finding['result']['functions'].append(dict(name='measure',source_call_ids=[99],thread_id=99))
    before=deepcopy(finding)
    marked=_marked_frame_trace_window(finding,hypothesis)
    assert [m['id'] for m in marked['evidence_events']]==['function:2']
    assert finding==before


def test_combined_interval_keeps_primary_mark_at_its_absolute_time():
    view,finding,hypothesis=sample()
    chart=deepcopy(view)
    chart.update(start_ns=90_000_000,end_ns=130_000_000,duration_ms=40)
    for event in chart['tracks'][0]['events']:
        event['start_ms']+=10;event['end_ms']+=10
    interval=dict(trace_evidence=dict(target=chart))
    before=deepcopy(interval)
    projected=_project_frame_trace(finding,hypothesis,
        dict(analysis_results=[dict(rank=1,root_cause='measure高负载')]),None,interval)
    target=projected['target']
    assert [m['id'] for m in target['evidence_events']]==['function:2']
    event=next(e for e in target['tracks'][0]['events'] if e['id']=='function:2')
    assert (event['start_ms'],event['end_ms'])==(15,20)
    assert len(target['tracks'][0]['events'])==2
    assert interval==before


def test_evidence_subranges_shift_without_changing_recorded_input():
    view,_,_=sample()
    view['evidence_events']=[dict(id='function:2',ranges=[dict(start_ms=6,end_ms=8)])]
    before=deepcopy(view)
    target=dict(start_ns=80_000_000,tracks=[],relations=[])
    merge_preview_marks(target,view)
    assert target['evidence_events'][0]['ranges']==[dict(start_ms=26,end_ms=28)]
    assert target['tracks'][0]['events'][0]['start_ms']==25
    assert view==before


def test_pipeline_selection_is_context_and_missing_fence_is_explicit():
    view,_,_=sample()
    view['tracks'].append(dict(thread_key='20',thread_name='RenderThread',thread_role='render',kind='slice',events=[
        dict(id='render',name='DrawFrames 1',start_ms=8,end_ms=12,depth=0,parent_event_id=None)]))
    producer=dict(thread_id=30,start_ns=103_000_000,end_ns=104_000_000,name='submit')
    row=dict(window=dict(start_ms=100,end_ms=125),frame_decision=dict(observed_content_paths=[dict(
        producer_tid=30,thread_name='producer',producer=producer)],content_link_diagnostics=dict(
        reason='present_fence_wait_not_observed_in_window')))
    before=deepcopy((row,view))
    projected=project_window_preview(row,view)
    assert {'function:1','render'} <= {m['id'] for m in projected['selection_events']}
    assert all(m['purpose']=='pipeline_context' for m in projected['selection_events'])
    assert not projected['evidence_events'] and not projected['relations']
    assert sum(len(t['events']) for t in projected['tracks'])==3
    assert not any(e['id'].startswith('content:') for t in projected['tracks'] for e in t['events'])
    assert any('Present Fence' in gap for gap in projected['pipeline_gaps'])
    assert (row,view)==before


def test_unlocated_fence_wait_is_axis_range_not_a_synthetic_function():
    wait=dict(thread_id=77,thread_name='PresentFence_0',name='H:Waiting for PresentFence_0 5',
        start_ns=120_000_000,end_ns=150_000_000,source_line=12)
    row=dict(window=dict(start_ms=115,end_ms=155),frame_decision=dict(
        pipeline_stage_resolution=dict(status='unresolved',present_fence_wait=wait)))
    before=deepcopy(row)
    projected=project_window_preview(row,None)
    assert projected['tracks']==[] and projected['event_count']==0
    marks=[mark for mark in projected['milestones'] if wait['name'] in mark['label']]
    assert [mark['time_ms'] for mark in marks]==[5,35]
    assert not projected['relations'] and row==before


def test_saved_render_submission_context_is_projected_without_a_new_query():
    from perfsage.vnext.window_report import _report_windows
    view,finding,_=sample()
    context=dict(schema='native-frame-preview-facts/1',start_ns=120_000_000,end_ns=125_000_000,
        main_thread_key='20',tracks=[dict(thread_key='20',thread_name='RenderThread',thread_role='thread',
            kind='slice',events=[dict(id='late-render',name='DrawFrames 1',depth=0,parent_event_id=None,
                start_ns=120_000_000,end_ns=125_000_000,duration_ns=5_000_000)])],relations=[])
    finding['aosp_frame_context_components']=[dict(thread_id=20,thread_role='render',finding=dict(frame_trace_window=context))]
    row=dict(window=dict(start_ms=100,end_ms=130),frame_decision=dict(representative=dict(thread_id=10)),details=[finding])
    before=deepcopy(row)
    projected=next(_report_windows([row]))['interval_trace_evidence']['target']
    render=next(t for t in projected['tracks'] if t['thread_key']=='20')
    assert render['thread_role']=='render'
    assert render['events'][0]['start_ms']==20
    assert 'late-render' in {m['id'] for m in projected['selection_events']}
    assert row==before


def test_multiple_roles_do_not_duplicate_or_rename_saved_call_stack():
    view,_,_=sample()
    proof=dict(thread_id=10,start_ns=100_000_000,end_ns=120_000_000,name='role label')
    row=dict(window=dict(start_ms=95,end_ms=125),frame_decision=dict(
        observed_content_paths=[dict(task=proof,producer=proof,commit=proof)]))
    before=deepcopy((row,view))
    projected=project_window_preview(row,view)
    events=projected['tracks'][0]['events']
    assert [(e['id'],e['name'],e['depth'],e['parent_event_id']) for e in events]==[
        ('function:1','doFrame',0,None),('function:2','measure',1,'function:1')]
    assert [(e['start_ms'],e['end_ms']) for e in events]==[(5,25),(10,15)]
    assert project_window_preview(row,projected)==projected
    assert (row,view)==before
