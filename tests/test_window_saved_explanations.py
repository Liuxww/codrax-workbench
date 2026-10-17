"""Fence reports consume completed investigations without rerunning analysis."""
from copy import deepcopy

import pytest

from perfsage.vnext.window_report import build_fence_window_payload


@pytest.mark.parametrize('identity',[
    'single_incarnation','multiple_incarnations','lifecycle_unavailable',
    {'status':'single_incarnation','incarnations':[]},
])
def test_completed_window_keeps_saved_causes_and_diagnostics(identity,monkeypatch):
    from perfsage import native_unit
    from perfsage.vnext import legacy_report_adapter

    def forbidden(*args,**kwargs):
        pytest.fail('report generation must not execute another investigation')

    monkeypatch.setattr(legacy_report_adapter,'frame_mechanism_results',forbidden,raising=False)
    monkeypatch.setattr(native_unit,'execute',forbidden)
    frame=dict(thread_id=100,start_ns=1_000_000_000,end_ns=1_100_000_000,
               name='Choreographer#doFrame 42',platform='aosp',do_frame_vsync_id=42)
    hypothesis=dict(source='window_observation',mechanism='window_investigation',
        status='supported',summary='原生已确认耗时',reason='原生已保存的主结论证据')
    extra=dict(root_cause_id='json_parse',root_cause='JSON解析耗时',
        source='native_frame_decision',supplementary=True,impact_duration_ms=5,
        thread_id=100,start_ns=frame['start_ns'],end_ns=frame['end_ns'],
        evidence='原生已保存的补充证据')
    diagnostic=dict(reason='saved_quality_gap',explanation='原生已保存的质量缺口')
    row=dict(window=dict(row=1,application_name='com.example.app',local_trace='',
                        start_ms=1095,end_ms=1105),
        status='analyzed',conclusion=hypothesis['summary'],frame_count=1,frame_ids=[42],
        frame_decision=dict(kind='long_frame',representative=frame),
        details=[dict(frame=frame,evidence_status='supported',hypothesis=hypothesis,
                      conclusion=hypothesis['summary'],result=dict(
                          thread_identity=identity,states_ns=dict(running=100_000_000),
                          unknown_ns=0,functions=[]))],
        explanations=[extra],explanation_diagnostics=[diagnostic])
    result=dict(schema='native-analysis-unit-analysis/1',kind='fence-gap',trace_count=1,windows=[row])
    before=deepcopy(result)
    payload=build_fence_window_payload(result)
    target=payload['frame']['items'][0]['target']
    assert target['root_cause']==hypothesis['summary']
    assert target['analysis_results'][0]['evidence']==hypothesis['reason']
    assert any(item['root_cause']=='JSON解析耗时' and item['evidence']==extra['evidence']
               for item in target['analysis_results'][1:])
    assert target['explanation_audit']==[diagnostic]
    assert result==before


def test_legacy_window_reports_do_not_invoke_an_explanation_solver(monkeypatch):
    from perfsage.vnext import legacy_report_adapter
    calls=[]

    def legacy(findings,**kwargs):
        calls.append((findings,kwargs))
        return {}

    monkeypatch.setattr(legacy_report_adapter,'frame_mechanism_results',legacy,raising=False)
    build_fence_window_payload(dict(kind='fence-gap',trace_count=0,windows=[]))
    assert calls==[]
