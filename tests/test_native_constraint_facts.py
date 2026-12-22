"""Raw scheduler snapshots persist independently of final report projection.

The scope-query epoch/platform checks live in native_parallel_2_investigation.cpp.
"""
import sqlite3

import pytest

from test_native_unit_sources_production import execute
from test_native_io_solution_rs2 import facts_path,read_facts
from test_native_parallel_1_sources_scopes import _execute,_make_official_export,_source
from test_sys_native_facts import capture


def affinity_metric():
    return dict(source_id='external',metric_id='snapshot',record_id='snapshot',side='target',
        metric_kind='jank',metric_definition_id='external',definition_revision='1',count=1,scope={},
        locations=[dict(trace_id='actual.ftrace',unit='ns',start=1001000000,end=1121000000,thread_id=10)])


def test_sys_switch_reuse_overwrites_each_payload_and_thread(tmp_path):
    from test_sys_native_facts import sw

    first, last = '1,100,1,0,0,0,0', 'f,500,2,0,1,3,0'
    path = capture(tmp_path / 'reuse.sys', [
        (0, 'sched_switch', 0, dict(sw(0, 1), next_info=first)),
        (1000000, 'sched_switch', 1, dict(sw(1, 2), next_info=last)),
        (2000000, 'sched_switch', 2, dict(sw(2, 1), next_info='')),
        (3000000, 'sched_switch', 1, dict(sw(1, 0), next_info='')),
    ])
    _execute(tmp_path, [_source('reuse', path, format='openharmony_sys', platform='harmony')])
    facts = read_facts(facts_path(tmp_path))
    assert facts['next_info']['1'] == [[1000000000, first, 1], [1002000000, '', 3]]
    assert facts['next_info']['2'] == [[1001000000, last, 2]]


@pytest.mark.parametrize('platform', ['aosp', 'guest', 'harmony'])
def test_switch_damage_breaks_continuity_before_next_closed_state(tmp_path, platform):
    from test_sys_native_facts import sw

    switches = [(0, 0, 10), (1, 0, 10), (1, 11, 20), (1, 20, 0)]
    if platform == 'harmony':
        path = capture(tmp_path / 'switch.sys', [
            (n * 1_000_000, 'sched_switch', prev, sw(prev, nxt))
            for n, (_, prev, nxt) in enumerate(switches, 1)
        ], cpus=[cpu for cpu, _, _ in switches], names={10: 'main', 11: 'other', 20: 'worker'},
           processes={10: 10, 11: 11, 20: 20})
        _execute(tmp_path, [_source('switch', path, format='openharmony_sys', platform='harmony')])
    else:
        text = ''.join(
            f'task-{prev} [{cpu:03d}] .... 1.{n:03d}: sched_switch: prev_pid={prev} prev_state=R ==> next_pid={nxt}\n'
            for n, (cpu, prev, nxt) in enumerate(switches, 1))
        execute(tmp_path, text=text, configure=lambda config: config.update(frame_platform=platform))
    facts = read_facts(facts_path(tmp_path))
    counts = facts['quality_reason_counts']
    assert counts['thread_running_on_multiple_CPUs'] == counts['CPU_switch_discontinuity'] == 1
    assert not facts['states'].get('10')
    [closed] = facts['states']['20']
    assert closed[2] == 'running' and closed[5] == 1


def test_same_microsecond_snapshots_clear_once_and_preserve_source_order(tmp_path):
    switch = ('sched_switch: prev_comm=app prev_pid=10 prev_prio=120 prev_state=R '
              '==> next_comm=app next_pid=10 next_prio=120')
    info = '1,100,1,0,0'
    events = [switch + ' next_info=' + info, switch, switch,
              'print: C|10|first', 'print: C|10|second',
              'sched_blocked_reason: pid=10 iowait=0 caller=unresolved',
              switch + ' next_info=' + info]
    text = ''.join(f'app-10 (10) [000] .... 1.000000{i:03d}: {event}\n'
                   for i, event in enumerate(events, 1))
    execute(tmp_path, text=text)
    facts = read_facts(facts_path(tmp_path))
    assert facts['next_info']['10'] == [[1000000000, info, 1], [1000000000, '', 2],
                                       [1000000000, info, 7]]
    assert [(m['name'], m['source_line']) for m in facts['instant_markers']] == [
        ('first', 4), ('second', 5)]
    reason, = facts['blocked_reasons']['10']
    assert reason['caller'] == 'unresolved' and reason['source_line'] == 6
    assert 'wait_start_ns' not in reason


