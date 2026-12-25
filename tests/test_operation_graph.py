import asyncio
import json
from types import SimpleNamespace

import pytest

pytest.importorskip('langgraph.graph')

from perfsage.vnext.operation_graph import (investigate, conflicting_overview, _heading_issue, _check_finding, _core_plan,
                                             _merge_supply, _supply_copy, _priority_evidence, _core_candidates,
                                             _series_scope, _coverage_review, _apply_review, _separate_waits, _load_summary)
from perfsage.vnext.operation_domains import attribution, owner_evidence, source_candidates


@pytest.mark.parametrize('platform,domain', [('harmony','rs'),('harmony','ui'),('guest','ui'),('aosp','ui')])
def test_issue_means_pair_only_affected_new_target_frames(platform,domain):
    from perfsage.vnext.operation_summary import paired_issue_facts, _finish_operation

    def frame(i,status,target,base,point='draw'):
        issue = dict(key=['load','main',point],title=point,target_us=target,baseline_us=base)
        return dict(platform=platform,domain=domain,status=status,observation_id=str(i),target=i,
                    execution_id=str(i),frame_attribution_difference=dict(issue_operands=[issue]))

    frames = [frame(1,'normal',4000,2000),frame(2,'normal',1000,2000),
              frame(3,'unmatched',7000,0),frame(4,'normal',0,9000),
              frame(5,'jank',20000,3000),frame(6,'jank',40000,0,'measure'),
              dict(frame(7,'normal',80000,0),excluded=True)]
    fact, = paired_issue_facts(frames+[frames[0]])
    assert fact['baseline_status']=='mixed' and fact['unmatched_frames']==1
    assert fact['target_frames']==fact['frames']==3 and fact['baseline_frames']==2
    assert fact['positive_frames']==2 and fact['affected']==['3','1']
    assert (fact['target_mean'],fact['baseline_mean'],fact['increase'])==('4.000 ms','1.333 ms','2.667 ms')
    assert fact['shared_jank']['mean_delta']=='+17.000 ms'
    assert not list(paired_issue_facts(frames[4:6]))
    summary = dict(impact_ordered=True,overview=dict(refs=['F1']),items=[dict(refs=['F1'],priority='P1')])
    _finish_operation({}, {}, summary, {'F1':fact}, 'first','input',{},None,balance=dict(text=''))
    item, = summary['items']
    assert not item['new_issue'] and item['impact_scope']=='，2 帧耗时增加，帧均增加 4.500 ms'
    assert '2 帧累计增加 9.000 ms，帧均增加 4.500 ms' in item['impact_comparison']
    assert '基线 1.000 ms → 目标 5.500 ms' in item['impact_comparison']
    assert '未匹配 1 帧按零记账' in item['impact_comparison']
    assert '1 帧合计减少 1.000 ms' in item['net_impact_note']
    assert '全部 3 帧计算，帧均净增 2.667 ms' in item['net_impact_note']
    assert '+17.000 ms' in item['shared_jank_note'] and '双方' not in item['impact_scope']


@pytest.mark.parametrize('platform', ['aosp','guest','harmony'])
@pytest.mark.parametrize('pattern', ['thread','mechanism','both','scattered'])
def test_lock_patterns_replace_parent_and_use_only_their_own_frames(platform,pattern):
    from perfsage.vnext.operation_summary import paired_issue_facts, _finish_operation
    frames=[]
    for i,amount in enumerate([5000,4000,600,500,3000]):
        name = 'pool' if pattern in ('thread','both') and i<2 else f'worker-{i}'
        part = 'load' if pattern in ('mechanism','both') and i<2 else [
            'frequency_ramp','priority_inversion','io_wait','idle_wait','load'][i]
        peer=dict(group='lock',role='main',lock_group=['art_runtime_lock','List'],thread_name=name,
                  part=part,mechanism_us=amount-100,title='关联线程 '+name,text='等待 List 锁，'+name)
        issue=dict(key=['lock','main','art_runtime_lock','List'],title='List锁竞争',target_us=amount,baseline_us=0)
        frames.append(dict(platform=platform,domain='ui',status='normal' if i<4 else 'jank',
                           observation_id=str(i),execution_id=str(i),target=i,baseline=20+i,
                           frame_attribution_difference=dict(issue_operands=[issue],blocking_evidence=[peer])))
    fact,=paired_issue_facts(frames)
    if pattern=='scattered':
        assert 'lock_pattern' not in fact and fact['positive_frames']==4
        assert fact['shared_jank']['frames']==1
    else:
        assert fact['affected']==['0','1'] and fact['delta_us']==9000
        if pattern=='mechanism':
            assert fact['shared_jank']['frames']==1
        else:
            assert 'shared_jank' not in fact
        assert ('pool' in fact['lock_pattern'])==(pattern!='mechanism')
        assert ('高负载' in fact['lock_pattern'])==(pattern!='thread')
        summary=dict(impact_ordered=True,overview=dict(refs=['F1']),
                     items=[dict(refs=['F1'],priority='P1',title='List锁竞争')])
        _finish_operation({}, {},summary,{'F1':fact},'first','id',{},None,balance=dict(text=''))
        item,=summary['items']
        assert fact['lock_pattern'] in item['title'] and '2 帧耗时增加，帧均增加 4.500 ms' in item['impact_scope']
        assert '同一锁共 4 帧' in item['blocking_note'] and '10.100 ms' in item['blocking_note']
    for frame in frames:
        frame['execution_id']='same'
    assert 'lock_pattern' not in next(paired_issue_facts(frames))


def test_impact_plan_uses_positive_frame_count_then_signed_time():
    from perfsage.vnext.operation_summary import paired_issue_facts
    from perfsage.vnext.operation_behavior_report import issue_operands
    frames=[]
    for n in range(2):
        changes=[dict(name=name,role='main',target_us=us,baseline_us=1000) for name,us in
                 [('draw',2000),('layout',3000),('measure',20000 if not n else 500)]]
        operands=issue_operands({}, {}, dict(status='measured',function_changes=changes))
        frames.append(dict(observation_id=str(n),target=n,execution_id=n,status='normal',domain='ui',
                           frame_attribution_difference=dict(issue_operands=operands)))
    facts={f['point']:f for f in paired_issue_facts(frames)}
    facts['measure']['shared_jank'] = dict(frames=100,mean_delta='+500.000 ms')
    # An improving baseline occurrence also rules out an operation-wide new issue.
    facts['lock'] = dict(facts['measure'],point='ClassLinker',increased_only=dict(
        target_us=1500,baseline_us=0,improved_frames=1),baseline_us=100,delta_us=1400)
    facts['other'] = dict(facts['measure'], baseline_status='jank',positive_frames=100)
    assert facts['measure']['positive_frames']==1
    assert facts['measure']['increase']=='9.250 ms'
    assert facts['measure']['target_mean']=='10.250 ms'
    assert facts['measure']['baseline_mean']=='1.000 ms'
    model=SimpleNamespace(bind=lambda **kwargs:None)
    async def invoke(model,turns):
        data=json.loads(turns[-1].content)
        assert 'other' not in data['issues'] and 'shared_jank' not in turns[-1].content
        if 'order' in data:
            assert data['order']==['layout','draw','measure','lock']
            assert data['change']['lock']=='增加'
            answer=dict(overview='布局负载增加',items={name:dict(priority='P1',title='锁竞争增加' if name=='lock' else name+'负载增加',
                        text='存在多次调用。') for name in data['order']})
        else:
            # The editor missed the leading regression when selecting evidence.
            answer=dict(items=[dict(issue=r) for r in ('measure','draw','lock')])
        return SimpleNamespace(content=json.dumps(answer),tool_calls=[])
    result=asyncio.run(investigate(model,[SimpleNamespace(content='')],{},dict(facts=facts),
                                   invoke,lambda a:a,lambda:None))
    assert result['impact_ordered'] and result['items'][0]['refs']==['layout']


@pytest.mark.parametrize('bad_title', ['新增List锁竞争', 'List锁竞争增加'])
def test_impact_editor_repairs_nonzero_baseline_and_missing_lock_peer(bad_title):
    detail = '主线程等待List锁，关联线程 PoolWorker 优先级反转'
    fact = dict(kind='measurement', scope='issue_comparison', category='lock', point='List锁竞争',
                positive_frames=2, delta_us=3000, baseline_status='normal', baseline_us=100,
                blocking_detail=detail)
    model = SimpleNamespace(bind=lambda **kwargs:None)
    calls = []

    async def invoke(model, turns):
        data = json.loads(turns[-1].content)
        if 'order' not in data:
            answer = {'items':[{'issue':'F1'}]}
        else:
            assert data['change']=={'F1':'增加'}
            calls.append(data)
            item = dict(priority='P1',title='List锁竞争增加',text='新增丢帧中，'+detail)
            if 'correction' not in data:
                item.update(title=bad_title,text='主线程等待锁。')
            answer = dict(overview='List锁竞争增加',items={'F1':item})
        return SimpleNamespace(content=json.dumps(answer),tool_calls=[])

    result = asyncio.run(investigate(model, [], {}, dict(facts={'F1':fact}), invoke, lambda a:a, lambda:None))
    assert len(calls)==2
    assert result['items'][0]['title']=='List锁竞争增加'
    assert result['items'][0]['text']=='新增丢帧中，'+detail


