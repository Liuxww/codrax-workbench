from perfsage.vnext.aggregation import build_scope_views
from perfsage.vnext.legacy_report_adapter import adapt
from perfsage.vnext.investigation import (group_findings,attach_counterexamples,
                                          invalidate_optimizations_from_group_validation)


def test_scope_views_discover_dimensions_and_reuse_finding_lineage():
    findings=[
        {'observation_id':'a','source_id':'s1','metric_id':'m1','count':2,'scope':{'product':'reader','gesture':'swipe'}},
        {'observation_id':'b','source_id':'s2','metric_id':'m2','count':1,'scope':{'product':'reader','gesture':'tap'}},
    ]
    groups=[{'id':'g','members':['a','b']}]
    rows=build_scope_views(groups,findings)
    reader=next(row for row in rows if row['dimension']=='product')
    assert reader['value']=='reader' and reader['affected_metric_count']==3
    assert reader['group_ids']==['g'] and reader['observation_ids']==['a','b']


def test_report_explained_jank_uses_metric_union_not_group_sum():
    def finding(identity,mechanism):
        return {'observation_id':identity,'source_id':'source','metric_id':'metric','metric_kind':'jank',
            'side':'target','count':2,'scope':{},'start_ns':0,'end_ns':20_000_000,'thread_id':10,
            'result':{'states_ns':{'running':10_000_000}},'evidence_refs':[],
            'hypotheses':[{'mechanism':mechanism,'status':'candidate','reason':mechanism}]}
    findings=[finding('a','function_load'),finding('b','cpu_supply')]
    groups=[{'id':'g1','mechanism':'function_load','function':None,'status':'candidate','members':['a'],
             'affected_metric_count':2,'independent_observations':1,'independent_sources':1},
            {'id':'g2','mechanism':'cpu_supply','function':None,'status':'candidate','members':['b'],
             'affected_metric_count':2,'independent_observations':1,'independent_sources':1}]
    result={'findings':findings,'groups':groups,'metrics':[{'metric_kind':'jank','side':'target','count':2,'scope':{}}],
            'ledgers':{'overall':{'target':2,'baseline':0,'delta':None,'unit':'source_count'},
                       'by_metric_kind':{'jank':{'target':2,'baseline':0}}},
            'optimizations':[],'scope_views':[]}
    report=adapt(result)
    summary=report['progressive_diagnosis']['summary']
    assert summary['explained_jank_count']==0
    assert summary['unresolved_jank_count']==2


def _finding(identity,function='',cause='',source='deterministic',state='running'):
    return {'observation_id':identity,'source_id':'source-'+identity,'metric_id':'metric-'+identity,'count':1,
        'scope':{},'top_function':function,'result':{'states_ns':{state:10}},
        'hypotheses':[{'mechanism':'function_load','status':'candidate','reason':cause or 'load',
                       'cause':cause or None,'source':source,'state':state}]}


def test_adaptive_grouping_selects_available_discriminating_features_and_is_order_stable():
    rows=[_finding('a','renderItem42'),_finding('b','renderItem43'),_finding('c','decodeImage7')]
    first=group_findings(rows);second=group_findings(list(reversed(rows)))
    assert [(g['id'],g['members']) for g in first]==[(g['id'],g['members']) for g in second]
    assert len(first)==2
    render=next(g for g in first if set(g['members'])=={'a','b'})
    assert 'normalized_top_function' in render['selected_features']
    assert render['feature_selection'] and render['distance_rule']=='exact_match_on_selected_features'
    assert next(g for g in first if g['members']==['c'])['outlier']


def test_adaptive_grouping_keeps_missing_features_and_specialist_causes_visible():
    rows=[_finding('a'),_finding('b','',cause='binder timeout',source='codrax')]
    groups=group_findings(rows)
    assert len(groups)==2
    missing=next(g for g in groups if g['members']==['a'])
    assert any(row['reason']=='missing_selected_feature' for row in missing['exclusions'])
    specialist=next(g for g in groups if g['members']==['b'])
    assert specialist['cause']=='binder timeout'


def test_normal_counterexample_downgrades_group_and_invalidates_recommendation():
    anomalous=_finding('bad','renderItem42');anomalous['hypotheses'][0]['status']='supported';anomalous['side']='target'
    anomalous['selection']={'selected':True}
    normal=_finding('normal','renderItem43');normal['side']='target'
    normal['hypotheses'][0]={'mechanism':'unknown','status':'insufficient','reason':'normal'}
    normal['selection']={'selected':False}
    groups=group_findings([anomalous]);attach_counterexamples(groups,[anomalous,normal])
    candidate={'observation_id':'bad','recommendation_status':'ready_for_review'}
    invalidate_optimizations_from_group_validation(groups,[candidate])
    assert groups[0]['pre_validation_status']=='supported'
    assert groups[0]['status']=='candidate'
    assert groups[0]['validation']['conclusion']=='downgraded_by_counterexamples'
    assert candidate['recommendation_status']=='evidence_only'
    assert candidate['validation_status']=='invalidated_by_counterexample'


def test_one_observation_can_contribute_to_multiple_mechanism_groups():
    row=_finding('a','renderItem42')
    row['hypotheses']=[
        {'mechanism':'binder_wait','status':'supported','reason':'binder','cause':'binder','source':'codrax'},
        {'mechanism':'cpu_supply','status':'supported','reason':'cpu','cause':'cpu','source':'codrax'}]
    groups=group_findings([row])
    assert {group['mechanism'] for group in groups}=={'binder_wait','cpu_supply'}
    assert all(group['members']==['a'] for group in groups)
    assert len({ref for group in groups for ref in group['hypothesis_refs']})==2


def test_application_view_contains_patterns_without_repeating_root_cause_cards():
    finding=_finding('a','measure');finding.update(side='target',metric_kind='jank',thread_id=10,
        start_ns=0,end_ns=10_000_000,evidence_refs=[],scope={'application':'reader'},
        selection={'selected':True})
    group={'id':'g','mechanism':'function_load','function':'measure','status':'candidate','members':['a'],
           'affected_metric_count':1,'independent_observations':1,'independent_sources':1}
    pattern={'id':'p','kind':'repeated_root_cause','title':'measure高负载','scope':{'application':'reader'},
             'affected_frames':2,'population_frames':3,'coverage_ratio':.6667,
             'affected_observation_ids':['a'],'representative_observation_ids':['a'],
             'evidence':{'mechanism':'function_load','validation':'same_cause_across_frames',
                         'median_impact_ns':4_000_000}}
    result={'findings':[finding],'groups':[group],
        'metrics':[{'metric_kind':'jank','side':'target','count':1,'scope':{'application':'reader'}}],
        'ledgers':{'overall':{'target':1,'baseline':0,'delta':None,'unit':'source_count'},
                   'by_metric_kind':{'jank':{'target':1,'baseline':0}}},
        'optimizations':[],'scope_views':[],'cross_frame_patterns':[pattern]}
    report=adapt(result);views=report['progressive_diagnosis']['scope_views']
    assert views['root_cause']==[]  # Candidate causes are not confirmed problems.
    assert views['application']==[]  # Repeated roots are not population anomalies.
