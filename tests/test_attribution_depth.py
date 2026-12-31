"""The first published conclusion must explain CPU supply without a chat follow-up."""
import hashlib

import pytest

from test_codrax_inquiry import investigation
from test_workbench_app import service
from test_report_followups import reports

from perfsage.vnext import analysis_focus, operation_summary
from perfsage.vnext.attribution_review import preserve
from perfsage.vnext.supply_breakdown import collect_frame, headline, operation_fact
from perfsage.vnext.version_summary import reviewed_version
from test_goal_recovery import comparison
from test_native_frame_difference import pair


def frame(i, platform='guest', *, origins=('ipa',), side='target'):
    supply=dict(frequency_total_saved_ns=3_000_000, cluster_saved_ns=6_000_000,
                limit_saved_ns=1_000_000, ramp_saved_ns=1_000_000, unexplained_saved_ns=1_000_000,
                participant_thread_ids=[1])
    causes=[dict(root_cause_id='cpu_supply',thread_id=1),
            dict(root_cause_id='cpu_higher_capacity_occupied',impact_admission='admitted',
                 causal_claim=False,thread_id=1),
            dict(root_cause_id='cpu_not_migrated_to_higher_capacity',status='candidate',thread_id=1),
            dict(root_cause_id='resource_power_cap',thread_id=2,status='supported')]
    parts=[dict(thread_id=1,frequency_supply=dict(limit_saved_ns=1_000_000,
           limit_intervals=[dict(limit_origin=o) for o in origins],
           active_limit_intervals=[dict(limit_origin='thermal')])),
           dict(thread_id=2,frequency_supply=dict(limit_saved_ns=1_000_000,
           limit_intervals=[dict(limit_origin='thermal')]))]
    return dict(observation_id=str(i),scope=dict(application_environment=platform,application='demo'),
                side=side,count=1,metric_kind='jank',frame_card=dict(target=dict(vsync_id=i,
                analysis_results=causes,frame_analysis=dict(supply=supply,participants=parts))))


def test_same_frame_multiple_caps_and_nonbinding_observations():
    groups={}
    for i in range(40):
        collect_frame(groups,frame(i,origins=('ipa','ipa') if i else ('ipa',None)))
    collect_frame(groups,frame(41,side='baseline',origins=('thermal',)))
    collect_frame(groups,frame(42,platform='host',origins=()))
    collect_frame(groups,dict(frame(43),count=0))
    target=groups['guest','target','demo']
    assert target['frames']==40 and target['origins']=={'IPA':40,'未知':1}
    assert target['related']=={'高算力核被占用':40}
    assert groups['guest','baseline','demo']['origins']=={'温控':1}
    assert groups['host','target','demo']['origins']=={'未知':1}
    text=headline(target)
    assert '以核簇损失为主' in text and '40 帧有 IPA 限频记录' in text
    assert '1 帧存在来源未确认' in text and '40 帧提频慢' in text
    assert '温控' not in text and '功耗' not in text


def test_missing_segments_are_not_zero_or_thermal():
    groups={}
    record=frame(1)
    record['frame_card']['target']['frame_analysis']['supply']={}
    collect_frame(groups,record)
    text=headline(next(iter(groups.values())))
    assert '无法判断' in text and '限频' not in text


@pytest.mark.parametrize('platform',['aosp','harmony','guest'])
@pytest.mark.parametrize('single',[True,False])
def test_shallow_draft_does_not_drop_mechanism_from_either_summary(monkeypatch,platform,single):
    row,receipt,overview=comparison(platform)
    receipt.update(policy='version-goal/12',goal='single' if single else 'comparison')
    groups={}
    collect_frame(groups,frame(1,platform))
    profile=next(iter(groups.values()))
    evidence=dict(row['operation_evidence'],supply_breakdown=profile,resource_review=dict(text='已核对'))
    state=dict(source='paired_state_deltas',kind='measurement',scope='paired_frame',
               target_frame='a',baseline_frame='b',primary=dict(kind='unknown_cpu_execution',
               unmarked_delta='227.705 ms'))
    facts={'F1':operation_fact(profile),'F2':state}
    draft=dict(overview=dict(text='重点检查启动阶段。',refs=['F1']),
               items=[dict(text='供给不足。',title='CPU',refs=['F1'],claim='measurement')])
    row=operation_summary._finish_operation(row,evidence,draft,facts,'first','sample',{},None)
    issue=row['operation_evidence']['operation_summary']['items'][0]
    assert '核簇损失为主' in issue['title'] and 'IPA 限频' in issue['text']
    if not single:
        row['operation_evidence']['focus_measurements']=[state]

    async def version(settings,facts,prior,check,catalog):
        supply,=catalog['supply_refs']
        assert facts[supply]['source']=='supply_breakdown'
        items=[dict(text='目标侧有 IPA 限频。'+('' if single else '不能据此认定版本退化。'),refs=[supply],
                    title='供给不足',priority='P1' if single else 'P2',reason='已量测',limit='')]
        if not single:
            state=next(k for k,v in facts.items() if v.get('source')=='paired_state_deltas')
            items.insert(0,dict(text='Running 增加。',refs=[state],title='启动',priority='P1',reason='已量测',limit=''))
        refs=[item['refs'][0] for item in items]
        return dict(overview=dict(text='重点检查启动阶段和供给不足。',refs=refs),items=items,
                    version_agent=dict(evidence_reads=[refs]))

    monkeypatch.setattr(operation_summary,'request_version_findings',version)
    composition=operation_summary.synthesize_version([row],{'model':'stub'},lambda:None,single=single)
    ir=composition['finding_ir']
    assert '供给不足' in ir['overview']['text'] and 'IPA 限频' not in ir['overview']['text']
    supply,=[item for item in ir['items'] if item['refs']==ir['supply_refs']]
    assert 'IPA 限频' in supply['text'] and supply['text'] in composition['html'].split('<ol>')[1]
    assert len(ir['items'])==(1 if single else 2)
    assert ir['items'][0]['priority']=='P1'
    assert all(ref in ir['bindings'] for ref in ir['supply_refs'])
    if not single:
        assert '227.705 ms' in composition['html'] and '不能据此认定版本退化' in composition['html']
        assert composition['delivery']['inspected_facts']==2
        overview['operation_comparison']['rows']=[row]
        overview['agent_version_summary']=reviewed_version(dict(status='succeeded'),composition)
        analysis_focus.publish(overview,receipt,final=True)
        check=overview['main_agent']['review']['operations'][0]
        assert not overview['main_agent']['review']['citations'][check['operation_id']]['conflicts']
        assert 'mechanism_unresolved' in check['gaps']


@pytest.mark.parametrize('platform',['aosp','harmony','host','guest'])
def test_supply_omitted_by_writer_gets_a_bound_issue_after_existing_issues(platform):
    groups={}
    collect_frame(groups,frame(4206,platform))
    supply=operation_fact(next(iter(groups.values())))
    facts={'F1':dict(metric='main.running'),'F2':dict(metric='main.io'),'F3':supply}
    draft=dict(overview=dict(text='主线程运行时间增加。',refs=['F1']),
               items=[dict(text='主线程运行时间增加。',refs=['F1']),dict(text='I/O 阻塞。',refs=['F2'])])
    preserve(draft,facts)
    preserve(draft,facts)
    assert draft['overview']==dict(text='主线程运行时间增加。',refs=['F1'])
    assert [i['refs'] for i in draft['items']]==[['F1'],['F2'],['F3']]
    issue=draft['items'][-1]
    assert issue['attribution']==dict(ref='F3',scope='single_side',level=3)
    assert 'IPA 限频' in issue['text'] and '均被占用' in issue['text']
    assert 'VSync' not in issue['text'] and any('VSync 4206' in s for s in issue['sample_observations'])


