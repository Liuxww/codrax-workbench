"""Per-lock owner contribution filtering through the production TXT/SYS ABI."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture


def run_case(tmp_path, format, window, *, duplicate=False, budget=None, deferred=False, uniform=False, microscopic=False):
    names={100:'com.example.app',200:'small',201:'boundary',202:'largest',203:'otherBoundary',204:'otherLargest'}
    if uniform:names.update({tid:f'owner{tid}' for tid in range(205,211)})
    if microscopic:names[205]='microscopic'
    cpus={tid:i for i,tid in enumerate(names)};events=[]
    def emit(ms,tid,body):events.append((round(1_000_000_000+ms*1_000_000),len(events),tid,body))
    def call(a,b,tid,name):emit(a,tid,'print: B|100|'+name);emit(b,tid,'print: E')
    for tid in names:
        emit(-20,tid,f'sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm={names[tid]} next_pid={tid} next_prio=120')
        call(-19,-18,tid,'identity')
        emit(210,tid,f'sched_switch: prev_comm={names[tid]} prev_pid={tid} prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120')
        if tid!=100:call(0,200,tid,'ownerWork')
    call(-1,0,100,'Choreographer#doFrame 41');call(0,200,100,'Choreographer#doFrame 42')
    def wait(a,b,owner,lock):
        marker=f'Lock contention on {lock} lock (owner tid: {owner})'
        call(a,b+.002,100,marker)
        if duplicate:call(a,b+.001,100,marker)
        emit(a,100,'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120')
        emit(b,owner,'sched_wakeup: comm=com.example.app pid=100 prio=120 success=1 target_cpu=0')
        emit(b,100,'sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    # A totals 100ms: 9% drops, equality at 10% stays, 81% comes first.
    if uniform:
        for i,tid in enumerate(range(200,211)):wait(10+6*i,15+6*i,tid,'A')
    else:
        wait(10,19,200,'A');wait(20,25,201,'A');wait(26,31,201,'A');wait(32,112.9 if microscopic else 113,202,'A')
        if microscopic:wait(120,120.1,205,'A')
    # B has its own 20ms denominator, so its 2ms boundary stays too.
    if not uniform:wait(130,132,203,'B');wait(133,151,204,'B')
    # This main-thread fixture has no RenderThread. Use the previous doFrame end.
    events.sort()
    if format=='text_ftrace':
        path=tmp_path/'share.ftrace'
        path.write_text(''.join(f'{names[tid]}-{tid} (100) [{cpus[tid]:03}] .... {1+ns/1e9:.9f}: {body}\n' for ns,_,tid,body in events),encoding='utf8')
    else:
        rows=[];processors=[]
        for ns,_,tid,body in events:
            kind,body=body.split(': ',1)
            fields={'buf':body} if kind=='print' else {k:int(v) if v.lstrip('-').isdigit() else v for k,v in re.findall(r'(\w+)=([^\s]+)',body)}
            rows.append((ns,kind,tid,fields));processors.append(cpus[tid])
        path=capture(tmp_path/'share.sys',rows,names=names,processes={tid:100 for tid in names},cpus=processors)
    source=_source('share',path,format=format,platform='all',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config();config['frame_platform']='guest';config['thresholds']['sleep_wakeup_min_duration_us']=250
    if budget is not None:config['budgets']['max_investigation_nodes']=budget
    manifest=dict(run_id='share',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'share','share',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,defer_frame_explanations=deferred,
                   input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    if window is not None:request['frame_fact_window_ms']=window
    return next(f for f in native_unit.execute(request)['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==42)


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window',[None,200])
@pytest.mark.parametrize('duplicate',[False,True])
def test_share_uses_per_lock_union_and_accumulates_each_owner(tmp_path,format,window,duplicate):
    f=run_case(tmp_path,format,window,duplicate=duplicate)
    locks={tuple(c['lock_group']):c for c in f['native_frame_explanations'] if c.get('lock_group')}
    a=locks['art_runtime_lock','A lock'];b=locks['art_runtime_lock','B lock']
    assert a['impact_duration_ns']==100_000_000 and b['impact_duration_ns']==20_000_000
    assert {o['thread_id'] for o in a['blocking_chain']}=={201,202}
    assert {o['thread_id'] for o in b['blocking_chain']}=={203,204}
    assert {o['thread_id'] for o in a['lock_owners']}=={201,202}
    assert [o['thread_id'] for o in a['blocking_chain']]==[202,201]
    assert 'owner_analysis' not in a and 'owner_analysis' not in b


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window',[None,200])
@pytest.mark.parametrize('budget',[0,6])
def test_largest_owner_gets_shared_budget_before_small_threads(tmp_path,format,window,budget):
    # Sleep already resolved these exact owner intervals. Reuse must cost zero new nodes.
    f=run_case(tmp_path,format,window,budget=budget,deferred=True)
    receipts=f['native_frame_work_facts']['scenario_evidence']['lock_dependency_results']
    assert receipts[0]['thread_id']==202
    assert receipts[0]['analysis_status']==('analyzed' if budget else 'not_checked')
    small=next(r for r in receipts if r['thread_id']==200)
    assert small['analysis_status']=='filtered'
    assert small['contribution_ns']==9_000_000 and small['lock_wait_ns']==100_000_000
    assert small['minimum_contribution_ns']==10_000_000
    assert 'result' not in small
    analyzed = [r for r in receipts if r['analysis_status'] == 'analyzed']
    assert {r['thread_id'] for r in analyzed} == ({201, 202, 203, 204} if budget else set())
    assert all(r['reused_dependency'] for r in analyzed)


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window',[None,200])
def test_all_small_owners_keep_measured_lock_without_unconfirmed_diagnosis(tmp_path,format,window):
    f=run_case(tmp_path,format,window,uniform=True)
    a=next(c for c in f['native_frame_explanations'] if c.get('lock_group')==['art_runtime_lock','A lock'])
    assert a['impact_duration_ns']==55_000_000
    assert 'owner_analysis' not in a and not a['blocking_chain'] and not a['lock_owners']
    assert a['blocking_status']=='owner_contribution_filtered'
    assert '贡献均不足' in a['evidence']


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window',[None,200])
def test_detail_never_resurrects_sampled_owners_without_deep_admission(tmp_path,format,window):
    f=run_case(tmp_path,format,window,microscopic=True)
    a=next(c for c in f['native_frame_explanations'] if c.get('lock_group')==['art_runtime_lock','A lock'])
    assert {o['thread_id'] for o in a['blocking_chain']}=={201,202}
    assert {o['thread_id'] for o in a['lock_owners']}=={201,202}
    assert a['impact_duration_ns']==100_000_000