@pytest.mark.parametrize('platform,info',[
    ('guest','1,100,1,0,0'),
    ('all','1,100,1,0,0'),
    ('aosp','1,100,1,0,0'),
    ('guest','1,100,1,0'),
])
def test_raw_snapshots_are_preserved_without_inventing_affinity_wait(tmp_path,platform,info):
    text='\n'.join([
        'com.demo.app-10 (10) [000] .... 0.990000000: sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.demo.app next_pid=10 next_prio=120 next_info='+info,
        'com.demo.app-10 (10) [000] .... 1.001000000: print: B|10|Choreographer#doFrame 42',
        'com.demo.app-10 (10) [000] .... 1.121000000: print: E',
        'com.demo.app-10 (10) [000] .... 1.130000000: sched_switch: prev_comm=com.demo.app prev_pid=10 prev_prio=120 prev_state=R ==> next_comm=com.demo.app next_pid=10 next_prio=120 next_info='+info,
        'com.demo.app-10 (10) [000] .... 1.150000000: sched_switch: prev_comm=com.demo.app prev_pid=10 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120',
    ])+'\n'
    result=execute(tmp_path,text=text,metrics=[affinity_metric()],configure=lambda config:config.update(frame_platform=platform))['analysis']
    finding=next(row for row in result['findings'] if row['metric_id']=='snapshot')
    facts=read_facts(facts_path(tmp_path))
    assert facts['next_info']['10']==[[990000000,info,1],[1130000000,info,4]]
    assert not any(row['root_cause_id']=='cpu_affinity_wait' for row in finding['native_frame_explanations'])


@pytest.mark.parametrize('platform,final_info,idle_next,expected',[
    ('all','1,166,1,0,0,0,3',0,True),
    ('guest','1,166,1,0,0,0,3',0,True),
    ('aosp','1,166,1,0,0,0,3',0,False),
    ('all','3,166,1,0,0,0,3',0,False),
    ('all','1,166,1,0,0,0,3',31,False),
    ('all','1,166,1,0,0,0,3,9',0,False),
])
def test_affinity_wait_uses_seven_fields_and_closed_scheduler_idle_interval(
        tmp_path,platform,final_info,idle_next,expected):
    def switch(time,cpu,prev,next_tid,info=None):
        suffix=f' next_info={info}' if info else ''
        return (f'thread-{prev} ({prev}) [{cpu:03}] .... {time}: sched_switch: '
                f'prev_pid={prev} prev_prio=120 prev_state=R ==> next_pid={next_tid} next_prio=120{suffix}')

    text='\n'.join([
        switch('0.990000000',0,0,10,'1,100,1,0,0,0,0'),
        switch('0.995000000',1,0,30),
        'com.demo.app-10 (10) [000] .... 0.999000000: print: B|10|Choreographer#doFrame 41',
        'com.demo.app-10 (10) [000] .... 1.001000000: print: E',
        'com.demo.app-10 (10) [000] .... 1.001000000: print: B|10|Choreographer#doFrame 42',
        switch('1.012000000',1,30,idle_next),
        switch('1.021000000',0,10,20),
        switch('1.071000000',1,idle_next,30),
        switch('1.081000000',0,20,10,final_info),
        'com.demo.app-10 (10) [000] .... 1.121000000: print: E',
        switch('1.130000000',0,10,0),
        switch('1.150000000',1,30,0),
    ])+'\n'
    analysis=execute(tmp_path,text=text,metrics=[affinity_metric()],
        configure=lambda config:config.update(frame_platform=platform))['analysis']
    finding=next(row for row in analysis['findings'] if row['metric_id']=='snapshot')
    causes=[row for row in finding['native_frame_explanations'] if row['root_cause_id']=='cpu_affinity_wait']
    if not expected:
        assert causes==[]
        return
    cause,=causes
    assert cause['impact_duration_ms']==50
    epoch,=cause['investigation_detail']['epochs']
    assert epoch['format']=='harmony_next_info_7'
    assert epoch['allowed_cpus']==[0]
    assert epoch['excluded_idle_cpus']==[1]
    assert epoch['end_snapshot']['raw']==final_info
    idle,=epoch['excluded_idle_evidence']
    assert (idle['cpu'],idle['relation_kind'])==(1,'sched_switch_idle_task')
    cards=execute(tmp_path,text=text,metrics=[affinity_metric()],
        configure=lambda config:config.update(frame_platform=platform),
        output_profile='report',final_frame_results=True,frame_cards_only=True)['analysis']
    card=next(row for row in cards['findings'] if row['metric_id']=='snapshot')
    assert [row for row in card['native_frame_explanations'] if row['root_cause_id']=='cpu_affinity_wait']==causes


