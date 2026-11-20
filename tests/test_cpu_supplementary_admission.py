"""Saved native rejections cannot re-enter a frame's displayed root causes."""
from copy import deepcopy

import pytest

from perfsage.vnext.report_conclusions import finalize_conclusions, project_saved_conclusions


CPU_FAMILIES = [
    'oh_ui_update_execution', 'oh_ui_layout_execution', 'oh_ui_build_execution',
    'oh_ui_render_task_execution', 'oh_ui_animation_execution', 'oh_ui_input_execution',
    'oh_ui_transaction_execution', 'gc_execution', 'network_processing',
    'database_commit', 'memory_page_fault', 'memory_direct_reclaim', 'jit_compile',
]


@pytest.mark.parametrize('mechanism', CPU_FAMILIES)
@pytest.mark.parametrize('status', ['supported', 'insufficient'])
@pytest.mark.parametrize('nested', [False, True])
def test_native_below_threshold_cpu_supplements_never_display(mechanism, status, nested):
    primary = dict(root_cause_id='function_load', root_cause='primary', rank=1,
                   status='supported', impact_duration_ns=20_000_000)
    rejected = dict(root_cause_id=mechanism, root_cause=mechanism, rank=2,
                    supplementary=True, status=status, scheduler_state='running',
                    measurement_basis='exclusive_running', impact_duration_ns=4_999_999,
                    impact_threshold_ns=5_000_000)
    if nested:
        rejected['state_hypothesis'] = dict(impact_admission='below_threshold')
    else:
        rejected['impact_admission'] = 'below_threshold'
    rows = [primary, rejected]
    before = deepcopy(rows)
    assert [c['root_cause_id'] for c in finalize_conclusions(rows)[0]] == ['function_load']
    page = dict(target=dict(analysis_results=rows, displayed_primary_problem=dict(label=mechanism)),
                baseline=dict(analysis_results=rows, displayed_primary_problem=dict(label=mechanism)))
    projected = project_saved_conclusions(page)
    for side in ('target', 'baseline'):
        assert [c['root_cause_id'] for c in projected[side]['analysis_results']] == ['function_load']
        assert projected[side]['displayed_primary_problem']['label'] == 'primary'
    assert rows == before


def test_native_admitted_boundary_and_original_primary_are_preserved():
    primary = dict(root_cause_id='function_load', root_cause='original', rank=1,
                   status='insufficient', impact_admission='below_threshold')
    admitted = dict(root_cause_id='oh_ui_layout_execution', root_cause='layout', rank=2,
                    supplementary=True, status='supported', impact_duration_ns=5_000_000,
                    impact_threshold_ns=5_000_000, impact_admission='admitted')
    assert [c['root_cause_id'] for c in finalize_conclusions([primary, admitted])[0]] == [
        'function_load', 'oh_ui_layout_execution']


@pytest.mark.parametrize('mechanism', [
    'cpu_not_migrated_to_higher_capacity', 'cpu_higher_capacity_occupied',
])
def test_higher_capacity_overlap_follows_existing_frame_conclusions(mechanism):
    rows=[
        dict(root_cause_id='cpu_supply', root_cause='供给不足', rank=1, impact_duration_ns=6_000_000),
        dict(root_cause_id=mechanism, root_cause='高容量核运行观测', rank=2, impact_duration_ns=9_000_000),
        dict(root_cause_id='function_load', root_cause='函数高负载', rank=3, impact_duration_ns=2_000_000),
    ]
    display,primary,omitted=finalize_conclusions(rows,impact_order=True)
    assert [row['root_cause_id'] for row in display]==['cpu_supply','function_load',mechanism]
    assert primary==1 and omitted==0
