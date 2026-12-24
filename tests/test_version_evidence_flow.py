"""Saved operation evidence, version publication and retry boundaries."""
from contextlib import nullcontext
import asyncio
import json
from types import SimpleNamespace

import pytest

from perfsage.vnext import operation_summary as operation, version_summary as version
from perfsage.vnext.summary_llm import InvalidSummaryResponse


def sample(name='启动', app='app'):
    return dict(app_name=app, test_scene_name='case', atom_scene_operation=name,
        operation_statistics=dict(retained_statistics=[dict(title='主线程负载', root_cause_id='function_load',
            root_group_ref='load', statistics=dict(target_frames=1, target_ns=3000000))]),
        operation_evidence=dict(execution_flow=dict(executions=[{}]),
            operation_summary=dict(input_id='draft', overview=dict(text='旧稿', refs=['F1']),
                items=[dict(text='未核实的描述', refs=['F1'])], validation_warning='overview')),
        agent_analysis=dict(status='succeeded', frame_comparisons=[
            dict(investigation_id='interval', comparison_id='pair', target_observation_id='frame',
                 status='succeeded', target_frame=dict(observation_id='frame', vsync_id=148288))]))


def publish(tmp_path, monkeypatch, rows, *, settings=None):
    from perfsage.vnext import version_comparison_scope
    account = dict(status='verified', original=3, remaining=3, comparable=dict(target=5,baseline=5,delta=0),
                   unverified=dict(target=7,baseline=4,delta=3),operation_behavior=[])
    def saved_account(path, *args, input_digest):
        input_digest.update(path.read_bytes())
        return account, {}
    monkeypatch.setattr(version_comparison_scope, 'account', saved_account)
    path=tmp_path/'version-input.jsonl'
    path.write_text('{}\n', encoding='utf8')
    context=SimpleNamespace(run=tmp_path, publication_guard=nullcontext, manifest=dict(run_id='test',
        config=dict(report_summary_scope='version',summary_architecture='langchain-framewise-codrax/1')))
    result=dict(report_layout=dict(has_baseline=True),overview=dict(operation_comparison=dict(rows=rows),
        version_comparison=dict(target_frame_count=12,baseline_frame_count=9,frame_count_delta=3)))
    return version.add_investigation(context,result,(path,1),settings,allow_trace_supplement=False
                                     )['overview']['agent_version_summary']


@pytest.mark.parametrize('cause',['invalid_response','no_model','no_evidence'])
def test_fallback_preserves_scope_and_failure(tmp_path,monkeypatch,cause):
    async def reject(*args):
        assert cause=='invalid_response'
        raise InvalidSummaryResponse('invalid operation summary fields')
    monkeypatch.setattr(operation,'request_version_findings',reject)
    row=sample()
    if cause=='no_evidence':
        del row['operation_statistics']
    settings=None if cause=='no_model' else dict(endpoints=[dict(id='test')])
    summary=publish(tmp_path,monkeypatch,[row],settings=settings)
    assert summary['status']=='succeeded'
    assert summary['synthesis_reason']==cause
    assert summary['investigated_operation_count']==1
    assert '目标 12 帧，基线 9 帧' in summary['html']
    assert '可比' not in summary['html']
    assert '未核实的描述' not in summary['html']
    assert 'data-version-operation-row="0"' in summary['html']
    saved=json.loads(next(tmp_path.glob('version-investigation-*/completed.json')).read_text(encoding='utf8'))
    assert saved['summary']==summary
    if cause=='invalid_response':
        assert summary['synthesis_status']=='partial'
        assert saved['error']['type']=='InvalidSummaryResponse'
        assert 'invalid operation summary fields' in saved['error']['message']
    else:
        assert saved['error'] is None


def test_finding_links_survive_order_change_but_not_replacement():
    from perfsage.vnext.finding_evidence import resolve_source, version_source
    row=sample()
    evidence=row['operation_evidence']
    fact=dict(kind='measurement',metric='measure',difference='+3.000 ms',investigation_id='one',
              receipt_id='receipt',scope='paired_frame',frames={'obs':148288})
    def save(ref, revision):
        summary=dict(overview=dict(text='已量测',refs=[ref]),items=[dict(text='测量慢',refs=[ref])])
        return operation._finish_operation(row,evidence,summary,
            {ref:dict(fact,allowed_claims=['measurement']),'F3':dict(kind='not_cited')},
            'revised',revision,{},None)
    first=save('F1','input-one')
    second=save('F2','input-two')
    def ir(item):
        return item['operation_evidence']['operation_summary']['finding_ir']
    assert set(ir(first)['bindings'])=={'F1'}
    assert ir(first)['items'][0]['finding_id']==ir(second)['items'][0]['finding_id']
    source=version_source(first,fact)
    assert source['operation_refs']==['F1']
    assert resolve_source(first,source)['receipt_id']=='receipt'
    assert resolve_source(second,source) is None
    assert resolve_source(dict(first,app_name='other'),source) is None
    assert 'operation_refs' not in version_source(row,fact)
    tool=save('T7','tool-input')
    assert resolve_source(tool,version_source(tool,fact))['frames']=={'obs':148288}
    assert 'fact' not in ir(tool)['bindings']['T7']


def test_fallback_shows_only_bound_findings_for_verified_increase():
    from perfsage.vnext.finding_evidence import operation_key
    rows=[sample('启动'),sample('滑动')]
    first,second=map(operation_key,rows)
    account=dict(status='verified',comparable_operations=[dict(operation_id=first,delta=7),dict(operation_id=second,delta=0)])
    citations=[dict(operation_id=first,origin='operation_finding',title='I/O 等待增加 <文件未定位>'),
               dict(operation_id=second,origin='operation_finding',title='其他问题'),
               dict(operation_id=first,origin='published_text',title='未经核实')]
    preview=version._saved_findings_preview(account,rows,citations)
    assert 'data-version-operation-row="0"' in preview and '净增 7 帧' in preview
    assert 'I/O 等待增加 &lt;文件未定位&gt;' in preview and '尚未核实' in preview
    assert '其他问题' not in preview and '未经核实' not in preview
    assert not version._saved_findings_preview(dict(account,status='unverified'),rows,citations)


def test_same_display_name_distinct_version_sources(monkeypatch):
    rows=[sample(app=app) for app in ('one','two')]
    async def request(settings,facts,prior,check,catalog):
        assert len({f['operation'] for f in facts.values()})==2
        return dict(overview=dict(text='两个操作分别观察到负载。',refs=['F1','F2']),
                    items=[dict(text='两项均有负载记录。',refs=['F1','F2'])])
    monkeypatch.setattr(operation,'request_version_findings',request)
    result=operation.synthesize_version(rows,{'offline':True},lambda:None)
    bindings=result['finding_ir']['bindings']
    assert bindings['F1']['operation_id']!=bindings['F2']['operation_id']
    assert bindings['F1']['evidence_id']!=bindings['F2']['evidence_id']


@pytest.mark.parametrize('grade,status,baseline,admitted', [
    ('matched','attribution_allowed','measured',True),
    ('matched','attribution_allowed','measured_zero',True),
    ('matched','attribution_allowed','assumed_zero',False),
    ('reference_only','descriptive','measured',False),
    ('unverified','incomparable','measured',False)])
