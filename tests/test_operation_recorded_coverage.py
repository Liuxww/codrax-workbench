import pytest

from perfsage.vnext.operation_execution_flow import operation_trace_comparable, review_execution_flow
from perfsage.vnext.operation_ledger import render_sections
from test_operation_execution_flow import aligned_events
from test_operation_fragment_summary import SECOND, fragment_plan


# Relative seconds within the same ten-second operation. Each side supplies
# three files, including deliberately disjoint captures with unique bounds.
FULL=[(0,10),(12,13),(14,15)]
GAP=[(0,2),(8,10),(12,13)]
OUTSIDE=[(11,12),(13,14),(15,16)]


def render_runs(runs,strict):
    plan, _ = fragment_plan([])
    for execution,target,baseline in runs:
        run, _ = fragment_plan([(target,baseline)])
        for scope in run.operation_scopes:
            plan.operation_scopes.append(dict(scope,test_case_execution_id=execution))
        for sid,source in run.sources.items():
            key=execution+'-'+sid
            plan.sources[key]=dict(source,source_id=key,test_case_execution_id=execution)
            # A frame in a different time range is not a jank in this operation.
            if source['trace_end_ns']<=source['end_us']*1000:
                plan.rows[key]=dict(run.rows[sid],source_id=key,observation_id=key)
    for side in ('target','baseline'):
        plan.operation[side+'_count']=sum(row['side']==side for row in plan.rows.values())
    flow=review_execution_flow(plan,aligned_events if strict else None)
    summary,details=render_sections(operation=plan.operation,execution_flow=flow)
    for decision in flow['executions']:
        for side,gaps in decision['coverage_gaps'].items():
            for sid,reason in gaps.items():
                if reason=='operation_outside_trace':
                    lo,hi=decision['trace_windows'][sid]
                    assert f'Trace [{lo}, {hi}) ns' in details, (side,sid)
    return flow,summary,details


@pytest.mark.parametrize('strict',[True,False])
def test_other_files_outside_do_not_disqualify_recorded_execution(strict):
    flow,summary,details=render_runs([('full',FULL,FULL),('split',GAP,GAP)],strict)
    assert bool(flow['windows']) is strict
    full,split=flow['executions']
    assert operation_trace_comparable(full) and operation_trace_comparable(split)
    for side in ('target','baseline'):
        assert list(full['coverage_gaps'][side].values()).count('operation_outside_trace')==2
        assert split['fragment_coverage'][side]['recording_gaps_ns']==[(2*SECOND,8*SECOND)]
    assert '计时或采集覆盖不完整' not in summary and '操作窗口在 Trace 覆盖范围之外' not in summary
    assert '分段间隙 6 秒' in details
    if not strict:
        assert '两侧均记录了 2 次相同操作' in summary


@pytest.mark.parametrize('target,baseline,missing',[(FULL,OUTSIDE,{'baseline'}),
                                                    (OUTSIDE,FULL,{'target'}),
                                                    (OUTSIDE,OUTSIDE,{'target','baseline'})])
@pytest.mark.parametrize('strict',[False,True])
def test_only_execution_with_no_recorded_side_counts_as_a_coverage_gap(target,baseline,missing,strict):
    flow,summary,details=render_runs([('covered',FULL,FULL),('uncovered',target,baseline)],strict)
    assert bool(flow['windows']) is strict
    uncovered=next(row for row in flow['executions'] if row['execution_id']=='uncovered')
    assert not operation_trace_comparable(uncovered)
    for side in ('target','baseline'):
        assert any(sid.startswith('uncovered-'+side+'-') for sid in uncovered['observed_windows'])==(side not in missing)
    assert 'uncovered' in details
    assert '2 组执行对照的计时或采集覆盖不完整' not in summary
    if strict:
        assert '1 组执行对照的计时或采集覆盖不完整' in summary
        missing_labels='、'.join(label for side,label in (('target','目标侧'),('baseline','基线侧')) if side in missing)
        assert f'涉及{missing_labels}缺少可核实的操作覆盖' in summary
    else:
        for side,label in (('target','目标'),('baseline','基线')):
            assert (label+'侧操作窗口在 Trace 覆盖范围之外' in summary)==(side in missing)


@pytest.mark.parametrize('target,baseline,missing',[(FULL,OUTSIDE,['基线侧']),(OUTSIDE,OUTSIDE,['目标侧','基线侧'])])
def test_no_bilaterally_recorded_execution_cannot_claim_bilateral_coverage(target,baseline,missing):
    flow,summary,_=render_runs([('missing',target,baseline)],False)
    assert not flow['windows']
    assert '同次操作两侧均有录制覆盖' not in summary
    for label in missing:
        assert label+'操作窗口在 Trace 覆盖范围之外' in summary
