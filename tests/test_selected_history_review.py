from perfsage.vnext.catalog import Catalog
from perfsage.vnext.history_review import review_selected


def issue(identity='history',rule='rules/1'):
    return dict(id=identity,mechanism='function_load',function='draw',status='supported',affected_metric_count=1,
        members=['old-observation'],history_identity=dict(platform='aosp',application='app',
        metric_definition={'id':'duration','revision':'1'},object='draw',rule_version=rule))


def observation(identity='new'):
    return dict(observation_id=identity,side='target',scope={'platform':'aosp','application':'app'},
        metric_definition_id='duration',definition_revision='1')


def test_absent_current_group_still_gets_selected_history_evidence_work(tmp_path):
    catalog=Catalog(tmp_path/'catalog.sqlite');old=issue();catalog.save_groups('selected',[old])
    calls=[]
    def query(row):
        calls.append(row['observation_id'])
        return dict(groups=[issue('newly-confirmed')],evidence_refs=['source1:query1'])
    context=dict(evidence_snapshot='input-v1',constraints={})
    result=review_selected(catalog,'new-run',['selected'],[observation()],query=query,context=context)
    assert result['reviews'][0]['status']=='supported' and result['queries']==1
    result=review_selected(catalog,'new-run',['selected'],[observation()],query=query,context=context)
    assert result['reviews'][0]['replayed'] and result['queries']==0 and calls==['new']


def test_no_selection_never_loads_history_or_queries():
    class Forbidden:
        def selected_problem_revisions(self,*args):raise AssertionError('unauthorized history scan')
    result=review_selected(Forbidden(),'run',[],[],query=lambda row:None,context={})
    assert result['status']=='not_requested' and result['queries']==0


def test_missing_observations_and_changed_semantics_do_not_mean_fixed(tmp_path):
    catalog=Catalog(tmp_path/'catalog.sqlite');old=issue();catalog.save_groups('selected',[old])
    missing=review_selected(catalog,'missing',['selected'],[],query=lambda row:None,context={})
    assert missing['reviews'][0]['status']=='insufficient'
    assert missing['reviews'][0]['payload']['reason']=='applicable_observation_missing'
    changed=review_selected(catalog,'changed',['selected'],[observation()],
        query=lambda row:dict(groups=[issue('new',rule='rules/2')],evidence_refs=['facts']),context={})
    assert changed['reviews'][0]['status']=='insufficient'
    assert changed['reviews'][0]['payload']['reason']=='rule_semantics_require_revalidation'


def test_budget_and_failed_queries_are_retryable_not_saved_as_success(tmp_path):
    catalog=Catalog(tmp_path/'catalog.sqlite');old=issue();catalog.save_groups('selected',[old])
    result=review_selected(catalog,'limited',['selected'],[observation()],query=lambda row:None,context={},max_queries=0)
    assert result['reviews'][0]['payload']['reason']=='history_query_budget'
    with catalog.db() as db:
        assert db.execute("SELECT COUNT(*) FROM problem_review WHERE dataset_id='limited'").fetchone()[0]==0
    def failed(row):raise RuntimeError('synthetic worker failure')
    context=dict(evidence_snapshot='facts-v1',constraints={})
    result=review_selected(catalog,'failure',['selected'],[observation()],query=failed,context=context)
    assert result['reviews'][0]['payload']['reason']=='history_query_failed'
    result=review_selected(catalog,'failure',['selected'],[observation()],
        query=lambda row:dict(groups=[issue('confirmed')],evidence_refs=['facts']),context=context)
    assert result['reviews'][0]['status']=='supported'
