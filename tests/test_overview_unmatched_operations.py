"""Overview preserves detected frames with no saved operation association."""
from copy import deepcopy

import pytest

from perfsage.vnext.report_operation_statistics import overview_distribution,project


def saved():
    frame=dict(source_id='t',thread_id=7,start_ns=10,end_ns=20,detection_state=1)
    return dict(sources=[dict(source_id='t',side='target',frame_applications=['app'],test_case_name='case'),
                         dict(source_id='b',side='baseline',frame_applications=['app'],test_case_name='case')],
        findings=[],operation_frame_inventory=dict(operations=[],unassigned_frame_observations=[frame]),
        operation_frame_observations=dict(rows=[dict(frame,side='target',scope={},
            operation_alignment=dict(status='unmatched',reason='frame_crosses_operation_boundary'))]))


def test_unmatched_saved_frames_are_deduplicated_and_keep_both_sides():
    result=saved();rows=result['operation_frame_inventory']['unassigned_frame_observations']
    rows.extend([dict(rows[0]),dict(rows[0],source_id='b')])
    before=deepcopy(result)
    assert overview_distribution(result,[])==[dict(app_name='app',test_scene_name='case',
        operation_ordinal=None,operation_name='未匹配到操作',operation_alignment='unmatched',
        target_count=1,baseline_count=1)]
    assert result==before


def test_unknown_normal_and_missing_states_do_not_become_janks():
    result=saved();result['operation_frame_observations']['rows']=[]
    base=result['operation_frame_inventory']['unassigned_frame_observations'][0]
    result['operation_frame_inventory']['unassigned_frame_observations']=[
        dict(base,detection_state=state) for state in (-1,0,None)]
    assert overview_distribution(result,[])==[]


def test_known_case_kept_and_ambiguous_application_not_guessed():
    result=saved();result['sources'][0]['frame_applications']=['app','other']
    row=overview_distribution(result,[])[0]
    assert row['app_name']=='未知应用' and row['test_scene_name']=='case'
    assert row['target_count']==1 and row['baseline_count'] is None


def test_timeline_only_unmatched_frame_does_not_need_inventory_detail():
    result=saved();result['operation_frame_inventory']['unassigned_frame_observations']=[]
    assert overview_distribution(result,[])[0]['target_count']==1


@pytest.mark.parametrize('mutation',['matched','boundary','clock','ambiguous'])
def test_production_native_unmatched_frames_reach_overview(tmp_path,mutation):
    from test_native_operation_binding import source,operation,execute
    desc,stamp=source(tmp_path,'a',clock=mutation!='clock')
    row=operation(desc,stamp,source_id='a');operations=[row]
    if mutation=='boundary':row['end_us']=stamp+50000
    if mutation=='ambiguous':operations.append(dict(row,operation_name='another'))
    result=execute(tmp_path,[desc],operations)['analysis']
    before=deepcopy(result)
    distribution=overview_distribution(result,project(result))
    assert sum(row['target_count'] or 0 for row in distribution)==1
    unmatched=[row for row in distribution if row.get('operation_alignment')=='unmatched']
    assert len(unmatched)==(0 if mutation=='matched' else 1)
    if unmatched:assert unmatched[0]['test_scene_name']=='播放'
    assert result==before


def test_report_rendering_wires_unmatched_rows(monkeypatch):
    from perfsage.reporting import ReportRenderer
    from perfsage.vnext.report import _render_projected
    from test_operation_target_jank_filter import saved_result
    result=saved_result();result.update(saved())
    data=dict(overview={},frame=dict(items=[]))
    monkeypatch.setattr(ReportRenderer,'chunks',lambda *args,**kwargs:iter(['rendered']))
    assert list(_render_projected(data,result,None))==['rendered']
    assert data['overview']['operation_distribution'][0]['operation_name']=='未匹配到操作'
    assert data['application_operation_comparison']==[]
