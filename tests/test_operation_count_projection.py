import pytest
from perfsage.vnext import operation_count_projection as projection


def row(identity,side,operation,count=1,app='App',case='Case'):
    return dict(observation_id=identity,source_id='source-'+side,side=side,metric_kind='jank',count=count,
                scope=dict(application=app,test_case_name=case,operation_name=operation))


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


def test_missing_kernel_has_no_python_statistical_fallback(monkeypatch):
    monkeypatch.setattr(projection,'project_counts',lambda *args:None)
    assert projection.operation_comparison([row('a','target','Open')],1,0)['status']=='unavailable'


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
