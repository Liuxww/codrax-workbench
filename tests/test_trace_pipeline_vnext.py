import json
import os
from pathlib import Path
import random
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from time import sleep
import pytest

from perfsage.stage_cache_vnext import StageCache
from perfsage.synthetic_trace import SCENARIOS,write_trace,write_corpus
from perfsage.trace_pipeline_vnext import (run_trace,run_manifest,intersecting_pairs,frame_timeline,
    pair_binder_events,wakeup_graph,query_snapshot,is_frame_like_span,frame_phase,frame_role,
    snapshot,file_digest,frame_trace_window)
from perfsage.vnext.investigation import analyze_observation
from perfsage.vnext.legacy_report_adapter import _hypothesis_title


def test_compact_window_hydration_reused_across_deep_rounds(tmp_path, monkeypatch):
    import perfsage.trace_pipeline_vnext as pipeline
    path = write_trace(tmp_path/'hydration.trace', 1, 'nested', 'target')['path']
    facts = snapshot(path, file_digest(path))
    raw = {'_compact_index_path': str(path), '_compact_hydrated': False,
           'source_format': 'text_ftrace'}
    calls = []

    class Index:
        def __init__(self, path):
            pass
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass

    def hydrate(index, source_format, windows):
        calls.append(list(windows))
        return dict(facts)

    monkeypatch.setattr(pipeline.native_trace, 'CompactTraceIndex', Index)
    monkeypatch.setattr(pipeline, 'compact_snapshot', hydrate)
    tid = int(next(iter(facts['states'])))
    left = facts['first_ns'] // 1000
    right = max(left + 2, facts['last_ns'] // 1000)
    wide = dict(thread_id=tid, start_time_us=left, end_time_us=right,
                analysis_depth='shallow')
    narrow = dict(wide, start_time_us=left + 1, analysis_depth='deep',
                  investigation_profile='running')
    assert query_snapshot(raw, [wide], 'python') == query_snapshot(facts, [wide], 'python')
    assert query_snapshot(raw, [narrow], 'python') == query_snapshot(facts, [narrow], 'python')
    assert len(calls) == 1
    outside = dict(wide, start_time_us=right, end_time_us=right + 1)
    assert query_snapshot(raw, [outside], 'python') == query_snapshot(facts, [outside], 'python')
    assert len(calls) == 2

QUERY_BACKENDS=['python','numpy']+(['cpp'] if os.environ.get('PERFSAGE_INTERVAL_LIBRARY') else [])


def test_frame_trace_window_reuses_existing_evidence_view_for_whole_frame():
    raw={'thread_names':{'7':'main'},'states':{'7':[(0,40_000_000,'running',1,2,0),
        (40_000_000,100_000_000,'sleep',2,3,None)]}}
    functions=[dict(id=1,parent_id=None,name='doFrame',start_ns=0,end_ns=100_000_000),
               dict(id=2,parent_id=1,name='measure',start_ns=5_000_000,end_ns=35_000_000)]
    window=frame_trace_window(raw,7,0,100_000_000,functions)
    assert window['duration_ms']==100
    assert {track['kind'] for track in window['tracks']}=={'state','slice'}
    assert [event['name'] for track in window['tracks'] if track['kind']=='state'
            for event in track['events']]==['Running','Sleep']
    assert next(event['depth'] for track in window['tracks'] if track['kind']=='slice'
                for event in track['events'] if event['name']=='measure')==1
    assert not window.get('relations')


def test_frame_trace_window_retains_parent_chain_when_function_limit_applies():
    raw={'thread_names':{'7':'main'},'states':{'7':[]}}
    functions=[
        dict(id=1,parent_id=None,name='first',start_ns=0,end_ns=60_000_000),
        dict(id=2,parent_id=1,name='first child',start_ns=10_000_000,end_ns=50_000_000),
        dict(id=3,parent_id=None,name='second',start_ns=40_000_000,end_ns=100_000_000),
        dict(id=4,parent_id=3,name='second child',start_ns=50_000_000,end_ns=90_000_000),
        dict(id=5,parent_id=None,name='tiny noise',start_ns=95_000_000,end_ns=96_000_000),
    ]
    window=frame_trace_window(raw,7,0,100_000_000,functions,max_functions=4)
    events={item['name']:item for track in window['tracks'] if track['kind']=='slice'
            for item in track['events']}
    assert events['first child']['parent_event_id']==events['first']['id']
    assert events['second child']['parent_event_id']==events['second']['id']
    assert events['first child']['parent_event_id']!=events['second']['id']


def test_frame_chart_filters_counters_before_metadata_is_removed():
    base=dict(start_ns=0,end_ns=10_000_000,parent_id=None)
    counters=[dict(base,id=10,name='inputconsumer',marker_type='C'),
              dict(base,id=11,name='inputconsumer',ph='C'),
              dict(base,id=12,name='inputconsumer',kind='counter'),
              dict(base,id=13,name='H:print: C|7|inputconsumer|1'),
              dict(base,id=14,name='print C 7 inputconsumer 1'),
              dict(base,id=15,name='C|7|inputconsumer|1'),
              dict(base,id=16,name='inputconsumer',async_marker=True),
              dict(base,id=17,name='inputconsumer',marker_type='S'),
              dict(base,id=18,name='inputconsumer',ph='F'),
              dict(base,id=19,name='S|7|inputconsumer|1'),
              dict(base,id=20,name='print: F|7|inputconsumer|1')]
    normal=dict(base,id=1,name='inputconsumer')
    raw=dict(thread_names={'7':'main','8':'worker'},states={},functions={'8':counters})
    window=frame_trace_window(raw,7,0,10_000_000,[normal]+counters,
                             max_functions=1,dependency_thread_ids=[8])
    events=[event for track in window['tracks'] for event in track['events']]
    assert [event['id'] for event in events]==['function:1']
    assert events[0]['name']=='inputconsumer'  # preserve an actual same-name function
    assert not window['truncated']


@pytest.mark.parametrize('backend',QUERY_BACKENDS)
def test_function_spanning_frames_is_measured_only_inside_each_frame(backend):
    raw={'states':{'7':[(0,100_000_000,'running',1,2,0),
                        (100_000_000,200_000_000,'sleep',2,3,None)]},
         'functions':{'7':[dict(id=1,parent_id=None,name='long marker',
                                start_ns=0,end_ns=200_000_000)]},
         'thread_names':{'7':'main'},'priorities':{},'cpu_frequencies':{},
         'cpu_frequency_limits':{},'cpu_idle_intervals':[],'blocked_reasons':{},
         'binder_events':[],'binder_pairs':{},'io_intervals':[],
         'interrupt_intervals':[],'wakes':{},'quality':[],'thread_lifecycles':{},
         'last_ns':200_000_000}
    queries=[dict(thread_id=7,start_time_us=0,end_time_us=100_000,
                  investigation_profile='running',include_frame_trace=True),
             dict(thread_id=7,start_time_us=100_000,end_time_us=200_000,
                  investigation_profile='running',include_frame_trace=True)]
    first,second=query_snapshot(raw,queries,backend)
    assert first['functions'][0]['states_ns']['running']==100_000_000
    assert second['functions'][0]['states_ns']['running']==0
    assert first['functions'][0]['end_ns']==100_000_000
    assert second['functions'][0]['start_ns']==100_000_000
    assert first['frame_trace_window']['duration_ms']==100
    assert second['frame_trace_window']['duration_ms']==100


def test_frame_trace_window_includes_real_dependency_thread_facts():
    raw={'thread_names':{'7':'main','8':'binder'},
         'states':{'7':[(0,100_000_000,'sleep',1,2,0)],
                   '8':[(0,30_000_000,'sleep',3,4,0),(30_000_000,100_000_000,'running',5,6,0)]},
         'functions':{'8':[dict(id=3,parent_id=None,name='binder transaction',
                                start_ns=0,end_ns=100_000_000)]}}
    window=frame_trace_window(raw,7,0,100_000_000,[],dependency_thread_ids=[8])
    binder=[track for track in window['tracks'] if track['thread_key']=='8']
    assert {track['kind'] for track in binder}=={'state','slice'}
    assert any(event['name']=='binder transaction' for track in binder
               for event in track['events'])


def test_frame_trace_window_preserves_observed_multihop_wakeup_arrows():
    raw=dict(thread_names={'7':'main','8':'worker','9':'service'},
             states={str(tid):[(0,100_000_000,'sleep',1,2,0)] for tid in (7,8,9)},
             wakes={'7':[dict(timestamp_ns=80_000_000,waker_tid=8,source_line=12),
                         dict(timestamp_ns=100_000_000,waker_tid=8,source_line=13)],
                    '8':[dict(timestamp_ns=40_000_000,waker_tid=9,source_line=11),
                         dict(timestamp_ns=30_000_000,waker_tid=99,source_line=10)]})
    window=frame_trace_window(raw,7,0,100_000_000,[],dependency_thread_ids=[8,9])
    assert [(r['source_thread'],r['target_thread'],r['source_ms']) for r in window['relations']]==[
        ('9','8',40),('8','7',80)]
    assert all(r['id']==r['evidence_id'] for r in window['relations'])
    assert not window['relations_truncated']
    # A displayed thread alone never justifies an invented arrow.
    raw['wakes']={}
    assert frame_trace_window(raw,7,0,100_000_000,[],dependency_thread_ids=[8,9])['relations']==[]


def test_frame_query_extracts_only_same_process_render_thread_markers():
    raw={'states':{'7':[(0,50_000_000,'running',1,2,0)],
                   '8':[(0,50_000_000,'running',3,4,0)],
                   '9':[(0,50_000_000,'running',5,6,0)]},
         'functions':{'7':[dict(id=1,name='Choreographer#doFrame',
                                  start_ns=0,end_ns=50_000_000)],
                      '8':[dict(id=4,name='DrawFrames 641508',
                                  start_ns=5_000_000,end_ns=40_000_000),
                           dict(id=2,name='glCompileShader',
                                  start_ns=10_000_000,end_ns=30_000_000)],
                      '9':[dict(id=3,name='glCompileShader',
                                  start_ns=10_000_000,end_ns=30_000_000)]},
         'thread_names':{'7':'main','8':'RenderThread','9':'RenderThread'},
         'thread_process_ids':{'7':100,'8':100,'9':200},
         'priorities':{},'cpu_frequencies':{},'cpu_frequency_limits':{},
         'cpu_idle_intervals':[],'blocked_reasons':{},'binder_events':[],
         'binder_pairs':{},'io_intervals':[],'interrupt_intervals':[],
         'wakes':{},'quality':[],'thread_lifecycles':{},'last_ns':50_000_000}
    result=query_snapshot(raw,[dict(thread_id=7,start_time_us=0,end_time_us=50_000,
        investigation_profile='running',include_frame_trace=True,
        frame_vsync_id=641508)],'python')[0]
    assert {row['thread_id'] for row in result['associated_render_functions']}=={8}
    shader=next(row for row in result['associated_render_functions']
                if row['name']=='glCompileShader')
    assert shader['states_ns']['running']==20_000_000
    unlinked=query_snapshot(raw,[dict(thread_id=7,start_time_us=0,end_time_us=50_000,
        investigation_profile='running',include_frame_trace=True,
        frame_vsync_id=641509)],'python')[0]
    assert unlinked['associated_render_functions']==[]


def test_java_lock_marker_overlapping_sleep_preempts_generic_wakeup_branch():
    marker=('monitor contention with owner Binder:100 (42) at void Owner.run '
            '(Owner.java:10) blocking from void Main.draw (Main.java:2280)')
    result={'states_ns':{'running':10_000_000,'runnable':0,'sleep':80_000_000,'d':0,'io':0},
            'functions':[dict(name=marker,start_ns=10_000_000,end_ns=90_000_000)],
            'sleep_investigation':{'segments':[dict(start_ns=10_000_000,end_ns=90_000_000)]}}
    observation={'observation_id':'java-lock','thread_id':7,'start_ns':0,'end_ns':100_000_000,
                 'comparison':{'status':'single_dataset'},'result':result}
    hypotheses,_,_=analyze_observation(observation,observation)
    assert hypotheses[0]['mechanism']=='lock_contention'
    assert hypotheses[0]['status']=='supported'
    assert hypotheses[0]['wait_detail']['caller']=='Main.java:2280'
    assert hypotheses[0]['wait_detail']['impact_duration_ns']==80_000_000
    assert _hypothesis_title(hypotheses[0])=='Main.java:2280锁竞争'


def test_frame_query_carries_trace_window_without_reopening_trace(tmp_path):
    workload=write_trace(tmp_path/'frame.trace',1,'missing_wakeup','target')
    raw=snapshot(workload['path'],file_digest(workload['path']))
    query=dict(workload['queries'][0],include_frame_trace=True)
    result=query_snapshot(raw,[query],'python')[0]
    window=result['frame_trace_window']
    assert window and window['duration_ms']>0
    assert any(track['kind']=='slice' for track in window['tracks'])


def test_frame_timeline_is_measured_and_never_claims_adjacency_is_causal():
    calls=[
        {'name':'DrawFrame','start_ns':0,'end_ns':10,'complete':True,'source_lines':[1,2]},
        {'name':'RenderThread frame','start_ns':12,'end_ns':20,'complete':True,'source_lines':[3,4]},
        {'name':'unrelated','start_ns':21,'end_ns':22,'complete':True,'source_lines':[5,6]},
    ]
    got=frame_timeline(calls,7,'main')
    assert [item['name'] for item in got['items']]==['DrawFrame','RenderThread frame']
    assert got['flows']==[{'from_index':1,'to_index':2,'latency_ns':2,
        'relation_kind':'temporal_sequence','relation_source':'sorted_complete_span_adjacency',
        'causality_conclusion':'unproven'}]


def test_qualified_android_and_harmony_frame_markers_keep_typed_stage_roles():
    assert is_frame_like_span('android.view.Choreographer#doFrame 42')
    assert frame_phase('android.view.Choreographer#doFrame 42')=='frame_schedule'
    assert frame_role('android.view.Choreographer#doFrame 42')=='ui'
    assert is_frame_like_span('ArkUI UIVsyncTask frame=7')
    timeline=frame_timeline([
        {'name':'android.view.Choreographer#doFrame 42','start_ns':1,'end_ns':5,'complete':True},
        {'name':'ArkUI UIVsyncTask frame=7','start_ns':6,'end_ns':9,'complete':True},
    ],7,'main')
    assert [row['role'] for row in timeline['items']]==['ui','frame_schedule']
    assert all(row['role_authority']['source']=='trace_span_name_semantics' for row in timeline['items'])


def test_frame_marker_survives_partial_scheduler_coverage():
    calls=[{'name':'DrawFrame','start_ns':1,'end_ns':100,'complete':False,
            'marker_complete':True,'scheduler_coverage_complete':False,'unknown_ns':40}]
    timeline=frame_timeline(calls,10,'main')
    assert [row['name'] for row in timeline['items']]==['DrawFrame']


def test_missing_wakeup_keeps_closed_frame_marker_in_timeline(tmp_path):
    workload=write_trace(tmp_path/'missing.trace',1,'missing_wakeup','target')
    raw=snapshot(workload['path'],file_digest(workload['path']))
    result=query_snapshot(raw,workload['queries'],'python')[0]
    assert result['unknown_ns']>0
    assert result['functions'][0]['complete'] is False
    assert result['functions'][0]['scheduler_coverage_complete'] is False
    assert result['functions'][0]['marker_complete'] is True
    assert [row['name'] for row in result['frame_timeline']['items']]==['DrawFrame']


def test_binder_pairing_requires_unique_ordered_typed_endpoints():
    pair=pair_binder_events([
        {'event':'binder_transaction','transaction':7,'timestamp_ns':10,'emitter_tid':1,'dest_thread':2,'source_line':3},
        {'event':'binder_transaction_received','transaction':7,'timestamp_ns':15,'emitter_tid':2,'source_line':4},
    ])
    assert pair['status']=='observed' and pair['pairs'][0]['relation_kind']=='typed_binder_endpoint_pair'
    assert pair['pairs'][0]['wait_owner_claim'] is False
    ambiguous=pair_binder_events([
        {'event':'binder_transaction','transaction':7,'timestamp_ns':10},
        {'event':'binder_transaction','transaction':7,'timestamp_ns':11},
        {'event':'binder_transaction_received','transaction':7,'timestamp_ns':15},
    ])
    assert ambiguous['status']=='partial' and not ambiguous['pairs']


def test_binder_identity_may_be_reused_after_previous_pair_completed():
    rows=[]
    for stamp,event,tid,line_number in (
            (10,'binder_transaction',1,1),(15,'binder_transaction_received',2,2),
            (20,'binder_transaction',3,3),(25,'binder_transaction_received',4,4)):
        rows.append({'event':event,'transaction':7,'timestamp_ns':stamp,
                     'emitter_tid':tid,'source_line':line_number})
    result=pair_binder_events(rows)
    assert result['status']=='observed' and result['ambiguous']==[]
    assert [(row['sender_tid'],row['receiver_tid']) for row in result['pairs']]==[(1,2),(3,4)]


def test_wakeup_graph_is_multihop_bounded_and_preserves_frontier():
    raw={'states':{'10':[[0,100,'sleep',1,2]],'20':[[0,80,'sleep',3,4]],'30':[[0,70,'running',5,6]]},
         'thread_names':{'10':'main','20':'binder','30':'worker'},
         'wakes':{'10':[{'wait_start_ns':0,'timestamp_ns':90,'waker_tid':20,'exited_state':'sleep'}],
                  '20':[{'wait_start_ns':0,'timestamp_ns':70,'waker_tid':30,'exited_state':'sleep'}]}}
    full=wakeup_graph(raw,10,0,100,max_depth=8,max_nodes=8)
    assert [(edge['wakee_tid'],edge['waker_tid']) for edge in full['edges']]==[(10,20),(20,30)]
    limited=wakeup_graph(raw,10,0,100,max_depth=8,max_nodes=1)
    assert limited['status']=='budget_exhausted' and limited['truncated']
    assert limited['frontier'][0]['thread_id']==20
    continued=wakeup_graph(raw,10,0,100,max_depth=8,max_nodes=8,prior=limited)
    assert continued==full
    assert len({(row['thread_id'],row['start_ns'],row['end_ns']) for row in continued['nodes']})==3


def test_sleep_profile_keeps_waiting_priority_for_runnable_blocker_inversion():
    raw=dict(states={'10':[[0,50_000_000,'sleep',1,2,0]],
                     '20':[[0,40_000_000,'runnable',3,4,1],
                           [40_000_000,50_000_000,'running',4,5,1]]},
        functions={'10':[dict(id=1,parent_id=None,name='postAndWait',start_ns=0,end_ns=50_000_000)],'20':[]},
        thread_names={'10':'main','20':'worker'},
        wakes={'10':[dict(wait_start_ns=0,timestamp_ns=50_000_000,waker_tid=20,exited_state='sleep')]},
        priorities={'10':[(0,110,1,'sched_switch')],'20':[(0,120,3,'sched_switch')]},
        cpu_frequencies={},cpu_frequency_limits={},cpu_idle_intervals=[],blocked_reasons={},
        binder_events=[],binder_pairs={'pairs':[],'ambiguous':[]},io_intervals=[],filemap_events=[],
        interrupt_intervals=[],thread_lifecycles={},quality=[],first_ns=0,last_ns=50_000_000)
    fact,=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=50000,
                                   analysis_depth='deep',investigation_profile='sleep')],'python')
    assert fact['resource_context']['target_scheduler_priority']==110
    hypothesis=analyze_observation(dict(observation_id='f',thread_id=10,start_ns=0,end_ns=50_000_000),fact)[0][0]
    assert hypothesis['status']=='supported'
    assert hypothesis['sleep_detail']['root_cause']['mechanism']=='priority_inversion'


