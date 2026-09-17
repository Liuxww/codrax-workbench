from perfsage.analysis_state import AnalysisState
from perfsage.analysis_task_graph import AnalysisNode, AnalysisTaskGraph


def test_clear_strategy_never_calls_model(tmp_path):
    def forbidden(*args):
        raise AssertionError('LLM must not be used')
    nodes = [AnalysisNode(n, n, lambda c: {'context': c}) for n in ['scan', 'inspect']]
    graph = AnalysisTaskGraph(nodes, AnalysisState(tmp_path/'s.db','x'), forbidden,
        routes=lambda node,ctx: {'next':'inspect'} if node=='scan' else {})
    result = graph.run('p','scan',{'evidence':{}})
    assert result['stop_reason'] == 'completed'
    assert any(e.get('next_step') == 'inspect' for e in result['events'])


def test_strategy_ambiguity_model_can_only_select_registered_candidate(tmp_path):
    nodes = [AnalysisNode(n,n,lambda c: {'context': c}) for n in ['scan','a','b']]
    graph = AnalysisTaskGraph(nodes, AnalysisState(tmp_path/'s.db','x'), lambda *_:'invented',
        routes=lambda node,ctx: {'candidates':['a','b']} if node=='scan' else {})
    assert graph.run('p','scan',{'evidence':{}})['stop_reason']=='invalid_candidate'


def test_strategy_steps_cannot_return_routes(tmp_path):
    nodes=[AnalysisNode('a','a',lambda c:{'context':c,'next':'a'})]
    graph=AnalysisTaskGraph(nodes,AnalysisState(tmp_path/'s.db','x'),routes=lambda *_:{})
    assert graph.run('p','a',{})['stop_reason']=='node_failed:ValueError'
