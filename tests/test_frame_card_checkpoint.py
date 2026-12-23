"""Actual native decisions -> frame-page checkpoint -> unchanged visible cards."""
from contextlib import nullcontext
import copy
import sqlite3
import pytest

from perfsage import native_unit
from perfsage.vnext import completed_frames
from perfsage.vnext.frame_card_records import prepare,visible_card,SCHEMA
from perfsage.vnext.frame_card_report import compose
from test_completed_batch_reports import case,legacy_cards_with_saved_context
from test_native_frame_matching_m02 import actual_m02_candidate


def test_checkpoint_contains_only_frame_page_records_and_renders_without_reduction(tmp_path,monkeypatch):
    from perfsage.vnext.native_result_projection import trace_result
    from perfsage.vnext.legacy_report_adapter import adapt
    requests=[case(tmp_path/name,name) for name in ('first','second')]
    manifest=copy.deepcopy(requests[0]['manifest'])
    manifest['sources']=[s for request in requests for s in request['manifest']['sources']]
    expected=[];refs=[]
    for request in requests:
        original=native_unit.execute(dict(request,final_frame_results=True))
        expected.extend(legacy_cards_with_saved_context(original['analysis'],request['manifest']))
        request.update(final_frame_results=True,frame_cards_only=True)
        final=native_unit.execute(request)
        final['analysis']['groups']=[]
        result=prepare(final,request['manifest'])
        assert result['analysis']['frame_card_schema']==SCHEMA
        forbidden={'completed_population_summary','frame_inventory','groups','formal_groups','metrics','decisions',
                   'history_reviews','hypothesis_validation','representative_plan','task_graph','scope_views'}
        assert not forbidden.intersection(result['analysis'])
        refs.append(completed_frames.save(tmp_path,request,result,nullcontext,lambda:False))
        with sqlite3.connect(completed_frames.database_path(tmp_path,request)) as db:
            text=''.join(completed_frames.frame_text(data,obs)
                         for obs,data in db.execute('SELECT observation,data FROM frame_result'))
        for field in ('native_frame_work_facts','dependency_continuation','completed_comparison_facts','decision_audit'):
            assert '"'+field+'"' not in text
    def no_reduce(*args,**kwargs):raise AssertionError('card publication cannot call native analysis/reduction')
    monkeypatch.setattr(native_unit,'reduce_streamed',no_reduce)
    result=compose(manifest,refs,'batch-fingerprint',requests[0]['implementation'],cancelled=lambda:False)
    try:
        actual=[row['frame_card'] for row in result['findings'] if row['side']=='target']
        assert actual==expected
        saved_baselines=[row for row in result['findings'] if row['side']=='baseline']
        assert saved_baselines and all(row.get('frame_card') for row in saved_baselines)
        assert result['baseline_frame_cards_available'] is True
        from perfsage.vnext.report_issue_projection import issues_from_core
        assert result['overview']['issue_list']==issues_from_core(result['overview']['core_issues'])
        assert result['frame_page_overview']['target_frame_count']==len(expected)
        operation=result['overview']['operation_comparison']
        assert operation['status']=='available' and operation['rows']
        assert {r['test_scene_name'] for r in operation['rows']}=={'first','second'}
        assert all(source['trace_start_ns'] < source['trace_end_ns'] for source in result['sources'])
        assert all(source['clock_alignment']['status'] for source in result['sources'])
        assert all('fact_family_coverage' not in source for source in result['sources'])
        from perfsage.vnext.result_store import write_result
        from perfsage.vnext.frame_card_report import FrameReportScan,render_chunks
        from perfsage.vnext import external_report
        scan=FrameReportScan(result)
        def checked_rows():
            for position,row in enumerate(result['findings']):
                scan.add(position,row)
                yield row
        with monkeypatch.context() as isolated:
            isolated.setattr(external_report,'_frame_summary',no_reduce)
            write_result(tmp_path/'analysis.json',dict(result,findings=checked_rows()))
        html=''.join(render_chunks(tmp_path/'analysis.json'))
        assert 'const REPORT_DATA =' in html
        assert actual[0]['frame_key'] in html
        import json,re
        shown=json.loads(re.search(r'const REPORT_DATA = (.*?);</script>',html,re.S)[1])['frame']
        from perfsage.vnext.result_store import ResultReader
        with monkeypatch.context() as isolated:
            isolated.setattr(ResultReader,'iter_findings',no_reduce)
            fast_html=''.join(render_chunks(tmp_path/'analysis.json',frame_scan=scan))
        assert fast_html==html
        assert shown['baseline_items_available'] is True
        assert [row['frame_key'] for row in shown['baseline_items']]==[
            row['observation_id'] for row in saved_baselines if row.get('metric_kind')=='jank' and row.get('count',1)>0]
        assert sum(row['frame_count'] for row in shown['baseline_items'])==result['overview']['version_comparison']['baseline_frame_count']
        assert 'id="operationComparisonRows"' in html
        legacy=dict(result,overview={k:v for k,v in result['overview'].items() if k!='operation_comparison'})
        write_result(tmp_path/'legacy.json',legacy)
        assert 'id="operationComparisonRows"' in ''.join(render_chunks(tmp_path/'legacy.json'))
    finally:result['findings'].close()


