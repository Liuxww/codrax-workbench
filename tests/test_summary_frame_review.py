"""Review projection invalidates pair displays, not saved native decisions."""
import copy
import json
from pathlib import Path
import re

import pytest

from perfsage.vnext.summary_frame_review import project_reviewed_frames


def sample(decision='no_correspondence'):
    card=dict(frame_key='target-alias',app_name='app',test_scene_name='case',atom_scene_operation='open',
        target=dict(analysis_results=[dict(root_cause='native target')]),
        baseline=dict(observation_id='baseline-alias',analysis_results=[dict(root_cause='native baseline')]),
        baseline_match=dict(matched=True,score=.99),conclusion_mode='difference',
        difference_results=[dict(root_cause='OLD PAIR')],difference_investigation=dict(status='supported'),
        key_evidence=[dict(root_cause='native target',functions=[1],comparison_tables=[dict(title='old pair')])],
        work_measurement_comparison=dict(old=True),
        trace_evidence=dict(target=dict(tracks=[]),baseline=dict(tracks=[])))
    target=dict(observation_id='target',report_frame_keys=['target','target-alias'])
    baseline=dict(observation_id='baseline',report_frame_keys=['baseline','baseline-alias'])
    review=dict(target_observation_id='target',decision=decision,reason='saved review',
        candidate_observation_id='baseline' if decision in ('retain','reference_only') else '')
    result=dict(method='standard_request',target_frame=target,matching_review=review,
        baseline_frames=[baseline] if decision in ('retain','reference_only') else [])
    operation=dict(app_name='app',test_scene_name='case',atom_scene_operation='open',
        frame_count_delta=10,agent_analysis=dict(frame_comparisons=[result]))
    return dict(overview=dict(operation_comparison=dict(rows=[operation])),frame=dict(items=[card]))


def test_raw_and_displayed_package_share_only_their_own_frame_review():
    from perfsage.vnext.summary_frame_review import review_index
    data=sample()
    op,=data['overview']['operation_comparison']['rows']
    op.update(app_name='org.example.package',app_aliases=['example.package'])
    reviews=review_index(data['overview'])
    assert reviews['target-alias','example.package','case','open'] is reviews['target-alias','org.example.package','case','open']
    assert ('target-alias','example.package','other','open') not in reviews
    assert ('target-alias','net.example.package','case','open') not in reviews


@pytest.mark.parametrize('decision',['retain','reference_only','insufficient','target_only'])
def test_skipped_model_review_preserves_all_native_pair_fields(decision):
    data=sample(decision)
    frame=data['frame']['items'][0]
    original=copy.deepcopy(frame)
    saved=data['overview']['operation_comparison']['rows'][0]['agent_analysis']['frame_comparisons'][0]
    saved['matching_review']['review_origin']='native_saved'
    projected=list(project_reviewed_frames(data)['frame']['items'])[0]
    assert projected==dict(original,matching_review=saved['matching_review'])
    assert frame==original


def test_operation_behavior_rejection_survives_saved_review():
    data=sample('retain')
    frame=data['frame']['items'][0]
    frame['baseline']=None
    frame['baseline_match']=dict(matched=False,reason='目标低绘制阶段缺少对应基线',
                                 operation_behavior=dict(start_us=2000000,end_us=5000000,
                                                         other_start_us=0,other_end_us=7000000))
    projected,=project_reviewed_frames(data)['frame']['items']
    assert projected['baseline_match']==frame['baseline_match']
    assert projected['baseline'] is None


def test_ordinary_trace_frame_results_use_the_same_identity_projection():
    data=sample('reference_only')
    group=data['overview'].pop('operation_comparison')['rows'][0]
    group['agent_analysis']['frame_comparisons'][0]['matching_review']['review_origin']='native_saved'
    data['overview']['trace_frame_analysis']=dict(groups=[group])
    original=copy.deepcopy(data['frame']['items'][0])
    projected=list(project_reviewed_frames(data)['frame']['items'])[0]
    assert projected==dict(original,matching_review=group['agent_analysis']['frame_comparisons'][0]['matching_review'])


@pytest.mark.parametrize('decision',['no_correspondence','insufficient','reference_only'])
def test_review_keeps_saved_pair_and_results_without_mutating_native_data(decision):
    data=sample(decision);original=copy.deepcopy(data)
    projected=project_reviewed_frames(data)
    card=projected['frame']['items'][0]
    assert data==original
    assert projected['overview']==data['overview']
    assert card['target']==data['frame']['items'][0]['target']
    assert card['baseline_match']['matched']
    assert card['matching_review']['decision']=='retain'
    assert card['matching_review']['original_decision']==decision
    for field in ('baseline','difference_results','difference_investigation','conclusion_mode',
                  'work_measurement_comparison','key_evidence'):
        assert card[field]==original['frame']['items'][0][field]
    assert card['trace_evidence']['baseline']==data['frame']['items'][0]['trace_evidence']['baseline']
    # Streaming renderer encoding must use the reviewed row, not the list facade.
    from perfsage.vnext.external_rows import encode_rows
    encoded=''.join(encode_rows(projected,json.JSONEncoder(ensure_ascii=False)))
    assert json.loads(encoded)['frame']['items'][0]==card