@pytest.mark.parametrize('platform', ['aosp','harmony','guest'])
@pytest.mark.parametrize('repair', [False, True])
def test_single_operation_default_graph_keeps_priority_samples_and_limits(monkeypatch, platform, repair):
    from perfsage.vnext import summary_agent
    from perfsage.vnext.operation_summary import compose_operation_summary
    from perfsage.vnext.single_version_summary import SCHEMA

    row = dict(atom_scene_operation='_上滑_转场', target_count=2,
               operation_evidence=dict(schema=SCHEMA, summary_html='<p>本次有 2 帧丢帧。</p>'),
               operation_statistics=dict(retained_statistics=[
                   dict(title='测量负载', root_cause_id='function_load', root_group_ref='load',
                        statistics=dict(target_frames=2,target_ns=91000000,roots=[dict(function='measure')],
                                        baseline_comparison=dict(target_frames=0,target_ns=0))),
                   dict(title='调度等待', root_cause_id='cpu_supply', root_group_ref='supply',
                        statistics=dict(target_frames=1,target_ns=3000000,roots=[]))]))
    settings = dict(enabled=True,endpoints=[dict(id='local',model='fixture',url='https://offline.invalid')])
    frames = [dict(target_frame=dict(observation_id=f'f{i}',vsync_id=201+i,side='target',source_id='source',
                   execution_id='1',platform=platform,thread_id=100,start_ns=i*50000000,end_ns=(i+1)*50000000),
                   preanalysis_root_groups=['load'],status='succeeded') for i in range(2)]
    frames[0].update(investigation_id='deep',context_basis='frame',investigation_json=dict(roots=[
        dict(side='target',mechanism='phase_high_load',point='measure',summary='测量负载',impact_ms=49,
             impact_caliber='window_projection',causal_qualifier='proven')]))
    frames[1].update(method='native_group_check',group_check=dict(rule='function-exclusive-running/1',
                     receipt_id='sample',seed='f0',measured_ns=42000000))
    stages = []

    async def request(config,prompt,evidence,check,*,agent_validator,**kwargs):
        assert config['operation_harness']=='langgraph' and evidence['scope']=='single_operation'
        assert 'frame_count_balance' not in evidence
        tools = {fn.__name__:fn for fn in kwargs.get('evidence_tools',[])}
        assert not {'read_frame_match','read_operation_baseline','scan_difference_scope'} & tools.keys()
        facts = evidence['facts']
        roots = {f['root_group_ref']:k for k,f in facts.items() if f['kind']=='preanalysis_root'}
        assert 'baseline' not in facts[roots['load']]
        refs = [roots['load']]+[r for r,f in facts.items() if f['kind']=='root' or f.get('source')=='native_group_check']

        async def invoke(model,messages):
            stage = messages[0].content.split('】')[0][1:]
            stages.append(stage)
            if stage in ('核心瓶颈筛选','正式成文'):
                # JSON-object mode requires an explicit format instruction, even with an example.
                assert 'json' in messages[0].content.lower()
            data = json.loads(messages[1].content)
            if stage=='调查与发现':
                assert set(roots.values()) <= set(data['primary_refs'])
                assert all(facts[r]['allowed_claims'] and facts[r]['kind']!='investigation_excerpt'
                           for r in data['primary_refs'])
                answer = dict(items=[dict(finding='等待',refs=[roots['supply']]),dict(finding='测量',refs=refs)])
            elif stage=='核心瓶颈筛选':
                answer = {'0':dict(decision='P3',role='support',reason='影响范围较小'),
                          '1':dict(decision='P1',role='core',reason='多帧集中',business='测量',
                                   mechanism='执行负载',against='0')}
            elif stage=='正式成文':
                assert data['plan'][0]['refs']==refs and data['plan'][1]['supporting']
                item = dict(index=0,title='界面测量（measure）涉及 2 帧',text='测量负载累计 91 ms。')
                if evidence['phase']=='revised':
                    item.update(text='同路径核验的函数负载为 42 ms。',boundary='该帧未独立调查。')
                answer = dict(overview='主要耗时集中在界面测量。',show_timeline=True,
                              items=[dict(index=1,title='调度等待',text='记录影响 3 ms。'),item])
                if repair and evidence['phase']=='revised':
                    answer['overview']='比基线明显改善。'
                    item['text']='同路径核验的函数负载为 42 ms，可节省 51.5 ms。'
                    item['boundary']='缺少调用上下文；该帧未独立调查。'
            elif stage=='操作量值局部修订':
                assert set(data)=={'overview','items.0.text','items.0.boundary'}
                assert '一句话' in data['items.0.boundary']['instruction']
                assert json.loads(messages[0].content.splitlines()[-1]).keys()==data.keys()
                assert data['overview']['remove_wording']=='基线'
                assert data['items.0.text']['keep']==['42 ms']
                assert set(data['items.0.text']['facts']) == set(refs)
                answer={'overview':'主要耗时集中在界面测量。','items.0.text':'同路径核验的函数负载为 42 ms。',
                        'items.0.boundary':'该帧未独立调查。'}
            else:
                raise AssertionError(stage)
            return SimpleNamespace(content=json.dumps(answer),tool_calls=[])
        model=SimpleNamespace(bind=lambda **kw:'writer')
        return await investigate(model,[SimpleNamespace(content=prompt)],{},evidence,invoke,agent_validator,check)

    monkeypatch.setattr(summary_agent,'request_operation_json',request)
    for phase,inv in [('first',None),('revised',dict(frame_comparisons=frames))]:
        row=compose_operation_summary(row,settings,lambda:None,has_baseline=False,investigation=inv)
        summary=row['operation_evidence']['operation_summary']
        assert summary['phase']==phase and not summary.get('validation_warning')
        story=summary['operation_story']
        assert story['mode']=='single' and story['layout']=='core' and story['intent']['description']=='上滑'
        assert story['support_indices']==[1] and story['candidate_count']==2
        assert [f['priority'] for f in summary['items']]==['P1','P3']
        assert summary['items'][0]['difference_category']=='负载类'
        assert summary['items'][1]['difference_category']=='供给类'
        assert not set(summary['overview']['refs']) & set(summary['items'][1]['refs'])
        if phase=='first':
            assert not story['views']
        else:
            assert story['views'][0]['platform']==platform
            assert all('baseline' not in c for c in story['views'][0]['columns'])
            core=summary['items'][0]
            assert '同路径核验' in core['comparison_rows'][0][3]
            assert core['text'].endswith(core['boundary']) and '未独立调查' in core['boundary']
            assert set(core['refs'])<=summary['finding_ir']['bindings'].keys()
    assert stages==['调查与发现','核心瓶颈筛选','正式成文']*2+(['操作量值局部修订'] if repair else [])
    if repair:
        assert summary['last_attempt']['copy_repair']['status']=='succeeded'
        assert '51.5 ms' not in core['text']
    assert 'operation_harness' not in settings


def test_current_version_is_not_a_comparison():
    from perfsage.vnext.operation_story import check_single_copy
    check_single_copy(dict(overview='当前版本共 17 帧丢帧。',items=[]))


def test_single_repair_identifies_length_and_gap_without_changing_supported_text():
    from perfsage.vnext.operation_summary import OperationCopyRepair
    facts={'F1':dict(kind='preanalysis_root',name='布局负载')}
    answer=dict(overview='界面测量负载较高。'*20,overview_refs=['F1'],
                items=[dict(title='布局负载',text='界面测量负载较高。',refs=['F1'],boundary='仅为估算。')])
    repair=OperationCopyRepair(answer,facts,True,'invalid overview')
    assert set(repair.fields)=={'overview','items.0.boundary'}
    assert '145' in repair.fields['overview']['instruction']
    assert '未确认' in repair.fields['items.0.boundary']['instruction']


@pytest.mark.parametrize('copy',['比基线慢 4 ms','帧配对已确认','预计优化收益 5 ms','新版相对上一版劣化','新增丢帧 2 帧','当前版本比前版慢','前一版本耗时较低'])
def test_single_copy_rejects_cross_version_inference(copy):
    from perfsage.vnext.operation_story import check_single_copy
    for field in ('title','text','boundary','overview'):
        item=dict(title='测量',text='负载集中')
        answer=dict(overview='主线程测量',items=[item])
        (answer if field=='overview' else item)[field]=copy
        with pytest.raises(ValueError,match='单版本'):
            check_single_copy(answer)


@pytest.mark.parametrize('n',[0,1,2,5])
def test_core_decisions_have_no_quota_and_keep_whole_findings(n):
    plan=[dict(refs=[str(i)],examples=[1,2],finding='work') for i in range(5)]
    decision={str(i):dict(decision='P2' if i<n else 'evidence',reason='依据',role='core',
                          business='工作',mechanism='独立等待',against=str((i+1)%5)) for i in range(5)}
    core=_core_plan(plan,decision,{},{})
    assert core==[dict(f,priority='P2',business='工作') for f in plan[:n]]
    assert 'priority' not in plan[0]
    decision.pop('0')
    with pytest.raises(ValueError,match='未覆盖'):
        _core_plan(plan,decision,{},{})
    decision['0']=dict(decision='P1',reason='')
    with pytest.raises(ValueError,match='取舍'):
        _core_plan(plan,decision,{},{})


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
def test_business_group_keeps_both_loads_and_separate_same_frame_wait(platform):
    facts={}
    plan=[]
    for i,frames in enumerate(([1,2,3,4],[1,2,3,4,5])):
        point='work'+str(i)
        t,b='T'+str(i),'B'+str(i)
        for ref,side,hits in [(t,'target',frames),(b,'baseline',[8])]:
            facts[ref]=dict(scope='observed_frame_series',platform=platform,function=point,
                side=side,source_id=side,execution='1',thread_id=9,selected='7 帧',complete='7 帧',
                interval_ms=120,jank_vsyncs=hits,jank_vsyncs_complete=True,
                examples=[dict(vsync=1,calls=2,load='5 ms',saved_jank=True)])
        item=dict(basis='distribution',category='负载',anchors=[t],primary_refs=[t],
                  refs=[t,b],load_refs=[t,b],load_deltas={point:i+1},examples=[1],finding=point)
        item['headline_scope']=_series_scope(item,facts)
        item['measured_frames']=[1,5] if i else [1]
        plan.append(item)
    plan.append(dict(category='I/O 阻塞',basis='paired',refs=['IO'],thread_io_pairs=[dict(target=1)],
                     headline_scope=dict(vsyncs=[1],count=1)))
    candidates=_core_candidates(plan,facts,{1:dict(status='normal',baseline=9)})
    assert candidates['0']['load_samples']=={'work0':{1:dict(calls=2,load='5 ms')}}
    assert candidates['1']['comparison_frames'][1]=='基线正常'
    choices={'0':dict(decision='merge',into='1',reason='同一次数据刷新'),
             '1':dict(decision='P2',role='core',business='刷新',extra_frames=[5],against='2',reason='跨帧反复'),
             '2':dict(decision='P1',role='core',business='读文件',mechanism='主线程同步等待',
                      against='1',reason='正常对照帧内等待增加更明显')}
    wait,load=_core_plan(plan,choices,candidates,facts)
    assert wait['refs']==['IO'] and load['priority']=='P2'
    assert load['headline_scope']==dict(count=5,baseline_count=1,vsyncs=[1,2,3,4,5],functions=['work1','work0'])
    assert load['load_deltas']=={'work0':1,'work1':2} and load['examples']==[1]
    assert set(load['refs'])==set(load['load_refs'])==set(facts)
    assert load['primary_refs']==['T1','T0'] and plan[1]['refs']==['T1','B1']
    for patch,error in [({'against':'0'},'against'),({'extra_frames':[1]},'重叠'),
                        ({'extra_frames':[]},'独立机制'),({'business':''},'业务行为'),
                        ({'decision':'merge','into':'0'},'链式')]:
        with pytest.raises(ValueError,match=error):
            _core_plan(plan,{**choices,'1':{**choices['1'],**patch}},candidates,facts)
    plan[2].pop('headline_scope')
    plan[2]['examples']=[5]
    with pytest.raises(ValueError,match='重叠'):
        _core_plan(plan,choices,_core_candidates(plan,facts,{}),facts)
    facts['B1']['source_id']='other'
    with pytest.raises(ValueError,match='load_group'):
        _core_plan(plan,choices,_core_candidates(plan,facts,{}),facts)


