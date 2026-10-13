from copy import deepcopy
import pytest
from perfsage.vnext.population_evidence import PopulationEvidence
from perfsage.vnext.engine import _validate_population_findings,_group_validated_findings
from perfsage.vnext.application_scope import build_resource_lenses
from perfsage.vnext.behavior_patterns import retrieve
from test_report_adapter_contracts import input_cases


def test_views_restore_full_facts_and_keep_header_updates(tmp_path):
    row={'observation_id':'same','result':{'states_ns':{'running':5},'frame_trace_window':{'tracks':[{'name':'original'}]}}}
    before=deepcopy(row)
    with PopulationEvidence(tmp_path) as storage:
        first=storage.add(row);second=storage.add(row)
        assert 'frame_trace_window' not in first['result']
        first['cross_frame_pattern_ids']=['one']
        restored=list(storage.iter_expanded())
        assert restored==[dict(before,cross_frame_pattern_ids=['one']),before]
        restored[0]['result']['frame_trace_window']['tracks'][0]['name']='changed'
        assert list(storage.iter_expanded())[0]['result']['frame_trace_window']==before['result']['frame_trace_window']
        assert row==before
        second['result']['frame_trace_window']={}
        with pytest.raises(ValueError):list(storage.iter_expanded())
    assert list(tmp_path.iterdir())==[]


def test_owned_population_file_is_removed_on_failure(tmp_path):
    with pytest.raises(RuntimeError):
        with PopulationEvidence(tmp_path) as storage:
            storage.add({'result':{'frame_trace_window':{'tracks':[]}}})
            raise RuntimeError('cancelled or failed')
    assert list(tmp_path.iterdir())==[]


@pytest.mark.parametrize('name',list(input_cases()))
def test_population_decisions_do_not_depend_on_publication_facts(tmp_path,name):
    result=input_cases()[name];original=deepcopy(result.get('findings') or [])
    expected_rows=deepcopy(original)
    expected=_validate_population_findings(expected_rows,result.get('representative_plan') or {},{},False)
    with PopulationEvidence(tmp_path) as storage:
        views=[storage.add(row) for row in deepcopy(original)]
        actual=_validate_population_findings(views,result.get('representative_plan') or {},{},False)
        assert actual==expected
        assert build_resource_lenses(views)==build_resource_lenses(expected_rows)
        assert retrieve(views)==retrieve(expected_rows)
        assert _group_validated_findings(views,actual.validated_signatures,{},[])==_group_validated_findings(
            expected_rows,expected.validated_signatures,{},[])
        assert list(storage.iter_expanded())==expected_rows


def test_group_repeated_coverage_retains_original_frequency_semantics():
    from perfsage.vnext.investigation import _select_group_features
    row=input_cases()['chart/aosp']['findings'][0]
    members=[(dict(row,top_function='function'+str(index%7)),row['hypotheses'][0]) for index in range(1000)]
    _,audit,features=_select_group_features(members)
    for item in audit:
        values=[row[item['feature']] for row in features if row[item['feature']] not in ('',(),None)]
        expected=round(sum(1 for value in values if values.count(value)>1)/len(members),6)
        assert item['repeated_coverage']==expected