@pytest.mark.parametrize('mask',['1','3'])
def test_frame_cards_only_extract_occupancy_needed_during_runnable(tmp_path,mask):
    def switch(ms,cpu,prev,next_tid):
        return (f'thread-{prev} ({prev}) [{cpu:03}] .... 1.{ms:03}000000: sched_switch: '
                f'prev_pid={prev} prev_prio=120 prev_state=R ==> next_pid={next_tid} next_prio=120 '
                f'next_info={mask},100,1,0,0,0,0')
    text='\n'.join([
        switch(0,0,0,10), switch(1,1,0,30),
        'com.demo.app-10 (10) [000] .... 1.001000000: print: B|10|Choreographer#doFrame 42',
        switch(10,1,30,0), switch(20,1,0,30), switch(20,0,10,20),
        switch(30,1,30,0), switch(40,0,20,10), switch(50,0,10,21),
        switch(60,0,21,10), switch(70,1,0,30), switch(80,1,30,0),
        switch(90,1,0,30),'com.demo.app-10 (10) [000] .... 1.121000000: print: E',
        switch(130,0,10,0),switch(140,1,30,0)])+'\n'
    analysis=execute(tmp_path,text=text,metrics=[affinity_metric()],output_profile='report',
        configure=lambda config:config.update(frame_platform='harmony'),
        final_frame_results=True,frame_cards_only=True,defer_frame_explanations=True)['analysis']
    finding=next(row for row in analysis['findings'] if row['metric_id']=='snapshot')
    context=finding['native_frame_work_facts']['resource_context']
    if mask=='3':
        assert 'constraint_cpu_running' not in context and 'constraint_cpu_idle' not in context
        return
    assert {row['thread_id'] for row in context['constraint_cpu_running']}=={20,21,30}
    # Only one idle witness overlaps the two waits. Keep its original extent.
    assert [(row['start_ns'],row['end_ns']) for row in context['constraint_cpu_idle']]==[(1030000000,1070000000)]


@pytest.mark.parametrize('platform,mask,expected',[
    ('harmony','7ff',True),('guest','7ff',True),('harmony','fff',False),('aosp','7ff',False),
])
def test_affinity_wait_uses_observed_cpu_ids_above_seven(tmp_path,platform,mask,expected):
    def switch(time,cpu,previous,following,state='R',info=''):
        return (f'thread-{previous} ({previous}) [{cpu:03}] .... {time}: sched_switch: '
                f'prev_pid={previous} prev_state={state} ==> next_pid={following}{info}')

    info=f' next_info={mask},100,1,0,0,0,0'
    lines=[switch('0.990000000',0,0,10,info=info)]
    lines.extend(switch('0.995000000',cpu,0,20+cpu) for cpu in range(1,12))
    lines.extend([switch('1.010000000',11,31,0),switch('1.020000000',0,10,20),
                  switch('1.075000000',11,0,31),switch('1.080000000',0,20,10,info=info)])
    lines.extend(switch('1.130000000',cpu,20+cpu,0) for cpu in range(1,12))
    lines.append(switch('1.135000000',0,10,0,'S'))
    analysis=execute(tmp_path,text='\n'.join(lines)+'\n',metrics=[affinity_metric()],
        configure=lambda config:config.update(frame_platform=platform))['analysis']
    finding=next(row for row in analysis['findings'] if row['metric_id']=='snapshot')
    causes=[row for row in finding['native_frame_explanations'] if row['root_cause_id']=='cpu_affinity_wait']
    if not expected:
        assert not causes
        return
    cause,=causes
    assert cause['impact_duration_ms']==55
    detail=cause['investigation_detail']
    assert detail['observed_cpus']==list(range(12))
    assert detail['epochs'][0]['excluded_idle_cpus']==[11]


def test_export_blocked_caller_keeps_exact_state_row_in_compact_store(tmp_path):
    database = tmp_path / 'export.db'
    _make_official_export(database)
    with sqlite3.connect(database) as db:
        db.executescript("""
            CREATE TABLE args(argset,key,datatype,value);
            CREATE TABLE data_dict(id,data);
            INSERT INTO data_dict VALUES(1,'caller'),(2,'lock_wait+0x1');
            INSERT INTO args VALUES(71,1,1,2);
            UPDATE thread_state SET state='D-IO',arg_setid=71 WHERE id=2;
        """)
    source = _source('export', database, format='trace_streamer_db', platform='harmony')
    result = _execute(tmp_path, [source], input_assets=[
        dict(source, cache_directory=str(tmp_path / 'facts'))])
    assert result['analysis']['sources'][0]['status'] == 'observed'
    reason, = read_facts(facts_path(tmp_path))['blocked_reasons']['1000']
    assert reason['caller'] == 'lock_wait+0x1' and reason['source_line'] == 2
    assert reason['relation_kind'] == 'same_thread_state_row_identity'
    assert reason['resolved_wait_state'] == 'io' and reason['wait_owner_claim'] is False
    assert (reason['wait_start_ns'], reason['wait_end_ns']) == (1050000000, 1060000000)


