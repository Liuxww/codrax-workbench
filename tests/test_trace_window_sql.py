"""Trace queries bind a report source, not a fixed worker or a list of questions."""
import asyncio
import sqlite3

import pytest

from perfsage import native_unit
from perfsage.workbench import frame_trace_queries as ft
from perfsage.workbench.trace_window_sql import project_query, select_rows


def test_verify_trace_sources_compares_authorized_bytes_and_excludes_reference_frames(tmp_path,monkeypatch):
    import time
    from types import SimpleNamespace
    async def prepare(fn,*args):return fn()
    selections=[]
    paths={}
    checked=[]
    for i,(side,data) in enumerate([('target',b'abc'),('baseline',b'abc'),('target',b'xyz')]):
        sid=str(i)
        path=tmp_path/(sid+'.sys')
        path.write_bytes(data)
        paths[sid]=str(path)
        selections.append(dict(observation_id=sid,frame=dict(source_id=sid,application='app',side=side,
            test_case='case',operation='op',vsync_id=4,start_ns=1,end_ns=7,metric_kind='jank_reference' if i==2 else 'jank')))
    def authorize(store,auth,job,frame,*args,**kw):
        return dict(frame=frame,source=dict(path=paths[frame['source_id']]),frame_platform='guest')
    monkeypatch.setattr(ft,'authorize_frame',authorize)
    monkeypatch.setattr(ft,'check_replay_access',lambda store,auth,job,src,check:checked.append(src['path']))
    result=asyncio.run(ft.query_windows(None,None,None,SimpleNamespace(prepare=prepare),'job',selections,
        'verify_trace_sources',{}, {},time.monotonic()+30))
    captures={row['source_id']:row for row in result['captures']}
    assert captures['0']['content_group']==captures['1']['content_group']!=captures['2']['content_group']
    assert captures['0']['jank_by_application']=={'app':[4]} and not captures['2']['jank_by_application']
    assert captures['0']['longest_by_application']['app']==dict(observation_id='0',vsync_id=4,window_ns=6)
    assert all(checked.count(path)==2 and path not in str(result) for path in paths.values())
    # Pinned reports resolve independently, even when both cards have the same frame ID.
    turn={}
    groups=[]
    for selection in selections:
        card=asyncio.run(ft.query_windows(None,None,None,SimpleNamespace(prepare=prepare),'other',[selection],
            'verify_trace_sources',dict(card_contents=turn),{},time.monotonic()+30))
        groups.append(card['captures'][0]['content_group'])
        assert not any(str(key) in str(card) for key in turn)
    assert groups==[1,1,2]
    assert all(checked.count(path)==4 for path in paths.values())


def test_capture_labels_rank_distinct_contents_across_sides(monkeypatch):
    import time
    scope=ft.TraceScope()
    frames={}
    captures=[]
    for oid,side,group,ns in [('a','target',1,30),('b','baseline',1,30),('c','target',2,10),
                              ('d','target',3,20),('e','target',4,15)]:
        frames[oid]=dict(platform='aosp',test_case='case',operation='op')
        scope.capture_labels[oid]='105版本' if oid=='e' else '100版本'
        captures.append(dict(observation_id=oid,content_group=group,side=side,jank_by_application={'app':[1]},
            longest_by_application={'app':dict(observation_id=oid,window_ns=ns)}))
    monkeypatch.setattr(scope,'select',lambda *args:dict(status='ready',frames=frames,roots={i:i for i in frames}))
    async def measure(*args):return dict(captures=captures)
    monkeypatch.setattr(ft,'query_windows',measure)
    result=asyncio.run(scope.query(None,None,None,None,dict(id='job'),None,'对照',48,time.monotonic()+30,
        'verify_trace_sources',list(frames),'检查内容',allow_intervals=True))
    group,new=result['by_capture_label']
    assert len(result['captures'])==5
    assert group['sides']==['baseline','target'] and new['sides']==['target']
    assert [p['observation_id'] for p in group['by_longest_window']]==['c','d','a']


