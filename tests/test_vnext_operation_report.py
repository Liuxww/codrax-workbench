import copy
from perfsage.vnext.operation_report import project_frames,previews
from perfsage.vnext.legacy_report_adapter import _scope


def fixture():
    sources=[dict(source_id=sid,side=side,path=sid+'.ftrace',data_directory='/synthetic/'+sid,capture_name=sid)
             for sid,side in [('target-A','target'),('target-B','target'),('baseline-A','baseline')]]
    raw={source['source_id']:{'functions':{'42':[
        dict(name='Choreographer#doFrame 1',start_ns=1000000000,end_ns=1090000000),
        dict(name='Choreographer#doFrame 2',start_ns=1200000000,end_ns=1210000000)]}} for source in sources}
    scopes=[dict(side=source['side'],data_directory=source['data_directory'],test_case_name='case<1>',
        test_case_execution_id='01',operation_name='scroll',operation_index=1,start_us=990000,end_us=1300000,time_domain='trace') for source in sources]
    metrics=[dict(source_id='target-A',metric_kind='jank',locations=[dict(thread_id=42,start=1000000000)])]
    return raw,sources,scopes,metrics


def test_complete_operation_chart_pairs_all_fragments_with_normal_frames():
    raw,sources,scopes,metrics=fixture();original=copy.deepcopy(raw)
    facts=project_frames(raw,sources,scopes,metrics,'frame_duration')
    assert len(facts['rows'])==6 and sum(row['is_jank'] for row in facts['rows'])==1
    assert all(row['scope']['operation_start_us']==990000 for row in facts['rows'])
    page=previews(dict(operation_frame_observations=facts,sources=sources))['pages']['operation']
    assert page.count('class="timeline-overview"')==1
    assert '<div class="frame-timeline scope-comparison">' in page
    assert '<section class="timeline-trial operation-execution" data-operation-capture="01"><h3>' in page
    assert '<details class="timeline-trial"' not in page
    assert 'id="application-filter"' in page and 'id="case-filter"' in page
    assert 'scope-shell' not in page
    assert 'case&lt;1&gt;' in page and 'case<1>' not in page
    assert '不代表已确认逐帧对应' in page and raw==original
    assert '目标 <strong>4</strong> 帧' in page and '基线 <strong>2</strong> 帧' in page
    assert 'target-A' in page and 'target-B' in page and 'baseline-A' in page


def test_all_executions_are_visible_under_one_operation():
    raw,sources,scopes,metrics=fixture()
    facts=project_frames(raw,sources,scopes,metrics,'frame_duration')
    second=copy.deepcopy(facts['rows'][0]);second['scope']['test_case_execution_id']='02'
    facts['rows'].append(second)
    page=previews(dict(operation_frame_observations=facts,sources=sources))['pages']['operation']
    assert 'data-operation-execution' not in page
    assert 'data-operation-capture="02" hidden' not in page
    assert 'data-operation-capture="01" hidden' not in page
    assert page.count('<article ')==1
    assert '<h3>执行 01</h3>' in page and '<h3>执行 02</h3>' in page
    assert page.count('class="timeline-overview"')==2


def test_focus_is_local_deduplicated_and_candidates_stay_unconfirmed():
    raw,sources,scopes,metrics=fixture()
    facts=project_frames(raw,sources,scopes,metrics,'frame_duration')
    findings=[dict(observation_id=identity,physical_execution_identity='physical-'+identity,scope=dict(test_case_execution_id=execution),hypotheses=[
        dict(mechanism='function_load',status='supported'),
        dict(mechanism='candidate',status='supported',source='llm')]) for identity,execution in [('one','01'),('two','02')]]
    def frame(identity,case='case<1>'):
        return dict(frame_key=identity,app_name='应用未确认',test_scene_name=case,operation_ordinal=1,atom_scene_operation='scroll',target=dict(analysis_results=[
            dict(root_cause='measure高负载',root_cause_id='function_load',evidence='Running 88ms'),
            dict(root_cause='模型候选',root_cause_id='candidate',evidence='<候选>')]))
    result=dict(operation_frame_observations=facts,sources=sources,findings=findings)
    page=previews(result,frame_items=[frame('one'),frame('one'),frame('two'),frame('else','other-case')])['pages']['operation']
    assert page.count('measure高负载 <small>已取证问题')==1
    assert '2 个目标帧观测 · 2 次执行' in page
    assert '模型候选 <small>待确认结论 / 候选' in page
    assert '&lt;候选&gt;' in page
    assert '3 个目标帧观测' not in page


