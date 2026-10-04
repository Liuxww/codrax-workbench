from pathlib import Path
import runpy

warp=runpy.run_path(str(Path(__file__).resolve().parents[1]/'scripts/build_startup_comparison_sample.py'))['warp']


def test_shared_clock_transform_is_monotonic_and_stretches_selected_span():
    adjustments=[(120,150,2.2),(180,200,1.6)]
    points=[warp(t,100,1.02,adjustments) for t in range(90,220)]
    assert all(b>a for a,b in zip(points,points[1:]))
    assert abs(warp(150,100,1.02,adjustments)-warp(120,100,1.02,adjustments)-30*1.02*2.2)<1e-9
    assert warp(100,100,1.02,adjustments)==100


def test_no_adjustments_preserves_clock():
    assert warp(123456,100,1.,[])==123456
