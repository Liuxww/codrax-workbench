"""Saved desktop status is visible without rerunning matching or inventing failure."""
from copy import deepcopy
import pytest
from test_native_startup_report_contract import saved_result
from perfsage.startup_native_report import project
from perfsage.startup_report import association_label,render_startup_report


@pytest.mark.parametrize('status,method,text',[
    ('matched','explicit_bundle','已关联（明确标识）'),
    ('matched','unique_temporal_candidate','已关联（同时间轴唯一候选，兜底）'),
    ('ambiguous','none','关联待确认（多个候选）'),
    ('unmatched','none','未关联'),
    ('unresolved_bundle_identity','none','关联待确认（缺少目标应用标识）'),
])
def test_nested_saved_desktop_facts_reach_overview_and_details(status,method,text):
    result=saved_result()
    observation=result['startups'][0]['observation']
    observation.update(desktop_association=dict(status=status,method=method),desktop_platform='harmony',
        desktop_application_process_id=21,desktop_click_thread_id=22)
    # Keep the saved finding's exact observation identity consistent.
    result['findings'][0]['scope_identity']['observation']=deepcopy(observation)
    before=deepcopy(result)
    row=project(result)['startups'][0]
    assert row['desktop_application_process_id']==21
    assert row['desktop_click_thread_id']==22
    assert row['desktop_association']==observation['desktop_association']
    html=render_startup_report(result)
    assert html.count('桌面点击关联：'+text)>=2
    if status=='matched':assert '桌面点击已关联，响应终点未观测' in html
    if status=='unmatched':assert '桌面点击未关联，无法确定响应阶段' in html
    assert result==before


def test_absent_saved_status_is_not_reported_as_a_failed_match():
    result=saved_result();html=render_startup_report(result)
    assert '桌面点击关联：记录未提供，无法判断是否关联成功' in html
    assert '桌面点击关联：未关联' not in html


def test_guest_title_uses_task_selection_when_desktop_is_unmatched():
    from perfsage.vnext.native_result_projection import mode_result
    result=saved_result()
    row=result['startups'][0]
    row['startup_platform']='aosp'
    row['application_environment']='unknown'
    row['observation']['desktop_association']=dict(status='unmatched',method='none',
        desktop_clicks_observed=1,candidate_clicks=0)
    result['findings'][0]['scope_identity']['observation']=deepcopy(row['observation'])
    result.update(status='PASS',execution_summary=dict(startup_count=1,finding_count=1,cache_hits=0))
    selected=mode_result(result,{'config':{'frame_platform':'guest'}},'startup')
    html=render_startup_report(selected)
    assert 'brand-subtitle">卓易通应用启动分析' in html
    assert 'Trace 中桌面点击 1 条，当前应用候选 0 条' in html
    assert '桌面点击关联：未关联' in html
    assert 'brand-subtitle">Android 启动分析' in render_startup_report(result)


def test_explicit_envelope_status_is_not_overwritten_by_nested_facts():
    result=saved_result();row=result['startups'][0]
    row['desktop_association']=dict(status='ambiguous',method='none')
    row['observation']['desktop_association']=dict(status='matched',method='explicit_bundle')
    assert '关联待确认' in association_label(project(result)['startups'][0])
