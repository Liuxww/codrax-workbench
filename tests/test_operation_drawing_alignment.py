"""Exercise the same native operation clock through both report consumers."""
import pytest

from perfsage import native_unit
from perfsage.vnext.frame_card_records import prepare
from perfsage.vnext.operation_count_projection import operation_comparison
from perfsage.vnext.operation_behavior_report import drawing_observations, render_behavior
from perfsage.vnext.operation_radar import align_operation_events
from perfsage.vnext.operation_summary import _prepare_operation_summary
from test_native_cleanup_matching_sync import execute, frame


@pytest.mark.parametrize('gap', [0, 1])
def test_ownership_uses_continuous_coverage_but_keeps_stages(gap):
    from test_operation_execution_flow import make_plan
    from perfsage.vnext.operation_execution_flow import review_execution_flow, limit_to_comparable_flow
    from perfsage.vnext.operation_behavior_report import target_frame_balance
    plan = make_plan()
    target = plan.rows['shared-target']
    target.update(frame_metrics=dict(vsync_id=11, root_cause='测量高负载', frame_duration_ms=0.002,
                                    frame_attribution=dict(totals_us={'load': 2})),
                  baseline=dict(vsync_id=22,frame_status='jank'))
    plan.rows['target-only-target'].update(frame_metrics=dict(vsync_id=12), comparison=dict(reference_only=True),
                                            baseline=dict(vsync_id=23,frame_status='jank'))
    def align(*args, **kwargs):
        return dict(schema='native-operation-behavior-comparison/1', alignment_basis='drawing',
                    matched_events=[], event_differences=[], captures=[],
                    segments=[dict(target=[1000,4000],baseline=[101000,104000]),
                              dict(target=[4000+gap,9000],baseline=[104000,109000])])
    flow = review_execution_flow(plan, align, high_level_behavior=True)
    scoped = limit_to_comparable_flow(plan, flow)
    assert flow['executions'][0]['comparable_counts'] == dict(target=1-gap,baseline=1)
    assert len(flow['stages']) == 2
    assert [s['counts']['target'] for s in flow['stages']] == [0,0]
    assert scoped.targets == ([] if gap else ['shared-target'])
    assert bool(scoped.candidates) == (not gap)
    balance = target_frame_balance(plan, flow)
    first, second = balance['target_frames']
    assert first['inside'] == (not gap) and first['baseline'] == 22 and first['costs'] == '负载 0.002 ms'
    # A selected reference remains a pair even outside the comparable stages.
    assert not second['inside'] and second['status'] == 'jank' and second['baseline'] == 23
    assert '双方均丢帧 2 对' in balance['text'] and '新增 0 帧' in balance['text']


def test_touching_occurrences_and_fragments_are_separate():
    from perfsage.vnext.operation_execution_flow import frame_membership_ranges
    spans = [dict(stages=[dict(windows={'s':(lo,lo+10)})]) for lo in (0,10)]
    assert frame_membership_ranges(spans)['s'] == [(0,10),(10,20)]
    assert frame_membership_ranges([dict(fragment_comparisons=spans)])['s'] == [(0,10),(10,20)]


def test_summary_keeps_saved_group_evidence_and_outside_frames(tmp_path):
    import hashlib
    import json
    row = dict(app_name='app', test_scene_name='case', atom_scene_operation='open',
               target_count=1, baseline_count=0)
    frame = dict(observation_id='outside', side='target', metric_kind='jank', start_ns=0, end_ns=10,
                 frame_metrics=dict(vsync_id=42), comparison=dict(reference_only=True, reason='仅参考'),
                 conclusions=[dict(root_group_ref='group', root_cause='wait', evidence='worker Runnable 3 ms')])
    path = tmp_path/'input.jsonl'
    data = '\n'.join(json.dumps(record) for record in [dict(operation=row), frame]).encode()
    path.write_bytes(data)
    investigation = dict(saved_input_path=str(path), saved_input_sha256=hashlib.sha256(data).hexdigest())
    row['operation_evidence'] = dict(frame_count_balance=dict(text='新增 1 帧', target_frames=[
        dict(observation_id='outside', target=42, status='unmatched', inside=False, reference=74)]))
    for source in (None, investigation):
        draft = _prepare_operation_summary(row, {}, lambda:None, has_baseline=True,
                                           investigation=source, source_inputs=None)
        entry, = draft['payload']['frame_count_balance']['target_frames']
        assert entry['reference'] == 74 and not entry['inside']
        assert entry['groups'] == ({'group':'wait'} if source else {})
        assert entry['reason'] == ('仅参考' if source else '')


