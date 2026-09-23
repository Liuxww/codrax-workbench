from perfsage.problem_impact import estimate_impact, restrict_to_target_janks


def test_all_issue_types_count_only_target_janks_without_discarding_normal_evidence():
    measurements=[dict(frame_key=k,duration_ms=120,target_ms=40,baseline_ms=0,
                       confirmed_contribution=True) for k in ('normal','jank','baseline')]
    original=dict(impact=estimate_impact(['normal','jank','baseline','unknown'],measurements),
                  evidence=[{'frame_key':'normal'}])
    result=restrict_to_target_janks([original],{'jank','unknown'})[0]
    assert result['impact']['affected_frames']==2
    assert result['impact']['affected_frame_keys']==['jank','unknown']
    assert result['impact']['expected_benefit_frames']==1
    assert result['impact']['estimated_frame_count']==1
    assert result['impact']['unestimated_frame_keys']==['unknown']
    assert result['affected_jank_frames']==2
    assert result['evidence']==original['evidence']
    assert original['impact']['affected_frames']==4


def test_no_target_jank_never_inherits_full_frame_benefit():
    result=restrict_to_target_janks([dict(impact=estimate_impact(['normal'],[]))],set())[0]
    assert result['impact']['affected_frames']==0
    assert result['impact']['expected_benefit_frames'] is None


def test_complete_analysis_never_counts_normal_frames_as_affected(tmp_path):
    from test_operation_first import dataset
    from perfsage.analysis_state import AnalysisState
    from perfsage.unified_case_analysis import UnifiedCaseAnalyzer
    from perfsage.diagnosis_orchestrator import _frame_key
    data=dataset(count=200,janks=3)
    data['baseline']['frames']=[]
    result=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'state.db','test'),None).run(data)
    janks={_frame_key(r) for r in data['target']['jank_frames']}
    presence=next(p for p in result['problems'] if p.get('observation_kind')=='baseline_no_frames')
    assert presence['frame_presence_evidence']['target']==200
    assert presence['impact']['affected_frames']==3
    for problem in result['problems']:
        assert set(problem['impact']['affected_frame_keys']) <= janks


def test_saved_report_restricts_legacy_full_frame_impact(tmp_path):
    from test_provider_v2 import Provider
    from perfsage.provider_v2 import ProviderSession
    from perfsage.scoped_preview import generate_scope_previews, identity
    p=Provider()
    case=ProviderSession(p).load_case('case',mode='optimization')
    raw={'target':{'jank' if k=='jank_frames' else k:v for k,v in case['target'].items()}}
    keys=[identity(r) for r in raw['target']['frames']]
    finding=dict(problem_id='old',title='旧记录',scope={'app_name':'A','test_scene_name':'case'},
                 result_type='phenomenon',evidence=[],impact=estimate_impact(keys,[]))
    result=dict(problems=[finding],system_observations=[])
    generate_scope_previews(tmp_path,raw_tables=raw,analysis_results=[result])
    assert result['problems'][0]['impact']['affected_frames']==1
    assert result['problems'][0]['impact']['affected_frame_keys']==[identity(raw['target']['jank'][0])]
