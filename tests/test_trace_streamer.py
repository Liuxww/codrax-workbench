import sqlite3
import pytest

from perfsage.trace_streamer import TraceStreamerIndex, executable, prepare


@pytest.fixture
def database(tmp_path):
    path=tmp_path/'official.db'
    with sqlite3.connect(str(path)) as db:
        db.executescript('''
        CREATE TABLE thread(itid,tid,name,ipid);
        CREATE TABLE process(ipid,pid);
        CREATE TABLE trace_range(start_ts,end_ts);
        CREATE TABLE stat(stat_type,count);
        CREATE TABLE callstack(id,parent_id,name,ts,dur,callid,cookie,cat,argsetid);
        CREATE TABLE thread_state(id,ts,dur,tid,cpu,state,arg_setid);
        CREATE TABLE instant(ts,name,ref,wakeup_from,ref_type);
        CREATE TABLE sched_slice(id,ts,dur,itid,cpu,priority);
        CREATE TABLE args(argset,key,datatype,value);
        CREATE TABLE data_dict(id,data);
        INSERT INTO thread VALUES(1,500,'app',2),(3,600,'worker',2);
        INSERT INTO process VALUES(2,400);
        INSERT INTO trace_range VALUES(100000,300000);
        INSERT INTO stat VALUES('received',10);
        INSERT INTO callstack VALUES(11,4294967295,'Choreographer#doFrame 1',100000,100000,1,NULL,NULL,NULL);
        INSERT INTO callstack VALUES(12,11,'draw',110000,80000,1,NULL,NULL,NULL);
        INSERT INTO thread_state VALUES(1,100000,20000,500,NULL,'S',NULL),(2,120000,30000,500,0,'Running',NULL),
          (3,150000,20000,500,NULL,'D-IO',9),(4,170000,30000,500,NULL,'D-NIO',10),
          (5,100000,-1,600,NULL,'S',NULL);
        INSERT INTO instant VALUES(120000,'sched_wakeup',1,3,'itid');
        INSERT INTO sched_slice VALUES(1,120000,30000,1,0,120);
        INSERT INTO data_dict VALUES(1,'caller'),(2,'lock_wait+0x1');
        INSERT INTO args VALUES(10,1,1,2);
        ''')
    return path


def test_truncate_endpoints_before_subtraction_and_preserve_wake_identity(database):
    with sqlite3.connect(database) as db:
        db.execute('UPDATE callstack SET ts=100999,dur=2 WHERE id=12')
        db.execute('UPDATE thread_state SET ts=ts+999')
        db.execute("INSERT INTO instant VALUES(120999,'sched_wakeup',1,3,'itid')")
    with TraceStreamerIndex(database) as index:
        draw=next(row for row in index.iter_functions() if row['id']==12)
        assert (draw['start_ns'],draw['end_ns'])==(100000,101000)
        assert next(row for row in index.function_catalog() if row['name']=='draw')['total_duration_ns']==1000
        states=list(index.iter_state_records())
        assert sum(b-a for a,b,*_ in states)==states[-1][1]-states[0][0]==100000
        assert [(w['timestamp_ns'],w['wait_start_ns']) for w in index.iter_wakes()]==[
            (120000,None),(120000,100000)]
    with TraceStreamerIndex(database,[(120150,150999)]) as index:
        assert [(a,b) for a,b,*_ in index.iter_state_records()]==[(120000,150000)]


def test_thread_identity_and_half_open_query(database):
    with TraceStreamerIndex(database,[(120000,150000)]) as index:
        assert index.thread_process_ids()['500']==400
        rows=list(index.iter_state_records())
        assert [(r[0],r[1],r[2]) for r in rows]==[(120000,150000,500)]
        assert list(index.iter_functions())[0]['owner_tid']==500
        assert index.parsed_events==10
        assert list(index.iter_wakes())[0]['wait_start_ns']==100000


