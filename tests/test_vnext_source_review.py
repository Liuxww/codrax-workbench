import json

from perfsage.vnext.source_review import load_index,review
from perfsage.vnext.investigation import group_findings,attach_counterexamples


def _candidate():
    return {'object':{'function':'doWork'},'source_status':'source_unverified'}


def test_source_review_requires_exact_unique_mapping(tmp_path):
    path=tmp_path/'index.json'
    path.write_text(json.dumps({'symbols':{'doWork':[{'path':'A.java','line':12}]}}),encoding='utf-8')
    got=review(_candidate(),load_index(path))
    assert got['source_status']=='verified_unique_symbol'
    assert got['recommendation_status']=='ready_for_review'
    assert got['source_evidence']=={'path':'A.java','line':12,'signature':None}


def test_source_review_never_picks_one_ambiguous_symbol(tmp_path):
    path=tmp_path/'index.json'
    path.write_text(json.dumps({'symbols':{'doWork':[{'path':'A.java','line':12},{'path':'B.java','line':8}]}}),encoding='utf-8')
    got=review(_candidate(),load_index(path))
    assert got['source_status']=='ambiguous_symbol'
    assert got['recommendation_status']=='evidence_only'
    assert 'source_evidence' not in got


def test_group_identity_survives_evidence_confidence_upgrade():
    base={'source_id':'s','metric_id':'m','count':1,'scope':{},'causal_function':'doWork'}
    candidate=dict(base,observation_id='a',hypotheses=[{'mechanism':'function_load','status':'candidate'}])
    supported=dict(base,observation_id='b',hypotheses=[{'mechanism':'function_load','status':'supported'}])
    combined,=group_findings([candidate,supported])
    separately,=group_findings([candidate])
    assert combined['id']==separately['id']
    assert combined['status']=='supported'
    assert combined['evidence_statuses']==['candidate','supported']


def test_group_validation_preserves_normal_occurrence_as_counterexample():
    selected={'observation_id':'slow','source_id':'s1','side':'target','metric_id':'m','count':1,'scope':{},
              'normalized_function':'dowork','selection':{'selected':True},
              'hypotheses':[{'mechanism':'function_load','status':'supported'}]}
    normal={'observation_id':'normal','source_id':'s2','side':'target','metric_id':None,'count':0,'scope':{},
            'normalized_function':'dowork','selection':{'selected':False},
            'hypotheses':[{'mechanism':'unknown','status':'insufficient'}]}
    groups=group_findings([selected])
    attach_counterexamples(groups,[selected,normal])
    assert groups[0]['validation']['counterexample_ids']==['normal']