def test_frame_set_runs_one_sql_per_admitted_window_and_keeps_missing_values(monkeypatch):
    import time
    scope=ft.TraceScope()
    candidates=[dict(observation_id=oid,excerpt_id=f'sha:{i}') for i,oid in enumerate(('short','first','second'),1)]
    report=dict(sha256='sha',frame_candidates=candidates,excerpts=candidates)
    scope.admit(report)
    page=report['scope_id']
    class Session:
        def read(self,job_id,question,trace_frames):
            return dict(status='ready',frames={k:dict(thread_id=i,vsync_id=i,start_ns=0,end_ns=i*20_000_000)
                                              for k,i in trace_frames.items()})
    windows=[]
    async def measure(*args,**kwargs):
        w=kwargs['window']
        windows.append(w)
        states=[] if w['thread_id']==3 else [(w['start_ns'],w['end_ns'],1,4)]
        return dict(query_states=states,query_threads=[],query_slices=[],operation_state_slices=[],wakeup_observations=[]),w,{}
    monkeypatch.setattr(ft,'query_frame',measure)
    def run(sql):
        return asyncio.run(scope.query(None,None,lambda:None,None,dict(id='job'),Session(),'q',3,time.monotonic()+30,
            'query_frame_set',[],'按窗查询',allow_intervals=True,scope_ids=[page],skip_ms=20,sql=sql))
    result=run('SELECT sum(end_ns-start_ns) AS run_ns FROM states')
    assert [s.get('values',s.get('gap')) for s in result['samples']]==['无剩余窗口',[20_000_000],'未命中或缺值']
    assert windows==[dict(thread_id=i,start_ns=20_000_000,end_ns=i*20_000_000) for i in (2,3)]
    counts=run('SELECT count(*) AS segment_count FROM states')
    assert [s.get('values') for s in counts['samples']]==[None,[1],[0]]
    assert run('SELECT start_ns FROM states')['status']=='invalid_query'
    assert run('DELETE FROM states')['status']=='invalid_query'


def test_selection_chooses_thread_and_bounds_without_changing_authorized_frame(monkeypatch):
    scope=ft.TraceScope()
    scope.anchors['a']=1
    scope.report_sha256='sha'
    frame=dict(thread_id=7,start_ns=100,end_ns=300,source_id='s',side='baseline')
    class Session:
        def read(self,job_id,question,trace_frames):
            return dict(status='ready',frames={'a':frame})
    async def measure(*args,**kw):
        assert args[5]['frame']==frame and args[5]['report_sha256']=='sha'
        return kw['window']
    monkeypatch.setattr(ft,'query_frame',measure)
    def query(tid=None,start=None,end=None,identity='a',**relative):
        return asyncio.run(scope.query(None,None,None,None,dict(id='job'),Session(),'q',1,None,
            'query_trace',[identity],'核对时间',allow_intervals=False,thread_id=tid,start_ns=start,end_ns=end,sql='',**relative))
    assert query(9)==dict(thread_id=9,start_ns=100,end_ns=300,anchor='a')
    assert query(8,120,160)==dict(thread_id=8,start_ns=120,end_ns=160,anchor='a')
    assert query(None,90,104)['thread_id']==7
    assert query(identity='b')['status']=='not_admitted'
    assert query(start_ms=0,end_ms=20)==dict(thread_id=7,start_ns=100,end_ns=20_000_100,anchor='a')
    assert query(start_ms=.5,end_ms=2.5)['start_ns']==500_100
    assert query(start_ms=0)['status']=='invalid_window'
    assert query(start=100,end=200,start_ms=0,end_ms=1)['status']=='invalid_window'
    for invalid in [(8,100,None),(8,120,110),(8,-1,1),(0,None,None),(8,0,1_000_000_001)]:
        assert query(*invalid)['status']=='invalid_window'


