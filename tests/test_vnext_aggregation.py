from perfsage.vnext.legacy_report_adapter import adapt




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
