from perfsage.vnext.legacy_report_adapter import adapt
from perfsage.vnext.report import render


def _result():
    findings=[]
    metrics=[]
    for index in range(2):
        identity='observation-%d' % index
        metric='metric-%d' % index
        metrics.append(dict(metric_id=metric,metric_kind='jank',side='target',count=1,
                            scope={'appid':123}))
        hypothesis=(dict(status='supported',mechanism='function_load',function='measure',
                         function_detail={'name':'measure','calls':2,'exclusive_running_ns':20_000_000})
                    if index==0 else dict(status='candidate',mechanism='unknown'))
        findings.append(dict(observation_id=identity,metric_id=metric,metric_kind='jank',
                             side='target',count=1,scope={'application':'reader'},
                             start_ns=index*100_000_000,end_ns=(index+1)*100_000_000,
                             result={'states_ns':{}},hypotheses=[hypothesis]))
    pattern=dict(id='pattern-1',kind='function_concentration_pattern',
                 title='measure调用次数分布',scope={'application':'reader'},
                 affected_frames=2,population_frames=2,delta={'median_value':3,'unit':'次/帧',
                 'reference':'within_scope_robust_center'},evidence={'direction':'high'})
    return dict(analysis_mode='single_dataset',metrics=metrics,findings=findings,groups=[],
                formal_groups=[],cross_frame_patterns=[pattern],
                ledgers={'by_metric_kind':{'jank':{'target':2,'baseline':0}},
                         'overall':{'target':2,'baseline':0}},
                hypothesis_validation={'target_jank_frames':2,'explained_target_frames':0,
                                       'unexplained_target_observation_ids':['observation-0','observation-1'],
                                       'matrix':[]},impact_attribution={'target_jank_frames':2})


def test_inferred_application_counts_and_single_dataset_wording():
    report=adapt(_result())
    assert report['overview']['application_distribution']==[
        {'app_name':'reader','target_count':2,'baseline_count':0}]
    coverage=report['progressive_diagnosis']['analysis_coverage']['frame_diagnosis_by_application']['reader']
    assert coverage=={'target_jank_frames':2,'explained_target_frames':1,
                      'unexplained_target_frames':1}
    title=report['progressive_diagnosis']['cross_frame_patterns'][0]['title']
    assert title=='measure调用次数高于同组中位数3次'
    assert report['overview']['core_issues'][0]['root_cause'].startswith('跨帧观察 · ')
    assert report['overview']['root_cause_distribution']==[]


def test_supported_frame_cause_is_visible_but_not_claimed_globally_confirmed():
    result=_result()
    result['groups']=[dict(id='group-1',status='supported',mechanism='function_load',
                           members=['observation-0'],affected_metric_count=1,
                           independent_observations=1)]
    report=adapt(result)
    assert report['overview']['root_cause_distribution'][0]['affected_frames']==1
    assert report['overview']['core_issues'][0]['root_cause'].startswith('待全量校验 · ')
    assert report['progressive_diagnosis']['scope_views']['root_cause'][0]['status']=='suspected'


def test_application_page_has_one_cross_frame_panel_and_empty_root_is_explained():
    html=render(_result())
    assert '<section id="progressiveApplicationPanel"' not in html
    assert '当前数据尚无可汇总的具体根因' in html
