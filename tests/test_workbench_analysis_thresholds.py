"""Per-detector thresholds: validation, config surface and the fence gap override."""
import pytest

from perfsage.workbench.contracts import WorkbenchError, analysis_threshold


def test_analysis_threshold_accepts_a_finite_positive_number():
    assert analysis_threshold(1)==1.0
    assert analysis_threshold(16.7)==16.7
    assert analysis_threshold(2500)==2500.0


@pytest.mark.parametrize('value',[0,0.5,-1,float('inf'),float('nan'),True,'40',None])
def test_analysis_threshold_rejects_non_positive_or_non_numeric(value):
    with pytest.raises(WorkbenchError):analysis_threshold(value)


def test_detector_config_accepts_the_fence_gap_threshold_only_when_positive():
    from perfsage.vnext.jank_detection import validate_config
    assert validate_config({'mode':'present_fence','fence_gap_ms':40})['fence_gap_ms']==40.0
    assert 'fence_gap_ms' not in validate_config({'mode':'present_fence'})
    for value in (0,-1,True):
        with pytest.raises(ValueError):validate_config({'mode':'present_fence','fence_gap_ms':value})


def test_fence_gap_threshold_defaults_to_two_refresh_periods():
    from perfsage.vnext.window_analysis import _fence_gap_threshold_ns
    from perfsage.vnext.window_pipeline import WindowRequest
    decision={'threshold_ns':33_333_333}
    default=WindowRequest({'row':1},'fence-gap','numpy','aosp',0,1_000_000_000,60,{})
    assert _fence_gap_threshold_ns(default,decision)==33_333_333  # Unset keeps the derived period.
    configured=WindowRequest({'row':1},'fence-gap','numpy','aosp',0,1_000_000_000,60,{},40)
    assert _fence_gap_threshold_ns(configured,decision)==40_000_000