def test_export_native_sys_supplement_preserves_scheduler_constraints(tmp_path):
    database,raw=tmp_path/'export.db',tmp_path/'original.sys'
    _make_official_export(database)
    info='1,100,1,0,0,0,0'
    capture(raw,[
        (1,'sched_switch',1000,dict(prev_pid=1000,next_pid=0,prev_state='S',next_info='')),
        (100001,'sched_switch',0,dict(prev_pid=0,next_pid=1000,prev_state='R',next_info=info)),
    ],names={1000:'com.example.app'},processes={1000:1000})
    raw.write_bytes(b'# /sys/devices/system/cpu/cpu0/cpu_capacity: 384\n'+raw.read_bytes())
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE metadata(name, str_value)")
        conn.execute("INSERT INTO metadata VALUES (?, ?)",
                     ('/sys/devices/system/cpu/cpu1/cpu_capacity','1024'))
    source=_source('export',database,format='trace_streamer_db',platform='harmony')
    asset=dict(source,cache_directory=str(tmp_path/'facts'),source_supplement=dict(
        source_id=source['source_id'],sha256=source['sha256'],path=str(raw),format='openharmony_sys'))
    result=_execute(tmp_path,[source],input_assets=[asset])
    assert result['analysis']['sources'][0]['status']=='observed'
    facts=read_facts(facts_path(tmp_path))
    snapshot,=facts['next_info']['1000']
    assert snapshot[:2]==[1000100000,info]
    idle,=facts['scheduler_idle_intervals']
    assert (idle['cpu'],idle['start_ns'],idle['end_ns'])==(0,1000000000,1000100000)
    assert {row['cpu']:row['capacity'] for row in facts['cpu_capacity_topology'].values()}=={0:384,1:1024}


def capacity_switch(time,cpu,prev,next_tid,info=None):
    suffix=f' next_info={info}' if info else ''
    return (f'thread-{prev} ({prev}) [{cpu:03}] .... {time}: sched_switch: '
            f'prev_pid={prev} prev_prio=120 prev_state=R ==> next_comm=thread-{next_tid} '
            f'next_pid={next_tid} next_prio=120{suffix}')


def running_capacity_trace(raw):
    switch=capacity_switch
    return [
        switch('0.990000000',0,0,10,raw),
        switch('0.995000000',1,0,30),
        'com.demo.app-10 (10) [000] .... 0.999000000: print: B|10|Choreographer#doFrame 41',
        'com.demo.app-10 (10) [000] .... 1.001000000: print: E',
        'com.demo.app-10 (10) [000] .... 1.001000000: print: B|10|Choreographer#doFrame 42',
        switch('1.012000000',1,30,0),
        switch('1.021000000',0,10,20),
        switch('1.081000000',0,20,10,raw),
        switch('1.105000000',1,0,30),
        'com.demo.app-10 (10) [000] .... 1.121000000: print: E',
        switch('1.130000000',0,10,0),
        switch('1.150000000',1,30,0),
    ]


@pytest.mark.parametrize('platform,mask,capacities,expected',[
    ('all','1',[(0,384),(1,1024)],True),
    ('guest','1',[(0,384),(1,1024)],True),
    ('aosp','1',[(0,384),(1,1024)],False),
    ('all','3',[(0,384),(1,1024)],False),
    ('all','5',[(0,384),(1,1024)],False),
    ('all','2',[(0,384),(1,1024)],False),
    ('all','1',[(0,384),(1,384)],False),
    ('all','1',[(0,384),(1,1024),(1,512)],False),
    ('all','1',[],False),
])
def test_running_capacity_requires_exact_switch_in_mask_and_captured_topology(
        tmp_path,platform,mask,capacities,expected):
    topology=[f'# /sys/devices/system/cpu/cpu{cpu}/cpu_capacity: {capacity}'
              for cpu,capacity in capacities]
    raw=f'{mask},100,1,0,0,0,0'
    text='\n'.join(topology+running_capacity_trace(raw))+'\n'
    analysis=execute(tmp_path,text=text,metrics=[affinity_metric()],
        configure=lambda config:config.update(frame_platform=platform))['analysis']
    finding=next(row for row in analysis['findings'] if row['metric_id']=='snapshot')
    causes=[row for row in finding['native_frame_explanations']
            if row['root_cause_id']=='cpu_affinity_capacity_limit']
    if not expected:
        assert causes==[]
        return
    cause,=causes
    assert cause['impact_duration_ms']==60
    assert cause['scheduler_state']=='running'
    assert not cause['impact_is_additive']
    placement,second=cause['investigation_detail']['placements']
    assert second['switch_in_ns']==1081000000
    assert placement['cpu']==0
    assert placement['switch_in_ns']==990000000
    assert placement['next_info']['raw']==raw
    assert placement['actual_cpu_capacity']==384
    assert placement['allowed_max_capacity']==384
    higher,=placement['excluded_higher_capacity_cpus']
    assert higher['cpu']==1 and higher['capacity']==1024


