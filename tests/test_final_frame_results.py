"""Completed frame output must preserve native conclusions and report facts."""
import copy
from contextlib import nullcontext
import pytest

from perfsage import native_unit
from perfsage.vnext.native_checkpoints import _save_outcome
from test_native_operation_detail_demand import scoped_request
from test_native_frame_matching_m02 import actual_m02_candidate


def test_completed_results_match_existing_native_report_calculations(tmp_path):
    request=scoped_request(tmp_path)
    request['output_profile']='report'
    original=native_unit.execute(request)
    reference=_save_outcome(tmp_path/'legacy',request,original,nullcontext,lambda:False)
    expected=native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=[reference],
        frozen_input=dict(manifest=request['manifest'],kind='trace',
            analysis_fingerprint=request['analysis_fingerprint'],implementation=request['implementation'],
            output_profile='report')))
    direct=copy.deepcopy(request);direct['final_frame_results']=True
    outcome=native_unit.execute(direct)
    result=outcome['analysis']
    assert result['frame_result_schema']=='completed-frame-results/1'
    assert outcome['receipt']['budget_receipt']=={}
    assert 'dependency_queries' not in outcome['continuation']['investigation']
    assert len(result['findings'])==len(expected['findings'])
    for actual,wanted in zip(result['findings'],expected['findings']):
        for key in ('observation_id','primary_conclusion','hypotheses','comparison',
                    'native_frame_explanations','frame_trace_window','frame_responsibility'):
            assert actual.get(key)==wanted.get(key),key
        assert 'aosp_frame_context_components' not in actual
        assert set(actual.get('native_frame_work_facts',{}))<= {'resource_context','functions'}
        from perfsage.analysis.evidence_dedup import primary_function_evidence
        first=(actual.get('hypotheses') or [{}])[0]
        assert primary_function_evidence(actual,first)==primary_function_evidence(wanted,first)
    for key in ('coverage','ledgers','groups','formal_groups','frame_inventory','hypothesis_validation'):
        assert result.get(key)==expected.get(key),key


def test_final_result_request_does_not_reuse_legacy_checkpoint_identity(tmp_path):
    from perfsage.vnext.native_checkpoints import _request_identity
    request=scoped_request(tmp_path)
    assert _request_identity(request)!=_request_identity(dict(request,final_frame_results=True))


def test_completed_empty_population_is_a_valid_result(tmp_path):
    request=scoped_request(tmp_path)
    request['manifest']['config']['jank_detection']['frame_duration_ms']=1000
    outcome=native_unit.execute(dict(request,output_profile='report',final_frame_results=True))
    assert outcome['analysis']['findings']==[]
    assert outcome['analysis']['groups']==[]
    assert outcome['analysis']['frame_result_schema']=='completed-frame-results/1'


def test_final_frames_cannot_change_other_analysis_modes(tmp_path):
    request=scoped_request(tmp_path)
    with pytest.raises(native_unit.NativeUnitRejected,match='final frame result'):
        native_unit.execute(dict(request,kind='startup',final_frame_results=True))


@pytest.mark.parametrize('side',['target','baseline'])
def test_native_skips_a_completed_frame_and_preserves_its_conclusion(tmp_path,side):
    request=dict(scoped_request(tmp_path),output_profile='report',final_frame_results=True)
    first=native_unit.execute(request)['analysis']
    completed=next(row for row in first['findings'] if row['side']==side)
    second=native_unit.execute(dict(request,completed_frame_results=[completed]))['analysis']
    assert second['frame_results_reused']>=1
    restored=next(row for row in second['findings'] if row['observation_id']==completed['observation_id'])
    for key in ('primary_conclusion','hypotheses','comparison','native_frame_explanations','frame_trace_window'):
        assert restored.get(key)==completed.get(key),key
    for key in ('coverage','ledgers','groups'):
        assert second[key]==first[key],key


def test_native_rejects_completed_frame_from_another_source(tmp_path):
    request=dict(scoped_request(tmp_path),output_profile='report',final_frame_results=True)
    frame=copy.deepcopy(native_unit.execute(request)['analysis']['findings'][0])
    frame['completion_source_sha256']='different-source'
    with pytest.raises(native_unit.NativeUnitRejected,match='completed frame differs'):
        native_unit.execute(dict(request,completed_frame_results=[frame]))


def test_historical_rarity_does_not_add_a_cross_frame_function_cause(tmp_path):
    request=dict(scoped_request(tmp_path),output_profile='report',final_frame_results=True)
    original=native_unit.execute(request)['analysis']['findings']
    request['manifest']['frame_marker_history']={'com.example.app':{'main':{'':100}}}
    changed=native_unit.execute(request)['analysis']['findings']
    assert changed
    assert [(row['observation_id'],row.get('primary_conclusion'),row['hypotheses']) for row in changed]==[
        (row['observation_id'],row.get('primary_conclusion'),row['hypotheses']) for row in original]
    assert not any(cause['root_cause_id'].startswith(('rare_work_','phase_work_'))
                   for row in changed for cause in row.get('native_frame_explanations',[]))