def test_wait_load_cannot_replace_wait_in_hypothesis_or_priority():
    from perfsage.vnext.operation_graph import _wait_metrics, _ground_patterns
    series={'S':dict(side='target',function='sync',thread_id=11,jank_vsyncs=[3],load='0.039 ms')}
    facts=dict(series,W=dict(target_vsync=3,saved_wait=dict(site='sync',waiting_tid=11,wait_ns=179588000,
                    blocker='worker',function='collect',function_ns=87609000)))
    bad=dict(change='当前帧等待仅 0.039 ms',refs=['S'],examples=[3])
    good=dict(change='执行工作',refs=['other'],examples=[3])
    fixed,other=_ground_patterns([bad,good],series,_wait_metrics(facts))
    assert '0.039' not in fixed['change'] and fixed['refs']==['S','W'] and other==good
    assert fixed['waits']['W']['等待时长']=='179.588 ms'
    assert fixed['waits']['W']['阻塞方函数负载']=='87.609 ms'
    plan=[dict(basis='distribution',category='Sleep 阻塞',refs=['W'],examples=[3])]
    candidates=_core_candidates(plan,facts,{})
    row=dict(decision='P2',role='support',reason='等待 179.588 ms，但帧内仅 0.039 ms')
    with pytest.raises(ValueError,match='混用'):
        _core_plan(plan,{'0':row},candidates,facts)
    row['reason']='等待 87.609 ms'
    with pytest.raises(ValueError,match='混用'):
        _core_plan(plan,{'0':row},candidates,facts)
    row['reason']='等待 179.59 ms，对端负载 87.61 ms'
    assert _core_plan(plan,{'0':row},candidates,facts)[0]['supporting']


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
def test_load_comparison_controls_for_sample_length_and_has_two_sided_counterexamples(platform):
    from perfsage.vnext.operation_graph import _chart_context, _load_profile
    facts={}
    for r,side,calls,load,interval in [('a','target',20,15,2000),('b','baseline',10,8,1000)]:
        facts[r]=dict(scope='observed_frame_series',platform=platform,side=side,function='draw',
                      selected='30 帧',complete='30 帧',observed='9 帧',calls=calls,load=f'{load} ms',
                      interval_ms=interval,jank_vsyncs=[1],examples=[dict(vsync=1,load='5 ms',calls=2,saved_jank=True)])
    item=dict(basis='distribution',category='负载',refs=['a','b'],primary_refs=['a'],load_refs=['a','b'],
              load_deltas={'draw':7},headline_scope=dict(vsyncs=[1],count=1),examples=[1])
    c=_core_candidates([item],facts,{})
    profile=c['0']['profile']['draw']
    assert profile['target']['per_call_ms']==0.75 and profile['target']['load_ms_per_s']==7.5
    assert profile['baseline']['load_ms_per_s']==8 and profile['baseline']['heavy_jank']['load']=='5 ms'
    assert _chart_context(item,facts,{})['跨帧分布'][0]['累计差受范围影响']
    for patch in [dict(complete='29 帧'),dict(vsync_filter=True),dict(interval_ms=0)]:
        assert 'load_ms_per_s' not in _load_profile(dict(facts['a'],**patch))
    assert 'per_call_ms' not in _load_profile(dict(facts['a'],calls=0,load='0 ms'))
    with pytest.raises(ValueError,match='缺少局部'):
        _core_plan([item],{'0':dict(role='core',decision='P1',business='绘制',extra_frames=[1],
                                     reason='累计量增加')},c,facts)
    other,=_core_plan([item],{'0':dict(role='support',decision='P2',reason='局部高负载')},c,facts)
    assert '帧均差异不能说明单次负载增加' in _load_summary(other,facts)
    assert other['scale_sensitive']==['draw']


def test_frame_evidence_distinguishes_occurrences_repeated_locks_and_control_boundaries():
    from perfsage.vnext.operation_graph import _frame_evidence
    frames=[dict(target=1,baseline=8,status='normal',observation_id='a'),
            dict(target=2,baseline=9,status='normal',reason='兜底'),
            dict(target=3,status='unmatched',reason='采集未覆盖',observation_id='b'),
            dict(target=4,status='unmatched'),dict(target=5,status='jank',baseline=7)]
    operation=dict(runs=[dict(events=[dict(ref='a',offset_ms=0,stage='启动')]),
                         dict(events=[dict(ref='b',offset_ms=30)])])
    facts=dict(L=dict(scope='operation_issue_scan',category='锁阻塞',target_jank=[3,4],
              examples=[dict(vsync=i,linked=True) for i in (3,4,5)]),
              W=dict(target_vsync=2,saved_wait=dict(wait_ns=1000)))
    plan=[dict(load_deltas={'draw':2},measured_frames=[1],headline_scope=dict(vsyncs=[1,3,5])),dict(thread_io_pairs=[dict(target=1)]),
          dict(category='锁阻塞',refs=['L']),dict(refs=['W'])]
    rows=_frame_evidence(plan,facts,frames,operation)
    assert [r['issues'] for r in rows]==[['0','1'],['3'],['2'],['2']]
    assert [r['control'] for r in rows]==['基线正常','基线正常','基线未覆盖','未匹配']
    assert rows[0]['stage']=='启动' and rows[0]['run']!=rows[2]['run']
    assert not _frame_evidence(plan,facts,[frames[0],dict(frames[0],observation_id='other')],operation)


def test_operation_graph_accepts_responses_text_blocks_after_tools():
    from langchain_core.messages import AIMessage
    async def invoke(bound, turns):
        return AIMessage(content=[dict(type='reasoning',summary=[]),
                                  dict(type='text',text='{"items": []}')])
    model=SimpleNamespace(bind=lambda **kw:'writer')
    result=asyncio.run(investigate(model,[],{},dict(facts={}),invoke,None,lambda:None))
    assert result=={'items':[]}


def test_support_is_not_a_priority_and_cannot_hide_measured_wait():
    pair=dict(basis='paired',thread_io_pairs=[dict(target_wait='7 ms',baseline_wait='1 ms')])
    choices={'0':dict(decision='P1',role='support',reason='局部等待'),
             '1':dict(decision='P2',role='core',reason='比局部等待更普遍',business='刷新',
                      against='0',mechanism='跨帧重复布局')}
    support,core=_core_plan([pair,{}],choices,{},{})
    assert support['supporting'] and 'supporting' not in core
    choices['0']['decision']='evidence'
    with pytest.raises(ValueError,match='主线程等待增量'):
        _core_plan([pair,{}],choices,{},{})
    from perfsage.vnext.operation_graph import _supporting_distributions
    series={'T':dict(side='target',function='draw',observed='3 帧',calls=4,jank_vsyncs=[1,3],jank_vsyncs_complete=True),
            'B':dict(side='baseline',function='draw',observed='2 帧',calls=2,jank_vsyncs=[2],jank_vsyncs_complete=True)}
    review={'T':dict(series=series,confirmed_load_frames={'a':1,'b':3},delta_ms=5)}
    assert _supporting_distributions(review,set())[0]['point']=='draw'
    assert not _supporting_distributions(review,{'T'})
    series['B']['jank_vsyncs_complete']=False
    assert not _supporting_distributions(review,set())


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
def test_window_io_is_reviewed_once_with_its_baseline(platform):
    sample=dict(role='main',thread_wait_ns=7_000_000,observation_id='frame',vsync=10)
    facts={'F':dict(kind='root',category='io_blocking',root_cause='I/O 阻塞',saved_io_samples=[sample])}
    for ref,side,key,v,wait in [('T','target','frame',10,'7 ms'),('B','baseline','frame/baseline',8,'0 ms')]:
        facts[ref]=dict(kind='measurement',side=side,platform=platform,vsync=v,family='storage_io',
                        observation_id=key,durations={'io_wait':wait})
    review=_coverage_review(facts,{'T':'B'})['F']
    assert review['support']==['T','B'] and review['required']
    assert review['measurement']['thread_io_pairs'][0]['baseline_wait']=='0 ms'
    facts['B']['durations']['io_wait']='8 ms'
    assert not _coverage_review(facts,{'T':'B'})['F']['required']
    assert not _coverage_review(facts,{})['F']['required']


def test_cross_frame_load_separates_first_calls_repeats_and_sample_share():
    from perfsage.vnext.operation_graph import _chart_context, _chart_copy_issue
    from perfsage.vnext.operation_summary import _check_agent_copy
    facts={side:dict(side=side,scope='observed_frame_series',function='draw',selected='20 帧',complete='20 帧',
                     observed=observed,calls=n,load='10 ms',jank_vsyncs=[1,2],
                     examples=[dict(vsync=i,saved_jank=True,calls=1,load_ns=i*1_000_000) for i in (1,2)])
           for side,observed,n in [('target','8 帧',10),('baseline','5 帧',6)]}
    row=_chart_context(dict(refs=list(facts)),facts,{})
    pattern,=row['跨帧分布']
    assert pattern['发生帧数差']==3 and pattern['各帧首次以外调用次数差']==1
    assert pattern['目标重帧样本']['占本侧该点位累计负载百分比']==30
    assert _chart_copy_issue('帧 154049240 两次调用叠加。',row)
    assert not _chart_copy_issue('覆盖多 3 帧，另有 1 次帧内追加调用。',row)
    output=dict(overview='绘制',overview_refs=list(facts),items=[dict(title='绘制',text='覆盖多 3 帧。',
                  priority='P2',refs=list(facts))])
    attempt={}
    _check_agent_copy(output,facts,{},attempt)
    assert not attempt
    facts['baseline']['complete']='19 帧'
    _check_agent_copy(output,facts,{},attempt)
    assert '3 帧' in attempt['validation_warning']


def test_first_scan_checks_the_strongest_saved_io_gap_only_once():
    samples=[dict(observation_id=k,role='main',thread_wait_ns=ns) for k,ns in [('weak',90),('normal',40),('both',80)]]
    frames=[dict(target=i,observation_id=k,status='jank' if k=='both' else 'normal',baseline=i+10,
                 groups={},reason='兜底' if k=='weak' else '') for i,k in enumerate(('weak','normal','both'),1)]
    data=dict(operation=dict(intent={},runs=[]),facts=dict(F=dict(kind='root',saved_io_samples=samples)),
              frame_count_balance=dict(target_frames=frames))
    calls=[]
    async def record(args):
        calls.append(args)
        return {}
    async def invoke(bound,messages):
        if not calls:
            return SimpleNamespace(tool_calls=[dict(name='scan_operation_issues',args={'functions':['draw']})])
        assert calls==[dict(functions=['draw']),dict(observation_id='weak',family='storage_io',offset=0)]
        raise RuntimeError('first batch checked')
    model=SimpleNamespace(bind_tools=lambda tools:'investigate',bind=lambda **kw:'write')
    tools={name:SimpleNamespace(ainvoke=record) for name in ('scan_operation_issues','inspect_frame_window')}
    with pytest.raises(RuntimeError,match='first batch checked'):
        asyncio.run(investigate(model,[],tools,data,invoke,None,lambda:None))


