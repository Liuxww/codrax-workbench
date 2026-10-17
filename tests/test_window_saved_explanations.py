"""Fence reports consume completed investigations without rerunning analysis."""
from copy import deepcopy

import pytest

from perfsage.vnext.window_report import build_fence_window_payload, _window_finding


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


def native_window():
    frame=dict(thread_id=17267,start_ns=1_000_000_000,end_ns=1_036_027_000,
               name='Choreographer#doFrame 641508',platform='aosp',frame_identity=641508)
    primary=dict(status='supported',mechanism='function_load',function='measure',
        candidate_impact_ns=0,reason='原生保存的函数负载结论',
        function_detail=dict(name='measure',calls=3,exclusive_running_ns=18_045_000))
    detail=dict(frame,observation_id='saved-frame',primary_conclusion=primary,
        result=dict(states_ns=dict(running=32_566_000,io=2_461_000,
                                  runnable=239_000,sleep=761_000),
                    unknown_ns=0,functions=[]))
    return dict(window=dict(row=2,application_name='app',local_trace='',
                            start_ms=1020,end_ms=1040),
        status='analyzed',conclusion='function_load',frame_count=2,
        frame_decision=dict(kind='long_frame',basis='frame_duration',representative=frame),
        explanation_coverage=dict(basis='anomalous_fence_gap_union',status='insufficient',
                                  ratio=None,explained_ns=None,total_ns=None),
        details=[detail])


def test_native_selected_frame_projects_saved_primary_and_scheduler_without_investigation(monkeypatch):
    from perfsage import native_unit
    from perfsage.vnext import legacy_report_adapter

    def forbidden(*args,**kwargs):
        pytest.fail('saved native window must not trigger another investigation')

    monkeypatch.setattr(native_unit,'execute',forbidden)
    monkeypatch.setattr(legacy_report_adapter,'frame_mechanism_results',forbidden,raising=False)
    row=native_window()
    result=dict(schema='native-analysis-unit-analysis/1',kind='fence-gap',trace_count=1,windows=[row])
    before=deepcopy(result)
    finding,status=_window_finding(row)
    assert status=='supported'
    assert finding['hypotheses']==[row['details'][0]['primary_conclusion']]
    assert finding['hypotheses'][0]['candidate_impact_ns']==0
    assert finding['result']==row['details'][0]['result']
    payload=build_fence_window_payload(result)
    assert len(payload['frame']['items'])==1
    target=payload['frame']['items'][0]['target']
    assert target['root_cause']=='measure高负载'
    assert '18.05 ms' in target['analysis_results'][0]['evidence']
    assert finding['window_evidence']['explanation_coverage']['status']=='insufficient'
    assert result==before


def test_native_selected_insufficient_conclusion_is_not_replaced_by_another_frame():
    row=native_window()
    selected=row['details'][0]
    selected['primary_conclusion']=dict(status='insufficient',mechanism='unknown',
                                        reason='已选帧的原生缺证据原因')
    other=deepcopy(selected)
    other['start_ns']+=1
    other['primary_conclusion']=dict(status='supported',mechanism='function_load',function='other')
    row['details'].insert(0,other)
    finding,status=_window_finding(row)
    assert status=='insufficient'
    assert finding['hypotheses']==[selected['primary_conclusion']]
    assert finding['result']==selected['result']


@pytest.mark.parametrize('field,value',[
    ('thread_id',1),('start_ns',1),('end_ns',1),('end_ns',None),
])
def test_native_detail_requires_exact_selected_frame_scope(field,value):
    row=native_window()
    row['details'][0][field]=value
    finding,status=_window_finding(row)
    assert status=='insufficient'
    assert finding['result']=={}
    assert finding['hypotheses'][0]['mechanism']=='window_investigation'


@pytest.mark.parametrize('chains,coverage',[
    ([],{}),([{'application':{}}],{}),
    ([{'application':{}}],dict(ratio=0,explained_ns=0)),
])
def test_native_frame_conclusion_does_not_confirm_a_fence_gap(chains,coverage):
    row=native_window()
    row['frame_decision']['reverse_chains']=chains
    row['explanation_coverage']=coverage
    finding,status=_window_finding(row)
    assert status=='insufficient'
    assert finding['hypotheses'][0]['mechanism']!='function_load'


@pytest.mark.parametrize('kind',['short_frames','fence_frame'])
def test_native_frame_conclusion_does_not_replace_short_frame_window_decision(kind):
    row=native_window()
    row['frame_decision']['kind']=kind
    finding,status=_window_finding(row)
    assert status=='insufficient'
    assert finding['result']=={}
    assert finding['hypotheses'][0]['mechanism']!='function_load'


def test_native_window_conclusion_remains_authoritative_over_frame_primary():
    row=native_window()
    row['native_window_conclusion']=dict(status='insufficient',mechanism='window_presentation',
        summary='窗口缺少呈现证据',reason='原生窗口决定')
    finding,status=_window_finding(row)
    assert status=='insufficient'
    assert finding['hypotheses']==[row['native_window_conclusion']]


@pytest.mark.parametrize('state',['failed','cancelled','outside_trace'])
def test_unavailable_window_does_not_promote_saved_native_frame(state):
    row=native_window()
    row['status']=state
    finding,status=_window_finding(row)
    assert status=='unchecked'
    assert finding['hypotheses'][0]['mechanism']!='function_load'


def test_window_projects_native_submission_summary_without_counting_raw_paths():
    row=native_window()
    summary=dict(schema='content-submission-summary/1',root_cause_id='content_submission_observed',
        root_cause='CodecLooper 线程通过 SurfaceView／BLAST 独立提交 Buffer',
        status='supported',supplementary=True,causal_claim=False,presentation_claim=False,
        submitted_frame_count=100,fence_linked_frame_count=20,evidence='原生保存的范围汇总')
    row['frame_decision']['content_submission_summaries']=[summary]
    # Report must not recount the one raw witness as one submitted frame.
    row['frame_decision']['content_paths']=[dict(description=summary['root_cause'])]
    result=dict(schema='native-analysis-unit-analysis/1',kind='fence-gap',trace_count=1,windows=[row])
    before=deepcopy(result)
    target=build_fence_window_payload(result)['frame']['items'][0]['target']
    assert target['root_cause']=='measure高负载'
    assert target['analysis_results'][-1]['root_cause']==summary['root_cause']
    assert target['analysis_results'][-1]['submitted_frame_count']==100
    assert target['analysis_results'][-1]['evidence']==summary['evidence']
    assert result==before


def test_report_template_does_not_render_a_separate_content_path_section():
    from pathlib import Path
    script=(Path(__file__).resolve().parents[1]/'static'/'report.js').read_text(encoding='utf8')
    assert '内容更新通路' not in script
