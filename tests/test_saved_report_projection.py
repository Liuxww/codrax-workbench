"""Saved reports never restart investigation or reopen their original Trace."""
import ast
from copy import deepcopy
from pathlib import Path

import pytest

from perfsage.vnext import frame_explanation_assets,legacy_report_adapter
from perfsage.vnext.result_store import ResultReader,write_result
from test_report_adapter_contracts import input_cases


def _forbid_analysis(monkeypatch):
    from perfsage.analysis import pipeline,mechanisms
    from perfsage import native_unit,trace_thread_names
    from perfsage.vnext import trace_display_names
    def forbidden(*args,**kwargs):raise AssertionError('saved report performed fresh investigation or Trace IO')
    monkeypatch.setattr(pipeline,'frame_mechanism_results',forbidden)
    monkeypatch.setattr(mechanisms,'build_frame_mechanism_context',forbidden)
    monkeypatch.setattr(native_unit,'execute',forbidden)
    monkeypatch.setattr(trace_thread_names,'recover_thread_names',forbidden)
    monkeypatch.setattr(trace_display_names,'recover_thread_names',forbidden)


def test_legacy_missing_supplements_preserves_primary_and_marks_not_checked(tmp_path,monkeypatch):
    value=deepcopy(input_cases()['chart/aosp'])
    for finding in value['findings']:
        finding.pop('native_frame_explanations',None)
        finding.pop('native_frame_explanation_audit',None)
    before=deepcopy(value)
    expected=legacy_report_adapter.adapt(value,explanation_source=lambda *a,**kw:{})
    _forbid_analysis(monkeypatch)
    result=legacy_report_adapter.adapt(value)
    frame=result['frame']['items'][0]['target']
    assert frame['analysis_results'][0]==expected['frame']['items'][0]['target']['analysis_results'][0]
    assert frame['root_cause']==expected['frame']['items'][0]['target']['root_cause']
    assert any(row['reason']=='saved_supplementary_explanations_unavailable' and row['status']=='not_checked'
               for row in frame['explanation_audit'])
    assert value==before
    path=tmp_path/'analysis.json';write_result(path,value);original=path.read_bytes()
    asset=frame_explanation_assets.prepare(path)
    stored=list(ResultReader(asset).iter_findings())
    assert stored and all(row['causes']==[] for row in stored)
    assert all(row['audit'][0]['status']=='not_checked' for row in stored)
    assert path.read_bytes()==original


def test_saved_supplements_and_existing_quality_audit_are_projected_verbatim(tmp_path,monkeypatch):
    value=deepcopy(input_cases()['chart/aosp']);row=value['findings'][0]
    extra=dict(root_cause='已保存的JSON解析解释',root_cause_id='json_parse',evidence='已保存证据',
        impact_duration_ns=2000000,supplementary=True)
    audit=dict(reason='saved_quality_gap',explanation='已有质量缺口')
    row.update(native_frame_explanations=[extra],native_frame_explanation_audit=[audit])
    before=deepcopy(value);_forbid_analysis(monkeypatch)
    path=tmp_path/'analysis.json';write_result(path,value)
    stored=list(ResultReader(frame_explanation_assets.prepare(path)).iter_findings())
    assert stored[0]['causes']==[extra] and stored[0]['audit']==[audit]
    frame=legacy_report_adapter.adapt(value)['frame']['items'][0]['target']
    assert any(item['root_cause_id']=='json_parse' and item['evidence']=='已保存证据'
               for item in frame['analysis_results'][1:])
    assert frame['explanation_audit']==[audit]
    assert value==before


@pytest.mark.parametrize('operation',['adapt','prepare'])
def test_explicit_native_result_missing_saved_explanations_still_fails(tmp_path,monkeypatch,operation):
    value=deepcopy(input_cases()['chart/aosp']);value['analysis_execution_contract']='native-complete-unit/1'
    for finding in value['findings']:
        finding.pop('native_frame_explanations',None)
        finding.pop('native_frame_explanation_audit',None)
    _forbid_analysis(monkeypatch)
    with pytest.raises(ValueError,match='native result omitted saved frame explanations'):
        if operation=='adapt':legacy_report_adapter.adapt(value)
        else:
            path=tmp_path/'analysis.json';write_result(path,value);frame_explanation_assets.prepare(path)


def test_unknown_saved_names_remain_explicit_without_trace_recovery(tmp_path,monkeypatch):
    value=deepcopy(input_cases()['chart/aosp'])
    for row in value['findings']:
        row['scope']={'application':'<...>'}
        facts=row['result'];facts['process_name']=facts['thread_name']='<...>'
        for track in (facts.get('frame_trace_window') or {}).get('tracks') or []:track['thread_name']='<...>'
    _forbid_analysis(monkeypatch)
    report=legacy_report_adapter.adapt(value)
    assert report['frame']['items'][0]['app_name'].startswith('应用未识别（线程 TID ')
    path=tmp_path/'analysis.json';write_result(path,value)
    frame_explanation_assets.prepare(path)
    from perfsage.vnext.external_report import project_report
    with project_report(path) as (report,_):
        assert list(report['frame']['items'])[0]['app_name'].startswith('应用未识别（线程 TID ')


def test_report_projection_modules_do_not_import_retired_solver():
    for module in (frame_explanation_assets,legacy_report_adapter):
        tree=ast.parse(Path(module.__file__).read_text(encoding='utf8'))
        imports=[node for node in ast.walk(tree) if isinstance(node,ast.ImportFrom)]
        assert not any(node.module and node.module.endswith(('analysis.pipeline','analysis.phase_work','frame_marker_statistics'))
                       for node in imports)