def test_core_copy_projects_lock_times_in_ms_and_requires_cited_supply_control():
    from perfsage.vnext.operation_graph import _chart_context, _chart_copy_issue

    facts=dict(L=dict(side='target',family='lock',vsync=10,detail=dict(
        thread_name='worker',owner_source='wakeup_edge',wait_ns=9_311_000,peer_scheduler=dict(running_ns=48_000))),
        A=dict(root_cause_id='cpu_supply',vsync=10,side='target',matched_baseline_vsync=11,observation_id='f'),
        B=dict(root_cause_id='cpu_supply',vsync=11,side='baseline',observation_id='f/baseline',recorded_impact='4 ms'))
    row=_chart_context(dict(refs=['L','A']),facts,{})
    lock=row['量测']['L']['锁对照依据']
    assert lock['关系']=='仅关联，持锁未核实'
    assert lock['等待时长']=='9.311 ms' and lock['对端状态时长']['running']=='0.048 ms'
    assert _chart_copy_issue('来自 wakeup_edge 的线程',row)
    assert '配对基线' not in row['量测']['A']
    assert _chart_context(dict(refs=['A','B']),facts,{})['量测']['A']['配对基线']==11


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
def test_core_selection_runs_before_writing_and_keeps_pair_delta(platform):
    facts={r:dict(kind='measurement',family='storage_io',platform=platform,side=side,
                  vsync=v,observation_id=key,window_ns=100,covered_ns=100,durations={'io_wait':duration})
           for r,side,v,key,duration in [('T1','target',10,'obs','8.000 ms'),('T2','baseline',11,'obs/baseline','0.000 ms')]}
    facts['F']=dict(kind='measurement',saved_wait=dict(wait_ns=12000))
    data=dict(facts=facts,operation=dict(intent={},runs=[]),frame_count_balance=dict(target_frames=[
        dict(target=10,baseline=11,status='normal',groups={},reason='同阶段')]))
    phases=[]
    async def invoke(bound,messages):
        stage=messages[0].content.split('】')[0][1:]
        phases.append(stage)
        context=json.loads(messages[1].content)
        if stage=='调查与发现':
            answer=dict(items=[dict(refs=['T1'])])
        elif stage=='遗漏检查':
            answer=dict(items=[])
        elif stage=='操作差异归并':
            answer=dict(contrasts=[dict(category='I/O 阻塞',basis='target_only',finding='主线程等待',examples=[10],refs=['T1']),
                                   dict(category='Sleep 阻塞',basis='target_only',finding='休眠很短',examples=[10],refs=['F'])],
                        observations=[])
        elif stage=='核心劣化筛选':
            assert context['candidates']['0']['basis']=='paired'
            assert context['candidates']['0']['paired_io'][0]['baseline_wait']=='0.000 ms'
            answer={'0':dict(decision='P2',role='core',business='读取资源',extra_frames=[10],
                             against='1',reason='比短休眠有更强的配对差异'),
                    '1':dict(decision='evidence',reason='无额外解释')}
        elif stage=='正式成文':
            assert len(context['plan'])==1 and set(context['facts'])=={'T1','T2'}
            answer=dict(overview='等待增加',overview_refs=['T1'],items=[dict(index=0,priority='P1',
                title='主线程等待（存储）比配对基线多 8 ms，涉及 1 个丢帧',text='存储等待')])
        elif stage=='问题标题修正':
            answer={'p0':dict(title=context['p0']['title'],category='I/O 阻塞',module='',owner={},corrected_text='')}
        elif stage=='样本口径复核':
            answer=dict(texts=['存储等待'])
        elif stage=='图文归纳':
            assert context['frame_evidence']==[dict(target=10,control='基线正常',issues=['0'])]
            answer=dict(overview='等待增加',overview_refs=['T1'],explanations={'0':'未记录文件。'})
        elif stage=='总述局部修正':
            assert context['遗漏']==['读取资源']
            answer=dict(overview='读取资源时主线程等待增加。')
        else:
            raise AssertionError(stage)
        return SimpleNamespace(content=json.dumps(answer),tool_calls=[])
    result=asyncio.run(investigate(SimpleNamespace(bind=lambda **kw:'write'),[],{},data,invoke,lambda a:a,lambda:None))
    assert phases.index('核心劣化筛选')<phases.index('正式成文')
    assert phases.count('总述局部修正')==1 and phases.count('正式成文')==1
    assert result['overview']=='读取资源时主线程等待增加。' and set(result['overview_refs'])=={'T1','T2'}
    assert result['operation_story']['candidate_count']==2
    item,=result['items']
    assert item['priority']=='P2' and item['refs']==['T1','T2']


def test_extra_saved_measurement_is_a_reference_not_an_unknown_review_item():
    decision=dict(items=[dict(anchors=['L'],refs=['F'],basis='target_only')],excluded={'other':'unchanged'})
    assert _apply_review(decision,{},dict(F={},L=dict(kind='root'))) is None
    assert decision['items'][0]['refs']==['L','F']
    assert _apply_review(dict(items=[dict(anchors=['invented'])]),{},dict(F={}))


def test_supply_saved_detail_includes_only_unique_trusted_same_scope_peer():
    from perfsage.vnext.operation_summary_tools import evidence_tools
    target=dict(root_cause_id='cpu_supply',thread_role='frame',root_cause_scope='frame_thread',
                recorded_impact='8 ms',thread_id=10)
    peer=dict(target,thread_id=11,recorded_impact='3 ms')
    saved={'a':dict(side='target',vsync=4,matched_baseline_vsync=7,measurements=[target]),
           'a/baseline':dict(side='baseline',vsync=7,measurements=[dict(peer,thread_role='render'),peer])}
    facts={}
    tools,_=evidence_tools({}, {}, [],facts,lambda:None,saved_frames=saved,discovery=True)
    read=next(t for t in tools if t.__name__=='read_saved_frame_details')
    row,=read(['a'])['results']
    assert row['paired_baseline']['evidence']['recorded_impact']=='3 ms'
    assert row['paired_baseline']['reference']==read(['a/baseline'])['results'][1]['reference']
    saved['a/baseline']['fallback_match']=True
    assert 'paired_baseline' not in read(['a'])['results'][0]
    saved['a/baseline'].update(fallback_match=False,measurements=[peer,peer])
    assert 'paired_baseline' not in read(['a'])['results'][0]


@pytest.mark.parametrize('platform',['aosp','openharmony','guest','host'])
def test_supply_merges_matched_and_single_without_inflating_the_delta(platform):
    def estimate(v,amount,side='target',role='frame'):
        return dict(vsync=v,side=side,platform=platform,root_cause_id='cpu_supply',thread_role=role,
                    root_cause_scope='frame_thread',recorded_impact=f'{amount} ms',observation_id=str(v))
    facts=dict(A=estimate(10,8.471),B=dict(estimate(11,3.402,'baseline'),observation_id='10/baseline'),
               C=estimate(20,23.175),D=estimate(30,4,role='render'))
    controls={10:dict(status='jank',baseline=11),20:dict(status='unmatched'),30:dict(status='unmatched')}
    plan=[dict(category='供给',anchors=[ref],refs=refs) for ref,refs in [('A',['A','B']),('C',['C']),('D',['D'])]]
    _merge_supply(plan,facts,controls)
    group,render=plan
    assert group['examples']==[10] and render['examples']==[30]
    title,lines=_supply_copy(group['supply'])
    assert '2 个目标丢帧' in title and '5.069 ms' in title
    assert len(lines)==2 and '23.175' not in lines[0] and '5.069' not in lines[1]
    assert lines[0].startswith('配对差异') and lines[1].startswith('单侧估算')
    ranked=_priority_evidence(dict(title=title,text=''),group,controls)
    assert ranked['paired_normal']==0 and ranked['paired_jank']==1
    assert len(ranked['estimates']['target_only'])==1
    controls[10].update(status='normal',reason='兜底匹配')
    _merge_supply(plan,facts,controls)
    assert plan[0]['supply']['paired'] and 'B' in plan[0]['refs']


def test_chart_copy_uses_cited_samples_and_mean_load_but_keeps_full_prose():
    from perfsage.vnext.operation_graph import _chart_context
    from perfsage.vnext.operation_summary import _check_agent_copy
    facts=dict(T1=dict(scope='observed_frame_series',side='target',function='layout',calls=4,
                       load='7.000 ms',complete='3 帧',selected='3 帧',jank_vsyncs=[10,11],examples=[
                           dict(vsync=10,calls=3,load='6 ms',saved_jank=True),
                           dict(vsync=12,calls=1,load='1 ms',saved_jank=False)]),T2=dict(load='99 ms'))
    controls={10:dict(status='normal'),11:dict(status='normal',reason='兜底匹配')}
    item=dict(title='布局',text='累计负载 7 ms',refs=['T1'],priority='P2',chart_explanation='平均每次 1.750 ms')
    data=_chart_context(item,facts,controls)
    assert data['对照']=={10:'normal',11:'normal'} and list(data['量测'])==['T1']
    assert data['量测']['T1']['mean_ms']==1.75
    assert data['量测']['T1']['最重丢帧']==dict(帧号=10,帧内调用次数=3,统计口径='多次累计负载')
    answer=dict(overview='布局负载',overview_refs=['T1'],items=[item])
    attempt={}
    assert _check_agent_copy(answer,facts,{},attempt)['items']==[item]
    assert not attempt
    facts['T1']['jank_vsyncs']=[154099911]
    item['chart_explanation']='154099911 帧内多次调用'
    assert _check_agent_copy(answer,facts,{},attempt)['items'][0]['chart_explanation']=='帧 154099911 内多次调用'
    assert not attempt
    item['chart_explanation']='154099912 帧内多次调用'
    _check_agent_copy(answer,facts,{},attempt)
    assert '154099912 帧' in attempt.pop('validation_warning')
    item['chart_explanation']='额外负载 99 ms'
    _check_agent_copy(answer,facts,{},attempt)
    assert '99 ms' in attempt['validation_warning']


