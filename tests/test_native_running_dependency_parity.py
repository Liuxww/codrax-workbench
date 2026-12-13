"""The same Running winner must be displayed locally and propagated upstream."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source
from test_native_small_lock_wait import wait_trace
from test_sys_native_facts import capture


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('mode', ['supply', 'function', 'missing_frequency', 'excluded_supply'])
def test_blocker_running_choice_matches_parent_wait(tmp_path, format, mode):
    path=wait_trace(tmp_path,'text_ftrace',.012)
    # The worker remains Running on CPU1 throughout its parent's long Sleep.
    lines=[line for line in path.read_text(encoding='utf8').splitlines(True)
           if not ('sched_switch:' in line and ('1.020000000:' in line or '1.089900000:' in line) and '[001]' in line)]
    work_ms=60 if mode=='function' else 8
    lines += ['worker-200 (100) [001] .... 1.021000000: print: B|100|workerWork\n',
              'worker-200 (100) [001] .... %.9f: print: E\n'%(1.021+work_ms/1000),
              'worker-200 (100) [001] .... 1.090100000: sched_switch: prev_comm=worker prev_pid=200 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120\n']
    for cpu in (0,1):
        if cpu==1 and mode=='missing_frequency':continue
        lines += [f'swapper-0 (0) [{cpu:03d}] .... 0.980000000: cpu_frequency: state=2000000 cpu_id={cpu}\n',
                  f'swapper-0 (0) [{cpu:03d}] .... 0.995000000: cpu_frequency: state={1600000 if cpu==1 else 2000000} cpu_id={cpu}\n']
    lines.sort(key=lambda line:float(line.split('.... ')[1].split(':')[0]))
    if format=='text_ftrace':path.write_text(''.join(lines),encoding='utf8')
    else:
        rows=[];cpus=[]
        for line in lines:
            tid,cpu,stamp,kind,body=re.search(r'-(\d+) \(\d+\) \[(\d+)\].*? ([\d.]+): (\w+): (.*)',line).groups()
            fields={'buf':body} if kind=='print' else {
                key:int(value) if value.lstrip('-').isdigit() else value
                for key,value in re.findall(r'(\w+)=([^\s]+)',body)}
            rows.append((round(float(stamp)*1e9),kind,int(tid),fields));cpus.append(int(cpu))
        path=capture(tmp_path/'worker.sys',rows,names={100:'com.example.app',101:'RenderThread',200:'worker'},
                     processes={100:100,101:100,200:100},cpus=cpus)
    source=_source('worker',path,format=format,platform='all',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config();config['frame_platform']='guest'
    if mode=='excluded_supply':config['constraints']['exclude_mechanisms']=['cpu_supply']
    manifest=dict(run_id='worker',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'worker','worker',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,defer_frame_explanations=True,frame_fact_window_ms=200,
                   input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    frame=next(f for f in native_unit.execute(request)['analysis']['findings'] if f['scope'].get('do_frame_vsync_id')==42)
    assert frame['frame_responsibility']['status']=='linked'
    blocker=frame['result']['sleep_investigation']['top_blocker']
    assert blocker['thread_id']==200
    assert 'primary_conclusion' in blocker['result'],blocker['result']
    local=blocker['result']['primary_conclusion'];parent=frame['primary_conclusion']
    assert local['status']=='supported'
    # 60 ms at 80% on the smaller cluster is 32.0016 ms of work, less than
    # the 32.6648 ms supply loss. 8 ms is below the work gate after scaling.
    expected={'supply':'cpu_supply', 'function':'cpu_supply',
              'missing_frequency':'function_load', 'excluded_supply':'thread_high_load'}
    assert local['mechanism']==expected[mode],local
    if mode=='function':
        assert local['impact_duration_ns']==32_664_800
    if mode=='missing_frequency':
        assert local['function_detail']['uncovered_exclusive_running_ns']==8_000_000
    assert parent['mechanism']=='sleep_dependency' and parent['status']=='supported'
    assert parent['impact_duration_ns']==min(local['impact_duration_ns'],blocker['contribution_ns'])
    assert parent['sleep_detail']['root_cause']['mechanism']==local['mechanism']
    if mode=='supply':
        assert local['supply_counterfactual']['compute_scale_basis']=='heuristic_not_measured'
