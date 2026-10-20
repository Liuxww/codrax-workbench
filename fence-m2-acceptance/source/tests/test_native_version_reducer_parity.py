"""Operation identities through real multi-unit native reduction."""
import pytest

from test_native_parallel_4_population_history import _receipt, _reduce


def _operation(unit,case,execution,case_field="test_case"):
    source="source-"+unit
    operation=dict(operation_id="tap",source_id=source,side="target",
        scope=dict(application="demo",test_case_execution_id=execution,
                   operation_name="Tap",operation_index=1,**{case_field:case}),
        start_ns=100,end_ns=200,frames=[],frame_count=0,normal_frames=0,
        anomaly_frames=0,unmeasured_frames=0,status="observed")
    return _receipt(unit,source,[],operations=[operation])


@pytest.mark.parametrize("alias",["test_case","test_case_name","test_scene_name"])
def test_multiunit_operation_summary_keeps_distinct_test_cases(alias):
    rows=[_operation("one","checkout","exec1",alias),
          _operation("two","settings","exec1",alias)]
    result=_reduce(rows)
    summaries=result["operation_execution_comparisons"]
    assert len(summaries)==2
    assert {row["business_identity"]["test_case_name"] for row in summaries}=={"checkout","settings"}
    assert all(row["target_execution_count"]==1 for row in summaries)
    assert all("test_case_execution_id" not in row["business_identity"] for row in summaries)


def test_multiunit_aliases_merge_only_execution_dimension():
    rows=[_operation("one","checkout","exec1","test_case"),
          _operation("two","checkout","exec2","test_scene_name")]
    summaries=_reduce(rows)["operation_execution_comparisons"]
    assert len(summaries)==1
    assert summaries[0]["business_identity"]["test_case_name"]=="checkout"
    assert summaries[0]["target_execution_count"]==2
    assert {row["test_case_execution_id"] for row in summaries[0]["executions"]}=={"exec1","exec2"}


def test_cross_execution_summary_does_not_group_by_capture_local_operation_record_id():
    rows=[_operation('one','checkout','exec1'),_operation('two','checkout','exec2')]
    for index,row in enumerate(rows):
        row['payload']['operation_frame_inventory']['operations'][0]['scope']['operation_id']='record-'+str(index)
    summaries=_reduce(rows)['operation_execution_comparisons']
    assert len(summaries)==1
    assert summaries[0]['target_execution_count']==2
    assert 'operation_id' not in summaries[0]['business_identity']