def test_chart_context_distinguishes_volume_from_per_call_increase():
    from perfsage.vnext.operation_graph import _chart_context
    series=dict(scope='observed_frame_series',function='measure',jank_vsyncs=[],examples=[])
    facts=dict(T1=dict(series,side='target',calls=40,load='30 ms',selected='60 帧'),
               T2=dict(series,side='baseline',calls=30,load='24 ms',selected='45 帧'))
    target=_chart_context(dict(refs=list(facts)),facts,{})['量测']['T1']
    assert target['调用次数差']==10
    assert target['单次均值是否上升'] is False
    facts['T2'].update(calls=0,load='0 ms')
    facts['T3']=dict(function='measure',nested_changes=[dict(function='inner')])
    rows=_chart_context(dict(refs=['T3','T2','T1']),facts,{})['量测']
    assert '单次均值是否上升' not in rows['T1'] and 'mean_ms' not in rows['T1']
    assert '缺少单次耗时' in rows['T2']['对照']
    assert 'T3' not in rows


def test_priority_tracks_excess_janks_not_measurement_count():
    controls={1:dict(status='normal',baseline=9),2:dict(status='normal',baseline=10,reason='低分兜底'),
              3:dict(status='jank',baseline=11),4:dict(status='unmatched')}
    finding=dict(basis='distribution',examples=[3],headline_scope=dict(count=4,baseline_count=3,vsyncs=list(controls)))
    evidence=_priority_evidence(dict(title='调用',text=''),finding,controls)
    assert evidence['independent_jank_delta']==1
    assert (evidence['paired_normal'],evidence['paired_jank'],evidence['without_control'])==(2,1,1)


def test_paired_and_unmatched_supply_counts_are_bound_to_cited_frames():
    from perfsage.vnext.operation_summary import _check_agent_copy
    common=dict(root_cause_id='cpu_supply',side='target',recorded_impact='8 ms')
    facts=dict(A=dict(common,vsync=10,observation_id='x',matched_baseline_vsync=11),
               B=dict(common,vsync=11,side='baseline',observation_id='x/baseline',recorded_impact='3 ms'),
               C=dict(common,vsync=20,observation_id='y'))
    item=dict(priority='P3',title='其中 1 帧比配对基线多 5 ms，另 1 帧仅有目标侧估算',text='供给',refs=list(facts))
    answer=dict(overview='供给变化',overview_refs=['A'],items=[item])
    attempt={}
    _check_agent_copy(answer,facts,{},attempt)
    assert not attempt
    item['title']='其中 7 帧比配对基线多 5 ms'
    _check_agent_copy(answer,facts,{},attempt)
    assert '7 帧' in attempt['validation_warning']


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
def test_lock_label_and_empty_lock_window_are_not_a_lock_event(platform):
    facts=dict(D=dict(platform=platform,root_cause_id='lock_contention',scheduler_state='sleep',side='target',vsync=7,
                      saved_sleep_dependency=dict(blocker_tid=9,observed_wait_ns=12000,mechanism='lock_contention')),
               W=dict(side='target',vsync=7,family='lock',family_total_count=0))
    item=dict(category='锁阻塞',basis='target_only',refs=['D','W'],anchors=['D'],examples=[7])
    plan=[item.copy()]
    _separate_waits(plan,facts)
    assert plan[0]['category']=='Sleep 阻塞' and plan[0]['refs']==item['refs']
    assert facts['D']['root_cause_id']=='lock_contention'
    facts['W'].update(detail=dict(lock_group=['monitor','foo'],owner_source='wakeup_edge'))
    plan=[item.copy()]
    _separate_waits(plan,facts)
    assert plan==[item]


def test_same_lock_frames_are_counted_once_inside_the_verified_run():
    from perfsage.vnext.operation_graph import _lock_repeats
    plan=[dict(category='锁阻塞'),dict(category='Sleep 阻塞'),dict(category='锁阻塞')]
    a=dict(target=20,run=1,stage='列表',offset_ms=120.2,issues=['0','1','2'],control='基线未覆盖')
    b=dict(a,target=25,offset_ms=189.875)
    row,=_lock_repeats(plan,[a,b])
    assert row['issues']==[0,2] and row['targets']==[20,25] and row['span_ms']==69.675 and row['uncovered']
    for change in [dict(run=2),dict(stage='退出'),dict(issues=['0','1'])]:
        assert not _lock_repeats(plan,[a,dict(b,**change)])
    assert not _lock_repeats(plan,[a,dict(b,control='基线正常')])[0]['uncovered']


def test_saved_group_must_not_hide_the_only_wait_when_its_locks_belong_to_other_frames():
    facts={'W':dict(side='target',vsync=3,recorded_impact='1.250 ms',
                    saved_sleep_dependency=dict(blocker_name='worker',blocker_tid=8,observed_wait_ns=5000000)),
           'S':dict(saved_lock_samples=[dict(vsync=1,sites=['monitor']),dict(vsync=3,sites=[])]),
           'Q':dict(side='target',vsync=3,family='lock',family_total_count=0)}
    plan=[dict(category='锁阻塞',basis='target_only',anchors=['W'],refs=['W','S','Q'],examples=[3],finding='实际等待')]
    _separate_waits(plan,facts)
    item,=plan
    assert item['refs']==['W','Q'] and item['category']=='Sleep 阻塞'
    row=_core_candidates(plan,facts,{})['0']
    assert row['text']=='实际等待'
    wait,=row['sleep_dependencies']
    assert (wait['关联线程'],wait['实测等待'],wait['关联贡献'])==('worker','5.000 ms','1.250 ms')


def test_io_state_delta_requires_complete_matching_windows():
    from perfsage.vnext.operation_summary import _check_agent_copy
    facts={side:dict(kind='measurement',side=side,observation_id=obs,complete=True,
                    io_wait_ns=ns,durations={'io_wait':f'{ns/1e6:.3f} ms'})
           for side,obs,ns in [('target','a',983000),('baseline','a/baseline',286000)]}
    answer=dict(overview='等待增加 0.697 ms',overview_refs=list(facts),items=[])
    attempt={}
    _check_agent_copy(answer,facts,{},attempt)
    assert not attempt
    for change in [dict(complete=False),dict(complete=True,observation_id='b/baseline')]:
        facts['baseline'].update(change)
        _check_agent_copy(answer,facts,{},attempt)
        assert '0.697 ms' in attempt.pop('validation_warning')


@pytest.mark.parametrize('same_thread',[False,True])
def test_state_scan_io_requires_the_verified_thread_pair(same_thread):
    facts={}
    for v in (1,2):
        for side,tid,vsync,suffix in [('target',7,v,''),('baseline',9,v+10,'/baseline')]:
            facts[str(vsync)]=dict(kind='measurement',side=side,vsync=vsync,thread_id=tid,source_id=side,
                observation_id=str(v)+suffix,complete=True,family='storage_io' if v==1 else None,
                durations={'io_wait':'2 ms' if side=='target' else '1 ms'})
    if not same_thread:
        facts['12']['thread_id']=12
    data=dict(facts=facts,operation=dict(intent={},runs=[]),frame_count_balance=dict(target_frames=[
        dict(target=v,baseline=v+10,status='normal',groups={},reason='同阶段') for v in (1,2)]))
    async def invoke(bound,messages):
        stage=messages[0].content.split('】')[0][1:]
        if stage=='调查与发现':
            answer=dict(items=[dict(refs=['1'])])
        elif stage=='遗漏检查':
            answer=dict(items=[])
        elif stage=='操作差异归并':
            answer=dict(contrasts=[dict(category='I/O 阻塞',basis='distribution',finding='等待',examples=[1,2],refs=['1','2'])],observations=[])
        elif stage=='核心劣化筛选':
            candidate=json.loads(messages[1].content)['candidates']['0']
            assert (candidate['basis']=='paired')==same_thread
            assert len(candidate['paired_io'] or [])==(2 if same_thread else 0)
            raise RuntimeError('selection verified')
        else:
            raise AssertionError(stage)
        return SimpleNamespace(content=json.dumps(answer),tool_calls=[])
    with pytest.raises(RuntimeError,match='selection verified'):
        asyncio.run(investigate(SimpleNamespace(bind=lambda **kw:'write'),[],{},data,invoke,lambda a:a,lambda:None))


def test_lock_site_does_not_absorb_another_frames_sleep_dependency():
    samples=[dict(vsync=1,sites=['monitor']),dict(vsync=2,sites=[])]
    facts={'A':dict(saved_lock_samples=samples),
           'B':dict(side='target',vsync=2,saved_sleep_dependency=dict(blocker_tid=8,observed_wait_ns=5000))}
    plan=[dict(category='锁阻塞',basis='target_only',anchors=['A','B'],refs=['A','B'],examples=[1,2])]
    _separate_waits(plan,facts)
    assert [(x['category'],x['examples'],x['refs']) for x in plan]==[('锁阻塞',[1],['A']),('Sleep 阻塞',[2],['B'])]


def test_series_frame_means_use_each_full_sample_not_janks_or_hit_counts():
    target=dict(scope='observed_frame_series',function='draw',side='target',calls=21,observed='15 帧',
                load='35 ms',complete='20 帧',jank_vsyncs=[1,2])
    facts={'A':target,'B':dict(target,side='baseline',calls=10,observed='9 帧',complete='10 帧',load='20 ms',jank_vsyncs=[3])}
    text=_load_summary(dict(load_deltas={'draw':15},load_refs=list(facts)),facts)
    assert '目标实测 20 帧，帧均负载 1.750 ms，帧均调用 1.050 次，涉及 2 个丢帧' in text
    assert '基线实测 10 帧，帧均负载 2.000 ms，帧均调用 1.000 次' in text
    assert '累计' not in text


@pytest.mark.parametrize('platform',['aosp','openharmony','guest'])
def test_load_copy_and_counts_use_the_samples_that_produced_the_delta(platform):
    target=dict(kind='measurement',scope='observed_frame_series',function='draw',platform=platform,
                selected='3 帧',complete='3 帧',jank_vsyncs=[10],jank_vsyncs_complete=True,side='target',
                observed='3 帧',calls=3,load='79.645 ms',execution='E5')
    facts=dict(A=target,B=dict(target,side='baseline',execution='E3',load='53.279 ms'),
               C=dict(target,side='baseline',execution='E5',load=None,jank_vsyncs=[20,21]))
    item=dict(anchors=['A'],basis='distribution',refs=['C'])
    assert _apply_review(dict(items=[item]),_coverage_review(facts,{}),facts) is None
    assert _series_scope(item,facts)['baseline_count']==1
    text=_load_summary(item,facts)
    assert '目标 E5、基线 E3' in text and '26.548 ms' in text and '17.760 ms' in text and 'None' not in text