def test_shared_file_lookup_without_sqlite_json_keeps_project_role_and_identity():
    import json
    from contextlib import closing
    from types import SimpleNamespace
    from perfsage.source_identity import KIND
    from perfsage.workbench.report_index import query_published

    identity=dict(kind=KIND,key='a'*64,path='/fixture')
    entry=dict(kind='trace',side='target',path='/fixture',sha256=identity['key'],file_identity=identity)
    manifest=json.dumps(dict(entries=[entry,dict(entry,path='/changed'),dict(entry,sha256='b'*64),
                                      dict(entry,file_identity=dict(identity,kind='other'))]))
    job=dict(id='test',project_id='p',request=json.dumps(dict(dataset_ids=['d','other'],
                                                             dataset_roles={'d':'baseline'})))
    with closing(sqlite3.connect(':memory:')) as db:
        db.executescript('CREATE TABLE artifacts(job_id,name); CREATE TABLE datasets(id,project_id,manifest);')
        db.executemany('INSERT INTO datasets VALUES(?,?,?)',
                       [('d','p',manifest),('other','p2',manifest),('unselected','p',manifest)])
        def no_json(op,table,column,*args):
            if table=='json_each' or op==sqlite3.SQLITE_FUNCTION and column in ('json_extract','->>'):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        db.set_authorizer(no_json)
        cache={}
        # No report index is needed to check the catalogue step preceding the index lookup.
        assert query_published(SimpleNamespace(db=lambda:db),job,{},'query',frame_cache=cache) is None
        assert cache['shared_files']=={('baseline',identity['key'],'/fixture'):KIND}


@pytest.mark.parametrize('legacy',[False,True])
def test_sql_is_local_read_only_and_limited(monkeypatch,legacy):
    if legacy:
        from functools import partial
        class Connection310(sqlite3.Connection):
            @property
            def setlimit(self):
                raise AttributeError('Python 3.10')
        monkeypatch.setattr(sqlite3,'connect',partial(sqlite3.connect,factory=Connection310))
    data=dict(query_threads=[[i,7,'worker'] for i in range(32)],query_states=[],query_slices=[],
              operation_state_slices=[],wakeup_observations=[],complete=True,operation_scheduler=dict(covered_ns=0))
    def run(sql):
        return project_query(data,dict(thread_id=99,start_ns=0,end_ns=2,frame_start_ns=0,frame_end_ns=3,vsync_id=4),None,sql,lambda:False)
    empty=run('')
    assert 'scheduler' not in empty and '不能按零' in empty['message']
    for sql in ['SELECT 1','SELECT * FROM sqlite_master','PRAGMA database_list','ATTACH DATABASE ":memory:" AS other',
                'DELETE FROM threads','SELECT randomblob(16) FROM threads','SELECT * FROM threads; SELECT 2']:
        assert run(sql)['status']=='invalid_query',sql
    for sql in ('SELECT running_ns AS running_ms FROM calls',
                'SELECT end_ns-start_ns AS wait_ms FROM wakes'):
        assert run(sql)['status']=='invalid_query'
        assert '_ns' in run(sql)['message']
    assert run('SELECT tid FROM threads '+' '*4100)['status']=='invalid_query'
    assert run('SELECT '+','.join(['tid']*17)+' FROM threads')['status']=='invalid_query'
    assert '仅展示前 30 行' in run('SELECT tid FROM threads ORDER BY tid')['selection']
    data['operation_scheduler'].update(covered_ns=2,running_ns=1,runnable_ns=1,sleep_ns=0,blocked_ns=0)
    selected=run('SELECT count(*) FROM threads')
    assert '32' in selected['selection'] and 'scheduler' not in selected
    assert 'scheduler' in run('')
    assert '帧开头' in run('')['running_excerpt']
    data['operation_scheduler']['covered_ns']=1
    assert 'running_excerpt' not in run('')
    with pytest.raises(sqlite3.OperationalError,match='interrupted'):
        select_rows(data,'SELECT count(*) FROM threads a,threads b,threads c',lambda:True)


