from copy import deepcopy
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext import summary_agent
from perfsage.vnext.application_summary import ApplicationCounts, add_application_summaries
from perfsage.vnext.finding_evidence import operation_key
from perfsage.vnext.operation_count_projection import operation_comparison
from perfsage.vnext.operation_agent_summary import select


def observation(identity, app, case, side='target', owner=None):
    scope = dict(application=app, test_case_name=case, operation_name='滑动')
    if owner:
        scope['frame_application'] = dict(status='resolved_process', application=owner)
    return dict(observation_id=identity, side=side, metric_kind='jank', scope=scope, count=1)


def report(records, distribution, platform=None, paired=True, complete=True, rebuild=False):
    target = sum(r['side']=='target' for r in records)
    baseline = len(records)-target
    comparison = operation_comparison(records,target,baseline,has_baseline=paired,complete=complete)
    overview = dict(operation_comparison=comparison, agent_version_summary=dict(html='原版本结论'),
        version_comparison=dict(target_frame_count=target,baseline_frame_count=baseline,frame_count_delta=target-baseline),
        application_distribution=[dict(app_name=k,target_count=t,baseline_count=b) for k,t,b in distribution])
    counts = ApplicationCounts(overview,platform)
    for record in records:
        counts.add(record)
    overview['application_comparison'] = counts.comparison(overview,paired,rebuild=rebuild)
    for row in comparison['rows']:
        key = operation_key(row)
        ir = dict(input_id=key, items=[dict(finding_id='finding-'+key,refs=['r'])],
                  bindings={'r':dict(operation_id=key,fact=dict(kind='measurement',point=row['test_scene_name']))})
        item = dict(title='布局',text=row['test_scene_name']+'发生重复测量',refs=['r'])
        row['operation_evidence'] = dict(operation_summary=dict(input_id=key,items=[item],finding_ir=ir))
        row['operation_statistics'] = dict(retained_statistics=[dict(root_group_ref='measure',title='测量',
            statistics=dict(target_frames=row['target_count'],target_ns=42,
                            baseline_comparison=dict(target_frames=None,target_ns=None)))])
    return dict(overview=overview,report_layout=dict(has_baseline=paired))


def context(tmp_path, intensity='medium'):
    return SimpleNamespace(manifest=dict(config=dict(analysis_intensity=intensity)),run=tmp_path,
        summary_model=dict(enabled=True,endpoints=[dict(id='synthetic')],operation_harness='langgraph'))


@pytest.mark.parametrize('platform',['harmony','guest',None])
@pytest.mark.parametrize('paired',[True,False])
def test_application_reuses_bound_items_only(tmp_path,monkeypatch,platform,paired):
    records = [observation('a','A','首页'),observation('b','A','详情'),observation('c','B','消息')]
    if not platform:
        for r in records:
            r['scope']['application_environment']='aosp'
    prefix = '' if platform else '安卓应用 · '
    result = report(records,[(prefix+'A',2,0),(prefix+'B',1,0)],platform,paired)
    overview = result['overview']
    rows = overview['operation_comparison']['rows']
    rows[2]['operation_evidence']['operation_summary']['input_id']='stale'
    original = deepcopy(result)
    calls = []

    async def respond(settings,prompt,packet,check,*,validate,max_tokens,temperature):
        assert settings['operation_harness'] is None
        assert packet['mode']==('paired' if paired else 'single')
        assert packet['application']==prefix+'A'
        assert {f['case'] for f in packet['facts'].values()}=={'首页','详情'}
        assert ('baseline_count' in packet)==paired
        stage=packet['stage']
        calls.append(stage)
        if stage=='plan':
            return validate(dict(groups=[dict(question='测量是否重复',refs=['1','2','1'])]))
        for value in packet['facts'].values():
            assert value['evidence'][0]['point']==value['case']
        if stage=='verify':
            assert packet['groups']['G1']['refs']==['1','2']
            return validate(dict(checks=dict(G1=dict(support=['1','2'],counter=[],reason='同一组件'))))
        if stage=='write':
            return validate(dict(issues=dict(G1=dict(title='共同问题',text='重复测量'))))
        assert stage=='audit' and 'groups' not in packet and 'checks' not in packet
        assert packet['draft']['G1']['support']==['1','2']
        return validate(dict(decisions=dict(G1=dict(verdict='accept',reason='已核对两个操作'))))

    monkeypatch.setattr(summary_agent,'request_report_json',respond)
    updated = add_application_summaries(context(tmp_path),result,lambda:False)['overview']
    assert calls==['plan','verify','write','audit'] and result==original
    assert select(updated,has_baseline=paired)==select(overview,has_baseline=paired)
    assert updated['agent_version_summary'] is overview['agent_version_summary']
    first,second = updated['application_comparison']['rows']
    assert first['roots']==[dict(title='测量',operations=[0,1],target_frames=2,target_ns=84,
                                  baseline_frames=None,baseline_ns=None)]
    assert [r['operation'] for r in first['application_summary']['issues'][0]['sources']]==[0,1]
    assert second['application_summary']['status']=='statistics'