def test_pair_admission_and_interval_coverage(grade,status,baseline,admitted):
    from perfsage.vnext.contract_evaluation import measured_paired_deltas
    row=sample()
    frame=row['agent_analysis']['frame_comparisons'][0]
    source=dict(source_id='trace',frame=dict(tid=88))
    wb=dict(selection=dict(receipt_id='receipt',selection_grade=grade,target=source,baseline=source),
            windows=dict(target=dict(start_ns=0,end_ns=2000000),baseline=dict(start_ns=0,end_ns=2000000)),
            metrics=dict(target=dict(measure=dict(value_ns=2000000))),
            comparison_status=status,deltas=dict(measure=dict(target_ns=2000000,baseline_ns=0,delta_ns=2000000,
            baseline_status=baseline,caliber='closed_sync_span')))
    frame.update(context_basis='paired_frame',investigation_json=dict(
        workbench_frame=wb,contract_evaluation=dict(measured_paired_deltas=measured_paired_deltas(wb))))
    row['agent_analysis']['frame_comparisons'].append(dict(frame,target_observation_id='second'))
    facts,coverage=operation._investigation_facts(row['agent_analysis'],lambda:None)
    assert bool(facts)==admitted
    if admitted:
        assert facts[0]['receipt_id']=='receipt' and facts[0]['difference']=='+2.000 ms'
        assert not facts[0]['frame_cause_confirmed']
    assert coverage['intervals']==1
    summary=version.with_investigation_coverage(dict(html=''),[row],lambda:None)
    counts=summary['investigation_coverage']
    assert counts['intervals_by_status']['succeeded']==1
    assert counts['with_target_measurement']==1 and counts['with_roots']==0
    assert counts['with_measured_paired_deltas']==int(admitted)
    assert counts['with_descriptive_deltas']==int(status=='descriptive')
    assert counts['cited_operations'] is None


def test_version_uses_cited_source_and_links_back_to_exact_operation(tmp_path, monkeypatch):
    from perfsage.vnext.finding_evidence import resolve_source
    row=sample()
    fact=dict(kind='measurement',metric='layout',caliber='wall',scope='paired_frame',
              target='5.000 ms',baseline='2.000 ms',difference='+3.000 ms',target_coverage='complete',
              baseline_coverage='measured',receipt_id='pair-receipt',frames={'first':15})
    row=operation._finish_operation(row,row['operation_evidence'],
        dict(overview=dict(text='布局延迟',refs=['F50']),items=[dict(text='布局耗时增加',refs=['F50'])]),
        {'F50':fact},'revised','revision-one',{},None)
    async def request(settings,facts,prior,check,catalog):
        assert facts['F1']['receipt_id']=='pair-receipt'
        return dict(overview=dict(text='启动阶段布局延迟。',refs=['F1']),
                    items=[dict(text='布局增加 3 ms。',refs=['F1'])])
    monkeypatch.setattr(operation,'request_version_findings',request)
    summary=publish(tmp_path,monkeypatch,[row],settings=dict(endpoints=[dict(id='test')]))
    assert summary['generation_mode']=='langchain_verified_operations'
    source=summary['finding_ir']['bindings']['F1']
    assert source['operation_refs']==['F50'] and source['finding_ids']
    linked,=summary['finding_ir']['operation_findings']
    assert linked['finding_id'] in source['finding_ids'] and linked['refs']==['F1']
    assert linked['input_id']=='revision-one' and linked['text']=='布局耗时增加'
    assert resolve_source(row,source)==fact
    assert summary['investigation_coverage']['cited_operations']==1
    assert 'data-version-operation-row="0"' in summary['html']


def test_version_keeps_drawing_boundary_cited_only_by_operation_overview(tmp_path, monkeypatch):
    from perfsage.vnext.finding_evidence import resolve_source
    row = sample()
    boundary = dict(kind='application_behavior', step=2,
                    drawing_observation='双侧对齐的行为边界为目标 2.150 s 页面显示，基线 2.450 s 页面显示')
    row = operation._finish_operation(row, row['operation_evidence'],
        dict(overview=dict(text='双侧均有页面显示记录', refs=['F9']),
             items=[dict(text='主线程布局负载', refs=['F2'])]),
        {'F9': boundary, 'F2': dict(kind='measurement', metric='layout')}, 'revised', 'revision', {}, None)
    async def request(settings, facts, prior, check, catalog):
        ref, = [key for key, fact in facts.items() if fact.get('drawing_observation')]
        return dict(overview=dict(text='两侧均记录到页面显示。', refs=[ref]),
                    items=[dict(text='主线程布局负载。', refs=['F1'])])
    monkeypatch.setattr(operation, 'request_version_findings', request)
    summary = publish(tmp_path, monkeypatch, [row], settings=dict(endpoints=[dict(id='test')]))
    ir = summary['finding_ir']
    assert resolve_source(row, ir['bindings'][ir['overview']['refs'][0]]) == boundary


def test_version_does_not_merge_reference_or_unmeasured_zero(monkeypatch):
    from perfsage.vnext import summary_agent
    async def request(settings,prompt,payload,check,**kwargs):
        assert payload['shared_measurements']==[]
        return {}
    monkeypatch.setattr(summary_agent,'request_report_json',request)
    import asyncio
    first=dict(kind='measurement',metric='layout',scope='paired_frame',caliber='wall',operation='one',
               target_coverage='complete',baseline_coverage='measured',difference='+3 ms')
    for change in [dict(scope='reference'),dict(baseline_coverage='assumed_zero'),
                   dict(difference='-1 ms'),dict(caliber='cpu'),dict(target_coverage='partial')]:
        second=dict(first,operation='two',**change)
        asyncio.run(operation.request_version_findings({},dict(F1=first,F2=second),[],lambda:None))


def test_large_operation_does_not_hide_another_operation(monkeypatch):
    rows=[sample('启动'),sample('滑动')]
    rows[0]['operation_statistics']['retained_statistics']*=300
    async def request(settings,facts,prior,check,catalog):
        assert [f['operation'] for f in list(facts.values())[:2]]==['启动','滑动']
        return dict(overview=dict(text='两个场景都有负载。',refs=['F1','F2']),items=[])
    monkeypatch.setattr(operation,'request_version_findings',request)
    monkeypatch.setattr(operation,'INPUT_BYTES',9000)
    result=operation.synthesize_version(rows,{'offline':True},lambda:None)
    assert result['delivery']['included_operations']==2 and result['delivery']['omitted_facts']==0
    assert result['delivery']['duplicate_facts']>0
    assert result['html']


def test_retry_replaces_failed_synthesis_and_preserves_disclosure(tmp_path,monkeypatch):
    from perfsage.workbench.report_findings import project
    calls=[]
    async def response(settings,facts,prior,check,catalog):
        calls.append(1)
        if len(calls)==1:
            raise InvalidSummaryResponse('invalid fields')
        return dict(overview=dict(text='目标存在局部负载。',refs=['F1']),items=[])
    monkeypatch.setattr(operation,'request_version_findings',response)
    settings=dict(endpoints=[dict(id='fixture')])
    row=sample()
    first=publish(tmp_path,monkeypatch,[row],settings=settings)
    assert first['synthesis_status']=='partial'
    second=publish(tmp_path,monkeypatch,[row],settings=settings)
    assert second['generation_mode']=='langchain_verified_operations'
    assert publish(tmp_path,monkeypatch,[row],settings=settings)==second
    assert len(calls)==2
    row['operation_evidence']['operation_summary']['input_id']='revised'
    third=publish(tmp_path,monkeypatch,[row],settings=settings)
    assert len(calls)==3
    assert third['finding_ir']['bindings']['F1']['input_id']=='revised'
    records=project(SimpleNamespace(index_start=None),dict(overview=dict(agent_version_summary=third)))
    assert any('参考差异不能用于版本归因' in text for _,_,_,text in records)