def test_version_supply_with_counter_evidence_keeps_one_ranked_issue(monkeypatch):
    row,_,_=comparison('guest')
    groups={}
    collect_frame(groups,frame(1))
    profile=next(iter(groups.values()))
    state=dict(source='paired_state_deltas',kind='measurement',scope='paired_frame',
               target_frame='a',baseline_frame='b',primary=dict(kind='unknown_cpu_execution'))
    evidence=dict(row['operation_evidence'],supply_breakdown=profile,focus_measurements=[state],resource_review=dict(text='已核对'))
    draft=dict(overview=dict(text='目标侧存在供给不足。',refs=['F1']),items=[])
    row=operation_summary._finish_operation(row,evidence,draft,{'F1':operation_fact(profile)},'first','v',{},None)

    async def version(settings,facts,prior,check,catalog):
        refs=[next(k for k,v in facts.items() if v.get('source')==src)
              for src in ('supply_breakdown','paired_state_deltas')]
        return dict(overview=dict(text='供给不足有反向记录。',refs=refs),
                    items=[dict(text='目标侧观察到供给不足，但配对帧另有反向记录。',refs=refs,
                                title='供给不足',priority='P2',reason='有反例',limit='不能判为退化')],
                    version_agent=dict(evidence_reads=[refs]))

    monkeypatch.setattr(operation_summary,'request_version_findings',version)
    result=operation_summary.synthesize_version([row],{'model':'stub'},lambda:None)
    issue,=result['finding_ir']['items']
    assert issue['priority']=='P2' and '反向记录' in issue['text']
    assert set(result['finding_ir']['supply_refs'])<set(issue['refs'])
    assert 'IPA 限频' in result['html'] and '不能判为退化' in result['html']


def test_overview_root_with_both_measurements_is_kept_in_body_once():
    row,_,_=comparison('guest')
    root=dict(kind='preanalysis_root',name='应用线程 I/O 阻塞',category='io_blocking',
              target=dict(affected='6 帧',recorded_impact='141.443 ms'),
              baseline=dict(affected='1 帧',recorded_impact='19.529 ms'))
    facts={'F1':root,'F2':dict(kind='measurement',metric='丢帧')}
    draft=dict(overview=dict(text='丢帧增加，应用线程出现 I/O 阻塞。',refs=['F2','F1']),
               items=[dict(text='丢帧增加。',refs=['F2'])])
    for _ in range(2):
        out=operation_summary._finish_operation(row,row['operation_evidence'],draft,facts,'first','v',{},None)
    revision=out['operation_evidence']['operation_summary']
    first,io=revision['items']
    assert first['refs']==['F2'] and io['refs']==['F1']
    assert 'I/O 阻塞' in io['text'] and '141.443 ms' in io['text'] and '19.529 ms' in io['text']
    assert revision['finding_ir']['items'][1]['refs']==['F1']


@pytest.mark.parametrize('platform',['aosp','harmony','host','guest'])
def test_final_agent_ranks_all_candidates_and_binds_intro_to_final_issue(monkeypatch,platform):
    from perfsage.vnext import summary_agent
    row,_,_=comparison(platform)
    groups={}
    collect_frame(groups,frame(1,platform))
    facts={'F1':operation_fact(next(iter(groups.values()))),
           'F2':dict(kind='preanalysis_root',name='应用线程 I/O 阻塞',category='io_blocking',
                     target=dict(affected='6 帧',recorded_impact='141.443 ms'),
                     baseline=dict(affected='1 帧',recorded_impact='19.529 ms')),
           'F3':dict(kind='measurement',metric='丢帧')}
    draft=dict(overview=dict(text='I/O 阻塞。',refs=['F2']),
               items=[dict(text='丢帧增加。',refs=['F3'],priority='P1')])
    async def edit(settings,prompt,payload,check,*,validate,**kwargs):
        issue,io,supply=payload['findings'].values()
        assert 'I/O' in io['text'] and 'IPA 限频' in supply['text']
        grades={'1':'P3','2':'P2','3':'P1'}
        lead=[dict(finding_id='3',text='目标侧存在 CPU 供给不足。')]
        with pytest.raises(ValueError,match='grade every'):
            validate(dict(priorities={'1':'P1'},overview=lead))
        with pytest.raises(ValueError,match='valid finding_id'):
            validate(dict(priorities=grades,overview=[dict(finding_id='4',text='越界。')]))
        with pytest.raises(ValueError,match='最高优先级'):
            validate(dict(priorities=grades,overview=[dict(finding_id='1',text='丢帧增加。')]))
        return validate(dict(priorities=grades,overview=lead))
    monkeypatch.setattr(summary_agent,'request_report_json',edit)
    out=operation_summary._finish_operation(row,row['operation_evidence'],draft,facts,'first','v',{},None,
                                            settings={'model':'fixture'},check=lambda:None)
    rev=out['operation_evidence']['operation_summary']
    assert [i['priority'] for i in rev['items']]==['P1','P2','P3']
    assert rev['overview']==dict(text='目标侧存在 CPU 供给不足。',refs=['F1'])
    assert rev['show_operation_overview']
    assert [i['refs'] for i in rev['finding_ir']['items']]==[['F1'],['F2'],['F3']]
    assert rev['items'][0]['sample_observations']


def test_version_review_requires_read_supply_in_a_ranked_issue(monkeypatch):
    import asyncio
    from perfsage.vnext import summary_agent

    groups={}
    collect_frame(groups,frame(1))
    facts={'F1':dict(operation_fact(next(iter(groups.values()))),operation='冷启动'),
           'F2':dict(kind='measurement',source='focus_distribution',metric='丢帧',
                     operation='冷启动',scope='operation',observation='目标丢帧增加。')}
    async def respond(settings,prompt,payload,check,*,validate,**kwargs):
        assert payload['catalog']['supply_refs']==['F1']
        item=dict(title='丢帧增加',priority='P1',reason='可比样本增加',limit='',
                  claim='measurement',text='丢帧增加。',refs=['F2'])
        answer=dict(overview='丢帧增加。',overview_refs=['F2'],items=[item],
                    _version_run=dict(evidence_reads=[['F1','F2']]))
        with pytest.raises(ValueError,match='已读供给量测'):
            validate(answer)
        answer['items'].append(dict(item,priority='P2',title='供给不足',text='目标侧供给不足。',refs=['F1']))
        return validate(answer)

    monkeypatch.setattr(summary_agent,'request_report_json',respond)
    result=asyncio.run(operation_summary.request_version_findings(
        {'model':'fixture'},facts,[],lambda:None,dict(supply_refs=['F1'])))
    assert [item['priority'] for item in result['items']]==['P1','P2']
    assert result['overview']['refs']==['F2']


def test_priority_failure_retains_previous_revision(monkeypatch):
    from perfsage.vnext import summary_agent
    async def edit(*args,**kwargs):
        raise ValueError('incomplete priorities')
    monkeypatch.setattr(summary_agent,'request_report_json',edit)
    row,_,_=comparison('guest')
    groups={}
    collect_frame(groups,frame(1))
    previous=dict(input_id='saved',overview=dict(text='上次结论。',refs=[]),items=[])
    evidence=dict(operation_summary=previous)
    draft=dict(overview=dict(text='本次。',refs=['F1']),items=[])
    out=operation_summary._finish_operation(row,evidence,draft,{'F1':operation_fact(next(iter(groups.values())))},
        'revised','new',{},None,settings={'model':'fixture'},check=lambda:None)
    rev=out['operation_evidence']['operation_summary']
    assert rev['input_id']=='saved' and not rev['items']
    assert rev['last_attempt']['reason_code']=='summary_priority_review_failed'


def test_mechanism_only_transfers_on_the_verified_pair():
    facts=dict(F1=dict(source='paired_state_deltas',target_frame='t',baseline_frame='b'),
               F2=dict(source='native_frame_difference',target_frame='t',baseline_frame='other',
                       explanation=dict(level=4,object='wrong')))
    summary=dict(items=[dict(title='运行增加',text='Running 增加',refs=['F1'])])
    preserve(summary,facts)
    item=summary['items'][0]
    assert item['attribution']['level']==2 and item['refs']==['F1']
    assert 'wrong' not in item['text']


def test_native_repetition_explains_increase_without_mean_slowdown(tmp_path):
    _,finding=pair(tmp_path,dict(duration=.100,work=[(1.003,1.033,'layout'),(1.039,1.069,'layout')]),
                   dict(duration=.060,work=[(1.003,1.033,'layout')]))
    proof=finding['comparison']['investigation']['attribution']['explanation']
    assert proof['level']==5 and proof['driver']=='increased_calls_without_mean_increase'
    assert (proof['calls'],proof['baseline_calls'])==(2,1)


def test_running_job_authorized_first_report_is_investigable(investigation):
    case=investigation
    with case['store'].db(write=True) as db:
        db.execute("UPDATE jobs SET status='running' WHERE id=?",(case['job'],))
    endpoint='/api/workbench/v1/jobs/'+case['job']+'/codrax-frame-investigation'
    target=dict(observation_id='observation-500',report_sha256=hashlib.sha256(case['report'].read_bytes()).hexdigest(),
                question='只核对该帧的供给不足。')
    rejected=case['client'].post(endpoint,json=dict(target,report_sha256='0'*64),headers=case['headers'])
    assert rejected.status_code==409 and not case['record'].exists()
    answer=case['client'].post(endpoint,json=target,headers=case['headers'])
    assert answer.status_code==200,answer.text
    assert answer.json()['observation_id']=='observation-500'


