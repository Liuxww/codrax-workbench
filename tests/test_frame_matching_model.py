from perfsage.frame_matching_model import fit_population, aggregate, quantile
from perfsage.frame_similarity import prepare


def population(count=80):
    return [dict(app_name='app',thread_id=1,trace_path_id='t',kernel_time=i*20000,
                 _operation_offset_us=i*20000,_behavior_profile={'unique%d'%i:{},'common':{}},
                 _behavior_anchors=(('unique%d'%i,0),)) for i in range(count)]


def test_fitting_is_deterministic_bounded_and_not_supervised():
    prepared,weights=prepare(population(),{})
    first=fit_population(prepared,prepared,weights,50000)
    assert first==fit_population(prepared,prepared,weights,50000)
    assert first['diagnostics']['augmentation_count']<=128
    assert first['diagnostics']['background_count']<=512
    assert first['diagnostics']['supervised_pair_count']==0
    assert .45<=first['minimum_similarity']<=1
    assert first['coefficients']['main']>.02


def test_small_population_keeps_prior_and_quantiles_are_explicit():
    prepared,weights=prepare(population(2),{})
    model=fit_population(prepared,prepared,weights,50000)
    assert model['minimum_similarity']==.45
    assert model['coefficients']['main']==.2
    assert quantile([], .95) is None
    assert quantile([0,1],.5)==.5
    assert aggregate({'main':.5},{'main':.2})==.5
    assert model['coefficients']['time']==0
    assert aggregate({'main':.5,'time':0},model['coefficients'])==aggregate({'main':.5,'time':1},model['coefficients'])


def test_cooccurring_identical_columns_do_not_inflate_evidence():
    rows=population(20)
    for r in rows:
        name=next(n for n in r['_behavior_profile'] if n!='common')
        r['_behavior_profile'][name+'-duplicate']={}
    _,weights=prepare(rows,{})
    _,single=prepare(population(20),{})
    assert weights[('main','unique0')]<single[('main','unique0')]


def test_overlapping_unlabelled_background_cannot_calibrate_rejection(monkeypatch):
    prepared,weights=prepare(population(),{})
    monkeypatch.setattr('perfsage.frame_matching_model.similarity',lambda *args:(.9,[],{'main':.9}))
    model=fit_population(prepared,prepared,weights,50000)
    assert model['diagnostics']['background_count']>=64
    assert not model['diagnostics']['separable']
    assert model['diagnostics']['threshold_basis']=='uncalibrated_prior'
    assert model['minimum_similarity']==.45