def test_rule_fallback_retains_operation_reference(tmp_path,monkeypatch):
    row=sample()
    fact=dict(kind='preanalysis_root',name='布局',target=dict(affected='1 帧'))
    row=operation._finish_operation(row,row['operation_evidence'],
        dict(overview=dict(text='布局',refs=['F8']),items=[dict(text='布局涉及 1 帧。',refs=['F8'])]),
        {'F8':fact},'revised','saved-revision',{},None)
    result=publish(tmp_path,monkeypatch,[row])
    assert result['investigation_coverage']['cited_operations']==1
    source,=result['operation_citations']
    assert source['input_id']=='saved-revision' and source['refs']==['F8'] and source['finding_id']


def measured_operation():
    row=sample()
    row['operation_statistics']['retained_statistics']=[
        dict(title='测量高负载',root_cause_id='function_load',root_group_ref='measure-load',
             statistics=dict(roots=[dict(function='measure')],target_frames=6,target_ns=841375000,
                             baseline_comparison=dict(target_frames=5,target_ns=658509000))),
        dict(title='供给不足',root_cause_id='cpu_supply',root_group_ref='supply',
             statistics=dict(target_frames=2,target_ns=21027000,baseline_comparison=dict(target_frames=0)))]
    frame=row['agent_analysis']['frame_comparisons'][0]
    frame['investigation_json']=dict(roots=[],comparisons=[],workbench_frame=dict(comparison_status='descriptive',
        selection=dict(receipt_id='receipt',selection_grade='reference_only',
                       target=dict(source_id='source',verified=True,frame=dict(frame_id=148288,tid=7))),
        windows=dict(target=dict(start_ns=0,end_ns=200000000,coverage='complete')),
        metrics=dict(target={'function.measure':dict(coverage='complete',caliber='exclusive_running',
                                                       value_ns=168802999)})))
    return row


def test_warning_keeps_independently_verified_slow_points(tmp_path,monkeypatch):
    from perfsage.vnext.finding_evidence import resolve_source
    row=measured_operation()
    result=publish(tmp_path,monkeypatch,[row])
    body=result['html']
    assert body.index('测量高负载') < body.index('目标 12 帧')
    for text in ('6 帧','841.375 ms','5 帧','658.509 ms','182.866 ms','VSync 148288',
                 '独占 CPU 168.803 ms','估算','21.027 ms','全部记录中，目标与基线相差 +3 帧'):
        assert text in body
    assert '缺少可确认' not in body and '未核实的描述' not in body and '基线 0' not in body
    first=result['operation_citations'][0]
    assert resolve_source(row,first)['root_group_ref']=='measure-load'
    assert resolve_source(row,first['example'])['receipt_id']=='receipt'
    assert result['investigation_coverage']['cited_operations']==1


def test_version_input_reserves_space_for_slow_points(tmp_path,monkeypatch):
    row=measured_operation()
    async def capture(settings,facts,prior,check,catalog):
        assert not prior
        assert facts['F1']['name']=='测量高负载'
        assert any(f.get('vsync_id')==148288 and f['scope']=='single_side' for f in facts.values())
        return dict(overview=dict(text='测量高负载',refs=['F1']),items=[])
    monkeypatch.setattr(operation,'_investigation_facts',lambda *a:([dict(kind='root',point='x'*200)]*100,{}))
    monkeypatch.setattr(operation,'INPUT_BYTES',18000)
    monkeypatch.setattr(operation,'request_version_findings',capture)
    assert operation.synthesize_version([row],{'offline':True},lambda:None)['html']


@pytest.mark.parametrize('change',['coverage','frame','caliber'])
def test_no_misattributed_example(tmp_path,monkeypatch,change):
    row=measured_operation()
    wb=row['agent_analysis']['frame_comparisons'][0]['investigation_json']['workbench_frame']
    if change=='frame':
        wb['selection']['target']['frame']['frame_id']=12
    else:
        wb['metrics']['target']['function.measure'][change]='partial'
    body=publish(tmp_path,monkeypatch,[row])['html']
    assert '841.375 ms' in body and '168.803 ms' not in body


def test_window_comparison_retains_outliers_and_deduplicates_saved_intervals(tmp_path,monkeypatch):
    from copy import deepcopy
    row=measured_operation()
    frames=row['agent_analysis']['frame_comparisons']
    wb=frames[0]['investigation_json']['workbench_frame']
    wb['selection']['baseline']=dict(source_id='base',verified=True,frame=dict(frame_id=72982,tid=7))
    wb['windows']['baseline']=dict(start_ns=10,end_ns=200000010,coverage='complete')
    wb['metrics']['baseline']={'function.measure':dict(coverage='complete',caliber='exclusive_running',value_ns=127907000)}
    second=deepcopy(frames[0])
    second['investigation_id']='other'
    second['target_frame']['vsync_id']=189272
    other=second['investigation_json']['workbench_frame']
    other['selection']['target']['frame']['frame_id']=189272
    other['metrics']['target']['function.measure']['value_ns']=24763000
    frames.extend([deepcopy(frames[0]),second])
    result=publish(tmp_path,monkeypatch,[row])
    body=result['html']
    assert '两侧丢帧数持平' in body and '全部记录中' in body and '可比' not in body
    assert '目标 2 个窗口中，1 个高于基线参考最高值 127.907 ms' in body
    assert body.count('VSync 72982')==body.count('VSync 148288')==1
    assert 'VSync 189272' in body and '24.763 ms' in body
    assert len(result['operation_citations'][0]['window_sources'])==2
    assert result['investigation_coverage']['with_measured_paired_deltas']==0
    for frame in frames:
        frame['investigation_json']['workbench_frame']['comparison_status']='incomparable'
    single, *_=operation.version_slow_points(row,operation._preanalysis_roots(row),for_report=True)
    assert not single[1]['baseline'] and len(single[1]['target'])==2


def test_comparable_changes_are_not_labeled_unverified():
    account=dict(comparable=dict(target=7,baseline=5),unverified=dict(target=5,baseline=4),remaining=3)
    counts=dict(target_frame_count=12,baseline_frame_count=9,frame_count_delta=3)
    html=version._version_result_html('已核实',account,counts)
    assert '目标版本多 2 帧' in html and '全部来自' not in html
    assert '目标版本多' not in version._version_result_html('已核实',account,dict(counts,count_comparison_available=False))


