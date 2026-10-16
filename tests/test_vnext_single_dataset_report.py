from perfsage.vnext.legacy_report_adapter import adapt
from report_oracle import render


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
                 title='measure调用次数分布',scope={'application':'reader'},reportable=True,
                 affected_frames=2,population_frames=2,delta={'median_value':3,'unit':'次/帧',
                 'reference':'within_scope_robust_center'},evidence={'direction':'high'})
    return dict(analysis_mode='single_dataset',metrics=metrics,findings=findings,groups=[],
                formal_groups=[],cross_frame_patterns=[pattern],
                ledgers={'by_metric_kind':{'jank':{'target':2,'baseline':0}},
                         'overall':{'target':2,'baseline':0}},
                hypothesis_validation={'target_jank_frames':2,'explained_target_frames':0,
                                       'unexplained_target_observation_ids':['observation-0','observation-1'],
                                       'matrix':[]},impact_attribution={'target_jank_frames':2})


def test_empty_jank_report_never_uses_generic_ledger_count():
    report=adapt(dict(analysis_mode='single_dataset',jank_detection={'mode':'jank_event_sync'},
        metrics=[],findings=[],groups=[],sources=[{'source_id':'trace','frame_applications':['reader']}],
        ledgers={'overall':{'target':33,'baseline':0},'by_metric_kind':{}}))
    assert report['report_layout']['metric_kind']=='jank'
    assert report['frame']['overview']['target_frame_count']==0
    assert report['overview']['version_comparison']['target_frame_count']==0
    assert report['overview']['application_distribution']==[]
    assert 'application' not in report['report_layout']['pages']


def test_inferred_application_counts_and_single_dataset_wording():
    report=adapt(_result())
    assert report['overview']['application_distribution']==[
        {'app_name':'reader','target_count':2,'baseline_count':0}]
    coverage=report['progressive_diagnosis']['analysis_coverage']['frame_diagnosis_by_application']['reader']
    assert coverage=={'target_jank_frames':2,'explained_target_frames':1,
                      'unexplained_target_frames':1}
    title=report['progressive_diagnosis']['cross_frame_patterns'][0]['title']
    assert title=='measure调用次数高于同组中位数3次'
    assert report['overview']['core_issues']==[]
    assert report['overview']['root_cause_distribution']==[]


def test_supported_frame_cause_is_visible_but_not_claimed_globally_confirmed():
    result=_result()
    result['groups']=[dict(id='group-1',status='supported',mechanism='function_load',
                           members=['observation-0'],affected_metric_count=1,
                           independent_observations=1)]
    report=adapt(result)
    assert report['overview']['root_cause_distribution'][0]['affected_frames']==1
    assert report['overview']['core_issues'][0]['root_cause']=='measure高负载'
    assert report['progressive_diagnosis']['scope_views']['root_cause'][0]['status']=='suspected'


def test_overview_contains_only_frame_causes_and_no_duplicate_overview_panels():
    result=_result()
    result['groups']=[dict(id='frame',status='supported',mechanism='function_load',
                           members=['observation-0'],affected_metric_count=1)]
    result['cross_frame_patterns'].append(dict(result['cross_frame_patterns'][0],id='pattern-2'))
    report=adapt(result)
    assert [row['root_cause'] for row in report['overview']['core_issues']]==[
        'measure高负载']


def test_overview_counts_same_conclusions_as_frame_page_not_group_estimates():
    result=_result()
    result['findings'][1]['hypotheses']=[dict(result['findings'][0]['hypotheses'][0])]
    result['groups']=[dict(id='frame',status='supported',mechanism='function_load',
                           members=['observation-0','observation-1'],affected_metric_count=20)]
    report=adapt(result)
    assert [row['target']['root_cause'] for row in report['frame']['items']]==[
        'measure高负载','measure高负载']
    assert report['overview']['core_issues'][0]['affected_frames']==2
    assert report['overview']['root_cause_distribution'][0]['affected_frames']==2
    assert len(report['progressive_diagnosis']['cross_frame_patterns'])==1
    html=render(result)
    assert 'id="crossScopeOverview"' not in html
    assert 'id="progressiveOverviewPanel"' not in html


def test_absolute_supported_evidence_is_not_counted_as_unknown():
    result=_result()
    result['findings'][1]['validation_hypotheses']=[dict(status='supported',
        mechanism='function_load',function='renderItem42',
        function_detail={'name':'renderItem42','exclusive_running_ns':10_000_000})]
    result['groups']=[dict(id='frame',status='supported',mechanism='function_load',
                           members=['observation-1'],affected_metric_count=1)]
    report=adapt(result)
    coverage=report['progressive_diagnosis']['analysis_coverage']['frame_diagnosis_by_application']['reader']
    assert coverage['explained_target_frames']==2
    assert coverage['unexplained_target_frames']==0
    frame=next(row for row in report['frame']['items'] if row['frame_key']=='observation-1')
    assert frame['target']['root_cause']=='renderItem42高负载'


