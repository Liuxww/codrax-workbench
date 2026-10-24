"""Reviewed presentation deltas over immutable 4539b291 report fixtures.

These are assertions about current display, followed by a historical view for
the existing whole-payload hash. No field-name filters or baseline generation.
"""
from copy import deepcopy
import json


UNRESOLVED_EVIDENCE='现有证据不足以确认原因。'
# Exact fixture/cause locations established by the batch-A field audit.
EVIDENCE_LOCATIONS=frozenset((name,1,0) for name in ('provisional','formal','comparison'))
PAUSED_FORMAL_ACTION='reduce work（源码：demo.py:42）'
PAUSED_ACTION_CASES=frozenset(('formal','comparison','startup','mixed'))


def historical_report_view(current, *, case=None):
    result=deepcopy(current)
    layout=result['report_layout']
    assert 'overview_conclusion_basis' in layout, 'current display metadata is missing'
    assert layout['overview_conclusion_basis'] is None, 'unexpected legacy-input display basis'
    del layout['overview_conclusion_basis']
    if case in PAUSED_ACTION_CASES:
        # The user explicitly paused advice. Only these two frozen fixture
        # locations in these four fixtures had a nonempty action; all other
        # bytes still enter the hash.
        rows=(result['progressive_diagnosis']['issue_cases'][0],
              result['progressive_diagnosis']['scope_views']['root_cause'][0])
        assert all(type(row['action']) is str and row['action']=='' for row in rows), 'paused action must be empty'
        for row in rows:
            row['action']=PAUSED_FORMAL_ACTION
    return result


def current_original_cause(case,frame_index,cause_index,historical):
    expected=deepcopy(historical)
    if (case,frame_index,cause_index) in EVIDENCE_LOCATIONS:
        assert expected['root_cause_id']=='unknown'
        assert expected['evidence']=='', 'historical evidence contract changed'
        expected['evidence']=UNRESOLVED_EVIDENCE
    return expected


def assert_original_cause(case,frame_index,cause_index,historical,current):
    assert all(key in current for key in historical), 'original cause field missing'
    actual={key:current[key] for key in historical}
    expected=current_original_cause(case,frame_index,cause_index,historical)
    assert json.dumps(actual,sort_keys=True,allow_nan=False)==json.dumps(expected,sort_keys=True,allow_nan=False), (
        case,frame_index,cause_index)
