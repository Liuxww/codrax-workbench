import pytest

from perfsage import native_unit
from perfsage.vnext import frame_investigation as review
from perfsage.vnext.summary_trace_intervals import plan_interval_groups
from test_summary_framewise import plan


def nominate(frames):
    output=native_unit.execute(dict(schema='native-investigation-candidates/1',frames=frames),cancelled=lambda:False)
    return {f['id']:f for f in output['frames']}


@pytest.mark.parametrize('platform',['harmony','aosp','host','guest'])
def test_native_typical_outlier_and_missing(platform):
    frames=[dict(id=str(n),duration_ns=n,usable=True,platform=platform,
                 causes=[dict(root_cause_id='function_load',function='measure',status='supported',
                              impact_duration_ns=n,function_detail=dict(measured_call_path=['Home','measure']))])
            for n in (10,11,12,13,90)]
    frames.append(dict(frames[-1],id='missing',usable=False))
    out=nominate(frames)
    assert out==nominate(list(reversed(frames)))
    assert out['12']['reasons']==['typical']
    assert out['90']['reasons']==['outlier']
    assert out['missing']['reason']=='missing_capture' and not out['missing']['reasons']


def test_native_dual_prioritizes_change_not_wall_and_no_operation_cap():
    frames=[dict(id=str(i),paired=True,duration_ns=300-i,baseline_duration_ns=300-2*i,usable=True,status='partial',
                 primary=dict(phase='work',state='running',kind='unmarked',delta_ns=i)) for i in range(1,9)]
    frames.extend([dict(frames[0],id='gain',baseline_duration_ns=310,status='no_regression',primary={}),
                   dict(frames[0],id='other',primary=dict(phase='wait',state='sleep',kind='lock',delta_ns=1))])
    out=nominate(frames)
    assert set(out['8']['reasons'])=={'increase','gap'}
    assert not out['1']['reasons']
    assert out['gain']['reasons']==['decrease']
    assert out['other']['reasons']==['gap']
    for frame in frames:
        frame['stage']=frame['id']
    assert sum('gap' in f['reasons'] for f in nominate(frames).values())==9


def test_decision_merge_skip_and_restore(tmp_path,monkeypatch):
    _,packet,owner=plan(tmp_path)
    owner.source_inputs=None
    owner.rows['f0']['conclusions']=[dict(root_cause_id='function_load',status='partial',function='draw')]
    owner.use_native_matching(persist=False)
    async def respond(settings,prompt,evidence,check,**kwargs):
        return dict(decisions=[dict(id=c['id'],action='explained',reason='已量测调用路径')
                               for c in evidence['candidates']])
    monkeypatch.setattr('perfsage.vnext.summary_agent.request_operation_json',respond)
    result=review.decide(owner,dict(packet['operation'],atom_scene_operation='test'),{'enabled':True},lambda:False)
    assert result['review']=='reviewed'
    assert result['selected']==[]
    assert review.decide(owner,{},None,lambda:False,result) is result
    with pytest.raises(ValueError,match='帧输入'):
        review.decide(owner,{},None,lambda:False,dict(result,input_sha256='wrong'))
    owner.frame_decisions=result
    assert owner.run(None,lambda:False)==[]


@pytest.mark.parametrize('status,action',[('partial','insufficient'),('measured','explained')])
@pytest.mark.parametrize('verification',['local','missing',None,'explained'])
def test_depth_review_requires_coverage(tmp_path,monkeypatch,status,action,verification):
    _,packet,owner=plan(tmp_path)
    owner.configuration['workbench_agent_policy']=review.DEPTH_POLICY
    owner.source_inputs=object()
    owner.use_native_matching(persist=False)
    def measure(sources,app,pending,check):
        assert all(w['frames'][0]['frame_depth']==1 for w in pending['s'])
        return {'s':{w['id']:dict(frames=[dict(scheduler={},depth=dict(status=status))])
                     for w in pending['s']}},{'s':{}}
    async def respond(settings,prompt,evidence,check,**kwargs):
        assert review.DEPTH_REVIEW in prompt and evidence['scope']=='frame_decision'
        for c in evidence['candidates']:
            assert c['supplement'][c['id']]['depth']['status']==status
        return dict(decisions=[dict(id=c['id'],action='explained' if verification=='explained' else 'investigate',
                                    verification=verification,reason='已定位')
                               for c in evidence['candidates']])
    monkeypatch.setattr('perfsage.vnext.operation_resources._measure_windows',measure)
    monkeypatch.setattr('perfsage.vnext.summary_agent.request_operation_json',respond)
    result=review.decide(owner,dict(packet['operation'],atom_scene_operation='test',app_name='app'),
                         {'enabled':True},lambda:False)
    assert result['schema']=='frame-decisions/2' and result['reads']==1
    assert result['selected']==['f0'] and result['review']=='reviewed'
    assert result['decisions']['f0']['action']=='explore'
    expected=action if verification=='explained' else 'insufficient'
    assert {r['diagnostic']['action'] for r in result['decisions'].values() if r['reasons']}=={expected}


