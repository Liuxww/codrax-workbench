from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import pytest
from perfsage.vnext.catalog import Catalog


def group(gid,mechanism='function_load',rule='rules/1'):
    return dict(id=gid,mechanism=mechanism,function='draw',status='supported',affected_metric_count=1,
                members=['obs-'+gid],history_identity=dict(platform='aosp',application='app',
                metric_definition='jank/1',object='draw',rule_version=rule))


def test_batches_are_not_permanent_ids_and_rules_require_review(tmp_path):
    catalog=Catalog(tmp_path/'catalog.sqlite');a=group('batch-a');catalog.save_groups('r1',[a])
    b=group('batch-b');catalog.annotate_history('r2',[b],['r1']);catalog.save_groups('r2',[b])
    assert b['history']['match_status']=='exact' and a['problem_id']==b['problem_id']
    assert a['problem_revision_id']!=b['problem_revision_id']
    c=group('batch-c',rule='rules/2');catalog.annotate_history('r3',[c],['r1']);catalog.save_groups('r3',[c])
    assert c['history']['status']=='compatible' and c['problem_id']!=a['problem_id']
    other=group('same-name','io_blocking');catalog.annotate_history('r4',[other],['r1'])
    assert other['history']['status']=='incompatible'
    catalog.annotate_history('r4',[other])
    assert other['history']['status']=='not_requested'


def test_ambiguity_weak_legacy_and_idempotence(tmp_path):
    catalog=Catalog(tmp_path/'catalog.sqlite')
    a,b=group('a'),group('b');catalog.save_groups('r1',[a]);catalog.save_groups('r2',[b])
    c=group('c');catalog.annotate_history('r3',[c],['r2','r1'])
    assert c['history']['status']=='ambiguous' and c['history']['selected_runs']==['r2','r1']
    before=a['problem_revision_id'];catalog.save_groups('r1',[a]);assert a['problem_revision_id']==before
    with catalog.db() as db:
        assert db.execute('SELECT COUNT(*) FROM problem_revision').fetchone()[0]==2
        legacy=group('legacy');legacy.pop('history_identity')
        db.execute('INSERT INTO finding_history VALUES(?,?,?,?,?,?,?,?)',('old','legacy','function_load','draw','supported',1,json.dumps(legacy),0))
    catalog.annotate_history('r3',[c],['old']);assert c['history']['status']=='insufficient'


def test_concurrent_rechecks_and_stale_workers_preserve_old_judgments(tmp_path):
    catalog=Catalog(tmp_path/'catalog.sqlite');a=group('a');catalog.save_groups('r1',[a])
    revision=a['problem_revision_id']
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(lambda i:catalog.review_problem('req'+str(i),revision,'dataset',
            {'snapshot':'s'+str(i)},'insufficient',{'coverage':False}),range(2)))
    assert all(result['status']=='insufficient' for result in results)
    a['status']='refuted';catalog.save_groups('r1',[a])
    assert catalog.review_problem('late',revision,'dataset',{},'supported',{})['status']=='stale'
    assert catalog.review_problem('req0',revision,'dataset',{'snapshot':'s0'},'supported',{})['status']=='insufficient'
    with pytest.raises(ValueError):catalog.review_problem('req0',revision,'other',{},'supported',{})
    with catalog.db() as db:assert db.execute('SELECT COUNT(*) FROM problem_review').fetchone()[0]==3


def test_merge_undo_and_split_are_append_only(tmp_path):
    catalog=Catalog(tmp_path/'catalog.sqlite');a,b,c=group('a'),group('b'),group('c')
    for run,g in zip(('r1','r2','r3'),(a,b,c)):catalog.save_groups(run,[g])
    parents=[a['problem_id'],b['problem_id']];child=[c['problem_id']]
    catalog.record_lineage('merge','merge',parents,child,{'proof':'explicit'})
    assert len(catalog.problem_snapshot(a['problem_id'])['observation_ids'])==3
    merged=group('query');catalog.annotate_history('query',[merged],['r1','r2','r3'])
    assert merged['history']['problem_id']==c['problem_id'] and merged['history']['status']=='known'
    assert catalog.review_problem('merged-late',a['problem_revision_id'],'query',{},'supported',{})['status']=='stale'
    with pytest.raises(ValueError):catalog.record_lineage('cycle','merge',child,[a['problem_id']],{})
    catalog.record_lineage('undo','undo_merge',child,parents,{'reason':'recheck conflict'},undo_of='merge')
    assert catalog.problem_snapshot(a['problem_id'])['canonical_problem_id']==a['problem_id']
    assert len(catalog.problem_snapshot(a['problem_id'])['observation_ids'])==1
    catalog.annotate_history('query',[merged],['r1','r2','r3']);assert merged['history']['status']=='ambiguous'
    catalog.record_lineage('split','split',child,parents,{'reason':'distinct objects'})
    with catalog.db() as db:
        assert db.execute('SELECT COUNT(*) FROM problem_lineage').fetchone()[0]==3
        assert db.execute('SELECT COUNT(*) FROM problem_revision').fetchone()[0]==3


def test_review_without_context_or_targeted_check_is_insufficient(tmp_path):
    catalog=Catalog(tmp_path/'catalog.sqlite');a=group('a');catalog.save_groups('r1',[a])
    assert catalog.review_problem('weak',a['problem_revision_id'],'dataset',{},'supported',{})['status']=='insufficient'
    context=dict(evidence_snapshot='facts',metric_definition='frames/1',scope={'app':'reader'},
                 constraints={},rule_version='rules/1',query_version='query/1',budgets={})
    assert catalog.review_problem('missing-check',a['problem_revision_id'],'dataset',context,'refuted',{})['status']=='insufficient'
    payload={'mechanism_check':dict(complete=True,status='refuted',mechanism=a['mechanism'],evidence_refs=['query-proof'])}
    assert catalog.review_problem('complete',a['problem_revision_id'],'dataset',context,'refuted',payload)['status']=='refuted'


def test_reused_batch_group_id_cannot_reassign_another_mechanism(tmp_path):
    catalog=Catalog(tmp_path/'catalog.sqlite');a=group('same');catalog.save_groups('run',[a])
    old=a['problem_revision_id'];pid=a['problem_id']
    a['mechanism']='io_blocking';catalog.save_groups('run',[a])
    assert a['problem_id']!=pid and a['previous_problem_revision_id']==old
    assert a['identity_relation']=='incompatible'
    rid=a['problem_revision_id'];catalog.save_groups('run',[a]);assert a['problem_revision_id']==rid


def test_selected_history_persists_recheck_receipt_without_claiming_causal_proof(tmp_path):
    catalog=Catalog(tmp_path/'catalog.sqlite');a,b=group('a'),group('b')
    catalog.save_groups('first',[a]);catalog.annotate_history('next',[b],['first']);catalog.save_groups('next',[b])
    catalog.save_groups('next',[b])
    with catalog.db() as db:
        rows=db.execute('SELECT status,payload FROM problem_review WHERE dataset_id=?',('next',)).fetchall()
    assert len(rows)==1 and rows[0][0]=='insufficient'
    assert json.loads(rows[0][1])['previous_revision_id']==a['problem_revision_id']