def test_supply_index_reread_uses_published_scope(reports):
    from test_report_index import saved_findings, backfill, ReportQuerySession, write_result
    app,_,_,project,job,_,_=reports
    store=app.state.store
    path=saved_findings(store,project,job)
    write_result(path,dict(overview={},findings=[frame(i) for i in range(40)]))
    with store.db(write=True) as db:
        db.execute("UPDATE artifacts SET sha256=? WHERE job_id=? AND name='analysis.json'",
                   (hashlib.sha256(path.read_bytes()).hexdigest(),job))
    backfill(store,job)
    query=ReportQuerySession(store,lambda *args:None)
    try:
        page=query.read(job,'供给不足',analysis=dict(section='supply'))
        excerpt,=page['excerpts']
        assert '40 帧有 IPA 限频记录' in excerpt['text']
        assert query.read(job,'复核',excerpt_id=excerpt['excerpt_id'])['excerpts']==[excerpt]
    finally:
        query.close()


def test_version_prioritizes_distinct_operations_and_keeps_application_scope():
    from perfsage.vnext.supply_breakdown import version_supply
    profiles={}
    for i,op in enumerate(('重启','容器','其他')):
        record=frame(i)
        supply=record['frame_card']['target']['frame_analysis']['supply']
        if op=='重启':
            supply.update(cluster_saved_ns=90_000_000,limit_saved_ns=0,frequency_total_saved_ns=2_000_000)
        collect_frame(profiles,record,operation=op)
    facts={op:dict(operation_fact(profile),operation=op) for op,profile in profiles.items()}
    sources={op:dict(app_name='B' if op=='其他' else 'A',test_scene_name='启动',atom_scene_operation=op)
             for op in facts}
    result=version_supply(facts,sources)
    assert result['refs']==['重启','容器']
    assert '优先查「重启」' in result['text'] and '限频损失主要集中在「容器」' in result['text']
    assert '其他' not in result['text'] and '2 帧出现' in result['text']


def test_supply_claim_has_readable_metric_and_same_scope_measurement():
    records={}
    collect_frame(records,frame(1),operation='a')
    fact=dict(operation_fact(records['a']),operation='a')
    draft=dict(overview='供给不足。',overview_refs=['F1'],
               items=[dict(text='目标侧出现 CPU 供给不足。',claim='measurement',refs=['F1'])])
    validated=operation_summary._validate(draft,{'F1':fact},version=True)
    assert not validated.get('validation_warning')


def test_busy_idle_dependency_and_bound_cap_do_not_share_scope():
    groups={}
    for i in range(5):
        row=frame(i)
        target=row['frame_card']['target']
        causes=target['analysis_results']
        ranking=[dict(cpu=7,threads=[dict(thread_id=100+i,thread_name=f'worker{i}',occupied_ns=(i+1)*1000000)])]
        causes[1]['investigation_detail']=dict(top_occupants_by_cpu=ranking,placements_truncated=True)
        if i==2:
            causes[1].update(root_cause_id='cpu_not_migrated_to_higher_capacity',
                             root_cause_scope='blocking_dependency')
        elif i==3:
            causes[1].update(root_cause_id='cpu_not_migrated_to_higher_capacity')
        part=target['frame_analysis']['participants'][0]['frequency_supply']
        part['limit_intervals']=[dict(limit_origin='ipa',domain_id=7,frequency_cap=2285000)]*2
        part['active_limit_intervals']=[dict(limit_origin='thermal',domain_id=4,frequency_cap=1400000)]
        collect_frame(groups,row,operation='case')
    group=groups['case']
    assert group['unknown_cluster']==1 and group['dependency_frames']==1
    assert group['related']=={'高算力核被占用':3,'未迁至可用高算力核':1}
    assert [o['thread_id'] for o in group['occupants']]==[104,101,100]
    assert group['caps']=={'IPA 调频域 7 上限 2285 MHz':5}
    copy=headline(group)
    assert 'worker4' in copy and 'TID 104' in copy and '5.000 ms' in copy
    assert '帧 2 的 TID 1' in copy and '可用却未迁入' in copy
    assert '空闲但线程未迁入' in copy and '1400 MHz' not in copy
    fact=operation_fact(group)
    draft=dict(overview=dict(text=fact['observation'],refs=['F1']),
               items=[dict(text='出现供给损失。',priority='P1',refs=['F1'])])
    preserve(draft,{'F1':fact})
    issue,=draft['items']
    assert issue['priority']=='P1' and '核簇损失为主' in issue['title']
    assert '未迁入' in issue['text'] and '均被占用' in issue['text']
    for term in ('worker4','TID 104','2285 MHz','5.000 ms'):
        assert term not in issue['text']
        assert term in ''.join(issue['sample_observations'])


@pytest.mark.parametrize('platform',['aosp','harmony','guest','host'])
@pytest.mark.parametrize('status',['normal','jank'])
def test_frame_work_is_operation_scoped_and_does_not_use_frame_duration(platform,status):
    from perfsage.vnext.operation_ledger import summary_pair_differences,issue_examples
    def metrics(tid,vsync,calls,cpu,io,cluster):
        audit=dict(thread_id=tid,root_cause_id='function_load',
                   function_detail=dict(name='measure',calls=calls,exclusive_running_ns=cpu))
        return dict(vsync_id=vsync,main_states_ns=dict(io=io),main_unknown_ns=0,
                    frame_analysis=dict(candidate_audit=[audit],supply=dict(compute_scale_basis='estimate',
                        coverage_ratio=1,compute_saved_ns=cluster,cluster_saved_ns=cluster)))
    base=dict(metrics(9,77,2,8_000_000,250_000,1_000_000),frame_status=status,
              observation_id='b',source_id='prior',thread_id=9,scope=dict(application_environment=platform))
    src={'prior':dict(side='baseline')}
    row=dict(side='target',thread_id=7,observation_id='t',scope=dict(application_environment=platform),
        frame_metrics=metrics(7,42,4,12_000_000,6_500_000,3_000_000),baseline=base,comparison=dict(matched=True),
        conclusions=[dict(root_cause_id=k,thread_role='main',thread_id=7,status='supported',
                          function='measure',root_group_ref='group-'+k) for k in ('io_blocking','function_load','cpu_supply')])
    pairs=list(summary_pair_differences(row,src))
    examples=issue_examples(pairs)
    fn=examples['group-function_load'][0]
    assert fn['target_frame']=='t' and fn['baseline_frame']=='b' and fn['baseline_status']==status
    assert '单次平均未增加' in fn['observation'] and '4.000 ms 到 3.000 ms' in fn['observation']
    assert '+6.250 ms' in examples['group-io_blocking'][0]['observation']
    assert '核簇 1.000 → 3.000 ms' in examples['cpu_supply'][0]['observation']
    assert not list(summary_pair_differences(dict(row,comparison=dict(matched=True,reference_only=True)),src))
    assert not list(summary_pair_differences(dict(row,comparison=dict(matched=True,reason='最低分兜底')),src))
    if platform=='guest':
        assert not list(summary_pair_differences(dict(row,baseline=dict(base,scope=dict(application_environment='host'))),src))
    base['frame_analysis']['candidate_audit'][0]['thread_id']=99
    base['frame_analysis']['supply'].pop('compute_saved_ns')
    base['main_states_ns']={}
    assert not issue_examples(summary_pair_differences(row,src))


@pytest.mark.parametrize('retained',[False,True])
def test_operation_editor_receives_internal_pair_before_ranking(monkeypatch,retained):
    from perfsage.vnext import summary_agent
    row,_,_=comparison('guest')
    sample=dict(target_frame='x',baseline_frame='y',target_vsync=11,baseline_vsync=22,baseline_status='jank',
                observation='目标 VSync 11 对基线 22（双方丢帧），主线程 I/O 等待从 1 ms 到 6 ms。')
    fact=dict(kind='preanalysis_root',category='io_blocking',pair_examples=[sample])
    draft=dict(overview=dict(text='等待变长。',refs=['F1']),
               items=[dict(text='I/O 等待增加。累计影响增加。',refs=['F1'])])
    async def rank(settings,prompt,inputs,check,*,validate,**kwargs):
        assert inputs['findings']['1']['text'].startswith('配对差异　'+sample['observation'])
        return validate(dict(priorities={'1':'P1'},overview=[dict(finding_id='1',text='主线程 I/O 等待增加。')]))
    monkeypatch.setattr(summary_agent,'request_report_json',rank)
    draft['draft_warning']='discarded outline'
    if retained:
        draft['retained_warnings']=['retained repair']
    out=operation_summary._finish_operation(row,row['operation_evidence'],draft,{'F1':fact},'first','id',
                                            dict(validation_warning='discarded outline'),None,
                                            settings={'model':'test'},check=lambda:None)
    rev=out['operation_evidence']['operation_summary']
    assert rev['items'][0]['priority']=='P1' and '基线 22' in rev['items'][0]['text']
    assert rev['finding_ir']['bindings']['F1']['fact']['pair_examples']==[sample]
    assert rev['last_attempt']['draft_validation_warning']=='discarded outline'
    assert rev.get('validation_warning')==('retained repair' if retained else None)