@pytest.mark.parametrize('platform',['aosp','openharmony','guest','host'])
def test_independent_measurements_need_a_decision_and_separate_mechanisms(platform):
    target=dict(kind='measurement',scope='observed_frame_series',function='draw',platform=platform,
                selected='3 帧',complete='3 帧',jank_vsyncs=[10],side='target',load='7.000 ms')
    supply=dict(kind='root',root_cause_id='cpu_supply',scheduler_state='running',recorded_impact='3 ms',
                side='target',vsync=10,observation_id='a',matched_baseline_vsync=20,thread_role='frame')
    facts={'A':target,'B':dict(target,side='baseline',load='5.000 ms'),
           'C':supply,'D':dict(supply,side='baseline',observation_id='a/baseline',vsync=20,recorded_impact='1 ms'),
           'E':dict(kind='root',category='sleep_dependency',target_vsync=10,saved_wait=dict(blocker_tid=17,wait_ns=45000)),
           'F':dict(kind='root',side='target',vsync=10,root_cause_id='function_load',saved_sleep_dependency=dict(blocker_tid=17,observed_wait_ns=45000)),
           'G':dict(kind='root',category='lock_contention',saved_lock_samples=[dict(vsync=10)])}
    audit=_coverage_review(facts,{})
    assert set(audit)=={'A','C','E','G'}
    assert audit['A']['delta_ms']==2 and audit['C']['support']==['D']
    assert audit['E']['support']==['F']
    assert _apply_review(dict(items=[dict(anchors=['E','G'])]),audit)
    assert _apply_review(dict(items=[dict(anchors=['A','C'])]),audit)
    decision=dict(items=[dict(anchors=['A'],basis='distribution'),dict(anchors=['C']),dict(anchors=['G'])])
    assert 'E' in _apply_review(decision,audit)
    decision['items'].append(dict(anchors=['E']))
    assert _apply_review(decision,audit) is None
    assert decision['items'][0]['refs']==['A','B']
    assert decision['items'][-1]['category']=='Sleep 阻塞'
    decision['items'][-1].update(anchors=[],refs=['E'])
    assert _apply_review(decision,audit) is None and decision['items'][-1]['anchors']==['E']
    facts['A'].update(source_id='app',thread_id=13,calls=12)
    facts['B']['calls']=5
    facts['H']=dict(kind='root',root_cause_id='function_load',side='target',thread_id=13,vsync=10,
                    measurement_scope=dict(source_id='app'),scheduler_state='running',function='draw',recorded_impact='3 ms')
    facts['E']['saved_wait']['function_ns']=30000
    audit=_coverage_review(facts,{})
    assert audit['A']['required'] and audit['E']['required']
    assert _apply_review(dict(items=[],excluded={r:'调用次数不同' for r in audit}),audit)
    facts['H']['thread_id']=14
    assert not _coverage_review(facts,{})['A']['required']
    facts['B']['complete']='2 帧'
    assert 'A' not in _coverage_review(facts,{})


def test_saved_render_evidence_keeps_only_increased_measurements():
    sample=dict(kind='root',category='shader_cache_cpu',root_group_ref='shader',
                saved_render_samples=[dict(target_ms=4.25,baseline_ms=1.91)])
    audit=_coverage_review({'A':sample,'B':dict(side='target',findings=[dict(root_group_ref='shader',saved_observation='cache')]),
        'C':dict(sample,category='bufferqueue_wait',saved_render_samples=[dict(target_ms=2,baseline_ms=5)])},{})
    assert list(audit)==['A'] and audit['A']['support']==['B'] and audit['A']['required']


def test_source_entry_does_not_assign_callback_load():
    for platform,point,module in [('guest','RV OnBindView','recycler'),('host','FrameNode::Measure','arkui')]:
        facts=[dict(function=point,target_load='24.014 ms',nested_changes=[dict(function='decodeResource',extra_load='0.399 ms')])]
        candidates=source_candidates(platform,facts)
        options=owner_evidence(platform,{'T1':facts[0]})
        decision=dict(level='明确领域',domains=[dict(key=module,ref='T1')],reason='框架自身')
        result=attribution(dict(module=module,owner=decision),candidates,options)
        assert result['owner_level']=='候选领域' and '框架自身' not in result['owner_basis']
        decision.update(level='候选领域',reason='回调未拆分')
        decision['domains'].append(dict(key='app',ref='T1'))
        result=attribution(dict(module=module,owner=decision),candidates,options)
        assert result['owner_domain']==candidates[module]['owner_domain']+' / 三方应用'
    wait=dict(function='ProcessMarkStack',blocker_tid=12,function_ns=1000000)
    facts=[dict(saved_wait=wait)]
    gc=source_candidates('android',facts)
    label=dict(module='art_gc',owner=dict(level='明确领域',domains=[dict(key='art_gc',ref='F1')],reason='阻塞方执行标记'))
    assert attribution(label,gc,owner_evidence('android',{'F1':facts[0]}))['owner_level']=='明确领域'
    assert attribution(label,gc,owner_evidence('android',{'F1':dict(side='baseline',saved_wait=wait)}))['owner_domain']=='待确认'
    assert attribution(label,gc,owner_evidence('android',{'F2':facts[0]}))['owner_domain']=='待确认'


def test_measured_application_and_system_work_are_separate():
    facts={'A':dict(function='org.example.Adapter.bind',app_package='org.example',exclusive_running_ns=7000,thread_id=12),
           'B':dict(function='initShaderDiskCache',root_cause_id='shader_cache_cpu',thread_role='render',
                    scheduler_state='running',recorded_impact='4 ms',evidence='独占 Running'),
           'C':dict(root_cause_id='cpu_supply',recorded_impact='1 ms'),
           'D':dict(side='target',durations={'io_wait':'10 ms'})}
    options=owner_evidence('android',facts)
    assert options=={'A':{'app':'明确领域'},'B':{'shader':'明确领域'},'C':{'supply':'候选领域'}}
    nested=dict(facts['B'],saved_observation='initShaderDiskCache 独占 Running')
    assert owner_evidence('android',{'F':dict(side='target',findings=[nested])})=={'F':{'shader':'明确领域'}}
    label=dict(owner=dict(level='明确领域',domains=[dict(key='app',ref='A')],reason='应用函数负载'))
    assert attribution(label,{},options)['owner_domain']=='三方应用'


def test_source_domain_requires_target_platform_and_site():
    android = [dict(function='RV CreateView'),dict(function='measure')]
    harmony = [dict(function='FrameNode::Measure')]
    assert set(source_candidates('aosp',android))=={'view','recycler'}
    assert set(source_candidates('openharmony',harmony))=={'arkui'}
    assert source_candidates('harmony',android)=={}
    assert source_candidates('guest',android)['view']['owner_domain'].startswith('卓易通客体')
    assert source_candidates('host',harmony)['arkui']['owner_domain'].startswith('卓易通宿主')
    assert source_candidates('guest',[dict(platform='host',function='measure')])=={}
    assert source_candidates('aosp',[dict(side='baseline',function='measure'),dict(function='io_wait')])=={}


@pytest.mark.parametrize('grouped',[False,True])
def test_missing_scan_checks_normal_peer_before_writing(grouped):
    facts={'F1':dict(kind='root',vsync=10)}
    data=dict(facts=facts,frame_count_balance=dict(target_frames=[
        dict(target=10,baseline=11,status='normal',groups={})]))
    scans=[]
    async def scan(args):
        scans.append(args['side'])
        if args['side']=='target':
            for ref,key,side,value in [('T1','x','target',3),('T2','x/baseline','baseline',0)]:
                facts[ref]=dict(kind='measurement',observation_id=key,side=side,complete=True,
                                vsync=10 if side=='target' else 11,durations=dict(io_wait=f'{value} ms'))
        return dict(results=[])
    async def invoke(bound,messages):
        stage=messages[0].content.split('】')[0]
        context=json.loads(messages[-1].content)
        if '调查与发现' in stage:
            answer=dict(items=[dict(refs=['F1'],basis='target_only',examples=[10])])
        elif '遗漏检查' in stage:
            answer=dict(items=[])
        elif '操作差异归并' in stage:
            assert context['windows'][0]['T2']['durations']['io_wait']=='0 ms'
            answer=dict(contrasts=[dict(refs=['T1'],examples=[10],basis='paired')],observations=[])
            if grouped:
                answer=dict(contrasts=[],observations=[dict(refs=['T1','T2'],examples=[10],finding='等待')]*2)
        elif '观察按问题归并' in stage:
            answer=dict(groups=[dict(members=[0,1],topic='等待',comparison='配对多 3 ms')])
        else:
            assert '正式成文' in stage and set(context['facts'])=={'T1','T2'}
            assert context['plan'][0]['basis']=='paired'
            answer=dict(overview='等待增加',overview_refs=['T1','T2'],items=[dict(index=0,
                title='等待（I/O）比配对基线多 3 ms，涉及1个丢帧',text='等待增加',priority='P2')])
        return SimpleNamespace(content=json.dumps(answer),tool_calls=[])
    model=SimpleNamespace(bind=lambda **kw:'write',bind_tools=lambda tools:'read')
    result=asyncio.run(investigate(model,[],{'scan_frame_states':SimpleNamespace(ainvoke=scan)},
                                   data,invoke,lambda a:a,lambda:None))
    assert scans==['target','baseline']
    assert result['items'][0]['refs']==['T1','T2']


def test_series_scope_uses_both_sides_without_treating_missing_as_zero():
    def series(side,name,hits):
        return dict(side=side,function=name,jank_vsyncs=hits,platform='aosp',scope='observed_frame_series',
                    selected='10 帧',complete='10 帧',jank_vsyncs_complete=True)
    facts=dict(A=series('target','create',[10,12]),B=series('target','bind',[12,14]),
               C=series('baseline','create',[]),D=series('baseline','bind',[]))
    item=dict(basis='distribution',refs=list(facts),primary_refs=['A','B'])
    scope=_series_scope(item,facts)
    assert (scope['count'],scope['baseline_count'])==(3,0)
    facts['C']['jank_vsyncs']=[9,10]
    facts['D']['jank_vsyncs']=[9]
    assert _series_scope(item,facts)['baseline_count']==2
    facts['D']['complete']='9 帧'
    assert _series_scope(item,facts)['baseline_count'] is None
    del facts['D']
    assert _series_scope(item,facts)['baseline_count'] is None


