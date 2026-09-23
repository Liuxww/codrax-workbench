from copy import deepcopy
from perfsage.finding_projection import finding_hierarchy
from perfsage.report_integration import attach_unified_case_analyses
from perfsage.scoped_preview import problem_focus


def finding(pid, case='case', op=1, frames=('f1',), duration=10):
    return dict(problem_id=pid, title='Worker等待增加',
        scope=dict(app_name='app', test_scene_name=case, operation_ordinal=op),
        impact=dict(affected_frames=len(frames), affected_frame_keys=list(frames)),
        wait_change_evidence=dict(kind='running_increase'),
        action='检查Worker计算任务',
        evidence=[dict(frame_key=k, signature=['wait','main','Worker'], value_us=duration*1000) for k in frames])


def report(problems):
    return attach_unified_case_analyses({'overview':{}}, [dict(
        schema_version='unified_case_analysis/0.1',problems=problems)])


def test_deeper_operation_focus_is_the_only_source_for_all_parent_summaries():
    shallow=finding('shallow',frames=('f1','f2'))
    shallow.update(title='主线程等待增加', change_evidence=dict(kind='slower_calls'))
    deeper=finding('deep',frames=('f1','f2'))
    deeper.update(title='Worker计算任务阻塞主线程',parent_feature_id='shallow',
                  wait_cause_evidence=dict(causal_claim=True))
    original=deepcopy([shallow,deeper])
    hierarchy=finding_hierarchy(original)
    for level in hierarchy:
        assert [p['problem_id'] for p in hierarchy[level]]==['deep']
    assert '主线程等待增加' not in problem_focus(original)
    result=report(original)
    for level, cards in result['progressive_diagnosis']['scope_views'].items():
        assert [c['issue_case_id'] for c in cards]==['deep'],level
    assert result['overview']['core_issues'][0]['root_cause']==deeper['title']
    assert original==[shallow,deeper]


def test_stepwise_rollup_preserves_leaf_sources_and_deduplicates_impact():
    rows=[finding('one',frames=('a','shared')),finding('two',op=2,frames=('shared','b')),
          finding('three',case='other',frames=('c',))]
    hierarchy=finding_hierarchy(rows)
    assert len(hierarchy['operation'])==3
    assert len(hierarchy['test-case'])==2
    app,=hierarchy['application']
    assert app['impact']['affected_frames']==4
    assert {s['problem_id'] for s in app['source_locations']}=={'one','two','three'}
    assert {s['scope']['test_scene_name'] for s in app['source_locations']}=={'case','other'}
    result=report(rows)
    assert result['overview']['core_issues'][0]['affected_frames']==4
    assert len(result['overview']['core_issues'][0]['main_atom_operations'])==3
    assert result['progressive_diagnosis']['scope_views']['overview']==result['progressive_diagnosis']['scope_views']['application']


def test_all_pages_feed_parents_and_duration_breaks_equal_frame_counts():
    rows=[]
    for i in range(5):
        p=finding(str(i),op=i,frames=(str(i),),duration=i+1)
        p['action']='check '+str(i)  # different mechanisms must not merge
        rows.append(p)
    hierarchy=finding_hierarchy(rows)
    for level in hierarchy:
        assert [p['problem_id'] for p in hierarchy[level]]==['4','3','2','1','0']
    result=report(rows)
    assert len(result['overview']['core_issues'])==5
    assert [c['issue_case_id'] for c in result['progressive_diagnosis']['scope_views']['application']]==['4','3','2','1','0']


def test_same_title_does_not_merge_different_mechanisms_at_operation_level():
    a=finding('a')
    b=finding('b',frames=('f2',))
    b['evidence'][0]['signature']=['wait','main','OtherWorker']
    for level, problems in finding_hierarchy([a,b]).items():
        assert len(problems)==2,level


def test_unresolved_operation_does_not_reappear_in_parent_findings():
    p=finding('unknown')
    p['scope']['atom_scene_operation']='unknown'
    assert all(not rows for rows in finding_hierarchy([p]).values())


def test_rendered_scope_focus_matches_overview_and_has_detail_targets(tmp_path):
    import json
    import re
    from examples.full_analysis_provider import FullAnalysisProvider
    from perfsage.scoped_preview import generate_scope_previews, identity
    provider=FullAnalysisProvider()
    raw={side:{key:df.to_dict('records') for key,df in tables.items()}
         for side,tables in provider.tables.items()}
    frame=raw['target']['jank'][0]
    operation=next(op for op in raw['target']['operations'] if op['operation_id']==frame['operation_id'])
    p=finding('shallow',frames=(identity(frame),))
    p['scope']=dict(app_name=frame['application_name'], test_scene_name=frame['test_case_name'],
        operation_ordinal=operation['operation_index'], atom_scene_operation=operation['operation_name'])
    p['title']='SHALLOW_SYMPTOM'
    q=deepcopy(p)
    q.update(problem_id='deep',title='DEEP_MECHANISM',parent_feature_id='shallow',
             wait_cause_evidence=dict(causal_claim=True))
    analysis=dict(schema_version='unified_case_analysis/0.1',scope=p['scope'],problems=[p,q])
    generate_scope_previews(tmp_path,raw_tables=raw,analysis_results=[analysis])
    pages=json.loads((tmp_path/'scope_fragments.json').read_text(encoding='utf-8'))['pages']
    for level,html in pages.items():
        titles=re.findall(r'class="focus-title" href="#([^"]+)">([^<]+)</a>',html)
        assert [title for _,title in titles]==['DEEP_MECHANISM'],level
        for anchor,_ in titles:
            assert 'id="'+anchor+'"' in html
    merged=attach_unified_case_analyses({'overview':{}},[analysis])
    assert [p['root_cause'] for p in merged['overview']['core_issues']]==['DEEP_MECHANISM']