def test_wake_details_bind_selected_events_not_sql_aliases():
    window=dict(thread_id=10,start_ns=1_000_000,end_ns=5_000_000,
                frame_start_ns=0,frame_end_ns=5_000_000,vsync_id=9)
    data=dict(query_threads=[],query_states=[],query_slices=[],operation_state_slices=[],
              start_ns=window['start_ns'],complete=True,operation_scheduler=dict(covered_ns=4_000_000),
              wakeup_observations=[
                  dict(start_ns=0,end_ns=3_000_000,waker_tid=20,waker_name='ipc',state=3),
                  dict(start_ns=4_950_000,end_ns=5_000_000,waker_tid=21,waker_name='other',state=3)])
    def run(sql):return project_query(data,window,None,sql,lambda:False)
    result=run("SELECT start_ns,end_ns,waker_tid,1 AS wait_ns,'wrong' AS waker_name FROM wakes")
    long,last=result['wake_details']
    assert '2 ms（起点已裁剪）' in long and 'ipc（TID 20）' in long
    assert '0.05 ms' in last and 'other（TID 21）' in last
    assert run('SELECT * FROM wakes ORDER BY end_ns DESC LIMIT 1')['wake_details']==[last]
    assert 'wake_details' not in run('SELECT start_ns,end_ns,99 AS waker_tid FROM wakes')
    aliases=run('SELECT start_ns AS call_start_ns,end_ns AS call_end_ns,end_ns-start_ns AS duration_ns FROM wakes ORDER BY end_ns LIMIT 1')
    assert 'call_start(ns) | call_end(ns)' in aliases['selection']
    assert '\n--- | --- | ---\n1000000 | 3000000 | 2 ms' in aliases['selection']
    pipes=run("""SELECT 'a|b' AS "a|b", waker_tid FROM wakes LIMIT 1""")
    assert 'a\\|b | 唤醒者 TID\n--- | ---\na\\|b | 20' in pipes['selection']
    data['wakeup_observations'].append(dict(start_ns=3_100_000,end_ns=3_500_000,waker_tid=20,waker_name='ipc',state=3))
    counts=run('SELECT waker_tid,count(*) AS wake_count,sum(count(*)) OVER() AS total_wakes,'
               'count(*) OVER() AS waker_count FROM wakes GROUP BY waker_tid,waker_name')
    assert '总唤醒次数 | 唤醒线程数' in counts['selection']
    assert '20 | 2 | 3 | 2' in counts['selection']


def test_matched_query_uses_independent_frames_and_signed_visible_time():
    current=dict(thread_id=7,start_ns=0,end_ns=2_000_000,frame_start_ns=0,frame_end_ns=2_000_000,vsync_id=4)
    other=dict(thread_id=9,start_ns=5_000_000,end_ns=7_000_000,frame_start_ns=5_000_000,frame_end_ns=7_000_000,vsync_id=6)
    data=dict(query_threads=[],query_states=[],query_slices=[('draw',0,500_000,1)],
              operation_state_slices=[],wakeup_observations=[],complete=True,operation_scheduler=dict(covered_ns=2_000_000))
    peer=dict(data,query_slices=[('draw',5_000_000,6_500_000,0)])
    sql="""SELECT t.d AS target_ns,b.d AS baseline_ns,t.d-b.d AS delta_ns,t.clipped,b.clipped
           FROM (SELECT end_ns-start_ns AS d,clipped FROM slices WHERE name='draw') t
           CROSS JOIN (SELECT end_ns-start_ns AS d,clipped FROM baseline_slices WHERE name='draw') b"""
    assert project_query(data,current,None,sql,lambda:False)['status']=='invalid_query'
    result=project_query(data,current,None,sql,lambda:False,(peer,other,None))
    assert result['baseline_window']==other
    assert '确认基线 VSync 6 · TID 9' in result['selection']
    assert '0.5 ms | 1.5 ms | -1 ms | 1 | 0' in result['selection']
    clipped=project_query(data,dict(current,frame_end_ns=3_000_000),None,
                          'SELECT name,clipped FROM slices',lambda:False)
    assert 'clipped=1' in clipped['selection'] and '省略时间参数' in clipped['scope_note']
    with pytest.raises(sqlite3.DatabaseError):
        select_rows(data,'DELETE FROM baseline_slices',lambda:False,peer)


@pytest.mark.parametrize('platform,callback',[
    ('guest','Choreographer#doFrame 42'),('aosp','Choreographer#doFrame 42'),
    ('harmony','H:ReceiveVsync name:WM_app dataCount: 24bytes now:4 vsyncId:42, fd:17')])