@pytest.mark.parametrize('verdict',['insufficient','explained','investigate'])
def test_representative_explores_independently_and_shares_request(tmp_path,monkeypatch,verdict):
    from perfsage.vnext.summary_framewise import _interval_prompt
    _,packet,owner=plan(tmp_path)
    owner.configuration['workbench_agent_policy']=review.DEPTH_POLICY
    owner.source_inputs=object()
    owner.use_native_matching(persist=False)
    for k,row in owner.rows.items():
        row['conclusions']=[dict(root_cause_id='cpu_supply',status='partial',impact_duration_ns=40 if k=='f0' else 10)]
    def measure(sources,app,pending,check):
        return {'s':{w['id']:dict(frames=[dict(scheduler={},depth=dict(status='measured'))])
                     for w in pending['s']}},{'s':{}}
    async def respond(settings,prompt,evidence,check,**kwargs):
        return dict(decisions=[dict(id=c['id'],action=verdict,verification='mechanism',reason='核对本帧执行路径')
                               for c in evidence['candidates']])
    monkeypatch.setattr('perfsage.vnext.operation_resources._measure_windows',measure)
    monkeypatch.setattr('perfsage.vnext.summary_agent.request_operation_json',respond)
    roster=review.decide(owner,dict(packet['operation'],atom_scene_operation='test',app_name='app'),
                         dict(enabled=True),lambda:False)
    assert roster['selected']==['f0']
    item=roster['decisions']['f0']
    assert item['exploration']==['typical'] and item['diagnostic']['action']==verdict
    assert item['action']==('investigate' if verdict=='investigate' else 'explore')
    owner.frame_decisions=roster
    groups,errors=plan_interval_groups(owner._interval_inputs(),owner.dispatch_targets)
    assert not errors
    group,=groups
    assert group['frame_ids']==['f0'] and group['frame_decision']['exploration']==['typical']
    prompt=_interval_prompt(group,'问题',{})
    assert '独立复核' in prompt and ('核对本帧执行路径' in prompt)==(verdict=='investigate')


def test_untrusted_reference_is_single_frame_and_cannot_expand(tmp_path):
    _,_,owner=plan(tmp_path,baseline=True)
    owner.sources['b']=dict(owner.sources['s'],source_id='b',side='baseline')
    owner.rows['base']=dict(owner.rows['f0'],side='baseline',source_id='b',observation_id='base')
    owner.candidates['f0']='base'
    row=owner.rows['f0']
    ctx=row['comparison']['codrax_context']
    ctx['baseline']=dict(ctx['target'],source_id='b')
    row['comparison'].update(matched=True,reference_only=True)
    for side in ('target','baseline'):
        ctx[side].update(start_ns=0,end_ns=10_000_000_000)
    owner.use_native_matching(persist=False)
    owner.frame_decisions=dict(selected=['f0'],decisions={'f0':dict(action='explore',reasons=['mixed'],reason='representative')})
    for confirmed in (False,True):
        owner.reviews['f0']['decision']='retain' if confirmed else 'reference_only'
        row['comparison']['reference_only']=not confirmed
        groups,errors=plan_interval_groups(owner._interval_inputs(),owner.dispatch_targets)
        assert not errors
        group,=groups
        assert group['confirmed_pair']==confirmed
        assert group['frame_ids']==(['f0','base'] if confirmed else ['f0'])
        assert len(group['windows'])==1+int(confirmed)
        assert all((w['export_start_ns'],w['export_end_ns'])==(w['start_ns'],w['end_ns']) for w in group['windows'])
        assert all((w['start_ns'],w['end_ns'])==(row['start_ns'],row['end_ns']) for w in group['windows'])


