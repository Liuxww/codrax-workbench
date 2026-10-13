import random
from perfsage.analysis import frequency_effects, rules


class ScanningIndex:
    def __init__(self,rows):self.rows=rows
    def overlapping(self,cpu,start,end):return self.rows


def test_frequency_estimators_equal_scans_with_order_and_boundary_variants(monkeypatch):
    rng=random.Random(648)
    for variant in ('disjoint','overlapping','float'):
        points=[dict(cpu=cpu,start_ns=i*100,end_ns=i*100+100,
                     frequency=rng.choice([500,700,1000,None])) for cpu in range(4) for i in range(50)]
        if variant=='overlapping':points.append(dict(points[0],end_ns=4000))
        if variant=='float':points[0]['start_ns']=0.5
        rng.shuffle(points)
        runs=[dict(cpu=rng.randrange(4),start_ns=i*55,end_ns=i*55+150) for i in range(60)]
        context=dict(target_running_intervals=runs,cpu_frequency_intervals=points,max_observed_cpu_frequency=1000)
        actual_supply=rules._running_supply(context,100000,9000,33.3)
        actual=frequency_effects.estimate_savings(runs,points,1000,bounds=(150,2500),binding_cap=500)
        with monkeypatch.context() as patch:
            patch.setattr(rules,'FrequencyIntervalIndex',ScanningIndex)
            patch.setattr(frequency_effects,'FrequencyIntervalIndex',ScanningIndex)
            assert actual_supply==rules._running_supply(context,100000,9000,33.3)
            assert actual==frequency_effects.estimate_savings(runs,points,1000,bounds=(150,2500),binding_cap=500)


def test_sparse_candidates_preserve_source_order_not_chronological_order():
    points=[dict(cpu=0,start_ns=i*10,end_ns=i*10+10) for i in reversed(range(100))]
    index=frequency_effects.FrequencyIntervalIndex(points)
    selected=index.overlapping(0,15,35)
    assert [row['start_ns'] for row in selected]==[30,20,10]
    assert all(any(row is original for original in points) for row in selected)
    assert len(index.overlapping(0,50,60))==1


def test_small_and_generator_inputs_keep_legacy_iteration_path():
    runs=[dict(cpu=0,start_ns=0,end_ns=100)]
    points=[dict(cpu=0,start_ns=0,end_ns=100,frequency=500)]
    expected=frequency_effects.estimate_savings(runs,points,1000)
    assert frequency_effects.estimate_savings(iter(runs),iter(points),1000)==expected
