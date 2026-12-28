import pytest
from perfsage.vnext import operation_count_projection as projection


def row(identity,side,operation,count=1,app='App',case='Case'):
    return dict(observation_id=identity,source_id='source-'+side,side=side,metric_kind='jank',count=count,
                scope=dict(application=app,test_case_name=case,operation_name=operation))


@pytest.mark.parametrize('platform',['harmony','guest','aosp'])
def test_only_counted_operations_receive_comparison_evidence(monkeypatch,platform):
    from perfsage.vnext import operation_behavior_report
    seen=[]
    def observe(lanes):
        seen.append(lanes[0]['app_name'])
        return []
    monkeypatch.setattr(operation_behavior_report,'drawing_observations',observe)
    def lane(app):
        return dict(app_name=app,test_scene_name='Case',atom_scene_operation='Open',platform=platform)
    apps=['nputmethod.anco','New','Improved','Tied']
    records=[row('a','target','Open',app='New'),row('b','baseline','Open',app='Improved'),
             row('c','target','Open',app='Tied'),row('d','baseline','Open',app='Tied')]
    lanes=[lane(app) for app in apps]
    comparison=projection.operation_comparison(records,2,2,alignment=lanes)
    assert comparison['count_comparison_available']
    assert [(r['app_name'],r['target_count'],r['baseline_count']) for r in comparison['rows']]==[
        ('New',1,0),('Tied',1,1),('Improved',0,1)]
    assert seen==['New','Improved','Tied']
    assert lanes==[lane(app) for app in apps]
    seen.clear()
    assert projection.operation_comparison([],0,0,alignment=lanes)['rows']==[]
    assert not seen
    single=projection.operation_comparison([],0,0,alignment=lanes[:1],has_baseline=False)
    assert single['rows'][0]['operation_alignment']==lanes[:1]


def test_operation_suffix_unifies_lanes_and_fallback_cards_without_mutating_input(monkeypatch):
    from perfsage.vnext import operation_behavior_report
    monkeypatch.setattr(operation_behavior_report,'drawing_observations',lambda lanes: [])
    lane=dict(app_name='App',test_scene_name='Case',atom_scene_operation='Open\n')
    base=row('b','baseline',None)
    base['frame_card']=dict(atom_scene_operation='Open\t')
    comparison=projection.operation_comparison([row('a','target','Open '),base],1,1,alignment=[lane])
    group,=comparison['rows']
    assert (group['target_count'],group['baseline_count'])==(1,1)
    assert group['operation_alignment']==[dict(lane,atom_scene_operation='Open')]
    assert lane['atom_scene_operation']=='Open\n'


def test_alignment_comm_group_preserves_sources_and_collisions():
    tail='example.package'
    app='org.'+tail
    lane=dict(app_name=tail,test_scene_name='Case',atom_scene_operation='Open',
              execution_id=1,operation_ordinal=2,platform='guest',
              target=dict(source_id='s',thread_id=4,start_ns=1,end_ns=10,frames=0,stages=[]))
    other=dict(lane,target=dict(lane['target'],source_id='other'))
    records=[row('a','target','Open',app=app),row('b','baseline','Open',app=tail)]
    result=projection.operation_comparison(records,1,1,alignment=[lane,dict(lane),other])
    item,=result['rows']
    assert item['app_name']==app and item['target_count']==item['baseline_count']==1
    assert [x['target']['source_id'] for x in item['operation_alignment']]==['s','other']
    records=[records[0],row('b','baseline','Open',app='net.'+tail)]
    result=projection.operation_comparison(records,1,1,alignment=[lane])
    assert len(result['rows'])==2 and not any('operation_alignment' in x for x in result['rows'])
    assert not projection.application_aliases(result)


def test_short_application_resolution_is_local_and_collision_keeps_raw_observations():
    short='example.package'
    records=[row(str(i),'target',name,app=short,case=case)
             for i,(case,name) in enumerate([('Case','Open'),('Other','Open'),('Case','Scroll')])]
    keys=[('org.'+short,'Case','Open'),('net.'+short,'Other','Open')]
    comparison=projection.operation_comparison(records,3,0,application_keys=keys)
    aliases=projection.application_aliases(comparison)
    assert [projection.operation_key(r,aliases)[0] for r in records]==['org.'+short,'net.'+short,short]
    keys.append(('net.'+short,'Case','Open'))
    comparison=projection.operation_comparison(records,3,0,application_keys=keys)
    aliases=projection.application_aliases(comparison)
    assert projection.operation_key(records[0],aliases)==(short,'Case','Open')
    assert comparison['count_comparison_available'] and len(comparison['rows'])==3