def test_sleep_analysis_aggregates_all_long_sleeps_with_exclusive_blocker_cost():
    raw={'states':{
            '10':[[0,200_000,'sleep',1,2,0],[300_000,500_000,'sleep',3,4,0]],
            '20':[[0,50_000,'running',5,6,0],[50_000,180_000,'sleep',7,8,0],
                  [180_000,200_000,'running',9,10,0],[300_000,500_000,'running',11,12,0]],
            '30':[[50_000,180_000,'running',13,14,0]]},
         'functions':{
            '10':[{'id':0,'parent_id':None,'name':'doFrame','start_ns':0,'end_ns':500_000},
                  {'id':1,'parent_id':0,'name':'waitFirst','start_ns':0,'end_ns':200_000},
                  {'id':2,'parent_id':0,'name':'waitSecond','start_ns':300_000,'end_ns':500_000}],
            '20':[{'id':0,'parent_id':None,'name':'WorkerWork','start_ns':0,'end_ns':500_000}],
            '30':[{'id':0,'parent_id':None,'name':'DeepWork','start_ns':50_000,'end_ns':180_000}]},
         'thread_names':{'10':'main','20':'worker','30':'deep-worker'},
         'wakes':{
            '10':[{'wait_start_ns':0,'timestamp_ns':200_000,'waker_tid':20,'exited_state':'sleep'},
                  {'wait_start_ns':300_000,'timestamp_ns':500_000,'waker_tid':20,'exited_state':'sleep'}],
            '20':[{'wait_start_ns':50_000,'timestamp_ns':180_000,'waker_tid':30,'exited_state':'sleep'}]},
         'priorities':{},'cpu_frequencies':{},'cpu_frequency_limits':{},'cpu_idle_intervals':[],
         'blocked_reasons':{},'binder_events':[],'binder_pairs':{'pairs':[],'ambiguous':[]},
         'io_intervals':[],'filemap_events':[],'interrupt_intervals':[],
         'thread_lifecycles':{},'quality':[],'last_ns':500_000}
    result=query_snapshot(raw,[{'thread_id':10,'start_time_us':0,'end_time_us':500,
        'investigation_profile':'sleep','sleep_wakeup_min_duration_us':100}],'python')[0]
    analysis=result['sleep_investigation']
    assert len(analysis['segments'])==2
    worker=next(row for row in analysis['blocker_ranking'] if row['thread_id']==20)
    deep=next(row for row in analysis['blocker_ranking'] if row['thread_id']==30)
    assert worker['contribution_ns']==270_000  # 400us responsibility - 130us delegated Sleep
    assert worker['delegated_ns']==130_000
    assert deep['contribution_ns']==130_000
    assert analysis['top_blocker']['thread_id']==20
    assert analysis['top_blocker']['representative_segment']['blocked_function']=='waitSecond'
    observation={'observation_id':'sleep-frame','thread_id':10,'start_ns':0,'end_ns':500_000,
                 'comparison':{'status':'single_dataset'},'result':result}
    hypotheses,_,_=analyze_observation(observation,observation,policy={
        'function_load_min_duration_ms':0,'function_load_min_running_ratio':0})
    assert len(hypotheses)==1 and hypotheses[0]['mechanism']=='sleep_dependency',hypotheses
    assert _hypothesis_title(hypotheses[0])=='waitSecond被worker阻塞，WorkerWork高负载'


