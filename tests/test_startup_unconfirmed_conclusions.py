"""Insufficient native findings explain an empty report without changing admission."""
from copy import deepcopy
from unittest.mock import patch
from test_native_startup_report_contract import saved_result
from perfsage.startup_native_report import project
from perfsage.startup_report import render_startup_report


def unconfirmed():
    result=saved_result()
    primary=result['findings'][0]['primary_conclusion']
    primary.update(status='insufficient',impact_duration_ns=66_181_000,impact_threshold_ns=67_513_900,
        reason='measured_impact_below_frame_threshold',
        decision_audit=dict(gaps=['scheduler_state_coverage_incomplete']))
    return result


def test_saved_below_threshold_measurements_are_visible_but_never_promoted():
    result=unconfirmed();before=deepcopy(result)
    with patch('perfsage.native_unit.execute',side_effect=AssertionError('saved results only')):
        converted=project(result)['startups'][0]
        html=render_startup_report(result)
    assert not converted['startup_causes']
    assert converted['analysis_diagnostics']['status']=='insufficient'
    assert len(converted['analysis_diagnostics']['candidates'])==1
    assert html.count('根因尚未确认')>=3
    assert '以下为已测调查候选' not in html and '不计入根因统计' not in html
    assert all(text in html for text in ('66.181 ms','67.514 ms','实测影响未达到当前准入阈值','调度状态覆盖不完整'))
    assert 'data-startup-cause-title=' not in html
    assert result==before


def test_candidate_order_limit_and_missing_measurements_keep_native_semantics():
    result=unconfirmed();finding=result['findings'][0]
    finding['hypotheses']+=[dict(status='insufficient',mechanism='function_load',function='candidate '+str(i),
        reason='measurement_unavailable') for i in range(8)]
    row=project(result)['startups'][0]
    candidates=row['analysis_diagnostics']['candidates']
    assert len(candidates)==5
    assert candidates[0]['impact_duration_ns']==66_181_000
    assert [c['title'] for c in candidates[1:]]==['candidate '+str(i)+'高负载' for i in range(4)]
    assert all(c['impact_duration_ns'] is None for c in candidates[1:])
    html=render_startup_report(result)
    assert '未量化' in html
    assert 'candidate 4高负载' not in html


def test_supported_primary_keeps_the_existing_confirmed_report():
    result=saved_result()
    assert project(result)['startups'][0]['analysis_diagnostics']['status']=='supported'
    assert '根因尚未确认' not in render_startup_report(result)


def test_missing_saved_findings_explains_unavailable_record_without_fabrication():
    result=saved_result();result['findings']=[]
    row=project(result)['startups'][0]
    assert row['analysis_diagnostics']==dict(status='unavailable',candidates=[],unresolved=[])
    html=render_startup_report(result)
    assert '根因尚未确认' in html and '记录未提供可展示的调查候选' not in html
    assert 'data-startup-cause-title=' not in html
