from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from perfsage.vnext import operation_independent as independent
from perfsage.vnext.attribution_review import priority_basis, apply_comparisons
from perfsage.vnext.version_graph import OPERATION_PRIORITY


@pytest.mark.parametrize('platform,fmt', [('aosp','text_ftrace'),('guest','text_ftrace'),('guest','openharmony_sys'),
                                          ('harmony','text_ftrace'),('host','text_ftrace')])
def test_switch_after_window_closes_last_callback_without_extending_its_cpu(tmp_path,platform,fmt):
    from test_native_small_lock_wait import wait_trace
    from test_native_parallel_1_sources_scopes import _config
    if fmt=='openharmony_sys':
        from test_sys_native_facts import capture, sw
        # Keep a single CPU on this SYS page. The normal wait fixture
        # interleaves two CPUs and cannot close every main-thread interval.
        path=capture(tmp_path/'guest.sys',[
            (990000000,'sched_switch',100,sw(0,100)),
            (1000002000,'print',100,dict(buf='B|100|Choreographer#doFrame 42')),
            (1100000000,'print',100,dict(buf='E')),
            (1110000000,'sched_switch',100,sw(100,0,'S'))],
            names={100:'com.example.app'},processes={100:100})
    else:
        path=wait_trace(tmp_path,fmt,8)
    aosp=platform in ('aosp','guest')
    name='Choreographer#doFrame 42'
    if not aosp:
        marker='H:ReceiveVsync name:WM_100 now:1000000000 vsyncId:42'
        path.write_text(path.read_text(encoding='utf8').replace(name,marker),encoding='utf8')
        name=marker
    source=dict(source_id='s',path=str(path),platform='harmony' if platform=='host' else platform,format=fmt)
    inputs=SimpleNamespace(configuration=dict(_config(),frame_platform=source['platform']),
                           borrow=lambda ids,check:nullcontext({'s':source}))
    start=1_000_000_000 if fmt=='text_ftrace' else 2_000_000_000
    spec=dict(thread_id=100,frame_platform=1 if aosp else 2,functions=[name],scheduler=1,
              lock_scan=int(aosp),lock_wait_min_ns=1000000)
    query=dict(source_id='s',platform=platform,start_ns=start,end_ns=start+105_000_000,series=spec)
    data=independent._samples(inputs,'com.example.app',query,lambda:None)
    assert data.get('samples'),data
    frame=next(s for s in data['samples'] if int(s['vsync'])==42)
    assert frame['end_ns']==start+100_000_000
    # In the text fixture: [0.002,2), [10,11), [16,20), [90,100) ms.
    assert frame['running_ns']==(99_998_000 if fmt=='openharmony_sys' else 16_998_000),frame
    assert frame['points'][name]['exclusive_running_ns']>0
    if aosp:
        assert frame['lock_complete']
    else:
        assert 'locks' not in frame


def test_independent_series_do_not_use_selected_candidate_or_missing_as_zero():
    def sample(i,cpu,wall):
        point=dict(scan_complete=True,observed_calls=1,summed_wall_ns=wall,exclusive_running_ns=cpu)
        return dict(vsync=i,start_ns=i,end_ns=i+1,points={'measure':point})
    target=dict(scope={'do_frame_start_ns':1},frame_metrics={'vsync_id':1})
    series=dict(target=dict(samples=[sample(1,12_000_000,21_000_000)]),
                baseline=dict(scan_complete=True,samples=[sample(2,1000,5000),sample(3,4_000_000,10_000_000)]))
    def compare():
        return independent._observation(target,'point','measure',series,{},False)
    assert compare()['baseline_peak_vsync']==3 and '8.000 ms' in compare()['headline']
    series['target']['samples'][0]['points']['measure']['exclusive_running_ns']=None
    assert '11.000 ms' in compare()['headline'] and '墙钟' in compare()['observation']
    series['baseline']['samples'].pop()
    assert compare()['status']=='unknown'


