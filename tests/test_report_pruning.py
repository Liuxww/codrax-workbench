"""Paused advice costs no report work; optional exports do not gate publication."""
from copy import deepcopy
from pathlib import Path
import json

import pytest

from perfsage.vnext import engine, reconciliation
from perfsage.vnext.legacy_report_adapter import adapt
from perfsage.vnext.result_store import ResultReader, write_result
from perfsage.vnext.saved_core_evidence_report import project_saved_core_evidence
from test_report_adapter_contracts import input_cases
from test_native_startup_report_contract import saved_result
from test_vnext_reconciliation import fixture as reconciliation_fixture


def proposal():
    return dict(proposal_id='paused-plan', title='PAUSED_PLAN_SENTINEL',
        readiness='ready_for_implementation', status='proposed',
        change_target='PAUSED_CHANGE_SENTINEL',
        before_after_behavior=dict(after='PAUSED_BEHAVIOR_SENTINEL'),
        verification_plan=['PAUSED_VERIFY_SENTINEL'])


@pytest.mark.parametrize('case', ['single', 'formal', 'chart/aosp', 'chart/openharmony'])
def test_advice_does_not_change_report_roots_statistics_or_expandable_evidence(case):
    base=input_cases()[case]
    expected=adapt(deepcopy(base))
    value=deepcopy(base)
    for finding in value.get('findings', []):
        finding['native_optimization_proposals']=[proposal()]
    value['optimizations']=[dict(observation_id=row['observation_id'],
        recommendation_status='ready_for_review', change='PAUSED_CHANGE_SENTINEL',
        source_evidence=dict(path='PAUSED_SOURCE_SENTINEL',line=99))
        for row in value.get('findings', [])]
    before=deepcopy(value)
    assert adapt(value)==expected
    assert value==before


class UnreadAdvice(list):
    def __iter__(self):
        raise AssertionError('paused report advice must not be scanned')


def test_saved_core_evidence_does_not_scan_frames_for_hidden_solution_states():
    frames=UnreadAdvice([dict(target=dict(optimization_proposals=[proposal()]))])
    view=project_saved_core_evidence(dict(native_optimization_portfolio=proposal()),
                                     frame_items=frames)
    assert 'solutions' not in view
    assert view['read_only'] and view['trace_access'] is False
    assert all(key in view for key in ('measurements','history','responsibility','gap_collection'))


def test_adapter_does_not_traverse_paused_plan_lists():
    value=deepcopy(input_cases()['formal'])
    value['optimizations']=UnreadAdvice([proposal()])
    for finding in value['findings']:
        finding['native_optimization_proposals']=UnreadAdvice([proposal()])
    assert adapt(value)['frame']['items']


@pytest.mark.parametrize('baseline', [False, True])
def test_startup_report_omits_advice_in_target_only_and_paired_reports(baseline):
    from perfsage.startup_report import render_startup_report, supplementary_evidence
    from perfsage.startup_native_report import project
    value=saved_result()
    if baseline:
        row=deepcopy(value['startups'][0]);row.update(side='baseline',source_id='base',startup_id='base-start')
        value['startups'].append(row)
        value['applications'][0]['baseline_startup_count']=1
    expected=render_startup_report(deepcopy(value))
    value['findings'][0]['native_optimization_proposals']=[proposal()]
    value['startups'][0]['optimization_proposals']=[proposal()]
    before=deepcopy(value)
    html=render_startup_report(value)
    assert html==expected
    assert 'PAUSED_' not in html and '<h3>优化建议</h3>' not in html
    assert 'optimization_proposals' not in project(value)['startups'][0]
    assert supplementary_evidence(dict(optimization_proposals=UnreadAdvice([proposal()])))==''
    assert value==before


def test_source_locations_remain_expandable_without_hidden_change_instructions():
    from perfsage.vnext.report_conclusions import finalize_conclusions
    guidance=dict(component='saved-component',locations=[dict(path='saved.cpp',line=7)],
                  direction='PAUSED_CHANGE_SENTINEL',verification='PAUSED_VERIFY_SENTINEL')
    causes=[dict(root_cause='Original',root_cause_id='function_load',rank=1,
                 evidence='saved proof',code_guidance=guidance)]
    before=deepcopy(causes)
    rows,rank,omitted=finalize_conclusions(causes)
    assert rows[0]['code_guidance']==dict(component='saved-component',locations=[dict(path='saved.cpp',line=7)])
    assert (rank,omitted)==(1,0)
    assert rows[0]['root_cause']=='Original' and rows[0]['evidence']=='saved proof'
    assert causes==before