def test_heading_distinguishes_pair_aggregate_and_target_only():
    assert _heading_issue('测量比基线增加，涉及 3 个丢帧','paired',None)
    assert _heading_issue('测量比基线 +5.2 ms，涉及 3 个丢帧','paired',None)
    assert not _heading_issue('测量比基线帧均增加 5.2 ms，涉及 3 个丢帧','paired',{'count':3})
    assert not _heading_issue('提交等待比配对基线多 3.1 ms，涉及 1 个丢帧','paired',None)
    assert not _heading_issue('测量比配对基线多 16–37 ms，涉及5个共同丢帧','paired',None)
    assert not _heading_issue('测量负载比基线累计多 27.17 ms，涉及 6 个丢帧','distribution',{'count':6})
    assert not _heading_issue('仅目标侧，等待 10.86 ms，涉及 1 个丢帧','target_only',None)
    assert _heading_issue('比基线增加，涉及 6 个丢帧','distribution',None)
    assert _heading_issue('比基线多 3 ms，涉及 2 个丢帧','target_only',None)
    assert _heading_issue('比基线多 3 ms，涉及 2 个丢帧','distribution',None)
    assert _heading_issue('比基线累计多 3 ms，涉及 2 个丢帧','distribution',{'count':3})


def test_overview_uses_all_matches_and_excludes_unmatched_frames():
    frames = [dict(target=12, status='normal', reason='低分兜底'),
              dict(target=13, status='normal', reason='共同点位'),
              dict(target=14, status='unmatched', reason='未覆盖')]
    assert not conflicting_overview('主要可信对照为13和12', frames)
    assert conflicting_overview('14确认劣化', frames)
    assert not conflicting_overview('可信对照为13。12仅作参考。', frames)


@pytest.mark.parametrize('platform', ['android', 'openharmony', 'zhuoyitong'])
def test_coverage_review_returns_only_unresolved_work_to_same_session(platform):
    data = dict(facts={
        'F1': dict(kind='root', root_cause='work', platform=platform),
        'F2': dict(kind='preanalysis_root', name='late check', target={'affected':'1 帧'}),
        'F3': dict(kind='preanalysis_root', name='baseline', target={'affected':'0 帧'}),
    }, frame_count_balance={'target_frames':[dict(status='normal', groups={'old':'label'})]})
    calls = []
    draft = dict(overview='work', items=[dict(index=0,refs=['F1'], title='列表更新涉及1帧', text='work', priority='P2')])

    async def scan(args):
        calls.append(args)
        return {'reference':'T1', 'observed':'2 帧'}

    turns = []
    async def invoke(model, messages):
        turns.append(messages[-1].content)
        if len(turns) < 3:
            assert 'late check' not in str(messages) and 'label' not in str(messages)
            assert 'candidates' not in turns[-1]
            assert 'work' in str(messages)
        if len(turns) == 1:
            return SimpleNamespace(tool_calls=[dict(name='scan', args={'point':'work'})])
        if len(turns) == 2:
            assert 'T1' in turns[-1]
            return SimpleNamespace(content=json.dumps({'items':[dict(refs=['F1'],finding='work')]}),tool_calls=[])
        if len(turns) == 3:
            assert list(json.loads(turns[-1])['unreviewed'])==['F2']
            assert 'late check' in str(messages)
            assert 'F3' not in turns[-1]
            # Unrelated preanalysis rows may be ignored without manufacturing citations.
            assert '不要求逐项解释' in messages[0].content
            return SimpleNamespace(content='{"items":[]}',tool_calls=[])
        assert 'late check' not in turns[-1]
        draft['overview_refs']=['F1']
        return SimpleNamespace(content=json.dumps(draft), tool_calls=[], response_metadata={})

    model = SimpleNamespace(bind_tools=lambda tools: 'investigate', bind=lambda **kw: 'write')
    result = asyncio.run(investigate(model, ['skill', json.dumps(data)], {'scan':SimpleNamespace(ainvoke=scan)}, data,
                                    invoke, lambda answer: answer['items'], lambda: None))
    assert result == draft['items']
    assert len(turns) == 4 and calls == [{'point':'work'}]


def test_skill_sections_are_optional_and_can_be_read_out_of_order():
    skill = '\n'.join('## 第'+n+'步 · 规则\n内容'+n for n in '一二三四五六')
    turns = []
    async def invoke(bound, messages):
        turns.append(messages)
        prompt = messages[0].content
        data = json.loads(messages[-1].content)
        if len(turns)==1:
            assert skill in prompt
            return SimpleNamespace(content='{"read_skill":[5,2],"read_refs":["F1"]}',tool_calls=[])
        if len(turns)==2:
            assert '内容五' in data['guidance'][0] and '内容二' in data['guidance'][1]
            assert data['remaining']==5 and 'F1' in data['focus']
            return SimpleNamespace(content='{"items":[{"refs":["F1"],"finding":"foo"}]}',tool_calls=[])
        assert '内容六' in prompt and '内容五' not in prompt
        return SimpleNamespace(content='{"overview":"foo","overview_refs":["F1"],"items":[{"index":"0","title":"foo","text":"foo","priority":"P1"}]}',tool_calls=[])
    result=asyncio.run(investigate(SimpleNamespace(bind=lambda **kw:'write'),[SimpleNamespace(content=skill)],
                                   {},dict(facts={'F1':dict(kind='root')}),invoke,lambda a:a,lambda:None))
    assert len(turns)==3 and result['items'][0]['refs']==['F1']


def test_tool_budget_is_shared_across_graph_cycles():
    calls = []

    async def scan(args):
        calls.append(args)
        return {}

    async def invoke(model, messages):
        if model == 'write':
            assert '本轮不再调用工具' in messages[0].content
            assert 'scan_operation_issues' not in messages[0].content
            assert 'read_refs' in messages[0].content
            return SimpleNamespace(content='{"items":[]}', tool_calls=[], response_metadata={})
        return SimpleNamespace(tool_calls=[dict(name='scan', args={'id':len(calls)+i}) for i in range(2)])

    model = SimpleNamespace(bind_tools=lambda tools: 'investigate', bind=lambda **kw: 'write')
    result = asyncio.run(investigate(model, [], {'scan':SimpleNamespace(ainvoke=scan)},
                                    {'facts':{}}, invoke, None, lambda: None))
    assert result == {'items':[]} and len(calls) == 5


def test_bad_window_family_can_be_corrected_without_losing_evidence():
    from perfsage.vnext.operation_summary_tools import evidence_tools

    row = dict(app_name='app',operation_evidence=dict(comparison_ledger=dict(
        frames=[dict(identity='frame',source_id='s',start_ns=1,end_ns=10,
                     side='target',thread_id=12,frame_id=17,jank=1)])))
    tools,_ = evidence_tools(row,{},[],{},lambda:None,SimpleNamespace(),discovery=True)
    inspect = next(f for f in tools if f.__name__=='inspect_frame_window')
    error = inspect('frame','io')
    assert error['status']=='invalid_arguments' and 'storage_io' in error['supported_families']
    assert inspect('frame','storage_io',-1)['minimum_offset']==0
    assert inspect('outside','storage_io')['status']=='not_admitted'


@pytest.mark.parametrize('sdk_error',[False,True])
def test_truncation_reuses_existing_repair_limit(sdk_error):
    from langchain_openai import ChatOpenAI
    from langchain_core.messages import AIMessage
    model = ChatOpenAI(model='deepseek-fixture', api_key='fixture', max_tokens=8192,
                       extra_body={'max_tokens':8192})
    limits = []

    async def invoke(bound, messages):
        limits.append(bound.kwargs.get('extra_body', model.extra_body)['max_tokens'])
        if len(limits) == 1:
            if sdk_error:
                from openai import LengthFinishReasonError
                raise LengthFinishReasonError(completion=SimpleNamespace(usage=None))
            return AIMessage(content='', response_metadata={'finish_reason':'length'})
        assert '调查与发现重试' in messages[0].content
        assert bound.kwargs['max_tokens'] == 16384
        return AIMessage(content='{"items":[]}')

    asyncio.run(investigate(model, [], {}, {'facts':{}}, invoke, None, lambda: None, 16384))
    assert limits == [8192,16384]


@pytest.mark.parametrize('status,reason', [('unmatched','未覆盖'),('normal','低分兜底')])
def test_final_copy_rechecks_control_even_if_all_facts_were_cited(status, reason):
    data = dict(facts={'F1':dict(kind='root', root_cause='wait',
                                saved_wait=dict(site='wait', wait_ns=1823000))},
                frame_count_balance=dict(target_frames=[
                    dict(target=12, baseline=None if status=='unmatched' else 8,
                         status=status, groups={}, reason=reason)]))
    turns = []
    async def invoke(bound, messages):
        text = messages[-1].content
        turns.append(text)
        if len(turns) == 2:
            assert '仅做末次遗漏检查' in messages[0].content
            return SimpleNamespace(content='{"items":[]}',tool_calls=[])
        if len(turns) == 3:
            assert '缺可信配对' in text and 'facts' not in text
            return SimpleNamespace(content='{"item":{"basis":"target_only","finding":"单侧"}}',tool_calls=[])
        item = dict(refs=['F1'], examples=[12], basis='paired' if len(turns)<3 else 'target_only')
        return SimpleNamespace(content=json.dumps(dict(items=[item])), tool_calls=[], response_metadata={})

    model = SimpleNamespace(bind=lambda **kw: 'write')
    result = asyncio.run(investigate(model, [], {}, data, invoke, None, lambda: None))
    if status=='unmatched':
        assert len(turns)==3 and result['items'][0]['basis']=='target_only'
    else:
        assert len(turns)==2 and result['items'][0]['basis']=='paired'