def test_sleep_analysis_skips_sub_100_microsecond_segments():
    raw={'states':{'10':[[0,99_000,'sleep',1,2,0]]},'functions':{'10':[]},
         'thread_names':{'10':'main'},'wakes':{},'priorities':{},'cpu_frequencies':{},
         'cpu_frequency_limits':{},'cpu_idle_intervals':[],'blocked_reasons':{},
         'binder_events':[],'binder_pairs':{'pairs':[],'ambiguous':[]},'io_intervals':[],
         'filemap_events':[],'interrupt_intervals':[],'thread_lifecycles':{},'quality':[],
         'last_ns':99_000}
    result=query_snapshot(raw,[{'thread_id':10,'start_time_us':0,'end_time_us':99,
        'investigation_profile':'sleep'}],'python')[0]
    assert result['sleep_investigation']['segments']==[]
    assert result['sleep_investigation']['skipped_short_sleep_count']==1
    assert result['wakeup_source_graph']['status']=='below_minimum_sleep_duration'


def test_query_snapshot_continues_saved_wakeup_frontier_without_restarting_root():
    raw={'states':{'10':[[0,100_000,'sleep',1,2]],'20':[[0,80_000,'sleep',3,4]],
                   '30':[[0,70_000,'running',5,6]]},
         'functions':{'10':[],'20':[],'30':[]},'thread_names':{'10':'main','20':'binder','30':'worker'},
         'wakes':{'10':[{'wait_start_ns':0,'timestamp_ns':90_000,'waker_tid':20,'exited_state':'sleep'}],
                  '20':[{'wait_start_ns':0,'timestamp_ns':70_000,'waker_tid':30,'exited_state':'sleep'}]},
         'priorities':{},'cpu_frequencies':{},'cpu_frequency_limits':{},'cpu_idle_intervals':[],
         'blocked_reasons':{},'binder_events':[],'binder_pairs':{},'io_intervals':[],
         'interrupt_intervals':[],'quality':[]}
    first=query_snapshot(raw,[{'thread_id':10,'start_time_us':0,'end_time_us':100,
        'max_wakeup_nodes':1,'sleep_wakeup_min_duration_us':0}],'python')[0]['wakeup_source_graph']
    second=query_snapshot(raw,[{'thread_id':10,'start_time_us':0,'end_time_us':100,
        'max_wakeup_nodes':8,'resume_wakeup_graph':first,
        'sleep_wakeup_min_duration_us':0}],'python')[0]['wakeup_source_graph']
    assert first['status']=='budget_exhausted'
    assert [(row['wakee_tid'],row['waker_tid']) for row in second['edges']]==[(10,20),(20,30)]
    assert second['status']=='observed_sources' and not second['frontier']


