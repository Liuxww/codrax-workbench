"""Reviewed display deltas must never hide another display/business change."""
from copy import deepcopy

import pytest

from perfsage.vnext.legacy_report_adapter import adapt
from report_compatibility_contract import (historical_report_view,assert_original_cause,
    current_original_cause,UNRESOLVED_EVIDENCE,EVIDENCE_LOCATIONS)
from test_report_adapter_contracts import input_cases,saved_frame_projector,saved_explanation_fixture,digest


@pytest.mark.parametrize('change',['missing','non_null','wrong_type'])
def test_current_metadata_must_match_before_historical_comparison(change):
    report=adapt({})
    if change=='missing':del report['report_layout']['overview_conclusion_basis']
    else:report['report_layout']['overview_conclusion_basis']='displayed_first_conclusion' if change=='non_null' else False
    with pytest.raises(AssertionError):historical_report_view(report)


@pytest.mark.parametrize('change',['count','root','order','duration','unknown_field'])
def test_full_historical_hash_detects_unreviewed_changes(change):
    value=input_cases()['formal']
    report=adapt(value,frame_projector=saved_frame_projector('formal'))
    if change=='count':report['progressive_diagnosis']['summary']['target_jank_count']+=1
    elif change=='root':report['frame']['items'][0]['target']['root_cause']='changed cause'
    elif change=='order':report['frame']['items'].reverse()
    elif change=='duration':report['frame']['items'][0]['target']['frame_duration_ms']+=1
    else:report['report_layout']['unreviewed_field']=None
    expected=saved_explanation_fixture()['provenance']['original_report_hashes']['formal']
    assert digest(historical_report_view(report,case='formal'))!=expected


@pytest.mark.parametrize('location',['issue','root'])
@pytest.mark.parametrize('change',['missing','nonempty','wrong_type'])
@pytest.mark.parametrize('case',['formal','comparison','startup','mixed'])
def test_paused_action_exception_checks_only_exact_empty_fixture_fields(location,change,case):
    report=adapt(input_cases()[case],frame_projector=saved_frame_projector(case))
    row=(report['progressive_diagnosis']['issue_cases'][0] if location=='issue' else
         report['progressive_diagnosis']['scope_views']['root_cause'][0])
    if change=='missing':del row['action']
    else:row['action']='unexpected advice' if change=='nonempty' else None
    with pytest.raises((AssertionError,KeyError)):
        historical_report_view(report,case=case)


@pytest.mark.parametrize('case', ['provisional','formal','comparison'])
@pytest.mark.parametrize('change',['old_empty','other_text','rank','rank_type','root','status','missing'])
def test_exact_evidence_delta_does_not_hide_other_cause_changes(case,change):
    old=saved_explanation_fixture()['cases'][case]['frame_items'][1]['target']['analysis_results'][0]
    current=current_original_cause(case,1,0,old)
    if change=='old_empty':current['evidence']=''
    elif change=='other_text':current['evidence']=UNRESOLVED_EVIDENCE+'changed'
    elif change=='rank':current['rank']+=1
    elif change=='rank_type':current['rank']=float(current['rank'])
    elif change=='root':current['root_cause']='changed'
    elif change=='status':
        # The historical fixtures may not contain status; root_cause_id is
        # always part of their original classification contract.
        current['root_cause_id']='function_load'
    else:del current['evidence']
    with pytest.raises(AssertionError):assert_original_cause(case,1,0,old,current)


def test_no_evidence_exception_outside_the_three_audited_locations():
    old=dict(root_cause_id='unknown',evidence='',rank=1)
    for case,index,cause in [('single',1,0),('provisional',0,0),('formal',1,1)]:
        assert current_original_cause(case,index,cause,old)==old
        with pytest.raises(AssertionError):
            assert_original_cause(case,index,cause,old,dict(old,evidence=UNRESOLVED_EVIDENCE))
    assert len(EVIDENCE_LOCATIONS)==3


def test_historical_view_does_not_change_current_display_or_input():
    result=input_cases()['single'];before=deepcopy(result)
    report=adapt(result,frame_projector=saved_frame_projector('single'));current=deepcopy(report)
    historical_report_view(report)
    assert report==current and result==before


def test_explicit_current_overview_basis_is_still_displayed():
    result=input_cases()['single'];result['overview_conclusion_basis']='displayed_first_conclusion'
    assert adapt(result)['report_layout']['overview_conclusion_basis']=='displayed_first_conclusion'
