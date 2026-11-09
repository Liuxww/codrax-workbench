"""A below-admission lock must not stop a joint frame's observed wait chain."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture


def wait_trace(tmp_path, format, lock_ms):
    events = []
    def event(ms, tid, name, body, cpu=0):
        events.append((ms, f'{name}-{tid} (100) [{cpu:03d}] .... {1+ms/1000:.9f}: {body}\n'))
    def switch(ms, prev, name, state, nxt, next_name, cpu=0):
        event(ms, prev, name, f'sched_switch: prev_comm={name} prev_pid={prev} prev_prio=120 prev_state={state} ==> next_comm={next_name} next_pid={nxt} next_prio=120', cpu)
    switch(-10, 0, 'swapper', 'R', 100, 'com.example.app')
    switch(-10, 0, 'swapper', 'R', 200, 'worker', 1)
    event(0, 100, 'com.example.app', 'print: B|100|Choreographer#onVsync 42')
    event(.001, 100, 'com.example.app', 'print: E')
    event(.002, 100, 'com.example.app', 'print: B|100|Choreographer#doFrame 42')
    event(2, 100, 'com.example.app', 'print: B|100|monitor contention with owner Worker (200)')
    switch(2, 100, 'com.example.app', 'S', 0, 'swapper')
    event(2+lock_ms, 200, 'worker', 'sched_wakeup: comm=com.example.app pid=100 prio=120 success=1 target_cpu=0', 1)
    switch(2+lock_ms, 0, 'swapper', 'S', 100, 'com.example.app')
    event(2+lock_ms, 100, 'com.example.app', 'print: E')
    event(10.5, 100, 'com.example.app', 'print: B|100|postAndWait')
    switch(11, 100, 'com.example.app', 'S', 101, 'RenderThread')
    event(12, 101, 'RenderThread', 'print: B|100|DrawFrames 42')
    event(15, 101, 'RenderThread', 'print: E')
    event(16, 101, 'RenderThread', 'sched_wakeup: comm=com.example.app pid=100 prio=120 success=1 target_cpu=0')
    switch(16, 101, 'RenderThread', 'S', 100, 'com.example.app')
    event(17, 100, 'com.example.app', 'print: E')
    switch(20, 100, 'com.example.app', 'S', 0, 'swapper')
    switch(20, 200, 'worker', 'R', 300, 'load', 1)
    switch(89.9, 300, 'load', 'S', 200, 'worker', 1)
    event(90, 200, 'worker', 'sched_wakeup: comm=com.example.app pid=100 prio=120 success=1 target_cpu=0', 1)
    switch(90, 0, 'swapper', 'S', 100, 'com.example.app')
    event(100, 100, 'com.example.app', 'print: E')
    switch(110, 100, 'com.example.app', 'S', 0, 'swapper')
    lines = [line for _, line in sorted(events, key=lambda row: row[0])]
    if format == 'text_ftrace':
        path = tmp_path/'wait.ftrace'; path.write_text(''.join(lines), encoding='utf8')
    else:
        rows = []
        for line in lines:
            tid, stamp, kind, body = re.search(r'-(\d+) \(\d+\).*? ([\d.]+): (\w+): (.*)', line).groups()
            fields = {'buf': body} if kind == 'print' else {
                key: int(value) if value.lstrip('-').isdigit() else value
                for key, value in re.findall(r'(\w+)=([^\s]+)', body)}
            # The SYS fixture writes one CPU page; both paths retain the
            # explicit per-thread switch/wakeup state intervals under test.
            rows.append((round(float(stamp)*1e9), kind, int(tid), fields))
        path = capture(tmp_path/'wait.sys', rows,
                       names={100:'com.example.app',101:'RenderThread',200:'worker',300:'load'},
                       processes={100:100,101:100,200:100,300:100})
    return path


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('window', [None, 200])
@pytest.mark.parametrize('lock_ms', [.012, 4.9, 5, 8])
def test_lock_admission_and_unexecuted_wait_node(tmp_path, format, window, lock_ms):
    path = wait_trace(tmp_path, format, lock_ms)
    source = _source('wait',path,format=format,platform='all',sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config();config['frame_platform']='guest'
    manifest = dict(run_id='wait',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request = _request(manifest,'wait','wait',native_unit.implementation_identity(),output_profile='report')
    request.update(final_frame_results=True,frame_cards_only=True,defer_frame_explanations=True,
                   input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))])
    if window is not None:request['frame_fact_window_ms']=window
    analysis = native_unit.execute(request)['analysis']
    frame = next(f for f in analysis['findings'] if f['scope'].get('do_frame_vsync_id')==42)
    assert frame['frame_responsibility']['status']=='linked'
    assert frame['frame_analysis']['impact_threshold_ns']==5_000_000
    wait = frame['result']['sleep_investigation']['top_blocker']
    assert wait['thread_id']==200
    assert wait['states_ns']['runnable']==69_900_000
    child = wait['result']
    if lock_ms<5:
        assert child['primary_conclusion']['status']=='supported'
        assert child['primary_conclusion']['mechanism']=='cpu_scheduling_delay'
        assert frame['primary_conclusion']['mechanism']=='sleep_dependency'
    else:
        assert child['status']=='not_checked'
        assert child['reason']=='dependency_node_not_executed'
        assert child['states_ns']['runnable']==69_900_000
        assert child['primary_conclusion']['status']=='insufficient'
        assert frame['primary_conclusion']['mechanism']=='lock_contention'