def test_frequency_value_before_window_is_carried_as_interval():
    raw={'states':{'10':[[100_000,200_000,'running',1,2,0]]},'functions':{'10':[]},'thread_names':{'10':'main'},
         'priorities':{},'cpu_frequencies':{'0':[[50_000,1200,7],[160_000,1800,8]]},
         'cpu_frequency_limits':{'0':[[40_000,300,1500,5],[170_000,300,2000,6]]},'blocked_reasons':{},
         'binder_events':[],'binder_pairs':{},'io_intervals':[],'interrupt_intervals':[],
         'cpu_idle_intervals':[{'cpu':0,'idle_state':0,'start_ns':120_000,'end_ns':150_000,
                                'entry_line':9,'exit_line':10}],
         'wakes':{},'quality':[]}
    result=query_snapshot(raw,[{'thread_id':10,'start_time_us':100,'end_time_us':200}],'python')[0]
    intervals=result['resource_context']['cpu_frequency_intervals']
    assert intervals[0]['frequency']==1200 and intervals[0]['carried_from_before_window']
    assert intervals[0]['start_ns']==100_000 and intervals[0]['end_ns']==160_000
    assert intervals[1]['frequency']==1800 and intervals[1]['end_ns']==200_000
    limits=result['resource_context']['cpu_frequency_limit_intervals']
    assert limits[0]['max_frequency']==1500 and limits[0]['carried_from_before_window']
    assert limits[1]['max_frequency']==2000 and limits[1]['end_ns']==200_000
    assert result['resource_context']['cpu_idle_totals_ns']=={'0':30_000}
    assert result['resource_context']['target_running_intervals']==[
        {'start_ns':100_000,'end_ns':200_000,'cpu':0,'source_lines':[1,2]}]
    assert result['resource_context']['max_observed_cpu_frequency']==2000
    shallow=query_snapshot(raw,[{'thread_id':10,'start_time_us':100,'end_time_us':200,
                                 'analysis_depth':'shallow'}],'python')[0]
    assert shallow['resource_context']['cpu_frequency_intervals']==[]
    assert shallow['resource_context']['cpu_idle_intervals']==[]
    assert shallow['wakeup_source_graph']['status']=='not_requested_shallow'


