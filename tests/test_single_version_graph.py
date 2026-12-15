"""Single-version publication using the production graph with local model replies."""
import json
from types import SimpleNamespace

import pytest

from perfsage.vnext import operation_summary, single_version_summary, summary_agent, version_graph
from perfsage.vnext.finding_evidence import bind_findings, operation_key, resolve_source
from perfsage.vnext.version_pages import scoped_catalog


@pytest.mark.parametrize('platform',['openharmony','aosp','guest','host'])
def test_single_graph_reviews_latest_findings_across_operations(monkeypatch,platform):
    rows=[]
    for name in ('进入首页','展开卡片'):
        row=dict(app_name='reader',test_scene_name=name,atom_scene_operation=name,
                 target_count=2,baseline_count=0)
        fact=dict(kind='preanalysis_root',platform=platform,name='布局负载',category='function_load',
                  points=['layout'],target=dict(affected='2 帧',recorded_impact='30.000 ms'))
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
                draft=data['draft']
                draft['items'][0]['priority']='P1'
                answer=dict(revised=draft,decisions=[[k,1,'同口径布局负载'] for k in data['checklist']])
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
    assert agent['framework']=='langgraph' and agent['model_turns']==3 and agent['audit']['revised']
    assert result['finding_ir']['items'][0]['priority']=='P1'
    assert len(agent['audit']['dispositions'])==2 and not agent['audit']['unresolved']
    heading,details=result['html'].split('<details>',1)
    for index,name in enumerate(('进入首页','展开卡片')):
        link=f'data-version-operation-row="{index}"'
        assert heading.count(link)==1 and name+'</a>' in heading
        assert details.count(link)==1
    assert '基线' not in heading
    for row in rows:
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
