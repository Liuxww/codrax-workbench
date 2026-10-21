"""Authoritative native selection cannot be expanded by report composition."""
from copy import deepcopy

from perfsage.vnext.native_preview_projection import (
    combine_saved_context,enforce_preview_selection,project_previews)
from test_preview_display_policy import view


def selected_view(source='A'):
    chart=view(source)
    # The fixed Render/Comp/Present roles remain visible without wake edges.
    for tid in (7,9,11):
        chart['tracks'].append(dict(source_id=source,thread_id=tid,thread_key=str(tid),kind='slice',events=[dict(
            id='function:%d:0'%tid,source_id=source,name='recorded fixed call %d'%tid,
            start_ms=1,end_ms=18,depth=0,parent_event_id=None,clip_windows=[dict(start_ms=1,end_ms=18)])]))
    chart['preview_selection']=dict(schema='native-preview-selection/1',source_id=source,authoritative=True,
        fixed_thread_ids=[1,7,9,11],causal_thread_ids=[2,3],relation_ids=['a','b'])
    return chart


def test_exact_native_contract_removes_unrelated_tracks_but_keeps_fixed_real_calls():
    chart=selected_view();before=deepcopy(chart)
    result=enforce_preview_selection(chart)
    assert {int(track['thread_key']) for track in result['tracks']}=={1,2,3,7,9,11}
    assert [edge['id'] for edge in result['relations']]==['a','b']
    assert [track for track in result['tracks'] if int(track['thread_key']) in (7,9,11)]==before['tracks'][-3:]
    assert chart==before and enforce_preview_selection(result)==result


def test_cpu_selection_has_zero_wake_and_no_blocker_tracks():
    chart=selected_view();chart['preview_selection'].update(causal_thread_ids=[],relation_ids=[])
    result=enforce_preview_selection(chart)
    assert {int(track['thread_key']) for track in result['tracks']}=={1,7,9,11}
    assert result['relations']==[]


def test_supplement_cannot_restore_unselected_legacy_threads_or_relations():
    chart=selected_view();legacy=view();legacy.pop('preview_selection',None)
    legacy['start_ns']=90_000_000
    original=deepcopy((chart,legacy))
    result=combine_saved_context(chart,legacy)
    assert 4 not in {int(track['thread_key']) for track in result['tracks']}
    assert 'noise' not in {edge['id'] for edge in result['relations']}
    assert combine_saved_context(result,legacy)==result
    assert (chart,legacy)==original


def test_final_window_contract_governs_other_unpublished_scope_contract():
    chart=selected_view();other=selected_view()
    other['preview_selection'].update(causal_thread_ids=[4],relation_ids=['noise'])
    result=combine_saved_context(chart,other)
    assert {int(track['thread_key']) for track in result['tracks']}=={1,2,3,7,9,11}
    assert {edge['id'] for edge in result['relations']}=={'a','b'}
    assert result['preview_selection']['authoritative'] is True
    # If native has explicitly authorized multiple output roots in the final
    # contract, all its members remain visible; Python does not infer that union.
    explicit=deepcopy(chart)
    explicit['preview_selection'].update(causal_thread_ids=[2,3,4],relation_ids=['a','b','noise'])
    combined=enforce_preview_selection(explicit)
    assert {int(track['thread_key']) for track in combined['tracks']}=={1,2,3,4,7,9,11}
    assert {edge['id'] for edge in combined['relations']}=={'a','b','noise'}


def test_source_namespace_is_preserved_and_foreign_contract_cannot_expand_base():
    chart=selected_view('A');foreign=selected_view('B')
    original=deepcopy(chart);expected=enforce_preview_selection(original)
    assert combine_saved_context(chart,foreign)==expected
    unknown=deepcopy(chart);unknown.pop('source_id');unknown.pop('preview_selection')
    unknown['relations']=[];unknown['tracks']=[dict(thread_id=1,thread_key='1',kind='slice',events=[dict(
        id='function:1:0',name='UNKNOWN_SOURCE_DIFFERENT_CALL',start_ms=2,end_ms=3,depth=0)])]
    assert combine_saved_context(chart,unknown)==expected
    chart['tracks'].extend(deepcopy(foreign['tracks']))
    chart['relations'].extend(deepcopy(foreign['relations']))
    result=enforce_preview_selection(chart)
    assert {track['source_id'] for track in result['tracks']}=={'A'}
    assert {edge['source_id'] for edge in result['relations']}=={'A'}


def test_legacy_chart_without_contract_is_unchanged():
    chart=view();before=deepcopy(chart)
    assert enforce_preview_selection(chart)==before and chart==before


