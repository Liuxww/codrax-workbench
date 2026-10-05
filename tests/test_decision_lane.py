from copy import deepcopy
from perfsage.stage_cache_vnext import StageCache
from perfsage.vnext.catalog import Catalog
from perfsage.vnext import decision_lane as lane


def build_lane(monkeypatch,tmp_path):
    calls=[]
    monkeypatch.setenv('SYNTHETIC_DECISION_KEY','synthetic')
    config={'investigation':{'policy':'hybrid','decision_provider':{'enabled':True,'endpoints':[
        {'id':'fake','url':'https://example.invalid','model':'synthetic','api_key_env':'SYNTHETIC_DECISION_KEY'}]}},
        'constraints':{},'budgets':{}}
    def propose(endpoint,context,timeout):
        calls.append(('proposal',context))
        return dict(schema_version='investigation-decision/1',context_revision=context['context_revision'],
            action='query',tool_id='query_thread',arguments=dict(thread_id=10,start_ns=0,end_ns=10_000),
            evidence_refs=['frame'])
    monkeypatch.setattr(lane,'propose_investigation',propose)
    finding=dict(observation_id='obs',source_id='s',side='target',metric_kind='jank',thread_id=10,
        start_ns=0,end_ns=10_000,selection={'selected':True},result={'states_ns':{'sleep':10000}},
        hypotheses=[{'mechanism':'sleep_dependency','status':'insufficient'}])
    source={'source_id':'s','sha256':'synthetic'}
    def query(raw,queries,backend):
        calls.append(('query',queries))
        return [dict(states_ns={'running':10000},functions=[{'name':'draw','id':1}])]
    def analyze(finding,constraints,policy):
        roots=[dict(mechanism='function_load',function='draw',status='supported')]
        return dict(hypotheses=roots,validation_hypotheses=roots,records=[{'id':'decision'}],candidate=None)
    catalog=Catalog(tmp_path/'catalog.sqlite');cache=StageCache(tmp_path/'cache.sqlite')
    def run(row,settings=config):
        return lane.run_lane(tmp_path,[row],settings,catalog,{'s':{}},{'s':source},cache,query,analyze,{},lambda:False)
    return finding,config,calls,run


def test_lane_queries_actual_port_replays_cache_and_invalidates_only_conclusions(monkeypatch,tmp_path):
    finding,config,calls,run=build_lane(monkeypatch,tmp_path);original=deepcopy(finding)
    finding['llm_candidates']=[{'conclusion':'guess'}]
    assert run(finding)
    assert calls[1][0]=='query' and calls[1][1][0]['thread_id']==10
    assert finding['hypotheses'][0]==original['hypotheses'][0]
    assert finding['hypotheses'][1]['function']=='draw' and finding['hypotheses'][1]['supplementary']
    assert finding['superseded_evidence_conclusions'][0]['status']=='needs_revalidation'
    assert not finding.get('invalidated_conclusions')
    assert 'llm_candidates' not in finding and finding['investigation_evidence']
    assert run(original)
    assert len([c for c in calls if c[0]=='query'])==1
    assert original['investigation_decision']['judgment']=='supported'


def test_supported_fact_stays_first_unless_explicit_conflicting_evidence(monkeypatch,tmp_path):
    finding,config,calls,run=build_lane(monkeypatch,tmp_path)
    finding['hypotheses']=[dict(mechanism='function_load',function='original',status='supported')]
    assert not run(finding) and not calls
    finding['evidence_conflicts']=['new bounded evidence']
    assert run(finding)
    assert not finding.get('invalidated_conclusions')
    assert finding['hypotheses'][0]['function']=='original'


def test_partial_and_illegal_queries_do_not_prove_causality(monkeypatch,tmp_path):
    finding,config,calls,run=build_lane(monkeypatch,tmp_path)
    for end in (5000,20000):
        def propose(endpoint,ctx,timeout):
            return dict(schema_version='investigation-decision/1',context_revision=ctx['context_revision'],
                action='query',tool_id='query_thread',arguments=dict(thread_id=10,start_ns=0,end_ns=end),evidence_refs=['frame'])
        monkeypatch.setattr(lane,'propose_investigation',propose)
        row=deepcopy(finding);assert not run(row)
        assert row['hypotheses'][0]['status']=='insufficient'
    assert len([c for c in calls if c[0]=='query'])==1


def test_hybrid_without_model_queries_local_facts_without_network(monkeypatch,tmp_path):
    finding,config,calls,run=build_lane(monkeypatch,tmp_path)
    original=deepcopy(finding)
    config['investigation']['decision_provider']={'enabled':False}
    assert run(finding)
    assert [name for name,_ in calls]==['query']
    assert finding['hypotheses'][1]['status']=='supported'
    assert run(original)
    assert original['hypotheses'][1]['status']=='supported'
    assert [name for name,_ in calls]==['query']
