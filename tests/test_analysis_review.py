from perfsage.analysis_review import build_review
from perfsage.problem_impact import estimate_impact


def problem(key,path,members):
    return dict(problem_id=key,result_type='phenomenon',impact=estimate_impact(members,[]),
        evidence=[dict(frame_key=k,signature=['call','main',path]) for k in members],action='检查具体调用')


def test_nested_problems_do_not_double_count_coverage_or_merge_causes():
    result=build_review([problem('parent',['doFrame','measure'],['a','b']),
                         problem('child',['doFrame','measure','text'],['a'])],{'a','b','c'})
    assert result['observed_frames']==2
    assert result['uncovered_frame_keys']==['c']
    assert result['confirmed_root_cause_frames']==0
    assert len(result['ranked_problem_ids'])==2
    assert result['relationships'][0]['frame_keys']==['a']
    assert result['relationships'][0]['causal_claim'] is False


def test_different_frames_never_infer_parent_child_relation():
    result=build_review([problem('p',['root'],['a']),problem('c',['root','child'],['b'])],{'a','b'})
    assert result['relationships']==[]


def test_concrete_evidence_is_ranked_before_broad_investigation_clue():
    concrete = problem('concrete',['root'],['a'])
    clue = dict(problem_id='clue', result_type='phenomenon',
        impact=estimate_impact(['a','b','c'],[]), evidence=[], action=None,
        interval_evidence={'kind':'click'})
    result = build_review([clue, concrete], {'a','b','c'})
    assert result['ranked_problem_ids'] == ['concrete','clue']
