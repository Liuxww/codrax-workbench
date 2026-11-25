import pytest

from perfsage.vnext.operation_execution_flow import review_execution_flow
from perfsage.vnext.operation_ledger import render_sections
from test_operation_execution_flow import make_plan


@pytest.mark.parametrize('outside', [False, True])
def test_operation_time_coverage_ignores_asymmetric_applications(outside):
    plan = make_plan()
    plan.operation['app_name'] = 'app.A'
    target = next(row for row in plan.operation_scopes if row['source_id']=='shared-target')
    baseline = next(row for row in plan.operation_scopes if row['source_id']=='shared-baseline')
    baseline['application_name'] = 'app.A'
    # The A-labelled interval is outside this capture. B identifies the active
    # interval of the same named operation in the same execution.
    target['application_name'] = 'app.B'
    plan.operation_scopes.append(dict(target,application_name='app.A',
                                      start_us=target['start_us']+1000,end_us=target['end_us']+1000))
    if outside:
        target['start_us'] += 2000
        target['end_us'] += 2000
    flow = review_execution_flow(plan, None, high_level_behavior=True)
    execution = next(item for item in flow['executions'] if item['execution_id']=='shared')
    gaps = execution['coverage_gaps'].get('target', {})
    summary, details = render_sections(operation=plan.operation, execution_flow=flow)
    assert ('操作窗口在 Trace 覆盖范围之外' in summary + details) == outside
    if outside:
        assert gaps['shared-target']=='operation_outside_trace'
    else:
        assert execution['observed_windows']['shared-target']==(
            target['start_us']*1000,target['end_us']*1000)
        assert 'operation_outside_trace' not in gaps.values()