def test_summary_profile_ranges_keep_the_database_provider(database,tmp_path,capfd):
    from perfsage.vnext.summary_sources import SummarySourceInputs
    from test_native_parallel_1_sources_scopes import _config

    with sqlite3.connect(database) as db:
        db.execute("UPDATE thread SET name='com.example.app' WHERE tid=500")
        db.execute('UPDATE process SET pid=500')
    source=dict(source_id='trace',side='target',path=str(database),format='trace_streamer_db',
                status='observed',platform='aosp')
    config=dict(_config(),frame_platform='aosp')
    inputs=SummarySourceInputs(tmp_path,dict(sources=[source],config=config))
    request=dict(schema='native-summary-frame-scan-request/1',source=source,configuration=config,
                 thread_id=0,operation_match_thread=500,start_ns=100000,end_ns=300000,
                 operation_match_ranges=[[100000,205000],[250000,300000]])
    with inputs.cached():
        scoped=inputs.execute(dict(request,operation_scoped_facts=True),cancelled=lambda:False)
        previous=inputs.execute(request,cancelled=lambda:False)
    assert scoped==previous
    assert [row['frame_id'] for row in scoped['frames']]==[1]
    assert 'native_summary_profile_plan' not in capfd.readouterr().err


def test_range_coalescing_preserves_exact_union_and_mutable_windows(database):
    windows=[(100000,120000)]*70+[(150000,170000)]*70
    with TraceStreamerIndex(database,windows) as index:
        clause,values=index._range()
        assert values==[120000,100000,170000,150000]  # Not the old broad envelope.
        assert clause.count(' OR ')==1
        rows=list(index.iter_state_records())
        assert [(row[0],row[1]) for row in rows]==[(100000,120000),(150000,170000)]
        previous=index._window_union
        index._range('s.ts','s.dur')
        assert index._window_union is previous
        windows[:]=[(120000,150000),(150000,170000)]
        assert index._range()[1]==[170000,120000]
        assert [(row[0],row[1]) for row in index.iter_state_records()]==[(120000,150000),(150000,170000)]
        windows.append((180000,180000))
        with pytest.raises(ValueError,match='positive duration'):index._range()


def test_cached_names_keep_rows_independent_and_cache_bounded(database,monkeypatch):
    from perfsage import sys_trace
    original=sys_trace._semantic_marker;calls=[]
    def marker(event,body):
        calls.append(body)
        return original(event,body)
    monkeypatch.setattr(sys_trace,'_semantic_marker',marker)
    with sqlite3.connect(str(database)) as db:
        db.execute("INSERT INTO callstack VALUES(13,11,'draw',115000,20000,1,NULL,NULL,NULL)")
    with TraceStreamerIndex(database) as index:
        first=list(index.iter_functions());again=list(index.iter_functions())
        assert first==again and len(calls)==2
        first[1]['function_name']='modified'
        assert again[1]['function_name']=='draw'
        assert index._semantic_name('H:Render vsyncId:1|M0538')=='H:Render vsyncId:1'
        for i in range(4100):index._semantic_name('dynamic '+str(i))
        assert index._semantic_name.cache_info().currsize==4096


def test_coalesced_ranges_equal_brute_force_half_open_intersections(database):
    import random
    rng=random.Random(79)
    windows=[(left,left+rng.randrange(1,30)*1000) for left in
             [rng.randrange(90,210)*1000 for _ in range(150)]]
    with TraceStreamerIndex(database,windows) as index:
        clause,values=index._range()
        selected=list(index.db.execute('SELECT id FROM callstack WHERE dur>0'+clause+' ORDER BY id',values))
        expected=[(row_id,) for row_id,left,duration in index.db.execute(
            'SELECT id,ts,dur FROM callstack WHERE dur>0 ORDER BY id')
            if any(left<right and left+duration>start for start,right in windows)]
        assert selected==expected
        assert len(values)<len(windows)*2


def test_state_order_index_avoids_temporary_sort_and_keeps_records(database):
    with TraceStreamerIndex(database) as index:
        before=list(index.iter_state_records())
    with sqlite3.connect(str(database)) as db:
        db.execute('CREATE INDEX ps_state_tid_time ON thread_state(tid,ts,id)')
        plan=list(db.execute('EXPLAIN QUERY PLAN SELECT id,ts,dur,tid,cpu,state FROM thread_state '
                             'WHERE dur>0 AND dur<9223372036854775807 ORDER BY tid,ts,id'))
        assert not any('TEMP B-TREE' in row[3] for row in plan)
    with TraceStreamerIndex(database) as index:
        assert list(index.iter_state_records())==before




