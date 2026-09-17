from perfsage.frame_feedback import apply_frame_feedback


def test_validated_causes_count_every_frame_and_use_attributed_delta_once():
    analysis={'mode':'difference','problems':[]}
    cause=dict(cause='specific problem',source='codrax_validated',impact_ms=30,perfsage_category='io')
    frames=[dict(frame_key=k,status='explained',detail={'root_causes':[cause,cause]}) for k in ('a','b')]
    rows={k:dict(function_cost=cost,app_name='app',test_scene_name='case',operation_ordinal=1) for k,cost in [('a',120),('b',150)]}
    result=apply_frame_feedback(analysis,{'frames':frames,'coverage':{}},rows)
    assert len(result['problems'])==1
    impact=result['problems'][0]['impact']
    assert impact['affected_frames']==2 and impact['expected_benefit_frames']==1
    assert result['review']['confirmed_root_cause_frames']==2
    assert analysis['problems']==[]


def test_unknown_or_oversized_attribution_not_fabricated_as_benefit():
    for duration in (None,500):
        cause=dict(cause='problem',source='codrax_validated',impact_ms=duration)
        result=apply_frame_feedback({'mode':'difference','problems':[]},
            {'frames':[dict(frame_key='a',status='explained',detail={'root_causes':[cause]})],'coverage':{}},
            {'a':dict(function_cost=120)})
        assert result['problems'][0]['impact']['affected_frames']==1
        assert result['problems'][0]['impact']['expected_benefit_frames'] is None


def test_same_label_different_evidence_or_responsibility_must_not_merge():
    causes=[dict(cause='measure高负载',source='codrax_validated',impact_ms=30,
                 context={'phase_name':'measure','extensions':{'responsibility':owner}},evidence=evidence)
            for owner,evidence in [('text','重复测量文本'),('layout','重复计算布局'),('text','重复测量文本')]]
    rows={str(i):dict(function_cost=120,app_name='app',test_scene_name='case',operation_ordinal=1) for i in range(3)}
    frames=[dict(frame_key=str(i),status='explained',detail={'root_causes':[cause]}) for i,cause in enumerate(causes)]
    result=apply_frame_feedback({'mode':'difference','problems':[]},{'frames':frames,'coverage':{}},rows)
    assert sorted(p['impact']['affected_frames'] for p in result['problems'])==[1,2]
    assert result['review']['confirmed_root_cause_frames']==3
    assert len(apply_frame_feedback(result,{'frames':frames,'coverage':{}},rows)['problems'])==2


def test_report_displays_actual_cause_evidence_and_attribution():
    from perfsage.case_batch_report import evidence_text
    cause=dict(cause='实际问题',source='codrax_validated',impact_ms=30,evidence='同一资源重复读取5次')
    result=apply_frame_feedback({'mode':'difference','problems':[]},
        {'frames':[dict(frame_key='a',status='explained',detail={'root_causes':[cause]})],'coverage':{}},
        {'a':dict(function_cost=120)})
    text=evidence_text(result['problems'][0])
    assert '重复读取5次' in text and '30' in text and '后校验通过' not in text