def test_same_frame_anchor_outside_marker_window_keeps_measurement(tmp_path):
    _,_,owner=plan(tmp_path)
    row=owner.rows['f1']
    start,end=row['start_ns'],row['end_ns']
    row['scope'].update(platform='aosp',do_frame_start_ns=start-5000,do_frame_end_ns=end+2000,
                        analysis_start_ns=start,analysis_end_ns=end)
    owner.use_native_matching(persist=False)
    owner.frame_decisions=dict(selected=['f1'],decisions={'f1':dict(action='investigate',reasons=['gap'],reason='unresolved')})
    groups,errors=plan_interval_groups(owner._interval_inputs(),owner.dispatch_targets)
    assert not errors
    window,=groups[0]['windows']
    assert (window['export_start_ns'],window['export_end_ns'])==(start-5000,end+2000)
    assert (row['start_ns'],row['end_ns'])==(start,end)


def test_confirmed_pair_with_scheduler_gap_remains_reviewable(tmp_path,monkeypatch):
    _,packet,owner=plan(tmp_path,baseline=True)
    owner.configuration['workbench_agent_policy']=review.DEPTH_POLICY
    owner.source_inputs=object()
    row=owner.rows['f0']
    owner.sources['b']=dict(owner.sources['s'],source_id='b',side='baseline')
    owner.rows['base']=dict(row,side='baseline',source_id='b',observation_id='base',end_ns=40_000_000)
    owner.candidates['f0']='base'
    ctx=row['comparison']['codrax_context']
    ctx['baseline']=dict(ctx['target'],source_id='b',end_ns=40_000_000)
    row['comparison'].update(matched=True,reference_only=False)
    owner.use_native_matching(persist=False)
    owner.reviews['f0']['decision']='retain'
    def measure(sources,app,pending,check):
        windows={}
        for sid,queries in pending.items():
            windows[sid]={}
            for q in queries:
                depth=dict(observation_id=q['id'],platform='guest',work=dict(paths=[]),
                           status='partial' if sid=='b' else 'measured')
                windows[sid][q['id']]=dict(frames=[dict(scheduler={},depth=depth)])
        return windows,{'s':{},'b':{}}
    monkeypatch.setattr('perfsage.vnext.operation_resources._measure_windows',measure)
    result=review.decide(owner,dict(packet['operation'],app_name='app'),None,lambda:False)
    item=result['decisions']['f0']
    assert item.get('comparison')==dict(baseline_id='base',status='insufficient'),item
    assert item['check']=='partial' and 'f0' in result['selected']
    async def respond(settings,prompt,evidence,check,**kwargs):
        return dict(decisions=[dict(id=c['id'],action='investigate',verification='dependency',reason='单次成本持平')
                               for c in evidence['candidates']])
    monkeypatch.setattr('perfsage.vnext.summary_agent.request_operation_json',respond)
    reviewed=review.decide(owner,dict(packet['operation'],app_name='app',atom_scene_operation='test'),
                           {'enabled':True},lambda:False)
    assert reviewed['review']=='reviewed' and 'f0' in reviewed['selected']
    assert '不推算缺测差值' in reviewed['decisions']['f0']['reason']
    assert '持平' not in reviewed['decisions']['f0']['reason']
    from perfsage.vnext.summary_framewise import _interval_prompt
    owner.frame_decisions=reviewed
    reviewed['decisions']['f0'].update(action='explore',reason='representative',exploration=['increase'])
    groups,errors=plan_interval_groups(owner._interval_inputs(),owner.dispatch_targets)
    assert not errors
    group=next(g for g in groups if g['confirmed_pair'])
    prompt=_interval_prompt(group,'',{})
    assert '独立复核' in prompt and '不推算缺测差值' in prompt and '持平' not in prompt


@pytest.mark.parametrize('scope,configured,expected',[
    ('frame_decision',None,'disabled'),('frame_decision','enabled','enabled'),('other',None,None)])
