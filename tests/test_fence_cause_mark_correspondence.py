"""Final conclusion ranks reference saved original events, never synthetic calls."""
from copy import deepcopy
import pytest
from perfsage.vnext.native_preview_projection import preview_window,mark_raw_preview
from perfsage.vnext.window_report import build_fence_window_payload
from test_window_raw_preview_projection import raw_context,row
from test_preview_display_policy import view as wake_view,finding as wake_finding


def sample_payload():
    raw=raw_context();item=row(raw)
    hypothesis=dict(mechanism='function_load',status='supported',function='measure',
        summary='measure high load',candidate_impact_ns=8_000_000)
    detail=dict(source_id='A',thread_id=10,start_ns=100_000_000,end_ns=120_000_000,frame_id=1,
        primary_conclusion=hypothesis,hypotheses=[hypothesis],native_frame_work_facts={},
        result=dict(functions=[dict(name='measure',source_call_ids=[8],calls=1,running_ns=8_000_000)],
                    frame_trace_window=preview_window(raw)))
    frame=dict(thread_id=10,start_ns=100_000_000,end_ns=120_000_000,name='doFrame',platform='aosp',frame_identity=1)
    item.update(conclusion='measure high load',details=[detail],frame_count=1)
    item['frame_decision'].update(kind='long_frame',representative=frame,candidate_frames=[frame])
    before=deepcopy(item)
    payload=build_fence_window_payload(dict(windows=[item],trace_count=1))
    assert item==before
    return payload


def test_full_window_payload_preserves_actual_final_rank_and_title():
    frame=sample_payload()['frame']['items'][0]
    chart=frame['trace_evidence']['target'];cause=frame['target']['analysis_results'][0]
    assert chart['evidence_causes']==[dict(rank=cause['rank'],title=cause['root_cause'])]
    assert chart['evidence_events'][0]['rank']==cause['rank']
    assert len(chart['tracks'][0]['events'])==2


@pytest.mark.parametrize('mechanism,state',[
    ('cpu_scheduling_delay','Runnable'),('priority_insufficiency','Runnable'),('io_blocking','Io')])
@pytest.mark.parametrize('source',['A','foreign'])
def test_supplementary_wait_keeps_its_saved_scope_when_marked_in_raw_window(mechanism,state,source):
    from perfsage.vnext.native_supplementary_projection import append_native_supplementary
    from perfsage.vnext.legacy_report_adapter import _project_frame_trace
    chart=preview_window(raw_context())
    chart['tracks'].append(dict(source_id='A',thread_id=20,thread_key='20',kind='state',events=[
        dict(id='render-wait',source_id='A',thread_id=20,name=state,start_ms=3,end_ms=9)]))
    verdict=dict(status='supported',mechanism=mechanism,thread_id=20,source_id=source,
        scope_identity=dict(thread_id=20,start_ns=104_000_000,end_ns=108_000_000),
        impact_duration_ns=4_000_000,supplementary=True)
    finding=dict(source_id='A',thread_id=10,start_ns=100_000_000,end_ns=120_000_000,
        hypotheses=[dict(status='supported',mechanism='function_load',function='measure'),verdict])
    before=deepcopy((chart,finding))
    rows=append_native_supplementary([dict(rank=1,root_cause='measure',root_cause_id='function_load')],finding)
    marked=_project_frame_trace(finding,finding['hypotheses'][0],dict(analysis_results=rows),
        None,dict(trace_evidence=dict(target=chart)))['target']
    if source!='A':
        assert not [m for m in marked.get('evidence_events',[]) if m['rank']==2]
        assert marked['evidence_causes'][1]['unlocated']
        assert (chart,finding)==before
        return
    assert [m for m in marked.get('evidence_events',[]) if m['rank']==2]==[
        dict(id='render-wait',source_id='A',thread_id=20,refkind=None,rank=2,
             label=rows[1]['root_cause'],ranges=[dict(start_ms=4,end_ms=8)])]
    assert not marked['evidence_causes'][1].get('unlocated')
    assert (chart,finding)==before


