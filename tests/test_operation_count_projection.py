import pytest
from perfsage.vnext import operation_count_projection as projection


def row(identity,side,operation,count=1,app='App',case='Case'):
    return dict(observation_id=identity,source_id='source-'+side,side=side,metric_kind='jank',count=count,
                scope=dict(application=app,test_case_name=case,operation_name=operation))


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