def test_flash_review_preserves_explicit_thinking_and_output_budget(monkeypatch,scope,configured,expected):
    import asyncio
    import json
    import httpx
    from perfsage.vnext.summary_agent import request_operation_json
    captured=[]
    async def respond(self,request,**kwargs):
        captured.append(json.loads(request.content))
        return httpx.Response(200,request=request,json=dict(id='offline',object='chat.completion',created=1,
            model='deepseek-flash',choices=[dict(index=0,finish_reason='stop',
                message=dict(role='assistant',content='{"decisions":[]}'))]))
    monkeypatch.setattr(httpx.AsyncClient,'send',respond)
    settings=dict(endpoints=[dict(url='https://example.invalid/v1/chat/completions',model='deepseek-flash',
                                  api_key='test',thinking=configured)])
    result=asyncio.run(request_operation_json(settings,'Return JSON',dict(scope=scope),lambda:None,max_tokens=1800))
    assert result==dict(decisions=[])
    body,=captured
    assert body['max_tokens']==1800
    assert body.get('thinking',{}).get('type')==expected


def test_process_success_is_not_proof():
    result=review.assess(dict(selected=['a'],decisions={'a':dict(action='investigate',direction='single'),
        'b':dict(action='skip',reason='pending_check')}),[dict(status='succeeded',target_observation_id='a')])
    assert result['unanswered']==['a'] and result['pending_checks']==['b']


def test_local_measurement_precedes_decision_and_is_batched(tmp_path,monkeypatch):
    _,packet,owner=plan(tmp_path)
    owner.source_inputs=object()
    owner.use_native_matching(persist=False)
    for frame in owner.rows.values():
        frame['frame_metrics']['scheduler_states']=[dict(name='running',duration_ms=30)]
    calls=[]
    def measure(inputs,app,pending,check):
        calls.append(('measure',list(pending)))
        return {'s':{w['id']:dict(frames=[dict(scheduler={'running_ns':30_000_000,'covered_ns':50_000_000,
                                                          'intervals':[{}]*500})])
                     for w in pending['s']}},{'s':{}}
    async def decide(settings,prompt,evidence,check,**kwargs):
        candidates=evidence['candidates']
        calls.append(('review',len(candidates)))
        assert all(c['supplement'][c['id']]['scheduler']==dict(running_ns=30_000_000,covered_ns=50_000_000)
                   for c in candidates)
        return dict(decisions=[dict(id=c['id'],action='investigate' if c['id']=='f2' else 'explained',
                                    reason='单帧耗时已量测，核实执行路径') for c in candidates])
    monkeypatch.setattr('perfsage.vnext.operation_resources._measure_windows',measure)
    monkeypatch.setattr('perfsage.vnext.summary_agent.request_operation_json',decide)
    result=review.decide(owner,dict(packet['operation'],atom_scene_operation='test',app_name='app'),
                         {'enabled':True},lambda:False)
    assert calls==[('measure',['s']),('review',2)]
    assert result['selected']==['f2'] and result['reads']==1
    assert result['review']=='reviewed'


def test_missing_capture_and_unfinished_local_query_cannot_escalate(tmp_path):
    _,_,owner=plan(tmp_path)
    owner.use_native_matching(persist=False)
    for frame in owner.rows.values():
        frame['conclusions']=[]
    owner.rows['f0']['frame_metrics']['scheduler_states']=[dict(name='io',duration_ms=50)]
    result=review.decide(owner,{},None,lambda:False)
    audit=review.assess(result,[])
    assert audit['planned']==0 and audit['pending_checks']==['f0']
    assert set(audit['unavailable'])=={'f1','f2'}


def test_paired_measurement_must_bind_to_current_investigation(monkeypatch):
    monkeypatch.setattr('perfsage.vnext.summary_investigation_json.root_proves_frame_cause',lambda f,r:True)
    roster=dict(selected=['a'],decisions={'a':dict(direction='increase',action='investigate')})
    contract=dict(receipt_id='r',observation_id='a',investigation_id='wrong',measured_paired_deltas=[1])
    pair=dict(comparison_status='attribution_allowed',selection=dict(selection_grade='matched',receipt_id='r'))
    frame=dict(status='succeeded',target_observation_id='a',investigation_id='i',
               investigation_json=dict(workbench_frame=pair,contract_evaluation=contract,roots=[{}]))
    assert review.assess(roster,[frame])['unanswered']==['a']
    contract['investigation_id']='i'
    assert not review.assess(roster,[frame])['unanswered']