@pytest.mark.parametrize('platform,info,expected',[
    ('all','3,100,1,0,0',{'未迁大核':12,'高算力核被占用':13.5}),
    ('guest','3,100,1,0,0,0',{'未迁大核':12,'高算力核被占用':13.5}),
    ('all','3,100,1,0,0,0,0',{'未迁大核':12,'高算力核被占用':13.5}),
    ('all','7,100,1,0,0,0,0',{'未迁大核':12}),
    ('all','1,100,1,0,0,0,0',{}),
    ('aosp','3,100,1,0,0,0,0',{}),
])
def test_higher_capacity_running_explanations_require_observed_occupancy(tmp_path,platform,info,expected):
    topology=[f'# /sys/devices/system/cpu/cpu{cpu}/cpu_capacity: {capacity}'
              for cpu,capacity in enumerate([384,768,1024])]
    text='\n'.join(topology+running_capacity_trace(info))+'\n'
    analysis=execute(tmp_path,text=text,metrics=[affinity_metric()],
        configure=lambda config:config.update(frame_platform=platform))['analysis']
    finding=next(row for row in analysis['findings'] if row['metric_id']=='snapshot')
    ids={'cpu_not_migrated_to_higher_capacity','cpu_higher_capacity_occupied'}
    causes={row['root_cause']:row for row in finding['native_frame_explanations']
            if row['root_cause_id'] in ids}
    assert {name:row['impact_duration_ms'] for name,row in causes.items()}==expected
    assert (finding.get('primary_conclusion') or {}).get('root_cause_id') not in ids
    for cause in causes.values():
        assert cause['scheduler_state']=='running'
        assert not cause['impact_is_additive'] and not cause['causal_claim']
        witness=cause['investigation_detail']['placements'][0]
        assert witness['cpu']==0
        assert witness['next_info']['raw']==info
        allowed='CPU 0、1、2' if info.startswith('7,') else 'CPU 0、1'
        assert f'next_info 允许 {allowed}，实际运行在 CPU 0' in cause['evidence_details']
        if cause['root_cause']=='未迁大核':
            assert cause['impact_kind']=='estimated'
            assert cause['investigation_detail']['observed_running_ns']==24_000_000
            assert witness['start_ns']==1_081_000_000
            assert witness['relative_compute']==0.5
            assert witness['idle_cpu']['cpu']==1
            assert witness['idle_cpu']['relation_kind']=='sched_switch_idle_task'
            assert 'CPU 1 处于 idle' in cause['evidence_details']
        else:
            assert cause['impact_kind']=='estimated'
            assert cause['investigation_detail']['observed_running_ns']==27_000_000
            assert witness['relative_compute']==0.5
            occupied,=witness['occupied_cpus']
            assert (occupied['cpu'],occupied['thread_id'])==(1,30)
            assert occupied['thread_name']=='thread-30'
            assert cause['investigation_detail']['top_occupants_by_cpu']==[
                dict(cpu=1,threads=[dict(thread_id=30,thread_name='thread-30',occupied_ns=27_000_000)])]


@pytest.mark.parametrize('platform',['guest','harmony','aosp'])
@pytest.mark.parametrize('mask',['f','1f'])
def test_busy_only_counts_higher_clusters_in_allowed_mask(tmp_path,platform,mask):
    topology=['# /sys/devices/system/cpu/cpufreq/policy0/related_cpus: 0-3',
              '# /sys/devices/system/cpu/cpufreq/policy4/related_cpus: 4-8']
    # Even a larger per-core capacity inside the same policy cannot admit CPU 3.
    topology.extend(f'# /sys/devices/system/cpu/cpu{cpu}/cpu_capacity: {capacity}'
                    for cpu,capacity in enumerate([384,384,384,400,768]))
    rows=running_capacity_trace(mask+',100,1,0,0,0,0')
    for cpu in (3,4):
        rows.insert(2,capacity_switch('0.996000000',cpu,0,30+cpu))
        rows.append(capacity_switch('1.151000000',cpu,30+cpu,0))
    analysis=execute(tmp_path,text='\n'.join(topology+rows)+'\n',metrics=[affinity_metric()],
                     configure=lambda c:c.update(frame_platform=platform))['analysis']
    frame=next(row for row in analysis['findings'] if row['metric_id']=='snapshot')
    busy=[c for c in frame['native_frame_explanations'] if c['root_cause_id']=='cpu_higher_capacity_occupied']
    if mask=='f' or platform=='aosp':
        assert busy==[]
    else:
        cause,=busy
        assert cause['impact_duration_ns']==30_000_000
        assert cause['investigation_detail']['observed_running_ns']==60_000_000
        assert all(p['allowed_higher_capacity_cpus']==[4] for p in cause['investigation_detail']['placements'])