def test_cross_application_does_not_transfer_whole_operation(tmp_path,monkeypatch):
    records=[observation('a','A','首页'),observation('b','A','首页',owner='B')]
    result=report(records,[('A',1,0),('应用未识别',1,0)],'guest',rebuild=True)
    monkeypatch.setattr(summary_agent,'request_report_json',lambda *a,**k:pytest.fail('mixed evidence'))
    updated=add_application_summaries(context(tmp_path),result,lambda:False)['overview']
    assert [a['app_name'] for a in updated['application_distribution']]==['A','B']
    for app in updated['application_comparison']['rows']:
        link,=app['operations']
        assert app['coverage_complete'] and link['target_count']==1 and not link['whole_operation']
        assert not link['summarized'] and not app['roots']


def test_incomplete_coverage_and_baseline_only(tmp_path,monkeypatch):
    records=[observation('b','A','首页','baseline')]
    monkeypatch.setattr(summary_agent,'request_report_json',lambda *a,**k:pytest.fail('low intensity'))
    for complete in (True,False):
        result=report(records,[('A',0,1)],complete=complete)
        updated=add_application_summaries(context(tmp_path,'low'),result,lambda:False)
        app,=updated['overview']['application_comparison']['rows']
        assert app['frame_count_delta']==(-1 if complete else None)
        assert app['application_summary']['status']=='statistics'


@pytest.mark.parametrize('failure',['wrong_reference','no_endpoint','provider_error','cancel'])
def test_application_failure_keeps_original_statistics(tmp_path,monkeypatch,failure):
    result=report([observation('a','A','首页')],[('A',1,0)])
    ctx=context(tmp_path)
    if failure=='no_endpoint':
        ctx.summary_model=None
    async def respond(*args,validate,**kwargs):
        if failure=='provider_error':
            raise TimeoutError('model unavailable')
        return validate(dict(groups=[dict(question='不能发布',refs=['other-app'])]))
    monkeypatch.setattr(summary_agent,'request_report_json',respond)
    if failure=='cancel':
        with pytest.raises(native_unit.NativeUnitCancelled):
            add_application_summaries(ctx,result,lambda:True)
        return
    updated=add_application_summaries(ctx,result,lambda:False)
    app,=updated['overview']['application_comparison']['rows']
    assert app['application_summary']['status']=='statistics'
    assert 'issues' not in app['application_summary'] and app['roots'][0]['target_frames']==1