def test_state_first_query_profiles_do_not_fetch_unrelated_fact_families():
    raw={'states':{'10':[[0,100_000,'sleep',1,2,0]],'20':[[0,100_000,'running',3,4,0]]},
         'functions':{'10':[],'20':[]},'thread_names':{'10':'main','20':'worker'},
         'priorities':{'10':[[0,120,1,'sched_switch']]},
         'cpu_frequencies':{'0':[[0,1200,1]]},'cpu_frequency_limits':{},'cpu_idle_intervals':[],
         'blocked_reasons':{'10':[{'timestamp_ns':50_000,'caller':'mutex','io_wait':0}]},
         'binder_events':[{'timestamp_ns':60_000,'event':'binder_transaction','emitter_tid':10}],
         'binder_pairs':{'pairs':[],'ambiguous':[]},
         'io_intervals':[{'issuer_tid':10,'start_ns':40_000,'end_ns':80_000,'dev':'1','sector':'2'}],
         'interrupt_intervals':[],
         'wakes':{'10':[{'wait_start_ns':0,'timestamp_ns':90_000,'waker_tid':20,'exited_state':'sleep'}]},
         'thread_lifecycles':{},'quality':[],'last_ns':100_000}
    sleep_result=query_snapshot(raw,[{'thread_id':10,'start_time_us':0,'end_time_us':100,
        'investigation_profile':'sleep'}],'python')[0]
    assert sleep_result['investigation_profile']=='sleep'
    assert sleep_result['wakeup_source_graph']['edges']
    assert sleep_result['resource_context']['top_running_threads']==[]
    assert sleep_result['resource_context']['cpu_frequency_intervals']==[]
    assert sleep_result['kernel_wait_context']=={
        'blocked_reasons':[],'io_requests':[],'d_intervals':[],'io_intervals':[]}
    d_result=query_snapshot(raw,[{'thread_id':10,'start_time_us':0,'end_time_us':100,
        'investigation_profile':'d'}],'python')[0]
    assert d_result['kernel_wait_context']['blocked_reasons']
    assert d_result['kernel_wait_context']['io_requests']==[]
    assert d_result['wakeup_source_graph']['status']=='not_requested_d'
    assert d_result['binder_context']['events']==[]


