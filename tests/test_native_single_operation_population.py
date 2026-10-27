"""Single-version operation work excludes normal frames on the native path."""
from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_frame_matching_m02 import actual_m02_candidate, run_raw
from test_native_operation_detail_demand import scoped_request

PAGE_FIELDS={'operation_frame_inventory','operation_frame_observations',
             'operation_execution_comparisons','operation_comparisons','cross_frame_opportunities'}


def no_page_products(result):
    assert result['operation_page_enabled'] is False
    assert not PAGE_FIELDS.intersection(result)


def test_single_mixed_frames_keep_only_jank_operation_binding(tmp_path):
    _,analysis,_=run_raw(tmp_path,[('target','target',[
        (41,1.,.01,('NormalWork',)),(42,1.4,.08,('ProblemWork',)),
        (43,1.8,.01,('OtherNormal',))])],operations=True)
    no_page_products(analysis)
    row,=[row for row in analysis['findings'] if row.get('metric_kind')=='jank']
    assert row['start_ns']==1_400_000_000
    assert row['scope']['operation_name']=='open'
    assert row['operation_alignment']['status']=='matched'


def test_single_all_normal_has_no_operation_rows(tmp_path):
    _,analysis,_=run_raw(tmp_path,[('target','target',[
        (41,1.,.01,('NormalWork',)),(42,1.4,.01,('OtherNormal',))])],operations=True)
    no_page_products(analysis)
    assert analysis['findings']==[]


def test_single_unassigned_jank_preserves_unmatched_status(tmp_path):
    _,analysis,_=run_raw(tmp_path,[('target','target',[
        (41,1.,.01,('NormalWork',)),(42,1.4,.08,('ProblemWork',))])])
    no_page_products(analysis)
    row,=[row for row in analysis['findings'] if row.get('metric_kind')=='jank']
    assert row['start_ns']==1_400_000_000
    assert row['operation_alignment']['status']=='unmatched'


def test_comparison_keeps_normal_operation_frames(tmp_path):
    _,analysis,_=run_raw(tmp_path,[
        ('target','target',[(41,1.,.08,('ProblemWork',)),(42,1.4,.01,('NormalWork',))]),
        ('baseline','baseline',[(901,1.,.01,('ProblemWork',))])],operations=True)
    assert 'frame_population' not in analysis['operation_frame_inventory']
    assert len(analysis['operation_frame_observations']['rows'])==3
    assert sum(row['is_jank'] is False for row in analysis['operation_frame_observations']['rows'])==2


def test_comparison_target_only_shard_keeps_frozen_all_policy():
    manifest=dict(sources=[dict(source_id='target',side='target')],config={},operation_frame_population='all')
    request=_request(manifest,'unit','fp',{})
    assert request['manifest']['operation_frame_population']=='all'


def test_native_comparison_target_only_shard_keeps_normal_rows(tmp_path):
    request=scoped_request(tmp_path)
    request['manifest']['sources']=[row for row in request['manifest']['sources'] if row['side']=='target']
    request['manifest']['operation_frame_population']='all'
    request['input_assets']=[row for row in request['input_assets'] if row['side']=='target']
    analysis=native_unit.execute(request)['analysis']
    assert len(analysis['operation_frame_observations']['rows'])==3
    assert 'frame_population' not in analysis['operation_frame_inventory']


def test_single_checkpoint_reduction_has_no_page_products(tmp_path):
    _,_,_,manifest,reference=run_raw(tmp_path,[('target','target',[
        (41,1.,.01,('NormalWork',)),(42,1.4,.08,('ProblemWork',))])],operations=True,save=True)
    manifest=dict(manifest,operation_frame_population='jank_only')
    reduced=native_unit.reduce(dict(schema='native-analysis-unit-reduce/1',receipts=[reference],
        frozen_input=dict(manifest=manifest,kind='trace',analysis_fingerprint='m02-fingerprint',
                          implementation=native_unit.implementation_identity())))
    import json
    from pathlib import Path
    saved=json.loads(Path(reference['path']).read_text(encoding='utf8'))
    no_page_products(saved['analysis'])
    no_page_products(saved['receipt']['payload'])
    no_page_products(reduced)
    assert any(row.get('scope',{}).get('operation_name')=='open' for row in reduced['findings'])