def test_occupants_rank_all_switches_before_witness_limit(tmp_path):
    rows=running_capacity_trace('3,100,1,0,0,0')
    # Twenty 0.5 ms slices on CPU 1, then TID 50 dominates after the 16-sample limit.
    switches=[capacity_switch(f'1.{1_000_000+i*500_000:09d}',1,29+i,30+i) for i in range(1,21)]
    pos=next(i for i,r in enumerate(rows) if '1.012000000' in r)
    rows[pos:pos+1]=switches+[capacity_switch('1.012000000',1,50,0)]
    rows[-4]=capacity_switch('1.105000000',1,0,50)
    rows[-1]=capacity_switch('1.150000000',1,50,0)
    text='\n'.join(['# /sys/devices/system/cpu/cpu0/cpu_capacity: 384',
        '# /sys/devices/system/cpu/cpu1/cpu_capacity: 768',*rows])+'\n'
    result=execute(tmp_path,text=text,metrics=[affinity_metric()],configure=lambda c:c.update(frame_platform='guest'))
    frame=next(r for r in result['analysis']['findings'] if r['metric_id']=='snapshot')
    cause=next(c for c in frame['native_frame_explanations'] if c['root_cause_id']=='cpu_higher_capacity_occupied')
    detail=cause['investigation_detail']
    assert cause['impact_duration_ns']==13_500_000
    assert detail['placements_truncated'] and len(detail['placements'])==16
    core,=detail['top_occupants_by_cpu']
    assert [(t['thread_id'],t['occupied_ns']) for t in core['threads']]==[(50,17_000_000),(30,500_000),(31,500_000)]


def test_busy_saving_uses_best_allowed_cluster_once(tmp_path):
    topology=[f'# /sys/devices/system/cpu/cpu{cpu}/cpu_capacity: {cap}'
              for cpu,cap in enumerate((384,768,1024,1280))]
    rows=running_capacity_trace('7,100,1,0,0,0,0')
    rows.insert(2,capacity_switch('0.996000000',2,0,40))
    rows.append(capacity_switch('1.151000000',2,40,0))
    analysis=execute(tmp_path,text='\n'.join(topology+rows)+'\n',metrics=[affinity_metric()],
                     configure=lambda c:c.update(frame_platform='guest'))['analysis']
    frame=next(r for r in analysis['findings'] if r['metric_id']=='snapshot')
    cause,=[c for c in frame['native_frame_explanations'] if c['root_cause_id']=='cpu_higher_capacity_occupied']
    assert cause['investigation_detail']['observed_running_ns']==27_000_000
    assert cause['impact_duration_ns']==16_875_000
    assert all(row['relative_compute']==384/1024 for row in cause['investigation_detail']['placements'])


