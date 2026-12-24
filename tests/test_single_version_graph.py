"""Single-version publication using the production graph with local model replies."""
import json
from types import SimpleNamespace

import pytest

from perfsage.vnext import operation_summary, single_version_summary, summary_agent, version_graph
from perfsage.vnext.finding_evidence import bind_findings, operation_key, resolve_source
from perfsage.vnext.version_pages import scoped_catalog


def test_auto_top_operations_reach_model_even_when_frame_plan_displaces_them(tmp_path, monkeypatch):
    from perfsage.vnext import run_publication, summary_publication
    from perfsage.vnext.frame_card_records import SCHEMA
    from perfsage.vnext.operation_count_projection import operation_comparison
    from perfsage.vnext.run_pipeline import AnalysisContext
    from test_operation_agent_summary import Records

    config=dict(frame_platform='auto',report_summary_scope='version',analysis_intensity='medium',
                workbench_agent_policy='version-goal/14')
    model=dict(enabled=True,endpoints=[dict(id='fixture',model='test',url='https://offline.invalid')])
    context=AnalysisContext(tmp_path,dict(run_id='run',config=config,sources=[]),config,1,'native','fp',None,0,
                            summary_model=model)
    reports={}
    rows=[]
    for platform in ('harmony','guest'):
        records=[r for r in Records(list(range(10,0,-1))).rows if r['side']=='target']
        for row in records:
            row['observation_id']=platform+row['observation_id']
            row['scope'].update(report_platform=platform,application=platform)
        total=sum(r['count'] for r in records)
        reports[platform]=dict(overview=dict(operation_comparison=operation_comparison(records,total,0),
                                             version_comparison=dict(target_frame_count=total)))
        rows.extend(records)
    result=dict(frame_card_schema=SCHEMA,report_layout=dict(has_baseline=False),platform_reports=reports,
                analysis_fingerprint='fp')
    async def respond(settings,prompt,packet,check,**kwargs):
        if isinstance(packet,dict) and packet.get('scope')=='workbench_focus':
            return dict(priorities=[dict(index=i,check='bottleneck') for i in range(6,11)])
        if isinstance(packet,dict) and packet.get('scope')=='single_operation':
            return dict(overview=dict(text='本操作尚缺少量测。',refs=['F1']),items=[])
    monkeypatch.setattr(summary_agent,'request_operation_json',respond)
    monkeypatch.setattr(summary_publication.SummaryPublication,'refresh',lambda *a,**k:None)
    monkeypatch.setattr(run_publication,'persist_analysis',lambda context,validated,**kwargs:validated.result)
    published=run_publication._publish_platform_reports(context,result,rows,lambda:False)
    for platform,report in published['platform_reports'].items():
        overview=report['overview']
        operations=overview['operation_comparison']['rows']
        assert overview['main_agent']['selected']==[operation_key(r) for r in operations[5:]]
        assert all(r['app_name']==platform for r in operations)
        for row in operations[:5]:
            revision=row['operation_evidence']['operation_summary']
            assert revision['last_attempt']['status']=='succeeded',revision
            assert revision['phase']=='first'


@pytest.mark.parametrize('version',[False,True])
def test_cited_vsync_is_not_an_affected_frame_count(version):
    facts=[dict(kind='preanalysis',observation='代表帧 Vsync ID 1689 · 界面测量')]
    check=operation_summary.unbound_quantities
    assert not check('VSync 1689 帧存在等待',facts,version=version)
    assert check('VSync 1689 帧共影响 1689 帧',facts,version=version)=={('1689','帧')}
    assert check('VSync 1688 帧存在等待',facts,version=version)=={('1688','帧')}
    assert check('VSync 1689 ms，影响 2 帧',facts,version=version)=={('1689','ms'),('2','帧')}


def test_common_impact_order_and_baseline_badge():
    from perfsage.vnext.attribution_review import impact_headlines
    items=[dict(priority=p,title=str(i)) for i,p in enumerate(('P1','P2','P3'))]
    measurements=[(1,90),(2,20),(2,30)]
    roots=[dict(kind='preanalysis_root',operation='首页',root_group_ref=str(i),
                target=dict(affected=f'{count} 帧',recorded_impact=f'{ms} ms'))
           for i,(count,ms) in enumerate(measurements)]
    single=impact_headlines(items,[[r,r] for r in roots],single=True)
    pairs=[[dict(scope='issue_comparison',positive_frames=count,target_us=ms*1000+1,
                 baseline_us=1,delta_us=ms*1000)] for count,ms in measurements]
    paired=impact_headlines(items,pairs,single=False)
    assert list(single)==list(paired)==[2,1,0]
    assert single[2]['impact_scope']=='，影响15.000ms，2次丢帧'
    assert single[2]['priority']==paired[2]['priority']=='P1' and items[2]['priority']=='P3'
    assert all('new_issue' not in fields for fields in single.values())
    pairs[0][0].update(baseline_us=0,target_us=90000)
    paired=impact_headlines(items,pairs,single=False)
    assert list(paired)==[2,1,0] and paired[0]['new_issue']
    assert not impact_headlines(items,[roots,[dict(kind='representative_frame')]],single=True)


