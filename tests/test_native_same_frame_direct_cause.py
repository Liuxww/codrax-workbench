"""A matched renderer publishes its work once at the whole-frame boundary."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from perfsage.vnext.frame_card_records import prepare
from test_native_frame_report_parity import joint_trace
from test_native_parallel_1_sources_scopes import _config,_source
from test_sys_native_facts import capture


def test_ungrouped_frame_retains_only_admitted_external_sleep_supplement():
    from perfsage.vnext.legacy_report_adapter import _saved_frame_explanations
    chain=dict(root_cause_id='sleep_dependency',impact_admission='admitted',
               investigation_parent=dict(family='sleep_wakeup_dependency',worker_tid=103))
    other=dict(root_cause_id='function_load',impact_admission='admitted')
    finding=dict(observation_id='single',native_frame_explanations=[
        other,chain,dict(chain,impact_admission='below_threshold')])
    assert _saved_frame_explanations([finding],eligible_ids=set(),audit_out={})=={'single':[chain]}


@pytest.mark.parametrize('platform',['aosp','guest'])
@pytest.mark.parametrize('ready_ms',[2,22])
def test_external_scheduler_wait_after_renderer_dedup(tmp_path,platform,ready_ms):
    from perfsage.report_html_projection import project_frame_fields
    path=joint_trace(tmp_path/'external.ftrace',post_wait=False,previous_frame=True)
    lines=path.read_text(encoding='utf8').replace('1.011000000','1.041000000').replace(
        '1.012000000','1.042000000').replace('1.013000000','1.043000000').splitlines()
    # Main waits for SyncGroup, which in turn waits for a runnable worker.
    # A later, longer wait on this same frame's renderer owns the top slot.
    lines.extend([
        'worker-103 (100) [001] .... 0.990000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=S ==> next_comm=worker next_pid=103 next_prio=120',
        'com.example.app-100 (100) [000] .... 1.010000000: sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=SyncGroup next_pid=102 next_prio=120',
        'SyncGroup-102 (100) [000] .... 1.011000000: sched_switch: prev_comm=SyncGroup prev_pid=102 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120',
        'worker-103 (100) [001] .... 1.011000000: sched_switch: prev_comm=worker prev_pid=103 prev_prio=120 prev_state=R ==> next_comm=load next_pid=200 next_prio=120',
        f'load-200 (200) [001] .... 1.{11+ready_ms:03d}000000: sched_switch: prev_comm=load prev_pid=200 prev_prio=120 prev_state=S ==> next_comm=worker next_pid=103 next_prio=120',
        'worker-103 (100) [001] .... 1.036000000: sched_wakeup: comm=SyncGroup pid=102 prio=120 success=1 target_cpu=0',
        'idle-0 (0) [000] .... 1.036100000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=SyncGroup next_pid=102 next_prio=120',
        'SyncGroup-102 (100) [000] .... 1.037000000: sched_wakeup: comm=com.example.app pid=100 prio=120 success=1 target_cpu=0',
        'SyncGroup-102 (100) [000] .... 1.038000000: sched_switch: prev_comm=SyncGroup prev_pid=102 prev_prio=120 prev_state=S ==> next_comm=com.example.app next_pid=100 next_prio=120',
        'worker-103 (100) [001] .... 1.110000000: sched_switch: prev_comm=worker prev_pid=103 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120'])
    lines.sort(key=lambda line:line.split('.... ')[1].split(':')[0])
    path.write_text('\n'.join(lines)+'\n',encoding='utf8')
    config=_config();config['frame_platform']=platform
    source=_source('frame',path,platform='all',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    manifest=dict(run_id='frame',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'frame','frame',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    result=native_unit.execute(request)
    frame=next(f for f in result['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==42)
    assert any(row['impact_admission']=='internal_frame_dependency' for row in frame['frame_analysis']['candidate_audit'])
    card=next(f['frame_card'] for f in prepare(result,manifest)['analysis']['findings'] if f['frame_card']['target']['vsync_id']==42)
    roots=project_frame_fields(card)['target']['analysis_results']
    assert roots[0]['thread_id']==101
    deps=[r for r in roots if r['root_cause_id']=='sleep_dependency']
    if ready_ms==22:
        [dep]=deps
        assert 'SyncGroup' in dep['root_cause'] and 'worker' in dep['root_cause']
        assert 'CPU调度延迟' in dep['root_cause'] and '22.00 ms' in dep['evidence']
        chart=card['trace_evidence']['target']
        events={event['id']:event for track in chart['tracks'] if track['thread_id']==103
                and track['kind']=='state' for event in track['events']}
        marks=[m for m in chart.get('evidence_events',[]) if m['rank']==dep['rank']]
        assert marks and all(m['thread_id']==103 and events[m['id']]['name']=='Runnable' for m in marks)
        assert sum(span['end_ms']-span['start_ms'] for m in marks for span in m['ranges'])==pytest.approx(22)
        assert not any(str(edge['source_thread'])=='103' and str(edge['target_thread'])=='100'
                       for edge in chart['relations'])
        assert not any(r.get('state_supplement') for r in roots)
    else:
        assert not deps


@pytest.mark.parametrize('platform',['guest','aosp'])
@pytest.mark.parametrize('render_id',[41,42,43])
def test_renderer_scheduling_delay_is_not_also_a_same_frame_blocker(tmp_path,platform,render_id):
    from perfsage.report_html_projection import project_frame_fields
    path=joint_trace(tmp_path/'scheduled.ftrace',post_wait=False,previous_frame=True,render_identity=render_id)
    lines=path.read_text(encoding='utf8').splitlines()
    if render_id==41:
        # The same TID also draws 42, but only after waking main for the prior frame.
        lines.extend([
            'RenderThread-101 (100) [000] .... 1.090000000: print: B|100|DrawFrame 42',
            'RenderThread-101 (100) [000] .... 1.090900000: print: E'])
    lines.extend([
        'RenderThread-101 (100) [000] .... 1.014000000: sched_switch: prev_comm=RenderThread prev_pid=101 prev_prio=120 prev_state=R ==> next_comm=load next_pid=200 next_prio=120',
        'load-200 (200) [000] .... 1.078000000: sched_switch: prev_comm=load prev_pid=200 prev_prio=120 prev_state=S ==> next_comm=RenderThread next_pid=101 next_prio=120'])
    lines.sort(key=lambda line:line.split('.... ')[1].split(':')[0])
    path.write_text('\n'.join(lines)+'\n',encoding='utf8')
    config=_config();config['frame_platform']=platform
    source=_source('frame',path,platform='all',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    manifest=dict(run_id='frame',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'frame','frame',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    result=native_unit.execute(request)
    frame=next(f for f in result['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==42)
    waits=[h['mechanism'] for h in frame['hypotheses'] if (h.get('sleep_detail') or {}).get('blocker_thread_id')==101]
    if render_id!=42:
        assert waits
        if render_id==41:
            assert any(p['thread_id']==101 for p in frame['frame_analysis']['participants'])
            assert frame['dominant_states'][0]['title'].startswith('本帧渲染开始前，')
        return
    assert not waits
    assert any(c.get('reason')=='main_wait_overlaps_same_frame_render_work'
               for c in frame['frame_analysis']['candidate_audit'])
    assert any(h['thread_id']==101 and h['scheduler_state']=='runnable' for h in frame['hypotheses'])
    card=next(f['frame_card'] for f in prepare(result,manifest)['analysis']['findings'] if f['frame_card']['target']['vsync_id']==42)
    roots=project_frame_fields(card)['target']['analysis_results']
    assert not any('被RenderThread阻塞' in r['root_cause'] for r in roots)


@pytest.mark.parametrize('format',['text_ftrace','openharmony_sys'])
@pytest.mark.parametrize('window',[None,200])
@pytest.mark.parametrize('matched',[True,False])
def test_internal_renderer_function_is_direct_but_other_frame_wait_remains(tmp_path,format,window,matched):
    path=joint_trace(tmp_path/'frame.ftrace',post_wait=False)
    text=path.read_text(encoding='utf8')
    if not matched:text=text.replace('DrawFrame 42','DrawFrame 43')
    lines=text.splitlines(keepends=True)+[
        'com.example.app-100 (100) [000] .... 0.998000000: print: B|100|Choreographer#doFrame 41\n',
        'com.example.app-100 (100) [000] .... 0.999000000: print: E\n']
    lines.sort(key=lambda line:float(line.split('.... ')[1].split(':')[0]))
    text=''.join(lines)
    if format=='text_ftrace':path.write_text(text,encoding='utf8')
    else:
        rows=[];cpus=[]
        for line in text.splitlines():
            tid,cpu,stamp,kind,body=re.search(r'-(\d+) \(\d+\) \[(\d+)\].*? ([\d.]+): (\w+): (.*)',line).groups()
            fields={'buf':body} if kind=='print' else {k:int(v) if v.lstrip('-').isdigit() else v
                for k,v in re.findall(r'(\w+)=([^\s]+)',body)}
            rows.append((round(float(stamp)*1e9),kind,int(tid),fields));cpus.append(int(cpu))
        path=capture(tmp_path/'frame.sys',rows,names={100:'com.example.app',101:'RenderThread'},
            processes={100:100,101:100},cpus=cpus)
    config=_config();config['frame_platform']='guest'
    source=_source('frame',path,format=format,platform='all',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    manifest=dict(run_id='frame',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'frame','frame',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    if window is not None:request['frame_fact_window_ms']=window
    result=native_unit.execute(request)
    frame=next(f for f in result['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==42)
    wrapped=[h for h in frame['hypotheses'] if h.get('mechanism')=='sleep_dependency' and
        (h.get('sleep_detail') or {}).get('blocker_thread_id')==101]
    if not matched:
        assert wrapped  # A renderer from another frame is still an external dependency.
        assert [row['state'] for row in frame['dominant_states']]==['sleep']
        return
    assert not wrapped
    direct=next(h for h in frame['hypotheses'] if h['mechanism']=='function_load' and h['thread_id']==101)
    assert direct['impact_duration_ns']==direct['function_detail']['exclusive_running_ns']
    audit=frame['frame_analysis']['candidate_audit']
    assert any(h.get('impact_admission')=='internal_frame_dependency' and h['sleep_detail']['blocker_thread_id']==101 for h in audit)
    card=next(f['frame_card'] for f in prepare(result,manifest)['analysis']['findings'] if f['frame_card']['target']['vsync_id']==42)
    roots=card['target']['analysis_results']
    assert any(c['thread_id']==101 and c['root_cause_id'] in ('function_load','shader_compile') for c in roots)
    assert len([c for c in roots if c.get('thread_id')==101])==1
    assert not any('被RenderThread阻塞' in c['root_cause'] for c in roots)
    from perfsage.report_html_projection import project_frame_fields
    assert [row['state'] for row in frame['dominant_states']]==['running']
    assert not any(r.get('state_supplement') for r in project_frame_fields(card)['target']['analysis_results'])
