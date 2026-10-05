from perfsage.vnext.catalog import Catalog
from perfsage.vnext.decision_investigation import InvestigationTool,investigate


def context():return dict(evidence_ids=['ev'],evidence_snapshot='snapshot',constraints={})


def proposal(ctx,tool='query',**extra):
    return dict(schema_version='investigation-decision/1',context_revision=ctx['context_revision'],
                action='query',tool_id=tool,arguments={'thread_id':10},evidence_refs=['ev'],**extra)


def test_real_registered_query_path_and_no_model_causal_promotion(tmp_path):
    calls=[];catalog=Catalog(tmp_path/'c.sqlite')
    def validate(args,ctx):
        if args!={'thread_id':10}:raise ValueError('scope')
    def query(args):calls.append(args);return dict(evidence_refs=['new'],snapshot='new',record={'source':'synthetic'})
    tool=InvestigationTool('query','scheduler',{},validate,query)
    result=investigate('key',catalog,context(),{'query':tool},proposal,evaluate=lambda r:dict(
        judgment='refuted',invalidated=['old-conclusion','old-advice','queued-action']))
    assert calls==[{'thread_id':10}]
    assert result['judgment']=='refuted' and len(result['invalidated'])==3
    assert result['facts']==['new'] and result['waiting_reason']=='budget_exhausted'


def test_bad_tool_scope_service_failure_and_no_llm_remain_unknown(tmp_path):
    catalog=Catalog(tmp_path/'c.sqlite');calls=[]
    tool=InvestigationTool('query','scheduler',{},lambda a,c:None,lambda a:calls.append(a))
    for key,provider in [('absent',None),('code',lambda c:proposal(c,'shell')),('failure',lambda c:1/0)]:
        result=investigate(key,catalog,context(),{'query':tool},provider)
        assert result['judgment']=='insufficient' and result['outputs']==[]
    assert not calls
    assert investigate('budget',catalog,context(),{'query':tool},proposal,max_actions=0)['waiting_reason']=='budget_exhausted'


def test_late_result_is_saved_but_cannot_publish_over_new_revision(tmp_path):
    catalog=Catalog(tmp_path/'c.sqlite')
    def execute(args):
        revision,state=catalog.investigation_plan('key')
        catalog.publish_investigation('key',revision,'new-plan',dict(judgment='insufficient',waiting_reason='replanned'))
        return dict(record={'fact':'late'},evidence_refs=['late'])
    tool=InvestigationTool('query','scheduler',{},lambda a,c:None,execute)
    result=investigate('key',catalog,context(),{'query':tool},proposal)
    assert result['outputs']==[] and result['waiting_reason']=='stale_plan'
    assert catalog.investigation_plan('key')[1]['waiting_reason']=='replanned'
    with catalog.db() as db:assert db.execute('SELECT COUNT(*) FROM investigation_result').fetchone()[0]==1


def test_cancelled_action_can_resume_and_budget_is_bounded(tmp_path):
    catalog=Catalog(tmp_path/'c.sqlite');flag=[False];calls=[]
    def execute(args):calls.append(args);flag[0]=True;return dict(record={},evidence_refs=['new'])
    tool=InvestigationTool('query','scheduler',{},lambda a,c:None,execute)
    result=investigate('key',catalog,context(),{'query':tool},proposal,cancelled=lambda:flag[0])
    assert result['execution_status']=='cancelled' and result['outputs']==[]
    flag[0]=False
    result=investigate('key',catalog,context(),{'query':tool},proposal)
    assert len(calls)==2 and result['outputs']


def test_bad_result_and_evaluator_failure_are_persisted_unknown(tmp_path):
    catalog=Catalog(tmp_path/'c.sqlite')
    invalid=InvestigationTool('query','scheduler',{},lambda a,c:None,lambda a:None)
    result=investigate('invalid',catalog,context(),{'query':invalid},proposal,max_total_actions=1)
    assert result['waiting_reason']=='tool_failed' and result['actions_consumed']==1
    valid=InvestigationTool('query','scheduler',{},lambda a,c:None,
        lambda a:dict(record={},evidence_refs=['new']))
    def failing(result):raise RuntimeError('synthetic evaluator failure')
    result=investigate('evaluate',catalog,context(),{'query':valid},proposal,evaluate=failing,max_total_actions=1)
    assert result['judgment']=='insufficient' and result['waiting_reason']=='assessment_failed'
    assert catalog.investigation_plan('evaluate')[1]['waiting_reason']=='assessment_failed'


def test_cached_result_is_replayed_once_per_invocation(tmp_path):
    catalog=Catalog(tmp_path/'c.sqlite');executions=[];restores=[]
    def execute(args):
        executions.append(args);return dict(record={'fact':'synthetic'},evidence_refs=['new'])
    def restore(record):
        restores.append(record);return dict(record=record,evidence_refs=['new'])
    tool=InvestigationTool('query','scheduler',{},lambda a,c:None,execute,restore)
    first=investigate('key',catalog,context(),{'query':tool},proposal,max_actions=4,max_total_actions=2)
    resumed=investigate('key',catalog,context(),{'query':tool},proposal,max_actions=4,max_total_actions=2)
    assert len(executions)==1 and len(restores)==1
    assert len(resumed['outputs'])==1 and resumed['actions_consumed']==1
    assert first['waiting_reason']==resumed['waiting_reason']=='no_new_evidence_or_capability'
