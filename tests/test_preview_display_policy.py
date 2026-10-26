"""Display policy selects evidence without changing native facts or scope."""
from copy import deepcopy
from perfsage.vnext.native_preview_projection import combine_saved_context,select_root_relations
from perfsage.vnext.window_preview import project_window_preview


def view(source='A'):
    tracks=[]
    for tid,states in [(1,[('Sleep',0,10),('Running',10,20)]),
                       (2,[('Sleep',0,7),('Running',7,20)]),(3,[('Running',0,20)]),
                       (4,[('Running',0,20)])]:
        tracks.append(dict(source_id=source,thread_key=str(tid),thread_id=tid,kind='state',
            events=[dict(source_id=source,id='state:%d:%d'%(tid,i),name=name,start_ms=a,end_ms=b,depth=0)
                    for i,(name,a,b) in enumerate(states)]))
    def edge(identity,waker,wakee,stamp,line,source_index,target_index):
        return dict(id=identity,source_id=source,kind='wakeup',source_thread=str(waker),target_thread=str(wakee),
            source_ms=stamp,target_ms=stamp,source_lines=[line],source_event_id='state:%d:%d'%(waker,source_index),
            target_event_id='state:%d:%d'%(wakee,target_index),source_anchor_status='observed',target_anchor_status='observed')
    return dict(source_id=source,context_kind='requested_window_raw_facts',source_kind='fence_window_cohort',
        start_ns=100_000_000,end_ns=120_000_000,duration_ms=20,main_thread_key='1',tracks=tracks,
        relations=[edge('a',2,1,10,11,1,0),edge('b',3,2,7,22,0,0),edge('noise',4,1,10,33,0,0)])


def finding(source='A'):
    edges=[dict(wakee_tid=1,waker_tid=2,start_ns=100_000_000,end_ns=110_000_000,source_lines=[11]),
           dict(wakee_tid=2,waker_tid=3,start_ns=100_000_000,end_ns=107_000_000,source_lines=[22])]
    root=dict(status='supported',mechanism='sleep_dependency',sleep_detail=dict(waiting_thread_id=1,
        blocker_thread_id=3,root_cause=dict(status='supported',mechanism='function_load',function='actual_work')))
    return dict(source_id=source,thread_id=1,start_ns=100_000_000,end_ns=120_000_000,hypotheses=[root],
        result=dict(sleep_investigation=dict(segments=[dict(start_ns=100_000_000,end_ns=110_000_000,
            blocker_ranking=[dict(thread_id=3,contribution_ns=10_000_000)],wakeup_source_graph=dict(nodes=[],edges=edges))])))


def test_only_supported_root_path_edges_are_selected_without_copying_annotations():
    chart=view();cause=finding();before=deepcopy((chart,cause))
    select_root_relations(chart,[cause])
    assert chart['evidence_relations']==['a','b']
    assert chart['tracks']==before[0]['tracks'] and chart['relations']==before[0]['relations']
    assert cause==before[1]
    selected=deepcopy(chart);select_root_relations(chart,[cause]);assert chart==selected
    cause['hypotheses'][0]['status']='insufficient'
    select_root_relations(chart,[cause]);assert chart['evidence_relations']==[]


def test_equal_line_or_id_in_other_source_cannot_select_raw_wake():
    chart=view();select_root_relations(chart,[finding('B')]);assert not chart['evidence_relations']
    foreign=deepcopy(chart['relations'][0]);foreign['source_id']='B';chart['relations'].append(foreign)
    select_root_relations(chart,[finding()]);assert chart['evidence_relations']==['a','b']


def test_saved_selection_reference_is_exact_including_relation_kind():
    chart=view();detail=finding()
    detail['hypotheses']=[dict(status='supported',mechanism='function_load',function='actual_work')]
    reference=dict(chart['relations'][0],kind='lock_owner')
    detail['frame_trace_window']=dict(source_id='A',selection_relations=['a'],relations=[reference])
    select_root_relations(chart,[detail]);assert not chart['evidence_relations']
    reference['kind']='wakeup'
    select_root_relations(chart,[detail]);assert chart['evidence_relations']==['a']


def test_same_saved_call_with_richer_metadata_is_drawn_once_per_clip():
    sparse=dict(id='function:988',source_id='A',thread_id=1,name='Choreographer#doFrame 641508',
        start_ms=5,end_ms=15,depth=0,parent_event_id=None)
    rich=dict(sparse,refkind='thread_function_index',source_call_index=988,
        original_start_ns=105_000_000,original_end_ns=115_000_000,source_line=16936,closed=True)
    base=dict(view(),tracks=[dict(source_id='A',thread_id=1,kind='slice',events=[rich])])
    prefix=dict(view(),tracks=[dict(source_id='A',thread_id=1,kind='slice',events=[sparse])])
    before=deepcopy((base,prefix));combined=combine_saved_context(base,prefix)
    events=combined['tracks'][0]['events']
    assert events==[rich] and combined['event_count']==1
    assert combine_saved_context(combined,prefix)==combined
    assert combine_saved_context(prefix,base)['tracks'][0]['events']==[rich]
    assert (base,prefix)==before
    # The same call in a disjoint observed clip must remain separate; equal
    # names/bounds with different call IDs or namespaces are different calls.
    variants=[dict(sparse,start_ms=16,end_ms=18),dict(sparse,id='function:989'),
        dict(sparse,refkind='sqlite_row_id',source_row_id=988)]
    for event in variants:
        other=dict(prefix,tracks=[dict(prefix['tracks'][0],events=[event])])
        assert len(combine_saved_context(base,other)['tracks'][0]['events'])==2


