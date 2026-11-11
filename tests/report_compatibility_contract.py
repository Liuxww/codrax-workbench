"""Original cause-field checks over immutable 4539b291 report fixtures."""
from copy import deepcopy
import json


UNRESOLVED_EVIDENCE='现有证据不足以确认原因。'
# Exact fixture/cause locations established by the batch-A field audit.
EVIDENCE_LOCATIONS=frozenset((name,1,0) for name in ('provisional','formal','comparison'))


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
