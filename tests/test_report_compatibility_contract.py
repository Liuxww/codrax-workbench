"""Original cause fields remain protected across reviewed display changes."""

import pytest

from perfsage.vnext.legacy_report_adapter import adapt
from report_compatibility_contract import (assert_original_cause,
    current_original_cause,UNRESOLVED_EVIDENCE,EVIDENCE_LOCATIONS)
from test_report_adapter_contracts import input_cases,saved_explanation_fixture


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


def test_explicit_current_overview_basis_is_still_displayed():
    result=input_cases()['single'];result['overview_conclusion_basis']='displayed_first_conclusion'
    assert adapt(result)['report_layout']['overview_conclusion_basis']=='displayed_first_conclusion'