def test_one_original_call_keeps_both_ranks_and_their_own_ranges():
    chart=preview_window(raw_context());finding=dict(source_id='A',thread_id=10,
        result=dict(functions=[dict(name='measure',source_call_ids=[8])]))
    causes=[dict(rank=rank,root_cause=label,primary_function='measure',trace_markers=[dict(
        source_id='A',thread_id=10,start_ns=left,end_ns=right)])
        for rank,label,left,right in [(2,'second',102_000_000,105_000_000),(4,'fourth',106_000_000,110_000_000)]]
    before=deepcopy((chart,finding,causes))
    marked=mark_raw_preview(chart,finding,dict(function='measure'),causes,primary_rank=4)
    assert [(m['rank'],m['ranges']) for m in marked['evidence_events']]==[
        (2,[dict(start_ms=2,end_ms=5)]),(4,[dict(start_ms=6,end_ms=10)])]
    assert all(m['id']=='function:10:8' and m['source_id']=='A' for m in marked['evidence_events'])
    assert marked==mark_raw_preview(marked,finding,dict(function='measure'),causes,primary_rank=4)
    assert marked['tracks']==chart['tracks'] and (chart,finding,causes)==before


def test_unlocated_cause_has_no_range_box_without_a_function():
    chart=preview_window(raw_context());finding=dict(source_id='A',thread_id=10,result={})
    cause=dict(rank=3,root_cause='not saved',primary_function='missing',trace_markers=[dict(
        source_id='A',thread_id=10,start_ns=103_000_000,end_ns=104_000_000)])
    marked=mark_raw_preview(chart,finding,{},[cause])
    assert marked['tracks']==chart['tracks'] and not marked.get('evidence_events')
    assert marked['evidence_causes']==[dict(rank=3,title='not saved',unlocated=True)]
    assert mark_raw_preview(chart,dict(finding,source_id='B'),{},[cause])==chart


def test_wakeup_chain_keeps_its_own_final_rank_and_excludes_noise():
    chart=wake_view();finding=wake_finding();primary=finding['hypotheses'][0]
    causes=[dict(rank=3,root_cause='saved blocked root',state_hypothesis=primary)]
    before=deepcopy((chart,finding,causes))
    marked=mark_raw_preview(chart,finding,primary,causes,primary_rank=3)
    assert [(m['id'],m['rank']) for m in marked['evidence_relation_marks']]==[('a',3),('b',3)]
    assert all(m['source_id']=='A' and m['kind']=='wakeup' for m in marked['evidence_relation_marks'])
    assert 'noise' not in marked['evidence_relations']
    assert marked['tracks']==chart['tracks'] and marked['relations']==chart['relations']
    assert (chart,finding,causes)==before


def test_committed_dom_fixture_uses_the_actual_window_projection():
    import json
    from pathlib import Path
    fixture=json.loads((Path(__file__).parent/'fixtures/fence_cause_mark_correspondence.json').read_text(encoding='utf8'))
    projected=deepcopy(sample_payload()['frame']['items'][0]['trace_evidence'])
    # The additive platform label controls guest-only context display. Keep the
    # frozen event/rank/range fixture unchanged and verify the new field explicitly.
    assert projected['target'].pop('frame_platform')=='aosp'
    assert fixture['single']['trace_evidence']==projected


def test_saved_prefix_origin_does_not_change_root_rank_or_relation_identity():
    chart=wake_view();finding=wake_finding();hypothesis=finding['hypotheses'][0]
    chart['start_ns']=80_000_000;chart['duration_ms']=40
    for track in chart['tracks']:
        for event in track['events']:event['start_ms']+=20;event['end_ms']+=20
    for edge in chart['relations']:edge['source_ms']+=20;edge['target_ms']+=20
    before=deepcopy(chart)
    marked=mark_raw_preview(chart,finding,hypothesis,[dict(rank=4,root_cause='saved root',state_hypothesis=hypothesis)],primary_rank=4)
    assert [(m['id'],m['rank']) for m in marked['evidence_relation_marks']]==[('a',4),('b',4)]
    assert marked['tracks']==before['tracks'] and marked['relations']==before['relations']


