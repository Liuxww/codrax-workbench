from perfsage.vnext.comparison_scope import stratified_rates
from perfsage.vnext.metrics import comparison_contract,ledgers


def scope(product):
    return dict(product=product,platform='aosp',hardware='cpu-v1',refresh_policy='60Hz',
                scenario='scroll',collection_signature='sched+gfx-v1')


def stratum(side,product,count,opportunities,**extra):
    return dict(side=side,scope=scope(product),count=count,opportunities=opportunities,
                coverage_status='complete',**extra)


def test_fixed_weights_prevent_composition_from_manufacturing_regression():
    # Each product improved; target's larger share of slow-product samples
    # increases its raw aggregate rate. Standardization must show improvement.
    rows=[stratum('baseline','fast',90,900),stratum('baseline','slow',50,100),
          stratum('target','fast',5,100),stratum('target','slow',360,900)]
    assert (5+360)/1000>(90+50)/1000
    result=stratified_rates(rows)
    assert result['status']=='complete'
    assert abs(result['target_rate']-.085)<1e-12
    assert abs(result['baseline_rate']-.14)<1e-12
    assert abs(result['rate_difference']+.055)<1e-12
    assert result['causal_status']=='not_established'


def test_missing_and_duplicate_products_cannot_be_normalized_as_zero():
    rows=[stratum('target','a',1,10),stratum('baseline','a',2,10),stratum('target','b',4,10)]
    result=stratified_rates(rows)
    assert result['status']=='partial' and len(result['excluded'])==1
    assert result['inference_scope']=='checked_strata_only'
    result=stratified_rates(rows+[rows[0]])
    assert result['status']=='insufficient' and result['target_rate'] is None


def test_declared_comparable_cannot_override_cross_product_sample_collision():
    def metric(side,product):
        return dict(metric_id=side,side=side,metric_kind='jank',metric_definition_id='external',
            definition_revision='1',sample_id='same-name',count=1,comparison_scope=scope(product))
    result=comparison_contract([metric('target','a'),metric('baseline','b')],
        dict(method='paired',conditions={'comparable':True},matched_pairs=[
            dict(target_sample_id='same-name',baseline_sample_id='same-name')]))
    assert result['method']=='not_comparable' and not result['matched_pairs']
    assert result['scope_audit']['rejected_pairs'][0]['reason']=='scope_mismatch'


def test_incomplete_product_context_does_not_pass_by_boolean():
    rows=[dict(metric_id=side,side=side,metric_kind='jank',metric_definition_id='external',
        definition_revision='1',sample_id='same',count=1,comparison_scope={}) for side in ('target','baseline')]
    assert comparison_contract(rows,dict(conditions={'comparable':True}))['method']=='not_comparable'


def test_metric_ledger_uses_standardized_not_raw_rates_and_reconciles():
    strata=[stratum('baseline','fast',90,900),stratum('baseline','slow',50,100),
            stratum('target','fast',5,100),stratum('target','slow',360,900)]
    records=[dict(metric_id=str(i),side=row['side'],metric_kind='jank',metric_definition_id='external',
        definition_revision='1',count=row['count']) for i,row in enumerate(strata)]
    context=dict(method='stratified_normalized',conditions={'comparable':True},strata=strata,
        exposure={side:dict(coverage_status='complete',opportunity_count=1000) for side in ('target','baseline')})
    contract=comparison_contract(records,context)
    assert contract['method']=='stratified_normalized'
    normalized=ledgers(records,contract)['normalized']
    assert normalized['eligible'] and abs(normalized['delta']+.055)<1e-12
    records[0]['count']+=1
    contract=comparison_contract(records,context)
    assert contract['method']=='not_comparable'
    assert 'stratum_aggregate_not_reconciled' in contract['reasons']
    assert not ledgers(records,contract)['normalized']['eligible']