def test_partial_impact_is_not_zero_or_a_reason_to_promote_a_minor_finding():
    from perfsage.vnext.attribution_review import impact_headlines
    items=[dict(priority='P1'),dict(priority='P3')]
    small=dict(kind='preanalysis_root',target=dict(affected='4 帧',recorded_impact='0.200 ms'))
    major=dict(kind='preanalysis_root',target=dict(affected='4 帧',recorded_impact='60 ms',partial_impact=True))
    display=impact_headlines(items,[[small],[major]],single=True)
    assert list(display)==[1,0] and display[1]['priority']=='P1'
    assert '部分时长未量化' in display[1]['impact_scope']


def test_version_priority_and_review_positions_follow_visible_impact():
    from perfsage.vnext.attribution_review import apply_version_priorities
    facts={'small':dict(scope='issue_comparison',positive_frames=10,displayed_count=1,delta_us=500,
                        baseline_us=0,target_us=500),
           'major':dict(scope='issue_comparison',positive_frames=4,delta_us=39000,
                        baseline_us=10000,target_us=49000)}
    audit=[dict(issue=1),dict(issue=2),dict(issue=0)]
    summary=dict(items=[dict(priority='P1',refs=['small']),dict(priority='P3',refs=['major'])],
                 version_agent=dict(audit=dict(dispositions=audit)))
    apply_version_priorities(summary,facts)
    assert [(item['refs'][0],item['priority']) for item in summary['items']]==[('major','P1'),('small','P3')]
    assert [d['issue'] for d in audit]==[2,1,0]
    facts['other']=dict(scope='paired_frame')
    summary['items'].append(dict(priority='P2',refs=['other']))
    apply_version_priorities(summary,facts)
    assert [item['refs'][0] for item in summary['items']]==['major','other','small']


@pytest.mark.parametrize('platform',['harmony','aosp','guest','host'])
def test_operation_links_resolve_only_cited_visible_cards_in_scope(platform):
    from perfsage.vnext.report import OperationFrameLinks
    from perfsage.vnext.summary_statistics import root_group_ref
    row=dict(app_name='app',test_scene_name='case',atom_scene_operation='slide')
    cause=dict(root_cause_id='function_load',function='layout')
    items=[dict(refs=[key],text=key) for key in ('pair','root','stage','missing')]
    facts=dict(pair=dict(scope='issue_comparison',affected=['hidden','reference','wrong','good'],
                         displayed_frames=['reference','wrong','good']),
               root=dict(kind='preanalysis_root',root_group_ref=root_group_ref(cause)),
               stage=dict(scope='comparable_stage'),missing=dict(target_frame='absent'))
    links=OperationFrameLinks()
    links.request(row,dict(items=items,finding_ir=dict(bindings={k:dict(fact=v) for k,v in facts.items()})),
                  dict(target_frames=[dict(observation_id='wrong',baseline=999)]))
    for key in ('hidden','reference','wrong','good','absent'):
        card=dict(row,frame_key=key,target=dict(platform=platform,vsync_id=8,analysis_results=[cause]),
                  baseline=dict(vsync_id=9),baseline_match=dict(matched=True,reference_only=key=='reference'),
                  ledger_heads=dict(single_keys=[['load','main','layout']] if key=='good' else []))
        if key=='absent':
            card['atom_scene_operation']='other'
        links.observe(card)
    assert [item['frame_link']['observation_id'] for item in items[:2]]==['good','good']
    assert items[2]['stage_observation'] and 'frame_link' not in items[2]
    assert 'frame_link' not in items[3]


def test_single_impact_keeps_counts_without_turning_partial_duration_into_a_mean():
    from perfsage.vnext.attribution_review import impact_headlines
    root=dict(kind='preanalysis_root',root_group_ref='layout',operation='首页',
              target=dict(affected='2 帧',recorded_impact='12 ms',partial_impact=True))
    other=dict(root,operation='详情',target=dict(affected='1 帧'))
    display=impact_headlines([dict(title='布局，涉及 2 帧'),dict(title='详情布局')],
                             [[root,other],[other]],single=True)
    assert display[0]['title']=='布局'
    assert display[0]['impact_scope']=='，已知影响12.000ms，部分时长未量化，3次丢帧'
    assert display[1]['impact_scope']=='，影响时长未量化，1次丢帧'
    assert all('impact_comparison' not in fields for fields in display.values())


