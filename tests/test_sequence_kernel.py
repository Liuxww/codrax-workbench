import random
import pytest
from perfsage import sequence_kernel,frame_similarity


def test_weighted_sequences_preserve_exact_float_results(monkeypatch):
    rng=random.Random(236)
    original=sequence_kernel.weighted_lcs
    names=[('main','f'+str(i)) for i in range(20)]
    weights={n:rng.random() for n in names}
    for _ in range(80):
        left=[rng.choice(names) for _ in range(48)];right=[rng.choice(names) for _ in range(40)]
        if original(left,right,weights) is None:pytest.skip('new native kernel not installed')
        actual=frame_similarity.sequence_similarity(left,right,weights)
        monkeypatch.setattr(sequence_kernel,'weighted_lcs',lambda *args:None)
        assert actual==frame_similarity.sequence_similarity(left,right,weights)
        monkeypatch.setattr(sequence_kernel,'weighted_lcs',original)


@pytest.mark.parametrize('tie',[False,True])
def test_ordered_alignment_preserves_exact_ties_and_missing_candidates(monkeypatch,tie):
    rng=random.Random(927)
    original=sequence_kernel.ordered_pairs
    for _ in range(50):
        scores=[[rng.choice([None,0,.45,.5,.8,1.]) for _ in range(20)] for _ in range(25)]
        secondary=[[rng.choice([0.,1.,2.]) for _ in range(20)] for _ in scores] if tie else None
        if original(scores,.45,secondary) is None:pytest.skip('new native kernel not installed')
        actual=frame_similarity.ordered_pairs(scores,.45,secondary)
        monkeypatch.setattr(sequence_kernel,'ordered_pairs',lambda *args:None)
        assert actual==frame_similarity.ordered_pairs(scores,.45,secondary)
        monkeypatch.setattr(sequence_kernel,'ordered_pairs',original)
    assert frame_similarity.ordered_pairs([[.45]*20 for _ in range(20)],.45)==[]


def test_unusual_inputs_keep_reference_behavior():
    assert sequence_kernel.ordered_pairs([['x']*20 for _ in range(20)],.45,None) is None
    assert sequence_kernel.ordered_pairs([[float('inf')]*20 for _ in range(20)],.45,None) is None
    assert sequence_kernel.weighted_lcs(['x']*20,['x']*20,{'x':-1}) is None
    assert sequence_kernel.weighted_lcs(['x']*20,['x']*20,{'x':10**1000}) is None
    assert sequence_kernel.ordered_pairs([[10**1000]*20 for _ in range(20)],.45,None) is None