def test_saved_fact_formatting_retains_contract_and_original_parent_clip():
    chart=selected_view();facts=dict(schema='native-frame-preview-facts/1',source_id='A',
        start_ns=100_000_000,end_ns=120_000_000,main_thread_key='1',relations=[],
        preview_selection=chart['preview_selection'],tracks=[dict(source_id='A',thread_key='7',thread_id=7,
            kind='slice',events=[dict(source_id='A',id='function:7:0',name='parent',start_ns=101_000_000,
                end_ns=119_000_000,duration_ns=18_000_000,depth=0,parent_event_id=None),
                dict(source_id='A',id='function:7:1',name='child',start_ns=102_000_000,end_ns=118_000_000,
                duration_ns=16_000_000,depth=1,parent_event_id='function:7:0',closed=True,clipped=True)])])
    original=deepcopy(facts);result=project_previews(dict(frame_trace_window=facts))['frame_trace_window']
    assert result['preview_selection']==facts['preview_selection']
    child=result['tracks'][0]['events'][1]
    assert child['parent_event_id']=='function:7:0' and child['depth']==1
    assert child['start_ms']==2 and child['end_ms']==18 and child['closed'] and child['clipped']
    assert facts==original and project_previews(dict(frame_trace_window=result))['frame_trace_window']==result


def test_mode_to_window_payload_and_html_do_not_retain_hidden_unselected_calls():
    from perfsage.reporting import ReportRenderer
    from perfsage.vnext.native_result_projection import mode_result
    from perfsage.vnext.window_report import build_fence_window_payload
    from test_window_raw_preview_projection import raw_context,row
    raw=raw_context();foreign=deepcopy(raw['tracks'][0]);foreign.update(thread_id=300,thread_key='300',thread_name='unselected-worker')
    for event in foreign['events']:
        event.update(thread_id=300,name='UNSELECTED_PREVIEW_CALL',id='function:300:'+str(event['source_call_index']))
    raw['tracks'].append(foreign)
    raw['preview_selection']=dict(schema='native-preview-selection/1',source_id='A',authoritative=True,
        fixed_thread_ids=[10],causal_thread_ids=[],relation_ids=[])
    item=row(raw);before=deepcopy(item)
    result=mode_result(dict(status='completed',window_calculations=[item]),dict(window_rows=[item['window']]),'fence-gap')
    assert {track['thread_id'] for track in result['windows'][0]['raw_trace_window']['tracks']}=={10}
    payload=build_fence_window_payload(result)
    html=ReportRenderer().render(payload,report_title='Controlled preview contract')
    assert 'UNSELECTED_PREVIEW_CALL' not in html and 'unselected-worker' not in html
    assert 'doFrame' in html and 'measure' in html
    assert item==before


def test_startup_response_endpoint_cannot_append_unauthorized_synthetic_track():
    from perfsage.startup_native_report import _response_preview,project
    from perfsage.startup_report import render_startup_report
    from perfsage.vnext.native_preview_projection import preview_window
    from test_native_startup_report_contract import saved_result
    from test_window_raw_preview_projection import raw_context
    result=saved_result();facts=raw_context();facts.update(source_id='s',main_thread_key='7')
    facts['start_ns']+=900_000_000;facts['end_ns']+=900_000_000
    for track in facts['tracks']:
        track.update(source_id='s',thread_id=7,thread_key='7')
        for event in track['events']:
            event.update(source_id='s',thread_id=7,id=event['id'].replace(':10:',':7:'))
            if event.get('parent_event_id'):event['parent_event_id']=event['parent_event_id'].replace(':10:',':7:')
            for field in ('start_ns','end_ns','original_start_ns','original_end_ns'):
                if field in event:event[field]+=900_000_000
    facts['preview_selection']=dict(schema='native-preview-selection/1',source_id='s',authoritative=True,
        fixed_thread_ids=[7],causal_thread_ids=[],relation_ids=[])
    endpoint=dict(thread_id=300,start_ns=1_005_000_000,end_ns=1_015_000_000,
                  name='savedDesktopResponse',source_call=55)
    result['findings'][0]['frame_trace_window']=facts
    result['startups'][0]['observation']['response_endpoint']=endpoint
    before=deepcopy(result);view=preview_window(facts)
    for response in (endpoint,dict(endpoint,thread_id=7)):
        selected=_response_preview(view,response)
        assert {track['thread_id'] for track in selected['tracks']}=={7}
        assert all(not str(event['id']).startswith('response:') for track in selected['tracks'] for event in track['events'])
        assert selected['tracks'][0]['events'][1]['parent_event_id']=='function:7:7'
    projected=project(result)['startups'][0]['trace_view']
    assert {track['thread_id'] for track in projected['tracks']}=={7}
    assert all(not str(event['id']).startswith('response:') for track in projected['tracks'] for event in track['events'])
    html=render_startup_report(result)
    assert 'response:300:' not in html and 'measure' in html
    legacy=deepcopy(view);legacy.pop('preview_selection')
    old=_response_preview(legacy,endpoint)
    assert any(track['thread_id']==300 for track in old['tracks'])
    assert any(str(event['id']).startswith('response:300:') for track in old['tracks'] for event in track['events'])
    assert result==before