def test_point_totals_keep_counterexample_and_do_not_count_the_same_pair_twice():
    from perfsage.vnext.operation_ledger import issue_comparisons
    def sample(key,ns,calls):
        return dict(target_frame=key,baseline_frame='b'+key,
            issue_measurements=[dict(group='point',metric='主线程 draw 排他 CPU 时间',amounts=ns,calls=calls)])
    first=sample('a',[7_000_000,3_000_000],[7,3])
    pairs=[first,first,sample('b',[1_000_000,2_000_000],[1,2])]
    point=issue_comparisons(pairs)['point']
    assert point['pairs']==2 and point['call_delta']==3 and point['delta_ns']==3_000_000
    assert not point['mean_increased']
    group=dict(root_group_ref='point',title='绘制高负载',root_cause_id='function_load',
        statistics=dict(target_frames=3,target_ns=14_000_000,roots=[dict(function='draw')],
                        baseline_comparison=dict(target_frames=1,target_ns=3_000_000)))
    row=dict(operation_evidence=dict(preanalysis_statistics=[group],preanalysis_pair_differences=pairs))
    fact,=operation_summary._preanalysis_roots(row)
    assert '帧均负载增加 1.500 ms，帧均调用次数增加 1.5 次，目标涉及 3 帧、基线 1 帧' in fact['headline']
    assert '帧均调用次数目标 4.000 次，基线 2.500 次' in point['observation']


def test_count_only_removed_and_duration_only_survives_editor_and_version_audit(monkeypatch):
    from perfsage.vnext import summary_agent,attribution_review
    row,_,_=comparison('guest')
    group=dict(root_group_ref='point',title='绘制高负载',root_cause_id='function_load',
        statistics=dict(target_frames=3,target_ns=14_000_000,roots=[dict(function='draw')],
                        baseline_comparison=dict(target_frames=3,target_ns=3_000_000)))
    root,=operation_summary._preanalysis_roots(dict(operation_evidence=dict(preanalysis_statistics=[group])))
    facts=dict(F1=dict(kind='measurement',source='focus_distribution',metric='丢帧',scope='operation'),
               F2=root,F3=dict(kind='measurement',metric='主线程等待'))
    items=[dict(text=t,refs=[k],priority='P1') for k,t in zip(facts,['净增。','绘制。','主线程等待。'])]
    draft=dict(overview=dict(text='净增。',refs=['F1']),items=items)
    async def rank(settings,prompt,inputs,check,*,validate,**kwargs):
        assert len(inputs['findings'])==2
        assert inputs['findings']['2']['required_priority']=='P3'
        return validate(dict(priorities={'1':'P2','2':'P1'},overview=[dict(finding_id='1',text='主线程等待。')]))
    monkeypatch.setattr(summary_agent,'request_report_json',rank)
    out=operation_summary._finish_operation(row,row['operation_evidence'],draft,facts,'first','id',{},None,
        settings={'model':'test'},check=lambda:None)
    rev=out['operation_evidence']['operation_summary']
    assert [(i['priority'],i['refs']) for i in rev['items']]==[('P2',['F3']),('P3',['F2'])]
    decisions=[dict(issue=1),dict(issue=2)]
    version=dict(items=[dict(priority='P1',refs=['F2']),dict(priority='P2',refs=['F3'])],
                 version_agent=dict(audit=dict(dispositions=decisions)))
    attribution_review.apply_version_priorities(version,facts)
    assert version['items'][1]['priority']=='P3' and decisions==[dict(issue=2),dict(issue=1)]


@pytest.mark.parametrize('platform',['guest','host','aosp','harmony'])
def test_wait_title_does_not_borrow_baseline_peers(platform):
    from perfsage.vnext.operation_ledger import summary_pair_differences,issue_comparisons
    def cause(name,wait,tid):
        return dict(thread_id=tid,root_group_ref='w',root_cause_id='sleep_dependency',root_cause='主线程被'+name+'阻塞',
            saved_sleep_dependency=dict(waiting_site='main',blocker_name=name,blocker_tid=12,observed_wait_ns=wait,
                                        runnable_ns=wait-1000,mechanism='cpu_scheduling_delay'))
    scope=dict(application_environment=platform)
    base=dict(frame_status='jank',vsync_id=10,thread_id=1,source_id='s',scope=scope,observation_id='b',
              analysis_results=[cause('other',2_000_000,1)])
    row=dict(side='target',thread_id=2,frame_metrics=dict(vsync_id=11),scope=scope,observation_id='t',
             comparison=dict(matched=True),baseline=base,conclusions=[cause('worker',5_000_000,2)])
    def results():
        return issue_comparisons(summary_pair_differences(row,{'s':dict(side='baseline')}))
    wait=results()['w']
    assert '未确认同一依赖' in wait['wait_title'] and 'other' not in str(wait)
    base['analysis_results']=[cause('worker',2_000_000,1)]
    assert '增加 3.000 ms' in results()['w']['wait_title']
    row['comparison']['reference_only']=True
    assert not results()


def test_lock_title_names_wakers_only_from_the_representative_frame():
    from perfsage.vnext.operation_ledger import issue_comparisons
    def pair(key,ns,name):
        peer=dict(owner_source='wakeup_edge',thread_id=12,thread_name=name)
        wait=dict(kind='lock',group='g',lock=['art_runtime_lock','InternTable lock'],name='InternTable lock',
                  peers=[peer,peer],target_ns=ns,baseline_ns=1000,basis='同锁点',detail='CPU调度延迟')
        return dict(target_frame=key,baseline_frame='b'+key,target_vsync=12,baseline_vsync=10,wait_measurements=[wait])
    value=issue_comparisons([pair('x',5000,'smaller'),pair('y',8000,'worker')])['g']
    assert '疑似阻塞线程 worker（唤醒推断）' in value['wait_title'] and value['wait_title'].count('worker')==1
    assert 'smaller' not in value['wait_title'] and '持锁' not in value['wait_title']
    assert '不能确认持锁者' in value['observation']


def test_lock_probe_distinguishes_missing_incomplete_and_positive(monkeypatch):
    from perfsage.vnext import frame_followup
    from perfsage.vnext.operation_ledger import issue_comparisons
    group=['art_runtime_lock','InternTable lock']
    for complete,amount in [(False,None),(True,None),(False,677000),(True,677000)]:
        def probe(*args):
            return dict(complete=complete,locks=[dict(group=group,wait_ns=amount)] if amount else [])
        monkeypatch.setattr(frame_followup,'_inspect',probe)
        wait=dict(group='g',kind='lock',lock=group,name=group[1],target_ns=38_169_000,
                  detail='关联线程 Worker，CPU调度延迟',peers=[dict(owner_source='wakeup_edge')],probe=dict(layer='guest'))
        pairs=[dict(target_frame='t',baseline_frame='b',target_vsync=1,baseline_vsync=2,wait_measurements=[wait])]
        review=dict(reads=0)
        frame_followup.complete_lock_pairs(pairs,review,True,lambda:None,'app',1)
        fact=issue_comparisons(pairs)['g']
        assert '不能确认持锁者' in fact['observation'] and review['reads']==1
        assert ('37.492 ms' in fact['wait_title'])==bool(amount)
        assert ('基线未见' in fact['wait_title'])==(complete and not amount)
        assert ('覆盖不完整' in fact['observation'])==(not complete and bool(amount))


def test_supply_and_its_placement_share_one_published_finding():
    profile=dict(frames=1,incomplete=0,affected={'核簇损失':1},estimated_ns={'核簇损失':9000000},
                 comparable=1,cluster=9000000,frequency=0,related={'高算力核被占用':1})
    facts=dict(F1=operation_fact(profile),F2=dict(kind='preanalysis_root',
               category='cpu_higher_capacity_occupied',baseline=dict(affected='0 帧')))
    summary=dict(items=[dict(text='高算力核。',refs=['F1','F2']),dict(text='供给。',refs=['F1'])])
    preserve(summary,facts)
    item,=summary['items']
    assert item['refs']==['F1','F2'] and '1 帧高算力核被占用' in item['title']