@pytest.mark.parametrize('platform,low_ms,expected_ns',[
    ('harmony',20,None),('harmony',29,None),('harmony',30,6_250_000),
    ('guest',36,10_000_000),('aosp',36,None),
])
def test_migration_skips_frame_warmup_and_thresholds_only_saved_work(tmp_path,platform,low_ms,expected_ns):
    # At 30 ms, the thread already spends 75% on the big CPU. Only 10 ms are eligible.
    switch=capacity_switch
    topology=[f'# /sys/devices/system/cpu/cpu{cpu}/cpu_capacity: {capacity}'
              for cpu,capacity in enumerate((384,1024))]
    text='\n'.join(topology+[
        switch('0.990000000',0,0,10,'3,100,1,0,0,0,0'),
        switch('0.995000000',1,0,30),
        'com.demo.app-10 (10) [000] .... 0.999000000: print: B|10|Choreographer#doFrame 41',
        'com.demo.app-10 (10) [000] .... 1.001000000: print: E',
        'com.demo.app-10 (10) [000] .... 1.001000000: print: B|10|Choreographer#doFrame 42',
        switch('1.007000000',1,30,0),
        switch(f'1.{1+low_ms:03}000000',0,10,20),
        switch(f'1.{1+low_ms:03}000000',1,0,10),
        'com.demo.app-10 (10) [001] .... 1.121000000: print: E',
        switch('1.130000000',1,10,0),
        switch('1.150000000',0,20,0),
    ])+'\n'
    analysis=execute(tmp_path,text=text,metrics=[affinity_metric()],
        configure=lambda config:config.update(frame_platform=platform))['analysis']
    finding=next(row for row in analysis['findings'] if row['metric_id']=='snapshot')
    assert finding['states_ns']['running']==120_000_000
    causes={row['root_cause_id']:row for row in finding['native_frame_explanations']}
    migration=causes.get('cpu_not_migrated_to_higher_capacity')
    # The 6 ms overlap meets the old gate, the 3.75 ms estimated saving does not.
    assert 'cpu_higher_capacity_occupied' not in causes
    if expected_ns is None:
        assert migration is None
        return
    assert migration['impact_duration_ns']==expected_ns
    assert migration['impact_duration_ms']==expected_ns/1e6
    assert '预计可节省' in migration['evidence']
    assert migration['trace_markers'][0]['start_ns']==1_021_000_000
    detail=migration['investigation_detail']
    assert detail['observed_running_ns']==(low_ms-20)*1_000_000
    assert detail['intervals']==[dict(start_ns=1_021_000_000,end_ns=1_001_000_000+low_ms*1_000_000)]
    assert detail['placements'][0]['start_ns']==detail['migration_start_ns']==1_021_000_000


def test_migration_render_component_shares_main_frame_warmup(tmp_path):
    from test_native_frame_report_parity import joint_trace
    from test_native_frame_render_scope import execute as execute_joint
    path=joint_trace(tmp_path/'joint.ftrace',previous_frame=True)
    text=path.read_text(encoding='utf8')
    text=text.replace('next_pid=101 next_prio=120','next_pid=101 next_prio=120 next_info=3,100,1,0,0')
    text='\n'.join([
        '# /sys/devices/system/cpu/cpu0/cpu_capacity: 512',
        '# /sys/devices/system/cpu/cpu1/cpu_capacity: 1024',
        capacity_switch('0.980000000',1,0,30),
        capacity_switch('0.985000000',1,30,0),
        text.rstrip(),
        capacity_switch('1.120000000',1,0,30),
    ])+'\n'
    path.write_text(text,encoding='utf8')
    analysis=execute_joint(tmp_path,[_source('joint',path,platform='all')],'guest')
    part=next(p['finding'] for f in analysis['findings'] if f['start_ns']==1_000_000_000
              for p in f.get('frame_components',[]) if p['finding']['thread_id']==101)
    idle=part['native_frame_work_facts']['resource_context']['constraint_higher_capacity']['idle']
    assert idle['migration_start_ns']==1_020_000_000
    assert idle['intervals'][0]['start_ns']==1_020_000_000
    assert idle['estimated_saved_ns']==(idle['intervals'][0]['end_ns']-1_020_000_000)//2


def test_migration_counts_best_idle_cpu_once_including_unsampled_segments(tmp_path):
    switch=capacity_switch
    lines=[f'# /sys/devices/system/cpu/cpu{cpu}/cpu_capacity: {capacity}'
           for cpu,capacity in enumerate((384,768,1024))]
    lines.extend([
        switch('0.990000000',0,0,10,'7,100,1,0,0,0,0'),
        switch('0.995000000',1,0,30),
        switch('0.996000000',2,0,40),
        'com.demo.app-10 (10) [000] .... 0.999000000: print: B|10|Choreographer#doFrame 41',
        'com.demo.app-10 (10) [000] .... 1.001000000: print: E',
        'com.demo.app-10 (10) [000] .... 1.001000000: print: B|10|Choreographer#doFrame 42',
        switch('1.010000000',1,30,0),
    ])
    for ms in range(21,121,5):
        lines.extend([switch(f'1.{ms:03}000000',2,40,0),switch(f'1.{ms+2:03}000000',2,0,40)])
    lines.extend([
        'com.demo.app-10 (10) [000] .... 1.121000000: print: E',
        switch('1.125000000',1,0,30),
        switch('1.130000000',0,10,0),
        switch('1.140000000',2,40,0),
    ])
    analysis=execute(tmp_path,text='\n'.join(lines)+'\n',metrics=[affinity_metric()])['analysis']
    finding=next(row for row in analysis['findings'] if row['metric_id']=='snapshot')
    cause,=[row for row in finding['native_frame_explanations']
            if row['root_cause_id']=='cpu_not_migrated_to_higher_capacity']
    detail=cause['investigation_detail']
    assert detail['placements_truncated'] and len(detail['placements'])==16
    assert [row['idle_cpu']['cpu'] for row in detail['placements'][:2]]==[2,1]
    assert detail['observed_running_ns']==100_000_000
    assert cause['impact_duration_ms']==40*(1-384/1024)+60*(1-384/768)