def test_frame_trace_window_uses_existing_report_chart():
    result=_result()
    result['groups']=[dict(id='group-1',status='supported',mechanism='function_load',
                           members=['observation-0'],affected_metric_count=1,
                           independent_observations=1)]
    result['findings'][0]['result']['frame_trace_window']={
        'duration_ms':100,'tracks':[{'thread_key':'7','thread_name':'main','kind':'state',
            'events':[{'name':'Running','start_ms':0,'end_ms':40,'depth':0}]}]}
    report=adapt(result)
    assert report['frame']['items'][0]['trace_evidence']['target']['duration_ms']==100
    html=render(result)
    assert '"trace_evidence"' in html
    assert 'PerfSageFrameTraceEvidence' in html


def test_sleep_trace_highlights_each_wakeup_path_instead_of_function_stack():
    result=_result();finding=result['findings'][0]
    finding['thread_id']=10
    finding['hypotheses']=[dict(status='supported',mechanism='sleep_dependency',
        sleep_detail=dict(blocked_function='waitForResult',blocker_thread_id=30,
                          blocker_thread_name='worker',contribution_ns=40_000_000,
                          sleep_segment_count=2,root_cause=dict(status='supported',
                              mechanism='function_load',function='loadData')))]
    finding['result']['frame_trace_window']=dict(duration_ms=100,tracks=[
        dict(thread_key='10',thread_name='main',kind='state',events=[
            dict(id='state:0',name='Sleep',start_ms=10,end_ms=30,depth=0),
            dict(id='state:1',name='Sleep',start_ms=50,end_ms=70,depth=0)]),
        dict(thread_key='10',thread_name='main',kind='slice',events=[
            dict(id='function:1',name='waitForResult',start_ms=0,end_ms=100,depth=0)]),
        dict(thread_key='20',thread_name='binder',kind='state',events=[
            dict(id='state:20:0',name='Sleep',start_ms=15,end_ms=30,depth=0)]),
        dict(thread_key='20',thread_name='binder',kind='slice',events=[
            dict(id='function:20:1',name='binder transaction',start_ms=10,end_ms=35,depth=0)]),
        dict(thread_key='30',thread_name='worker',kind='state',events=[
            dict(id='state:30:0',name='Running',start_ms=16,end_ms=29,depth=0),
            dict(id='state:30:1',name='Running',start_ms=55,end_ms=68,depth=0)]),
        dict(thread_key='30',thread_name='worker',kind='slice',events=[
            dict(id='function:30:1',name='loadData',start_ms=16,end_ms=29,depth=0),
            dict(id='function:30:2',name='loadData',start_ms=55,end_ms=68,depth=0)])])
    def edge(wakee,waker,left,right):
        return dict(wakee_tid=wakee,waker_tid=waker,start_ns=left*1_000_000,
                    end_ns=right*1_000_000,source_lines=[left,right])
    finding['result']['sleep_investigation']=dict(segments=[
        dict(start_ns=10_000_000,end_ns=30_000_000,
             blocker_ranking=[dict(thread_id=30,contribution_ns=10_000_000)],
             wakeup_source_graph=dict(nodes=[dict(thread_id=20,thread_name='binder'),
                                             dict(thread_id=30,thread_name='worker')],
                                      edges=[edge(10,20,10,30),edge(20,30,15,30)])),
        dict(start_ns=50_000_000,end_ns=70_000_000,
             blocker_ranking=[dict(thread_id=30,contribution_ns=20_000_000)],
             wakeup_source_graph=dict(nodes=[dict(thread_id=30,thread_name='worker')],
                                      edges=[edge(10,30,50,70)]))])
    result['groups']=[dict(id='sleep',status='supported',mechanism='sleep_dependency',
                           members=['observation-0'],affected_metric_count=1)]
    window=adapt(result)['frame']['items'][0]['trace_evidence']['target']
    assert window['evidence_kind']=='wakeup_chain'
    assert len(window['relations'])==3
    assert {row['id'] for row in window['evidence_events']} >= {'state:0','state:1'}
    assert any(track['kind']=='slice' and track['thread_key']=='10' for track in window['tracks'])
    assert any(event['name']=='binder transaction' for track in window['tracks']
               for event in track['events'])
    assert 'state:20:0' in {row['id'] for row in window['evidence_events']}
    assert {'function:1','state:30:0','state:30:1','function:30:1','function:30:2'} <= {
        row['id'] for row in window['evidence_events']}
    assert {track['thread_key'] for track in window['tracks']}=={'10','20','30'}