def test_single_supply_keeps_reviewed_draft_and_uses_group_impact(monkeypatch):
    from perfsage.vnext import report
    from perfsage.reporting import ReportRenderer
    from perfsage.vnext.supply_breakdown import operation_fact

    def unexpected(*args,**kwargs):
        pytest.fail('single-version findings already have a graph review')
    monkeypatch.setattr(operation_summary,'_edit_grouped_findings',unexpected)
    profile=dict(frames=2,affected={},estimated_ns={},related={})
    facts=dict(F1=operation_fact(profile),F2=dict(kind='preanalysis_root',name='供给不足',
               category='cpu_supply',root_group_ref='supply',target=dict(affected='2 帧',recorded_impact='19.088 ms')))
    draft=dict(overview=dict(text='供给不足。',refs=['F1']),operation_story=dict(mode='single',layout='core'),
               items=[dict(title='供给不足',text='估算损失。',priority='P1',refs=['F1'],claim='measurement')])
    row=operation_summary._finish_operation(dict(target_count=2),{},draft,facts,'first','new',{},None,
                                            settings={'model':'fixture'},check=lambda:None,has_baseline=False)
    revision=row['operation_evidence']['operation_summary']
    assert revision['last_attempt']['status']=='succeeded' and revision['items'][0]['refs']==['F1','F2']
    monkeypatch.setattr(ReportRenderer,'chunks',lambda self,data,**kwargs:iter([data]))
    data=dict(report_layout=dict(has_baseline=False),overview=dict(operation_comparison=dict(rows=[row])))
    projected,=report._render_projected(data,{},None)
    shown=projected['overview']['operation_comparison']['rows'][0]['operation_evidence']['operation_summary']
    assert shown['items'][0]['impact_scope']=='，估算影响9.544ms，2次丢帧'
    assert 'impact_scope' not in revision['items'][0]


@pytest.mark.parametrize('platform',['openharmony','aosp','guest','host'])
def test_single_graph_reviews_latest_findings_across_operations(monkeypatch,platform):
    rows=[]
    for name in ('进入首页','展开卡片'):
        row=dict(app_name='reader',test_scene_name=name,atom_scene_operation=name,
                 target_count=2,baseline_count=0)
        fact=dict(kind='preanalysis_root',platform=platform,name='布局负载',category='function_load',
                  root_group_ref='layout',points=['layout'],target=dict(affected='2 帧',recorded_impact='30.000 ms'))
        item=dict(text='布局负载涉及 2 帧。',claim='mechanism',priority='P2',refs=['F1'])
        revision=dict(input_id='revision-'+name,overview=dict(text='布局负载',refs=['F1']),items=[item])
        revision['finding_ir']=bind_findings(revision,{'F1':fact},revision['input_id'],operation_id=operation_key(row))
        row['operation_evidence']=dict(operation_summary=revision)
        rows.append(row)

    async def offline(settings,prompt,evidence,check,**kwargs):
        catalog=evidence['catalog']
        assert catalog['single_version'] and 'execution_account' not in catalog
        assert all('baseline_frames' not in info for info in catalog['operations'].values())
        assert scoped_catalog(catalog,['展开卡片'])['single_version']
        async def respond(bound,turns):
            data=json.loads(turns[-1].content)
            assert '单版本' in turns[0].content and '净增' not in turns[0].content
            if 'draft' in data:
                assert list(data['checklist'])==['D1','D2']
                assert "['D1', 'D2']" in turns[0].content
                draft=data['draft']
                draft['items'][0]['priority']='P1'
                keys=['D1'] if platform=='guest' else list(data['checklist'])
                answer=dict(revised=draft,decisions=[[k,1,'同口径布局负载'] for k in keys])
            elif 'final' in data:
                assert platform=='guest' and list(data['checklist'])==['D2']
                assert "['D2']" in turns[0].content
                answer=dict(decisions=[['D2',1,'同口径布局负载']])
            elif 'facts' in data:
                assert {f['platform'] for f in data['facts'].values()}=={platform}
                answer=dict(overview='首页和卡片均观察到布局负载。',overview_refs=['F1','F2'],
                    items=[dict(priority='P2',title='布局负载',text='进入首页布局累计 30 ms。',
                        claim='mechanism',reason='在两项操作复现',limit='未确认共同原因',refs=['F1','F2'])])
            else:
                answer=dict(groups=[dict(question='布局负载是否重复出现',refs=['F1','F2'])])
            return SimpleNamespace(content=json.dumps(answer),response_metadata={})
        return await version_graph.investigate(SimpleNamespace(model_name='test',bind=lambda **kw:None),
                                               prompt,evidence,respond,check)
    monkeypatch.setattr(summary_agent,'request_operation_json',offline)
    result=operation_summary.synthesize_version(rows,{'offline':True},lambda:None,single=True)
    assert not result.get('validation_warning'),result
    agent=result['version_agent']
    assert agent['framework']=='langgraph' and agent['model_turns']==(4 if platform=='guest' else 3) and agent['audit']['revised']
    assert result['finding_ir']['items'][0]['priority']=='P1'
    assert len(agent['audit']['dispositions'])==2 and not agent['audit']['unresolved']
    assert result['delivery']['included_operation_findings']==result['delivery']['reviewed_findings']==2
    received={item['operation_id']:item for item in result['finding_ir']['operation_findings']}
    heading,details=result['html'].split('<details>',1)
    assert '布局负载，影响15.000ms，4次丢帧' in heading and '新增' not in heading
    for index,name in enumerate(('进入首页','展开卡片')):
        link=f'data-version-operation-row="{index}"'
        assert heading.count(link)==1 and name+'</a>' in heading
        assert details.count(link)==1
    assert '基线' not in heading
    for row in rows:
        revision=row['operation_evidence']['operation_summary']
        finding=received[operation_key(row)]
        assert finding['input_id']==revision['input_id']
        assert finding['finding_id']==revision['finding_ir']['items'][0]['finding_id']
        assert finding['text']==revision['items'][0]['text']
        source=next(b for b in result['finding_ir']['bindings'].values() if b['operation_id']==operation_key(row))
        assert resolve_source(row,source)['platform']==platform
        row['operation_evidence']['operation_summary']['input_id']='replaced'
        assert resolve_source(row,source) is None


