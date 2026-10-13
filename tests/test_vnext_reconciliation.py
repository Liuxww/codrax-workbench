import json

import pytest

from perfsage.vnext.reconciliation import build_reconciliation,SCHEMA,FEEDBACK_SCHEMA


def write(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8')


def fixture(tmp_path):
    run=tmp_path/'run';run.mkdir()
    write(run/'import.json',{'run_id':'r1','sources':[{'source_id':'s1','side':'target','sha256':'abc','byte_size':12,'path':'secret.trace'}]})
    write(run/'analysis.json',{'run_id':'r1','engine':'vnext-test','status':'partial','acceptance_status':'analysis_reconciled',
        'sources':[{'source_id':'s1','status':'observed','format':'ftrace','capabilities':{'sched':True},'quality_gaps':[]}],
        'metrics':[{'record_id':'m1','metric_id':'metric-1','side':'target','metric_kind':'jank','metric_definition_id':'d','definition_revision':'1',
                    'count':1,'scope':{},'locations':[]}],
        'metric_associations':[{'metric_id':'metric-1','status':'matched','locations':[{'trace_id':'secret.trace','status':'matched'}]}],
        'comparison_contract':{'method':'raw_counts_only'},'ledgers':{'totals':{'target':1}},
        'findings':[{'observation_id':'o1','source_id':'s1','trace_id':'t1','side':'target','metric_id':'m1','metric_kind':'jank',
                     'thread_id':7,'start_ns':10,'end_ns':20,'scope':{},'selection':{'selected':True},'analysis_depth':'deep',
                     'result':{'status':'observed','quality_gaps':[]},
                     'hypotheses':[{'mechanism':'cpu','status':'candidate','reason':'needs evidence'}]}],
        'groups':[{'group_id':'g1','mechanism':'cpu','status':'candidate','member_count':1,'observation_ids':['o1']}],
        'decisions':[{'id':'d1','action':'query'}],'limitations':['lock_owner_not_supported'],
        'stage_metrics':[{'stage':'parse','elapsed_ms':3}],'elapsed_ms':8,'coverage':{'sources':1},
        'fragment_inventory':{'status':'complete','candidate_fragments':10,'materialized_fragments':3,
                              'summarized_only_fragments':7},'grouping_coverage':{'selected':1}})
    return run


def test_reconciliation_exports_required_d4_sections_without_paths(tmp_path):
    run=fixture(tmp_path);summary=build_reconciliation(run)
    assert summary['schema']==SCHEMA
    payload=json.loads((run/'reconciliation.json').read_text(encoding='utf-8'))
    for key in ('external_inputs','fact_intervals','ledgers','mechanism_groups','investigation_decisions','unknown_ranges','stage_metrics'):
        assert key in payload
    assert payload['sources'][0]['source_id']=='s1'
    assert payload['external_inputs'][0]['association_status']=='matched'
    assert payload['external_inputs'][0]['matched_source_ids']==['s1']
    assert payload['fragment_inventory']['summarized_only_fragments']==7
    assert 'path' not in payload['sources'][0]
    assert 'secret.trace' not in (run/'reconciliation.json').read_text(encoding='utf-8')
    assert any(row['kind']=='observation' for row in payload['unknown_ranges'])


def test_reconciliation_redacts_paths_from_evidence_ledgers_and_decisions(tmp_path):
    run=fixture(tmp_path);analysis=json.loads((run/'analysis.json').read_text(encoding='utf-8'))
    secret=str((tmp_path/'private'/'target.trace').resolve())
    analysis['findings'][0]['evidence_refs']=[secret,{'trace_id':'public-id','start_ns':10}]
    analysis['ledgers']['mechanisms']=[{'evidence_refs':[secret]}]
    analysis['decisions'][0]['inputs']=[secret,{'trace_id':'public-id'}]
    write(run/'analysis.json',analysis)
    build_reconciliation(run)
    text=(run/'reconciliation.json').read_text(encoding='utf-8')
    payload=json.loads(text)
    assert secret not in text and secret.replace('\\','/') not in text
    assert '[redacted-local-path]' in text
    assert payload['fact_intervals'][0]['evidence_refs'][1]['trace_id']=='public-id'


def test_feedback_is_scoped_and_classified(tmp_path):
    run=fixture(tmp_path);feedback=tmp_path/'feedback.json'
    write(feedback,{'schema':FEEDBACK_SCHEMA,'records':[
        {'source_id':'s1','observation_id':'o1','expected':'event mapping present','actual':'event_mapping missing','quality_flags':['event_mapping']},
        {'source_id':'s1','expected':'under 1s','actual':'timeout'}]})
    build_reconciliation(run,feedback=feedback)
    payload=json.loads((run/'reconciliation.json').read_text(encoding='utf-8'))
    rows=payload['feedback']
    assert [row['classification'] for row in rows]==['adapter_problem','performance_problem']
    reproductions=payload['feedback_reproductions']
    assert reproductions[0]['interval']=={
        'source_id':'s1','trace_id':'t1','thread_id':7,'start_ns':10,'end_ns':20,'metric_id':'m1'}
    assert reproductions[0]['classification']=='adapter_problem'
    assert reproductions[1]['interval'] is None
    assert all(row['reproduction_id'].startswith('reproduction-') for row in reproductions)
    assert 'secret.trace' not in json.dumps(reproductions)
    bad=tmp_path/'bad.json';write(bad,{'records':[{'source_id':'missing','actual':'bad'}]})
    with pytest.raises(ValueError,match='unknown source'):
        build_reconciliation(run,feedback=bad)


def test_streamed_facts_keep_duplicates_order_and_last_feedback_identity(tmp_path):
    from copy import deepcopy
    run=fixture(tmp_path);analysis=json.loads((run/'analysis.json').read_text(encoding='utf8'))
    last=deepcopy(analysis['findings'][0]);last['thread_id']=99
    analysis['findings'].append(last);write(run/'analysis.json',analysis)
    feedback=tmp_path/'feedback.json';write(feedback,{'records':[{'observation_id':'o1','actual':'slow'}]})
    summary=build_reconciliation(run,feedback=feedback)
    payload=json.loads((run/'reconciliation.json').read_text(encoding='utf8'))
    assert summary['fact_intervals']==2
    assert [row['thread_id'] for row in payload['fact_intervals']]==[7,99]
    assert payload['feedback_reproductions'][0]['interval']['thread_id']==99
    assert [row['kind'] for row in payload['unknown_ranges']]==['observation','observation','batch_limitation']


def test_fact_projection_consumes_bounded_batches_before_reading_the_next(tmp_path,monkeypatch):
    from perfsage.vnext import reconciliation as module
    from perfsage.vnext.external_rows import JsonRows
    run=fixture(tmp_path);original=module._fact_rows;append=JsonRows.append_row;written=[]
    def write_row(self,row):
        if 'observation_id' in row:written.append(row['observation_id'])
        return append(self,row)
    monkeypatch.setattr(JsonRows,'append_row',write_row)
    def facts(analysis):
        example=next(original(analysis))
        for i in range(25):
            if i and i%8==0:assert len(written)>=i
            yield dict(example,observation_id='o'+str(i))
    monkeypatch.setattr(module,'_fact_rows',facts)
    assert build_reconciliation(run)['fact_intervals']==25
    assert written==['o'+str(i) for i in range(25)]


def test_projection_failure_closes_owned_rows_and_preserves_prior_artifact(tmp_path,monkeypatch):
    from perfsage.vnext import reconciliation as module
    from perfsage.vnext.external_rows import JsonRows
    run=fixture(tmp_path);build_reconciliation(run)
    previous=(run/'reconciliation.json').read_bytes();files=[];initialize=JsonRows.__init__
    def track(self,*args,**kwargs):
        initialize(self,*args,**kwargs);files.append(self._file)
    monkeypatch.setattr(JsonRows,'__init__',track)
    def fail(*args):raise RuntimeError('write failed')
    monkeypatch.setattr(module,'_write',fail)
    with pytest.raises(RuntimeError,match='write failed'):build_reconciliation(run)
    assert len(files)==2 and all(file.closed for file in files)
    assert (run/'reconciliation.json').read_bytes()==previous