def test_native_worker_window_rows_and_custom_measurements(tmp_path,platform,callback):
    from perfsage.vnext.configuration import load_configuration
    events=[]
    def event(ms,tid,payload):
        events.append(f'app-{tid} (100) [000] .... 1.{ms:03d}000000: {payload}\n')
    def switch(ms,prev,nxt,state):
        event(ms,prev,f'sched_switch: prev_comm=app prev_pid={prev} prev_prio=120 prev_state={state} '
                      f'==> next_comm=app next_pid={nxt} next_prio=120')
    switch(1,0,100,'R')
    event(2,100,'cpu_frequency_limits: min=300000 max=1800000 cpu_id=0')
    event(3,100,'cpu_frequency: state=1500000 cpu_id=0')
    event(5,100,'print: B|100|'+callback)
    switch(10,100,200,'S')
    event(11,200,'print: B|100|worker')
    event(12,200,'dma_fence_enable_signal: driver=gpu context=17 seqno=8')
    event(13,200,'print: B|100|child')
    event(14,300,'tracing_mark_write: C|100|BufferTX - layer|1')
    event(16,200,'print: E')
    event(16,300,'dma_fence_signaled: driver=gpu context=17 seqno=8')
    event(17,300,'tracing_mark_write: C|100|TransactionQueue|2')
    event(17,300,'dma_fence_destroy: driver=gpu context=17 seqno=8')
    event(18,200,'print: E')
    event(20,200,'sched_wakeup: comm=app pid=100 prio=120 target_cpu=0 success=1')
    switch(21,200,100,'S')
    event(25,100,'print: E')
    switch(30,100,0,'S')
    switch(31,0,100,'R')
    switch(32,100,200,'D')
    event(32,200,'sched_blocked_reason: pid=100 iowait=1 caller=filemap_fault')
    event(36,200,'sched_wakeup: comm=app pid=100 prio=120 target_cpu=0 success=1')
    switch(37,200,100,'S')
    switch(38,100,0,'S')
    switch(39,0,100,'R')
    switch(40,100,200,'R+')
    switch(41,200,100,'S')
    switch(42,100,0,'S')
    path=tmp_path/'source.ftrace'
    path.write_text(''.join(events),encoding='utf8')
    source=dict(path=str(path),format='text_ftrace',source_id='s',side='target',frame_platform=platform,platform=platform)
    request=dict(schema='native-summary-frame-scan-request/1',source=source,operation_context_only=True,
                 configuration=dict(load_configuration(),frame_platform=platform),operation_evidence=True,
                 operation_wait_evidence=True,thread_id=200,start_ns=1_012_000_000,end_ns=1_017_000_000)
    old=native_unit.execute(request)
    assert 'query_states' not in old
    result=native_unit.execute(dict(request,operation_query_rows=True))
    assert result['operation_scheduler']==old['operation_scheduler']
    def rows(sql):
        return select_rows(result,sql,lambda:False)[1]
    assert rows("SELECT cpu,sum(end_ns-start_ns) FROM states WHERE state='running' GROUP BY cpu")==[(0,5_000_000)]
    assert rows("SELECT name,running_ns FROM calls ORDER BY running_ns DESC")==[('child',3_000_000),('worker',2_000_000)]
    assert rows("SELECT name,clipped FROM slices ORDER BY start_ns")==[('worker',1),('child',0)]
    brief={}
    select_rows(result,'SELECT name,9999999 AS duration_ns FROM slices',lambda:False,brief=brief)
    assert brief=={'calls':{'child':3000000},'wake':None}
    assert rows("SELECT count(*) FROM spans WHERE name='worker' AND state='running'")==[(2,)]
    assert rows('SELECT tid FROM threads WHERE tid=200')==[(200,)]
    assert 'query_cpu_runs' not in result and 'query_fences' not in result
    assert 'query_peer_states' not in result and 'query_wait_causes' not in result
    assert 'query_thread_slices' not in result
    result=native_unit.execute(dict(request,operation_query_rows=True,query_peer_tid=100,query_thread_slices=1))
    assert rows("SELECT DISTINCT tid,clipped FROM thread_slices ORDER BY tid,clipped")==[(100,1),(200,0),(200,1)]
    assert rows("SELECT sum(end_ns-start_ns) FROM peer_states WHERE state='sleep'")==[(5_000_000,)]
    result=native_unit.execute(dict(request,operation_query_rows=True,thread_id=100,query_wait_causes=1,
                                    start_ns=1_033_000_000,end_ns=1_035_000_000))
    assert rows("SELECT sum(end_ns-start_ns) FROM states WHERE state='iowait'")==[(2_000_000,)]
    assert rows("SELECT caller,io_wait,end_ns-start_ns FROM wait_causes")==[('filemap_fault',1,2_000_000)]
    result=native_unit.execute(dict(request,operation_query_rows=True,query_system_rows=1))
    assert rows('SELECT tid,cpu,start_ns,end_ns FROM cpu_runs WHERE tid=200')==[(200,0,1_012_000_000,1_017_000_000)]
    assert rows('SELECT * FROM counters')==[(1_014_000_000,300,'BufferTX - layer','1')]
    assert rows("SELECT tid,ts_ns,event FROM fences WHERE driver='gpu' AND context=17 AND seqno=8 ORDER BY ts_ns")==[
        (200,1_012_000_000,'dma_fence_enable_signal'),(300,1_016_000_000,'dma_fence_signaled')]
    result=native_unit.execute(dict(request,operation_query_rows=True,query_system_rows=1,
                                    start_ns=1_038_500_000,end_ns=1_041_000_000))
    assert rows('SELECT cpu,start_ns,end_ns FROM cpu_runs WHERE tid=0')==[(0,1_038_500_000,1_039_000_000)]
    assert rows('SELECT * FROM preemptions')==[(1_040_000_000,0,100,200)]
    result=native_unit.execute(dict(request,operation_query_rows=True,query_cpu_supply=1))
    assert rows('SELECT cpu,frequency,cap,end_ns-start_ns FROM cpu_supply')==[(0,1500000,1800000,5000000)]
    assert rows('SELECT running_ns,covered_ns FROM cpu_model')==[(5000000,5000000)]
    assert 'query_cpu_runs' not in result
    result=native_unit.execute(dict(request,operation_query_rows=True,thread_id=100,end_ns=1_020_000_000))
    assert rows('SELECT start_ns,end_ns,waker_tid FROM wakes')==[(1_012_000_000,1_020_000_000,200)]
    main={}
    select_rows(result,'SELECT name FROM slices',lambda:False,brief=main)
    assert main['wake']==(8000000,200)

