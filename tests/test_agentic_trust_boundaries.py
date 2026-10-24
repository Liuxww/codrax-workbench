"""Independent business expectations for D00/D01/D02/D06; no real data."""
from copy import deepcopy
import json
from pathlib import Path
import runpy
import pytest
from perfsage.vnext.legacy_report_adapter import adapt
from perfsage.vnext.catalog import Catalog
from perfsage.vnext.window_inputs import validate_window_rows
from report_compatibility_contract import historical_report_view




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
    assert impacts and all(i['expected_benefit_frames'] is None for i in impacts)
    assert any(i['affected_frames']>0 for i in impacts)


def test_report_business_change_is_limited_to_unknown_predicted_benefit():
    """Check exact current metadata and former benefit semantics independently."""
    fixtures=runpy.run_path(str(Path(__file__).with_name('test_report_adapter_contracts.py')))
    expected=json.loads(Path(__file__).with_name('fixtures').joinpath(
        'report_adapter_refactor_golden.json').read_text(encoding='utf-8'))
    def former_projection(value):
        if isinstance(value,dict):
            if value.get('exact') is True:
                if 'expected_benefit_frames' in value and 'affected_frames' in value:
                    value['expected_benefit_frames']=value['affected_frames']
                if 'expected_benefit_samples' in value and 'affected_samples' in value:
                    value['expected_benefit_samples']=value['affected_samples']
            for child in value.values():former_projection(child)
        elif isinstance(value,list):
            for child in value:former_projection(child)
    for name,result in fixtures['input_cases']().items():
        projected=historical_report_view(adapt(result,frame_projector=fixtures['saved_frame_projector'](name)),case=name)
        former_projection(projected)
        assert fixtures['digest'](projected)==expected[name],name






@pytest.mark.parametrize('change',[{'start_ms':True},{'end_ms':float('nan')},{'end_ms':1},
                                   {'unit':'us'},{'clock_domain':'wall-clock'}])
def test_structured_windows_validate_units_and_half_open_bounds(change):
    row=dict(trace='sample.ftrace',application_name='app',start_ms=1,end_ms=2);row.update(change)
    with pytest.raises(ValueError):validate_window_rows([row])