def test_missing_metric_in_other_detection_mode_stays_unknown():
    raw,sources,scopes,metrics=fixture()
    facts=project_frames(raw,sources,scopes,metrics,'present_fence')
    assert sum(row['is_jank'] is None for row in facts['rows'])==5
    assert '#d6a545' in previews(dict(operation_frame_observations=facts,sources=sources))['pages']['operation']


def test_focus_counts_physical_executions_across_groups_and_traces():
    from perfsage.vnext.operation_report import _focus
    frames=[dict(frame_key=identity,target=dict(analysis_results=[dict(
        root_cause='高负载',root_cause_id='function_load')])) for identity in ('a','b','c')]
    findings={identity:dict(scope=dict(test_case_execution_id='01'),
        physical_execution_identity=physical,hypotheses=[])
        for identity,physical in [('a','group-A/case/01'),('b','group-A/case/01'),
                                   ('c','group-B/case/01')]}
    page=_focus(frames,findings)
    assert '3 个目标帧观测 · 2 次执行' in page
    assert '3 次执行' not in page


def test_focus_legacy_execution_label_does_not_prove_physical_count():
    from perfsage.vnext.operation_report import _focus
    frame=dict(frame_key='a',target=dict(analysis_results=[dict(root_cause='原因未明确')]))
    page=_focus([frame],{'a':dict(scope=dict(test_case_execution_id='01'))})
    assert '执行次数未确认（部分记录仅保存执行编号）' in page
    assert '1 次执行' not in page


def test_missing_scope_and_cap_do_not_claim_full_coverage():
    raw,sources,scopes,metrics=fixture()
    assert project_frames(raw,sources,[],metrics,'frame_duration') is None
    facts=project_frames(raw,sources,scopes[:1],metrics,'frame_duration',limit=3)
    assert facts['omitted']==0 and facts['unscoped']==4 and len(facts['rows'])==2


def test_local_catalog_aliases_reach_report_scope():
    scope=_scope({'scope':{'test_case_name':'case','operation_name':'scroll','operation_index':2}})
    assert scope['test_scene_name']=='case' and scope['operation_ordinal']==2


def test_engine_preserves_operation_frames_through_report(tmp_path):
    from perfsage.vnext.engine import create_run, analyze_run
    from report_oracle import render
    trace=tmp_path/'a.ftrace'
    trace.write_text(
        'com.example.app-10 ( 10) [000] .... 1.000000: sched_switch: prev_pid=20 prev_state=R ==> next_pid=10\n'
        'com.example.app-10 ( 10) [000] .... 1.000001: tracing_mark_write: B|10|Choreographer#doFrame 100\n'
        'com.example.app-10 ( 10) [000] .... 1.120001: tracing_mark_write: E\n',encoding='utf-8')
    tools=tmp_path/'tools';tools.mkdir()
    (tools/'scope_catalog.py').write_text(
        'import argparse,json\n'
        'p=argparse.ArgumentParser();p.add_argument("--request-json");p.add_argument("--result-json");a=p.parse_args()\n'
        'json.dump([dict(test_case_name="case",execution_id="1",operation_name="open",start_us=1000000,end_us=1200000)],open(a.result_json,"w"))\n',encoding='utf-8')
    run=create_run([trace],tmp_path/'workspace',jank_mode='frame_duration',tool_dir=tools,workers=1)
    result=analyze_run(run,workers=1)
    assert result['operation_frame_observations']['rows'][0]['is_jank'] is True
    assert 'timeline-overview' in render(result)