def test_review_never_replaces_native_baseline_or_borrows_another_operation():
    data=sample('reference_only')
    result=data['overview']['operation_comparison']['rows'][0]['agent_analysis']['frame_comparisons'][0]
    result['baseline_frames'][0]['report_frame_keys']=['new-baseline']
    assert project_reviewed_frames(data)['frame']['items'][0]==data['frame']['items'][0]
    data=sample()
    data['frame']['items'][0]['atom_scene_operation']='different operation'
    assert project_reviewed_frames(data)['frame']['items'][0]==data['frame']['items'][0]


def test_retained_match_keeps_original_pair_and_conflicting_reviews_do_not_choose():
    data=sample('retain')
    card=project_reviewed_frames(data)['frame']['items'][0]
    assert card['difference_results']==[dict(root_cause='OLD PAIR')]
    assert card['baseline_match']['matched']
    data=sample()
    results=data['overview']['operation_comparison']['rows'][0]['agent_analysis']['frame_comparisons']
    second=copy.deepcopy(results[0]);second['matching_review']['decision']='insufficient';results.append(second)
    assert project_reviewed_frames(data)['frame']['items'][0]==data['frame']['items'][0]


@pytest.mark.parametrize('basis,ids,states,keeps_original',[
    ('retain',[12],[1],True),
    ('retain',[32],[0],False),
    ('comparable_group',[33,34],[0,0],False),
    ('shared_points',[35],[0],False),
])
def test_operation_review_updates_public_match_and_drops_stale_pair_evidence(basis,ids,states,keeps_original):
    data=sample('retain')
    card=data['frame']['items'][0]
    card['baseline'].update(vsync_id=12,thread_id=9,start_ns=100,end_ns=200)
    operation=data['overview']['operation_comparison']['rows'][0]
    operation['operation_evidence']=dict(
        comparison_ledger=dict(frame_cpu=[dict(identity=card['frame_key'],basis=basis,
            candidates=ids,baseline_states=states,candidate_scheduler_ranges_ns={'running_ns':[3,9]})]),
        frame_review_snapshot=dict(rows=[dict(side='target',observation_id=card['frame_key'],
            admitted=[dict(frame_id=frame_id,thread_id=9,start_ns=110,end_ns=120+i)
                      for i,frame_id in enumerate(ids)])]))
    original=copy.deepcopy(data)
    projected=project_reviewed_frames(data)
    shown=projected['frame']['items'][0]
    matched=basis!='shared_points'
    assert projected['frame']['operation_matching_applied']
    assert shown['baseline_match']['matched']==matched
    assert 'reference_only' not in shown['baseline_match']
    assert [c['frame_id'] for c in shown['operation_frame_match']['candidates']]==(ids if matched else [])
    assert shown['target']==original['frame']['items'][0]['target']
    assert shown['baseline']==(card['baseline'] if keeps_original else None)
    assert bool(shown['difference_results'])==keeps_original
    assert ('baseline' in shown['trace_evidence'])==keeps_original
    if basis=='comparable_group':
        assert shown['operation_frame_match']['panel']==dict(frame_display_name='33、34',
            frame_status='normal',duration_range_ns=[10,11],scheduler_ranges_ns={'running_ns':[3,9]},
            scheduler_range_thread_id=9)
    assert data==original


def test_common_report_adapter_applies_review_and_keeps_input_immutable(monkeypatch):
    from perfsage.reporting import ReportRenderer
    from perfsage.vnext.report import _render_projected
    data=sample();original=copy.deepcopy(data)
    def chunks(self, report, **kwargs):
        assert report['frame']['items'][0]['baseline']['observation_id']=='baseline-alias'
        assert report['frame']['items'][0]['difference_results']==original['frame']['items'][0]['difference_results']
        assert report['overview']==original['overview']
        yield 'reviewed report'
    monkeypatch.setattr(ReportRenderer,'chunks',chunks)
    assert ''.join(_render_projected(data,{},None))=='reviewed report'
    assert data==original


def test_real_report_payload_uses_reviewed_card(tmp_path):
    from perfsage.vnext.report import _render_projected
    data=json.loads((Path(__file__).resolve().parents[1]/'sample_report_data.json').read_text('utf8'))
    card=data['frame']['items'][0]
    card.update(conclusion_mode='difference',difference_results=[dict(root_cause='OLD_PAIR_SENTINEL')])
    target=dict(observation_id=card['frame_key'])
    result=dict(method='standard_request',target_frame=target,baseline_frames=[],
        matching_review=dict(target_observation_id=card['frame_key'],decision='insufficient',
            candidate_observation_id='',reason='复核未确认'))
    operation={k:card.get(k) for k in ('app_name','test_scene_name','atom_scene_operation')}
    operation.update(target_count=1,baseline_count=1,frame_count_delta=0,
        agent_analysis=dict(status='succeeded',frame_comparisons=[result]))
    data['overview']['operation_comparison']=dict(rows=[operation])
    original=copy.deepcopy(data)
    html=''.join(_render_projected(data,{},None,scratch_dir=tmp_path))
    payload=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S)[1])
    shown=payload['frame']['items'][0]
    assert shown['difference_results']==card['difference_results']
    assert shown['baseline']==card['baseline']
    assert shown['matching_review']['decision']=='retain'
    assert 'OLD_PAIR_SENTINEL' in html
    assert '已匹配基线' in html
    assert '含同操作参考' not in html
    assert data==original


def test_only_originally_unmatched_frame_stays_single():
    data=sample('insufficient');data['frame']['items'][0]['baseline']=None
    card=project_reviewed_frames(data)['frame']['items'][0]
    assert card['baseline'] is None
    assert 'reference_only' not in card['baseline_match']
    assert card['difference_results']==[]