def test_editor_receives_only_selected_facts_and_distributions():
    facts = {'F1':dict(kind='root', root_cause='wait',saved_wait=dict(site='wait',wait_ns=1823000)),
             'F2':dict(kind='preanalysis_root', name='minor', target={'affected':'1 帧'}),
             'T1':dict(kind='measurement',scope='observed_frame_series',side='target',function='f',calls=1,jank_vsyncs=[12])}
    data = dict(facts=facts,frame_count_balance=dict(target_frames=[
        dict(target=12, baseline=None, status='unmatched', reason='未覆盖', groups={})]))
    turns = []
    async def invoke(bound, messages):
        turns.append(messages)
        text = 'draft'
        if len(turns)==2:
            return SimpleNamespace(content='{"items":[]}',tool_calls=[])
        if len(turns)==3:
            context = json.loads(messages[-1].content)
            assert set(context['facts']) == {'F1','T1'}
            assert context['specific_waits']['F1']=='1.823 ms'
            assert context['plan'][0]['examples']==[12]
            assert 'draft' not in context
            text='edited'
        answer = dict(overview=text, overview_refs=['F1'],items=[
            dict(index=0,refs=['F1','T1'], examples=['12'], basis='target_only', priority='P2', title='仅目标侧等待（wait）涉及1个丢帧', text='body')])
        return SimpleNamespace(content=json.dumps(answer), tool_calls=[], response_metadata={})
    model = SimpleNamespace(bind=lambda **kw: 'write')
    result=asyncio.run(investigate(model, [], {}, data, invoke, lambda answer: answer, lambda: None))
    assert result['overview']=='edited' and len(turns)==3


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
def test_patterns_guide_selection_before_grouping(platform):
    facts={'F1':dict(kind='root',vsync=10),'F2':dict(kind='root',vsync=12)}
    async def scan(args):
        for ref,side,hits in [('T1','target',[10,12]),('T2','baseline',[])]:
            facts[ref]=dict(kind='measurement',scope='observed_frame_series',function='draw',
                            side=side,platform=platform,jank_vsyncs=hits,jank_vsyncs_complete=True,
                            selected='3 帧',complete='3 帧')
        facts['T3']=dict(facts['T1'],function='scroll',jank_vsyncs=[12,14])
        return dict(status='ok')
    async def inspect(args):
        assert args=={'frame':12}
        return dict(status='ok')
    stages=[]
    async def invoke(bound,messages):
        stage=messages[0].content.split('】')[0][1:]
        stages.append(stage)
        data=json.loads(messages[1].content)
        if len(stages)==1:
            return SimpleNamespace(tool_calls=[dict(name='scan',args={})])
        if stage=='业务变化与跨帧规律':
            assert set(data['series'])=={'T1','T2','T3'}
            answer=dict(patterns=[dict(change='draw',examples=[12])])
        elif stage=='调查与发现':
            if len(stages)==3:
                return SimpleNamespace(tool_calls=[dict(name='inspect',args={'frame':data['patterns'][0]['examples'][0]})])
            answer=dict(items=[dict(refs=['F1']),dict(refs=['F2'])])
        elif stage=='操作差异归并':
            assert len(data['candidates'])==2 and data['patterns'][0]['change']=='draw'
            answer=dict(contrasts=[dict(difference='draw only on target',finding='draw',refs=['T1','T2','F2','T3'],primary_refs=['T1'],
                                        examples=[12],basis='distribution')],observations=[])
        else:
            assert stage=='正式成文' and len(data['plan'])==1
            assert set(data['facts'])=={'T1','T2','T3','F2'}
            assert data['plan'][0]['headline_scope']==dict(functions=['draw'],count=2,baseline_count=0,vsyncs=[10,12])
            answer=dict(overview='绘制变化',overview_refs=['T1','T2'],items=[
                dict(index=0,title='绘制涉及2个丢帧',text='代表帧12',priority='P1')])
        return SimpleNamespace(content=json.dumps(answer),tool_calls=[])
    model=SimpleNamespace(bind_tools=lambda tools:'tools',bind=lambda **kw:'write')
    tools=dict(scan=SimpleNamespace(ainvoke=scan),inspect=SimpleNamespace(ainvoke=inspect))
    result=asyncio.run(investigate(model,[],tools,dict(facts=facts),invoke,lambda a:a,lambda:None))
    assert len(result['items'])==1 and stages.count('业务变化与跨帧规律')==1
    assert result['items'][0]['title'].endswith('基线 0 个丢帧')


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
def test_series_totals_do_not_establish_paired_frame_load(platform):
    facts={side:dict(scope='observed_frame_series',platform=platform,side=side,load=load)
           for side,load in [('target','229.787 ms'),('baseline','177.286 ms')]}
    controls={969:dict(status='jank',baseline=1132)}
    item=dict(refs=list(facts),examples=[969],basis='paired')
    assert _check_finding(item,facts,controls)[0]=='basis'
    assert _check_finding(dict(item,basis='distribution'),facts,controls) is None
    facts['pair']=dict(scope='paired_frame',platform=platform)
    item['refs'].append('pair')
    assert _check_finding(item,facts,controls) is None


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
def test_independent_observations_are_grouped_by_mechanism_not_by_frame(platform):
    data=dict(facts={
        'F1':dict(kind='root',platform=platform,target_vsync=10,saved_wait=dict(wait_ns=9000000)),
        'F2':dict(kind='root',platform=platform,target_vsync=10,saved_io_samples=[dict(thread_wait_ns=3000000)]),
        'F3':dict(kind='root',platform=platform,vsync=12,recorded_impact='8 ms',root_cause='wait'),
    },frame_count_balance=dict(target_frames=[
        dict(target=v,baseline=v+20,status='normal',groups={},reason='同阶段') for v in (10,12)]))
    async def invoke(bound,messages):
        stage=messages[0].content.split('】')[0][1:]
        context=json.loads(messages[1].content)
        if stage=='调查与发现':
            answer=dict(items=[dict(refs=['F1']),dict(refs=['F3'])])
        elif stage=='遗漏检查':
            answer=dict(items=[])
        elif stage=='操作差异归并':
            assert set(context['measured'])=={'F1','F2','F3'}
            assert context['measured']['F2']['saved_io_samples'][0]['thread_wait_ns']==3000000
            answer=dict(contrasts=[],observations=[
                dict(finding='wait',refs=['F1','10'],examples=[10,30]),
                dict(finding='io',refs=['F2','10'],examples=[10]),
                dict(finding='wait',refs=['F3','12'],examples=[12])])
        elif stage=='观察按问题归并':
            assert len(context['observations'])==3
            answer=dict(groups=[dict(members=[0,2],topic='wait',comparison=''),
                                dict(members=[1],topic='io',comparison='')])
        elif stage=='问题标题修正':
            assert [row['finding'] for row in context]==['wait','io']
            answer=dict(titles=['仅目标侧等待（wait）涉及2个丢帧','仅目标侧读写（未记录点位）涉及1个丢帧'])
        elif stage=='遗漏发现补写':
            assert 'index 依次为 [1]' in messages[0].content
            assert [i['index'] for i in context['missing']]==[1]
            answer=dict(items=[dict(index=1,title='I/O涉及1个丢帧',text='io',priority='P2')])
        elif stage=='总述局部修正':
            answer=dict(overview='等待和读写',overview_refs=['F1','F2'])
        else:
            assert stage=='正式成文'
            assert '覆盖原 index [0, 1]' in messages[0].content
            assert [i['basis'] for i in context['plan']]==['target_only','target_only']
            assert context['plan'][0]['examples']==[10,12]
            answer=dict(overview='基线未覆盖',overview_refs=['F1','F2'],items=[
                dict(index=0,title='等待涉及2个丢帧',text='wait',priority='P1')])
        return SimpleNamespace(content=json.dumps(answer),tool_calls=[])
    result=asyncio.run(investigate(SimpleNamespace(bind=lambda **kw:'write'),[],{},data,invoke,lambda a:a,lambda:None))
    assert [i['refs'] for i in result['items']]==[['F1','F3'],['F2']]


def test_copy_merges_split_findings_and_keeps_details_out_of_headings():
    data=dict(facts={'F1':dict(kind='root')},frame_count_balance=dict(target_frames=[
        dict(target=10,baseline=11,status='normal',reason='低分兜底',groups={})]))
    answers=iter([dict(items=[dict(refs=['F1'],basis='target_only',examples=[10])]),dict(items=[]),
        dict(overview='saved_wait 179.588 ms',overview_refs=['F1'],items=[
            dict(index=0,title='现场',text='保留',priority='P2'),dict(index=1,title='新增丢帧',text='待修')]),
        dict(indices=[0,0]),
        dict(title='主线程29115 等待179.588ms',text='等待179.588ms',refs=[],overview='不得覆盖'),
        dict(titles=['仅目标侧主线程等待垃圾回收完成（GC），涉及1个丢帧'],text='不得覆盖'),
        dict(overview='丢帧集中在列表更新期间',overview_refs=['F1'])])
    async def invoke(bound,messages):
        if '【总述局部修正】' in messages[0].content:
            assert '179.588' not in messages[-1].content
        return SimpleNamespace(content=json.dumps(next(answers)),tool_calls=[])
    result=asyncio.run(investigate(SimpleNamespace(bind=lambda **kw:'write'),[],{},data,invoke,lambda a:a,lambda:None))
    assert result['overview']=='丢帧集中在列表更新期间'
    item,=result['items']
    assert item['title']=='仅目标侧主线程等待垃圾回收完成（GC），涉及1个丢帧'
    assert (item['priority'],item['text'],item['refs'])==('P2','等待179.588ms',['F1'])


@pytest.mark.parametrize('platform', ['aosp', 'harmony', 'guest'])
def test_frame_series_includes_other_frames_but_keeps_thread_and_platform(monkeypatch, platform):
    from contextlib import nullcontext
    from perfsage.vnext import operation_series

    def catalogue(request, cancelled):
        if platform == 'guest':
            assert request['source']['platform'] == 'guest'
        return dict(scan_complete=True, sequences=[
            dict(thread_id=4, frames=[[10,1,3,1,0,0,1],[11,3,4,0,0,0,1],
                                      [12,4,5,0,0,0,2],[13,5,8,1,0,0,1]]),
            dict(thread_id=9, frames=[[14,3,4,0,0,0,1]])])

    def measure(inputs, app, by_source, check):
        out = {}
        for q in by_source['src']:
            assert q['frames'][0]['thread_id'] == 4
            hit = q['start_ns'] == 3
            point = dict(observed_calls=int(hit), scan_complete=q['start_ns'] != 5,
                         exclusive_running_ns=1000000 if hit else 0)
            out[q['id']] = dict(frames=[dict(points={'layout':point})])
        return {'src':out}, {'src':{}}

    monkeypatch.setattr(operation_series, '_measure_windows', measure)
    inputs = SimpleNamespace(configuration=dict(frame_platform=platform), execute_catalogue=catalogue,
                             borrow=lambda ids, check: nullcontext({'src':{}}))
    saved = {i:dict(source_id='src', thread_id=4, execution=1, side='baseline', vsync=i, metric_kind='jank',
                    start_ns=1, end_ns=8, platform=platform) for i in (10,13)}
    compare = operation_series.series_tool(inputs, 'app', saved, lambda key, fact: fact, lambda: None)
    fact, = compare(['layout'])['results']
    assert (fact['selected'], fact['complete'], fact['observed']) == ('3 帧','2 帧','1 帧')
    assert fact['examples'][0]['vsync'] == 11 and fact['saved_jank_hits'] == 0
    assert fact['jank_vsyncs'] == []
    saved[11] = dict(saved[10],vsync=11)
    enriched = operation_series.series_tool(inputs, 'app', saved, lambda key, fact: fact, lambda: None)
    assert enriched(['layout'])['results'][0]['jank_vsyncs'] == [11]
    assert compare(['layout'], 'baseline', [13])['results'][0]['load'] is None
    assert compare(['layout'], 'baseline', [11])['results'][0]['vsync_filter']