def compare(lanes, *, loss=False, clipped=False):
    captures=[]
    for side in ('target','baseline'):
        captures.append(dict(side=side,source_id=side,platform=lanes[0]['platform'],
            start_ns=1_000_000_000,end_ns=10_999_999_000 if clipped else 11_000_000_000,
            operation_boundaries=dict(start_ns=1_000_000_000,end_ns=11_000_000_000),
            events=[],applications=[],unattributed=[],coverage=[],
            trace_integrity=dict(status='loss_observed' if loss else 'not_reported')))
    captures[0]['operation_alignment']=lanes
    return native_unit.execute(dict(schema='native-operation-evidence-comparison-request/1',
        operation_behavior=captures,operation_application='com.example.app'))


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
@pytest.mark.parametrize('duration,end_us,jank',[(.005,45000,0),(.080,120000,1)])
def test_short_window_keeps_one_stage_per_side(tmp_path,platform,duration,end_us,jank):
    family='harmony' if platform=='harmony' else 'aosp'
    out=execute(tmp_path,[frame(1,1.04,duration,platform=family)],
        [frame(2,1.05,.005,platform=family)],selected_platform=platform,
        windowed=True,frame_cards=True,application_name='com.example.app',
        operation_windows=[(1,1000000,1300000)])
    match=out['analysis']['comparison_contract']['frame_matching']
    span,=match['drawing_stages']
    lane,=match['operation_alignment']
    assert span['signal']=='window'
    assert span['target']==[[0,end_us,0,0,False]]
    assert span['baseline']==[[0,55000,0,0,False]]
    assert lane['target']['stages']==[[0,end_us,0,0,False,1,jank]]
    assert lane['baseline']['stages']==[[0,55000,0,0,False,1,0]]


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
@pytest.mark.parametrize('case',['normal','baseline_jank','onset','tail','missing','neither','other_app'])
def test_operation_alignment_without_target_jank(tmp_path,platform,case):
    family='harmony' if platform=='harmony' else 'aosp'
    def frames(target):
        start=6.1 if target and case=='onset' else 1.1
        rows=[frame(i+(1000 if target else 3000),at,.004,platform=family) for i,at in enumerate((.9,11.4))]
        if case=='neither' or (case=='missing' and target):return rows
        rows.extend(frame(200+i,start+.03*i,
                          .067 if not target and case=='baseline_jank' and i==119 else .005,platform=family)
                    for i in range(120))
        if case=='tail' and target:
            rows.extend(frame(500+i,5.1+.025*i,.004,platform=family) for i in range(110))
        if case=='other_app':
            rows.extend(frame(800+i,start+.04*i,.005,tid=400,name='unrelated.app',platform=family)
                        for i in range(90))
        return rows
    out=execute(tmp_path,frames(True),frames(False),frame_cards=True,selected_platform=platform,
                application_name='com.example.app',operation_windows=[(1,1000000,11000000)])
    match=out['analysis']['comparison_contract']['frame_matching']
    assert not match['rows']
    cards=prepare(out,dict(run_id='matching-sync'))['analysis']
    lanes=cards['operation_alignment']
    assert lanes==match['operation_alignment']
    if case in ('missing','neither'):
        assert not any('onset_delta_ns' in lane for lane in lanes)
        assert any(lane.get('target',{}).get('frames')==0 for lane in lanes)
        assert not compare(lanes)['segments']
        return
    lane,=lanes
    assert lane['onset_delta_ns']==(5_000_000_000 if case=='onset' else 0)
    assert lane['target']['thread_id']==100
    assert [s[:5] for s in lane['target']['stages']]==match['drawing_stages'][0]['target']
    assert sum(s[6] for s in lane['baseline']['stages'])==int(case=='baseline_jank')
    comparison=compare(lanes,clipped=True)
    assert comparison['alignment_basis']=='drawing'
    assert comparison['segments'][0]['target'][0]==lane['target']['first_ns']
    assert not compare(lanes,loss=True)['segments']
    if case=='tail':
        assert lane['target']['missing']
        assert comparison['segments'][-1]['target'][1]<=5_100_000_000
    if case=='normal':
        assert operation_comparison([],0,0,alignment=lanes)['rows']==[]
        assert '120 帧' in next(iter(drawing_observations(lanes)))
        unrelated=dict(lane,target=dict(lane['target'],source_id='other-source'))
        assert not compare([unrelated])['segments']
        assert not compare([lane,lane])['segments']


