from copy import deepcopy
import pytest
from perfsage import native_unit
from perfsage.vnext.report_version_comparison import project,attach_cases


def finding(side,identity,function='decode',status='supported'):
    return dict(side=side,observation_id=identity,source_id=side,metric_kind='jank',count=1,
        thread_id=10,scope=dict(application='app',test_case_name='case',operation_index=1,operation_name='scroll'),
        hypotheses=[dict(mechanism='function_load',function=function,status=status)])


def test_native_saved_version_counts_preserve_zero_sides_and_deduplicate_causes():
    rows=[finding('target','t1'),finding('target','t2'),finding('baseline','b1'),finding('baseline','b2','old')]
    rows[0]['hypotheses']*=2
    rows[2]['scope']['operation_index']='1'
    request=dict(schema='native-report-version-comparison/1',findings=rows,expected=dict(target=2,baseline=2))
    before=deepcopy(request);result=native_unit.report_versions(request)
    by_title={row['title']:row for row in result['rows']}
    decode=by_title['decode高负载'];old=by_title['old高负载']
    assert (decode['target_count'],decode['baseline_count'],decode['delta'])==(2,1,1)
    assert (old['target_count'],old['baseline_count'],old['delta'])==(0,1,-1)
    assert decode['applications'][0]['target_count']==2
    assert decode['operations'][0]['baseline_count']==1
    assert len(decode['operations'])==1
    assert request==before
    assert result['target_categories']['schema']=='native-root-cause-categories/1'


def test_partial_baseline_is_unknown_instead_of_zero_or_improvement():
    request=dict(schema='native-report-version-comparison/1',
        findings=[finding('target','t1'),finding('baseline','b1','old','refuted')],expected=dict(target=1,baseline=1))
    result=native_unit.report_versions(request);row=result['rows'][0]
    assert row['target_count']==1 and row['baseline_count'] is None and row['delta'] is None
    assert result['coverage']['baseline']['complete'] is False
    assert result['coverage']['baseline']['unclassified_observed']==1
    request['findings'][1]['hypotheses'][0]['status']='supported'
    request['expected']['baseline']=2
    assert native_unit.report_versions(request)['rows'][0]['delta'] is None


def test_saved_projection_strips_trace_result_and_keeps_single_dataset_unknown(monkeypatch):
    from perfsage.vnext import report_version_comparison as projection
    rows=[finding('target','t1')];rows[0]['result']=dict(private_trace_payload='must not cross boundary')
    def call(request):
        assert 'result' not in request['findings'][0]
        assert request['expected']==dict(target=1,baseline=None)
        return dict(rows=[])
    monkeypatch.setattr(native_unit,'report_versions',call)
    assert project(dict(overview=dict(version_comparison=dict(target_frame_count=1.0,baseline_frame_count=0))),
        dict(findings=rows,analysis_mode='single_dataset'))==dict(rows=[])


def test_comparison_binds_exact_category_and_keeps_baseline_only_rows():
    view=dict(cases=[dict(id='native-a',title='original',member_count=1)])
    rows=[dict(id='native-a',title='a',target_observed_count=1),
          dict(id='native-b',title='b',mechanism='function_load',target_observed_count=0,baseline_count=2)]
    attach_cases(view,dict(rows=rows))
    assert view['cases'][0]['title']=='original'
    assert view['cases'][1]['comparison_only'] is True
    assert view['cases'][1]['version_comparison']['baseline_count']==2


def test_native_comparison_rejects_duplicate_finding_identity():
    row=finding('target','same')
    with pytest.raises(native_unit.NativeUnitRejected):
        native_unit.report_versions(dict(schema='native-report-version-comparison/1',findings=[row,row],expected={}))


def test_same_saved_identity_on_opposite_sides_stays_in_its_own_population():
    rows=[finding(side,'shared') for side in ('target','baseline')]
    for row in rows:row['source_id']='same-trace'
    result=native_unit.report_versions(dict(schema='native-report-version-comparison/1',findings=rows,
        expected=dict(target=1,baseline=1)))
    assert (result['rows'][0]['target_count'],result['rows'][0]['baseline_count'],result['rows'][0]['delta'])==(1,1,0)


def test_trace_local_lock_addresses_do_not_create_fake_new_or_resolved_causes():
    rows=[finding(side,side) for side in ('target','baseline')]
    for row in rows:
        row['hypotheses']=[dict(status='supported',mechanism='lock_contention',
            wait_detail=dict(caller='waitForLock',lock_id='0x123'))]
    result=native_unit.report_versions(dict(schema='native-report-version-comparison/1',findings=rows,
        expected=dict(target=1,baseline=1)))
    assert len(result['rows'])==2
    assert all(row['delta'] is None and row['comparison_status']=='unmatched_trace_local_object' for row in result['rows'])