def test_all_invalid_trace_task_publishes_warning_and_succeeds(tmp_path,monkeypatch):
    import json
    from perfsage.vnext import engine
    trace=tmp_path/'input.ftrace'
    # A recognizable text container with no physical events. The actual native
    # reader must establish emptiness; patching a retired Python parser cannot.
    trace.write_text('# tracing_mark_write: capture contains no events\n')
    from perfsage import native_unit
    execute=native_unit.execute;calls=[]
    def observed(request,**kwargs):
        calls.append(request['unit_identity'])
        return execute(request,**kwargs)
    monkeypatch.setattr(native_unit,'execute',observed)
    config=engine._configuration(None);config['workers']=1
    created=engine.create_run([str(trace)],tmp_path/'workspace',analysis_config=config)
    run=created
    result=engine.analyze_run(run)
    assert calls
    assert result['status']=='succeeded' and result['coverage']['invalid_traces']==1
    assert result['coverage']['analyzed']==0 and result['coverage']['unsupported']==0
    from pathlib import Path
    assert '存在 1 份无效 Trace' in (Path(run)/'report.html').read_text(encoding='utf-8')


def test_state_overlap_half_open_queries_and_equal_start_order(database):
    with sqlite3.connect(str(database)) as db:
        db.execute('DELETE FROM thread_state')
        db.executemany('INSERT INTO thread_state VALUES(?,?,?,?,?,?,NULL)',[
            (2,100000,50000,500,None,'S'),(1,100000,20000,500,0,'Running'),
            (3,160000,10000,500,None,'D-NIO')])
    with TraceStreamerIndex(database,[(120000,140000)]) as index:
        assert [(row[0],row[1]) for row in index.iter_state_records()]==[(100000,150000)]
    with TraceStreamerIndex(database) as index:
        assert list(index.iter_state_records())==[
            (100000,120000,500,0,1,1,1),(120000,150000,500,-1,3,2,2),(160000,170000,500,-1,4,3,3)]


def test_many_windows_and_validation(database,tmp_path):
    with TraceStreamerIndex(database,[(100000+i*2000,101000+i*2000) for i in range(100)]) as index:
        assert list(index.iter_state_records())
    with TraceStreamerIndex(database,[(200000,100000)]) as index:
        with pytest.raises(ValueError):list(index.iter_state_records())
    assert executable({'enabled':False}) is None
    with pytest.raises(ValueError,match='does not exist'):
        executable({'executable':str(tmp_path/'missing')})
    with pytest.raises(ValueError,match='byte budget'):
        prepare(database,'digest',tmp_path/'cache',max_bytes=1)


@pytest.mark.parametrize('platform',['linux','win32','darwin'])
def test_export_is_closed_atomic_and_reused(database,tmp_path,monkeypatch,platform):
    import shutil
    import perfsage.trace_streamer as module
    calls=[]
    def export(command,**kwargs):
        calls.append(command)
        shutil.copyfile(database,command[command.index('-e')+1])
    monkeypatch.setattr(module.subprocess,'run',export)
    monkeypatch.setattr(module.sys,'platform',platform)
    tool=tmp_path/'tool';tool.write_bytes(b'fixture')
    config={'executable':str(tool)}
    path=prepare(database,'digest',tmp_path/'cache',config)
    assert path.is_file()
    assert not list(path.parent.glob('*.tmp.db'))
    assert prepare(database,'digest',path.parent,config)==path
    assert len(calls)==1
    assert ('-tn' in calls[0])==(platform=='win32')
    if platform=='win32':assert calls[0][calls[0].index('-tn')+1]=='1'
    assert calls[0][1]==(database.resolve().as_posix() if platform=='win32' else str(database.resolve()))
    if platform=='win32':
        assert '\\' not in calls[0][1]
        assert '\\' not in calls[0][calls[0].index('-e')+1]
    assert calls[0][-2:]==['-l','E']
    with TraceStreamerIndex(path) as index:
        assert index.parsed_events==10




def _supply_database(path):
    with sqlite3.connect(str(path)) as db:
        db.executescript('''
        CREATE TABLE measure(ts,dur,value,filter_id);
        CREATE TABLE cpu_measure_filter(id,name,cpu);
        INSERT INTO cpu_measure_filter VALUES(1,'cpu_frequency',0.9),
          (2,'cpu_frequency_limits_min',0.9),(3,'cpu_frequency_limits_max',0.9);
        INSERT INTO measure VALUES(100,1,123.9,1),(120,1,234,1),(120,1,345,1),
          (200,1,456,1),(90,1,'100',2),(110,1,900,3),(180,1,800,3);
        ''')