def test_selected_fallback_is_paired_and_unmatched_never_borrows_cross_execution(tmp_path):
    import json
    f=dict(conclusions=[dict(root_cause_id='cpu_supply')],comparison={'matched':True,'reason':'最长兜底'},
           metric_kind='jank',side='target',observation_id='T',thread_id=1,source_id='t',start_ns=1,end_ns=5,
           scope=dict(application_environment='guest'),frame_metrics={'vsync_id':1})
    assert not independent.needs_comparison(f)
    assert not independent.needs_comparison(dict(f,comparison={'matched':True}))
    f['comparison']={'matched':False}
    assert independent.needs_comparison(f)
    path=tmp_path/'in.jsonl'
    path.write_text('{}\n'+json.dumps(f)+'\n'+json.dumps(dict(f,side='baseline',source_id='b')),encoding='utf8')
    inputs=SimpleNamespace(sources=dict(t=dict(side='target',test_case_execution_id='1'),
                                        b=dict(side='baseline',test_case_execution_id='2')))
    [result]=independent.compare_unpaired(path,{},inputs,lambda:None,3)
    assert result['reason']=='no_unique_execution_scope'


def test_priority_keeps_baseline_missing_and_preserves_duration_only_rule():
    fact=dict(kind='preanalysis_root',target=dict(affected='5 帧',recorded_impact='25 ms'),
              baseline=dict(affected='2 帧'))
    assert priority_basis(fact)['independent_counts']['delta_frames']==3
    assert priority_basis(fact)['independent_impact']['baseline'] is None
    assert 'independent_counts' not in priority_basis(dict(fact,baseline={}))
    assert '操作间差距' in OPERATION_PRIORITY and 'common_execution_jank' in OPERATION_PRIORITY
    summary=dict(items=[dict(refs=['F1'],priority='P1',text='观察')])
    fact.update(headline='局部峰值',duration_only=True,sample_lead='一次独立观测')
    apply_comparisons(summary,{'F1':fact})
    assert summary['items'][0]['priority']=='P3'
    assert '非逐帧差' in summary['items'][0]['text']


@pytest.mark.parametrize('slots_used',[1,5])
def test_same_app_control_only_uses_spare_capacity(monkeypatch,slots_used):
    from perfsage.vnext import analysis_focus, summary_agent

    def op(key,count,delta,app='app'):
        return dict(operation_id=key,app_name=app,test_scene_name=key,atom_scene_operation='open',
                    target_count=count,baseline_count=count-delta,frame_count_delta=delta)

    async def plan(*args,**kwargs):
        return dict(priorities=[])

    monkeypatch.setattr(summary_agent,'request_operation_json',plan)
    defaults=[op(str(i),17,7) for i in range(slots_used)]
    operations=defaults+[op('flat',13,0),op('tiny',1,0),op('other',20,0,'other')]
    ctx=SimpleNamespace(manifest={'config':dict(workbench_agent_policy='version-goal/12')})
    receipt,selected=analysis_focus.plan(ctx,{'enabled':True},operations,defaults,lambda:None)
    assert receipt['selected']==[r['operation_id'] for r in defaults]+(['flat'] if slots_used==1 else [])
    assert len(selected)<=receipt['operation_limit']


@pytest.mark.parametrize('thinking',[None,'enabled'])
def test_version_length_repair_preserves_explicit_thinking(monkeypatch,thinking):
    import asyncio
    from openai import LengthFinishReasonError
    from perfsage.vnext import summary_agent, version_graph

    calls=[]
    async def investigate(model,prompt,evidence,invoke,check):
        calls.append(model.extra_body)
        if len(calls)==1:
            raise LengthFinishReasonError(completion=SimpleNamespace(usage=None))
        return {'recovered':True}

    monkeypatch.setattr(version_graph,'investigate',investigate)
    endpoint=dict(url='https://offline.invalid/chat/completions',model='deepseek-flash',api_key='offline')
    if thinking:
        endpoint['thinking']=thinking
    result=asyncio.run(summary_agent.request_report_json(dict(endpoints=[endpoint]),'test',
        dict(scope='version',catalog={}),lambda:None,max_tokens=8192,max_tokens_after_truncation=16384,
        repair_validation=True))
    assert result=={'recovered':True}
    assert [r['max_tokens'] for r in calls]==[8192,16384]
    assert calls[0].get('thinking',{}).get('type')==thinking
    assert calls[1]['thinking']['type']==(thinking or 'disabled')


