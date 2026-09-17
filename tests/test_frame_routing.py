from perfsage.frame_routing import CodraxEligibilityPolicy,RoutingFrameHandler


def test_only_explicit_unknown_not_missing_or_known():
    policy=CodraxEligibilityPolicy('source',['unknown'])
    review={'status':'phenomenon'}
    assert policy.reason({'source':'unknown'},review)=='oss_unknown'
    for row in ({},{'source':None},{'source':''},{'source':'workload'}):
        assert policy.reason(row,review) is None
    assert policy.reason({'source':'unknown'},{'status':'explained'}) is None


def test_absence_of_support_is_not_counterevidence():
    policy=CodraxEligibilityPolicy('source',['unknown'])
    assert policy.reason({'source':'workload'},{'status':'phenomenon','reference_contradictions':[{'reference':'workload','verified':True}]}) is None
    assert policy.reason({'source':'workload'},{'status':'phenomenon','reference_contradictions':[{'reference':'workload','counterevidence':['measurement'],'verified':True}]})=='verified_reference_contradiction'


def test_router_runs_review_before_codrax_and_records_actual_route():
    calls=[]
    def review(*_): calls.append('review'); return {'status':'phenomenon'}
    def codrax(*_): calls.append('codrax'); return {'status':'phenomenon','evidence':[]}
    router=RoutingFrameHandler(review,codrax,CodraxEligibilityPolicy('source',['unknown']))
    result=router({'frame_key':'a'},{'source':'unknown'})
    assert calls==['review','codrax'] and result['executed_route']=='codrax'


def test_cause3_preferred_cause2_only_when_missing():
    policy=CodraxEligibilityPolicy(['cause_3','cause_2'],['unknown'])
    review={'status':'phenomenon'}
    assert policy.reason({'cause_3':'known','cause_2':'unknown'},review) is None
    for missing in (None,'','  ',float('nan')):
        assert policy.reason({'cause_3':missing,'cause_2':'unknown'},review)=='oss_unknown'


def test_confirmed_contract_unknown_uses_cause2_substring_independently():
    policy=CodraxEligibilityPolicy.from_oss_contract()
    assert policy.reason({'cause_3':'some detail','cause_2':'当前未知问题'},{'status':'phenomenon'})=='oss_unknown'
    assert policy.reason({'cause_3':'未知','cause_2':'已知类别'},{'status':'phenomenon'}) is None


def test_reference_and_unknown_are_independent_and_empty_is_not_unknown():
    policy=CodraxEligibilityPolicy.from_oss_contract()
    row={'cause_3':'具体参考结论','cause_2':'未知原因'}
    assert policy.reference_conclusion(row)=='具体参考结论'
    assert policy.reason(row,{'status':'phenomenon'})=='oss_unknown'
    assert policy.reason(row,{'status':'explained'}) is None
    for value in (None,'','  ',float('nan')):
        row={'cause_3':value,'cause_2':'已知原因'}
        assert policy.reference_conclusion(row)=='已知原因'
        assert policy.reason(row,{'status':'phenomenon'}) is None
    for row in ({},{'cause_2':None},{'cause_2':''},{'cause_2':float('nan')}):
        assert policy.reason(row,{'status':'phenomenon'}) is None


def test_unknown_substrings_require_explicit_nonempty_tokens():
    import pytest
    for tokens in ('未知',[],['']):
        with pytest.raises(ValueError,match='unknown_contains'):
            CodraxEligibilityPolicy('cause_2',unknown_contains={'cause_2':tokens})