def test_version_lead_only_calls_out_a_unique_top_case():
    rows=[sample('启动','B'), sample('启动','A')]
    cases=[dict(case=f'{r["app_name"]} & 启动',operations=[operation.operation_key(r)],
                delta=delta,share_percent=delta*10) for r,delta in zip(reversed(rows),(7,3))]
    counts=dict(target_frame_count=42,baseline_frame_count=32,frame_count_delta=10)
    account=dict(comparable=dict(target=42,baseline=32),comparable_cases=cases)
    html=version._version_result_html('版本判断',account,counts,rows)
    assert '净增 10 帧，其中 70%' in html and '30%' not in html
    assert 'data-version-operation-row="1">A &amp; 启动</a>' in html
    assert 'B &amp; 启动' not in html and '目标 42' not in html.split('<details')[0]
    assert '<details class="version-scope">' in html
    for case in cases:
        case.update(delta=5,share_percent=50)
    assert '%' not in version._version_result_html('版本判断',account,counts,rows)


def test_version_uses_independent_operation_items_before_statistics(tmp_path,monkeypatch):
    row=measured_operation()
    fact=dict(kind='root',side='target',point='blocking',measurement='8.000 ms',scope='single_side')
    other=dict(kind='root',side='target',measurement='2.000 ms')
    summary=dict(overview=dict(text='不能引用的总述',refs=['F6']),items=[
        dict(text='未核实的锁等待 999 ms。',refs=['F6'],claim='mechanism'),
        dict(text='主线程阻塞 8 ms，只有目标侧记录。',refs=['T9'],claim='mechanism',priority='P1')])
    row=operation._finish_operation(row,row['operation_evidence'],summary,{'T9':fact,'F6':other},
        'revised','revision',dict(validation_warning='overview must cite both execution and application behavior evidence'),None)
    requests=[]
    async def capture(settings,facts,prior,check,catalog):
        requests.append((facts,prior))
        raise InvalidSummaryResponse('offline')
    monkeypatch.setattr(operation,'request_version_findings',capture)
    result=publish(tmp_path,monkeypatch,[row],settings=dict(endpoints=[dict(id='fixture')]))
    facts,prior=requests[0]
    assert facts['F1']['point']=='blocking'
    finding,=prior[0]['findings']
    assert finding['refs']==['F1'] and finding['priority']=='P1' and '主线程阻塞' in finding['text']
    assert '不能引用的总述' not in str(prior) and '999 ms' not in str(prior)
    assert '主线程阻塞' in result['html'] and '999 ms' not in result['html']
    assert result['operation_citations'][0]['refs']==['T9']


def test_graph_preserves_flat_counts_without_claiming_a_pairing():
    row = dict(target_count=13, baseline_count=13, frame_count_delta=0,
               operation_evidence=dict(summary_html='<p>已保存</p>'))
    settings = dict(operation_harness='langgraph', endpoints=[dict(id='fixture')])
    request = operation.inspect_operation_summary(row, settings, lambda: None, has_baseline=True, investigation=None)
    balance = request['payload']['frame_count_balance']
    assert '目标 13 帧，基线 13 帧，原始净变化 0 帧' in balance['text']
    assert 'target_frames' not in balance


def test_graph_revision_preserves_review_leads_without_publishing_unverified_values(monkeypatch):
    row = sample()
    facts = dict(
        F1=dict(kind='saved_frame_observation', scope='single_side', side='target', vsync_id=1689,
                findings=[dict(function='measure', recorded_impact='153.345 ms'),
                          dict(root_cause='IO 等待', recorded_impact='22.04 ms')]),
        T1=dict(kind='root', scope='single_side', target_vsync=4452,
                saved_wait=dict(blocker='worker', wait_ns=136482000)))
    summary = dict(overview=dict(text='旧的未核实判断', refs=['F1']), operation_story=dict(views=[]),
                   items=[dict(title='测量增加 999 ms', text='未核实的 999 ms', priority='P1', refs=['F1']),
                          dict(title='线程等待', text='在 4452 帧，现场等待 136.48 ms', priority='P2', refs=['T1'])])
    row = operation._finish_operation(row, row['operation_evidence'], summary, facts,
        'revised', 'latest', dict(validation_warning='Unbound quantities: 1: 999 ms'), None)
    published, = operation.version_operation_findings(row, [])
    assert published[0]['title'] == '线程等待'

    async def capture(settings, facts, prior, check, catalog):
        first, second = prior[0]['findings']
        assert first['review_required'] and first['priority'] == 'P1' and '999' not in str(prior)
        assert second['text'] == '在 4452 帧，现场等待 136.48 ms'
        refs = second['refs'] + first['refs']
        return dict(overview=dict(text='两处现场', refs=refs), items=[
            dict(priority='P1', title='单侧观察', text='关键等待', reason='实测', limit='', refs=refs)])
    monkeypatch.setattr(operation, 'request_version_findings', capture)
    result = operation.synthesize_version([row], {'offline': True}, lambda: None)
    for text in ('目标 VSync 1689', 'measure 153.345 ms', 'IO 等待 22.04 ms', 'worker', '136.482 ms'):
        assert text in result['html']
    assert '独占 CPU' not in result['html']
    assert {f['input_id'] for f in result['finding_ir']['operation_findings']} == {'latest'}


def test_old_warning_preserves_corroborated_judgment_without_rebinding(tmp_path,monkeypatch):
    row=measured_operation()
    old=row['operation_evidence']['operation_summary']
    old.update(validation_warning='overview must cite both execution and application behavior evidence',
        items=[dict(text='测量环节是主要慢点：目标 6 帧、841.375 ms，基线 5 帧、658.509 ms；measure 存在波动。',refs=['F50']),
               dict(text='虚假结论：目标 6 帧、999.000 ms，基线 5 帧、658.509 ms；measure。',refs=['F51'])])
    result=publish(tmp_path,monkeypatch,[row])
    assert '测量环节是主要慢点' in result['html'] and '虚假结论' not in result['html']
    assert '168.803 ms' in result['html'] and 'window-proof' in result['html']
    citation,=result['operation_citations']
    assert citation['origin']=='legacy_excerpt' and 'refs' not in citation and 'finding_id' not in citation
    assert citation['input_id']=='draft' and citation['item_index']==0


def test_replaced_revision_cannot_supply_version_prose(tmp_path,monkeypatch):
    row=sample()
    row=operation._finish_operation(row,row['operation_evidence'],
        dict(overview=dict(text='旧结论',refs=['F1']),items=[dict(text='旧结论',refs=['F1'])]),
        {'F1':dict(kind='root',point='old')},'revised','original',{},None)
    row['operation_evidence']['operation_summary']['input_id']='new'
    assert '旧结论' not in publish(tmp_path,monkeypatch,[row])['html']


def test_version_model_receives_priorities_and_scoped_refs_for_same_named_operations(monkeypatch):
    from perfsage.vnext import summary_agent
    rows=[]
    for app in ('one','two'):
        row=sample(app=app)
        summary=dict(overview=dict(text='启动慢',refs=['F9']),items=[
            dict(text='次要负载',priority='P3',refs=['F9']),
            dict(title='关键依赖',text='依赖尚未就绪',priority='P1',refs=['F7'],scope='single_side')])
        facts={'F9':dict(kind='root',point='minor'),'F7':dict(kind='root',point='dependency',side='target')}
        rows.append(operation._finish_operation(row,row['operation_evidence'],summary,facts,
                                                 'revised','revision-'+app,{},None))
    requests=[]
    async def capture(settings,prompt,evidence,check,**kwargs):
        requests.append(evidence)
        return kwargs['validate'](dict(overview='两个操作都观察到依赖等待。',overview_refs=['F1','F2'],
            items=[dict(text='两项操作均有依赖未就绪的记录。',claim='mechanism',refs=['F1','F2'])]))
    monkeypatch.setattr(summary_agent,'request_report_json',capture)
    result=operation.synthesize_version(rows,{'offline':True},lambda:None)
    payload,=requests
    for group,ref in zip(payload['prior'],('F1','F2'),strict=True):
        item=group['findings'][0]
        assert item['priority']=='P1' and item['title']=='关键依赖' and item['scope']=='single_side'
        assert item['refs']==[ref] and payload['facts'][ref]['point']=='dependency'
        assert group['operation']==payload['facts'][ref]['operation']
    assert {f['input_id'] for f in result['finding_ir']['operation_findings']}=={'revision-one','revision-two'}