@pytest.mark.parametrize('duplicate,layer,expected',[(False,'guest','observed'),(True,'guest','unknown'),
                                                     (False,'harmony','unknown')])
def test_baseline_without_jank_needs_confirmed_scope_and_distinct_capture(tmp_path,monkeypatch,duplicate,layer,expected):
    import json
    f=dict(conclusions=[dict(root_cause_id='io_blocking',root_group_ref='io',thread_id=1)],
           metric_kind='jank',side='target',observation_id='T',thread_id=1,source_id='t',start_ns=1,end_ns=5,
           scope=dict(application_environment='guest'),frame_metrics={'vsync_id':1})
    path=tmp_path/'in.jsonl'
    path.write_text('{}\n'+json.dumps(f),encoding='utf8')
    decision=dict(execution_id='e',status='comparable',paired_sources=dict(target='t',baseline='b'),
                  operation_windows=dict(t=[1,5],b=[1,6]),behavior=dict(application_scope=dict(status='confirmed',
                  target=dict(main_thread=dict(thread_id=1)),baseline=dict(main_thread=dict(thread_id=2)))))
    row=dict(app_name='app',operation_evidence=dict(execution_flow=dict(executions=[decision])))
    inputs=SimpleNamespace(sources=dict(t=dict(side='target',sha256='abc',test_case_execution_id='e'),
        b=dict(side='baseline',sha256='abc' if duplicate else 'xyz',test_case_execution_id='e',frame_platform=layer)))
    def measure(inputs,app,query,check):
        return dict(samples=[dict(vsync=1,start_ns=1,end_ns=4,io_wait_ns=2 if query['source_id']=='t' else 1)])
    monkeypatch.setattr(independent,'_samples',measure)
    [result]=independent.compare_unpaired(path,row,inputs,lambda:None,3)
    assert result['status']==expected
    if expected=='observed':
        assert result['scope']=='operation' and result['ranges']['baseline']['thread_id']==2


def test_paired_version_rank_does_not_compete_with_its_own_independent_total():
    from perfsage.vnext.attribution_review import version_priority_fact

    fact=dict(kind='preanalysis_root',recorded_impact_delta='76.935 ms',
              target=dict(affected='4 帧',recorded_impact='86.935 ms'),
              baseline=dict(affected='1 帧',recorded_impact='10 ms'),
              pair_summary=dict(wait_title='代表帧锁等待增加 28.111 ms'))
    rank=version_priority_fact(fact)
    assert rank['priority_basis']['representative_wait']==fact['pair_summary']['wait_title']
    assert 'recorded_impact_delta' not in rank and 'recorded_impact' not in rank['target']
    assert rank['priority_basis']['independent_counts']['delta_frames']==3
    assert fact['target']['recorded_impact']=='86.935 ms'
    fact.pop('pair_summary')
    assert version_priority_fact(fact)['recorded_impact_delta']=='76.935 ms'