@pytest.mark.parametrize('platform',['guest','aosp','harmony'])
def test_resolved_operation_owns_screen_summary_and_selected_frames(tmp_path,platform):
    import json
    from types import SimpleNamespace
    from perfsage.vnext import operation_agent_summary as ops
    from perfsage.vnext.frame_card_report import SavedFrameCards
    from perfsage.vnext.frame_problem_index import version_problem_groups
    from perfsage.vnext.operation_validity import attach_screen
    from perfsage.vnext.single_version_summary import SingleVersionFacts
    from perfsage.vnext.summary_statistics import SavedStatistics
    from perfsage.vnext.trace_frame_analysis import frame_groups
    from test_operation_agent_summary import setup

    context,result=setup(tmp_path,[0])
    records=result['findings'].rows
    short='example.package';full='org.'+short
    for frame in records:
        frame['scope'].update(application=short,report_platform=platform)
        frame['frame_card'].update(app_name=short,test_scene_name='Case',atom_scene_operation='Op0')
        frame['frame_card']['target']['analysis_results']=[dict(root_cause_id='gc_pause',root_cause='GC')]
    lane=dict(app_name=full,test_scene_name='Case',atom_scene_operation='Op0',
              execution_id=1,operation_ordinal=2,platform=platform,
              target=dict(source_id='source-target',thread_id=1,start_ns=0,end_ns=600,frames=1,stages=[],
                          application=full,before_first_ns=0,after_last_ns=100,missing=[]))
    overview=result['overview']
    comparison=overview['operation_comparison']=projection.operation_comparison(records,1,1,alignment=[lane])
    # A saved projection must be sufficient to recover the same dispatch identity.
    comparison=overview['operation_comparison']=json.loads(json.dumps(comparison))
    profile=dict(app_name=short,test_scene_name='Case',atom_scene_operation='Op0',start_ns=0,end_ns=600)
    alert=dict(target=dict(profile,source_id='source-target'),baseline=dict(profile,source_id='source-baseline'))
    attach_screen(comparison,[alert],records)
    operation,=comparison['rows']
    assert operation['app_name']==full and operation['execution_alerts']==[alert]
    assert alert['frame_refs']==['target-0'] and alert['target']['app_name']==short
    selected=ops.select(overview,statistics_only=True)
    identity=selected[0]['operation_id']
    facts=SingleVersionFacts(result,lambda:None)
    paths=ops._prepare(context,result,selected,lambda:None,single_facts=facts)
    header,*frames=map(json.loads,paths[identity][0].read_text('utf8').splitlines())
    assert [(f['application'],f['operation_id']) for f in frames]==[(full,identity)]*2
    stats=SavedStatistics();stats.set_baseline_scope(header['operation'])
    for frame in frames:stats.add(frame)
    assert stats.baseline_coverage()==dict(expected_frames=1,observed_frames=1,missing_root_frames=0,complete=True)
    incomplete=SavedStatistics();incomplete.set_baseline_scope(header['operation'])
    for frame in frames:
        if frame['side']=='target':incomplete.add(frame)
    assert not incomplete.baseline_coverage()['complete']
    cards=SavedFrameCards(SimpleNamespace(finding_at=records.__getitem__),positions=range(len(records)),
                          aliases=projection.application_aliases(comparison))
    assert [card['app_name'] for card in cards]==[full,full]
    key=(full,'Case','Op0')
    assert set(facts.operations)=={key}
    group,=frame_groups(result,operation_keys={key})
    assert group['operation_id']==identity and group['target_ids']==['target-0']
    assert group['target_frames']['target-0']['report_scope']['app_name']==full
    index=dict(groups=[],issues=[],gaps=dict(unassigned=['target-0']))
    directory=version_problem_groups(index,{'target-0':records[0]},comparison)
    assert directory['operations']=={identity:dict(unassigned=1)}
    assert records[0]['scope']['application']==records[0]['frame_card']['app_name']==short


def test_native_operation_counts_union_sides_dedup_and_sort(monkeypatch):
    actual=projection.project_counts;calls=[]
    def native(*args):
        value=actual(*args);assert value is not None;calls.append(1);return value
    monkeypatch.setattr(projection,'project_counts',native)
    rows=[row('a','target','Scroll',8),row('a','target','Scroll',8),
          row('b','baseline','Scroll',3),row('c','target','Open',2),row('d','baseline','Lost',6),
          row('e','target','Scroll',4,case='Other'),row('f','baseline','Scroll',4,case='Other')]
    result=projection.operation_comparison(rows,14,13)
    assert result['status']=='available' and result['count_comparison_available']
    assert [(r['atom_scene_operation'],r['frame_count_delta']) for r in result['rows']]==[
        ('Scroll',5),('Open',2),('Scroll',0),('Lost',-6)]
    assert result['rows'][-1]['target_count']==0
    assert result['rows'][2]['test_scene_name']=='Other'
    assert len(calls)==2


@pytest.mark.parametrize('complete,target,baseline',[(False,2,1),(True,5,1),(True,2,7)])
def test_incomplete_counts_keep_observed_delta_without_claiming_version_coverage(complete,target,baseline):
    result=projection.operation_comparison([row('a','target','Open',2),row('b','baseline','Open')],target,baseline,complete=complete)
    assert not result['count_comparison_available']
    assert [r['frame_count_delta'] for r in result['rows']]==[1]