def test_unfinished_supply_reader_cannot_publish_partial_columns(database):
    _supply_database(database)
    with TraceStreamerIndex(database) as index:
        events=index.iter_fact_events(['cpu_frequency'])
        next(events);events.close()
        assert 'cpu_frequency' not in index._supply_columns
        assert len(index.supply_context()[0]['0'])==4


def test_cached_supply_keeps_sqlite_thread_and_closed_owner_validation(database):
    from concurrent.futures import ThreadPoolExecutor
    _supply_database(database)
    with TraceStreamerIndex(database) as index:
        index.supply_context()
        with ThreadPoolExecutor(1) as pool:
            with pytest.raises(sqlite3.ProgrammingError):pool.submit(index.supply_context).result()
        events=index.iter_fact_events(['cpu_frequency']);next(events)
        index.close()
        with pytest.raises(sqlite3.ProgrammingError):next(events)


@pytest.mark.parametrize('value',[None,'123','bad'])
def test_frequency_numeric_path_preserves_invalid_serializer_input(database,value):
    _supply_database(database)
    with sqlite3.connect(str(database)) as db:db.execute('UPDATE measure SET value=? WHERE rowid=1',(value,))
    with TraceStreamerIndex(database) as index:
        with pytest.raises(TypeError):list(index.iter_resource_events(['cpu_frequency']))
        with pytest.raises(TypeError):index.supply_context()
        assert 'cpu_frequency' not in index._supply_columns


def test_equal_concurrent_exports_share_one_official_process(database,tmp_path,monkeypatch):
    import shutil
    from concurrent.futures import ThreadPoolExecutor
    import perfsage.trace_streamer as module
    calls=[]
    def export(command,**kwargs):
        calls.append(command)
        shutil.copyfile(database,command[command.index('-e')+1])
    monkeypatch.setattr(module.subprocess,'run',export)
    tool=tmp_path/'tool';tool.write_bytes(b'fixture')
    config={'executable':str(tool)}
    def invoke(_):return prepare(database,'digest',tmp_path/'cache',config)
    with ThreadPoolExecutor(max_workers=2) as pool:
        paths=list(pool.map(invoke,range(2)))
    assert paths[0]==paths[1] and len(calls)==1






def test_failed_official_export_is_explicit_and_leaves_no_database(database,tmp_path,monkeypatch):
    import subprocess
    import perfsage.trace_streamer as module
    def fail(command,**kwargs):
        kwargs['stdout'].write(b'LoadingFile: 1 MB\r\nERROR: failed to open export database\n')
        raise subprocess.CalledProcessError(7,command)
    monkeypatch.setattr(module.subprocess,'run',fail)
    tool=tmp_path/'tool';tool.write_bytes(b'fixture')
    with pytest.raises(module.TraceStreamerError,match='exit 7') as caught:
        prepare(database,'digest',tmp_path/'cache',{'executable':str(tool)})
    assert caught.value.diagnostic['exit_code']==7
    assert 'failed to open export database' in str(caught.value)
    assert 'LoadingFile' not in caught.value.diagnostic['output_tail']
    (tmp_path/'cache').rename(tmp_path/'removed-cache')
    assert 'failed to open export database' in str(caught.value)
    assert not list((tmp_path/'removed-cache').glob('*.db'))


def test_official_failure_diagnostic_is_bounded_and_distinguishes_timeout(tmp_path):
    import time
    import subprocess
    import perfsage.trace_streamer as module
    log=tmp_path/'tool.log';log.write_bytes(b'x'*100000+b'\nERROR: cannot create SQLite output\n')
    command=['tool','sample.sys','-e','sample.db']
    error=module._execution_error('execution failed',log,command,time.monotonic(),'execute',subprocess.TimeoutExpired(command,3))
    assert error.diagnostic['error_type']=='TimeoutExpired'
    assert error.diagnostic['exit_code'] is None
    assert len(error.diagnostic['output_tail'])<=4096
    assert 'cannot create SQLite output' in str(error)