def test_resume_uses_bound_baseline_scan_without_another_trace_read():
    from perfsage.vnext.frame_followup import complete_lock_pairs
    lock=['art_runtime_lock','Table lock']
    review=dict(reads=5,baseline_lock_checks=[dict(frame='b',complete=True,locks=[dict(group=lock,wait_ns=67)])])
    wait=dict(lock=lock,probe={'layer':'guest'})
    complete_lock_pairs([dict(baseline_frame='b',wait_measurements=[wait])],review,None,lambda:None,'app',1)
    assert wait['baseline_ns']==67 and review['reads']==5 and 'probe' not in wait


def test_version_metric_may_be_named_in_the_title_but_not_only_in_the_rationale():
    facts={'F1':dict(kind='measurement',operation='launch',metric='CPU调度延迟',difference='+1 ms')}
    item=dict(title='CPU 调度延迟单帧增加',text='目标多 1 ms。',claim='measurement',refs=['F1'])
    draft=dict(overview='等待增加。',overview_refs=['F1'],items=[item])
    result=operation_summary._validate(draft,facts,version=True)
    assert 'must name' not in (result.get('validation_warning') or '')
    item.update(title='等待增加',supporting_text='CPU 调度延迟')
    result=operation_summary._validate(draft,facts,version=True)
    assert 'must name' in result['validation_warning']


@pytest.mark.parametrize('platform',['aosp','guest','harmony','host'])
def test_saved_root_uses_same_marker_group_on_both_threads(monkeypatch,platform):
    from perfsage.vnext import operation_ledger as ledger, frame_followup as follow
    from perfsage.vnext.version_summary import _summary_causes
    name='inflate42'
    hypothesis=dict(status='supported',root_cause_id='function_load',function=name,function_detail=dict(name=name))
    cause,=_summary_causes([dict(root_cause='布局高负载',root_cause_id='function_load',thread_id=22,
                                impact_admission='admitted',state_hypothesis=hypothesis)])
    scope=dict(application_environment=platform)
    baseline=dict(source_id='b',thread_id=11,observation_id='prior',start_ns=100,end_ns=500,
                  vsync_id=45,frame_status='jank',scope=scope)
    row=dict(source_id='s',side='target',thread_id=22,observation_id='now',start_ns=300,end_ns=700,
             frame_metrics=dict(vsync_id=9),conclusions=[cause],comparison=dict(matched=True),scope=scope,baseline=baseline)
    def pending():
        return list(ledger.summary_pair_differences(row,{'b':dict(side='baseline')},point_followup=True))
    def scan(inputs,item,check,review,app):
        assert item['scan_functions']==[name] and item['layer']==platform
        assert (item['source_id'],item['thread_id'],item['start_ns']) in [('b',11,100),('s',22,300)]
        n=2 if item['thread_id']==22 else 0
        return dict(points={name:dict(scan_complete=True,observed_calls=n,exclusive_running_ns=n*100)})
    monkeypatch.setattr(follow,'_inspect',scan)
    review=dict(reads=0)
    for _ in range(2):
        pairs=pending()
        follow.complete_point_pairs(pairs,review,True,lambda:None,'app',3)
        assert 'point_probe' not in pairs[0]
        group=cause['root_group_ref']
        assert ledger.issue_comparisons(pairs)[group]['call_delta']==2
        assert '未记录同组调用' in ledger.issue_examples(pairs)[group][0]['observation']
    assert review['reads']==2
    review['point_checks'][1]['points'][name]['scan_complete']=False
    pairs=pending()
    follow.complete_point_pairs(pairs,review,True,lambda:None,'app',3)
    assert not ledger.issue_comparisons(pairs)
    pairs=pending()
    follow.complete_point_pairs(pairs,dict(reads=follow.TOOL_ALLOWANCE-1),True,lambda:None,'app',3)
    assert not ledger.issue_comparisons(pairs) and 'point_probe' not in pairs[0]
    baseline['scope']=dict(application_environment='other')
    assert not pending()
    baseline['scope']=scope
    row['comparison']['reference_only']=True
    assert not pending()


def test_mechanism_title_uses_contribution_not_root_count_and_version_keeps_scope():
    from perfsage.vnext.operation_ledger import issue_comparisons
    from perfsage.vnext.attribution_review import apply_comparisons,apply_version_priorities
    pair=dict(metric='IPC阻塞',function=None,state='sleep',target_frame='a',baseline_frame='b',
              target_ns=9_000_000,baseline_ns=3_000_000,delta_ns=6_000_000)
    other=dict(pair,target_frame='second',baseline_frame='paired')
    result=issue_comparisons([pair,pair,other,dict(pair,state='io')])
    measured=result['IPC阻塞',None,'sleep',False]
    fact=dict(kind='measurement',source='native_frame_difference',operation='demo',state='sleep',
              metric='IPC阻塞',target_vsync=4,baseline_vsync=3,target='9 ms',baseline='3 ms',
              difference='+6 ms',headline=measured['title'],pair_summary=measured)
    item=dict(refs=['a'],title='只有目标有问题',text='仅在目标出现阻塞。',priority='P2')
    draft=dict(items=[item])
    apply_comparisons(draft,{'a':fact})
    assert '2 对帧' in item['title'] and '12.000 ms' in item['title']
    assert '9 ms 对 3 ms' in item['text'] and '仅在目标' not in item['text']
    item.update(title='多次出现阻塞',refs=['a','b'])
    apply_version_priorities(draft,{'a':fact,'b':dict(fact,operation='other')},
                             sources={'demo':dict(test_scene_name='场景甲')})
    assert item['title']=='IPC阻塞贡献（双侧涉及帧数未核实）'
    cited=dict(fact,target_frame='a',baseline_frame='b')
    sources={name:dict(operation_evidence=dict(preanalysis_pair_differences=rows))
             for name,rows in [('demo',[pair,pair,other,dict(pair,state='io')]),('other',[pair])]}
    apply_version_priorities(draft,{'a':cited,'b':dict(cited,operation='other')},sources=sources)
    assert item['title']=='IPC阻塞，目标 3 帧等待增加，累计 18.000 ms（仅计正差）'


def test_version_totals_include_reverse_work_and_reject_mixed_metrics():
    from perfsage.vnext.summary_statistics import version_pair_totals
    a=dict(operation='a',pair_summary=dict(metric='主线程 lcom 负载',pairs=2,delta_ns=8000000,call_delta=20))
    b=dict(operation='b',pair_summary=dict(metric='主线程 lcom 负载',pairs=1,delta_ns=-3000000,call_delta=-4))
    assert version_pair_totals([a,a,b])==dict(metric='主线程 lcom 负载',pairs=3,delta_ns=5000000,calls=16,operations=2)
    assert version_pair_totals([a,dict(b,operation='a')]) is None
    b['pair_summary']['metric']='供给损失估算'
    assert version_pair_totals([a,b]) is None


