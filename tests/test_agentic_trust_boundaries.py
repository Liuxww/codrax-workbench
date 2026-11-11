"""Independent business expectations for D00/D01/D02/D06; no real data."""
from pathlib import Path
import runpy
import pytest
from perfsage.vnext.legacy_report_adapter import adapt
from perfsage.vnext.window_inputs import validate_window_rows


def test_supported_membership_does_not_imply_repair_benefit():
    fixtures=runpy.run_path(str(Path(__file__).with_name('test_report_adapter_contracts.py')))
    result=fixtures['input_cases']()['formal']
    projected=adapt(result)
    # Find the existing projection without relying on an invented new page.
    impacts=[]
    def visit(value):
        if isinstance(value,dict):
            if 'expected_benefit_frames' in value:impacts.append(value)
            for child in value.values():visit(child)
        elif isinstance(value,list):
            for child in value:visit(child)
    visit(projected)
    assert all(i['expected_benefit_frames'] is None for i in impacts)
    assert any(i['affected_frames']>0 for i in projected['overview']['core_issues'])


@pytest.mark.parametrize('change',[{'start_ms':True},{'end_ms':float('nan')},{'end_ms':1},
                                   {'unit':'us'},{'clock_domain':'wall-clock'}])
def test_structured_windows_validate_units_and_half_open_bounds(change):
    row=dict(trace='sample.ftrace',application_name='app',start_ms=1,end_ms=2);row.update(change)
    with pytest.raises(ValueError):validate_window_rows([row])