def test_saved_report_has_no_advice_payload_and_does_not_rewrite_analysis(tmp_path):
    from perfsage.vnext.frame_explanation_assets import prepare
    from perfsage.vnext.report import render_saved_chunks
    value=deepcopy(input_cases()['chart/aosp'])
    value['optimizations']=[proposal()]
    value['native_optimization_portfolio']=dict(groups=[proposal()])
    for finding in value['findings']:
        finding.setdefault('source_id','saved-'+finding['side'])
        finding['native_optimization_proposals']=[proposal()]
    path=tmp_path/'analysis.json';write_result(path,value)
    before=path.read_bytes()
    prepare(path)
    from perfsage.vnext.external_report import project_report
    with project_report(path) as (report,metadata):
        assert 'optimizations' not in metadata and 'native_optimization_portfolio' not in metadata
        assert all('native_optimization_proposals' not in row for row in metadata['findings'])
    html=''.join(render_saved_chunks(path))
    assert 'PAUSED_' not in html
    assert '"optimization_proposals"' not in html and '"proposal_states"' not in html
    assert path.read_bytes()==before
    assert next(ResultReader(path).iter_findings())['native_optimization_proposals']==[proposal()]


@pytest.mark.parametrize('report_exists', [False, True])
@pytest.mark.parametrize('export_exists', [False, True])
def test_successful_resume_does_not_generate_or_repair_optional_export(tmp_path,monkeypatch,report_exists,export_exists):
    from perfsage.vnext import native_checkpoints
    run=tmp_path/'run';run.mkdir()
    manifest=dict(run_id='run',sources=[],config={})
    result=dict(run_id='run',status='succeeded',analysis_fingerprint='frozen',
                task_graph=dict(nodes=[dict(kind='export_reconciliation',status='ready')]),
                findings=[],groups=[],coverage=dict(analyzed=1))
    (run/'import.json').write_text(json.dumps(manifest),encoding='utf-8')
    path=run/'analysis.json';path.write_text(json.dumps(result),encoding='utf-8')
    before=path.read_bytes();calls=[]
    if report_exists:(run/'report.html').write_text('saved report',encoding='utf-8')
    export=run/'reconciliation.json'
    if export_exists:export.write_bytes(b'old optional export')
    monkeypatch.setattr(engine,'_analysis_fingerprint',lambda *args:'frozen')
    monkeypatch.setattr(native_checkpoints,'completed_kernel_matches',lambda *args:True)
    monkeypatch.setattr(engine,'render_run',lambda *args:calls.append('render'))
    def forbidden(*args,**kwargs):
        raise AssertionError('resume attempted optional export or native analysis')
    monkeypatch.setattr(reconciliation,'build_reconciliation',forbidden)
    from perfsage.vnext import native_execution
    monkeypatch.setattr(native_execution,'run_trace',forbidden)
    assert engine._analyze_run(run,resume=True)==result
    assert calls==([] if report_exists else ['render'])
    assert path.read_bytes()==before
    assert export.exists() is export_exists
    if export_exists:assert export.read_bytes()==b'old optional export'


def test_explicit_reconciliation_export_preserves_analysis_and_needs_no_trace(tmp_path,monkeypatch):
    from perfsage import native_unit
    run=reconciliation_fixture(tmp_path)
    before=(run/'analysis.json').read_bytes()
    def forbidden(*args,**kwargs):
        raise AssertionError('export restarted native analysis')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    monkeypatch.setattr(native_unit,'reduce',forbidden)
    assert not (run/'reconciliation.json').exists()
    summary=reconciliation.build_reconciliation(run)
    content=(run/'reconciliation.json').read_bytes()
    assert summary['fact_intervals']==1
    assert reconciliation.build_reconciliation(run)==summary
    assert (run/'reconciliation.json').read_bytes()==content
    assert (run/'analysis.json').read_bytes()==before


def test_report_task_graph_does_not_depend_on_optional_export():
    from perfsage.vnext.task_graph import build
    graph=build([],[],[],[],[])
    export=next(row for row in graph['nodes'] if row['kind']=='export_reconciliation')
    render=next(row for row in graph['nodes'] if row['kind']=='render')
    assert export['status']=='not_requested'
    incoming=[edge for edge in graph['edges'] if edge['target']==render['id']]
    assert len(incoming)==1
    assert incoming[0]['source']!=export['id']
    assert incoming[0]['condition']=='analysis_artifact_committed'


def test_actual_native_publication_and_resume_need_no_reconciliation(tmp_path,monkeypatch):
    from perfsage import native_unit
    source=Path(__file__).parent/'fixtures/native_parallel/1/fact-scope-complete.ftrace'
    run=engine.create_run([source],tmp_path/'workspace',workers=1)
    result=engine.analyze_run(run,workers=1)
    assert result['status']=='succeeded'
    assert result['analysis_execution_contract']=='native-complete-unit/1'
    assert (run/'report.html').is_file() and not (run/'reconciliation.json').exists()
    before=(run/'analysis.json').read_bytes()
    def forbidden(*args,**kwargs):
        raise AssertionError('successful native resume must reuse published analysis')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    monkeypatch.setattr(native_unit,'reduce',forbidden)
    monkeypatch.setattr(reconciliation,'build_reconciliation',forbidden)
    assert engine.analyze_run(run,workers=1,resume=True)['status']=='succeeded'
    assert (run/'analysis.json').read_bytes()==before
    assert not (run/'reconciliation.json').exists()
