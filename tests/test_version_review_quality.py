"""Local model replies exercise the published version validation path."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from perfsage.vnext import operation_summary, summary_agent, version_graph


@pytest.mark.parametrize('host,model,proxy,temperature',[
    ('api.openai.com','gpt-6.1-terra',True,None),
    ('api.openai.com','gpt-4o',True,0),
    ('api.openai.com.invalid','gpt-6.1-terra',False,0),
    ('private.invalid','fixture',False,0),
])
def test_version_model_transport_and_temperature(monkeypatch,host,model,proxy,temperature):
    import httpx
    payloads=[]
    transports=[]
    def reply(request):
        payload=json.loads(request.content)
        payloads.append(payload)
        data=json.loads(payload['messages'][-1]['content'])
        if 'draft' in data:
            answer=dict(revised=None,decisions=[])
        elif 'facts' in data:
            answer=dict(overview='绘制负载',overview_refs=['F1'],items=[dict(priority='P1',title='绘制',
                        text='绘制负载',reason='直接证据',claim='mechanism',refs=['F1'])])
        else:
            answer=dict(groups=[dict(question='绘制',refs=['F1'])])
        return httpx.Response(200,json=dict(id='fixture',model=model,object='chat.completion',created=1,
            choices=[dict(index=0,finish_reason='stop',message=dict(role='assistant',content=json.dumps(answer)))]))

    class Client(httpx.AsyncClient):
        def __init__(self,**kwargs):
            transports.append(kwargs['trust_env'])
            super().__init__(transport=httpx.MockTransport(reply),**kwargs)

    monkeypatch.setattr(httpx,'AsyncClient',Client)
    monkeypatch.setenv('LANGCHAIN_OPENAI_TCP_KEEPALIVE','0')
    settings=dict(endpoints=[dict(model=model,url=f'https://{host}/v1/chat/completions',api_key='fixture')])
    facts=dict(F1=dict(kind='root',point='draw',operation='启动'))
    result=asyncio.run(operation_summary.request_version_findings(settings,facts,[],lambda:None))
    assert result['version_agent']['model_turns']==len(payloads)==3
    assert transports==[proxy]
    for payload in payloads:
        assert payload['model']==model
        if temperature is None:
            assert 'temperature' not in payload
        else:
            assert payload['temperature']==temperature


def run_graph(monkeypatch, facts, prior, operations, answer):
    async def offline(settings,prompt,evidence,check,**kwargs):
        async def respond(bound,turns):
            value=answer(json.loads(turns[-1].content))
            return SimpleNamespace(content=json.dumps(value),response_metadata={})
        model=SimpleNamespace(model_name='fixture',bind=lambda **kw:None)
        return await version_graph.investigate(model,prompt,evidence,respond,check)
    monkeypatch.setattr(summary_agent,'request_operation_json',offline)
    return asyncio.run(operation_summary.request_version_findings(
        {'offline':True},facts,prior,lambda:None,dict(operations=operations)))


def test_version_wait_operands_and_signed_stage_change_require_own_evidence():
    wait=dict(kind='preanalysis_root',pair_summary=dict(observation='同锁点账本 3.912 → 33.945 ms'))
    stage=dict(kind='measurement',scope='comparable_stage',metric='running_ns',
               execution='1.3.1.5',stage_index=0,difference_ns=-160324000,difference='-160.324 ms')
    check=operation_summary.unbound_quantities
    assert not check('同锁点从 3.912 ms 升至 33.945 ms',[wait],version=True)
    assert check('同锁点 9.912 → 33.945 ms',[wait],version=True)
    assert not check('执行 1.3.1.5 第 1 阶段减少 160.324 ms',[stage],version=True)
    assert check('执行 1.3.1.4 第 1 阶段减少 160.324 ms',[stage],version=True)
    assert check('运行增加 160.324 ms',[stage],version=True)
    assert check('运行 160.324 ms',[stage],version=True)


def test_version_repairs_only_the_invalid_issue(monkeypatch):
    facts={f'F{i}':dict(operation='启动',kind='preanalysis_root',name='锁等待') for i in range(6)}
    def answer(p):
        if 'edits' in p:
            assert list(p['edits'])==['1.issue']
            return {'1.issue':dict(claim='mechanism',refs=['F0'],text='锁等待增加')}
        if 'draft' in p:
            return dict(revised=None,decisions=[])
        if 'facts' in p:
            return dict(overview='等待增加',overview_refs=['F0'],items=[dict(priority='P1',title='锁等待',
                        text='锁等待增加',reason='已核实',claim='measurement',refs=list(facts))])
        return dict(groups=[dict(question='等待',refs=list(facts))])
    result=run_graph(monkeypatch,facts,[],{},answer)
    assert not result.get('validation_warning')
    assert result['items'][0]['refs']==['F0'] and result['items'][0]['claim']=='mechanism'


def test_version_reconciles_repeated_quantity_in_overview_only(monkeypatch):
    facts={'F1':dict(operation='启动',kind='preanalysis_root',name='锁等待',difference='8.000 ms')}
    def answer(p):
        if 'edits' in p:
            assert list(p['edits'])==['0.overview']
            assert p['edits']['0.overview']['refs']==['F1']
            return {'0.overview':'启动时锁等待增加。'}
        if 'draft' in p:
            return dict(revised=None,decisions=[])
        if 'facts' in p:
            return dict(overview='启动时锁等待增加 8 ms。',overview_refs=['F1'],items=[
                dict(priority='P1',title='锁等待',text='启动时锁等待增加 8.000 ms。',reason='直接证据',
                     claim='mechanism',refs=['F1'])])
        return dict(groups=[dict(question='等待',refs=['F1'])])
    result=run_graph(monkeypatch,facts,[],{},answer)
    assert result['overview']['text']=='启动时锁等待增加。'
    assert result['items'][0]['text']=='启动时锁等待增加 8.000 ms。'
    assert result['version_agent']['audit']['field_review']['applied']==['0.overview']


def test_version_group_repair_rebinds_review_decisions(monkeypatch):
    facts={ref:dict(operation=label,kind='root',topic=topic)
           for ref,label,topic in [('F1','甲','lock'),('F2','乙','lock'),('F3','乙','io')]}
    prior=[dict(operation='乙',findings=[dict(decision_key='D1',review_id='lock',refs=['F2']),
                                       dict(decision_key='D2',review_id='io',refs=['F3'])])]
    def answer(p):
        if 'edits' in p:
            assert set(p['facts'])=={'F1','F2'}
            return {'1.issue':dict(claim='mechanism',refs=['F1','F2'],text='甲乙均有锁等待')}
        if 'draft' in p:
            return dict(revised=None,decisions=[['D1',2,'乙锁等待'],['D2',3,'乙 IO']])
        if 'facts' in p:
            return dict(overview='甲乙均有等待',overview_refs=['F1','F2'],items=[
                dict(priority='P1',title=text,text=text,reason='已核实',claim='mechanism',refs=[ref])
                for ref,text in [('F1','甲锁等待'),('F2','乙锁等待'),('F3','乙 IO')]])
        return dict(groups=[dict(question='等待',refs=list(facts))])
    result=run_graph(monkeypatch,facts,prior,{},answer)
    assert not result.get('validation_warning')
    assert [item['refs'] for item in result['items']]==[['F1','F2'],['F3']]
    assert [d['issue'] for d in result['version_agent']['audit']['dispositions']]==[1,2]


@pytest.mark.parametrize('mode',['rebind','rewrite','wrong_frame','unrepaired','timeout','all_invalid'])
def test_version_checks_quantities_after_merging_and_keeps_other_findings(monkeypatch,mode):
    facts={
        'F55':dict(operation='销毁后启动',kind='measurement',side='target',observation_id='frame-A',duration='105.760 ms'),
        'F63':dict(operation='销毁后启动',kind='preanalysis_root',topic='wait',name='锁等待',duration='10.997 ms'),
        'F70':dict(operation='重启后启动',kind='preanalysis_root',topic='wait',name='线程高负载',duration='19.757 ms'),
        'F20':dict(operation='销毁后启动',kind='measurement',scope='paired_frame',target_frame='frame-A',difference='+37.927 ms'),
        'F21':dict(operation='重启后启动',kind='measurement',scope='paired_frame',target_frame='frame-A',difference='+37.927 ms'),
        'F22':dict(operation='销毁后启动',kind='measurement',scope='paired_frame',target_frame='other',difference='+37.927 ms'),
        'F1':dict(operation='销毁后启动',kind='root',topic='load',name='测量'),
    }
    prior=[dict(operation='销毁后启动',findings=[
        dict(decision_key='D1',review_id='wait',refs=['F63']),
        dict(decision_key='D2',review_id='measure',refs=['F1'])])]
    calls=[]
    def answer(p):
        if 'quantity_edits' in p:
            calls.append(p)
            assert set(p['facts'])=={'F55','F63','F70','F20'}
            assert list(p['quantity_edits'])==['1.text']
            if mode=='timeout':
                raise TimeoutError('local correction timeout')
            if mode=='rewrite':
                return {'1.text':dict(text='销毁后启动出现锁等待。',add_refs=[])}
            if mode in ('rebind','wrong_frame'):
                return {'1.text':dict(text='销毁后启动阻塞贡献净增 37.927 ms。',
                                    add_refs=['F20' if mode=='rebind' else 'F22'])}
            return {}
        if 'edits' in p:
            return {'1.issue':dict(claim='mechanism',refs=['F63','F55','F70'],text='销毁后启动阻塞贡献净增 37.927 ms。')}
        if 'draft' in p:
            return dict(revised=None,decisions=[['D1',1,'阻塞'],['D2',0 if mode=='all_invalid' else 3,'测量']])
        if 'facts' in p:
            issues=[dict(priority='P1',title=title,text=title,reason='直接证据',claim='mechanism',refs=refs)
                    for title,refs in [('锁等待',['F63','F55']),('线程高负载',['F70']),('测量负载',['F1'])]]
            return dict(overview='不同启动场景的表现存在差异。',overview_refs=['F55','F70'],
                        items=issues[:2] if mode=='all_invalid' else issues)
        return dict(groups=[dict(question='启动',refs=list(facts))])
    result=run_graph(monkeypatch,facts,prior,{},answer)
    assert len(calls)==1
    audit=result['version_agent']['audit']
    if mode=='all_invalid':
        assert '37.927 ms' in result['evidence_error']
    elif mode in ('wrong_frame','unrepaired','timeout'):
        from perfsage.vnext.version_summary import reviewed_version, reusable_version
        assert not result.get('evidence_error') and result['validation_warning']
        version=reviewed_version(dict(status='succeeded'),dict(result,html='已核实的测量结论',finding_ir={}))
        assert version['synthesis_status']=='partial' and not reusable_version(version,None)
        assert [i['text'] for i in result['items']]==['测量负载']
        assert audit['unresolved']==['D1']
        assert [(d['decision_key'],d['issue']) for d in audit['dispositions']]==[('D2',1)]
        assert audit['excluded_issues']==[1]
    else:
        assert not result.get('validation_warning')
        assert result['items'][1]['text']=='测量负载'
        assert ('37.927' in result['items'][0]['text'])==(mode=='rebind')
        assert ('F20' in result['items'][0]['refs'])==(mode=='rebind')


def test_cpu_example_is_complete_without_secondary_series():
    from perfsage.vnext.version_summary import _saved_findings
    cpu=dict(identity='frame',frame_id=189272,candidates=[125439],basis='retain',
             running={'delta_ns':21223000},uncovered_ns=[0,0],points=[
                 dict(name='measure',focal_ns=24763000,mean_ns=3540000,delta_ns=21223000)])
    row=dict(operation_evidence=dict(comparison_ledger=dict(frame_cpu=[cpu])))
    item,=_saved_findings(row)
    fact=dict(kind='operation_measurement',evidence_detail=item['evidence_detail'])
    assert not operation_summary.unbound_quantities('目标 24.763 ms，基线 3.540 ms', [fact])
    assert item['example']==dict(target_vsync=189272,baseline_vsync=125439,target_cpu='24.763 ms',
                                 baseline_cpu='3.540 ms',difference='+21.223 ms')
    cpu['uncovered_ns']=[3571000,584000]
    assert not _saved_findings(row)


@pytest.mark.parametrize('states,scope',[([0],'基线正常、目标丢帧'),([1],'两版均丢帧'),([None],None)])
def test_version_cpu_scope_follows_peak_pair_only(states,scope):
    from perfsage.vnext.version_summary import _saved_findings
    def frame(identity,target,baseline,delta,controls):
        return dict(identity=identity,frame_id=target,candidates=[baseline],baseline_states=controls,
                    basis='retain',running={'delta_ns':delta},uncovered_ns=[0,0],points=[
                        dict(name='measure',focal_ns=4208000+delta,mean_ns=4208000,delta_ns=delta)])
    frames=[frame('other',3100,3071,152000,[1]),frame('peak',3200,3173,755000,states)]
    row=dict(operation_evidence=dict(comparison_ledger=dict(frame_cpu=frames)))
    item,=_saved_findings(row)
    assert item['target_frames']==2 and 'milestone_scope' not in item
    assert item['example']['target_vsync']==3200 and item['example']['baseline_vsync']==3173
    assert item['example'].get('frame_scope')==scope
    assert item['example']['difference']=='+0.755 ms'


@pytest.mark.parametrize('platform',['openharmony','aosp','guest','host'])
@pytest.mark.parametrize('reorder',[False,True])
def test_version_audit_preserves_agent_order_and_final_decisions(monkeypatch,platform,reorder):
    facts={ref:dict(kind='operation_measurement',operation=label,platform=platform,
                    mechanism=phase,caliber='phase_elapsed',scope='基线正常、目标丢帧',
                    milestone_scope='target_only_jank',difference=delta)
           for ref,label,phase,delta in [('F1','甲','绘制','+80 ms'),('F2','甲','布局','+12 ms'),
                                         ('F3','乙','布局','+10 ms')]}
    prior=[dict(operation='甲',findings=[dict(decision_key='D1',review_id='review',refs=['F1'])])]
    draw=dict(title='绘制',text='甲绘制变慢',reason='甲有直接配对',claim='measurement',refs=['F1'])
    layout=dict(title='布局',text='甲乙布局变慢',reason='甲乙的配对同向',claim='measurement',refs=['F2','F3'])
    def report(first,second):
        return dict(overview=first['text'],overview_refs=['F2','F3','F1'],
                    items=[dict(first,priority='P1'),dict(second,priority='P2')])
    def answer(p):
        if 'draft' in p:
            assert p['draft']==report(draw,layout)
            return dict(revised=report(layout,draw) if reorder else None,
                        decisions=[['D1',2 if reorder else 1,'甲绘制配对']])
        if 'facts' in p:
            return report(draw,layout)
        return dict(groups=[dict(question='布局和绘制',refs=list(facts))])
    result=run_graph(monkeypatch,facts,prior,{n:dict(app='应用',case=n) for n in ('甲','乙')},answer)
    audit=result['version_agent']['audit']
    assert result['version_agent']['model_turns']==3 and not result.get('validation_warning')
    assert audit['draft_order']==[dict(priority='P1',refs=['F1']),dict(priority='P2',refs=['F2','F3'])]
    assert audit['revised']==reorder and not audit['unresolved']
    assert result['items'][0]['refs']==(layout if reorder else draw)['refs']
    assert result['items'][audit['dispositions'][0]['issue']-1]['refs']==['F1']


@pytest.mark.parametrize('platform',['openharmony','aosp','guest','host'])
def test_series_scope_does_not_borrow_a_phase_match(platform):
    facts=[dict(kind='measurement',platform=platform,scope='observed_frame_series',function='measure',
                side=side,examples=[dict(vsync=n,load=value)]) for side,n,value in (
                    ('target',2559,'7.147 ms'),('baseline',2693,'4.252 ms'))]
    facts.append(dict(kind='operation_measurement',mechanism='frame-milestone:layout_to_draw',
                      example=dict(target_vsync=2559,baseline_vsync=2693,difference='+18.437 ms')))
    check=operation_summary.unbound_quantities
    bad='终端重启一对帧从 4.252 ms 增至 7.147 ms。'
    assert check(bad,facts,version=True)=={('4.252','ms'),('7.147','ms')}
    assert not check('目标侧观测 7.147 ms，基线侧观测 4.252 ms，不能判定增量。',facts,version=True)
    assert not check('目标侧多次记录中一例为 7.147 ms，缺少同点位对照。',facts,version=True)
    assert not check('同阶段增加 18.437 ms。另有单侧观测 7.147 ms。',facts,version=True)
    assert not check(bad,facts)  # operation-level validation is unchanged


@pytest.mark.parametrize('mode',['correct','drop_target','drop_both','original_half','unrelated_series'])
def test_preserve_verified_cpu_values_when_repairing(monkeypatch,mode):
    pair=dict(target_vsync=189272,baseline_vsync=125439,target_cpu='24.763 ms',
              baseline_cpu='3.540 ms',difference='+21.223 ms')
    facts=dict(F1=dict(kind='operation_measurement',operation='启动',mechanism='frame-cpu-unique-point:measure',
                      caliber='cpu_running',scope='一对一配对中的同名点位',difference='+45.576 ms',example=pair),
               F2=dict(kind='measurement',scope='observed_frame_series',operation='启动',side='target',load='7.147 ms'))
    complete='测量主线程 CPU 从 3.540 ms 增至 24.763 ms。'
    half='测量主线程 CPU 基线 3.540 ms，目标有所增加。'
    original=half if mode=='original_half' else complete+'另有样本增加 7.147 ms。'
    calls=[]
    def answer(p):
        calls.append(p)
        if 'edits' in p:
            edit=p['edits']['1.text']
            assert set(edit['preserve'])=={'24.763 ms','3.540 ms'}
            fixed={'drop_target':half,'drop_both':'测量有所增加。',
                   'unrelated_series':complete+'另有样本增加 7.147 ms。'}.get(mode,complete)
            return {'1.text':fixed}
        if 'draft' in p:
            return dict(revised=None,decisions=[])
        if 'facts' in p:
            return dict(overview='测量增加',overview_refs=['F1'],items=[dict(priority='P1',title='测量',
                        text=original,reason='直接量测',claim='measurement',refs=['F1','F2'])])
        return dict(groups=[dict(question='测量',refs=['F1','F2'])])
    result=run_graph(monkeypatch,facts,[],{},answer)
    assert len(calls)==4
    receipt=result['version_agent']['audit']['field_review']
    if mode in ('correct','original_half'):
        assert receipt['applied']==['1.text'] and not result.get('validation_warning')
        assert result['items'][0]['text']==complete
    else:
        assert not receipt['applied'] and result['validation_warning']
        assert result['items'][0]['text']==original


@pytest.mark.parametrize('mode',['valid','one_case','not_cited','bad_number','unavailable','no_candidate','single_case'])
def test_overview_repairs_text_and_sources_together(monkeypatch,mode):
    facts={f'F{i}':dict(kind='root',point='draw',operation=label)
           for i,label in enumerate(('打开','返回','滑动','点击'),1)}
    operations={name:dict(app='应用',case='甲' if i<2 or mode=='single_case' else '乙')
                for i,name in enumerate(('打开','返回','滑动','点击'))}
    refs=['F1','F2'] if mode=='no_candidate' else ['F1','F2','F3']
    calls=[]
    def answer(p):
        calls.append(p)
        if 'edits' in p:
            assert list(p['edits'])==['0.overview'] and set(p['facts'])==set(refs)
            if mode=='unavailable':
                raise TimeoutError('no patch')
            chosen={'one_case':['F1','F2'],'not_cited':['F1','F4']}.get(mode,['F1','F3'])
            return {'0.overview':dict(text='绘制多 999 ms' if mode=='bad_number' else '甲乙均有绘制负载',refs=chosen),
                    '1.title':'越权修改'}
        if 'draft' in p:
            return dict(revised=None,decisions=[])
        if 'facts' in p:
            return dict(overview='原总述',overview_refs=['F1','F2'],items=[dict(
                priority='P1',title='绘制',text='绘制负载',reason='直接证据',refs=refs,claim='mechanism')])
        return dict(groups=[dict(question='绘制',refs=list(facts))])
    result=run_graph(monkeypatch,facts,[],operations,answer)
    assert result['items'][0]['title']=='绘制' and result['items'][0]['refs']==refs
    assert len(calls)==(3 if mode in ('single_case','no_candidate') else 4)
    if mode=='valid':
        assert result['overview']==dict(text='甲乙均有绘制负载',refs=['F1','F3'])
        assert not result.get('validation_warning')
    else:
        assert result['overview']==dict(text='原总述',refs=['F1','F2'])
        if mode=='single_case':
            assert not result.get('validation_warning')
        else:
            assert 'two cases' in result['validation_warning']


@pytest.mark.parametrize('platform',['openharmony','aosp','guest','host'])
@pytest.mark.parametrize('mode',['fixed','conflict','billing'])
def test_disposition_scope_is_consistent_across_turns(monkeypatch,platform,mode):
    facts={f'F{i}':dict(kind='root',operation='启动',scope='observed_frame_series',
                        function='measure',platform=platform,side='target' if i==1 else 'baseline')
           for i in range(1,5)}
    facts['F3']['platform']='guest' if platform!='guest' else 'host'
    facts['F4']['function']='traversal'
    prior=[dict(operation='启动',findings=[dict(decision_key='D1',review_id='review',refs=list(facts))])]
    turns=[]
    def answer(p):
        turns.append(p)
        if 'final' in p:
            assert p['checklist']['D1']['sides']==dict(target=['F1'],baseline=['F2'])
            if mode=='billing':
                import httpx
                from openai import APIStatusError
                response=httpx.Response(402,request=httpx.Request('POST','https://offline.invalid'))
                raise APIStatusError('Insufficient Balance',response=response,body={})
            return dict(decisions=[['D1',0,'两侧样本未逐帧配对' if mode=='fixed' else '测量仅有目标侧记录']])
        if 'draft' in p:
            assert p['decision_scopes']['D1']['sides']==dict(target=['F1'],baseline=['F2'])
            return dict(decisions=[['D1',0,'测量只有目标侧记录']])
        if 'facts' in p:
            return dict(overview='测量负载',overview_refs=['F1'],items=[dict(priority='P1',title='测量',
                        text='测量负载',reason='直接证据',claim='mechanism',refs=['F1'])])
        return dict(groups=[dict(question='测量',refs=list(facts))])
    result=run_graph(monkeypatch,facts,prior,{},answer)
    audit=result['version_agent']['audit']
    assert len(turns)==4 and audit['side_conflicts'][0]['decision_key']=='D1'
    assert audit['unresolved']==([] if mode=='fixed' else ['D1'])
    if mode=='billing':
        assert audit['decision_error']['status_code']==402 and result['validation_warning']
        assert not audit['decision_pages']
