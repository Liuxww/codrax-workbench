"""The planner, model-assisted report and offline fallback share one native inventory."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from perfsage.vnext import analysis_focus, operation_agent_summary, operation_summary, summary_agent, version_summary
from perfsage.vnext.frame_problem_index import (group_context, observation_group_bindings, project_index,
                                               sampled_statistics, version_problem_groups)
from test_frame_problem_index import cause, frame, index
from test_workbench_main_agent import task


def member(identity, environment='guest', side='target', impact=1):
    return frame(identity, cause(function='measure', impact_duration_ns=impact, thread_role='main',
        function_detail=dict(measured_call_path=['App.layout','measure'])),
        environment=environment, side=side)


def test_scope_union_and_representative_do_not_reclassify_observations():
    rows={k:dict(scope=dict(application='app',test_case='home',operation='open')) for k in 'abcde'}
    records=[member('a'),member('b',side='baseline'),member('c','host'),frame('d'),member('e')]
    directory=version_problem_groups(index(*records),rows)
    assert (directory['assigned'],directory['unassigned'])==(4,1)
    assert len(directory['groups'])==4
    records[4]=member('e',impact=50)
    updated=version_problem_groups(index(*reversed(records)),rows)
    assert updated['id']==directory['id']
    assert updated['statistics_id']!=directory['statistics_id']
    assert {k:v for k,v in updated.items() if not k.startswith('statistics')}=={
        k:v for k,v in directory.items() if not k.startswith('statistics')}
    guest=version_problem_groups(index(*records),{k:rows[k] for k in 'abde'})
    assert guest['id']!=directory['id']
    assert len(guest['groups'])==2
    assert all(g['environment']=='guest' and g['observations']==[2,1] for g in guest['groups'].values())
    rows['a']['scope']['operation']='another'
    assert version_problem_groups(index(*records),rows)['id']!=directory['id']


@pytest.mark.parametrize('single',[False,True])
@pytest.mark.parametrize('known',[False,True])
def test_real_pipeline_uses_same_groups_before_selection_and_after_resume(tmp_path,monkeypatch,single,known):
    context,result,calls=task(tmp_path,monkeypatch,single=single)
    by_id={r['observation_id']:r for r in result['findings'].rows}
    ids=['target-0','target-5','target-6']
    records=[member(k) if known else frame(k) for k in ids]
    native=index(*records)
    result['frame_problem_index']=native
    directory=version_problem_groups(native,by_id)
    result['overview']['version_problem_groups']=directory
    original=deepcopy(directory)
    output=operation_agent_summary.add_summaries(context,result)
    receipt=output['overview']['main_agent']
    assert calls[0]['problem_directory_id']==receipt['problem_directory_id']==directory['id']
    sampled=next(r for r in calls[0]['catalogue']['rows'] if r['operation']=='Op5')['problem_groups']
    assert sampled['total']==(2 if known else 0)
    assert sampled['unassigned']==int(not known)
    assert {item['id'] for item in sampled['sample']}==set(directory['groups'])
    if known:
        stats=calls[0]['catalogue']['problem_statistics']
        assert set(stats)==set(directory['groups'])
        for group in stats.values():
            assert ('baseline' in group)==(not single)
            assert group['target']['frames']==1 and group['target']['operations']==3
            assert group['target']['executions'] is None
        assert receipt['problem_statistics_id']==directory['statistics_id']
    else:
        assert 'problem_statistics' not in calls[0]['catalogue']
    version=output['overview']['agent_version_summary']
    assert version['problem_groups']['directory_id']==directory['id']
    assert receipt['review']['problem_groups']['version_bound']
    if known:
        audit=receipt['review']['problem_groups']
        assert audit['planner_statistics_bound'] and audit['version_statistics_bound']
        assert version['problem_groups']['statistics_id']==directory['statistics_id']
        assert '影响时长中位数' in version['html'] and '执行次数未知' in version['html']
        assert ('基线 0 帧' in version['html'])==(not single)
    assert set(version['problem_groups']['group_ids'])==set(directory['groups'])
    assert version['html'].count('data-problem-group=')==len(directory['groups'])
    if known:
        assert '涉及 3 项操作' in version['html']
    else:
        assert version['problem_groups']['unassigned']==3 and '帧问题分组' not in version['html']
    restored=operation_agent_summary.add_summaries(context,output,resume_investigation=not single)
    assert restored['overview']['agent_version_summary']['problem_groups']==version['problem_groups']
    assert len(calls)==1 and directory==original


def test_changed_membership_invalidates_planner_resume(monkeypatch):
    context=SimpleNamespace(manifest=dict(config=dict(workbench_agent_policy='version-goal/10')))
    row=dict(app_name='app',test_scene_name='home',atom_scene_operation='open',target_count=3)
    row['operation_id']=analysis_focus.operation_id(row)
    calls=[]
    async def respond(settings,prompt,packet,check,**kwargs):
        calls.append(packet)
        return dict(priorities=[])
    monkeypatch.setattr(summary_agent,'request_operation_json',respond)
    previous=None
    for k,impact in [('a',1),('a',1),('b',1),('b',2)]:
        directory=version_problem_groups(index(member(k,impact=impact)),{k:dict(frame_card=row)})
        previous,_=analysis_focus.plan(context,dict(model='local'),[row],[row],lambda:None,
            previous,single=True,problem_groups=directory)
        assert group_context(directory,row['operation_id'])['total']==2
    assert len(calls)==3
    assert calls[0]['problem_directory_id']!=calls[1]['problem_directory_id']
    assert calls[1]['problem_directory_id']==calls[2]['problem_directory_id']
    assert calls[2]['catalogue']['problem_statistics']!=calls[1]['catalogue']['problem_statistics']


def test_partition_and_page_statistics_use_only_their_own_members():
    from perfsage.vnext.version_pages import scoped_catalog
    a,b,c=member('a'),member('b'),member('c','host')
    a['source_id']='one'
    b['source_id']='two'
    c['source_id']='three'
    sources=[dict(source_id=s,test_case_name='case',test_case_execution_id='7',platform='guest')
             for s in ('one','two','three')]
    native=project_index([a,b,c],dict(sources=sources),lambda:False)
    rows={i:dict(frame_card=dict(app_name='p',test_scene_name='case',atom_scene_operation=op))
          for i,op in [('a','open'),('b','open'),('c','close')]}
    directory=version_problem_groups(native,rows)
    partial=version_problem_groups(native,{'a':rows['a']})
    assert partial['assigned']==1 and 'statistics' not in partial
    ops={}
    for i in ('a','c'):
        op=analysis_focus.operation_id(rows[i]['frame_card'])
        ops[i]=dict(operation_id=op,problem_groups=group_context(directory,op))
    by_id={op['operation_id']:op for op in ops.values()}
    stats=sampled_statistics(directory,by_id,single=True)
    page=scoped_catalog(dict(operations=ops,coverage={},problem_statistics=stats,single_version=True),['a'])
    assert len(stats)==4 and len(page['problem_statistics'])==2
    for item in page['problem_statistics'].values():
        assert set(item)=={'target'}
        assert item['target']['sources']==item['target']['frames']==2
        assert item['target']['executions']==item['target']['operations']==1
    assert sampled_statistics(partial,by_id,single=True)=={}


def test_custom_planning_requires_explicit_raw_request_for_group_statistics(monkeypatch):
    context=SimpleNamespace(manifest=dict(config=dict(analysis_intent_id='intent',workbench_agent_policy='version-goal/10')))
    op=dict(app_name='app',test_scene_name='case',atom_scene_operation='open',
            target_count=1,baseline_count=0,frame_count_delta=1)
    op['operation_id']=analysis_focus.operation_id(op)
    directory=version_problem_groups(index(member('x')),{'x':dict(frame_card=op)})
    pages=[]
    async def respond(settings,prompt,packet,check,**kwargs):
        pages.extend([packet['catalogue'],kwargs['evidence_tools'][0](include_raw=True)])
        return dict(questions=[dict(topic='核对丢帧',metric='jank',operations=[1],explicit=True,markers=[])])
    monkeypatch.setattr(summary_agent,'request_operation_json',respond)
    receipt,_=analysis_focus.plan(context,dict(analysis_intent='核对丢帧'),[op],[op],lambda:None,
                                  problem_groups=directory)
    assert receipt['status']=='planned'
    hidden,raw=pages
    assert 'problem_statistics' not in hidden and 'target' not in hidden['rows'][0]
    assert all('target_observations' not in item for item in hidden['rows'][0]['problem_groups']['sample'])
    assert set(raw['problem_statistics'])==set(directory['groups'])


def test_legacy_groups_keep_identity_without_inventing_version_measurements():
    native=index(member('x'))
    row=dict(app_name='app',test_scene_name='case',atom_scene_operation='open')
    rows={'x':dict(frame_card=row)}
    current=version_problem_groups(native,rows)
    for group in native['groups']+native['issues']:
        del group['statistics']
    legacy=version_problem_groups(native,rows)
    assert current['id']==legacy['id'] and 'statistics_id' not in legacy
    summary={}
    version_summary.publish_problem_groups(summary,legacy,[row],native)
    assert '帧问题分组' in summary['html'] and 'P95' not in summary['html']
    assert '同组只表示' not in summary['html'] and '不可相加' not in summary['html']
    assert 'statistics_id' not in summary['problem_groups']


def test_no_group_keeps_unassigned_count_out_of_the_summary():
    summary=dict(html='原文')
    directory=dict(id='empty',groups={},assigned=0,unassigned=2)
    version_summary.publish_problem_groups(summary,directory,[],{})
    assert summary['html']=='原文'
    assert summary['problem_groups']['unassigned']==2


def test_page_supplements_repeated_samples_without_duplicating_group_statistics():
    records=[frame(str(i),cause(function='work'+chr(65+i))) for i in range(16)]
    row=dict(app_name='app',test_scene_name='scene',atom_scene_operation='open')
    op=analysis_focus.operation_id(row)
    directory=version_problem_groups(index(*records),{str(i):dict(frame_card=row) for i in range(16)})
    context=group_context(directory,op)
    assert len(context['sample'])==3
    stats=sampled_statistics(directory,{op:dict(index=7,problem_groups=context)},single=False)
    assert len(stats)==13
    assert sum(v.get('example_operation')==7 for v in stats.values())==10
    assert all('example_operation' not in stats[item['id']] for item in context['sample'])
    assert sampled_statistics(directory,{'absent':dict(index=1)},single=False)=={}


def test_failed_version_without_html_retains_native_inventory_and_original_failure(monkeypatch):
    native=index(member('x'))
    row=dict(app_name='app',test_scene_name='case',atom_scene_operation='open')
    directory=version_problem_groups(native,{'x':dict(frame_card=row)})
    result=dict(frame_problem_index=native,overview=dict(version_problem_groups=directory,
        operation_comparison=dict(rows=[row])))
    context=SimpleNamespace(manifest=dict(config=dict(report_summary_scope='version')))
    def fail(*args,**kwargs):
        raise TimeoutError('offline')
    monkeypatch.setattr(version_summary,'_add_investigation',fail)
    updated=version_summary.add_investigation(context,result,None,None)
    summary=updated['overview']['agent_version_summary']
    assert summary['status']=='failed' and summary['error_type']=='TimeoutError'
    assert summary['problem_groups']['assigned']==1 and '帧问题分组' in summary['html']


@pytest.mark.parametrize('single',[True,False])
def test_cited_observation_has_native_membership_independent_of_writer(monkeypatch,single):
    from test_version_evidence_flow import sample
    row=sample()
    facts={key:dict(kind='measurement',metric='layout',scope='target_frame_window',
                    frames=frames,caliber='wall',target='5.000 ms')
           for key,frames in [('F1',{'a':15}),('F2',{'a':15,'b':16}),('F3',{'other':15})]}
    row=operation_summary._finish_operation(row,row['operation_evidence'],
        dict(overview=dict(text='布局',refs=['F1']),items=[dict(text='布局',refs=list(facts))]),
        facts,'revised','revision',{},None)
    native=index(member('a'),member('b'))
    directory=version_problem_groups(native,{key:dict(frame_card=row) for key in ['a','b']})
    seen=[]
    async def writer(settings,inputs,prior,check,catalog):
        refs=[ref for ref,f in inputs.items() if 'frames' in f]
        if seen:
            refs.reverse()
        seen.append(catalog)
        return dict(overview=dict(text='布局核对',refs=refs),items=[dict(text='布局',refs=refs)])
    monkeypatch.setattr(operation_summary,'request_version_findings',writer)
    results=[]
    for _ in range(2):
        result=operation_summary.synthesize_version([row],dict(offline=True),lambda:None,
                                                    single=single,problem_groups=directory)
        version_summary.publish_problem_groups(result,directory,[row],native,single=single)
        assert seen[-1]['coverage']['problem_directory_id']==directory['id']
        info=seen[-1]['operations']['启动']['problem_groups']
        assert {g['id'] for g in info['sample']}==set(directory['groups'])
        ir=result['finding_ir']
        binding,=ir['observation_groups'].values()
        assert binding['observation_id']=='a' and set(binding['group_ids'])==set(directory['groups'])
        results.append((result['problem_groups'],ir['observation_groups']))
    assert results[0]==results[1]


@pytest.mark.parametrize('environment', ['guest', 'host', 'android'])
def test_pair_membership_requires_the_same_ledger_and_native_member(environment):
    from test_version_evidence_flow import sample
    row, other = sample(), sample('滑动')
    pair = dict(target_frame='a', baseline_frame='base', function='measure', delta_ns=1,
                state_deltas_ns={'running':1})
    row['operation_evidence']['preanalysis_pair_differences'] = [pair]
    other['operation_evidence']['preanalysis_pair_differences'] = [dict(pair, target_frame='b')]
    native = index(member('a', environment), member('b', environment), member('base', environment, 'baseline'))
    directory = version_problem_groups(native, {k:dict(frame_card=r) for k,r in [('a',row),('b',other),('base',row)]})
    fact = dict(kind='measurement', scope='paired_frame', source='native_frame_difference',
                target_frame='a', baseline_frame='base', function='measure')
    states = dict(fact, source='paired_state_deltas', function=None)
    saved = dict(kind='saved_frame_observation', side='target', preanalysis_groups_by_frame={'a':['load']})
    bindings = observation_group_bindings(directory, native, [
        ('delta',row,fact), ('states',row,states), ('saved',row,saved),
        ('baseline',row,dict(saved,side='baseline')), ('other',other,fact),
        ('wrong_pair',row,dict(fact,baseline_frame='other')),
        ('wrong_function',row,dict(fact,function='draw')),
        ('aggregate',row,dict(kind='preanalysis_root',root_group_ref='load',name='measure')),
        ('reference',row,dict(fact,scope='reference')), ('ambiguous',row,dict(frames={'a':1,'b':2}))])
    assert set(bindings)=={'delta','states','saved'}
    assert bindings['delta']['function_group_ids']==[native['groups'][0]['id']]
    assert set(bindings['delta']['group_ids'])==set(directory['groups'])
    assert bindings['states']==bindings['saved']==dict(observation_id='a',group_ids=bindings['delta']['group_ids'])


def test_version_plans_and_publishes_exact_function_evidence(monkeypatch):
    from test_version_evidence_flow import sample
    from perfsage.vnext.finding_evidence import resolve_source, version_index_entry
    row=sample('未提供操作')
    pair=dict(target_frame='a',baseline_frame='z',function='measure',delta_ns=3000000)
    fact=dict(kind='measurement',source='native_frame_difference',scope='paired_frame',metric='measure',
              target_frame='a',baseline_frame='z',target_vsync=13,function='measure',difference='+3 ms')
    row['operation_evidence']['preanalysis_pair_differences']=[pair]
    row=operation_summary._finish_operation(row,row['operation_evidence'],
        dict(overview=dict(text='布局',refs=['F1']),items=[dict(text='布局',refs=['F1'])]),
        {'F1':fact},'first','rev',{},None)
    native=index(member('a'))
    directory=version_problem_groups(native,{'a':dict(frame_card=row)})
    mechanism=native['groups'][0]['id']
    async def writer(settings,inputs,prior,check,catalog):
        ref,= [ref for ref,f in inputs.items() if f.get('source')=='native_frame_difference']
        assert version_index_entry(inputs[ref])['function_group_ids']==[mechanism]
        assert catalog['problem_statistics'][mechanism]['target']['frames']==1
        assert catalog['coverage']['problem_statistics_id']==directory['statistics_id']
        return dict(overview=dict(text='布局',refs=[ref]),items=[dict(text='布局',refs=[ref])])
    monkeypatch.setattr(operation_summary,'request_version_findings',writer)
    result=operation_summary.synthesize_version([row],dict(offline=True),lambda:None,
                                                problem_groups=directory,problem_index=native)
    version_summary.publish_problem_groups(result,directory,[row],native)
    ir=result['finding_ir']
    ref,=ir['items'][0]['refs']
    assert ir['observation_groups'][ref]['function_group_ids']==[mechanism]
    assert resolve_source(row,ir['bindings'][ref])==fact
    assert 'function_group_ids' not in fact
    assert f'data-observation-groups="{mechanism}"' in result['html']
    assert '目标 1 帧、基线 0 帧，分别去重' in result['html']
    assert 'VSync 13' in result['html'] and '>未提供操作</a>' not in result['html']
    overview=dict(operation_comparison=dict(rows=[row]),version_problem_groups=directory,
                  agent_version_summary=dict(result,status='succeeded'))
    receipt=dict(selected=[analysis_focus.operation_id(row)],goal='comparison',policy='version-goal/7',
                 status='planned',operation_limit=1)
    analysis_focus.review(overview,receipt,final=True)
    review=overview['main_agent']['review']['problem_groups']
    assert (review['linked_references'],review['cited_observations'],review['matched_function_groups'])==(1,1,[mechanism])
    row['operation_evidence']['operation_summary']['input_id']='changed'
    analysis_focus.review(overview,receipt,final=True)
    assert overview['main_agent']['review']['problem_groups']['linked_references']==0