def test_invalid_observation_excludes_only_its_operation_count():
    result=projection.operation_comparison([
        row('a','target','Open',2),row('b','baseline','Open'),
        row('c','target','Scroll',4),row('d','baseline','Scroll',-1)],6,2)
    assert result['status']=='available' and not result['count_comparison_available']
    assert [(r['atom_scene_operation'],r['frame_count_delta']) for r in result['rows']]==[('Open',1)]
    assert result['count_exclusions']==[dict(app_name='App',test_scene_name='Case',
                                             atom_scene_operation='Scroll',reason='invalid_observation_count')]


def test_missing_kernel_has_no_python_statistical_fallback(monkeypatch):
    monkeypatch.setattr(projection,'project_counts',lambda *args:None)
    assert projection.operation_comparison([row('a','target','Open')],1,0)['status']=='unavailable'


@pytest.mark.parametrize('detector,threshold,normal_band',[
    ('radar_count',6,'雷达计数 5–6'),('frame_duration',50_000_000,'帧耗时 45–50 ms'),
    ('frame_interval',20_000_000,'帧间隔 18–20 ms'),('radar_time',100_000_000,'雷达跳帧时长 90–100 ms'),
])
def test_threshold_breakdown_keeps_raw_compare_and_explains_test_variation(detector,threshold,normal_band):
    from perfsage.vnext.operation_agent_summary import select
    from perfsage.vnext.operation_ledger import render_sections
    from functools import partial

    receipt=partial(dict,application='App',test_case_name='Case',operation_name='Open',
                    threshold=threshold,detector=detector)
    counts=[receipt(side='target',sample_count=6,near_jank_count=4,near_normal_count=0),
            receipt(side='baseline',sample_count=9,near_jank_count=1,near_normal_count=5)]
    observations=[row('a','target','Open',6),row('b','baseline','Open',5)]
    for available_receipts, expected_delta in ((counts,3),(counts[:1],None),
            ([counts[0],dict(counts[1],threshold=threshold*2)],None)):
        result=projection.operation_comparison(observations,6,5,threshold_counts=available_receipts)
        operation,=select({'operation_comparison':result})
        assert operation['frame_count_delta']==1
        assert operation['threshold_sensitivity']['near_jank_delta']==expected_delta
        assert operation['threshold_sensitivity']['possible_fluctuation_frames']==int(expected_delta is not None)
        summary,_=render_sections(operation=operation)
        assert '临界丢帧净差 +3 帧' in summary if expected_delta else '缺少同口径记录' in summary
        if expected_delta:
            assert normal_band in summary and '测试环境波动' in summary


def test_many_operations_reuse_actual_native_counts():
    rows=[row(str(i),side,'Operation%04d'%i,(i%9)+1) for i in range(2000) for side in ('target','baseline')]
    result=projection.operation_comparison(rows,9993,9993)
    assert result['status']=='available' and len(result['rows'])==2000
    assert all(r['frame_count_delta']==0 for r in result['rows'])


def test_old_null_deltas_recovered_from_native_counts_without_changing_coverage():
    saved=dict(status='available',count_comparison_available=False,rows=[dict(
        target_count=12,baseline_count=3,frame_count_delta=None,agent_analysis=dict(status='failed')),
        dict(target_count=0,baseline_count=2,frame_count_delta=None)])
    fixed=projection.restore_count_deltas(saved)
    assert [row['frame_count_delta'] for row in fixed['rows']]==[9,-2]
    assert fixed['count_comparison_available'] is False
    assert fixed['rows'][0]['agent_analysis']==dict(status='failed')
    assert saved['rows'][0]['frame_count_delta'] is None


def test_old_null_deltas_are_not_recovered_without_native_kernel(monkeypatch):
    saved=dict(rows=[dict(target_count=12,baseline_count=3,frame_count_delta=None)])
    monkeypatch.setattr(projection,'project_counts',lambda *args:None)
    assert projection.restore_count_deltas(saved) is saved


def test_saved_report_restores_partial_count_delta_without_mutating_result(tmp_path):
    import json
    from pathlib import Path
    from perfsage.vnext.result_store import write_result
    from perfsage.vnext.frame_card_report import render_chunks
    data=json.loads((Path(__file__).resolve().parents[1]/'sample_report_data.json').read_text(encoding='utf-8'))
    data['overview']['operation_comparison']=dict(status='available',count_comparison_available=False,
        rows=[dict(app_name='App',test_scene_name='Case',atom_scene_operation='Open',
                   target_count=12,baseline_count=3,frame_count_delta=None)])
    path=tmp_path/'analysis.json'
    write_result(path,dict(status='partial',report_layout=dict(has_baseline=True,metric_kind='jank'),
        overview=data['overview'],frame_page_overview=data['frame']['overview'],findings=[]))
    before=path.read_bytes()
    html=''.join(render_chunks(path))
    payload=json.JSONDecoder().raw_decode(html.split('const REPORT_DATA = ',1)[1])[0]
    comparison=payload['overview']['operation_comparison']
    assert comparison['rows'][0]['frame_count_delta']==9
    assert comparison['count_comparison_available'] is False
    assert '不代表完整版本变化' in html
    assert path.read_bytes()==before