def test_sleep_trace_marks_blocker_state_for_supported_nested_mechanisms():
    for mechanism,state_name in [('priority_insufficiency','Runnable'),
                                 ('cpu_supply','Running'),('lock_contention','D'),
                                 ('io_blocking','Io')]:
        result=_result();finding=result['findings'][0]
        finding['thread_id']=10
        finding['hypotheses']=[dict(status='supported',mechanism='sleep_dependency',
            sleep_detail=dict(blocked_function='waitForResult',blocker_thread_id=20,
                blocker_thread_name='worker',intervals=[dict(start_ns=12_000_000,end_ns=28_000_000)],
                root_cause=dict(status='supported',mechanism=mechanism)))]
        finding['result']['frame_trace_window']=dict(duration_ms=100,tracks=[
            dict(thread_key='10',thread_name='main',kind='state',events=[
                dict(id='main-sleep',name='Sleep',start_ms=10,end_ms=30,depth=0)]),
            dict(thread_key='20',thread_name='worker',kind='state',events=[
                dict(id='blocker-state',name=state_name,start_ms=12,end_ms=28,depth=0)])])
        finding['result']['sleep_investigation']=dict(segments=[dict(
            start_ns=10_000_000,end_ns=30_000_000,blocked_function='waitForResult',
            blocker_ranking=[dict(thread_id=20,contribution_ns=16_000_000)],
            wakeup_source_graph=dict(nodes=[dict(thread_id=20,thread_name='worker')],
                edges=[dict(wakee_tid=10,waker_tid=20,start_ns=10_000_000,
                            end_ns=30_000_000,source_lines=[1,2])]))])
        result['groups']=[dict(id='sleep',status='supported',mechanism='sleep_dependency',
                              members=['observation-0'],affected_metric_count=1)]
        window=adapt(result)['frame']['items'][0]['trace_evidence']['target']
        assert len(window['relations'])==1
        assert {'main-sleep','blocker-state','blocked-function:0'} <= {
            row['id'] for row in window['evidence_events']}
        assert any(track['thread_key']=='10' and track['kind']=='slice' and
                   any(event['name']=='waitForResult（Sleep 时被阻塞）' for event in track['events'])
                   for track in window['tracks'])


def test_frame_trace_marks_all_supporting_calls_even_when_preview_was_truncated():
    result=_result()
    result['groups']=[dict(id='group-1',status='supported',mechanism='function_load',
                           members=['observation-0'],affected_metric_count=1)]
    finding=result['findings'][0]
    finding['result']['functions']=[
        dict(id=11,parent_id=None,name='measure',start_ns=10_000_000,end_ns=20_000_000),
        dict(id=12,parent_id=None,name='measure',start_ns=70_000_000,end_ns=80_000_000)]
    finding['result']['frame_trace_window']={'duration_ms':100,'truncated':True,'tracks':[
        {'thread_key':'7','thread_name':'main','kind':'slice','events':[
            {'id':'function:11','name':'measure','start_ms':10,'end_ms':20,'depth':0}]},
        {'thread_key':'7','thread_name':'main','kind':'state','events':[]}]}
    window=adapt(result)['frame']['items'][0]['trace_evidence']['target']
    assert {row['id'] for row in window['evidence_events']}=={'function:11','function:12'}
    assert {event['id'] for event in window['tracks'][0]['events']}=={'function:11','function:12'}
    assert finding['result']['frame_trace_window']['tracks'][0]['events']==[
        {'id':'function:11','name':'measure','start_ms':10,'end_ms':20,'depth':0}]


def test_frame_trace_marks_only_io_state_overlapping_causal_interval():
    result=_result()
    result['groups']=[dict(id='group-1',status='supported',mechanism='io_blocking',
                           members=['observation-0'],affected_metric_count=1)]
    finding=result['findings'][0]
    finding['hypotheses']=[dict(status='supported',mechanism='io_blocking',
        io_detail={'file':'dev 1:2 ino 3','count':2,'impact_duration_ns':8_000_000,
                   'intervals':[{'start_ns':10_000_000,'end_ns':20_000_000}]})]
    finding['result']['frame_trace_window']={'duration_ms':100,'tracks':[
        {'thread_key':'7','thread_name':'main','kind':'state','events':[
            {'id':'state:1','name':'Io','start_ms':11,'end_ms':18},
            {'id':'state:2','name':'Io','start_ms':60,'end_ms':68}]}]}
    window=adapt(result)['frame']['items'][0]['trace_evidence']['target']
    assert [row['id'] for row in window['evidence_events']]==['state:1']


