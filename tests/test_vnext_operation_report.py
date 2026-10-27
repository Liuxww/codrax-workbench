import copy
from perfsage.vnext.operation_report import previews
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










def test_focus_displays_saved_patterns_instead_of_root_counts():
    from perfsage.vnext.operation_report import _focus
    candidate=dict(pattern_id='explicit_predecessor_backlog',status='needs_evidence',
                   semantic_evidence=[dict(task='new',predecessor_task='old',queue='queue')],
                   missing=['consumer'],counterevidence=[])
    page=_focus([candidate])
    assert '前序任务积压跨越后续帧' in page and '前序任务：old' in page
    assert '模式候选，仍需补证据' in page and '待补证据' in page
    assert '暂无跨帧规律结论' in _focus([])


def test_pattern_references_require_exact_target_source_and_operation():
    from perfsage.vnext.operation_report import _operation_candidates
    scope=dict(application_name='app',test_case_name='case',operation_index='1',operation_name='scroll')
    finding=dict(side='target',source_id='real',scope=scope)
    candidate=dict(scope_refs=[dict(side='target',source_id='wrong',observation_id='f')])
    summary=dict(schema='cross-frame-opportunities/1',candidates=[candidate])
    assert not _operation_candidates(summary,{'f':finding})
    candidate['scope_refs'][0]['source_id']='real'
    assert _operation_candidates(summary,{'f':finding})[('app','case',1,'scroll')]==[candidate]


def test_local_catalog_aliases_reach_report_scope():
    scope=_scope({'scope':{'test_case_name':'case','operation_name':'scroll','operation_index':2}})
    assert scope['test_scene_name']=='case' and scope['operation_ordinal']==2


def test_case_distribution_uses_native_totals_and_sorts_without_sample_counting():
    from perfsage.vnext.operation_report import _case_distributions
    groups={('app','case',1,'open'):[],('app','case',2,'scroll'):[],('app','case',3,'later'):[]}
    locators={('s','case',1,'open'):'app',('s','case',2,'scroll'):'app'}
    rows=[dict(business_identity=dict(test_case_name='case',operation_index=str(i),operation_name=name),
               target_execution_count=2,baseline_execution_count=0,target_anomaly_frames=count,
               baseline_anomaly_frames=0,target_unmeasured_frames=0,baseline_unmeasured_frames=0,
               executions=[dict(source_id='s',frame_count=1)]) for i,name,count in [(1,'open',12),(2,'scroll',900)]]
    before=copy.deepcopy(rows)
    html=_case_distributions(rows,groups,locators,True)
    assert html.index('<td>scroll</td>')<html.index('<td>open</td>')
    assert '<td>900</td><td>未测量</td>' in html
    assert '第2步“scroll”' in html and '目标丢帧量最高（900帧）' in html
    assert '<td>later</td><td>未测量</td>' in html
    assert '部分操作未测量，问题集中范围尚不完整' in html
    assert rows==before


def test_case_distribution_rejects_mixed_apps_and_duplicate_aggregate_ownership():
    from perfsage.vnext.operation_report import _case_distributions
    groups={('app','case',1,'open'):[],('foreign','case',1,'open'):[]}
    locators={('s','case',1,'open'):'app',('foreign','case',1,'open'):'foreign'}
    row=dict(business_identity=dict(test_case_name='case',operation_index='1',operation_name='open'),
             target_execution_count=1,target_anomaly_frames=12345,executions=[dict(source_id='s',frame_count=1)])
    mixed=copy.deepcopy(row);mixed['executions'].append(dict(source_id='foreign',frame_count=1))
    assert '12345' not in _case_distributions([mixed],groups,locators,True)
    assert '12345' not in _case_distributions([row,row],groups,locators,True)


def test_case_distribution_single_side_and_escaping():
    from perfsage.vnext.operation_report import _case_distributions
    groups={('app','<case>',1,'<open>'):[]}
    row=dict(business_identity=dict(test_case_name='<case>',operation_index='1',operation_name='<open>'),
             target_execution_count=1,target_anomaly_frames=0,target_unmeasured_frames=2,
             executions=[dict(source_id='s',frame_count=3)])
    html=_case_distributions([row],groups,{('s','<case>',1,'<open>'):'app'},False)
    assert '&lt;case&gt;' in html and '&lt;open&gt;' in html and '<open>' not in html
    assert '基线丢帧' not in html
    assert '已测量的操作尚未记录到目标丢帧' in html
    assert '<td>0</td><td>2</td>' in html


def test_distribution_summary_compares_increases_decreases_and_unchanged():
    from perfsage.vnext.operation_report import _distribution_summary
    def measured(target,baseline):
        return dict(target_anomaly_frames=target,baseline_anomaly_frames=baseline,
                    target_execution_count=2,baseline_execution_count=2,
                    target_unmeasured_frames=0,baseline_unmeasured_frames=0)
    rows=[(1,'滑动',measured(9,2)),(3,'打开',measured(4,4)),(2,'切换',measured(3,8))]
    before=copy.deepcopy(rows)
    text=_distribution_summary(rows,True)
    assert '第1步“滑动”由2帧增至9帧' in text
    assert '第2步“切换”由8帧降至3帧' in text
    assert '数量持平的操作为第3步“打开”（4帧）' in text
    assert '重点关注第1步“滑动”' in text
    assert rows==before


def test_distribution_summary_keeps_unknowns_and_unequal_executions_explicit():
    from perfsage.vnext.operation_report import _distribution_summary
    complete=dict(target_anomaly_frames=5,baseline_anomaly_frames=0,target_execution_count=2,
                  baseline_execution_count=1,target_unmeasured_frames=0,baseline_unmeasured_frames=0)
    incomplete=dict(complete,target_anomaly_frames=99,target_unmeasured_frames=1)
    text=_distribution_summary([(2,'缺证',incomplete),(1,'可比',complete),(3,'未测',None)],True)
    assert '第1步“可比”由0帧增至5帧' in text
    assert '第2步“缺证”、第3步“未测”存在未测量或状态待确认的帧' in text
    assert '第2步“缺证”由0帧增至99帧' not in text
    assert '两侧执行次数不同' in text and '不能直接认定性能劣化或改善' in text


def test_distribution_summary_ties_zero_and_single_side():
    from perfsage.vnext.operation_report import _distribution_summary
    row=dict(target_anomaly_frames=3,baseline_anomaly_frames=3,target_execution_count=1,
             baseline_execution_count=1,target_unmeasured_frames=0,baseline_unmeasured_frames=0)
    text=_distribution_summary([(1,'甲',row),(2,'乙',row)],True)
    assert '各3帧' in text and '未呈现单一集中操作' in text
    zero=dict(row,target_anomaly_frames=0)
    assert '由3帧降至0帧' in _distribution_summary([(1,'甲',zero)],True)
    single=_distribution_summary([(1,'甲',row)],False)
    assert '基线' not in single and '增至' not in single and '降至' not in single


def test_engine_keeps_jank_operation_binding_without_operation_page(tmp_path):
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
    assert result['operation_page_enabled'] is False
    assert 'operation_frame_observations' not in result
    assert result['findings'][0]['scope']['operation_name']=='open'
    html=render(result)
    assert 'id="page-operation"' not in html
    assert 'id="unifiedOperationDashboard"' not in html
    assert 'globalThis.PerfSageOperationEvidence =' not in html
    assert 'id="page-frame"' in html
