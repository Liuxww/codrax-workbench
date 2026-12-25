"""Native screening, model boundary, and execution-specific comparison scope."""
import asyncio
import hashlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from perfsage import native_unit
from perfsage.vnext.operation_agent_summary import select
from perfsage.vnext.operation_validity import attach_screen, bind_reviews, restrict_pairs, review_facts, review_labels


def profile(side,**fields):
    stats=dict(frames=40,length_p50_ns=1000000,length_p95_ns=1600000,interval_p95_ns=17000000,
               marker_frames=40,markers_per_mille={'layout':600})
    p=dict(app_name='org.example.application',observed_application='org.example.application'[-15:],
           test_scene_name='Example',atom_scene_operation='打开首页',platform='guest',source_id=side,
           execution_id='1',operation_index='2',start_ns=0,end_ns=10_000_000_000,duration_ns=10_000_000_000,
           side=side,whole=stats)
    p.update(fields)
    return p


def screen(*profiles):
    return native_unit.execute(dict(schema='native-operation-screen-request/1',records=profiles))['reviews']


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
@pytest.mark.parametrize('windowed',[True,False])
def test_native_profile_before_hydration(tmp_path,platform,windowed):
    from test_operation_startup_states import run_startup
    from perfsage.vnext.native_execution import _request
    _,t=run_startup(tmp_path,platform=platform,normal=True)
    _,b=run_startup(tmp_path,platform=platform,normal=True,side='baseline',bind_time=.12)
    manifest=dict(t,sources=t['sources']+b['sources'],local_scopes=t['local_scopes']+b['local_scopes'])
    for source,label in zip(manifest['sources'],['cold','warm']):
        path=Path(source['path'])
        lines=path.read_text(encoding='utf8').splitlines(keepends=True)
        lines.insert(-2,f'system_server-111 (111) [000] .... 1.150000000: print: I|111|launchingActivity#3:completed-{label}:com.example.app\n')
        path.write_text(''.join(lines),encoding='utf8')
        source['sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
    request=_request(manifest,'profile-pair','profile-pair',native_unit.implementation_identity())
    request.update(input_assets=manifest['sources'],final_frame_results=True,frame_cards_only=True,output_profile='report')
    if windowed:request['frame_fact_window_ms']=200
    rows=native_unit.execute(request)['analysis']['operation_frame_profiles']
    assert len(rows)==2
    assert all(p['whole']['frames']==1 and p['platform']==platform for p in rows)
    if platform=='harmony':
        assert not any(p.get('framework_startup') for p in rows)
    else:
        assert screen(*rows)[0]['signals']==['startup']


def test_ordinary_variation_truncated_names_and_unpaired_sources_do_not_flag():
    t,b=profile('target'),profile('baseline')
    assert screen(t,b)==[]
    t['whole']['frames']=100
    assert screen(t,b)==[]
    t['whole']['length_p50_ns']=4_000_000
    assert screen(t,dict(b,platform='harmony'))==[]
    assert screen(t,dict(b,execution_id='3'))==[]
    assert screen(t,dict(b,operation_index='1'))==[]
    assert screen(t,b,dict(b,source_id='split-capture'))==[]
    assert screen(t,b)[0]['signals']==['frames','length']


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
@pytest.mark.parametrize('delta',[0,-3,1])
def test_behavior_review_without_jank_growth_keeps_counts(platform,delta):
    t,b=[profile(side,platform=platform) for side in ('target','baseline')]
    t['first_5s']=dict(t['whole'],markers_per_mille={},length_p50_ns=3_000_000)
    b['first_5s']=b['whole']
    alerts=screen(t,b)
    assert alerts[0]['signals']==['behavior','length']
    comparison=dict(status='available',rows=[],count_comparison_available=True)
    if delta:
        comparison['rows'].append(dict(app_name=t['app_name'],test_scene_name=t['test_scene_name'],
            atom_scene_operation=t['atom_scene_operation'],target_count=max(0,delta),baseline_count=max(0,-delta),
            frame_count_delta=delta))
    attach_screen(comparison,alerts)
    if not delta:
        assert not comparison['rows'] and comparison['unassigned_execution_alerts']==alerts
        assert not select(dict(operation_comparison=comparison))
        return
    [row]=select(dict(operation_comparison=comparison))
    assert row['frame_count_delta']==delta
    assert row['execution_alerts'][0]['status']=='needs_review'
    assert '两侧记录差异' == review_labels(row)[0]['status']
    assert 'source_id' not in review_facts(row)[0]['examples'][0]['target']


def test_application_conflict_without_jank_or_complete_census():
    t,b=profile('target',observed_application='other.package'),profile('baseline')
    [alert]=screen(t,b)
    assert alert['signals']==['application']
    c=dict(rows=[],count_comparison_available=False)
    attach_screen(c,[alert])
    assert not c['rows'] and c['unassigned_execution_alerts']


def test_observed_startup_does_not_restrict_operation_pairs():
    t,b=[profile(side,framework_startup=dict(label=label)) for side,label in
         [('target','completed-cold'),('baseline','completed-warm')]]
    [alert]=screen(t,b)
    assert alert['signals']==['startup']
    windows={'target':(0,t['end_ns']),'baseline':(0,b['end_ns'])}
    item=dict(execution_id='1',operation_windows=windows,reference_windows=windows,
              frame_refs={'target':['t1','t2']},stages=[dict(windows={'target':(0,12),'baseline':(1,11)})])
    plan=SimpleNamespace(operation=dict(execution_alerts=[alert]),rows={
        't1':dict(source_id='target',start_ns=3,end_ns=12),'t2':dict(source_id='target',start_ns=11,end_ns=13),
        'b1':dict(source_id='baseline',start_ns=4,end_ns=11)},candidates={'t1':'b1','t2':'b1'})
    untouched=dict(item,execution_id='2',frame_refs={})
    flow=dict(executions=[item,untouched])
    bind_reviews(plan,flow['executions'])
    restrict_pairs(plan,flow)
    assert item['execution_review']==dict(validity='different_startup',scope='observed')
    assert 'reference_windows' in item and 'execution_review' not in untouched
    assert 'restricted_pairs' not in flow
    assert plan.candidates['t2']=='b1'


def test_shared_wrong_application_requires_independent_name_and_two_actual_captures(monkeypatch):
    from perfsage.vnext import summary_agent
    from perfsage.vnext.operation_behavior_report import review_application_name,application_mismatch_notes
    from perfsage.vnext.operation_execution_flow import apply_application_review
    answer=dict(application='org.example.app',cue='Example',unique=True)
    async def infer(settings,names,check):
        assert names==dict(test_case_name='Example',operation_name='打开首页')
        return answer
    monkeypatch.setattr(summary_agent,'infer_operation_application',infer)
    item=dict(execution_id='1',event_scope_complete=True,behavior=dict(application_difference=False,
        event_differences=[],captures=[dict(side=side,applications=[
            dict(layer='host',role='foreground_candidate',application='org.host'),
            dict(layer='android',role='foreground_candidate',application='other.app')])
            for side in ('target','baseline')]))
    def run():
        return asyncio.run(review_application_name(profile('target'),[item],{},lambda:None))
    review=run()
    assert {r['side'] for r in review['executions']}=={'target','baseline'}
    apply_application_review([item],review)
    assert len(application_mismatch_notes([item]))==2
    answer['unique']=False
    assert run() is None


def test_alert_reaches_model_report_and_exact_frame_without_network():
    from perfsage.reporting import _project_codrax_reports
    from perfsage.vnext.operation_count_projection import operation_comparison
    from perfsage.vnext.operation_summary import inspect_operation_summary
    from perfsage.vnext.version_summary import _scope_html
    t,b=profile('target'),profile('baseline')
    t['first_5s']=dict(t['whole'],markers_per_mille={},length_p50_ns=3_000_000)
    b['first_5s']=b['whole']
    scope=dict(application=t['app_name'],test_case_name=t['test_scene_name'],operation_name=t['atom_scene_operation'])
    frame=dict(scope=scope,source_id='target',side='target',metric_kind='jank',start_ns=1,end_ns=10,observation_id='i')
    frames=[frame,dict(frame,source_id='other',observation_id='j')]
    c=operation_comparison(frames,2,0)
    attach_screen(c,screen(t,b),frames)
    [row]=c['rows']
    assert (row['target_count'],row['baseline_count'])==(2,0)
    row['operation_evidence']=dict(summary_html='<p>保存的单侧现象</p>')
    prepared=inspect_operation_summary(row,dict(endpoints=[dict(model='fixture',url='https://offline.invalid')]),
        lambda:None,has_baseline=True,investigation=None)
    fact,=[f for f in prepared['payload']['facts'].values() if f['kind']=='execution_validity']
    assert 'behavior' in fact['allowed_claims'] and fact['action']=='打开首页'
    assert '仅从操作名' in prepared['prompt']
    report=_project_codrax_reports(dict(operation_comparison=c),True,lambda _:None)
    check,=report['operation_comparison']['rows'][0]['execution_checks']
    assert check['refs']==['i'] and 'layout 60%' in check['detail'] and '首帧起 5 秒' in check['detail']
    assert 'execution_alerts' in row
    text=_scope_html(dict(execution_reviews=[dict(scope='excluded'),dict(scope='stages_only')]),{})
    assert '排除双侧归因' in text and '仅对比已对齐阶段' not in text
