"""Overview membership follows the visible frame head, never evidence admission."""
from perfsage.vnext.problem_overview import aggregate
from perfsage.vnext.external_report import _frame_summary


def test_visible_difference_head_overrides_target_and_stale_summary():
    frame=dict(frame_key='one',baseline_match=dict(matched=True),conclusion_mode='difference',
        difference_results=[dict(root_cause='差异原因待确认',root_cause_id='unknown')],
        target=dict(analysis_results=[dict(root_cause='目标执行负载',root_cause_id='function_load')],
            displayed_primary_problem=dict(label='过期结论',key='old',impact_ns=None,
                spans=[],exact_attribution=False,mechanism='unknown',evidence='')))
    finding=dict(observation_id='one',count=3,scope={})
    for page in (frame,_frame_summary(frame)):
        core,distribution=aggregate([page],{'one':finding},3,displayed_first=True,complete_counts=True)
        assert [(row['root_cause'],row['affected_frames']) for row in core]==[('差异原因待确认',3)]
        assert distribution[0]['root_cause']=='差异原因待确认'


def test_unsupported_visible_head_is_not_reclassified_as_unresolved():
    frame=dict(frame_key='one',target=dict(analysis_results=[dict(root_cause='已显示的具体原因',
        root_cause_id='function_load',status='insufficient')],problem_causes=[]))
    core,_=aggregate([frame],{'one':dict(observation_id='one',count=1)},1,
        displayed_first=True,complete_counts=True)
    assert core[0]['root_cause']=='已显示的具体原因'


def test_missing_head_and_explicit_unresolved_share_one_filter_bucket():
    frames=[dict(frame_key='empty',target={}),dict(frame_key='named',target=dict(
        analysis_results=[dict(root_cause='原因待确认',root_cause_id='unknown')]))]
    findings={key:dict(observation_id=key,count=1) for key in ('empty','named')}
    core,_=aggregate(frames,findings,2,displayed_first=True,complete_counts=True)
    assert len(core)==1 and core[0]['affected_frames']==2