@pytest.mark.parametrize('partial',[False,True])
def test_completed_card_replay_preserves_page_and_skips_native_root(tmp_path,partial):
    request=case(tmp_path/'case','resume')
    request.update(final_frame_results=True,frame_cards_only=True)
    first=prepare(native_unit.execute(request),request['manifest'])
    completed_frames.save(tmp_path,request,first,nullcontext,lambda:False)
    saved,tokens=completed_frames.load(tmp_path,request)
    assert saved['analysis']['findings']==first['analysis']['findings']
    assert all(row['schema']=='completed-frame-token/1' for row in tokens)
    before=copy.deepcopy(first)
    if partial:tokens=[row for row in tokens if row.get('side')=='baseline']
    replay=prepare(native_unit.execute(dict(request,completed_frame_results=tokens)),request['manifest'])
    assert replay['analysis']['findings']==first['analysis']['findings']
    assert replay['analysis']['status']==first['analysis']['status']
    assert first==before  # Reprojection cannot mutate cached saved contexts.


def test_visible_projection_keeps_nested_io_and_drops_investigation_graphs():
    page=dict(target=dict(analysis_results=[dict(root_cause='IO',state_hypothesis=dict(
        investigation={'large':'discard'},sleep_detail=dict(root_cause=dict(io_detail=dict(path='/data/a',count=2)))))]),
        difference_investigation=dict(status='partial',explained_ns=1,unexplained_ns=2,causes=[{'large':'discard'}]),
        work_measurement_comparison={'large':'discard'},
        comparison_measurements=[dict(root_cause='retired observational delta')])
    value=visible_card(page)
    assert 'work_measurement_comparison' not in value
    assert 'comparison_measurements' not in value
    assert page['comparison_measurements']  # Saved input remains untouched.
    assert 'causes' not in value['difference_investigation']
    root=value['target']['analysis_results'][0]['state_hypothesis']
    assert root==dict(sleep_detail=dict(root_cause=dict(io_detail=dict(path='/data/a',count=2))))


@pytest.mark.parametrize('mechanism', ['priority_inversion','cpu_scheduling_delay','function_load'])
@pytest.mark.parametrize('status', ['supported','insufficient'])
def test_visible_projection_preserves_non_io_blocker_evidence(mechanism,status):
    child=dict(mechanism=mechanism,status=status,impact_duration_ns=None,
        reason='trace_capture_integrity_incomplete',priority_relation=dict(waiting_priority=53,blocker_priority=40),
        priority_detail=dict(competitors=[dict(thread_id=90,overlap_ns=4000000)]),
        function_detail=dict(name='work',exclusive_running_ns=20000000,calls=1))
    sleep=dict(blocker_thread_id=20,blocker_thread_name='worker',contribution_ns=23000000,
        root_cause=child,blocker_state_observation=dict(schema='native-blocker-state-observation/1',
            components=[dict(label='Runnable',observed_ns=4000000)]))
    row=dict(root_cause='blocked',status=status,impact_duration_ns=None,
        state_hypothesis=dict(sleep_detail=sleep,investigation={'large':'discard'}),sleep_detail=sleep,
        merged_explanations=[dict(sleep_detail=sleep)])
    page=dict(target=dict(analysis_results=[row]),baseline=dict(analysis_results=[row]),difference_results=[row])
    before=copy.deepcopy(page)
    projected=visible_card(page)
    for result in (projected['target']['analysis_results'][0],projected['baseline']['analysis_results'][0],
                   projected['difference_results'][0]):
        assert result['sleep_detail']==sleep
        assert result['state_hypothesis']==dict(sleep_detail=sleep)
        assert result['merged_explanations']==[dict(sleep_detail=sleep)]
        assert result['impact_duration_ns'] is None and result['status']==status
    assert page==before


