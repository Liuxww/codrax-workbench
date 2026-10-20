from perfsage.vnext.legacy_report_adapter import _pattern_detail, _pattern_title


def finding(identity,selected=True):
    return {'observation_id':identity,'side':'target','metric_kind':'jank',
            'selection':{'selected':selected}}


def pattern(identity,members,risk=2.0,reportable=True):
    return {'id':identity,'title':identity,'kind':'function_change_pattern',
            'affected_observation_ids':members,'reportable':reportable,
            'counterexample_validation':{'relative_risk':risk}}






def test_report_hides_internal_risk_and_overlap_accounting():
    row={'kind':'resource_concentration_pattern','affected_frames':2,'population_frames':13,
         'target':{'median_value':55.82,'unit':'ms/帧'},
         'delta':{'median_value':55.82,'unit':'ms/帧'},
         'evidence':{'characteristic_range':'Measure阶段','cohort_median':0,'robust_limit':.1},
         'counterexample_validation':{'reportable':True,'normal_hits':0,'normal_total':77,
                                      'relative_risk':27.9}}
    detail=_pattern_detail(row,{'pattern_id':'p1','affected_jank_frames':2,
                                'exclusive_frames':2,'overlap_frames':0})
    assert detail=='涉及2帧；集中在Measure阶段'
    assert all(term not in detail for term in ('风险','独占','重叠'))


def test_cached_vague_pattern_titles_are_projected_to_precise_vocabulary():
    io={'kind':'resource_concentration_pattern','title':'IO等待在部分丢帧集中偏高',
        'delta':{'median_value':55.82,'unit':'ms/帧'},'evidence':{'direction':'high'}}
    cpu={'kind':'resource_concentration_pattern','title':'render线程CPU竞争在部分丢帧集中偏高',
         'delta':{'median_value':8,'unit':'ms/帧'},'evidence':{'direction':'high'}}
    assert _pattern_title(io)=='IO等待时长增加55.82ms'
    assert _pattern_title(cpu)=='render线程CPU竞争时长增加8ms'