def test_d_and_io_wait_facts_remain_separate_intervals():
    raw={'states':{'10':[[0,40_000,'io',1,2,None],[40_000,100_000,'d',3,4,None]]},
         'functions':{'10':[]},'thread_names':{'10':'main'},'priorities':{},
         'cpu_frequencies':{},'cpu_frequency_limits':{},'cpu_idle_intervals':[],
         'blocked_reasons':{'10':[
             {'timestamp_ns':100,'caller':'io_schedule_timeout','io_wait':1,
              'resolved_wait_state':'io','wait_start_ns':0,'wait_end_ns':40_000},
             {'timestamp_ns':40_100,'caller':'mutex_lock','io_wait':0,
              'resolved_wait_state':'d','wait_start_ns':40_000,'wait_end_ns':100_000}]},
         'binder_events':[],'binder_pairs':{},
         'io_intervals':[{'issuer_tid':10,'start_ns':5_000,'end_ns':25_000,
                          'dev':'1','sector':'2'}],
         'filemap_events':[{'issuer_tid':10,'timestamp_ns':10_000,'dev':'1:2','ino':42}],
         'interrupt_intervals':[],'wakes':{},'quality':[],'thread_lifecycles':{},'last_ns':100_000}
    result=query_snapshot(raw,[{'thread_id':10,'start_time_us':0,'end_time_us':100,
                                'investigation_profile':'all'}],'python')[0]
    waits=result['kernel_wait_context']
    assert waits['io_intervals']==[{'start_ns':0,'end_ns':40_000,'source_lines':[1,2]}]
    assert waits['d_intervals']==[{'start_ns':40_000,'end_ns':100_000,'source_lines':[3,4]}]
    assert waits['io_requests'][0]['io_state_intervals']==[{'start_ns':0,'end_ns':40_000}]
    assert waits['io_requests'][0]['dev']=='1:2' and waits['io_requests'][0]['ino']==42
    assert waits['io_requests'][0]['io_state_match'] is True


def test_filemap_identity_uses_whole_frame_and_same_thread_not_tiny_io_bounds():
    from perfsage.analysis.pipeline import analyze_observation
    from perfsage.analysis.results import _display_hypothesis
    ms=1_000_000
    raw={'states':{'10':[[0,20*ms,'io',1,2,None],[20*ms,40*ms,'running',2,3,0],
                        [40*ms,60*ms,'io',3,4,None],[60*ms,100*ms,'running',4,5,0]]},
         'functions':{'10':[]},'thread_names':{'10':'main'},'priorities':{},
         'cpu_frequencies':{},'cpu_frequency_limits':{},'cpu_idle_intervals':[],
         'blocked_reasons':{},'binder_events':[],'binder_pairs':{},'io_intervals':[],
         'filemap_events':[dict(issuer_tid=tid,timestamp_ns=stamp*ms,dev=dev,ino=ino,ino_text=token)
             for tid,stamp,dev,ino,token in [(10,30,'123:456',0x123,'0x123'),
                 (10,70,'123:789',0x456,'0x456'),(10,80,'123:456',0x123,'0x123'),
                 (11,85,'wrong:tid',1,'0x1'),(10,100,'outside:frame',2,'0x2')]],
         'interrupt_intervals':[],'wakes':{},'quality':[],'thread_lifecycles':{},'last_ns':100*ms}
    result=query_snapshot(raw,[dict(thread_id=10,start_time_us=0,end_time_us=100_000,
        investigation_profile='all')],'python')[0]
    requests=result['kernel_wait_context']['io_requests']
    assert len(requests)==3 and all(not row['io_state_match'] for row in requests)
    assert all(row['io_association']=='frame_thread_filemap' for row in requests)
    assert all(len(row['io_state_intervals'])==2 for row in requests)
    finding=dict(observation_id='frame-filemap',thread_id=10,start_ns=0,end_ns=100*ms,result=result)
    finding['hypotheses']=analyze_observation(finding,result)[0]
    primary=_display_hypothesis(finding)
    assert primary['status']=='supported' and primary['mechanism']=='io_blocking'
    files=[primary['io_detail']]+primary['io_detail']['other_files']
    assert {row['file']:row['count'] for row in files}=={'dev 123:456 ino 0x123':2,'dev 123:789 ino 0x456':1}
    assert sum(row['impact_duration_ns'] for row in files)==40*ms


def test_competitor_frequency_weighting_keeps_actual_time_and_uncovered_runtime():
    from types import SimpleNamespace
    from perfsage.trace_pipeline_vnext import _collect_runnable_supply
    from perfsage.fact_query_index import FactQueryIndex
    raw={'states':{'2':[[0,100_000,'running',1,2,0]]},
         'cpu_frequency_limits':{'0':[(0,0,2000,1)]}}
    window=SimpleNamespace(runtime=SimpleNamespace(raw=raw,fact_index=FactQueryIndex()),
        thread=SimpleNamespace(runnable_competing_by_local={0:{2:{'thread_id':2,'running_ns':100_000}}}),
        local=0,start_ns=0,end_ns=100_000)
    evidence=SimpleNamespace(resource_context={'target_runnable_intervals':[{'start_ns':0,'end_ns':100_000}],
        'cpu_frequency_intervals':[{'cpu':0,'start_ns':0,'end_ns':40_000,'frequency':500},
         {'cpu':0,'start_ns':40_000,'end_ns':80_000,'frequency':1000}]})
    _collect_runnable_supply(window,evidence)
    result=evidence.resource_context['runnable_running_threads'][0]
    assert result['running_ns']==100_000
    assert result['equivalent_running_ns']==50_000
    assert result['cpu_load']==0.05
    assert result['frequency_covered_running_ns']==80_000


