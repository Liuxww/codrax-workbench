"""Report-only alignment must preserve analysis and summary inputs."""
from copy import deepcopy

import pytest

from perfsage.vnext.report_issue_projection import issues_from_core


def assert_aligned(overview):
    fields=('root_cause','affected_frames','total_frame_ratio','representative_frame_keys')
    assert [[row[key] for key in fields] for row in overview['issue_list']]==[
        [row[key] for key in fields] for row in overview['core_issues']]


def test_projection_preserves_identity_order_counts_and_input(monkeypatch):
    import perfsage.vnext.report_issue_projection as projection
    def forbidden(*a,**kw):raise AssertionError('projection must not recount')
    monkeypatch.setattr(projection,'project_counts',forbidden)
    core=[dict(mechanism_key=key,root_cause='同名问题',affected_frames=1,total_frame_ratio=50,
               representative_frame_keys=[key],summary='证据 '+key,
               main_atom_operations=[dict(app_name='A',test_scene_name='case',atom_scene_operation='tap',affected_frames=1),
                                     dict(app_name='B',test_scene_name='case',atom_scene_operation='scroll',affected_frames=2)])
          for key in ('z','a')]
    before=deepcopy(core);issues=issues_from_core(core)
    assert_aligned(dict(core_issues=core,issue_list=issues))
    assert len({row['issue_id'] for row in issues})==2
    assert issues[0]['app_name']=='A、B' and issues[0]['atom_scene_operation']=='tap、scroll'
    assert issues[0]['evidence_summary']=='证据 z'
    assert issues[0]['main_atom_operations']==core[0]['main_atom_operations']
    issues[0]['main_atom_operations'][0]['app_name']='changed'
    assert core==before and issues_from_core([])==[]
    issues[0]['representative_frame_keys'].append('extra')
    assert core==before


def test_missing_evidence_does_not_borrow_another_cause():
    issue=issues_from_core([dict(mechanism_key='unknown',root_cause='待确认',affected_frames=1,
        total_frame_ratio=100,summary='',representative_frame_keys=[])])[0]
    assert issue['evidence_summary']=='暂无关键证据'


@pytest.mark.parametrize('total',[1,100])
def test_completed_card_composition_uses_selected_problem_and_renders(tmp_path,monkeypatch,caplog,total):
    from contextlib import nullcontext
    from test_problem_overview import finding,frame
    from perfsage import native_unit
    from perfsage.vnext import completed_frames
    from perfsage.vnext.frame_card_records import SCHEMA
    from perfsage.vnext.frame_card_report import compose,render_chunks
    from perfsage.vnext.result_store import write_result
    row=finding('one',side='target',metric_kind='jank',metric_id='metric',count=1)
    page=frame(row)
    page['target']['function_name']='doFrame 1'
    page.update(app_name='app',test_scene_name='case',atom_scene_operation='op',baseline_match=dict(matched=False))
    row.update(frame_card=page,frame_result_complete=True)
    sources=[dict(source_id='trace',side='target',sha256='frozen',status='observed')]
    manifest=dict(run_id='saved-card',sources=sources,config={})
    request=dict(unit_identity='unit',analysis_fingerprint='fp',implementation={},manifest=manifest)
    result=dict(unit_identity='unit',analysis_fingerprint='fp',analysis=dict(status='succeeded',
        frame_result_schema='completed-frame-results/1',frame_card_schema=SCHEMA,sources=sources,findings=[row]),
        receipt=dict(source_identities=sources))
    result['analysis']['frame_count_summary']=[dict(side='target',source_id='trace',application='app',count=total)]
    before=deepcopy(result)
    ref=completed_frames.save(tmp_path,request,result,nullcontext,lambda:False)
    def forbidden(*a,**kw):raise AssertionError('publication must not analyse')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    monkeypatch.setattr(native_unit,'reduce_streamed',forbidden)
    report=compose(manifest,[ref],'fp',{},cancelled=lambda:False)
    try:
        assert_aligned(report['overview'])
        assert report['overview']['issue_list'][0]['root_cause']==page['target']['analysis_results'][0]['root_cause']
        assert report['overview']['version_comparison']['target_frame_count']==total
        assert sum(row['target_count'] for row in report['overview']['application_distribution'])==total
        assert list(report['findings'])[0]['frame_card']['target']['analysis_results'][0]['root_cause']=='SmallWork高负载'
        path=tmp_path/'analysis.json';write_result(path,report)
        html=''.join(render_chunks(path))
        assert '与本批次主要问题一致' in html
        import json
        payload=html.split('const REPORT_DATA = ',1)[1]
        rendered,_=json.JSONDecoder().raw_decode(payload)
        assert_aligned(rendered['overview'])
        assert rendered['overview']['issue_list'][0]['root_cause']==rendered['frame']['items'][0]['target']['analysis_results'][0]['root_cause']
        if total!=1:assert 'expected=100' in caplog.text and 'actual=1' in caplog.text
        assert result==before
    finally:report['findings'].close()