@pytest.mark.parametrize('cluster_count,approved',[(1,True),(4,True),(5,True),(4,False)])
def test_running_capacity_orders_observed_clusters_without_fixed_count(tmp_path,cluster_count,approved):
    rows=[]
    for group in range(cluster_count):
        for cpu in (2*group,2*group+1):
            for timestamp,step in [('0.965000000',0),('0.970000000',1),('0.975000000',0)]:
                freq=600000+group*100000+step*50000
                rows.append(f'idle-0 (0) [{cpu:03}] .... {timestamp}: cpu_frequency: state={freq} cpu_id={cpu}')
            rows.append(f'idle-0 (0) [{cpu:03}] .... 0.980000000: cpu_frequency_limits: min=600000 max=1200000 cpu_id={cpu}')
    text=('# codrax_cpu_cluster_order: ascending_cpu_id\n' if approved else '')+'\n'.join(
        sorted(rows,key=lambda line:line.split('.... ',1)[1])+running_capacity_trace('3,100,1,0,0,0,0'))+'\n'
    analysis=execute(tmp_path,text=text,metrics=[affinity_metric()],
        configure=lambda config:config.update(frame_platform='all'))['analysis']
    finding=next(row for row in analysis['findings'] if row['metric_id']=='snapshot')
    causes=[row for row in finding['native_frame_explanations']
            if row['root_cause_id']=='cpu_affinity_capacity_limit']
    if not approved or cluster_count==1:
        assert causes==[]
        assert finding['states_ns']['running']==60000000
        return
    cause,=causes
    detail=cause['investigation_detail']
    assert detail['topology_basis']=='source_approved_cpu_index_order'
    assert cause['impact_duration_ns']==60000000
    for group in range(cluster_count):
        cluster=[2*group,2*group+1]
        for cpu in cluster:
            row=detail['cpu_capacity_topology'][str(cpu)]
            assert row['cluster_cpus']==cluster and row['capacity_rank']==group+1


@pytest.mark.parametrize('samples',[
    [(600000,1200000)],  # Different instantaneous frequencies do not prove different tiers.
    [(400000,500000),(1200000,1200000)],
])
def test_frequency_points_do_not_split_one_cluster(tmp_path,samples):
    frequencies=[f'idle-0 (0) [{cpu:03}] .... 0.95{step}000000: cpu_frequency: state={freq} cpu_id={cpu}'
                 for step,pair in enumerate(samples) for cpu,freq in enumerate(pair)]
    text='\n'.join(frequencies+running_capacity_trace('3,100,1,0,0,0,0'))+'\n'
    analysis=execute(tmp_path,text=text,metrics=[affinity_metric()],
                     configure=lambda config:config.update(frame_platform='guest'))['analysis']
    finding=next(row for row in analysis['findings'] if row['metric_id']=='snapshot')
    assert not any(c['root_cause_id']=='cpu_higher_capacity_occupied' for c in finding['native_frame_explanations'])


@pytest.mark.parametrize('platform,expected',[
    ('harmony',{'未迁大核':7.999,'高算力核被占用':8.999}),
    ('guest',{'未迁大核':7.999,'高算力核被占用':8.999}),('aosp',{}),
])
def test_higher_capacity_reuses_observed_frequency_order(tmp_path,platform,expected):
    frequencies=[f'idle-0 (0) [{cpu:03}] .... 0.95{step}000000: cpu_frequency: state={freq} cpu_id={cpu}'
                 for step,pair in enumerate(((400000,800000),(600000,1200000))) for cpu,freq in enumerate(pair)]
    text='\n'.join(frequencies+running_capacity_trace('3,100,1,0,0,0,0'))+'\n'
    analysis=execute(tmp_path,text=text,metrics=[affinity_metric()],
        configure=lambda config:config.update(frame_platform=platform))['analysis']
    finding=next(row for row in analysis['findings'] if row['metric_id']=='snapshot')
    ids={'cpu_not_migrated_to_higher_capacity','cpu_higher_capacity_occupied'}
    causes=[row for row in finding['native_frame_explanations'] if row['root_cause_id'] in ids]
    assert {row['root_cause']:row['impact_duration_ms'] for row in causes}==expected
    for cause in causes:
        detail=cause['investigation_detail']
        assert detail['topology_basis']=='trace_observed_frequency_estimate'
        assert detail['cpu_capacity_topology']['1']['observed_max_frequency']==1200000
        assert '按本 Trace 观测频率估算' in cause['evidence_details']
