"""Display saved facts faithfully; do not infer missing scheduling facts."""
from copy import deepcopy

from perfsage.vnext.legacy_report_adapter import _marked_sleep_wakeup_chain


def sample():
    window = dict(start_ns=100_000_000, end_ns=200_000_000, duration_ms=100,
        unavailable_relation_count=0, tracks=[
            dict(thread_key='10', thread_name='main', kind='state', events=[
                dict(id='main-wait', name='Sleep', start_ms=10, end_ms=30)]),
            dict(thread_key='20', thread_name='worker', kind='state', events=[
                dict(id='work', name='Running', start_ms=0, end_ms=100)])],
        relations=[dict(kind='wakeup', source_thread='20', target_thread='10',
                        source_ms=30, target_ms=30, source_lines=[1, 2])])
    hypothesis = dict(status='supported', mechanism='sleep_dependency',
        sleep_detail=dict(blocker_thread_id=20, blocker_thread_name='worker',
                          root_cause=dict(status='supported', mechanism='function_load')))
    finding = dict(thread_id=10, start_ns=110_000_000, end_ns=180_000_000,
        result=dict(sleep_investigation=dict(segments=[dict(
            start_ns=110_000_000, end_ns=130_000_000,
            blocker_ranking=[dict(thread_id=20, contribution_ns=20_000_000)],
            wakeup_source_graph=dict(nodes=[dict(thread_id=20, thread_name='worker')],
                edges=[dict(wakee_tid=10, waker_tid=20, wait_state='sleep',
                            start_ns=110_000_000, end_ns=125_000_000, source_lines=[1, 2])]))])))
    return window, finding, hypothesis


def test_wake_uses_saved_source_timestamp_and_chart_origin_not_clipped_graph_end():
    window, finding, hypothesis = sample()
    before = deepcopy(finding)
    view = _marked_sleep_wakeup_chain(window, finding, hypothesis)
    edge = view['relations'][0]
    assert (edge['source_ms'], edge['target_ms']) == (30, 30)
    assert edge['source_event_id'] == 'work'
    assert edge['target_event_id'] == 'main-wait'
    assert view['start_ns'] == 100_000_000
    assert finding == before


def test_absent_source_wake_in_new_preview_never_becomes_graph_boundary_arrow():
    window, finding, hypothesis = sample()
    window['relations'] = []
    assert _marked_sleep_wakeup_chain(window, finding, hypothesis) is None


def test_waker_running_end_is_not_rebound_to_following_sleep():
    window, finding, hypothesis = sample()
    window['tracks'][1]['events'] = [
        dict(id='before-wake', name='Running', start_ms=0, end_ms=30),
        dict(id='after-wake', name='Sleep', start_ms=30, end_ms=40)]
    view = _marked_sleep_wakeup_chain(window, finding, hypothesis)
    assert view['relations'][0]['source_event_id'] == 'before-wake'


def test_waker_without_known_running_uses_observed_wake_point():
    window, finding, hypothesis = sample()
    window['tracks'][1]['events'][0]['name'] = 'Unknown'
    view = _marked_sleep_wakeup_chain(window, finding, hypothesis)
    assert view['relations'][0]['source_event_id'].startswith('sleep-wake:')


def test_missing_sampled_wait_is_separate_graph_annotation_not_fake_state():
    window, finding, hypothesis = sample()
    window['tracks'][0]['events'][0]['end_ms'] = 29.95
    view = _marked_sleep_wakeup_chain(window, finding, hypothesis)
    edge = view['relations'][0]
    target = next((track, event) for track in view['tracks'] for event in track['events']
                  if event['id'] == edge['target_event_id'])
    assert target[0]['kind'] == 'dependency'
    assert target[1]['annotation_only'] is True
    assert target[1]['end_ms'] == 30
    assert view['tracks'][0]['events'][0]['end_ms'] == 29.95


def test_d_wait_is_anchored_as_d_not_an_invented_sleep():
    window, finding, hypothesis = sample()
    window['tracks'][0]['events'][0]['name'] = 'D'
    finding['result']['sleep_investigation']['segments'][0]['wakeup_source_graph']['edges'][0]['wait_state'] = 'd'
    view = _marked_sleep_wakeup_chain(window, finding, hypothesis)
    assert view['relations'][0]['target_event_id'] == 'main-wait'
    assert not any(t['kind'] == 'dependency' for t in view['tracks'])


def test_blocker_marks_only_native_contribution_intervals():
    window, finding, hypothesis = sample()
    window['tracks'][1]['events'] = [
        dict(id='within', name='Runnable', start_ms=10, end_ms=20),
        dict(id='outside', name='Runnable', start_ms=21, end_ms=29),
        dict(id='wake-running', name='Running', start_ms=30, end_ms=40)]
    hypothesis['sleep_detail']['root_cause']['mechanism'] = 'cpu_scheduling_delay'
    finding['result']['sleep_investigation']['top_blocker'] = dict(thread_id=20,
        intervals=[dict(start_ns=110_000_000, end_ns=115_000_000)])
    view = _marked_sleep_wakeup_chain(window, finding, hypothesis)
    marked = {row['id'] for row in view['evidence_events']}
    assert 'within' in marked
    assert 'outside' not in marked
    assert next(row for row in view['evidence_events'] if row['id']=='within')['ranges'] == [
        dict(start_ms=10, end_ms=15)]
    assert view['event_count'] == sum(len(t['events']) for t in view['tracks'])