def test_unavailable_support_does_not_leak_finding_after_budget_cut(monkeypatch):
    row=sample()
    summary=dict(overview=dict(text='操作观察',refs=['F1']),items=[dict(text='需要两条证据',refs=['F1','T2'])])
    row=operation._finish_operation(row,row['operation_evidence'],summary,dict(F1=dict(kind='root',point='slow'),
        T2=dict(kind='root',point='x'*10000)),'revised','revision',{},None)
    monkeypatch.setattr(operation,'INPUT_BYTES',9000)
    seen=[]
    async def capture(settings,facts,prior,check,catalog):
        seen.append(prior)
        return dict(overview=dict(text='操作观察',refs=['F1']),items=[])
    monkeypatch.setattr(operation,'request_version_findings',capture)
    result=operation.synthesize_version([row],{'offline':True},lambda:None)
    assert seen and '需要两条证据' not in str(seen)
    assert not result['finding_ir']['operation_findings']
    assert result['delivery']['omitted_facts']==1 and 'budget' in result['validation_warning']


@pytest.mark.parametrize('platform',['openharmony','aosp','guest','host'])
@pytest.mark.parametrize('response',['separate','missing','duplicate','invalid_target','uncited'])
def test_review_is_per_finding_even_with_identical_evidence(tmp_path,monkeypatch,platform,response):
    from langchain_core.messages import AIMessage
    from langchain_openai import ChatOpenAI
    row=sample()
    facts={'F1':dict(kind='root',point='draw',platform=platform)}
    draft=dict(overview=dict(text='操作观察',refs=['F1']),items=[
        dict(priority='P1',text=text,refs=['F1']) for text in ('绘制增加','同帧有等待')])
    row=operation._finish_operation(row,row['operation_evidence'],draft,facts,'revised','revision',{},None)
    turns=[]
    async def respond(self,messages,config=None,**kwargs):
        data=json.loads(messages[-1].content)
        turns.append(data)
        if 'draft' in data:
            assert data['checklist']==dict(D1=['F1'],D2=['F1'])
            decisions=[['D1',1,'绘制变化']]
            if response in ('separate','uncited'):
                decisions.append(['D2',0,'等待未核实'])
            result=dict(revised=None,decisions=decisions)
        elif 'final' in data:
            assert list(data['checklist'])==['D2']
            assert data['facts']['F1']['platform']==platform
            result=dict(decisions={'missing':[], 'duplicate':[['D2',1,'同帧'],['D2',0,'未核实']],
                                   'invalid_target':[['D2',2,'不存在']]}[response])
        elif 'facts' in data:
            result=dict(overview='绘制变慢',overview_refs=['F1'],items=[
                dict(text='绘制变慢',priority='P1',title='绘制变化',reason='直接核实',claim='mechanism',refs=['F1'])])
            if response=='uncited':
                result['items'][0]['refs']=['F9999']
        else:
            result=dict(groups=[dict(question='绘制变化',refs=['F1'])])
        return AIMessage(content=json.dumps(result,ensure_ascii=False))
    monkeypatch.setattr(ChatOpenAI,'ainvoke',respond)
    settings=dict(endpoints=[dict(id='test',model='fixture',api_key='offline',url='https://offline.invalid/chat/completions')])
    summary=publish(tmp_path,monkeypatch,[row],settings=settings)
    if response=='uncited':
        assert summary['editor_receipt']['status']=='deterministic_fallback'
        assert summary['synthesis_status']=='partial'
        assert '绘制变慢' not in summary['html'] and 'finding_ir' not in summary
        return
    ir=summary['finding_ir']
    audit=summary['version_agent']['audit']
    first,second=ir['operation_findings']
    assert first['review_id']!=second['review_id']
    assert audit['dispositions'][0]['review_id']==first['review_id']
    assert audit['dispositions'][0]['version_finding_id']==ir['items'][0]['finding_id']
    if response=='separate':
        assert not audit['unresolved'] and len(turns)==3
        assert audit['dispositions'][1]['decision']=='deferred'
        assert audit['dispositions'][1]['review_id']==second['review_id']
    else:
        assert audit['unresolved']==['D2'] and len(turns)==4
        assert len(audit['dispositions'])==1
        assert summary['editor_receipt']['status']=='published_with_warning'


@pytest.mark.parametrize('repeated',[False,True])
def test_contradictory_side_only_resubmits_affected_finding(repeated):
    from perfsage.vnext import version_graph
    facts={'F1':dict(operation='启动',function='traversal',side='target'),
           'F2':dict(operation='启动',function='traversal',side='baseline'),
           'F3':dict(operation='启动',function='lcom',kind='root',side='baseline')}
    prior=[dict(operation='启动',findings=[dict(decision_key='D1',review_id='one',refs=['F1','F2']),
                                         dict(decision_key='D2',review_id='two',refs=['F1','F3'])])]
    calls=[]
    async def respond(bound,turns):
        data=json.loads(turns[1].content)
        if 'final' in data:
            assert list(data['checklist'])==['D1']
            assert data['checklist']['D1']['sides']==dict(target=['F1'],baseline=['F2'])
            calls.append('D1')
            result=dict(decisions=[['D1',0,'仅目标侧' if repeated else '两侧样本未逐帧配对']])
        elif 'draft' in data:
            result=dict(decisions=[['D1',0,'仅目标侧 I/O'],['D2',0,'仅目标侧']])
        elif 'facts' in data:
            result=dict(overview='遍历',overview_refs=['F1'],items=[dict(text='遍历',refs=['F1'])])
        else:
            result=dict(groups=[dict(question='遍历',refs=['F1','F2','F3'])])
        return SimpleNamespace(content=json.dumps(result),response_metadata={})
    model=SimpleNamespace(model_name='fixture',bind=lambda **kw:None)
    evidence=dict(facts=facts,prior=prior,shared_measurements=[])
    result=asyncio.run(version_graph.investigate(model,'',evidence,respond,lambda:None))
    audit=result['_version_run']['audit']
    assert calls==['D1']
    assert audit['unresolved']==(['D1'] if repeated else [])
    assert len(audit['dispositions'])==(1 if repeated else 2)