def test_default_comparison_explains_distinct_frames_and_folds_secondary_measurements():
    from perfsage.vnext.operation_story import comparison_focus
    row = dict(target_count=4, baseline_count=2, operation_statistics=dict(comparison_coverage=dict(
        common_executions=2, comparable_frame_count_delta=2, excluded_test_execution_frames=0)))
    facts = {i:dict(root_group_ref=i) for i in 'abcde'}
    facts['d'] = dict(source='native_frame_difference', metric='锁竞争', state='sleep')
    summary = dict(presentation='evidence_details', overview=dict(refs=['a']), items=[
        dict(refs=[r],priority=p) for r,p in zip(facts,['P1','P2','P2','P2','P3'])])
    pair = dict(target_frame='x',baseline_frame='u',baseline_status='normal',target_vsync=5,baseline_vsync=6,
                issue_measurements=[dict(group='b',amounts=[8000000,2000000]),dict(group='c',amounts=[12000,0])])
    # A different execution can repeat the same VSync. Aggregate contributions must not double-count it.
    lock = dict(target_frame='y',baseline_frame='v',baseline_status='normal',target_vsync=5,baseline_vsync=6,
                metric='锁竞争',state='sleep',delta_ns=12000000)
    shared = dict(target_frame='z',baseline_frame='w',baseline_status='jank')
    evidence = dict(preanalysis_pair_differences=[pair,pair,shared,lock],focus_questions=[dict(id='goal')])
    comparison_focus(row,evidence,summary,facts)
    review = summary.pop('jank_review')
    assert (review['normal_pairs'],review['shared_pairs']) == (2,1)
    assert review['support_indices'] == [2,4] and len(summary['items']) == 5
    assert '6.000 ms' in review['examples'][1] and '12.000 ms' in review['examples'][3]
    assert '尚未核实哪些差异导致新增丢帧' in review['text']
    assert '2 帧对应正常基线（其中 2 帧在下文列出的具体环节耗时增加）' in review['text']
    assert '1 帧缺少直接对照' in review['text'] and '基线另有 1 个丢帧' in review['text']
    comparison_focus(row,dict(evidence,focus_questions=[dict(id='Q1')]),summary,facts)
    assert 'jank_review' not in summary
    row['operation_statistics']['comparison_coverage']['excluded_test_execution_frames']=1
    comparison_focus(row,evidence,summary,facts)
    assert 'jank_review' not in summary


def test_estimates_and_signed_differences_remain_bound_to_their_own_refs():
    from perfsage.vnext.operation_summary import unbound_quantities
    profile=dict(source='supply_breakdown',profile=dict(cluster=52883290,frequency=42686436))
    assert not unbound_quantities('核簇 52.883 ms，频率 42.686 ms',[profile])
    assert unbound_quantities('共 1 帧',[profile])
    pair=dict(kind='measurement',source='paired_state_deltas',scope='paired_frame',target_frame='x',
              baseline_frame='b',differences=dict(running='-47.305 ms'))
    assert not unbound_quantities('1 帧减少 47.305 ms',[pair])
    assert unbound_quantities('增加 47.305 ms',[pair])
    assert unbound_quantities('估算 52.883 ms',[pair])


def test_no_comparable_operation_stage_is_not_a_cpu_collection_failure():
    from perfsage.vnext import analysis_focus, resource_review
    row=dict(operation_evidence=dict(execution_flow=dict(scope_catalog_status='not_installed',executions=[])))
    updated=analysis_focus.measure(row,[dict(metric='jank',markers=[],system_resources=True)],None,lambda:None)
    check=dict(operation_id='o',goals={},gaps=[])
    text=resource_review.version_review([check],{'o':dict(updated,atom_scene_operation='启动')})
    assert text==''
    detail=updated['operation_evidence']['resource_review']['text']
    assert '操作目录工具不可用' in detail and '未执行' in detail
    assert check['goals']['system_resources']['status']=='unavailable'


def test_version_links_original_scene_only_when_unambiguous_and_cited():
    from perfsage.vnext.operation_summary import version_findings_html
    from perfsage.vnext.finding_evidence import operation_key
    rows=[dict(test_scene_name='甲_容器重启后冷启动_DH',atom_scene_operation='未提供操作'),
          dict(test_scene_name='乙_后台销毁后冷启动_DH',atom_scene_operation='未提供操作')]
    ir=dict(overview=dict(text='容器重启后冷启动与后台销毁后冷启动。',refs=['F1']),
            bindings=dict(F1=dict(operation_id=operation_key(rows[0]))),items=[])
    html=version_findings_html(ir,rows,{})
    assert '甲_容器重启后冷启动_DH</a>' in html and 'data-version-operation-row="0"' in html
    assert 'data-version-operation-row="1"' not in html
    rows.append(dict(rows[0],app_name='other'))
    assert '<a ' not in version_findings_html(ir,rows,{})
