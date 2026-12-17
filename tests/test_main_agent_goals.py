"""Question coverage, scoped transfer decisions and resumable supplemental work."""
from types import SimpleNamespace

import pytest

from perfsage.vnext import analysis_focus as focus, operation_agent_summary as ops, summary_agent
from perfsage.vnext.finding_evidence import bind_findings, operation_key, version_source
from test_workbench_main_agent import task


def test_incremental_plan_has_hypotheses_no_unrequested_defaults(monkeypatch):
    operations=[dict(operation_id=str(i),app_name='A',test_scene_name='C',atom_scene_operation=str(i),
                     target_count=1,baseline_count=0) for i in range(7)]
    previous=[dict(topic='预取是否生效',status='partial')]
    settings=dict(analysis_intent='先查预取 Fetch，再看调度',previous_goals=dict(guest=previous,aosp=['unrelated']))
    context=SimpleNamespace(report_platform='guest',manifest=dict(config=dict(workbench_agent_policy='version-goal/7',
        analysis_intent_id='focus/2:x',analysis_parent=dict(job_id='original'))))
    async def model(settings,prompt,packet,check,**kw):
        assert packet['previous_goals']==previous
        return dict(questions=[
            dict(topic='调度变化',goal='measurement',operations=[2],explicit=True,metric='runnable_ns'),
            dict(topic='预取效果',source_quote='预取 Fetch',goal='performance',operations=[1],explicit=True,
                 priority='first',precondition='命中预取',expected_signal='减少等待',counterexample='后台工作增加',
                 metric='jank',markers=['Fetch','invented'],probes=['app_io_wait_ns'])])
    monkeypatch.setattr(summary_agent,'request_operation_json',model)
    receipt,selected=focus.plan(context,settings,operations,operations[3:],lambda:None)
    assert [op['operation_id'] for op in selected]==['0','1']
    question=focus.questions_for(receipt,'0')[0]
    assert question['markers']==['Fetch'] and question['counterexample']=='后台工作增加'
    assert question['criterion'] and question['probes']==['app_io_wait_ns']
    assert receipt['parent']['job_id']=='original'
    assert 'source_quote' not in receipt['questions'][0]


@pytest.mark.parametrize('platform',['harmony','aosp','guest'])
def test_separate_observations_counterexamples_and_causal_gaps(platform):
    facts=[dict(kind='measurement',scope='comparable_stage',metric='running_ns',execution=1,stage_index=i,
                caliber='Running',baseline='20 ms',target=f'{20+d} ms',difference=f'{d:+} ms',difference_ns=d*1000000)
           for i,d in enumerate([-5,1])]
    evidence=dict(focus_measurements=facts,focus_coverage=dict(comparable_stages=2))
    row=dict(app_name='A',test_scene_name='C',atom_scene_operation='Op',target_count=5,baseline_count=9,
             operation_evidence=evidence,operation_statistics=dict(comparison_coverage=dict(
             common_executions=1,comparable_frame_count_delta=0)))
    key=operation_key(row)
    evidence['focus_facts']=focus.summary_facts(row)
    revision=dict(overview=dict(text='局部反例',refs=['F']),input_id='op2',items=[])
    revision['finding_ir']=bind_findings(revision,dict(F=facts[1]),'op2',operation_id=key)
    evidence['operation_summary']=revision
    version=dict(html='保留原文',status='succeeded',overview=dict(text='反例',refs=['V']),items=[])
    version['finding_ir']=bind_findings(version,dict(V=facts[1]),'v1',sources=dict(V=version_source(row,facts[1])))
    overview=dict(operation_comparison=dict(rows=[row]),agent_version_summary=version)
    questions=[dict(id='Q'+str(i),goal=goal,topic=goal,operations=[key],metric=metric,explicit=True,markers=[])
               for i,(goal,metric) in enumerate([('performance','jank'),('measurement','running_ns'),('count','jank')])]
    receipt=dict(policy='version-goal/7',platform=platform,custom=True,questions=questions,
                 deferred=[],operation_limit=5,status='planned')
    focus.publish(overview,receipt,final=True)
    saved=overview['analysis_focus']
    assert saved['completion']=='open' and saved['review']['open_questions']==['Q0']
    perf,measure,count=saved['answers']
    assert perf['gaps']==['trigger'] and count['status']==measure['status']=='answered'
    item=perf['operations'][0]
    assert item['checks']['jank']['direction']=='flat' and item['checks']['running_ns']['direction']=='mixed'
    assert item['counterevidence'] and item['checks']['running_ns']['increase_index']==1
    assert item['citations']==dict(operation_refs=['F'],version_refs=['V'])
    assert saved['review']['omissions'][0]['question_id']=='Q2'
    assert version['html']=='保留原文' and 'html' not in saved and 'focus_html' not in evidence
    version['finding_ir']['bindings']['V']['input_id']='old'
    row['operation_statistics']['comparison_coverage']['common_executions']=0
    focus.publish(overview,saved,final=True)
    review=overview['analysis_focus']['review']
    assert review['conflicts'] and not review['operations'][key]['version_refs']
    assert 'no_comparison' in overview['analysis_focus']['answers'][2]['gaps']
    contradicted=dict(evidence['focus_facts'][0],observation='可比样本增加 10 帧')
    version['finding_ir']['bindings']['V']=version_source(row,contradicted)
    focus.publish(overview,receipt,final=True)
    assert overview['analysis_focus']['review']['operations'][key]['conflicts']==['V']