def test_java_lock_trace_marks_monitor_slice_not_sleep_state():
    result=_result()
    result['groups']=[dict(id='lock',status='supported',mechanism='lock_contention',
                           members=['observation-0'],affected_metric_count=1)]
    finding=result['findings'][0]
    finding['thread_id']=7
    finding['hypotheses']=[dict(status='supported',mechanism='lock_contention',
        wait_detail=dict(lock_kind='java_monitor',caller='Example.java:42',
                         marker='monitor contention at Example.java:42',
                         intervals=[dict(start_ns=10_000_000,end_ns=20_000_000)]))]
    finding['result']['frame_trace_window']=dict(duration_ms=100,tracks=[
        dict(thread_key='7',thread_name='main',kind='state',events=[
            dict(id='sleep',name='Sleep',start_ms=10,end_ms=20)]),
        dict(thread_key='7',thread_name='main',kind='slice',events=[
            dict(id='monitor',name='monitor contention at Example.java:42',
                 start_ms=10,end_ms=20,depth=0)])])
    window=adapt(result)['frame']['items'][0]['trace_evidence']['target']
    assert [row['id'] for row in window['evidence_events']]==['monitor']
    assert window['main_thread_key']=='7'


def test_java_lock_trace_restores_truncated_marker_from_frame_facts():
    result=_result()
    result['groups']=[dict(id='lock',status='supported',mechanism='lock_contention',
                           members=['observation-0'],affected_metric_count=1)]
    finding=result['findings'][0]
    finding['thread_id']=7
    finding['hypotheses']=[dict(status='supported',mechanism='lock_contention',
        wait_detail=dict(lock_kind='java_monitor',marker='Lock contention at Example.java:42',
                         intervals=[dict(start_ns=10_000_000,end_ns=20_000_000)]))]
    finding['result']['functions']=[dict(id=5,name='Lock contention at Example.java:42',
                                          start_ns=10_000_000,end_ns=20_000_000)]
    finding['result']['frame_trace_window']=dict(duration_ms=100,tracks=[
        dict(thread_key='7',thread_name='main',kind='state',events=[
            dict(id='sleep',name='Sleep',start_ms=10,end_ms=20)])])
    window=adapt(result)['frame']['items'][0]['trace_evidence']['target']
    assert [row['id'] for row in window['evidence_events']]==['function:5']
    assert any(track['kind']=='slice' and track['events'][0]['id']=='function:5'
               for track in window['tracks'])


def test_d_lock_trace_marks_application_d_not_dependency_sleep():
    result=_result()
    result['groups']=[dict(id='lock',status='supported',mechanism='lock_contention',
                           members=['observation-0'],affected_metric_count=1)]
    finding=result['findings'][0]
    finding['thread_id']=7
    finding['hypotheses']=[dict(status='supported',mechanism='lock_contention',
        wait_detail=dict(lock_kind='d',caller='mutex_lock',
                         intervals=[dict(start_ns=10_000_000,end_ns=20_000_000)]))]
    finding['result']['frame_trace_window']=dict(duration_ms=100,tracks=[
        dict(thread_key='8',thread_name='worker',kind='state',events=[
            dict(id='worker-d',name='D',start_ms=10,end_ms=20)]),
        dict(thread_key='7',thread_name='main',kind='state',events=[
            dict(id='main-d',name='D',start_ms=10,end_ms=20),
            dict(id='main-sleep',name='Sleep',start_ms=10,end_ms=20)])])
    window=adapt(result)['frame']['items'][0]['trace_evidence']['target']
    assert [row['id'] for row in window['evidence_events']]==['main-d']


def test_unconfirmed_frame_has_no_trace_evidence_chart():
    result=_result()
    result['findings'][0]['hypotheses']=[dict(status='proposed',mechanism='unknown')]
    result['findings'][0]['result']['frame_trace_window']=dict(duration_ms=100,tracks=[
        dict(thread_key='7',thread_name='main',kind='state',events=[])])
    result['groups']=[dict(id='unknown',status='candidate',mechanism='unknown',
                           members=['observation-0'],affected_metric_count=1)]
    assert adapt(result)['frame']['items'][0]['trace_evidence'] is None


def test_application_page_has_one_cross_frame_panel_and_empty_root_is_explained():
    html=render(_result())
    assert '<section id="progressiveApplicationPanel"' not in html
    assert '当前数据尚无可汇总的具体根因' in html
