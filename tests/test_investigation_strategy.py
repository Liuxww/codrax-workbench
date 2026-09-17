from perfsage.investigation_strategy import assess_evidence,InvestigationStrategy


def test_unknown_is_not_negative_and_observed_can_be_partial():
    result=assess_evidence({'evidence':{'values_by_frame':{'a':[1],'b':[],'c':[]},
        'complete_by_frame':{'a':False,'b':True,'c':False}}})['context']
    assert result['assessment']==dict(status='feature_observed',observed_frame_keys=['a'],
        negative_frame_keys=['b'],unknown_frame_keys=['a','c'])
    assert InvestigationStrategy()('assess',result)=={'next':'aggregate'}


def test_no_feature_stops_without_other_tree_or_llm():
    for complete,status in [(True,'feature_not_observed'),(False,'facts_incomplete')]:
        ctx=assess_evidence({'evidence':{'values_by_frame':{'a':[]},'complete_by_frame':{'a':complete}}})['context']
        assert ctx['assessment']['status']==status
        assert InvestigationStrategy()('assess',ctx)=={}
