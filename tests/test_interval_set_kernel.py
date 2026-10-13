import random
import pytest
from perfsage.analysis import interval_set_kernel
from perfsage.analysis.network import _union
from perfsage.analysis.rules import _merged_duration


def test_large_union_integer_kernel_matches_reference(monkeypatch):
    rng=random.Random(891)
    original=interval_set_kernel.union_values
    for offset in (0,10**18,-10**18):
        rows=[(offset+rng.randrange(10000),offset+rng.randrange(10000)) for _ in range(1000)]
        if original(rows) is None:pytest.skip('new native kernel not installed')
        actual=_union(rows);duration=_merged_duration(rows)
        monkeypatch.setattr(interval_set_kernel,'union_values',lambda *args:None)
        assert actual==_union(rows)
        assert duration==_merged_duration(rows)
        monkeypatch.setattr(interval_set_kernel,'union_values',original)


def test_fractional_intervals_do_not_silently_truncate():
    rows=[(0.25,0.5)]*200
    assert interval_set_kernel.union_values(rows) is None
    assert _union(rows)==[[0.25,0.5]]
