from copy import deepcopy
import pytest
from perfsage.analysis.explanations import append_explanations
from perfsage.analysis.impact import prioritize_conclusions


def cause(name, impact):
    return dict(root_cause=name, root_cause_id=name, impact_duration_ms=impact)


@pytest.mark.parametrize('context', ['frame', 'startup', 'paired_frame', 'single_frame'])
def test_shared_policy_keeps_primary_and_sorts_material_extras(context):
    primary = dict(cause('固定第一条', .2), rank=1)
    extras = [cause('小锁等待', .2), cause('布局', 3), cause('GC', 20), cause('未知影响', None)]
    before = deepcopy(extras)
    output = append_explanations([primary], extras)
    assert output[0] is primary
    assert [row['root_cause'] for row in output] == ['固定第一条', 'GC', '布局', '未知影响']
    assert [row['rank'] for row in output] == [1, 2, 3, 4]
    assert extras == before
    assert append_explanations(output, extras) == output


def test_supplement_list_has_no_protected_first_and_boundary_is_inclusive():
    output = append_explanations([cause('小锁', .2)], [cause('有效', 1), cause('更大', 4)],
                                 preserve_primary=False)
    assert [row['root_cause'] for row in output] == ['更大', '有效']
    assert append_explanations([], [cause('小锁', .2)]) == []


def test_small_split_lock_group_is_filtered_without_inventing_impact():
    row = dict(cause('锁', None), lock_group=['java_monitor', 'A'], trace_markers=[
        dict(start_ns=0, end_ns=200_000), dict(start_ns=100_000, end_ns=250_000)])
    assert prioritize_conclusions([row], preserve_primary=False) == []
    assert row['impact_duration_ms'] is None
