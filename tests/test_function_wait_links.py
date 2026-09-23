from copy import deepcopy
from types import SimpleNamespace
from examples.function_change_fixture import call_record
from perfsage.function_wait_links import resolve_function_waits, overlap_pairs
from perfsage.thread_work_followup import inspect_thread_work


def node(name, tid, a, b, states, children=()):
    return dict(node_id=name,thread_id=tid,thread_name=name,dependency_start_time_us=a,
        dependency_end_time_us=b,scheduler_slices=[],scheduler_totals_us=states,children=list(children))


def fixture():
    call=call_record(2,4)
    for n in call['raw_facts'][0]['threads'][0]['roots'][0]['children']:
        n.update(running_time_ms=0,runnable_time_ms=0,sleep_time_ms=4,
                 uninterruptible_sleep_time_ms=0,io_wait_time_ms=0)
    first=node('A',2,0,4000,{'sleep':4000},[node('CPU',3,1000,3000,{'running':2000})])
    second=node('B',4,4000,8000,{'runnable':4000})
    unrelated=node('Elsewhere',6,9000,10000,{'running':1000})
    root=node('main',1,0,10000,{'sleep':8000},[first,second,unrelated])
    wrong=node('other-main',99,0,10000,{},[node('WrongThread',7,0,4000,{'running':4000})])
    wake=dict(status='available',complete=True,raw_facts=[dict(schema_version='frame_wakeup_tree/0.1',
        direction='blocked_thread_to_upstream_dependency',roots=[root,wrong])])
    cache={('target','t','frame_call_tree'):call}
    batches=[]
    def batch(requests,data):
        batches.append(requests)
        for request in requests:
            cache[request]=deepcopy(wake)
    reader=SimpleNamespace(_cache=cache,_query_many=batch)
    data=dict(target_by_key={'t':dict(trace_path_id='trace',thread_id=1)},baseline_by_key={},matches={})
    p=dict(problem_id='p',action='',evidence=[dict(frame_key='t',signature=['call','main',['doFrame','UI_Measure']])])
    return [p],reader,data,batches


def test_exact_sleep_totals_still_query_once_and_recurse_every_matching_branch():
    findings,reader,data,batches=fixture()
    findings,audit=resolve_function_waits(findings,reader,data)
    assert batches==[[('target','t','frame_wakeup_tree')]]
    records=findings[0]['function_wait_evidence']
    assert [r['dependency_threads'] for r in records]==[['A'],['B']]
    assert [(e['path'],e['state']) for e in records[0]['wait_explanation']['state_analysis']]==[
        (['UI_Measure','A'],'sleep'),(['UI_Measure','A','CPU'],'running')]
    assert records[1]['wait_explanation']['state_analysis'][0]['state']=='runnable'
    assert not any(r['causal_claim'] for r in records)
    assert audit['parsed_wakeup_trees']==1 and audit['parsed_call_trees']==1
    resolve_function_waits(findings,reader,data)
    assert len(batches)==1


def test_repeated_findings_share_parse_and_queries_and_work_interval():
    findings,reader,data,batches=fixture()
    findings=[dict(deepcopy(findings[0]),problem_id=str(i)) for i in range(200)]
    resolved,audit=resolve_function_waits(findings,reader,data)
    assert audit['parsed_call_trees']==1 and audit['parsed_wakeup_trees']==1
    assert audit['matched_intervals']==2
    queried=[]
    def extract(requests):
        queried.extend(requests)
        return [dict(error=None,payload={'function_trees':[]}) for r in requests]
    reader.trace_provider=SimpleNamespace(extract_threads=extract)
    inspect_thread_work(resolved,reader,data)
    assert queried==[dict(side='target',trace_id='trace',thread_id=3,start_time_us=1000,end_time_us=3000)]


def test_partial_dependency_totals_not_prorated_and_missing_upstream_visible():
    findings,reader,data,batches=fixture()
    nodes=reader._cache[('target','t','frame_call_tree')]['raw_facts'][0]['threads'][0]['roots'][0]['children']
    nodes[0].update(start_time_us=1000,duration_us=2000,sleep_time_ms=2)
    nodes[1].update(start_time_us=11000,duration_us=4000)
    resolved,_=resolve_function_waits(findings,reader,data)
    first,second=resolved[0]['function_wait_evidence']
    assert first['wait_explanation']['state_analysis'][0]['status']=='missing_states'
    assert first['wait_explanation']['state_analysis'][0]['node']['states_ms']=={}
    assert first['wait_explanation']['state_analysis'][1]['path'][-1]=='CPU'
    assert first['wait_explanation']['state_analysis'][1]['duration_ms']==2
    assert second['status']=='no_overlapping_dependency'
    assert second['dependency_threads']==[]


