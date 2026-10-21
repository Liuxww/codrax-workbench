"""Saved native operation totals reach the report without re-analysis."""
from copy import deepcopy

from perfsage.vnext.operation_report import previews, _case_distributions
from test_operation_target_jank_filter import saved_result, append_execution


def comparison(ordinal=1, operation='scroll', target=17, baseline=4):
    return dict(business_identity=dict(test_case_name='case-A', operation_index=ordinal,
        operation_name=operation), target_execution_count=2, baseline_execution_count=2,
        target_anomaly_frames=target, baseline_anomaly_frames=baseline,
        target_unmeasured_frames=0, baseline_unmeasured_frames=0,
        executions=[dict(source_id=side, side=side, frame_count=40)
                    for side in ('target', 'baseline')])


def test_saved_aggregate_survives_coverage_only_target_and_is_not_sample_counted():
    result=saved_result()
    append_execution(result, baseline=False, anomaly_frames=17, omitted=40)
    result['operation_execution_comparisons']=[comparison()]
    before=deepcopy(result)
    page=previews(result)['pages']['operation']
    assert '<td>scroll</td><td>17</td><td>4</td>' in page
    assert 'data-operation-case-distribution' in page
    assert result==before and previews(result)['pages']['operation']==page


def test_distribution_keeps_zero_target_operations_hidden_and_canonical_steps_merged():
    result=saved_result()
    append_execution(result, ordinal=1, target=True, baseline=False)
    append_execution(result, ordinal='1', target=True, baseline=False)
    append_execution(result, ordinal=2, operation='normal', target=False, baseline=True)
    result['operation_execution_comparisons']=[comparison('1'),comparison(2,'normal',0,9)]
    page=previews(result)['pages']['operation']
    assert page.count('<article data-app=')==1
    assert '<td>scroll</td><td>17</td>' in page
    assert '<td>normal</td>' not in page


def test_leading_zero_step_is_not_folded_into_numeric_step():
    groups={('app','case-A','01','scroll'):[],('app','case-A',1,'scroll'):[]}
    locators={('target','case-A','01','scroll'):'app',('baseline','case-A','01','scroll'):'app'}
    page=_case_distributions([comparison('01')],groups,locators,True)
    assert '<td>01</td><td>scroll</td><td>17</td>' in page
    assert '<td>1</td><td>scroll</td><td>17</td>' not in page


def test_single_dataset_distribution_does_not_show_baseline_columns():
    result=saved_result();result['analysis_mode']='single_dataset'
    append_execution(result,target=True)
    row=comparison();row['executions']=row['executions'][:1]
    result['operation_execution_comparisons']=[row]
    page=previews(result)['pages']['operation']
    distribution=page.split('data-operation-case-distribution',1)[1].split('</section>',1)[0]
    assert '<td>17</td>' in distribution and '基线丢帧' not in distribution