def test_review_keeps_verified_frame_wait_separate_from_stage_coverage():
    evidence=dict(focus_measurements=[],focus_coverage=dict(comparable_stages=2))
    row=dict(app_name='A',test_scene_name='C',atom_scene_operation='预览',target_count=2,baseline_count=1,
             operation_evidence=evidence)
    key=operation_key(row)
    pair=dict(kind='measurement',scope='paired_frame',source='workbench_frame',metric='main.runnable',
              selection_grade='matched',target_vsync=202,baseline_vsync=172,target='18.100 ms',
              baseline='3.100 ms',difference='+15.000 ms',receipt_id='approved')
    facts=dict(F=pair,R=dict(pair,scope='reference'),T=dict(pair,metric='main.running'))
    revision=dict(overview=dict(text='已量测',refs=list(facts)),input_id='op',items=[])
    revision['finding_ir']=bind_findings(revision,facts,'op',operation_id=key)
    evidence['operation_summary']=revision
    overview=dict(operation_comparison=dict(rows=[row]))
    question=dict(id='Q',goal='measurement',metric='runnable_ns',topic='主线程调度等待',operations=[key],
                  explicit=True,markers=[])
    receipt=dict(policy='version-goal/7',custom=True,questions=[question],deferred=[],operation_limit=5,status='planned')
    focus.publish(overview,receipt,final=True)
    saved=overview['analysis_focus']
    item=saved['answers'][0]['operations'][0]
    assert item['status']=='partial' and item['gaps']==['coverage']
    assert item['checks']['runnable_ns']['measured']==0
    assert item['citations']==dict(operation_refs=['F'],version_refs=[])
    assert '202' in saved['gap'] and '172' in saved['gap'] and '+15.000 ms' in saved['gap']
    assert '共同阶段量测不完整' in saved['gap']
    version=dict(overview=dict(text='参考窗口',refs=['V']),items=[])
    version['finding_ir']=bind_findings(version,dict(V=pair),'v',sources=dict(V=version_source(row,pair)))
    overview['agent_version_summary']=version
    focus.publish(overview,receipt,final=True)
    assert '操作丢帧对账仍沿用原匹配结果' in overview['analysis_focus']['gap']
    assert '+15.000 ms' in overview['analysis_focus']['gap']
    revision['input_id']='other'
    focus.publish(overview,receipt,final=True)
    assert '15.000' not in overview['analysis_focus']['gap']


