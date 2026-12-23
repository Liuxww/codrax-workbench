"""Trace queries bind a report source, not a fixed worker or a list of questions."""
import asyncio
import sqlite3

import pytest

from perfsage import native_unit
from perfsage.workbench import frame_trace_queries as ft
from perfsage.workbench.trace_window_sql import project_query, select_rows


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
    with pytest.raises(sqlite3.OperationalError,match='interrupted'):
        select_rows(data,'SELECT count(*) FROM threads a,threads b,threads c',lambda:True)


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
    event(5,100,'print: B|100|'+callback)
    switch(10,100,200,'S')
    event(11,200,'print: B|100|worker')
    event(13,200,'print: B|100|child')
    event(16,200,'print: E')
    event(18,200,'print: E')
    event(20,200,'sched_wakeup: comm=app pid=100 prio=120 target_cpu=0 success=1')
    switch(21,200,100,'S')
    event(25,100,'print: E')
    switch(30,100,0,'S')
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
    assert rows("SELECT count(*) FROM spans WHERE name='worker' AND state='running'")==[(2,)]
    assert rows('SELECT tid FROM threads WHERE tid=200')==[(200,)]
    result=native_unit.execute(dict(request,operation_query_rows=True,thread_id=100,end_ns=1_020_000_000))
    assert rows('SELECT start_ns,end_ns,waker_tid FROM wakes')==[(1_012_000_000,1_020_000_000,200)]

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