@pytest.mark.parametrize('mode',['forward','reverse','cancel'])
def test_version_graph_pages_deliver_every_finding_and_keep_read_scope(mode):
    from perfsage.vnext import version_graph

    facts={}
    prior=[]
    operations={}
    order=list(range(70))
    if mode=='reverse':
        order.reverse()
    for i in order:
        label=f'操作{i}'
        operations[label]=dict(operation_id=str(i))
        ref=f'F{i}'
        facts[ref]=dict(operation=label,kind='root',point='绘制'*300,detail=label)
        item=dict(decision_key=f'D{i}',review_id=f'review-{i}',refs=[ref],title=label)
        prior.append(dict(operation=label,findings=[item]))
    evidence=dict(facts=facts,prior=prior,catalog=dict(operations=operations),shared_measurements=[])
    indexed=[]
    planned=[]
    decided=[]
    retained=[]
    model=SimpleNamespace(model_name='fixture',bind=lambda **kw:None)

    def check():
        if mode=='cancel' and indexed:
            raise operation.native_unit.NativeUnitCancelled('cancel version investigation')

    async def respond(bound,turns):
        assert len(turns[1].content.encode())<=version_graph.INPUT_BYTES
        data=json.loads(turns[1].content)
        if 'final' in data:
            assert 1<=len(data['checklist'])<=32
            for key,item in data['checklist'].items():
                assert data['facts'][item['refs'][0]]['detail']==item['operation']
                decided.append(key)
            result=dict(decisions=[[k,0,'缺少配对'] for k in data['checklist']])
        elif 'draft' in data:
            assert not data['checklist']
            result=dict(revised=None,decisions=[])
        elif 'facts' in data:
            assert set(data['facts'])==set(retained)
            assert {i['refs'][0] for i in data['selected_findings']}==set(retained)
            result=dict(overview='绘制变化',overview_refs=retained,items=[dict(text='绘制变化',refs=retained)])
        else:
            assert set(data['previous']['index'])==set(retained)
            indexed.extend(data['index'])
            planned.extend(i['decision_key'] for g in data['prior'] for i in g['findings'])
            retained.append(next(iter(data['index'])))
            result=dict(groups=[dict(question='跨页变化',refs=retained)])
        return SimpleNamespace(content=json.dumps(result),response_metadata={})

    run=version_graph.investigate(model,'',evidence,respond,check)
    if mode=='cancel':
        with pytest.raises(operation.native_unit.NativeUnitCancelled):
            asyncio.run(run)
        assert 0<len(indexed)<len(facts) and not decided
        return
    receipt=asyncio.run(run)['_version_run']
    audit=receipt['audit']
    assert len(receipt['planning_pages'])>=2 and len(audit['decision_pages'])>=3
    assert indexed==list(facts) and planned==decided==[f'D{i}' for i in order]
    assert len(audit['dispositions'])==len(order) and not audit['unresolved']
    assert receipt['evidence_reads']==[retained]
    assert {r for page in audit['decision_pages'] for r in page['read']}==set(facts)


def test_decision_page_cannot_count_partial_support_as_reviewed():
    from perfsage.vnext.version_pages import decision_pages
    findings={'D1':dict(refs=['F1','F2']),'D2':dict(refs=['F1'])}
    facts={'F1':dict(point='绘制'),'F2':dict(detail='x'*500)}
    assert list(decision_pages(findings,facts,200))==[({'D2':findings['D2']},{'F1':facts['F1']})]


def test_version_agent_follows_up_across_cases_and_reranks(tmp_path,monkeypatch):
    from langchain_core.messages import AIMessage
    from langchain_openai import ChatOpenAI

    rows=[]
    for name,case in [('启动','甲'),('打开列表','乙')]:
        row=sample(name)
        row['test_scene_name']=case
        findings=[dict(priority='P3',text=name+'局部绘制观察',refs=['F9'])]
        facts={'F9':dict(kind='root',point='draw',side='target')}
        if case=='甲':
            findings.append(dict(priority='P1',text='仅启动有等待',refs=['F7']))
            facts['F7']=dict(kind='root',point='lock',side='target')
        draft=dict(overview=dict(text='操作原文',refs=['F9']),items=findings)
        rows.append(operation._finish_operation(row,row['operation_evidence'],draft,facts,
                                                  'revised','revision-'+case,{},None))
    calls=[]
    async def answer(self,messages,config=None,**kwargs):
        payload=json.loads(messages[-1].content)
        calls.append(payload)
        if len(calls)==1:
            data=dict(groups=[dict(question='锁等待是否为共性',refs=['F1'])])
        elif len(calls)==2:
            data=dict(read_refs=['F2','F3'])
        elif 'draft' in payload:
            data=dict(revised=None,decisions=[['D1',2,'启动等待'],['D2',1,'启动绘制'],['D3',1,'列表绘制']])
        else:
            data=dict(overview='绘制负载在两类场景重复出现。',overview_refs=['F2','F3'],items=[
                dict(priority='P1',title='绘制负载重复出现',text='启动和打开列表均有绘制慢点。',
                     reason='覆盖不同用例，优先查证。',limit='仅目标侧有记录。',refs=['F3','F2'],claim='mechanism'),
                dict(priority='P2',title='启动锁竞争',text='等待集中在启动。',
                     reason='尚无跨用例证据。',refs=['F1'],claim='mechanism')])
        return AIMessage(content=json.dumps(data,ensure_ascii=False))
    monkeypatch.setattr(ChatOpenAI,'ainvoke',answer)
    settings=dict(endpoints=[dict(id='fixture',url='https://offline.invalid/v1/chat/completions',
                                  model='fixture',api_key='offline')],operation_harness='langgraph')
    summary=publish(tmp_path,monkeypatch,rows,settings=settings)
    plan,review,final,audit=calls
    assert audit['checklist']=={'D1':['F1'],'D2':['F3'],'D3':['F2']} and 'index' not in audit
    assert summary['version_agent']['audit']['unresolved']==[]
    assert 'facts' not in plan and plan['catalog']['operations']['打开列表']['case']=='乙'
    assert plan['prior'][0]['findings'][0]['priority']=='P1'
    assert list(review['facts'])==['F1'] and review['facts']['F1']['point']=='lock'
    assert [final['facts'][r]['point'] for r in ('F2','F3')]==['draw','draw']
    assert summary['transport']=='langgraph-version-review/1'
    assert summary['version_agent']['model_turns']==4
    assert summary['version_agent']['evidence_reads']==[['F1'],['F2','F3']]
    first,second=summary['finding_ir']['items']
    assert (first['case_count'],first['operation_count'],first['priority'])==(2,2,'P1')
    assert (second['case_count'],second['priority'])==(1,'P2')
    assert '局部绘制观察' not in summary['html'] and '操作原文' not in summary['html']
    assert summary['html'].index('绘制负载重复出现')<summary['html'].index('启动锁竞争')
    assert summary['editor_receipt']['status']=='langchain_verified'