def test_enabled_llm_retains_its_scoped_tool_plan(tmp_path,monkeypatch):
    from test_native_tool_boundary import unresolved,call
    execute=native_unit.execute
    def frame_request(request):
        return execute(dict(request,output_profile='report',final_frame_results=True,frame_cards_only=True,defer_frame_explanations=True))
    monkeypatch.setattr(native_unit,'execute',frame_request)
    outcome=unresolved(tmp_path)
    assert len(call('plan',outcome,state={})['plan']['codrax'])==1


def test_actual_trace_task_publishes_final_cards_without_old_checkpoints(tmp_path):
    from perfsage.vnext import window_tasks
    from perfsage.vnext.result_store import ResultReader
    from test_native_unit_sources_production import TRACE
    trace=tmp_path/'actual.ftrace';trace.write_text(TRACE,encoding='utf8')
    workspace=tmp_path/'workspace'
    from perfsage.vnext.configuration import load_configuration
    configuration=load_configuration()
    configuration.update(analysis_intensity='low',trace_streamer=dict(enabled=False),llm=dict(enabled=False),codrax=dict(enabled=False))
    configuration['jank_detection']['mode']='frame_duration'
    task=window_tasks.submit_trace_task(workspace,'frame-card-task',[str(trace)],configuration=configuration)
    result=window_tasks.execute_window_task(workspace,task['run_id'],execution_workers=1)
    assert result['status']=='completed'
    paths=list(workspace.rglob('analysis.json'))
    assert len(paths)==1
    reader=ResultReader(paths[0]);metadata=reader.read_metadata()
    assert metadata['frame_card_schema']==SCHEMA
    assert all(row.get('frame_card') for row in reader.iter_findings())
    assert not list(workspace.rglob('native-unit-checkpoints'))
    assert not list(workspace.rglob('native-history-input.json'))


def test_report_preserves_visible_page_counts_input_notice_and_scope_warning(tmp_path):
    sources=[dict(source_id='target',side='target',sha256='a',status='observed',
                  application_check=dict(status='observed',requested_application='app',analysis_kind='trace')),
             dict(source_id='baseline',side='baseline',sha256='b',status='observed',analysis_skipped='target_no_jank'),
             dict(source_id='invalid',side='target',sha256='c',status='unsupported',skipped_invalid=True)]
    page=dict(frame_key='frame',app_name='app',test_scene_name='case',atom_scene_operation='op',
              target=dict(analysis_results=[],problem_causes=[]),baseline_match=dict(matched=False))
    row=dict(observation_id='frame',source_id='target',side='target',thread_id=1,start_ns=0,end_ns=10,
             metric_kind='jank',metric_id='metric',count=1,frame_result_complete=True,
             scope=dict(application='app',page_name='home'),frame_card=page)
    manifest=dict(run_id='run',sources=sources,config={})
    request=dict(unit_identity='unit',analysis_fingerprint='fp',implementation={},manifest=manifest)
    result=dict(unit_identity='unit',analysis_fingerprint='fp',analysis=dict(status='succeeded',
        frame_result_schema='completed-frame-results/1',frame_card_schema=SCHEMA,sources=sources,findings=[row]),
        receipt=dict(source_identities=sources))
    ref=completed_frames.save(tmp_path,request,result,nullcontext,lambda:False)
    report=compose(manifest,[ref],'fp',{},cancelled=lambda:False)
    try:
        assert report['coverage']['invalid_traces']==1
        assert report['overview']['page_distribution'][0]['page_name']=='home'
        assert report['overview']['application_checks'][0]['message'].startswith('已检查 app')
        assert report['overview']['version_comparison']['count_comparison_available'] is False
    finally:report['findings'].close()