def test_replans_from_new_evidence_only_and_resumes_latest_batch(tmp_path,monkeypatch):
    from perfsage.vnext import operation_execution_flow, operation_summary
    context,result,_=task(tmp_path,monkeypatch)
    config=context.manifest['config']
    config.update(workbench_agent_policy='version-goal/7',analysis_intent_id='focus/2:x',
                  analysis_parent=dict(job_id='original'))
    config['codrax']['executables']=[dict(id='synthetic')]
    context.summary_model['analysis_intent']='补查工作转移'
    context.manifest['local_scopes']=[dict(test_case_name='Case',test_case_execution_id='E1',side='target',
        operation_index=i,operation_name='Op'+str(i),data_directory='A',application_name='App') for i in range(3)]
    packets=[]
    async def model(settings,prompt,packet,check,**kw):
        if not isinstance(packet,dict) or packet.get('scope')!='workbench_focus':
            return None
        if 'findings' in packet:
            return dict(links={})
        packets.append(packet)
        if packet.get('stage')=='review':
            return dict(followups=[])
        if packet.get('stage')=='post_review':
            [entry]=packet['operations']
            [candidate]=packet['candidates']['rows']
            assert candidate['after']==[1]
            return dict(followups=[dict(index=candidate['index'],check='transfer',evidence=1,
                                        question_id=entry['questions'][0]['id'])])
        index=next(r['index'] for r in packet['catalogue']['rows'] if r['operation']=='Op0')
        return dict(questions=[dict(topic='是否转移',operations=[index],goal='mechanism',metric='mechanism',explicit=True)])
    monkeypatch.setattr(summary_agent,'request_operation_json',model)
    monkeypatch.setattr(operation_execution_flow,'review_execution_flow',lambda *a,**kw:
        dict(windows={'source-target':[[0,500]],'source-baseline':[[0,500]]},stages=[],executions=[]))
    sent=[]
    def investigate(context,operation,*args,**kwargs):
        sent.append(operation['atom_scene_operation'])
        return dict(status='succeeded',frame_comparisons=[])
    monkeypatch.setattr(ops,'_run',investigate)
    def compose(row,*args,investigation=None,**kwargs):
        if not investigation:return row
        key=operation_key(row)
        revision=dict(input_id='rev-'+key,phase='revised',overview=dict(text='已核对',refs=[]),
                      items=[dict(text='后续操作出现相同任务',claim='mechanism',refs=['F'])])
        revision['finding_ir']=bind_findings(revision,dict(F=dict(kind='root',side='target',thread_id=52,
            execution='E1')),revision['input_id'],operation_id=key)
        return dict(row,operation_evidence=dict(row['operation_evidence'],operation_summary=revision))
    monkeypatch.setattr(operation_summary,'compose_operation_summary',compose)
    monkeypatch.setattr(ops.version_summary,'add_investigation',lambda ctx,combined,*args,**kw:combined)
    snapshots=[]
    result=ops.add_summaries(context,result,on_progress=lambda r,**kw:snapshots.append(r))
    receipt=result['overview']['analysis_focus']
    assert sent==['Op0','Op1','Op2'],receipt
    assert [p['reason'] for p in receipt['post_reviews']]==['supplement','supplement','no_candidate']
    assert len(receipt['questions'][0]['operations'])==1 and receipt['questions'][1]['parent_question']=='Q1'
    assert receipt['questions'][2]['parent_question']=='Q2' and receipt['completion']=='open'
    point=next(s for s in snapshots if len(s['overview']['analysis_focus'].get('post_reviews',[]))==2)
    sent.clear()
    restored=ops.add_summaries(context,point,resume_investigation=True)
    assert sent==['Op2'] and len(restored['overview']['analysis_focus']['post_reviews'])==3
    assert len(packets)==4


def test_warned_prose_is_never_a_trigger_but_new_bound_measurement_is_available():
    row=dict(app_name='a',test_scene_name='c',atom_scene_operation='o',agent_analysis=dict(status='succeeded'))
    key=operation_key(row)
    revision=dict(input_id='new',phase='revised',validation_warning='writing',overview=dict(refs=['M']),items=[])
    measurement=dict(kind='measurement',metric='running_ns',scope='comparable_stage',difference='+3 ms',execution='E')
    revision['finding_ir']=bind_findings(revision,dict(M=measurement),'new',operation_id=key)
    current=dict(row,operation_evidence=dict(operation_summary=revision))
    receipt=dict(policy='version-goal/7',operation_limit=5,deep_operations=[key])
    def changes():
        return focus.new_evidence([row],[current],receipt,lambda:None)
    [trigger]=changes()[key]
    assert trigger['difference']=='+3 ms' and 'text' not in trigger
    measurement['difference']='-5 ms'
    assert not changes()


@pytest.mark.parametrize('changed',[dict(side='baseline'),dict(application_name='B'),dict(operation_index=4),
    dict(test_case_execution_id='other'),dict(application_environment='host'),dict(data_directory='other')])
def test_transfer_cannot_cross_context(changed):
    rows=[dict(app_name='A',test_scene_name='C',atom_scene_operation=op) for op in ['start','end']]
    ids=list(map(operation_key,rows))
    scopes=[dict(test_case_name='C',test_case_execution_id='1',side='target',application_name='A',
            operation_name=name,operation_index=i,data_directory='d',application_environment='guest')
            for i,name in enumerate(['start','end'])]
    scopes[1].update(changed)
    assert not focus._adjacent_operations(dict(zip(ids,rows)),scopes,{ids[0]:[]})