def test_version_issue_uses_both_jank_populations_not_pair_counts():
    from html import unescape
    from perfsage.reporting import ReportRenderer
    from perfsage.vnext.attribution_review import apply_version_priorities
    from perfsage.vnext.finding_evidence import operation_key
    from perfsage.vnext.legacy_report_adapter import _assemble_report
    from perfsage.vnext.operation_summary import version_findings_html
    from perfsage.vnext.report_models import ReportTotals,GroupCases,FrameCauseSummary,ReportAccounting
    from perfsage.vnext.summary_statistics import root_group_ref
    group = root_group_ref(dict(root_cause_id='function_load',function='measure'))
    rows, facts, bindings = {}, {}, {}
    for op,target,delta in [('甲',5,128555000),('乙',6,158103000),('丙',5,93583000)]:
        stats=dict(target_frames=target,baseline_comparison=dict(target_frames=5))
        rows[op]=dict(test_scene_name='用例'+op,atom_scene_operation='未提供操作',
                      operation_statistics=dict(retained_statistics=[dict(root_group_ref=group,statistics=stats)]))
        facts[op]=dict(operation=op,kind='preanalysis_root',category='function_load',points=['measure'],
                       root_group_ref=group,name='测量高负载',pair_summary=dict(pairs=5,delta_ns=delta,metric='主线程 measure 负载'))
        bindings[op]=dict(operation_id=operation_key(rows[op]))
    facts['重复']=facts['乙']
    bindings['重复']=bindings['乙']
    item=dict(priority='P1',refs=['乙','甲','重复','丙'],case_count=3,title='甲增加 158.103 ms（5 对可比帧）',
              text='测量阶段',reason='有反向样本',limit='')
    ir=dict(items=[item],overview=dict(text='汇总'),bindings=bindings)
    apply_version_priorities(ir,facts,sources=rows)
    assert item['title']=='测量负载增加，帧均负载增加 25.349 ms，目标 16 帧，基线 15 帧，增加 1 次丢帧'
    html=version_findings_html(ir,list(rows.values()),facts)
    # The overview displays the iframe, even when the platform payload has newer titles.
    data=_assemble_report(result={},profile=dict(pages=['overview'],has_baseline=True),comparison_summary={},
        totals=ReportTotals(1,1,1,0),frames=[],group_cases=GroupCases([],{}),roots=FrameCauseSummary([],[]),accounting=ReportAccounting([]))
    data['overview']['agent_version_summary']=dict(status='succeeded',html=html)
    page=ReportRenderer().render(data)
    srcdoc=page.split('data-fit-version-summary',1)[1].split('srcdoc="',1)[1].split('"',1)[0]
    heading=unescape(srcdoc).split('</div>')[0]
    assert item['title'] in heading
    assert '排序依据' not in html and item['reason']=='有反向样本'
    assert '涉及 3 项操作' in heading
    for index,op in enumerate(rows):
        assert heading.count(f'row="{index}"')==1 and '用例'+op+'</a>' in heading
    lines=html.split('class="version-operations">')[1].split('</p>')[0].split('<br>')
    assert len(lines)==3
    assert '用例乙' in lines[0] and '31.621 ms' in lines[0]
    assert '用例甲' in lines[1] and '25.711 ms' in lines[1]
    assert '基线' not in version_findings_html(dict(ir,items=[dict(item,title='测量')]),list(rows.values()),facts,single=True)
    stats['baseline_comparison']['root_facts_complete']=False
    apply_version_priorities(ir,facts,sources=rows)
    assert '目标 16 帧，基线证据不全' in item['title']
    stats['baseline_comparison']['root_facts_complete']=True
    for row in rows.values():
        row['app_name']='reader'
    for ref,binding in bindings.items():
        binding['operation_id']=operation_key(rows[facts[ref]['operation']])
    for op,app in [('丁','reader'),('戊','other')]:
        rows[op]=dict(test_scene_name='用例'+op,atom_scene_operation='未提供操作',app_name=app,
                      operation_statistics=dict(retained_statistics=[dict(root_group_ref=group,
                          statistics=dict(target_frames=0,baseline_comparison=dict(target_frames=1)))]))
    ir['operation_context']={op:dict(operation_id=operation_key(row)) for op,row in rows.items()}
    apply_version_priorities(ir,facts,sources=rows)
    assert '3 项操作的帧均负载增加 25.349 ms，目标 16 帧，基线 16 帧，丢帧次数持平' in item['title']
    html=version_findings_html(ir,list(rows.values()),facts)
    assert '用例丁' not in html and '涉及 3 项操作' in html and 'version-operation-list' not in html
    assert '基线 16 帧' in html
    assert '用例戊' not in html and '丁' not in item['refs']


def test_version_issue_folds_operations_without_reordering_links_or_changing_scope():
    from perfsage.vnext.finding_evidence import operation_key
    from perfsage.vnext.summary_statistics import root_group_ref
    group=root_group_ref(dict(root_cause_id='function_load',function='measure'))
    rows, facts, context = [], {}, {}
    for name,target,base,delta in [('反向',1,6,-9),('轻微',5,1,3),('次要',7,2,7),('较慢',6,1,8),
                                   ('最慢',6,1,10),('缺测',99,None,50),('仅统计项',80,0,None),('只在基线',0,4,None)]:
        row=dict(test_scene_name=name,app_name='reader',operation_statistics=dict(retained_statistics=[
            dict(root_group_ref=group,statistics=dict(target_frames=target,baseline_comparison=dict(target_frames=base)))]))
        rows.append(row)
        context[name]=dict(operation_id=operation_key(row))
        if delta is not None:
            facts[name]=dict(operation=name,kind='preanalysis_root',root_group_ref=group,
                             pair_summary=dict(metric='负载',delta_ns=delta*1000000,pairs=1))
    item=dict(priority='P1',refs=list(facts),title='测量高负载',case_count=6,text='',reason='',limit='')
    ir=dict(items=[item],overview=dict(text=''),bindings=context,operation_context=context)
    html=operation_summary.version_findings_html(ir,rows,facts)
    header,table=html.split('</summary>',1)
    assert '涉及 7 项操作' in header and header.count('data-version-operation-row')==3
    assert header.index('最慢') < header.index('较慢') < header.index('次要')
    assert '只在基线' not in html and '仅统计项' in table and '反向' in table
    assert '<td>99</td><td>—</td><td>—</td>' in table
    for i,row in enumerate(rows[:-1]):
        assert table.count(f'data-version-operation-row="{i}"')==1
        assert row['test_scene_name']+'</a>' in table
    single=operation_summary.version_findings_html(ir,rows,facts,single=True)
    assert '涉及 6 项操作' in single and '基线帧数' not in single and '仅统计项' not in single
    assert single.index('反向') < single.index('轻微') < single.index('次要')


def test_version_final_order_uses_population_before_duration_and_remaps_audit():
    from perfsage.vnext.attribution_review import apply_version_priorities
    facts,groups,items,decisions={},{},[],[]
    for i,(label,target,base,ms) in enumerate([
            ('measure',16,15,380),('missing',90,None,999),('lock',5,2,37),
            ('traversal',11,3,43),('rare',4,1,2),('slow',4,1,9),('flat',2,2,200)],1):
        groups[label]=dict(root_group_ref=label,statistics=dict(target_frames=target,
            baseline_comparison=dict(target_frames=base)))
        facts[label]=dict(kind='preanalysis_root',operation='launch',name=label,root_group_ref=label,
                          pair_summary=dict(pairs=2,metric='主线程负载',delta_ns=ms*1000000))
        items.append(dict(priority='P3' if label=='traversal' else 'P2' if label=='slow' else 'P1',title=label,refs=[label]))
        decisions.append(dict(issue=i,refs=[label]))
    sources={'launch':dict(operation_statistics=dict(retained_statistics=list(groups.values())))}
    result=dict(items=items,version_agent=dict(audit=dict(dispositions=decisions)))
    for _ in range(2):
        apply_version_priorities(result,facts,sources=sources)
        assert [i['refs'][0] for i in result['items']]==['traversal','slow','rare','lock','measure','missing','flat']
        assert result['items'][0]['priority']=='P1'
        assert [i['priority'] for i in result['items']]==sorted(i['priority'] for i in result['items'])
        for d in decisions:
            assert result['items'][d['issue']-1]['refs']==d['refs']


@pytest.mark.parametrize('platform',['guest','host','aosp','harmony'])
def test_version_focus_checks_overlapping_physical_frames_per_operation(platform):
    from perfsage.vnext.attribution_review import version_focus
    from perfsage.vnext.finding_evidence import operation_key
    from perfsage.vnext.summary_statistics import SavedStatistics,root_group_ref
    stats=SavedStatistics()
    stats.set_baseline_scope(dict(baseline_count=1))
    a=dict(root_cause_id='io_blocking',root_cause='存储等待')
    b=dict(root_cause_id='cpu_supply',root_cause='供给不足')
    def add(side,n,causes,count=1):
        stats.add(dict(side=side,source_id=side,thread_id=1,start_ns=n,end_ns=n+1,
            observation_id=side+str(n),count=count,metric_kind='jank',scope=dict(application_environment=platform),
            frame_metrics=dict(vsync_id=15),conclusions=causes))
    add('target',1,[a,b])
    add('target',2,[a,b])
    add('target',3,[b],2)
    add('baseline',1,[a,b])
    groups=stats.display_groups(list(stats.roots))
    coverage=dict(common_executions=1,comparable_frame_count_delta=3,excluded_test_execution_frames=0)
    first=dict(test_scene_name='启动',target_count=4,baseline_count=1,operation_statistics=dict(
        comparison_coverage=coverage,retained_statistics=groups))
    second=dict(first,test_scene_name='滑动')
    facts=dict(A=dict(kind='preanalysis_root',root_group_ref=root_group_ref(a)),
               B=dict(source='supply_breakdown'),C=dict(source='supply_breakdown'))
    bindings={key:dict(operation_id=operation_key(second if key=='C' else first)) for key in facts}
    items=[dict(priority=grade,refs=refs,finding_id=str(i)) for i,(grade,refs) in enumerate([
        ('P1',['A','A']),('P2',['B']),('P2',['C']),('P3',['other']),('P3',['lead'])])]
    def focus(rows):
        ir=dict(overview=dict(refs=['lead']),items=items,bindings=bindings)
        version_focus(ir,rows,facts)
        return ir.get('version_focus')
    expected=dict(operation_delta=3,target=4,baseline=1,net=3)
    assert focus([first,second])==dict(occurrence_coverage={operation_key(r):expected for r in (first,second)},
                                       supplementary_ids=['3'])
    # A and B overlap on both sides. Summing deltas would give 4 instead of 3.
    coverage['comparable_frame_count_delta']=4
    first['target_count']=5
    assert not focus([first,second])
    coverage['comparable_frame_count_delta']=3
    first['target_count']=4
    facts['C']=facts['A']
    assert not focus([first,second])
    facts['C']=facts['B']
    assert not focus([dict(first,operation_evidence=dict(focus_questions=[dict(id='explicit')])),second])
    coverage['excluded_test_execution_frames']=1
    assert not focus([first,second])
    coverage['excluded_test_execution_frames']=0
    coverage['comparable_frame_count_delta']=0
    assert not focus([first,second])
    coverage['comparable_frame_count_delta']=3
    for group in groups:
        group.pop('jank_members')
    assert not focus([first,second])


