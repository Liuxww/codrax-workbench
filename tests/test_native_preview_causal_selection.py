"""Actual native scopes select final-root relations, not all graph candidates.

Runtime requires this feature's matching rebuilt library; collection alone is
not evidence that a pre-feature DLL implements the new contract.
"""
import hashlib
import json

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config,_source


def trace(path):
    rows=[]
    names={100:'com.example.main',200:'selectedWorker',300:'otherWaker',400:'rootWorker',0:'swapper'}
    def event(stamp,tid,kind,body,cpu):
        rows.append((stamp,len(rows),'%s-%d (%d) [%03d] .... %.9f: %s: %s\n'%(
            names[tid],tid,tid,cpu,stamp,kind,body)))
    def switch(stamp,tid,other,state,cpu):
        event(stamp,tid,'sched_switch','prev_pid=%d prev_prio=120 prev_state=%s ==> next_pid=%d next_prio=120'%(tid,state,other),cpu)
    def wake(stamp,tid,target,cpu):
        event(stamp,tid,'sched_wakeup','pid=%d prio=120 success=1 target_cpu=0'%target,cpu)
    def call(start,end,tid,name,cpu):
        event(start,tid,'print','B|%d|%s'%(tid,name),cpu);event(end,tid,'print','E|%d'%tid,cpu)
    for tid,cpu in [(100,0),(200,1),(300,2),(400,3)]:switch(.999,0,tid,'R',cpu)
    call(1,1.1,100,'Choreographer#doFrame 42',0)
    call(1.001,1.094,100,'postAndWait',0)
    switch(1.002,100,0,'S',0);wake(1.029,300,100,2);switch(1.030,0,100,'R',0)
    switch(1.041,100,0,'S',0);wake(1.090,200,100,1);switch(1.092,0,100,'R',0)
    switch(1.101,100,0,'S',0)
    call(1.003,1.098,200,'selectedWorkerWait',1)
    switch(1.010,200,0,'S',1);wake(1.078,400,200,3);switch(1.080,0,200,'R',1)
    switch(1.102,200,0,'S',1)
    call(1.003,1.031,300,'otherWork',2);switch(1.032,300,0,'S',2)
    call(1.003,1.099,400,'rootCompute',3);switch(1.103,400,0,'S',3)
    path.write_text(''.join(row for _,_,row in sorted(rows)),encoding='utf-8')
    return path


def execute(tmp_path,count=1,include_manifest=False):
    path=trace(tmp_path/'causal.ftrace');sources=[]
    for index in range(count):
        sources.append(_source('causal-%d'%index,path,sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
    config=_config();config['frame_platform']='aosp'
    manifest=dict(run_id='causal-preview',config=config,sources=sources,metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'causal-preview','causal-preview',native_unit.implementation_identity())
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/source['source_id'])) for source in sources]
    analysis=native_unit.execute(request)['analysis']
    return (analysis,manifest) if include_manifest else analysis


def objects(value):
    if isinstance(value,dict):
        yield value
        for child in value.values():yield from objects(child)
    elif isinstance(value,list):
        for child in value:yield from objects(child)


def test_final_root_chain_drops_unselected_other_blocker_from_native_response(tmp_path,monkeypatch):
    analysis,manifest=execute(tmp_path,include_manifest=True)
    finding=next(row for row in analysis['findings'] if row.get('thread_id')==100)
    primary=finding['primary_conclusion']
    assert primary['mechanism']=='sleep_dependency'
    assert primary['sleep_detail']['blocker_thread_id'] in (200,400)
    chart=finding['frame_trace_window'];selection=chart['preview_selection']
    assert selection['schema']=='native-preview-selection/1' and selection['authoritative'] is True
    assert selection['source_id']==finding['source_id']
    assert {200,400}<=set(selection['causal_thread_ids']) and 300 not in selection['causal_thread_ids']
    assert 100 in selection['fixed_thread_ids']
    assert 300 not in {int(track['thread_key']) for track in chart['tracks']}
    pairs={(int(edge['source_thread']),int(edge['target_thread'])) for edge in chart['relations']}
    assert {(200,100),(400,200)}<=pairs and (300,100) not in pairs
    assert {edge['id'] for edge in chart['relations']}==set(selection['relation_ids'])
    def saved_previews(value):
        if isinstance(value,dict):
            if value.get('schema')=='native-frame-preview-facts/1':yield value
            for child in value.values():yield from saved_previews(child)
        elif isinstance(value,list):
            for child in value:yield from saved_previews(child)
    previews=list(saved_previews(finding));assert previews
    for saved in previews:
        assert 300 not in {int(track['thread_key']) for track in saved.get('tracks',[])}
        assert all(300 not in (int(edge['source_thread']),int(edge['target_thread'])) for edge in saved.get('relations',[]))
    # Canonical recovery facts retain the investigated alternative. The actual
    # public report boundary, not the private C++ display_evidence member,
    # must omit its original preview calls/track/graph copies.
    assert any(node.get('waker_tid')==300 for node in objects(finding))
    from perfsage.vnext.native_result_projection import trace_result
    from perfsage.vnext.legacy_report_adapter import adapt
    from perfsage.reporting import ReportRenderer
    def forbidden(*args,**kwargs):raise AssertionError('report must use saved native facts')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    payload=adapt(trace_result(analysis,manifest))
    displayed=[item['trace_evidence'] for item in payload['frame']['items'] if item.get('trace_evidence')]
    assert displayed
    for node in objects(displayed):
        assert not any(str(node.get(key))=='300' for key in
                       ('thread_id','waker_tid','wakee_tid','source_thread','target_thread','blocker_thread_id'))
    assert 'otherWork' not in json.dumps(displayed)
    html=ReportRenderer().render(payload,report_title='Controlled causal preview')
    assert 'otherWork' not in html
    assert 'rootCompute' in html and 'thread-300' not in html


def test_same_thread_numbers_in_two_sources_keep_independent_contracts(tmp_path):
    findings=[row for row in execute(tmp_path,count=2)['findings'] if row.get('thread_id')==100]
    assert {row['source_id'] for row in findings}=={'causal-0','causal-1'}
    for finding in findings:
        chart=finding['frame_trace_window'];selection=chart['preview_selection']
        assert selection['source_id']==finding['source_id']
        assert all(track['source_id']==finding['source_id'] for track in chart['tracks'])
        assert all(edge['source_id']==finding['source_id'] for edge in chart['relations'])
        assert 300 not in selection['causal_thread_ids']


def test_cpu_fence_window_keeps_fixed_pipeline_calls_without_nonroot_wakes(tmp_path):
    from test_native_fence_window_boundaries import analyze
    _,window=analyze(tmp_path)
    chart=window['raw_trace_window'];selection=chart['preview_selection']
    assert selection['schema']=='native-preview-selection/1'
    assert {100,101,302,303}<=set(selection['fixed_thread_ids'])
    assert not selection['relation_ids'] and not chart['relations']
    assert {100,101,302,303}<={int(track['thread_key']) for track in chart['tracks']}
    for tid in (100,101,302,303):
        assert any(track['events'] for track in chart['tracks'] if int(track['thread_key'])==tid and track['kind']=='slice')