def test_ordinary_adapter_changes_only_issue_list():
    from test_report_cause_identity import _result
    from perfsage.vnext.legacy_report_adapter import adapt
    result=_result();result['problem_aggregation_version']='supported-mechanism-overview/1'
    for row in result['findings']:
        row.update(thread_id=10,end_ns=row['start_ns']+100_000_000,
                   hypotheses=[dict(status='supported',mechanism='function_load',function='SmallWork',
                                    candidate_impact_ns=3_000_000)])
    result['groups']=[dict(id='load',status='supported',mechanism='function_load',
        members=[row['observation_id'] for row in result['findings']],affected_metric_count=2)]
    def explanations(rows,**kw):
        return {row['observation_id']:[dict(root_cause_id='shader_compile',root_cause='shader编译主线程',
            source='trace_mechanism',impact_duration_ms=40,trace_markers=[dict(name='glCompileShader',
                thread_id=10,start_ns=row['start_ns'],end_ns=row['start_ns']+40_000_000)])] for row in rows}
    before=deepcopy(result)
    legacy=adapt(result,explanation_source=explanations,align_issue_list=False)
    current=adapt(result,explanation_source=explanations)
    assert current['overview']['core_issues'][0]['root_cause']==current['frame']['items'][0]['target']['analysis_results'][0]['root_cause']
    assert_aligned(current['overview'])
    assert current['frame']==legacy['frame']
    assert current['overview']['version_comparison']==legacy['overview']['version_comparison']
    assert current['overview']['application_distribution']==legacy['overview']['application_distribution']
    assert result==before


@pytest.mark.parametrize('unknown',[False,True])
def test_fence_changes_only_issue_list_without_analysis(monkeypatch,unknown):
    from perfsage import native_unit
    from test_fence_overview_displayed import saved_window
    from perfsage.vnext.window_report import build_fence_window_payload
    def forbidden(*a,**kw):raise AssertionError('saved report must not analyse')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    result=dict(schema='native-analysis-unit-analysis/1',windows=[saved_window(1,unknown=unknown),
        saved_window(2,unknown=unknown)],trace_count=1)
    before=deepcopy(result)
    legacy=build_fence_window_payload(result,align_issue_list=False)
    current=build_fence_window_payload(result)
    assert_aligned(current['overview'])
    current['overview']['issue_list']=legacy['overview']['issue_list']
    assert current==legacy and result==before


def test_fence_summary_keeps_original_header_and_single_call(tmp_path,monkeypatch):
    import json
    from pathlib import Path
    from test_version_agent_summary import sample
    from test_fence_overview_displayed import saved_window
    from perfsage.vnext.window_report import build_fence_window_payload
    from perfsage.vnext.version_summary import add_summary
    from perfsage.vnext.importer import digest
    context,_=sample(tmp_path)
    context.analysis_fingerprint='saved-fence-fingerprint'
    result=dict(kind='fence-gap',schema='native-analysis-unit-analysis/1',status='succeeded',
        windows=[saved_window(1)],trace_count=1)
    expected=build_fence_window_payload(result,align_issue_list=False)['overview']
    calls=[]
    def invoke(config,directory,packet,*args,**kwargs):
        calls.append(packet)
        records=[json.loads(line) for line in Path(packet['evidence_path']).read_text('utf-8').splitlines()]
        assert records[0]['overview']==expected
        html=directory/'report.html';md=directory/'report.md'
        html.write_text('<p>summary</p>',encoding='utf-8');md.write_text('summary',encoding='utf-8')
        return dict(html_path=str(html),markdown_path=str(md),html_sha256=digest(html),
                    markdown_sha256=digest(md),endpoint_id='fixture')
    monkeypatch.setattr('perfsage.vnext.version_summary.invoke_summary',invoke)
    output=add_summary(context,result)
    assert len(calls)==1 and output['overview']['agent_version_summary']['status']=='succeeded'
    assert add_summary(context,result)['overview']['agent_version_summary']['status']=='succeeded'
    assert len(calls)==1