@pytest.mark.parametrize('platform,binary',[('guest',True),('harmony',True),('guest',False),('harmony',False),('aosp',False)])
def test_native_startup_context_keeps_frame_bounds_and_owner(tmp_path,platform,binary):
    from perfsage.vnext.configuration import load_configuration
    markers=[
        (1,100,'B|100|H:service report touchId:2, type: up'),(2,100,'E'),
        (3,100,'S|100|H:[Window]startSceneFromIcon bundleName:com.example.app|12'),
        (4,100,'B|100|bindApplication'),(5,100,'E'),
        (7,100,'B|100|work'),(9,100,'E'),
        (11,100,'I|100|launchingActivity#3:completed-cold:com.wrong'),
        (12,100,'B|100|H:RSJankStats::ReportEventFirstFrame app pid 100'),(13,100,'E'),
        (14,100,'I|100|launchingActivity#4:completed-cold:com.example.app'),
        (15,100,'F|100|H:[Window]startSceneFromIcon bundleName:com.example.app|12')]
    if binary:
        from test_sys_native_facts import capture,sw
        path=capture(tmp_path/'start.sys',[(0,'sched_switch',100,sw(0,100)),
            *((ms*1_000_000,'print',tid,dict(buf=s)) for ms,tid,s in markers),
            (16_000_000,'sched_switch',100,sw(100,0,'S'))],names={100:'app'},processes={100:100})
    else:
        path=tmp_path/'start.ftrace'
        path.write_text('app-100 (100) [000] .... 1.000000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=app next_pid=100 next_prio=120\n'+
            ''.join(f'app-{tid} (100) [000] .... 1.{ms:03d}000: print: {s}\n' for ms,tid,s in markers)+
            'app-100 (100) [000] .... 1.016000: sched_switch: prev_comm=app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n',encoding='utf8')
    src=dict(path=str(path),format='openharmony_sys' if binary else 'text_ftrace',source_id='s',side='target',frame_platform=platform,platform=platform)
    request=dict(schema='native-summary-frame-scan-request/1',source=src,configuration=dict(load_configuration(),frame_platform=platform),
                 thread_id=100,start_ns=1_006_000_000,end_ns=1_010_000_000,
                 operation_context_only=True,operation_evidence=True,operation_query_rows=True)
    original=native_unit.execute(request)
    result=native_unit.execute(dict(request,query_startup_application='com.example.app'))
    assert 'query_startup' not in original and original['query_slices']==result['query_slices']
    assert result['query_states']==original['query_states']
    points=result['query_startup']['points']
    assert [p['kind'] for p in points]==(['preceding_up','icon','frame_start','frame_end','first_frame_report']
        if platform=='harmony' else ['preceding_up','icon','bind','frame_start','frame_end','completed-cold'])