def test_saved_prefix_is_shifted_once_and_missing_prefix_is_not_fabricated():
    current=view();prefix=deepcopy(current)
    current['tracks'][0]['events'][0]['clip_windows']=[dict(start_ms=2,end_ms=8)]
    current.update(evidence_events=[dict(id='state:1:0',ranges=[dict(start_ms=3,end_ms=4)])],
        selection_events=[dict(id='state:1:0',ranges=[dict(start_ms=4,end_ms=5)])],
        milestones=[dict(time_ms=1,label='observed')],axis_origin_ms=100)
    prefix.update(start_ns=80_000_000,end_ns=90_000_000,duration_ms=10,relations=[],tracks=[dict(
        source_id='A',thread_id=1,thread_key='1',kind='slice',events=[dict(id='function:1:7',
            source_id='A',name='observed prefix',start_ms=0,end_ms=10,depth=0,parent_event_id=None)])])
    before=deepcopy((current,prefix));combined=combine_saved_context(current,prefix)
    assert (combined['start_ns'],combined['end_ns'])==(80_000_000,120_000_000)
    assert next(t for t in combined['tracks'] if t['kind']=='slice')['events'][0]['end_ms']==10
    assert next(t for t in combined['tracks'] if t['kind']=='state')['events'][0]['start_ms']==20
    assert next(t for t in combined['tracks'] if t['kind']=='state')['events'][0]['clip_windows']==[dict(start_ms=22,end_ms=28)]
    assert combined['evidence_events'][0]['ranges']==[dict(start_ms=23,end_ms=24)]
    assert combined['selection_events'][0]['ranges']==[dict(start_ms=24,end_ms=25)]
    assert combined['milestones']==[dict(time_ms=21,label='observed')]
    assert combined['relations'][0]['target_ms']==30 and combined['axis_origin_ms']==80
    assert combine_saved_context(combined,prefix)==combined
    assert combine_saved_context(current,None)==current
    prefix['source_id']='B';assert combine_saved_context(current,prefix)==current
    assert current==before[0]


def test_identity_roles_place_present_after_composition_and_keep_native_ranges():
    current=view();current['tracks']=[]
    for tid in (10,20,77,3):
        current['tracks'].append(dict(source_id='A',thread_id=tid,thread_key=str(tid),kind='state',
            events=[dict(id=str(tid),name='Running',start_ms=0,end_ms=20)]))
    current.update(main_thread_key='10',start_ns=90_000_000,duration_ms=30,
        analysis_range=dict(start_ns=100_000_000,end_ns=120_000_000,interval='half_open'),
        display_range=dict(start_ns=90_000_000,end_ns=120_000_000,basis='bounded_saved_key_context'))
    row=dict(window=dict(source_id='A',start_ms=100,end_ms=120),frame_decision=dict(fence_markers=[
        dict(thread_id=77,thread_role='present',boundary_role='start',start_ns=100_000_000,end_ns=120_000_000),
        dict(thread_id=3,boundary_role='start_composition',start_ns=100_000_000,end_ns=120_000_000)]))
    before=deepcopy((row,current));projected=project_window_preview(row,current)
    assert projected['thread_order']==['10','20','3','77']
    assert projected['analysis_range']==current['analysis_range']
    assert projected['display_range']==current['display_range']
    assert projected['focus']==dict(start_ms=10,end_ms=30)
    assert projected['tracks']==current['tracks'] and not projected['evidence_relations']
    assert project_window_preview(row,projected)==projected
    assert (row,current)==before


def test_window_preview_carries_saved_platform_without_changing_tracks():
    current=view()
    for platform in ('aosp','guest','harmony'):
        row=dict(window=dict(source_id='A',start_ms=100,end_ms=120),
                 frame_decision=dict(frame_platform=platform))
        before=deepcopy((row,current));projected=project_window_preview(row,current)
        assert projected['frame_platform']==platform
        assert projected['tracks']==current['tracks']
        assert (row,current)==before


def test_report_pipeline_keeps_saved_prefix_when_raw_window_exists():
    from perfsage.vnext.window_report import _report_windows
    current=view();prefix=deepcopy(current)
    prefix.update(start_ns=80_000_000,end_ns=100_000_000,duration_ms=20,relations=[],
        tracks=[dict(source_id='A',thread_id=1,thread_key='1',kind='slice',events=[dict(
            source_id='A',id='function:1:7',name='recorded prior call',start_ms=0,end_ms=10,
            depth=0,parent_event_id=None,clip_windows=[dict(start_ms=0,end_ms=10)])])])
    row=dict(window=dict(source_id='A',start_ms=100,end_ms=120),frame_decision={},details=[],
        raw_trace_window=current,pre_frame_analysis=dict(trace_evidence=dict(frame_trace_window=prefix)))
    before=deepcopy(row);result=next(_report_windows([row]))['interval_trace_evidence']['target']
    assert (result['start_ns'],result['end_ns'])==(80_000_000,120_000_000)
    assert result['analysis_range']['start_ns']==100_000_000
    assert result['focus']==dict(start_ms=20,end_ms=40)
    assert sum(len(track['events']) for track in result['tracks'])==7
    assert not result['evidence_relations'] and row==before