@pytest.mark.parametrize('second_vote',['accept','revise','reject'])
def test_only_disputed_copy_is_rewritten_and_reaudited(tmp_path,monkeypatch,second_vote):
    from perfsage.reporting import _project_codrax_reports
    result=report([observation('a','A','首页'),observation('b','A','详情')],[('A',2,0)])
    calls=[]

    async def respond(settings,prompt,packet,check,*,validate,**kwargs):
        stage=packet['stage']
        calls.append(stage)
        if stage=='plan':
            return validate(dict(groups=[dict(question='覆盖',refs=['1','2']),
                                         dict(question='反例',refs=['2','1'])]))
        if stage=='verify':
            return validate(dict(checks=dict(G1=dict(support=['1'],counter=['2'],reason='局部问题'),
                                              G2=dict(support=['2'],counter=[],reason='单独问题'))))
        if stage=='write':
            if 'corrections' in packet:
                assert list(packet['checks'])==['G2'] and list(packet['facts'])==['2']
                assert packet['corrections']['G2']['reason']=='缩小范围'
                return validate(dict(issues=dict(G2=dict(title='修订',text='仅限详情'))))
            return validate(dict(issues=dict(G1=dict(title='首页',text='详情未复现'),
                                             G2=dict(title='未核实草稿',text='应用全部操作'))))
        assert 'corrections' not in packet and 'checks' not in packet
        assert set(packet['facts'])=={'1','2'}
        if calls.count('audit')==1:
            return validate(dict(decisions=dict(G1=dict(verdict='accept',reason='反例齐全'),
                                                G2=dict(verdict='revise',reason='缩小范围'))))
        assert list(packet['draft'])==['G2'] and packet['draft']['G2']['title']=='修订'
        return validate(dict(decisions=dict(G2=dict(verdict=second_vote,reason='再次核实'))))

    monkeypatch.setattr(summary_agent,'request_report_json',respond)
    overview=add_application_summaries(context(tmp_path),result,lambda:False)['overview']
    summary=overview['application_comparison']['rows'][0]['application_summary']
    assert calls==['plan','verify','write','audit','write','audit']
    assert [i['title'] for i in summary['issues']]==(['首页','修订'] if second_vote=='accept' else ['首页'])
    assert summary['issues'][0]['counter_sources'][0]['operation']==1
    assert len(summary['review']['audits'])==2
    public=_project_codrax_reports(dict(application_comparison=overview['application_comparison']),True,None)
    assert 'review' not in public['application_comparison']['rows'][0]['application_summary']
    assert '未核实草稿' not in str(public)


@pytest.mark.parametrize('fault',['counter_overlap','invalid_ref','no_support','wrong_issue','missing_audit',
                                  'unreviewed','single_regression','mid_cancel','audit_error'])
def test_unverified_application_copy_never_published(tmp_path,monkeypatch,fault):
    result=report([observation('a','A','首页')],[('A',1,0)],paired=False)
    calls=[]
    async def respond(settings,prompt,packet,check,*,validate,**kwargs):
        stage=packet['stage']
        calls.append(stage)
        if stage=='plan':
            return validate(dict(groups=[dict(question='首页问题',refs=['1'])]))
        if stage=='verify':
            support=[] if fault=='no_support' else ['other'] if fault=='invalid_ref' else ['1']
            counter=['1'] if fault=='counter_overlap' else []
            return validate(dict(checks=dict(G1=dict(support=support,counter=counter,reason='核对'))))
        if stage=='write':
            key='G9' if fault=='wrong_issue' else 'G1'
            text='版本劣化' if fault=='single_regression' else '首页问题'
            return validate(dict(issues={key:dict(title='草稿',text=text)}))
        if fault=='audit_error':
            raise TimeoutError('audit error')
        decisions={} if fault=='missing_audit' else dict(G1=dict(verdict='reject',reason='缺少量测'))
        return validate(dict(decisions=decisions))

    monkeypatch.setattr(summary_agent,'request_report_json',respond)
    if fault=='mid_cancel':
        with pytest.raises(native_unit.NativeUnitCancelled):
            add_application_summaries(context(tmp_path),result,lambda:'verify' in calls)
        assert calls==['plan','verify']
        return
    app=add_application_summaries(context(tmp_path),result,lambda:False)['overview']['application_comparison']['rows'][0]
    assert app['application_summary']['status']=='statistics' and 'issues' not in app['application_summary']
    expected=2 if fault in ('counter_overlap','invalid_ref','no_support') else 3 if fault in ('wrong_issue','single_regression') else 4
    assert len(calls)==expected and app['roots']