@pytest.mark.parametrize('binary',[True,False])
def test_query_frame_reads_original_and_rechecks_access(tmp_path,monkeypatch,binary):
    import time
    from types import SimpleNamespace
    from test_sys_native_facts import capture,sw
    from perfsage.workbench.contracts import WorkbenchError

    if binary:
        path=capture(tmp_path/'source.sys',[
            (1_000_000,'sched_switch',1,sw(0,1)),
            (3_000_000,'print',1,dict(buf='B|1|work')),
            (7_000_000,'print',1,dict(buf='E')),
            (9_000_000,'sched_switch',1,sw(1,0,'S'))])
    else:
        path=tmp_path/'source.ftrace'
        path.write_text(
            'main-1 (1) [000] .... 1.001000: sched_switch: prev_comm=idle prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=main next_pid=1 next_prio=120\n'
            'main-1 (1) [000] .... 1.003000: print: B|1|work\n'
            'main-1 (1) [000] .... 1.007000: print: E\n'
            'main-1 (1) [000] .... 1.009000: sched_switch: prev_comm=main prev_pid=1 prev_prio=120 prev_state=S ==> next_comm=idle next_pid=0 next_prio=120\n')
    source=dict(path=str(path),format='unverified_trace')
    frame=dict(source_id='s',side='target',thread_id=1,vsync_id=42,start_ns=1_002_000_000,end_ns=1_008_000_000)
    selection=dict(observation_id='a',report_sha256='sha',frame=frame)
    def grant(*args,query_resources):
        return dict(source=source,frame=frame,frame_platform='harmony')
    async def dispatch(fn,*args):
        return fn()
    checks=[]
    monkeypatch.setattr(ft,'authorize_frame',grant)
    monkeypatch.setattr(ft,'check_replay_access',lambda *a:checks.append(a[3]))
    monkeypatch.setattr(ft,'_export_trace',lambda *a,**kw:pytest.fail('unexpected text conversion'))
    cache={}
    def query(sql):
        return asyncio.run(ft.query_frame(None,None,lambda:None,SimpleNamespace(prepare=dispatch),dict(id='job'),
            selection,'rows',cache,time.monotonic()+60,window=dict(thread_id=1,start_ns=1_004_000_000,end_ns=1_008_000_000),sql=sql))
    assert query('SELECT unknown FROM calls')['status']=='invalid_query'
    result=query('SELECT name,running_ns FROM calls')
    assert 'work | 3 ms' in result['selection']
    assert result['window']['source_format']==('openharmony_sys' if binary else 'text_ftrace')
    assert checks==[source,source]
    def deny(*args):
        raise WorkbenchError('source_changed',409)
    monkeypatch.setattr(ft,'check_replay_access',deny)
    with pytest.raises(WorkbenchError,match='source_changed'):
        query('')
    def locked(*args):
        raise sqlite3.OperationalError('database is locked')
    monkeypatch.setattr(ft,'check_replay_access',locked)
    assert query('')['status']=='trace_access_failed'
