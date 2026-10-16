import sqlite3
import pytest

from perfsage.trace_streamer import TraceStreamerIndex, discovery, executable, prepare
from perfsage.trace_pipeline_vnext import _read_compact_query_facts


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
        INSERT INTO trace_range VALUES(100,300);
        INSERT INTO stat VALUES('received',10);
        INSERT INTO callstack VALUES(11,4294967295,'Choreographer#doFrame 1',100,100,1,NULL,NULL,NULL);
        INSERT INTO callstack VALUES(12,11,'draw',110,80,1,NULL,NULL,NULL);
        INSERT INTO thread_state VALUES(1,100,20,500,NULL,'S',NULL),(2,120,30,500,0,'Running',NULL),
          (3,150,20,500,NULL,'D-IO',9),(4,170,30,500,NULL,'D-NIO',10),
          (5,100,-1,600,NULL,'S',NULL);
        INSERT INTO instant VALUES(120,'sched_wakeup',1,3,'itid');
        INSERT INTO sched_slice VALUES(1,120,30,1,0,120);
        INSERT INTO data_dict VALUES(1,'caller'),(2,'lock_wait+0x1');
        INSERT INTO args VALUES(10,1,1,2);
        ''')
    return path


def test_official_process_names_are_retained_without_requiring_schema_column(database):
    with TraceStreamerIndex(database) as index:
        assert index.process_names()=={}
    with sqlite3.connect(str(database)) as db:
        db.execute('ALTER TABLE process ADD COLUMN name TEXT')
        db.execute("UPDATE process SET name='foundation'")
        db.execute("UPDATE thread SET name='OS_IPC_0_500' WHERE tid=500")
    raw=discovery(database)
    assert raw['process_names']=={'400':'foundation'}
    hydrated=_read_compact_query_facts(raw,[(100,200)])
    assert hydrated['process_names']=={'400':'foundation'}


def test_official_window_expansion_preserves_unchanged_thread_fact_identity(database):
    from perfsage.trace_pipeline_vnext import _hydrate_query_facts
    from perfsage.interval_ops import StateDurationOperator
    from perfsage.analysis.state_source import STATES
    with sqlite3.connect(str(database)) as db:
        db.execute('UPDATE thread_state SET dur=200 WHERE tid=600')
    source=discovery(database)
    first=_hydrate_query_facts(source,[dict(thread_id=500,start_time_us=0,end_time_us=1,
        _attributed_interval_ns=(100,110))])
    index=first['_fact_query_index']
    operator=index.state_operator('600',first['states']['600'],STATES,StateDurationOperator)
    second=_hydrate_query_facts(source,[dict(thread_id=500,start_time_us=0,end_time_us=1,
        _attributed_interval_ns=(270,280))])
    assert second is not first and second['states']['600'] is first['states']['600']
    assert second['_fact_query_index'].state_operator('600',second['states']['600'],STATES,StateDurationOperator) is operator
    assert first.generation_identity==second.generation_identity


def test_official_deep_preparation_uses_readonly_native_state_columns(database):
    from perfsage.prepared_states import StateColumnsBuilder,STATES
    from perfsage.trace_pipeline_vnext import _hydrate_query_facts
    from perfsage.interval_ops import StateDurationOperator
    if StateColumnsBuilder.create() is None:pytest.skip('prepared state kernel unavailable')
    source=discovery(database)
    query=dict(thread_id=500,start_time_us=0,end_time_us=1,_attributed_interval_ns=(100,200),
        analysis_depth='deep',investigation_profile='all')
    selected=_hydrate_query_facts(source,[query],prepare_states=True)
    index=selected['_fact_query_index'];assert index.has_prepared_state('500',selected['states']['500'])
    operator=index.state_operator('500',selected['states']['500'],STATES,StateDurationOperator)
    assert operator._packed.readonly and operator.query([(100,200)],'python')==[[30,0,20,30,20,0]]
    assert not source.get('_prepare_state_columns')


def test_thread_identity_and_half_open_query(database):
    with TraceStreamerIndex(database,[(120,150)]) as index:
        assert index.thread_process_ids()['500']==400
        rows=list(index.iter_state_records())
        assert [(r[0],r[1],r[2]) for r in rows]==[(120,150,500)]
        assert list(index.iter_functions())[0]['owner_tid']==500
        assert index.parsed_events==10
        assert list(index.iter_wakes())[0]['wait_start_ns']==100


def test_range_coalescing_preserves_exact_union_and_mutable_windows(database):
    windows=[(100,120)]*70+[(150,170)]*70
    with TraceStreamerIndex(database,windows) as index:
        clause,values=index._range()
        assert values==[120,100,170,150]  # Not the old broad envelope.
        assert clause.count(' OR ')==1
        rows=list(index.iter_state_records())
        assert [(row[0],row[1]) for row in rows]==[(100,120),(150,170)]
        previous=index._window_union
        index._range('s.ts','s.dur')
        assert index._window_union is previous
        windows[:]=[(120,150),(150,170)]
        assert index._range()[1]==[170,120]
        assert [(row[0],row[1]) for row in index.iter_state_records()]==[(120,150),(150,170)]
        windows.append((180,180))
        with pytest.raises(ValueError,match='positive duration'):index._range()


def test_cached_names_keep_rows_independent_and_cache_bounded(database,monkeypatch):
    from perfsage import sys_trace
    original=sys_trace._semantic_marker;calls=[]
    def marker(event,body):
        calls.append(body)
        return original(event,body)
    monkeypatch.setattr(sys_trace,'_semantic_marker',marker)
    with sqlite3.connect(str(database)) as db:
        db.execute("INSERT INTO callstack VALUES(13,11,'draw',115,20,1,NULL,NULL,NULL)")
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
    windows=[(left,left+rng.randrange(1,30)) for left in
             [rng.randrange(90,210) for _ in range(150)]]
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


def test_empty_official_export_falls_back_and_empty_native_is_invalid(database,tmp_path,monkeypatch):
    import perfsage.trace_streamer as module
    from perfsage.vnext import engine
    from perfsage.trace_validity import InvalidTraceError
    with sqlite3.connect(str(database)) as db:
        for table in ('thread_state','callstack','instant','sched_slice'):db.execute('DELETE FROM '+table)
    monkeypatch.setattr(module,'executable',lambda config:tmp_path/'tool')
    monkeypatch.setattr(module,'prepare',lambda *a,**k:database)
    calls=[]
    monkeypatch.setattr(module,'identity',lambda config:['fixture'])
    def native(*args,**kwargs):
        calls.append(1)
        return dict(event_count=2,functions={},states={})
    monkeypatch.setattr(engine,'snapshot',native)
    source=dict(format='openharmony_sys',path=str(database),sha256='fixture',status='observed')
    assert engine.load_trace_snapshot(source,tmp_path/'cache',{})['event_count']==2
    assert calls==[1]
    monkeypatch.setattr(engine,'snapshot',lambda *a,**k:dict(event_count=0,functions={},states={}))
    with pytest.raises(InvalidTraceError):engine.load_trace_snapshot(source,tmp_path/'cache',{})
    parsed,raw,measurement=engine._parse_source((source,tmp_path/'parse.sqlite',{}))
    assert raw is None and parsed['skipped_invalid'] and measurement['status']=='unsupported'


def test_empty_export_dependency_is_not_reused(database):
    from perfsage.trace_streamer import cached_snapshot_valid
    raw=discovery(database)
    with sqlite3.connect(str(database)) as db:
        for table in ('thread_state','callstack','instant','sched_slice'):db.execute('DELETE FROM '+table)
    stat=database.stat();raw['_fact_index_identity']=[stat.st_size,stat.st_mtime_ns]
    assert not cached_snapshot_valid(raw)


def test_invalid_trace_is_successful_skip_not_execution_failure():
    from perfsage.vnext.engine import _assess_run_status
    def status(sources):return _assess_run_status(sources,[],[],dict(method='single_dataset'),[],dict(enabled=False))
    skipped=dict(status='unsupported',skipped_invalid=True)
    assert status([dict(status='observed'),skipped]).run_status=='succeeded'
    assert status([skipped]).run_status=='succeeded'
    assert status([dict(status='observed'),dict(status='failed')]).run_status=='partial'
    assert status([dict(status='budget_exhausted')]).run_status=='failed'


def test_all_invalid_trace_task_publishes_warning_and_succeeds(tmp_path,monkeypatch):
    import json
    from perfsage.vnext import engine
    trace=tmp_path/'input.ftrace'
    # A recognizable text container with no physical events. The actual native
    # reader must establish emptiness; patching a retired Python parser cannot.
    trace.write_text('# tracing_mark_write: capture contains no events\n')
    def forbidden(*args,**kwargs):raise AssertionError('production entered Python parser')
    monkeypatch.setattr(engine,'_snapshot_source',forbidden)
    config=engine._configuration(None);config['workers']=1
    created=engine.create_run([str(trace)],tmp_path/'workspace',analysis_config=config)
    run=created
    result=engine.analyze_run(run)
    assert result['status']=='succeeded' and result['coverage']['invalid_traces']==1
    assert result['coverage']['analyzed']==0 and result['coverage']['unsupported']==0
    from pathlib import Path
    assert '存在 1 份无效 Trace' in (Path(run)/'report.html').read_text(encoding='utf-8')


def test_same_tid_multiple_ipids_preserve_callstack_process_identity(database):
    with sqlite3.connect(str(database)) as db:
        db.execute("INSERT INTO thread VALUES(7,500,'com.example.app',8)")
        db.execute('INSERT INTO process VALUES(8,700)')
        db.execute("INSERT INTO callstack VALUES(13,4294967295,'doFrame 2',220,20,7,NULL,NULL,NULL)")
    raw=discovery(database)
    assert raw['_thread_process_aliases']=={'500':[400,700]}
    assert {row['process_id'] for row in raw['functions']['500']}=={400,700}
    facts=_read_compact_query_facts(raw,[(100,250)])
    assert [row['process_id'] for row in facts['functions']['500']]==[400,400,700]


def test_shared_fact_projection_and_lazy_locator(database):
    raw=discovery(database)
    assert raw['states']=={} and raw['_fact_index_kind']=='trace_streamer'
    facts=_read_compact_query_facts(raw,[(100,200)])
    assert [r[2] for r in facts['states']['500']]==['sleep','running','io','d']
    assert facts['functions']['500'][1]['parent_id']==0
    assert facts['wakes']['500'][0]['waker_tid']==600
    assert facts['wakes']['500'][0]['wait_start_ns']==100
    assert facts['blocked_reasons']['500'][0]['caller']=='lock_wait+0x1'
    assert facts['filemap_events']==[]
    assert facts['extractor_backend']=='official_trace_streamer'
    assert 'evidence_references_are_sqlite_row_ids_not_source_lines' in facts['adapter_caveats']


def test_official_io_wait_is_reported_when_file_payload_was_not_exported(database):
    from perfsage.trace_pipeline_vnext import query_snapshot
    from perfsage.analysis.pipeline import analyze_observation
    from perfsage.analysis.results import _hypothesis_title
    raw=_read_compact_query_facts(discovery(database),[(150,170)])
    facts=query_snapshot(raw,[dict(thread_id=500,start_time_us=0,end_time_us=1,
        investigation_profile='all')],'python')[0]
    primary=analyze_observation(dict(observation_id='official-io',thread_id=500,
        start_ns=0,end_ns=1000),facts,selected_state='io')[0][0]
    assert primary['status']=='supported' and primary['mechanism']=='io_blocking'
    assert 'IO' in _hypothesis_title(primary) and primary['io_detail'] is None


def test_state_records_merge_clip_and_sort_per_thread(database):
    with sqlite3.connect(str(database)) as db:
        db.execute('DELETE FROM thread_state')
        db.executemany('INSERT INTO thread_state VALUES(?,?,?,?,?,?,NULL)',[
            (7,140,30,600,1,'Running'),(2,110,40,500,0,'Running'),
            (1,100,30,500,0,'Running'),(3,120,10,500,0,'Running'),
            (4,130,40,500,None,'R'),(5,135,5,500,None,'S'),
            (6,170,10,500,None,'R+'),(8,180,20,500,1,'Running'),
            (9,190,20,500,2,'Running'),(10,220,10,500,None,'D-IO'),
            (11,230,0,500,None,'S'),(12,230,-1,500,None,'S')])
    with TraceStreamerIndex(database) as index:rows=list(index.iter_state_records())
    assert rows==[
        (100,150,500,0,1,1,2),(150,170,500,-1,2,4,4),
        (170,180,500,-1,2,6,6),(180,200,500,1,1,8,8),
        (200,210,500,2,1,9,9),(220,230,500,-1,5,10,10),
        (140,170,600,1,1,7,7)]
    for tid in (500,600):
        states=[row for row in rows if row[2]==tid]
        assert all(left[1]<=right[0] for left,right in zip(states,states[1:]))
    # The shared projection accepts the normalized intervals without inflated totals.
    facts=_read_compact_query_facts(discovery(database),[(100,230)])
    assert sum(row[1]-row[0] for row in facts['states']['500'])==120
    from perfsage.native_trace import StateIndex
    totals=StateIndex(facts['states']['500']).totals(100,230)
    assert totals['running']==80 and totals['runnable']==30 and totals['io']==10


def test_exited_state_preserved_but_not_counted_as_scheduling_time(database):
    from perfsage.interval_ops import StateDurationOperator
    from perfsage.native_trace import StateIndex, STATES
    with sqlite3.connect(str(database)) as db:
        db.execute('DELETE FROM thread_state')
        db.executemany('INSERT INTO thread_state VALUES(?,?,?,?,?,?,NULL)',[
            (1,100,20,500,0,'Running'),(2,120,30,500,None,'X'),
            (3,160,10,600,None,'x')])
    with TraceStreamerIndex(database) as index:
        records=list(index.iter_state_records())
        assert records[1][4]==6 and index.state_name(6)=='exited'
        assert records[2][4]==6
    raw=_read_compact_query_facts(discovery(database),[(100,170)])
    rows=raw['states']['500']
    assert [row[2] for row in rows]==['running','exited']
    windows=[(100,150),(110,130),(120,150),(150,150)]
    operator=StateDurationOperator(rows,STATES)
    for backend in ('python','numpy'):
        measured=operator.query(windows,backend)
        assert [list(row) for row in measured]==[
            [20,0,0,0,0,30],[10,0,0,0,0,10],
            [0,0,0,0,0,30],[0,0,0,0,0,0]]
    index=StateIndex(rows)
    assert index.totals(120,150)=={state:0 for state in STATES}
    assert index.totals(110,130)['running']==10
    assert index.slices(120,150)[0]['state']=='exited'
    with pytest.raises(ValueError):StateDurationOperator([(0,10,'unknown')],STATES)
    with pytest.raises(ValueError):StateDurationOperator([(0,10,'running'),(5,20,'exited')],STATES)


def test_state_overlap_half_open_queries_and_equal_start_order(database):
    with sqlite3.connect(str(database)) as db:
        db.execute('DELETE FROM thread_state')
        db.executemany('INSERT INTO thread_state VALUES(?,?,?,?,?,?,NULL)',[
            (2,100,50,500,None,'S'),(1,100,20,500,0,'Running'),
            (3,160,10,500,None,'D-NIO')])
    with TraceStreamerIndex(database,[(120,140)]) as index:
        assert [(row[0],row[1]) for row in index.iter_state_records()]==[(100,150)]
    with TraceStreamerIndex(database) as index:
        assert list(index.iter_state_records())==[
            (100,120,500,0,1,1,1),(120,150,500,-1,3,2,2),(160,170,500,-1,4,3,3)]


def test_many_windows_and_validation(database,tmp_path):
    with TraceStreamerIndex(database,[(100+i*2,101+i*2) for i in range(100)]) as index:
        assert list(index.iter_state_records())
    with TraceStreamerIndex(database,[(200,100)]) as index:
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


def test_missing_database_dependency_invalidates_only_its_cache(database,tmp_path):
    from perfsage.stage_cache_vnext import StageCache
    from perfsage.trace_streamer import cached_snapshot_valid
    raw=discovery(database)
    cache=StageCache(tmp_path/'stages.db',value_validator=cached_snapshot_valid)
    cache.run('parse','fixture',{},lambda:raw)
    assert cache.lookup('parse','fixture',{}) is not None
    database.unlink()
    assert cache.lookup('parse','fixture',{}) is None
    replacement=cache.run('parse','fixture',{},lambda:{'replacement':True})
    assert not replacement.cache_hit and replacement.value=={'replacement':True}


def test_formal_engine_selects_sqlite_without_python_sys_reparse(database,tmp_path,monkeypatch):
    import perfsage.trace_streamer as module
    from perfsage.vnext import engine
    monkeypatch.setattr(module,'executable',lambda config:tmp_path/'tool')
    monkeypatch.setattr(module,'prepare',lambda *a,**k:database)
    monkeypatch.setattr(engine,'snapshot',lambda *a,**k:pytest.fail('full SYS reparse'))
    source={'format':'openharmony_sys','path':str(database),'sha256':'fixture'}
    raw=engine.load_trace_snapshot(source,tmp_path/'cache.sqlite',{'max_events':100})
    assert raw['_fact_index_kind']=='trace_streamer'
    result=(source,raw,{'cache_hit':False})
    monkeypatch.setattr(engine,'write_snapshot',lambda *a,**k:pytest.fail('duplicate full fact store'))
    assert engine._reference_parse_result((source,tmp_path/'cache.sqlite',{}),result) is result


def test_binder_endpoint_uses_destination_slice_not_reply_send(database):
    with sqlite3.connect(str(database)) as db:
        db.executescript('''
        INSERT INTO data_dict VALUES(3,'transaction id'),(4,'destination slice id'),(5,'flags'),(6,'0x10 allow replies');
        INSERT INTO callstack VALUES(20,4294967295,'binder transaction',110,50,1,NULL,'binder',12),
          (21,4294967295,'binder reply',120,30,3,NULL,'binder',13);
        INSERT INTO args VALUES(12,3,0,100),(12,4,0,21),(12,5,1,6);
        ''')
    raw=discovery(database);facts=_read_compact_query_facts(raw,[(100,200)])
    assert len(facts['binder_events'])==2
    pair=facts['binder_pairs']['pairs'][0]
    assert (pair['sender_tid'],pair['receiver_tid'],pair['start_ns'],pair['end_ns'])==(500,600,110,120)


def test_supply_sample_before_window_is_retained(database):
    with sqlite3.connect(str(database)) as db:
        db.executescript('''
        CREATE TABLE measure(ts,dur,value,filter_id);
        CREATE TABLE cpu_measure_filter(id,name,cpu);
        INSERT INTO cpu_measure_filter VALUES(1,'cpu_frequency',0);
        INSERT INTO measure VALUES(100,200,1000000,1);
        ''')
    raw=discovery(database);facts=_read_compact_query_facts(raw,[(120,150)])
    assert facts['cpu_frequencies']['0'][0][0:2]==(100,1000000)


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


def test_typed_supply_preserves_full_projection_and_scans_once(database,monkeypatch):
    from perfsage.trace_pipeline_vnext import compact_snapshot
    from perfsage import native_trace
    _supply_database(database)
    with TraceStreamerIndex(database,[(120,150),(180,190)]) as index:
        # Raw public events are the original wire representation, including
        # the raw CPU scalar while their body uses the integer serialization.
        events=list(index.iter_resource_events(['cpu_frequency','cpu_frequency_limits']))
        assert events[0]['cpu']==.9 and events[0]['body']=='cpu_id=0 state=123'
        with monkeypatch.context() as guard:
            guard.setattr(index,'iter_fact_events',index.iter_resource_events)
            expected=compact_snapshot(index,windows=index.windows)
        index._supply_columns.clear();queries=[]
        index.db.set_trace_callback(queries.append)
        actual=compact_snapshot(index,windows=index.windows)
        assert actual==expected
        parsed=native_trace.parsed_fields
        def no_supply_reparse(body):
            assert not body.startswith('cpu_id=')
            return parsed(body)
        monkeypatch.setattr(native_trace,'parsed_fields',no_supply_reparse)
        frequency,limits=index.supply_context()
        assert frequency=={'0':[(120,345,3)]}
        assert limits=={'0':[(110,100,900,6),(180,100,800,7)]}
        supply_queries=[row for row in queries if row.startswith('SELECT') and 'FROM measure m' in row]
        assert len(supply_queries)==2
        # Each query returns independent containers; never cache window selection.
        frequency['0'].clear();index.windows=[(100,101)]
        assert index.supply_context()[0]=={'0':[(100,123,1)]}
    assert index._supply_columns=={}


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


@pytest.mark.parametrize('change',[
    'UPDATE cpu_measure_filter SET cpu=-1.9',
    'UPDATE measure SET value=-123 WHERE rowid=1',
    'UPDATE measure SET value=-100 WHERE rowid=5',
    'UPDATE measure SET value=-900 WHERE rowid=6',
])
def test_typed_supply_retains_negative_field_quality_diagnostics(database,monkeypatch,change):
    from perfsage.trace_pipeline_vnext import compact_snapshot
    _supply_database(database)
    with sqlite3.connect(str(database)) as db:db.execute(change)
    with TraceStreamerIndex(database) as index:
        actual=compact_snapshot(index)
        with monkeypatch.context() as guard:
            guard.setattr(index,'iter_fact_events',index.iter_resource_events)
            assert actual==compact_snapshot(index)
        assert actual['quality_issue_count']>0


@pytest.mark.parametrize('value',[None,'123','bad'])
def test_frequency_numeric_path_preserves_invalid_serializer_input(database,value):
    _supply_database(database)
    with sqlite3.connect(str(database)) as db:db.execute('UPDATE measure SET value=? WHERE rowid=1',(value,))
    with TraceStreamerIndex(database) as index:
        with pytest.raises(TypeError):list(index.iter_resource_events(['cpu_frequency']))
        with pytest.raises(TypeError):index.supply_context()
        assert 'cpu_frequency' not in index._supply_columns


@pytest.mark.parametrize('layout',['ordinary','measure_index','filter_index','rowid_column','measure_rowid','without_rowid'])
def test_sparse_supply_scan_matches_original_sql_order_and_complete_facts(database,monkeypatch,layout):
    import random
    from perfsage.trace_pipeline_vnext import compact_snapshot
    rng=random.Random(4152)
    with sqlite3.connect(str(database)) as db:
        db.execute('CREATE TABLE measure(ts,dur,value,filter_id)')
        if layout=='without_rowid':
            db.execute('CREATE TABLE cpu_measure_filter(id INTEGER PRIMARY KEY,name,cpu) WITHOUT ROWID')
            filters=[(i,'cpu_frequency' if i<4 else 'cpu_frequency_limits_min' if i<6 else 'cpu_frequency_limits_max',i%2+.9) for i in range(8)]
        else:
            db.execute('CREATE TABLE cpu_measure_filter(id,name,cpu)')
            filters=[(i,'cpu_frequency' if i<4 else 'cpu_frequency_limits_min' if i<6 else 'cpu_frequency_limits_max',j+.9) for i in range(8) for j in range(2)]
        db.executemany('INSERT INTO cpu_measure_filter VALUES(?,?,?)',filters)
        db.executemany('INSERT INTO measure VALUES(?,?,?,?)',[(rng.choice((100,120,121,140)),1,
            rng.choice((-20,0,50,80.9,100)),rng.randrange(12)) for _ in range(1200)])
        if layout=='measure_index':db.execute('CREATE INDEX own_measure ON measure(filter_id,ts,value)')
        elif layout=='filter_index':db.execute('CREATE INDEX own_filter ON cpu_measure_filter(name)')
        elif layout=='rowid_column':
            db.execute('ALTER TABLE cpu_measure_filter ADD COLUMN rowid')
            db.execute('UPDATE cpu_measure_filter SET rowid=100-id')
        elif layout=='measure_rowid':
            db.execute('ALTER TABLE measure ADD COLUMN rowid')
            db.execute('UPDATE measure SET rowid=100-filter_id')
    with TraceStreamerIndex(database,[(120,130)]) as index:
        with monkeypatch.context() as guard:
            guard.setattr(index,'_supply_query',lambda query,values=():query)
            expected_events=list(index.iter_resource_events(['cpu_frequency','cpu_frequency_limits']))
            expected_supply=index.supply_context()
            expected_facts=compact_snapshot(index,windows=index.windows)
        index._supply_columns.clear()
        assert list(index.iter_resource_events(['cpu_frequency','cpu_frequency_limits']))==expected_events
        assert index.supply_context()==expected_supply
        assert compact_snapshot(index,windows=index.windows)==expected_facts
        if layout=='ordinary':assert any('NOT INDEXED' in query for query in index._supply_queries.values())
        elif layout in ('measure_index','filter_index','rowid_column','measure_rowid','without_rowid'):
            assert not any('NOT INDEXED' in query for query in index._supply_queries.values())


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


@pytest.mark.parametrize('failure',['execution','discovery'])
def test_shared_loader_falls_back_to_native_only_for_official_failure(database,tmp_path,monkeypatch,failure):
    import perfsage.trace_streamer as module
    from perfsage.vnext import engine
    monkeypatch.setattr(module,'executable',lambda config:tmp_path/'tool')
    def broken(*args,**kwargs):raise module.TraceStreamerError('official failed')
    monkeypatch.setattr(module,'prepare',broken if failure=='execution' else lambda *a,**k:database)
    if failure=='discovery':
        def invalid(*args,**kwargs):raise ValueError('invalid schema')
        monkeypatch.setattr(module,'discovery',invalid)
    calls=[]
    def native(path,digest,limits,**kwargs):
        calls.append((path,digest,limits));return {'extractor_backend':'native','event_count':10}
    monkeypatch.setattr(engine,'snapshot',native)
    source={'format':'openharmony_sys','path':str(database),'sha256':'fixture'}
    raw=engine.load_trace_snapshot(source,tmp_path/'cache.sqlite',{'max_events':100,'trace_streamer':{'enabled':True}})
    assert raw['extractor_backend']=='native' and len(calls)==1
    assert calls[0][1]=='fixture' and calls[0][2]['max_events']==100
    assert 'trace_streamer' not in calls[0][2]


def test_official_event_budget_is_not_bypassed_by_native(database,tmp_path,monkeypatch):
    import perfsage.trace_streamer as module
    from perfsage.vnext import engine
    monkeypatch.setattr(module,'executable',lambda config:tmp_path/'tool')
    monkeypatch.setattr(module,'prepare',lambda *a,**k:database)
    monkeypatch.setattr(engine,'snapshot',lambda *a,**k:pytest.fail('budget bypass'))
    with pytest.raises(ValueError,match='event budget'):
        engine.load_trace_snapshot({'format':'openharmony_sys','path':str(database),'sha256':'fixture'},tmp_path/'cache.sqlite',{'max_events':1})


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


def test_startup_projection_reports_official_backend(database,tmp_path,monkeypatch):
    from types import SimpleNamespace
    from perfsage import startup_pipeline as pipeline
    raw=discovery(database)
    source=dict(status='observed',format='openharmony_sys',sha256='fixture')
    monkeypatch.setattr(pipeline,'scan',lambda *a,**k:[SimpleNamespace(to_dict=lambda:source)])
    class Cache:
        def __init__(self,*a,**k):pass
        def run(self,*a,**k):return SimpleNamespace(value=raw,cache_hit=False)
    monkeypatch.setattr(pipeline,'StageCache',Cache)
    facts,_=pipeline._parse_cached(database,tmp_path/'cache',[(.1,.2)])
    assert facts['vnext_backends']['extractor']=='official_trace_streamer'
    assert facts['thread_process_ids'][500]==400
