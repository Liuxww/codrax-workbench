"""Missing path mappings retain traced file identities through native IO attribution."""
from copy import deepcopy

import pytest

from perfsage.vnext.legacy_report_adapter import _hypothesis_detail, _io_other_files


def request(dev='123:456',ino=0x123,**fields):
    return dict(dev=dev,ino=ino,ino_text='0x123',issuer_tid=10,
        io_state_intervals=[dict(start_ns=0,end_ns=8_000_000)],**fields)


def test_unselected_small_state_and_model_candidates_cannot_replace_primary_gap():
    from perfsage.analysis.results import _display_hypothesis
    primary=dict(mechanism='unknown',status='insufficient',state_analysis=dict(selected_states=['running'],branches=[
        dict(state='io',mechanism='io_blocking',status='supported',io_detail={'file':'dev 1:2 ino 3'}),
        dict(state='running',mechanism='function_load',status='supported',function='modelGuess',source='llm')]))
    assert _display_hypothesis({'hypotheses':[primary]}) is primary


def test_native_running_fallback_remains_bounded_and_rejects_invalid_facts():
    from perfsage.analysis.decision_kernel import running_fallback_states
    assert running_fallback_states([61,13,12,11,3],100)==[0,1,2]
    assert running_fallback_states([90,2,0,0,8],100)==[0]
    with pytest.raises(ValueError):running_fallback_states([90,-1,0,0,11],100)