def test_version_frame_means_outweigh_spread_totals_and_draft_priority():
    from perfsage.vnext.attribution_review import apply_version_priorities, version_priority_fact
    facts,items={},[]
    rows={k:dict(operation_statistics=dict(retained_statistics=[])) for k in ('a','b')}
    for name,counts,frames,ms,calls in [
            ('slow',[4,0],[6,2],[50,-2],[16,-4]),('fast',[2,2],[1,2],[15,6],[5,3]),
            ('tie',[3,1],[1,1],[8,6],[4,1])]:
        refs=[]
        for op,inc,n,d,c in zip(rows,counts,frames,ms,calls):
            rows[op]['operation_statistics']['retained_statistics'].append(dict(root_group_ref=name,
                statistics=dict(target_frames=inc+1,baseline_comparison=dict(target_frames=1))))
            refs.append(op+name)
            facts[op+name]=dict(operation=op,kind='preanalysis_root',name=name,points=[name],
                category='function_load',root_group_ref=name,pair_summary=dict(metric='主线程 '+name+' 负载',
                pairs=n,delta_ns=d*1_000_000,call_delta=c))
        items.append(dict(title=name,refs=refs+[refs[0]],priority='P1' if name=='slow' else 'P2'))
    review=dict(items=items)
    apply_version_priorities(review,facts,sources=rows)
    assert [item['refs'][0] for item in review['items']]==['atie','afast','aslow']
    assert '帧均负载增加 7.000 ms，帧均调用次数增加 2.667 次' in review['items'][1]['title']
    assert '帧均负载增加 6.000 ms，帧均调用次数增加 1.5 次' in review['items'][2]['title']
    projected=version_priority_fact(facts['bslow'])
    assert '帧均负载减少 1.000 ms，帧均调用次数减少 2 次' in projected['priority_basis']['frame_mean']['change']
    assert 'call_delta' not in projected['pair_summary'] and facts['bslow']['pair_summary']['call_delta']==-4


@pytest.mark.parametrize('platform',['guest','host','aosp','harmony'])
def test_operation_editor_sees_final_order_and_cannot_bury_larger_regression(monkeypatch,platform):
    from perfsage.vnext import summary_agent
    row,_,_=comparison(platform)
    stats=[]
    items=[]
    facts={}
    for ref,t,b,grade in [('F1',16,15,'P1'),('F2',1,0,'P2'),('F3',7,2,'P3')]:
        stats.append(dict(root_group_ref=ref,statistics=dict(target_frames=t,baseline_comparison=dict(target_frames=b))))
        facts[ref]=dict(kind='preanalysis_root',root_group_ref=ref,category='io_blocking',
                        headline=ref+' 等待',target=dict(affected=f'{t} 帧'),baseline=dict(affected=f'{b} 帧'))
        items.append(dict(text=ref+' 等待。',refs=[ref],priority=grade))
    row['operation_evidence']['preanalysis_statistics']=stats
    async def judge(settings,prompt,inputs,check,*,validate,**kwargs):
        assert inputs['issue_order']==['3','2','1']
        assert inputs['findings']['3']['population']==dict(target=7,baseline=2,delta_frames=5)
        return validate(dict(priorities={'1':'P1','2':'P2','3':'P1'},overview=[dict(finding_id='3',text='等待增加。')]))
    monkeypatch.setattr(summary_agent,'request_report_json',judge)
    draft=dict(items=items,overview=dict(text='等待。',refs=['F1']))
    result=operation_summary._finish_operation(row,row['operation_evidence'],draft,facts,'first','id',{},None,
        settings={'model':'test'},check=lambda:None)
    revision=result['operation_evidence']['operation_summary']
    assert [i['refs'][0] for i in revision['items']]==['F3','F2','F1']
    assert [i['refs'] for i in revision['items']]==[i['refs'] for i in revision['finding_ir']['items']]
    assert revision['overview']['refs']==['F3']


@pytest.mark.parametrize('platform',['guest','host','aosp','harmony'])
def test_version_wait_threads_use_saved_target_frames_and_separate_wakers(platform):
    from perfsage.vnext.finding_evidence import operation_key
    from perfsage.vnext.summary_statistics import SavedStatistics
    owner=dict(thread_id=11,thread_name='owner<A>',owner_source='contention_payload')
    peer=dict(thread_id=12,thread_name='same',owner_source='wakeup_edge')
    cause=dict(root_cause_id='art_runtime_lock',root_cause='运行时锁竞争',
               lock_peers=[owner,owner,peer,dict(peer,thread_id=13)])
    frame=dict(observation_id='one',side='target',thread_id=3,source_id='a',metric_kind='jank',
               start_ns=1,end_ns=8,scope=dict(application_environment=platform),
               frame_metrics=dict(vsync_id=7),conclusions=[cause])
    saved=SavedStatistics()
    saved.add(frame)
    saved.add(dict(frame,observation_id='duplicate'))
    saved.add(dict(frame,observation_id='unmatched',source_id='b',comparison=dict(matched=False)))
    saved.add(dict(frame,observation_id='excluded',source_id='c',count=0))
    saved.add(dict(frame,observation_id='baseline',side='baseline',
                   conclusions=[dict(cause,lock_peers=[dict(owner,thread_name='baseline-only')])]))
    group,=saved.display_groups(list(saved.roots))
    row=dict(test_scene_name='启动',operation_statistics=dict(retained_statistics=[group]))
    facts={'F':dict(kind='preanalysis_root',operation='launch',name='锁竞争',root_group_ref=group['root_group_ref'])}
    ir=dict(overview=dict(text=''),bindings={'F':dict(operation_id=operation_key(row))},
            items=[dict(priority='P1',case_count=1,refs=['F'],title='锁竞争',text='',reason='',limit='')])
    html=operation_summary.version_findings_html(ir,[row],facts)
    assert '覆盖目标 2 帧' in html and 'baseline-only' not in html
    assert 'owner&lt;A&gt;</strong>　持锁线程 · 影响 2 帧' in html
    assert 'same</strong>　唤醒关联线程 · 关联 2 帧' in html and '不能确认持锁者' in html
    assert html.count('TID 12, 13')==2 and html.count('TID 11')==2


def test_version_issue_shows_independent_peaks_and_counterexamples_outside_measured_delta():
    from perfsage.vnext.attribution_review import apply_comparisons
    from perfsage.vnext.finding_evidence import operation_key
    row=dict(test_scene_name='启动')
    sample=dict(target_frame='x',status='observed',scope='anchors',execution='1',headline='超出样本峰值',
                observation='VSync 3 负载超过基线峰值 9.140 ms。')
    fact=dict(operation='a',kind='preanalysis_root',pair_summary=dict(metric='负载',pairs=2,delta_ns=6000000),
              independent_samples=[sample,dict(sample,target_frame='y',headline='',observation='VSync 5 未超过基线峰值。')])
    missing=dict(sample,target_frame='z',status='unknown',headline='',observation='缺少可核实的独立回调样本。')
    fact['independent_samples'].append(missing)
    summary=dict(items=[dict(refs=['A'],text='观察')])
    apply_comparisons(summary,{'A':fact})
    notes=summary['items'][0]['sample_observations']
    assert len(notes)==2 and all('缺少' not in note for note in notes)
    item=dict(priority='P1',case_count=1,refs=['A','B'],title='遍历耗时增加 6 ms',text='3 对可比帧，配对差异',reason='',limit='')
    ir=dict(overview=dict(text='基线未丢帧的配对帧上，目标较慢。'),items=[item],
            bindings={r:dict(operation_id=operation_key(row)) for r in item['refs']})
    operation_summary._display_load(ir)
    html=operation_summary.version_findings_html(ir,[row],{'A':fact,'B':fact})
    assert '配对' not in html and '可比帧' not in html
    assert '1 帧超过各自基线样本峰值 · 查看 2 帧详情' in html
    assert html.count('9.140 ms')==1 and '未超过基线峰值' in html and '15.140 ms' not in html
    assert missing['observation'] not in html
    fact['independent_samples']=[missing]
    assert 'independent-evidence' not in operation_summary.version_findings_html(ir,[row],{'A':fact,'B':fact})