@pytest.mark.parametrize('platform',['鸿蒙','安卓','卓易通客体','卓易通宿主'])
def test_version_selects_phase_evidence_without_losing_faster_samples(monkeypatch,platform):
    row=sample()
    measurements=[dict(title='IPC',metric='closed_dependency',mechanism='service',target_frames=1,
                       duration_ns=1000,evidence_detail='a'*600) for _ in range(30)]
    measurements.append(dict(title='布局到绘制',metric='phase_elapsed',mechanism='layout_to_draw',
                             target_frames=4,measured_frames=6,faster_frames=2,saved_ns=1250000,
                             milestone_scope='shared_jank',evidence_scope='两版均丢帧',duration_ns=4500000))
    async def capture(settings,facts,prior,check,catalog):
        assert catalog['execution_account']['platform_coverage']=={platform:{}}
        assert facts['F2']['faster_total']=='-1.250 ms'
        return dict(overview=dict(text='布局到绘制变长。',refs=['F2']),items=[
            dict(text='变化集中在绘制前。',priority='P2',title='阶段延迟',reason='有反向样本。',
                 limit='只对比两版均丢帧的样本。',refs=['F2'])])
    monkeypatch.setattr(operation,'request_version_findings',capture)
    monkeypatch.setattr(operation,'INPUT_BYTES',6000)
    result=operation.synthesize_version([row],{'offline':True},lambda:None,
        account=dict(platform_coverage={platform:{}}),
        summaries=[dict(operation_id=operation.operation_key(row),operation_findings=measurements)])
    assert result['delivery']['omitted_facts']==0 and result['delivery']['duplicate_facts']>0
    assert '另有 2 帧 -1.250 ms' in result['html'] and '+4.500 ms' in result['html']
    assert '两版均丢帧' in result['html']


@pytest.mark.parametrize('platform',['openharmony','guest','aosp'])
def test_audit_reads_planned_measurements_that_did_not_fit_the_first_round(monkeypatch,platform):
    import asyncio
    from perfsage.vnext import version_graph

    # The plan fills the first read with a large frame detail. The remaining
    # measurements are searchable but not part of the operation finding.
    facts={ref:dict(kind='operation_measurement',platform=platform,operation='启动',
                    difference=value,scope='基线正常、目标丢帧',mechanism=ref,caliber='phase_elapsed')
           for ref,value in [('F1','+1 ms'),('F2','+54.730 ms'),('F3','+304.149 ms'),('F4','+36.674 ms')]}
    facts['F1']['detail']='x'*1000
    half=len(json.dumps(facts['F1'],ensure_ascii=False).encode())+16
    monkeypatch.setattr(version_graph,'INPUT_BYTES',2*half)
    payload=dict(facts=facts,shared_measurements=[],prior=[dict(operation='启动',findings=[
        dict(decision_key='D1',review_id='source-1',refs=['F1'])])])
    model=SimpleNamespace(model_name='fixture',bind=lambda **kwargs:None)
    calls=[]
    async def invoke(bound,messages):
        request=json.loads(messages[-1].content)
        calls.append(request)
        if 'draft' in request:
            assert set(request['facts'])==set(facts)
            assert list(request['facts'])[1:3]==['F2','F3']
            answer=dict(revised=None,decisions=[['D1',1,'直接证据']])
        elif 'facts' in request:
            assert list(request['facts'])==['F1']
            answer=dict(overview='布局和回调',overview_refs=['F1','F2'],items=[
                dict(refs=[ref],text=facts[ref]['difference']) for ref in ('F1','F2','F3')])
        else:
            answer=dict(groups=[dict(question='核实阶段差值',refs=['F1','F4','F2','F3'])])
        return SimpleNamespace(content=json.dumps(answer),response_metadata={})
    result=asyncio.run(version_graph.investigate(model,'',payload,invoke,lambda:None))
    assert len(calls)==3
    run=result['_version_run']
    assert run['evidence_reads']==[['F1'],['F2','F3','F4']]
    assert run['audit']['additional_refs']==['F2','F3','F4']
    assert run['audit']['draft_refs_read']==['F2','F3']


@pytest.mark.parametrize('repair',['valid','invalid','timeout','scope'])
def test_version_only_revises_the_unbound_field_in_place(monkeypatch,repair):
    import asyncio
    from langchain_core.messages import AIMessage
    from langchain_openai import ChatOpenAI
    facts=dict(F1=dict(kind='root',operation='启动',measurement='8 ms'),
               F2=dict(kind='root',operation='启动',measurement='0.755 ms'))
    if repair=='scope':
        facts['F2'].update(kind='operation_measurement',mechanism='callback',caliber='callback_elapsed',
                           milestone_scope='target_only_jank',difference='+0.755 ms',scope='基线正常、目标丢帧')
    calls=[]
    async def answer(self,turns,config=None,**kwargs):
        data=json.loads(turns[-1].content)
        calls.append(data)
        if 'edits' in data:
            if repair=='scope':
                assert list(data['facts'])==['F2'] and list(data['edits'])==['0.overview']
                assert data['edits']['0.overview']['scope_issue']
                return AIMessage(content=json.dumps({'0.overview':'回调前耗时增加。'}))
            assert set(data)=={'edits','facts'} and list(data['facts'])==['F1']
            assert list(data['edits'])==['1.limit']
            if repair=='timeout':
                raise TimeoutError('local edit timeout')
            result={'1.limit':'仅有局部量测。' if repair=='valid' else '另有 999 ms。','1.text':'不得覆盖'}
        elif 'draft' in data:
            result=dict(revised=None,dispositions=[])
        elif 'facts' in data:
            result=dict(overview='启动发生等待',overview_refs=['F1'],items=[dict(priority='P1',title='启动等待',
                text='启动等待 8 ms。',reason='直接量测',limit='另有 0.755 ms。',refs=['F1'],claim='mechanism')])
            if repair=='scope':
                result.update(overview='回调前未配对',overview_refs=['F2'])
                result['items'][0]['limit']='仅有局部量测。'
        else:
            result=dict(groups=[dict(question='核对等待',refs=['F1','F2'])])
        return AIMessage(content=json.dumps(result,ensure_ascii=False))
    monkeypatch.setattr(ChatOpenAI,'ainvoke',answer)
    settings=dict(endpoints=[dict(id='test',model='fixture',api_key='offline',url='https://offline.invalid/chat/completions')])
    result=asyncio.run(operation.request_version_findings(settings,facts,[],lambda:None))
    assert len(calls)==result['version_agent']['model_turns']==4
    item,=result['items']
    assert item['text']=='启动等待 8 ms。' and item['refs']==['F1']
    receipt=result['version_agent']['audit']['field_review']
    if repair=='scope':
        assert result['overview']['text']=='回调前耗时增加。' and receipt['applied']==['0.overview']
    elif repair=='valid':
        assert item['limit']=='仅有局部量测。' and not result.get('validation_warning')
        assert receipt['applied']==['1.limit']
    else:
        assert item['limit']=='另有 0.755 ms。' and '0.755 ms' in result['validation_warning']
        assert not receipt['applied']


def test_version_warning_checks_priority_reason_against_read_evidence(monkeypatch):
    import asyncio
    from perfsage.vnext import summary_agent
    calls=[]
    async def respond(settings,prompt,evidence,check,**kwargs):
        calls.append(True)
        return dict(overview='启动存在等待。',overview_refs=['F1'],
            items=[dict(title='等待延迟',priority='P1',text='启动时有等待。',reason='延迟 999 ms。',
                        claim='mechanism',refs=['F1','F2'])],
            _version_run=dict(framework='langgraph',evidence_reads=[['F1']],model_turns=2))
    monkeypatch.setattr(summary_agent,'request_operation_json',respond)
    facts={r:dict(kind='root',operation='启动',measurement=ms) for r,ms in [('F1','8 ms'),('F2','999 ms')]}
    result=asyncio.run(operation.request_version_findings({},facts,[],lambda:None))
    assert calls==[True] and '999 ms' in result['validation_warning']
    assert result['items'][0]['refs']==['F1']