def test_single_version_graph_failure_keeps_native_details_and_goal_open(tmp_path,monkeypatch):
    from test_workbench_main_agent import task
    from perfsage.vnext import operation_agent_summary as ops
    context,result,_=task(tmp_path,monkeypatch,single=True)
    context.manifest['config']['workbench_agent_policy']='version-goal/8'
    def failed(rows,settings,check,*,single,problem_groups,problem_index):
        assert single
        assert problem_groups is None
        return dict(html='',reason='model_failed',error=dict(type='TimeoutError'))
    monkeypatch.setattr(operation_summary,'synthesize_version',failed)
    overview=ops.add_summaries(context,result)['overview']
    version=overview['agent_version_summary']
    assert version['schema']==single_version_summary.SCHEMA and '帧丢帧' in version['html']
    assert version['synthesis_error']['type']=='TimeoutError' and 'version_agent' not in version
    main=overview['main_agent']
    assert main['final'] and main['completion']=='open'
    assert 'version_fallback' in {item['goal'] for item in main['review']['open_goals']}


def test_single_version_fallback_publishes_only_bound_operation_findings(tmp_path,monkeypatch):
    from test_workbench_main_agent import task
    from perfsage.vnext import operation_agent_summary as ops

    context,result,_=task(tmp_path,monkeypatch,single=True)
    context.manifest['config']['workbench_agent_policy']='version-goal/8'
    monkeypatch.setattr(operation_summary,'synthesize_version',
                        lambda *args,**kwargs:dict(html='',reason='model_failed',error=dict(type='TimeoutError')))
    result=ops.add_summaries(context,result)
    rows=result['overview']['operation_comparison']['rows']
    for index,row in enumerate(rows[:2]):
        fact=dict(kind='preanalysis_root',name='布局负载',target=dict(affected='2 帧',recorded_impact='30 ms'))
        item=dict(title='布局负载',text=f'布局负载涉及 2 帧，样本 {index}。',claim='mechanism',priority='P2',refs=['F1'])
        revision=dict(input_id=str(index),overview=dict(text='布局负载',refs=['F1']),items=[item])
        revision['finding_ir']=bind_findings(revision,{'F1':fact},str(index),operation_id=operation_key(row))
        row['operation_evidence']=dict(operation_summary=revision)
    rows[1]['operation_evidence']['operation_summary']['input_id']='stale'
    version=single_version_summary.finalize_version(context,result,lambda:None)['overview']['agent_version_summary']
    assert version['generation_mode']=='deterministic_published_operation_findings'
    assert version['synthesis_status']=='partial' and version['editor_receipt']['status']=='deterministic_fallback'
    assert '版本归纳未完成' not in version['html']
    assert '样本 0' in version['html'] and '样本 1' not in version['html']
    assert '布局负载，影响15.000ms，2次丢帧' in version['html']
    assert '基线' not in version['html'] and 'single-version-themes' not in version['html']
    assert [source['input_id'] for source in version['operation_citations']]==['0']
