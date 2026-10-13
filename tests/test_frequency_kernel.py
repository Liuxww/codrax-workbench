import random
import pytest
from perfsage.analysis import rules,frequency_kernel


def test_frequency_numeric_kernel_retains_sum_order_and_decisions(monkeypatch):
    rng=random.Random(526)
    original=frequency_kernel.running_supply
    for overlap in (False,True):
        for _ in range(30):
            runs=[dict(start_ns=i*200,end_ns=i*200+150,cpu=i%4) for i in range(60)]
            points=[dict(start_ns=i*100,end_ns=i*100+(150 if overlap else 100),cpu=cpu,
                         frequency=rng.choice([200.5,500,1000,2000])) for cpu in range(4) for i in range(80)]
            rng.shuffle(points)
            context=dict(target_running_intervals=runs,cpu_frequency_intervals=points,max_observed_cpu_frequency=1800)
            if original(runs,points,1800) is None:pytest.skip('new native kernel not installed')
            actual=rules._running_supply(context,8000,6000,.008)
            monkeypatch.setattr(frequency_kernel,'running_supply',lambda *args:None)
            assert actual==rules._running_supply(context,8000,6000,.008)
            monkeypatch.setattr(frequency_kernel,'running_supply',original)


def test_missing_or_invalid_frequency_retains_reference_branch():
    runs=[dict(start_ns=i*100,end_ns=i*100+50,cpu=0) for i in range(40)]
    points=[dict(start_ns=i*100,end_ns=i*100+100,cpu=0,frequency=None) for i in range(80)]
    assert frequency_kernel.running_supply(runs,points,1000) is None
    assert frequency_kernel.running_supply(runs,points,0) is None


def test_competitor_clipping_preserves_duplicate_windows_and_sum_order(monkeypatch):
    from perfsage.trace_pipeline_vnext import _competitor_supply,_reference_competitor_supply
    rng=random.Random(747)
    for overlapping in (False,True):
        for _ in range(20):
            states=[(i*100,i*100+80,rng.choice(['running','sleep']),None,None,i%4) for i in range(100)]
            windows=[dict(start_ns=i*150,end_ns=i*150+350) for i in range(40)]
            windows+=windows[3:6]+[dict(start_ns=120,end_ns=120)]
            rng.shuffle(windows)
            frequencies=[dict(start_ns=i*100,end_ns=i*100+(140 if overlapping else 100),
                              cpu=cpu,frequency=rng.choice([300.5,1000,2000,-2]))
                         for cpu in range(4) for i in range(100)]
            rng.shuffle(frequencies)
            actual=frequency_kernel.competitor_supply(states,windows,frequencies,1800)
            if actual is None:pytest.skip('new competitor kernel not installed')
            assert actual==_reference_competitor_supply(states,windows,frequencies,1800)
            row=dict(running_ns=8000,thread_id=2)
            result=_competitor_supply(row,states,windows,frequencies,1800)
            with monkeypatch.context() as patch:
                patch.setattr(frequency_kernel,'competitor_supply',lambda *args:None)
                assert result==_competitor_supply(row,states,windows,frequencies,1800)


def test_competitor_unusual_bounds_keep_reference_semantics():
    states=[(i*100,i*100+80,'running',None,None,0) for i in range(100)]
    windows=[dict(start_ns=0.5,end_ns=8000) for _ in range(40)]
    frequencies=[dict(start_ns=i*100,end_ns=i*100+100,cpu=0,frequency=1000) for i in range(100)]
    assert frequency_kernel.competitor_supply(states,windows,frequencies,1800) is None