def test_runnable_facts_measure_priority_duration_and_only_cpu_use_during_runnable():
    raw={'states':{
            '10':[[0,100_000,'runnable',1,2,None],[100_000,200_000,'sleep',2,3,None]],
            '20':[[0,200_000,'running',4,5,0]],
            '30':[[0,20_000,'running',6,7,1],[20_000,200_000,'sleep',7,8,None]]},
         'functions':{'10':[],'20':[],'30':[]},
         'thread_names':{'10':'main','20':'LowerPriorityCpuUser','30':'ShortCpuUser'},
         'priorities':{'10':[[0,130,1,'sched_switch']],
                       '20':[[0,135,4,'sched_switch']],
                       '30':[[0,110,6,'sched_switch']]},
         'cpu_frequencies':{},'cpu_frequency_limits':{},'cpu_idle_intervals':[],
         'blocked_reasons':{},'binder_events':[],'binder_pairs':{},'io_intervals':[],
         'interrupt_intervals':[],'wakes':{},'quality':[],'thread_lifecycles':{},'last_ns':200_000}
    result=query_snapshot(raw,[{'thread_id':10,'start_time_us':0,'end_time_us':200,
                                'investigation_profile':'runnable'}],'python')[0]
    context=result['resource_context']
    assert context['target_runnable_priority_durations']==[
        {'scheduler_priority':130,'duration_ns':100_000}]
    assert [(row['thread_name'],row['running_ns']) for row in context['runnable_running_threads']]==[
        ('LowerPriorityCpuUser',100_000),('ShortCpuUser',20_000)]


def test_query_marks_window_spanning_reused_tid_as_ambiguous_identity():
    raw={'states':{'10':[[0,100,'running',1,2,0],[200,300,'running',3,4,0]]},
         'functions':{'10':[]},'thread_names':{'10':'worker'},'priorities':{},'cpu_frequencies':{},
         'cpu_frequency_limits':{},'cpu_idle_intervals':[],'blocked_reasons':{},'binder_events':[],
         'binder_pairs':{},'io_intervals':[],'interrupt_intervals':[],'wakes':{},'quality':[],
         'last_ns':300,'thread_lifecycles':{'10':[{'incarnation':1,'start_ns':0,'end_ns':150},
                                                   {'incarnation':2,'start_ns':180,'end_ns':None}]}}
    result=query_snapshot(raw,[{'thread_id':10,'start_time_us':0,'end_time_us':1}],'python')[0]
    assert result['thread_identity']['status']=='multiple_incarnations'


@pytest.mark.parametrize('backend',QUERY_BACKENDS)
def test_batched_windows_are_semantically_identical_to_individual_queries(backend):
    raw={'states':{'10':[[0,100_000,'running',1,2,0],[100_000,300_000,'sleep',2,3,None],
                         [300_000,500_000,'runnable',3,4,None]],
                   '20':[[0,500_000,'running',1,4,1]]},
         'functions':{'10':[{'id':0,'parent_id':None,'name':'doWork','start_ns':20_000,
                              'end_ns':450_000,'source_lines':[5,6]}],'20':[]},
         'thread_names':{'10':'main','20':'worker'},'priorities':{},'cpu_frequencies':{},
         'cpu_frequency_limits':{},'cpu_idle_intervals':[],'blocked_reasons':{},'binder_events':[],
         'binder_pairs':{},'io_intervals':[],'interrupt_intervals':[],'wakes':{},'quality':[]}
    queries=[{'thread_id':10,'start_time_us':0,'end_time_us':250,'analysis_depth':'shallow'},
             {'thread_id':10,'start_time_us':200,'end_time_us':500,'analysis_depth':'shallow'}]
    batched=query_snapshot(raw,queries,backend)
    assert batched==[query_snapshot(raw,[query],backend)[0] for query in queries]


@pytest.mark.parametrize('scenario',SCENARIOS)
@pytest.mark.parametrize('side',['baseline','target'])
def test_synthetic_ground_truth(tmp_path,scenario,side):
    workload=write_trace(tmp_path/'sample.trace',5,scenario,side)
    entry=dict(workload,side=side,trace_id='sample')
    result=run_trace(entry,tmp_path/'new-only.db')
    for actual,expected in zip(result['results'],workload['expected']):
        assert actual['states_ns']==expected['states_ns']
        assert actual['unknown_ns']==expected['unknown_ns']
        assert len(actual['functions'])==expected['function_count']
    assert not any(m['cache_hit'] for m in result['metrics'])


def test_rule_change_reuses_parse_and_source_change_invalidates(tmp_path):
    workload=write_trace(tmp_path/'sample.trace',3,'sleep')
    entry=dict(workload,side='target',trace_id='sample'); cache=tmp_path/'stages.db'
    cold=run_trace(entry,cache)
    warm=run_trace(entry,cache)
    assert [m['cache_hit'] for m in warm['metrics']]==[False,True,True]
    assert warm['results']==cold['results']
    updated=run_trace(entry,cache,analysis_version='interval-states/2')
    assert [m['cache_hit'] for m in updated['metrics']]==[False,True,False]
    assert updated['parse_key']==cold['parse_key'] and updated['query_key']!=cold['query_key']
    # Content identity, not only mtime and size: simulate same-metadata replacement.
    path=Path(workload['path']); stat=path.stat()
    path.write_bytes(path.read_bytes().replace(b'DrawFrame',b'WorkFrame'))
    os.utime(str(path),ns=(stat.st_atime_ns,stat.st_mtime_ns))
    changed=run_trace(entry,cache)
    assert [m['cache_hit'] for m in changed['metrics']]==[False,False,False]
    assert changed['parse_key']!=cold['parse_key']


