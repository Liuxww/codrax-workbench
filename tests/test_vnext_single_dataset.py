from perfsage.vnext.legacy_report_adapter import adapt
from perfsage.vnext.metrics import ledgers, single_dataset_contract


def _metric():
    return dict(metric_id='metric-1',record_id='record-1',source_id='source-1',snapshot_id='trace-derived',
                side='target',metric_kind='jank',metric_definition_id='jank_event_sync',
                definition_revision='1',count=1,count_unit='affected_frames',quality_status='observed',
                scope={})


def test_single_dataset_contract_has_no_matching_or_comparison():
    metric=_metric();contract=single_dataset_contract([metric]);books=ledgers([metric],contract)
    assert contract['method']=='single_dataset'
    assert contract['matched_pairs']==[]
    assert contract['reasons']==[]
    assert books['overall']['target']==1
    assert books['overall']['delta'] is None


def test_single_dataset_report_hides_baseline_semantics():
    metric=_metric();contract=single_dataset_contract([metric]);books=ledgers([metric],contract)
    report=adapt(dict(analysis_mode='single_dataset',metrics=[metric],comparison_contract=contract,
        ledgers=books,findings=[],groups=[],optimizations=[],coverage={},scope_views=[]))
    assert report['report_layout']['has_baseline'] is False
    assert report['comparison_audit']=={}
    assert report['overview']['version_comparison']['frame_count_delta'] is None
    assert report['frame']['overview']['comparison_enabled'] is False
