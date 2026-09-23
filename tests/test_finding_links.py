from perfsage.finding_links import link_findings


def test_upper_scope_merges_same_mechanism_not_titles_and_deduplicates_frames():
    from copy import deepcopy
    from perfsage.finding_links import aggregate_scope_findings
    from perfsage.problem_impact import estimate_impact
    p=dict(problem_id='one',title='same',scope={'app_name':'app','test_scene_name':'case','operation_ordinal':1},
           change_evidence={'kind':'more_calls','example_pairs':[]},action='check duplicate calls',
           evidence=[{'frame_key':'a','signature':['call','main',['root','measure']]}],impact=estimate_impact(['a'],[]))
    q=deepcopy(p); q['problem_id']='two'; q['scope']['operation_ordinal']=2
    q['impact']=estimate_impact(['a','b'],[])
    q['evidence'].append(dict(q['evidence'][0],frame_key='b'))
    original=deepcopy([p,q])
    result=aggregate_scope_findings([p,q],'test-case')
    assert len(result)==1
    assert result[0]['impact']['affected_frames']==2
    assert result[0]['impact']['expected_benefit_frames'] is None
    assert len(result[0]['source_locations'])==2
    assert 'operation_ordinal' not in result[0]['scope']
    assert [p,q]==original
    assert len(aggregate_scope_findings([p,q],'operation'))==2
    q['action']='check different mechanism'
    assert len(aggregate_scope_findings([p,q],'application'))==2
    q['action']=p['action']; q['scope']['test_scene_name']='another'
    assert len(aggregate_scope_findings([p,q],'test-case'))==2
    assert len(aggregate_scope_findings([p,q],'application'))==1


def test_merged_change_recalculates_over_all_frames_not_first_examples():
    from perfsage.finding_links import aggregate_scope_findings
    from perfsage.scoped_preview import evidence_summary
    from perfsage.problem_impact import estimate_impact
    problems=[]
    for op,values in enumerate(([20,21,22,70],[40,50])):
        evidence=[dict(frame_key=f'{op}-{i}',signature=['call','main',['root','decode']],
            explanation=dict(target={'total_ms':v,'mean_ms':v,'count':1},baseline={'total_ms':10,'mean_ms':10,'count':1}))
            for i,v in enumerate(values)]
        problems.append(dict(scope={'app_name':'A','operation_ordinal':op},action='check decode',
            evidence=evidence,impact=estimate_impact([e['frame_key'] for e in evidence],[]),
            change_evidence={'kind':'slower_calls','example_pairs':[dict(frame_key=e['frame_key'],**e['explanation']) for e in evidence[:3]]}))
    merged=aggregate_scope_findings(problems,'application')[0]
    assert merged['title']=='decode 经过时间增加 10～60 ms（执行/等待构成未明确）'
    assert '10～60 ms' in evidence_summary(merged)
    assert merged['impact']['affected_frames']==6


def test_links_use_frame_intersection_without_claiming_causality_or_expanding_impact():
    source=dict(problem_id='p',scope={'operation_ordinal':1},impact={'affected_frame_keys':['a','b','c']})
    detail=dict(problem_id='d',scope={'operation_ordinal':1},impact={'affected_frame_keys':['a','b','x']},wait_change_evidence={'kind':'runnable_increase'})
    other=dict(detail,problem_id='other',scope={'operation_ordinal':2})
    result=link_findings([source,detail,other])
    related=result[0]['related_changes']
    assert related['covered_frame_keys']==['a','b']
    assert related['remaining_frame_keys']==['a','b','c']
    assert len(related['links'])==1 and related['causal_claim'] is False
    assert result[0]['impact']==source['impact']
    assert 'related_changes' not in source


def test_presentation_keeps_unexplained_frames_and_deduplicates_only_identical_scope():
    from copy import deepcopy
    from perfsage.finding_links import organize_findings
    scope={'operation_ordinal':1,'test_scene_trial_id':'trial1'}
    coarse=dict(problem_id='resume',title='resume后增加',scope=scope,
                impact={'affected_frame_keys':['a','b','c'],'affected_frames':3})
    click=dict(coarse,problem_id='click',title='click后增加')
    detail=dict(problem_id='wait',title='Worker等待增加',scope=scope,
                impact={'affected_frame_keys':['a'],'affected_frames':1},wait_change_evidence={'kind':'wait'})
    other=dict(detail,problem_id='different-cause',change_evidence={'kind':'call'})
    original=deepcopy([coarse,click,detail,other])
    result=organize_findings([coarse,click,detail,other])
    assert len(result['problems'])==2  # same members do not merge different mechanisms
    assert result['problems'][0]['impact']['affected_frames']==1
    assert len(result['pending'])==1
    assert result['pending'][0]['frame_keys']==['b','c']
    assert len(result['pending'][0]['observations'])==2
    assert [coarse,click,detail,other]==original


def test_cross_trial_clues_not_attached_and_single_dataset_kept():
    from perfsage.finding_links import organize_findings
    coarse=dict(problem_id='p',scope={'test_scene_trial_id':'1'},impact={'affected_frame_keys':['a']})
    detail=dict(problem_id='d',scope={'test_scene_trial_id':'2'},impact={'affected_frame_keys':['a']},
                single_dataset_evidence={'examples':[{'profile':{'total_ms':30}}]})
    result=organize_findings([coarse,detail])
    assert result['pending'][0]['frame_keys']==['a']
    assert 'location_clues' not in result['problems'][0]


def test_unmatched_jank_clue_merges_across_executions_only():
    from copy import deepcopy
    from perfsage.finding_links import aggregate_cross_execution_clues
    from perfsage.problem_impact import estimate_impact
    first=dict(problem_id='a',title='无法配对',observation_kind='unmatched_jank',evidence=[],
        scope={'app_name':'app','test_scene_name':'case','operation_ordinal':'0','test_scene_trial_id':'one'},
        location={'interaction':{'kind':'click'}},impact=estimate_impact(['f1'],[]))
    second=deepcopy(first); second.update(problem_id='b',impact=estimate_impact(['f2'],[]))
    second['scope']['test_scene_trial_id']='two'
    concrete=deepcopy(first); concrete.update(problem_id='c',evidence=[{'frame_key':'f3'}])
    result=aggregate_cross_execution_clues([first,second,concrete])
    merged=next(item for item in result if item['problem_id']!='c')
    assert merged['impact']['affected_frames']==2
    assert merged['recurrence']['execution_count']==2
    assert 'test_scene_trial_id' not in merged['scope']
    assert next(item for item in result if item['problem_id']=='c')['evidence']