def test_saved_drawing_alignment_remains_reviewable_without_a_comparison_row(tmp_path):
    from types import SimpleNamespace
    from perfsage.vnext.operation_execution_flow import review_execution_flow
    def rows(start,base):
        return [frame(base+i,stamp,.004) for i,stamp in enumerate(
            [.9]+[start+.03*i for i in range(120)]+[11.4])]
    result=execute(tmp_path,rows(6.1,200),rows(1.1,400),frame_cards=True,selected_platform='aosp',
                   application_name='com.example.app',operation_windows=[(1,1000000,11000000)])
    cards=prepare(result,dict(run_id='matching-sync'))['analysis']
    lanes=cards['operation_alignment']
    assert not operation_comparison([],0,0,alignment=lanes)['rows']
    # Explicit review of saved drawing evidence is independent of automatic jank summaries.
    row={key:lanes[0][key] for key in ('app_name','test_scene_name','atom_scene_operation')}
    row.update(operation_alignment=lanes,drawing_observations=list(drawing_observations(lanes)),
               target_count=0,baseline_count=0,frame_count_delta=0)
    row.update(operation_id='open',count_comparison_available=True)
    sources={s['source_id']:dict(s,test_case_name='case',test_case_execution_id='A',data_directory=s['side'])
             for s in cards['sources']}
    scopes=[dict(source_id=sid,side=s['side'],test_case_name='case',test_case_execution_id='A',
                 operation_name='open',operation_index=1,time_domain='trace',start_us=1000000,end_us=11000000)
            for sid,s in sources.items()]
    plan=SimpleNamespace(operation=row,sources=sources,rows={},targets=[],candidates={},reviews={},operation_scopes=scopes)
    def align(target,baseline,bounds,*,operation_boundaries):
        receipts={(sid,a,b):dict(start_ns=a,end_ns=b,platform='aosp',events=[],applications=[],
                                  coverage=[],unattributed=[],trace_integrity={}) for sid,(a,b) in bounds.items()}
        return align_operation_events(plan,target,baseline,bounds,row['app_name'],lambda:None,
            operation_boundaries=operation_boundaries,behavior=True,behavior_receipts=receipts,
            operation_alignment=row['operation_alignment'])
    flow=review_execution_flow(plan,align,high_level_behavior=True)
    assert flow['stages'][0]['target'][0]==6_100_000_000
    assert flow['stages'][0]['baseline'][0]==1_100_000_000
    assert '可比区间' in ''.join(render_behavior(flow['executions']))
    row['operation_evidence']=dict(execution_flow=flow)
    draft=_prepare_operation_summary(row,{},lambda:None,has_baseline=True,investigation=None,source_inputs=None)
    observation,=[f for f in draft['payload']['facts'].values() if f.get('drawing_observation')]
    assert '+5000.0 ms' in observation['drawing_observation']
    assert set(observation['allowed_claims'])=={'measurement','behavior'}