def short_cohort_payload():
    raw=raw_context();raw['tracks']=[]
    details=[];frames=[]
    for tid,name,start,end in [(10,'measure',100_000_000,105_000_000),(20,'measure',108_000_000,115_000_000)]:
        event=dict(id='function:7',name=name,source_id='A',thread_id=tid,refkind='thread_function_index',
            source_call_index=7,start_ns=start,end_ns=end,duration_ns=end-start,depth=0,parent_event_id=None,closed=True)
        raw['tracks'].append(dict(source_id='A',refkind='thread_function_index',thread_key=str(tid),thread_id=tid,
            thread_name='app'+str(tid),kind='slice',events=[event]))
        frame=dict(thread_id=tid,start_ns=start,end_ns=end,name='doFrame',frame_identity=tid,platform='aosp')
        hyp=dict(status='supported',mechanism='function_load',function=name,thread_id=tid,candidate_impact_ns=end-start)
        details.append(dict(source_id='A',thread_id=tid,start_ns=start,end_ns=end,primary_conclusion=hyp,
            hypotheses=[hyp],result=dict(functions=[dict(name=name,source_call_ids=[7],calls=1)])))
        frames.append(frame)
    item=row(raw);item.update(details=details,frame_count=2,native_window_conclusion=dict(status='supported',
        mechanism='window_presentation',source='window_observation',summary='saved whole-window observation',
        reason='saved observation, not a per-frame cause',causal_claim=False,start_ns=105_000_000,end_ns=108_000_000))
    item['frame_decision'].update(kind='short_frames',candidate_frames=frames)
    before=deepcopy(item);payload=build_fence_window_payload(dict(windows=[item],trace_count=1));assert item==before
    return payload


def test_finalized_window_observation_and_two_short_frames_keep_exact_references():
    frame=short_cohort_payload()['frame']['items'][0];chart=frame['trace_evidence']['target']
    rows=frame['target']['analysis_results'];assert len(rows)==1
    assert rows[0]['root_cause']=='saved whole-window observation'
    assert [(c['rank'],c['title']) for c in chart['evidence_causes']]==[(c['rank'],c['root_cause']) for c in rows]
    # Saved short-frame local roots remain context, never new window conclusions.
    assert not chart.get('evidence_events')
    assert not rows[0].get('trace_event_refs')
    assert sum(len(t['events']) for t in chart['tracks'])==2
    observation=next(c for c in chart['evidence_causes'] if c.get('range_only'))
    assert observation['ranges']==[dict(start_ms=5,end_ms=8,thread_id='10',source_id='A')]


def test_existing_merge_keeps_union_of_display_refs_without_new_group_rules():
    from perfsage.analysis.conclusion_merge import _merge_details
    first=dict(root_cause='same saved cause',trace_event_refs=[dict(id='a',source_id='A',thread_id=1,refkind='thread_function_index')])
    extra=dict(root_cause='same saved cause',trace_event_refs=[dict(id='b',source_id='A',thread_id=1,refkind='thread_function_index')],trace_relation_refs=[dict(id='wake',source_id='A',kind='wakeup',source_thread='2',target_thread='1')])
    before=deepcopy((first,extra));merged=_merge_details(first,extra)
    assert merged['trace_event_refs']==first['trace_event_refs']+extra['trace_event_refs']
    assert merged['trace_relation_refs']==extra['trace_relation_refs']
    assert (first,extra)==before


def test_window_detail_causes_share_one_identity_index(monkeypatch):
    from perfsage.vnext import native_preview_projection as projection
    original=projection.raw_preview_index;calls=[]
    def observed(chart):
        calls.append(chart['source_id']);return original(chart)
    monkeypatch.setattr(projection,'raw_preview_index',observed)
    short_cohort_payload()
    assert calls==['A'] # Short-frame roots are not rebound; only the window view is indexed.


def test_explicit_refs_keep_merged_spans_and_cannot_rebind_another_source():
    chart=sample_payload()['frame']['items'][0]['trace_evidence']['target']
    chart['evidence_events']=[];chart['evidence_causes']=[]
    identity=dict(id='function:10:8',source_id='A',thread_id=10,refkind='thread_function_index')
    cause=dict(rank=2,root_cause='saved root',trace_event_refs=[
        dict(identity,ranges=[dict(start_ms=4,end_ms=5)]),
        dict(identity,ranges=[dict(start_ms=6,end_ms=7)]),
        dict(identity,source_id='B',ranges=[dict(start_ms=8,end_ms=9)])])
    before=deepcopy((chart,cause))
    marked=mark_raw_preview(chart,dict(source_id='A',thread_id=10),{},[cause])
    assert len(marked['evidence_events'])==1
    assert marked['evidence_events'][0]['ranges']==[dict(start_ms=4,end_ms=5),dict(start_ms=6,end_ms=7)]
    assert (chart,cause)==before