def test_side_identity_and_query_window_are_isolated(tmp_path):
    workload=write_trace(tmp_path/'sample.trace',2)
    entry=dict(workload,side='target',trace_id='sample'); cache=tmp_path/'stages.db'
    first=run_trace(entry,cache)
    second=run_trace(dict(entry,side='baseline'),cache)
    assert first['parse_key']==second['parse_key']
    assert first['query_key']!=second['query_key']
    third=run_trace(dict(entry,queries=entry['queries'][:1]),cache)
    assert first['query_key']!=third['query_key'] and len(third['results'])==1


def test_stage_failure_not_cached_and_corruption_recomputed(tmp_path):
    cache=StageCache(tmp_path/'stages.db')
    def fail(): raise RuntimeError('interrupted')
    with pytest.raises(RuntimeError): cache.run('x','1',{},fail)
    good=cache.run('x','1',{},lambda:42)
    assert not good.cache_hit
    assert good.cache_reason=='computed_after_cache_entry_absent'
    assert cache.run('x','1',{},lambda:0).cache_reason=='verified_cache_hit'
    cache.state.put(good.key,dict(value=999,checksum='bad'))
    repaired_checksum=cache.run('x','1',{},lambda:42)
    assert repaired_checksum.value==42
    assert repaired_checksum.cache_reason=='computed_after_invalid_cached_artifact'
    with cache.state.db() as db:
        db.execute('UPDATE graph_cache SET payload=? WHERE cache_key=?',('broken JSON',good.key))
    assert not cache.run('x','1',{},lambda:42).cache_hit
    assert cache.run('x','1',{},lambda:0).value==42


def test_large_stage_payload_is_sharded_outside_sqlite_and_verified(tmp_path):
    cache=StageCache(tmp_path/'stages.db',inline_bytes=32)
    value={'rows':[{'name':'work','duration':index} for index in range(100)]}
    cold=cache.run('parse','1',{'source':'x'},lambda:value)
    artifact=cache.artifact_dir/(cold.key+'.json.gz')
    assert artifact.is_file() and not cold.cache_hit
    assert cache.run('parse','1',{'source':'x'},lambda:None).value==value
    artifact.write_bytes(b'corrupted')
    repaired=cache.run('parse','1',{'source':'x'},lambda:value)
    assert not repaired.cache_hit and repaired.value==value


def test_concurrent_stage_build_is_coalesced_by_cross_instance_lease(tmp_path):
    path=tmp_path/'stages.db';guard=Lock();calls=[0]
    def worker(_):
        cache=StageCache(path)
        def compute():
            with guard:calls[0]+=1
            sleep(.05);return {'facts':[1,2,3]}
        return cache.run('parse','1',{'source':'same'},compute)
    with ThreadPoolExecutor(max_workers=4) as pool:results=list(pool.map(worker,range(4)))
    assert calls==[1]
    assert all(row.value=={'facts':[1,2,3]} for row in results)
    assert sum(not row.cache_hit for row in results)==1


def test_stage_batch_coalesces_duplicate_keys_and_reuses_all_results(tmp_path):
    cache=StageCache(tmp_path/'stages.db');calls=[]
    jobs=[({'value':1},lambda:(calls.append(1) or {'result':1})),
          ({'value':2},lambda:(calls.append(2) or {'result':2})),
          ({'value':1},lambda:(calls.append(99) or {'result':99}))]
    cold=cache.run_many('investigate','1',jobs)
    assert calls==[1,2]
    assert [row.value for row in cold]==[{'result':1},{'result':2},{'result':1}]
    assert not any(row.cache_hit for row in cold)
    warm=cache.run_many('investigate','1',[(row[0],lambda:None) for row in jobs])
    assert all(row.cache_hit for row in warm)
    assert [row.value for row in warm]==[row.value for row in cold]
    looked_up=cache.lookup_many('investigate','1',[row[0] for row in jobs]+[{'value':3}])
    assert [row.value if row else None for row in looked_up]==[
        {'result':1},{'result':2},{'result':1},None]


@pytest.mark.parametrize('workers',[1,2])
def test_manifest_failure_isolated_and_rerun_reuses_success(tmp_path,workers):
    manifest=write_corpus(tmp_path/'corpus',1)
    data=json.loads(manifest.read_text(encoding='utf-8'))
    data['traces']=data['traces'][:2]
    data['traces'].append(dict(side='target',trace_id='missing',path='missing.trace',queries=[]))
    manifest.write_text(json.dumps(data),encoding='utf-8')
    cache=tmp_path/'stages.db'
    result=run_manifest(manifest,cache,workers=workers)
    assert [r['status'] for r in result['traces']]==['available','available','failed']
    again=run_manifest(manifest,cache,workers=workers)
    assert all(r['metrics'][1]['cache_hit'] for r in again['traces'][:2])


def test_sweep_pairs_equal_naive_including_nested_and_touching():
    rng=random.Random(812)
    functions=[]; windows=[]
    for i in range(100):
        a=rng.randrange(1000); functions.append(dict(start_ns=a,end_ns=a+rng.randrange(1,500)))
        a=rng.randrange(1000); windows.append((a,a+rng.randrange(1,500)))
    expected={(q,f) for q,(a,b) in enumerate(windows) for f,n in enumerate(functions)
              if a<n['end_ns'] and n['start_ns']<b}
    assert set(intersecting_pairs(functions,windows))==expected
    assert list(intersecting_pairs([dict(start_ns=0,end_ns=10)],[(10,20)]))==[]


def test_cpp_pipeline_matches_numpy(tmp_path):
    if not os.environ.get('PERFSAGE_INTERVAL_LIBRARY'): pytest.skip('native library not configured')
    workload=write_trace(tmp_path/'sample.trace',20,'nested')
    entry=dict(workload,side='target',trace_id='sample'); cache=tmp_path/'stages.db'
    numpy=run_trace(entry,cache,'numpy')
    cpp=run_trace(entry,cache,'cpp')
    assert cpp['results']==numpy['results']
    assert cpp['metrics'][1]['cache_hit']