def test_saved_lock_marker_tid_and_waker_investigation_are_distinct():
    from perfsage.vnext.version_summary import _summary_causes
    from perfsage.vnext.summary_framewise import wait_threads_html
    from perfsage.vnext.summary_statistics import SavedStatistics
    chain=dict(thread_id=2906,owner_source='wakeup_edge',root_cause=dict(status='supported',
        mechanism='cpu_scheduling_delay',root_cause_display=dict(title='CPU调度延迟'),
        priority_detail=dict(runnable_observations=dict(measured_runnable_ns=16030000))))
    cause=dict(root_cause_id='art_runtime_lock',root_cause='ART 锁竞争',blocking_chain=[chain],
               lock_owners=[dict(thread_id=2906,thread_name='worker',owner_source='wakeup_edge',owner_tid_raw=2342)])
    saved=SavedStatistics()
    saved.add(dict(side='target',observation_id='a',metric_kind='jank',scope=dict(application_environment='guest'),
                   conclusions=_summary_causes([cause])))
    group,=saved.display_groups(list(saved.roots))
    html=wait_threads_html([(0,'app','',group['wait_threads'])])
    assert '原始 owner TID 2342' in html and '宿主唤醒 TID 2906' in html and 'Runnable 16.030 ms' in html
    assert '持锁线程' not in html and '唤醒关联线程' in html


def test_version_issue_keeps_zero_and_reverse_counts_separate_from_pair_deltas():
    from perfsage.vnext.summary_statistics import version_issue_counts,version_issue_total,root_group_ref
    group=root_group_ref(dict(root_cause_id='cpu_supply'))
    facts=[dict(source='supply_breakdown',operation=k) for k in ('a','b')]
    sources={k:dict(operation_statistics=dict(retained_statistics=[dict(root_group_ref=group,
                 statistics=dict(target_frames=n,baseline_comparison=dict(target_frames=m)))]))
             for k,n,m in [('a',1,0),('b',0,2)]}
    counts=version_issue_counts(facts,sources)
    assert version_issue_total(counts)=='目标 1 帧，基线 2 帧，净减 1 帧'
    assert version_issue_total(dict(counts,b=(1,2))).endswith('持平')
    assert not version_issue_counts([*facts,dict(operation='a',root_group_ref='other')],sources)
    assert not version_issue_counts([*facts,dict(operation='c',kind='measurement')],sources)


def test_supply_pair_net_includes_counterexamples_and_deduplicates():
    from perfsage.vnext.operation_ledger import issue_comparisons
    groups={}
    collect_frame(groups,frame(1))
    def sample(key,amounts):
        return dict(target_frame=key,baseline_frame='b'+key,
                    issue_measurements=[dict(group='cpu_supply',metric='估算',amounts=amounts)])
    positive=sample('a',[9_000_000,3_000_000])
    measured=issue_comparisons([positive,positive,sample('b',[2_000_000,4_000_000])])
    fact=operation_fact(next(iter(groups.values())),comparison=measured['cpu_supply'])
    assert '2 对帧估算损失较基线累计增加 4.000 ms' in fact['headline']
    assert '反向' in fact['pair_summary']['observation']


@pytest.mark.parametrize('category',['function_load','sparse_blocker_running','ipc_wait','java_monitor'])
def test_unpaired_target_observation_stays_in_statistics_without_regression_grade(category):
    from perfsage.vnext.attribution_review import apply_comparisons
    fact=dict(kind='preanalysis_root',category=category,target=dict(affected='1 帧',recorded_impact='19 ms'),
              baseline=dict(affected='0 帧'))
    draft=dict(overview=dict(refs=['a']),items=[dict(title='单帧高负载',refs=['a'],priority='P1')])
    assert apply_comparisons(draft,{'a':fact})
    assert not draft['items'] and '同口径' in draft['overview']['text']
    assert fact['target']['recorded_impact']=='19 ms'


def test_point_group_title_does_not_assign_main_thread_measurement_to_peer():
    group=dict(root_group_ref='p',title='draw高负载；应用被同步线程阻塞，draw高负载',
               root_cause_id='function_load',statistics=dict(target_frames=3,roots=[dict(function='draw')],
               baseline_comparison=dict(target_frames=1)))
    row=dict(operation_evidence=dict(preanalysis_statistics=[group]))
    fact,=operation_summary._preanalysis_roots(row,{'p':dict(pairs=1,delta_ns=3_000_000)})
    assert '主线程 draw' in fact['headline'] and '同步线程' not in fact['headline']
    assert '帧均负载增加 3.000 ms' in fact['headline'] and '目标涉及 3 帧' in fact['headline']


def test_rank_once_per_measured_point_and_retain_strongest_observed_wait():
    row,_,_=comparison('guest')
    point=dict(kind='preanalysis_root',category='function_load',points=['draw'],name='绘制',
               target=dict(affected='2 帧'),baseline=dict(affected='1 帧'),
               headline='主线程 draw 排他 CPU 增加 6 ms',
               pair_summary=dict(delta_ns=6_000_000,pairs=1,observation='累计增加 6 ms'),
               pair_examples=[dict(target_frame='a',baseline_frame='b',target_vsync=13,observation='目标 13 对基线 21。')])
    native=dict(kind='measurement',source='native_frame_difference',target_frame='a',baseline_frame='b',
                target_vsync=13,baseline_vsync=21,metric='绘制负载',function='draw',state='running',difference='+4 ms',
                target='8 ms',baseline='4 ms',headline='绘制贡献增加 4 ms',pair_summary=dict(observation='增加 4 ms。'))
    wait=dict(native,metric='IPC等待',function=None,state='sleep',headline='IPC 等待增加 4 ms')
    control=dict(kind='preanalysis_root',category='sleep_dependency',recorded_impact_delta='-8 ms',headline='等待减少')
    facts={'F1':point,'F2':native,'F3':wait,'F4':control,'F5':dict(wait,baseline='0 ms',difference='+8 ms')}
    draft=dict(overview=dict(text='绘制增加。',refs=['F1']),
        items=[dict(text='已记录。',refs=[r],claim='measurement') for r in ('F1','F2','F4')])
    out=operation_summary._finish_operation(row,row['operation_evidence'],draft,facts,'first','id',{},None)
    items=out['operation_evidence']['operation_summary']['items']
    assert [item['refs'] for item in items]==[['F1'],['F3']]


def test_one_paired_supply_grade_even_when_writer_includes_unrelated_counts():
    groups={}
    collect_frame(groups,frame(1))
    profile=next(iter(groups.values()))
    facts=dict(F1=operation_fact(profile,comparison=dict(pairs=1,delta_ns=4_000_000,observation='差 4 ms')),
               F2=dict(kind='preanalysis_root',category='function_load',baseline=dict(affected='1 帧')))
    summary=dict(items=[dict(text='供给。',refs=['F1','F2']),dict(text='另一供给。',refs=['F1'])])
    preserve(summary,facts)
    item,=summary['items']
    assert item['refs']==['F1'] and '核簇损失' in item['title']


def test_version_dependency_wait_is_not_the_schedule_delta():
    from perfsage.vnext.attribution_review import apply_version_priorities
    facts=dict(a=dict(operation='open',headline='等待工作线程 63 ms，基线未确认同一依赖',
                      pair_summary=dict(wait_title='等待工作线程')),
               b=dict(operation='open',source='native_frame_difference',state='runnable',
                      headline='调度延迟涉及 2 帧，累计增加 5 ms（仅计正差）'))
    item=dict(priority='P2',title='调度延迟增加，等待工作线程 63 ms',refs=['a','b'],
              text='等待工作线程 63 ms，基线未确认同一依赖。')
    apply_version_priorities(dict(items=[item]),facts,sources={'open':dict(test_scene_name='打开')})
    assert item['title']==facts['b']['headline']
    assert '63 ms' in item['text'] and item['refs']==['a','b']