def test_widened_window_offsets_saved_evidence_subranges():
    from perfsage.vnext.window_preview import project_window_preview
    window, _, _ = sample()
    window['evidence_events'] = [dict(id='main-wait', ranges=[dict(start_ms=10, end_ms=15)])]
    original = deepcopy(window)
    row = dict(window=dict(start_ms=90, end_ms=200))
    expanded = project_window_preview(row, window)
    assert expanded['evidence_events'][0]['ranges'] == [dict(start_ms=20, end_ms=25)]
    assert window == original


def selected_blocking_preview():
    window, finding, hypothesis = sample()
    window.update(source_id='A', context_kind='requested_window_raw_facts',
        main_thread_key='10', preview_selection=dict(schema='native-preview-selection/1',
            source_id='A', authoritative=True, fixed_thread_ids=[10],
            causal_thread_ids=[20], relation_ids=['wake']))
    window['relations'][0].update(id='wake', source_id='A')
    finding['source_id']='A'
    hypothesis['sleep_detail']['root_cause']['mechanism']='priority_inversion'
    return window, finding, hypothesis


def test_selected_blocking_cause_marks_its_saved_wakeup_relation():
    from perfsage.vnext.native_preview_projection import mark_raw_preview, bind_raw_cause_refs
    window, finding, hypothesis = selected_blocking_preview()
    before=deepcopy((window,finding,hypothesis))
    cause=dict(rank=1, root_cause='com.baidu.tieba被CookieMonsterCl阻塞，优先级反转',
               state_hypothesis=hypothesis)
    bound=bind_raw_cause_refs(window,finding,cause)
    assert [ref['id'] for ref in bound['trace_relation_refs']]==['wake']
    marked=mark_raw_preview(window,finding,hypothesis,[dict(bound,rank=2)])
    assert marked['evidence_causes']==[dict(rank=2,title=cause['root_cause'])]
    assert [(mark['id'],mark['rank']) for mark in marked['evidence_relation_marks']]==[('wake',2)]
    assert marked['tracks']==window['tracks'] and marked['relations']==window['relations']
    assert (window,finding,hypothesis)==before


def test_blocking_cause_cannot_mark_unselected_or_foreign_wakeup():
    from perfsage.vnext.native_preview_projection import mark_raw_preview
    for invalid in ('unselected','foreign','missing_graph','unsupported'):
        window,finding,hypothesis=selected_blocking_preview()
        if invalid=='unselected':window['preview_selection']['relation_ids']=[]
        if invalid=='foreign':window['relations'][0]['source_id']='B'
        if invalid=='missing_graph':finding['result']={}
        if invalid=='unsupported':hypothesis['status']='unknown'
        marked=mark_raw_preview(window,finding,hypothesis,[dict(rank=1,
            root_cause='阻塞',state_hypothesis=hypothesis)])
        assert not marked.get('evidence_relation_marks'),invalid
        assert marked['evidence_causes'][0]['unlocated'],invalid


def test_blocking_cause_marks_each_recorded_hop_in_its_wakeup_chain():
    from perfsage.vnext.native_preview_projection import mark_raw_preview
    window,finding,hypothesis=selected_blocking_preview()
    window['preview_selection'].update(causal_thread_ids=[20,30],relation_ids=['wake','upstream'])
    window['tracks'].append(dict(thread_key='30',thread_name='relay',kind='state',events=[
        dict(id='relay-wait',name='Sleep',start_ms=10,end_ms=20),
        dict(id='relay-work',name='Running',start_ms=20,end_ms=40)]))
    window['relations'][0]['source_thread']='30'
    window['relations'].append(dict(id='upstream',source_id='A',kind='wakeup',
        source_thread='20',target_thread='30',source_ms=20,target_ms=20,source_lines=[3,4]))
    graph=finding['result']['sleep_investigation']['segments'][0]['wakeup_source_graph']
    graph['edges'][0]['waker_tid']=30
    graph['edges'].append(dict(wakee_tid=30,waker_tid=20,wait_state='sleep',
        start_ns=110_000_000,end_ns=120_000_000,source_lines=[3,4]))
    marked=mark_raw_preview(window,finding,hypothesis,[dict(rank=1,
        root_cause='阻塞',state_hypothesis=hypothesis)])
    assert {mark['id'] for mark in marked['evidence_relation_marks']}=={'wake','upstream'}
    assert not marked['evidence_causes'][0].get('unlocated')
    assert marked['tracks']==window['tracks']