def test_unresolved_field_review_blocks_version_publication(tmp_path,monkeypatch):
    from perfsage.vnext import summary_agent
    row=sample()
    row=operation._finish_operation(row,row['operation_evidence'],
        dict(overview=dict(text='已保存观察',refs=['F1']),items=[dict(text='绘制负载',refs=['F1'])]),
        dict(F1=dict(kind='root',point='draw')),'revised','revision',{},None)
    async def respond(*args,**kwargs):
        return dict(overview='待修订的版本总述',overview_refs=['F1'],items=[
            dict(title='绘制',priority='P1',text='待修订的版本结论',reason='有记录',
                 claim='mechanism',refs=['F1'])],
            _version_run=dict(evidence_reads=[['F1']],audit=dict(dispositions=[],unresolved=[],
                field_review=dict(requested=['1.text'],applied=[]))))
    monkeypatch.setattr(summary_agent,'request_operation_json',respond)
    summary=publish(tmp_path,monkeypatch,[row],settings=dict(endpoints=[dict(id='test')]))
    assert summary['editor_receipt']['status']=='deterministic_fallback'
    assert '待修订' not in summary['html'] and 'finding_ir' not in summary
    receipt=json.loads(next(tmp_path.glob('version-investigation-*/completed.json')).read_bytes())
    assert '1.text' in receipt['error']['message']


@pytest.mark.parametrize('platform',['guest','host','aosp','harmony'])
def test_comparable_distribution_uses_unique_frames_and_separates_offsets(tmp_path,platform):
    from perfsage.vnext.version_comparison_scope import account
    operations={}
    frames=[]
    for i,(case,name,counts) in enumerate([('甲','启动',(4,1)),('甲','滑动',(3,1)),('乙','启动',(2,2))]):
        row=sample(name)
        row['test_scene_name']=case
        key=operation.operation_key(row)
        operations[key]=row
        row['operation_evidence']['execution_flow']['executions']=[dict(execution_id='1',status='comparable',
            stages=[dict(windows={'target':[0,100],'baseline':[0,100]})])]
        for side,count in zip(('target','baseline'),counts):
            frames.append(dict(side=side,source_id=side,operation_id=key,metric_kind='jank',count=count,
                start_ns=10*i,end_ns=10*i+1,scope=dict(test_case_execution_id='1',platform=platform)))
    path=tmp_path/'scoped.jsonl'
    def saved(t,b):
        path.write_text('\n'.join(json.dumps(f) for f in [{},*frames,frames[0]])+'\n',encoding='utf8')
        counts=dict(target_frame_count=t,baseline_frame_count=b,frame_count_delta=t-b)
        result,_=account(path,{},operations,counts,lambda:None)
        return result,version._version_result_html('正文',result,counts,list(operations.values()))
    result,body=saved(9,4)
    assert [c['delta'] for c in result['comparable_operations']]==[3,2,0]
    assert [(c['delta'],c['share_percent']) for c in result['comparable_cases']]==[(5,100),(0,0)]
    assert '净增 5 帧，其中 100% 来自甲' in body
    assert 'version-distribution' not in body and 'version-counts' not in body and 'case-row' not in body
    assert '查看丢帧统计范围' in body and '目标 9 帧' not in body.split('<details')[0]
    frames[-1]['count']=4
    result,body=saved(9,6)
    assert [c['delta'] for c in result['comparable_cases']]==[5,-2] and '%' not in body
    assert '甲增加最多（+5 帧）' in body
    assert saved(8,6)[0]['comparable_cases']==[]


def test_callback_projection_retains_paired_examples_and_reverse_samples():
    rows=[]
    for pos,values in enumerate([(9,2),(6,7),(10,1),(2,1),(1,1)]):
        current,base=values
        rows.append(dict(observation_id=str(pos),side='target',frame_id=100+pos,
            focal=dict(status='measured',basis='sync',duration_ns=current*1000000,callback='frame'),
            references=[dict(status='measured',basis='sync',duration_ns=base*1000000,frame_id=200+pos)]))
    rows[2]['references']*=2
    rows[3]['references'][0]['basis']='other'
    ledger=dict(transitions=dict(target_only_jank={r['observation_id']:{} for r in rows},shared_jank={}),
                radar_before_frame=rows,frames=[],dependency_waits=[],findings=[])
    from perfsage.vnext.operation_radar_work import crossing_delays
    assert len(crossing_delays(ledger,rows))==1
    findings=version._saved_findings(dict(operation_evidence=dict(comparison_ledger=ledger)))
    fact,=[f for f in findings if f['metric']=='callback_elapsed']
    assert (fact['target_frames'],fact['duration_ns'],fact['measured_frames'])==(1,7000000,3)
    assert (fact['faster_frames'],fact['saved_ns'])==(1,1000000)
    assert fact['example']==dict(target_vsync=100,baseline_vsync=200,difference='+7.000 ms')


def test_audit_can_recover_an_omitted_finding_and_separate_review_only_refs(tmp_path,monkeypatch):
    from langchain_core.messages import AIMessage
    from langchain_openai import ChatOpenAI
    row=sample()
    facts={f'F{i}':dict(kind='root',point=p) for i,p in enumerate(('draw','callback','ipc'),1)}
    draft=dict(overview=dict(text='启动耗时变化',refs=['F1']),items=[
        dict(priority='P1',text=f['point'],refs=[ref]) for ref,f in facts.items()])
    row=operation._finish_operation(row,row['operation_evidence'],draft,facts,'revised','revision',{},None)
    def decision(title,ref):
        return dict(overview=title,overview_refs=[ref],items=[dict(priority='P1',title=title,text=title,
            reason='直接配对。',claim='mechanism',refs=[ref])])
    messages=[]
    async def answer(self,turns,config=None,**kwargs):
        payload=json.loads(turns[-1].content)
        messages.append(payload)
        if 'draft' in payload:
            result=dict(revised=decision('回调前耗时增加','F2'),decisions=[
                ['D1',1,'同一链路'],['D2',1,'直接配对'],['D3',0,'未核实']])
        elif 'facts' in payload:
            result=decision('绘制变慢','F1')
        else:
            result=dict(groups=[dict(question='绘制是否变慢',refs=['F1'])])
        return AIMessage(content=json.dumps(result,ensure_ascii=False))
    monkeypatch.setattr(ChatOpenAI,'ainvoke',answer)
    settings=dict(endpoints=[dict(id='test',model='fixture',api_key='offline',url='https://offline.invalid/chat/completions')])
    summary=publish(tmp_path,monkeypatch,[row],settings=settings)
    assert len(messages)==3 and set(messages[-1]['facts'])=={'F1','F2','F3'}
    audit=summary['version_agent']['audit']
    assert audit['revised'] and not audit['unresolved'] and audit['additional_refs']==['F2','F3']
    assert [d['decision'] for d in audit['dispositions']]==['merged','merged','deferred']
    assert set(summary['finding_ir']['bindings'])=={'F2'}
    assert set(summary['finding_ir']['review_bindings'])=={'F1','F3'}
    assert '回调前耗时增加' in summary['html'] and '绘制变慢' not in summary['html']
