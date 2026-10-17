from copy import deepcopy
import json
import pytest

from test_operation_first import dataset, prepared




















def test_whole_operation_timeline_fallback_keeps_baseline_visible():
    from test_operation_timeline import frame,event
    from perfsage.operation_timeline import build_trial,timeline
    t,b=[frame(8100,120,True)],[frame(100)]
    te,be=[event(8000)],[event(50),event(90)]
    window=build_trial(t,b,te,be)['windows'][0]
    assert not window['segment']['aligned']
    assert window['segment']['comparison_basis']=='whole_operation'
    assert len(window['baseline_rows'])==1
    html=timeline({'target':t,'baseline':b},{'target':te,'baseline':be})
    assert '基线整操作参照（非事件对齐）' in html
    assert '无可靠基线对齐' not in html
    assert html.count('class="timeline-frame"')>=2
