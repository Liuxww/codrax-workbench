from perfsage.vnext.frame_comparison_scope import explicit_source_pairs


def test_explicit_pair_does_not_invent_business_or_pair_multiple_sources():
    sources=[dict(source_id='t',side='target'),dict(source_id='b',side='baseline')]
    assert explicit_source_pairs(sources,[{}])[0]['scope']=='frame_only'
    assert explicit_source_pairs(sources,[dict(operation_name='scroll')])==[]
    assert explicit_source_pairs(sources+[dict(source_id='other',side='baseline')],[])==[]
    assert explicit_source_pairs(sources[:1],[])==[]




