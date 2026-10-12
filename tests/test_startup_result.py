from perfsage.startup_result import compact_startup_result, feature_path_keys
from perfsage.startup_report import representative


def test_compact_preserves_evidence_without_mutating_analysis():
    row=dict(features=[dict(path=['root','leaf'],duration_ms=4)],
             slices=[dict(name='leaf')],execution_tracks=[dict(segments=[])],
             time_budget=[dict(duration_ms=4)],trace_view=dict(tracks=[dict(events=[])]),
             flow_analysis=dict(stages=[]),presentation_links=dict(application=dict(fence_serial='12')))
    result=dict(startups=[row],findings=[dict(name='leaf')])
    saved=compact_startup_result(result)
    small=saved['startups'][0]
    assert not {'features','slices','time_budget','execution_tracks'} & small.keys()
    assert feature_path_keys(row)==feature_path_keys(small)
    assert small['trace_view']==row['trace_view']
    assert small['presentation_links']==row['presentation_links']
    assert saved['findings']==result['findings']
    assert 'slices' in row and 'features' in row
    assert compact_startup_result(saved)==saved


def test_legacy_svg_fallback_and_baseline_selection_preserved():
    def row(path,kind='cold'):
        return dict(application_name='app',startup_type=kind,features=[dict(path=path)],
                    slices=[],execution_tracks=[dict(segments=[])],time_budget=[])
    target=row(['root','leaf']);bases=[row(['other']),row(['root','leaf'])]
    compact=compact_startup_result(dict(startups=[target,*bases]))['startups']
    assert 'execution_tracks' in compact[0] and 'slices' in compact[0]
    assert representative(target,bases)==bases[1]
    assert representative(compact[0],compact[1:])==compact[2]
def test_saved_chart_tail_is_trimmed_without_mutating_analysis():
    from copy import deepcopy
    from perfsage.startup_result import startup_report_view
    row=dict(start_us=1000,first_frame_us=11000,complete_us=None,evidence_end_us=211000,
        trace_view=dict(duration_ms=210,tracks=[dict(events=[
            dict(start_ms=5,end_ms=20),dict(start_ms=12,end_ms=14)])],
            overview_stages=[dict(label='启动',start_ms=0,end_ms=10),
                             dict(label='首帧后工作',start_ms=10,end_ms=210)],
            milestones=[dict(time_ms=10),dict(time_ms=210)],relations=[]))
    before=deepcopy(row)
    view=startup_report_view(row)
    assert row==before
    assert view['duration_ms']==10
    assert view['tracks'][0]['events']==[dict(start_ms=5,end_ms=10)]
    assert [s['label'] for s in view['overview_stages']]==['启动']
    row['complete_us']=21000
    assert startup_report_view(row)['duration_ms']==20


def test_startup_local_evidence_is_bound_to_cost_thread_and_interval():
    from copy import deepcopy
    from perfsage.startup_result import startup_focus_evidence
    cost=dict(title='measure高负载',thread_name='主线程',function_name='measure',state='Running',intervals_us=[[2000,4000]])
    row=dict(start_us=1000,flow_analysis=dict(stages=[dict(causes=[cost])]))
    events=[dict(id='fn',name='measure',start_ms=1,end_ms=3),dict(id='other',name='layout',start_ms=1,end_ms=3)]
    view=dict(main_thread_key='10',focus_regions=[dict(label='measure高负载',start_ms=1,end_ms=3)],tracks=[
        dict(thread_key='10',thread_name='app · TID 10',kind='slice',events=events),
        dict(thread_key='20',thread_name='worker · TID 20',kind='slice',events=events)])
    before=deepcopy(view)
    projected=startup_focus_evidence(row,view)
    assert [e['id'] for e in projected['focus_regions'][0]['evidence_events']]==['fn']
    assert view==before


def test_startup_evidence_includes_concrete_sleep_blocker_function():
    from perfsage.startup_result import startup_focus_evidence
    cost=dict(title='wait被worker阻塞，decode高负载',thread_name='主线程',function_name='wait',
        state='Sleep',intervals_us=[[0,2000]],wait_root_causes=[dict(sleep_detail=dict(
            blocked_function='wait',blocker_thread_id=20,root_cause=dict(function_detail=dict(name='decode'))))])
    row=dict(start_us=0,thread_id=10,flow_analysis=dict(stages=[dict(causes=[cost])]))
    view=dict(main_thread_key='10',focus_regions=[dict(label=cost['title'],start_ms=0,end_ms=2)],tracks=[
        dict(thread_key='10',thread_name='app',kind='slice',events=[dict(id='a',name='wait',start_ms=0,end_ms=2)]),
        dict(thread_key='20',thread_name='worker',kind='slice',events=[dict(id='b',name='decode',start_ms=0,end_ms=2)])])
    assert {e['id'] for e in startup_focus_evidence(row,view)['focus_regions'][0]['evidence_events']}=={'a','b'}


def test_startup_pair_evidence_uses_each_side_clock_thread_and_saved_event():
    from copy import deepcopy
    from perfsage.startup_result import startup_pair_evidence
    cause=dict(root_cause='inflate执行增加',rank=1,impact_duration_ms=80,
        trace_markers=[dict(thread_id=7,name='inflate',start_ns=1010000000,end_ns=1100000000)],
        baseline_trace_markers=[dict(thread_id=9,name='inflate',start_ns=5010000000,end_ns=5020000000)])
    for baseline,tid,origin,end in [(False,7,1000000,100),(True,9,5000000,20)]:
        view=dict(duration_ms=end,focus_regions=[],tracks=[dict(kind='slice',thread_key=str(tid),events=[
            dict(id='own',name='inflate',start_ms=10,end_ms=end),
            dict(id='edge',name='inflate',start_ms=end,end_ms=end+1)]),
            dict(kind='slice',thread_key='33',events=[dict(id='other',name='inflate',start_ms=10,end_ms=end)])])
        before=deepcopy(view)
        output=startup_pair_evidence(dict(start_us=origin),view,[cause],baseline=baseline)
        region=output['focus_regions'][0]
        assert region['start_ms']==10 and region['end_ms']==end
        assert [event['id'] for event in region['evidence_events']]==['own']
        assert view==before and region['impact_ms']==80


def test_startup_pair_missing_baseline_witness_does_not_invent_region():
    from perfsage.startup_result import startup_pair_evidence
    cause=dict(root_cause='GC等待增加',rank=1,impact_duration_ms=20,baseline_trace_markers=[])
    view=dict(duration_ms=30,focus_regions=[],tracks=[])
    assert startup_pair_evidence(dict(start_us=5000000),view,[cause],baseline=True)==view