def test_late_interval_sleep_uses_actual_instances_without_call_tree():
    findings,reader,data,batches=fixture()
    reader._cache.clear()
    p=dict(problem_id='late',evidence=[],function_wait_intervals=[dict(side='target',frame_keys=['t'],
        thread_id=1,function_name='lateFunction',start_time_us=4000,end_time_us=8000,sleep_time_ms=4)])
    resolved,audit=resolve_function_waits([p],reader,data)
    assert audit['parsed_call_trees']==0 and len(batches)==1
    assert resolved[0]['function_wait_evidence'][0]['dependency_threads']==['B']
    from perfsage.scoped_preview import evidence_tables
    html=evidence_tables(resolved[0],'difference')
    assert 'lateFunction' in html and '4000～8000' in html and 'runnable' in html


def test_running_only_does_not_query_and_incomplete_wakeup_is_unknown():
    findings,reader,data,batches=fixture()
    for n in reader._cache[('target','t','frame_call_tree')]['raw_facts'][0]['threads'][0]['roots'][0]['children']:
        n.update(sleep_time_ms=0,running_time_ms=4)
    _,audit=resolve_function_waits(findings,reader,data)
    assert not batches and audit['requested_frames']==0
    findings,reader,data,batches=fixture()
    reader._cache[('target','t','frame_wakeup_tree')]=dict(status='error',complete=False)
    result,_=resolve_function_waits(findings,reader,data)
    assert all(r['status']=='wakeup_unavailable' for r in result[0]['function_wait_evidence'])


def test_sweep_half_open_boundaries_and_large_sparse_join():
    left=[(i*10,i*10+3,i) for i in range(10000)]
    right=[(i*10+3,i*10+6,i) for i in range(10000)]
    assert list(overlap_pairs(left,right))==[]
    right=[(i*10+2,i*10+4,i) for i in range(10000)]
    assert list(overlap_pairs(left,right))==[(i,i) for i in range(10000)]


def test_official_pipeline_revisits_late_sleep_and_extracts_upstream_work(tmp_path,monkeypatch):
    from test_operation_first import dataset,Recording
    from perfsage.analysis_state import AnalysisState
    from perfsage.unified_case_analysis import UnifiedCaseAnalyzer
    import perfsage.interval_investigation as intervals
    context=dataset(count=8,janks=1)
    class Provider(Recording):
        def __init__(self,data):
            super().__init__(data)
            self.work=[]
        def extract_threads(self,requests):
            self.work.extend(requests)
            return [dict(error=None,payload=dict(function_trees=[dict(function_name='actualWork',
                start_time_us=r['start_time_us'],duration_us=r['end_time_us']-r['start_time_us'],
                running_time_ms=(r['end_time_us']-r['start_time_us'])/1000,children=[])])) for r in requests]
    def late(findings,reader,data):
        p=dict(problem_id='late-stage-sleep',title='Late Sleep',scope=dict(app_name='Reader',test_scene_name='Browse',operation_ordinal=1),
            evidence=[],impact=dict(affected_frames=1,affected_frame_keys=['target::frame-0']),
            function_wait_intervals=[dict(side='target',frame_keys=['target::frame-0'],thread_id=100,
                function_name='lateFunction',start_time_us=100000,end_time_us=110000,sleep_time_ms=5)])
        return findings+[p],{}
    monkeypatch.setattr(intervals,'investigate_intervals',late)
    provider=Provider(context)
    analyzer=UnifiedCaseAnalyzer(AnalysisState(tmp_path/'s.db','test'),provider)
    result=analyzer.run(context)
    p=next(p for p in result['problems'] if p['problem_id']=='late-stage-sleep')
    assert p['function_wait_evidence'][0]['dependency_threads']==['FrameWorker_1']
    assert any(r['thread_id']==200 for r in provider.work)
    assert 'actualWork' in p['action']
    assert result['function_wait_resolution']['matched_intervals']>=1
    calls=len(provider.calls); work=len(provider.work)
    resumed=analyzer.run(context)
    assert len(provider.calls)==calls and len(provider.work)==work
    assert resumed['problems']==result['problems']
