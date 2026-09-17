import pytest
from perfsage.analysis_state import AnalysisState
from perfsage.analysis_task_graph import AnalysisNode, AnalysisTaskGraph
from perfsage.problem_impact import estimate_impact


def test_benefit_modes_boundaries_and_unknown():
    rows = [dict(frame_key=str(i), duration_ms=d, target_ms=t, baseline_ms=b, confirmed_contribution=True)
            for i, (d, t, b) in enumerate([(130,40,0), (115,20,0), (160,30,0), (100,10,0), (90,10,0), (120,40,25)])]
    result = estimate_impact([r['frame_key'] for r in rows], rows)
    assert result['affected_frames'] == 6 and result['expected_benefit_frames'] == 2
    assert estimate_impact(['5'], rows, 'optimization')['expected_benefit_frames'] == 1
    assert estimate_impact(['missing'], rows)['expected_benefit_frames'] is None
    assert estimate_impact(['0','missing'], rows)['estimate_status'] == 'partial'
    assert estimate_impact(['0','0'], rows)['affected_frames'] == 1


@pytest.mark.parametrize('value', [float('nan'), -1, True, 300, None])
def test_invalid_contributions_are_not_capped_or_counted(value):
    row = dict(frame_key='a', duration_ms=120, target_ms=value, baseline_ms=0, confirmed_contribution=True)
    assert estimate_impact(['a'], [row])['expected_benefit_frames'] is None


def test_parallel_cpu_sum_not_accepted_as_contribution():
    row = dict(frame_key='a', duration_ms=130, target_ms=40, confirmed_contribution=False)
    assert estimate_impact(['a'], [row], 'optimization')['expected_benefit_frames'] is None
    with pytest.raises(ValueError, match='duplicate'):
        estimate_impact(['a'], [row,row])


def test_catalog_has_exact_coverage_and_never_drops_failures(tmp_path):
    state = AnalysisState(tmp_path/'state.db', 'version-pair')
    entries = [dict(frame_key=str(i), scope={'case': 'one'}) for i in range(4)]
    state.register_frames(entries)
    state.mark_frame('0', 'explained', 'trace_facts')
    state.mark_frame('1', 'phenomenon', 'deterministic_check')
    state.mark_frame('2', 'failed', 'codrax')
    state.register_frames(entries)
    coverage = state.coverage()
    assert coverage['total'] == coverage['planned'] == sum(coverage['counts'].values()) == 4
    assert set(coverage['counts'].values()) == {1}
    with pytest.raises(ValueError, match='catalog changed'):
        state.register_frames(entries[:2])
    assert state.coverage() == coverage
    with pytest.raises(ValueError, match='not registered'):
        state.mark_frame('new', 'explained', 'codrax')


def test_deterministic_route_never_calls_selector_and_resume_hits_cache(tmp_path):
    state = AnalysisState(tmp_path/'state.db', 'pair')
    calls = []
    def first(ctx):
        calls.append('first')
        return dict(context=ctx, next='verify')
    def verify(ctx):
        calls.append('verify')
        return dict(context=ctx)
    def forbidden(*args):
        pytest.fail('deterministic path must not call selector')
    nodes = [AnalysisNode('first','scan',first,successors=('verify',)),
             AnalysisNode('verify','check all members',verify,verification=True)]
    graph = AnalysisTaskGraph(nodes,state,forbidden,max_exploration_steps=1)
    assert graph.run('p','first',{'evidence':{}})['stop_reason'] == 'completed'
    assert graph.run('p','first',{'evidence':{}})['stop_reason'] == 'completed'
    assert calls == ['first','verify']
    nodes[1] = AnalysisNode('verify','check',verify,version='2',verification=True)
    AnalysisTaskGraph(nodes,state).run('p','first',{'evidence':{}})
    assert calls == ['first','verify','verify']


def test_failure_resume_only_unfinished_nodes(tmp_path):
    state = AnalysisState(tmp_path/'state.db', 'pair')
    calls = []
    def first(ctx):
        calls.append('first')
        return dict(context=ctx,next='last')
    def last(ctx):
        calls.append('last')
        if calls.count('last') == 1:
            raise RuntimeError('failure')
        return dict(context=ctx)
    nodes=[AnalysisNode('first','scan',first,successors=('last',)), AnalysisNode('last','finish',last)]
    assert AnalysisTaskGraph(nodes,state).run('p','first',{})['stop_reason'].startswith('node_failed')
    assert AnalysisTaskGraph(nodes,state).run('p','first',{})['stop_reason'] == 'completed'
    assert calls == ['first','last','last']


@pytest.mark.parametrize('selection', ['invented', {'next':'a'}, None])
def test_llm_cannot_invent_or_execute_invalid_steps(tmp_path,selection):
    executed=[]
    def choose(ctx): return dict(context=ctx,candidates=['a','b'])
    def action(ctx): executed.append(True); return dict(context=ctx)
    nodes=[AnalysisNode('choose','choose',choose,successors=('a','b')),
           AnalysisNode('a','a',action),AnalysisNode('b','b',action)]
    graph=AnalysisTaskGraph(nodes,AnalysisState(tmp_path/'state.db','pair'),lambda *args:selection)
    assert graph.run('p','choose',{})['stop_reason']=='invalid_candidate'
    assert not executed


def test_two_decisions_only_after_new_evidence_and_shared_lineage(tmp_path):
    state=AnalysisState(tmp_path/'state.db','pair')
    calls=[]
    def choice(ctx): return dict(context=ctx,candidates=['a','b'])
    def done(ctx): return dict(context=ctx)
    def select(evidence,candidates): calls.append(evidence); return 'a'
    graph=AnalysisTaskGraph([AnalysisNode('choose','choose',choice,successors=('a','b')),
        AnalysisNode('a','a',done),AnalysisNode('b','b',done)],state,select)
    for problem,value in [('p',1),('child',1),('child',2)]:
        assert graph.run(problem,'choose',{'evidence':{'v':value}},lineage='p')['stop_reason']=='completed'
    assert len(calls)==2
    assert graph.run('child','choose',{'evidence':{'v':3}},lineage='p')['stop_reason']=='decision_limit'


def test_loop_converges(tmp_path):
    def loop(ctx): return dict(context=ctx,next='loop')
    graph=AnalysisTaskGraph([AnalysisNode('loop','loop',loop,successors=('loop',))],AnalysisState(tmp_path/'s.db','x'))
    assert graph.run('p','loop',{})['stop_reason']=='no_progress'
