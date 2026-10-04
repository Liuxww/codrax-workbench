from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import zipfile
import pytest
import perfsage.native_trace as native_trace
from perfsage.native_trace import (TextTraceSession,TraceSessionPool,NativeThreadTraceProvider,
    TraceExtractionError,native_scheduler_facts,build_compact_trace_index,
    discover_trace_lexer_library,ensure_compact_trace_index)
from perfsage.synthetic_trace import write_trace


def line(t,event,body,tid=10,cpu=0):
    return f'main-{tid} ( 100) [{cpu:03}] .... {t}: {event}: {body}\n'


def switch(t,prev,nxt,state='S'):
    return line(t,'sched_switch',f'prev_pid={prev} prev_state={state} ==> next_pid={nxt}')


def sample(tmp_path):
    path=tmp_path/'sample.trace'
    path.write_text(switch('1.000000',20,10,'R')+line('1.001000','tracing_mark_write','B|100|waitForWork')+
        switch('1.002000',10,20)+line('1.006000','sched_wakeup','pid=10 success=1',tid=20)+
        switch('1.007000',20,10,'R')+line('1.009000','tracing_mark_write','E|100')+
        switch('1.010000',10,20),encoding='utf-8')
    return path


@pytest.mark.skipif(discover_trace_lexer_library() is None,reason='native library unavailable')
def test_compact_index_preserves_scheduler_and_nested_markers(tmp_path):
    path=tmp_path/'compact.trace'
    path.write_text(
        line('0.999000','cpu_frequency','state=1800000 cpu_id=0',tid=20)+
        line('1.000000','sched_switch',
             'prev_pid=20 prev_prio=-2 prev_state=R ==> next_pid=10 next_prio=80',tid=20)+
        line('1.001000','print','B|10|outer',tid=10)+
        line('1.002000','print','B|10|inner',tid=10)+
        line('1.003000','print','E|10',tid=10)+
        line('1.004000','print','E|10',tid=10)+
        line('1.005000','sched_switch',
             'prev_pid=10 prev_prio=80 prev_state=S ==> next_pid=20 next_prio=-2',tid=10),
        encoding='utf-8')
    with build_compact_trace_index(path,tmp_path/'compact.psidx') as index:
        assert index.metadata['quality_issues']==0
        assert index.states(10)==[[1_000_000_000,1_005_000_000,'running',2,7,0]]
        outer,inner=index.functions(10)
        assert outer['function_name']=='outer' and inner['function_name']=='inner'
        assert inner['parent_id']==outer['id']
        assert index.thread_names()['10']=='main'
        assert index.thread_process_ids()['10']==100
        assert index.thread_process_ids()['20']==100
        assert index.resource_events({'cpu_frequency'})==[dict(timestamp_ns=999_000_000,
            emitter_tid=20,cpu=0,event='cpu_frequency',body='state=1800000 cpu_id=0',source_line=1)]


@pytest.mark.skipif(discover_trace_lexer_library() is None,reason='native library unavailable')
def test_compact_index_rejects_different_source_size(tmp_path):
    path=sample(tmp_path);index_path=tmp_path/'sample.psidx'
    index=build_compact_trace_index(path,index_path);index.close()
    path.write_text(path.read_text(encoding='utf-8')+'# changed\n',encoding='utf-8')
    with pytest.raises(TraceExtractionError,match='source size'):
        native_trace.CompactTraceIndex(index_path,source_path=path)


@pytest.mark.skipif(discover_trace_lexer_library() is None,reason='native library unavailable')
def test_compact_index_manager_reuses_one_content_version_key(tmp_path):
    path=sample(tmp_path);cache=tmp_path/'indices'
    with ensure_compact_trace_index(path,cache) as first:first_path=first.path
    with ensure_compact_trace_index(path,cache) as second:
        assert second.path==first_path and second.metadata['parsed_events']==7
    assert len(list(cache.glob('*.psidx')))==1
    path.write_text(path.read_text(encoding='utf-8')+'# new content\n',encoding='utf-8')
    with ensure_compact_trace_index(path,cache) as changed:assert changed.path!=first_path
    assert len(list(cache.glob('*.psidx')))==2


@pytest.mark.skipif(discover_trace_lexer_library() is None,reason='native library unavailable')
def test_compact_snapshot_matches_reference_root_cause_facts(tmp_path):
    from perfsage.trace_pipeline_vnext import compact_snapshot,snapshot,file_digest
    source=Path(__file__).parent/'fixtures'/'donghu_root_cause_branches'/'d_lock.ftrace'
    reference=snapshot(source,file_digest(source),{'lexer_backend':'python'})
    with build_compact_trace_index(source,tmp_path/'facts.psidx') as index:
        compact=compact_snapshot(index)
    assert {key:[tuple(row) for row in rows] for key,rows in compact['states'].items()}=={
        key:[tuple(row) for row in rows] for key,rows in reference['states'].items()}
    for key in ('functions','wakes','priorities','cpu_frequencies','cpu_frequency_limits',
                'blocked_reasons','binder_events','io_intervals','filemap_events',
                'interrupt_intervals','cpu_idle_intervals'):
        assert compact[key]==reference[key],key


@pytest.mark.skipif(discover_trace_lexer_library() is None,reason='native library unavailable')
def test_compact_discovery_lazily_hydrates_only_query_windows(tmp_path):
    from perfsage.trace_pipeline_vnext import (compact_discovery_snapshot,query_snapshot,
        snapshot,file_digest)
    source=Path(__file__).parent/'fixtures'/'donghu_root_cause_branches'/'d_lock.ftrace'
    reference=snapshot(source,file_digest(source),{'lexer_backend':'python'})
    with build_compact_trace_index(source,tmp_path/'lazy.psidx') as index:
        discovery=compact_discovery_snapshot(index)
    assert discovery['states']=={} and discovery['_compact_hydrated'] is False
    summary=discovery['aggregate_facts']
    assert summary['thread_states']
    assert any(row['running_time_ms']>0 for row in summary['thread_states'])
    assert isinstance(summary['resource_event_counts'],dict)
    query=dict(thread_id=17267,start_time_us=13765791708,end_time_us=13765912708)
    assert query_snapshot(discovery,[query],'python')==query_snapshot(reference,[query],'python')


@pytest.mark.skipif(discover_trace_lexer_library() is None,reason='native library unavailable')
def test_compact_query_batch_preserves_individual_window_facts(tmp_path):
    from perfsage.trace_pipeline_vnext import compact_discovery_snapshot,query_snapshot
    source=Path(__file__).parent/'fixtures'/'donghu_root_cause_branches'/'d_lock.ftrace'
    with build_compact_trace_index(source,tmp_path/'batch.psidx') as index:
        discovery=compact_discovery_snapshot(index)
    queries=[dict(thread_id=17267,start_time_us=13765791708,end_time_us=13765851708,
                  analysis_depth='shallow'),
             dict(thread_id=17267,start_time_us=13765851708,end_time_us=13765912708,
                  analysis_depth='shallow')]
    batched=query_snapshot(discovery,queries,'python')
    separate=[query_snapshot(discovery,[query],'python')[0] for query in queries]
    for actual,expected in zip(batched,separate):
        assert actual['states_ns']==expected['states_ns']
        assert actual['unknown_ns']==expected['unknown_ns']
        assert [(row['name'],row['start_ns'],row['end_ns']) for row in actual['functions']]==[
            (row['name'],row['start_ns'],row['end_ns']) for row in expected['functions']]


@pytest.mark.skipif(discover_trace_lexer_library() is None,reason='native library unavailable')
def test_native_function_catalog_and_policy_selection_match_reference_scan(tmp_path):
    from perfsage.trace_pipeline_vnext import is_frame_like_span
    source=Path(__file__).parent/'fixtures'/'donghu_root_cause_branches'/'d_lock.ftrace'
    with build_compact_trace_index(source,tmp_path/'catalog.psidx') as index:
        expected=[row for row in index.iter_functions() if is_frame_like_span(row['function_name'])]
        catalog=index.function_catalog()
        offsets=[row['name_offset'] for row in catalog if is_frame_like_span(row['name'])]
        actual=index.select_functions(offsets)
        assert [(row['id'],row['function_name'],row['start_ns'],row['end_ns']) for row in actual]==[
            (row['id'],row['function_name'],row['start_ns'],row['end_ns']) for row in expected]
        assert sum(row['count'] for row in catalog)==index.function_count


@pytest.mark.skipif(discover_trace_lexer_library() is None,reason='native library unavailable')
def test_native_function_selection_has_bounded_longest_fallback(tmp_path):
    source=Path(__file__).parent/'fixtures'/'donghu_root_cause_branches'/'d_lock.ftrace'
    with build_compact_trace_index(source,tmp_path/'fallback.psidx') as index:
        expected=sorted(index.iter_functions(),key=lambda row:(
            -(row['end_ns']-row['start_ns']),row['id']))[:3]
        actual=index.select_functions([],fallback_limit=3)
        assert sorted(row['id'] for row in actual)==sorted(row['id'] for row in expected)


def test_function_candidate_policy_is_python_owned_and_extensible():
    from perfsage.trace_pipeline_vnext import select_function_catalog
    catalog=[{'name_offset':1,'name':'Choreographer#doFrame'},
             {'name_offset':2,'name':'ApplicationColdStart'},
             {'name_offset':3,'name':'UnrelatedWork'}]
    startup={'semantic_version':'android-startup-names/1','match':'contains_any',
             'tokens':['coldstart','bindapplication']}
    assert select_function_catalog(catalog,startup)==[2]


def test_present_fence_events_are_opt_in_and_preserve_typed_identity(tmp_path):
    path=tmp_path/'present.trace'
    path.write_text(
        line('1.000000','display_present_signal',
             'display_id=internal layer_id=launcher active_sequence=anim-1 slot_index=10 refresh_hz=60 virtual_display=0')+
        line('1.033333','display_present_signal',
             'display_id=internal layer_id=launcher active_sequence=anim-1 slot_index=12 refresh_hz=60 virtual_display=0'),
        encoding='utf-8')
    assert TextTraceSession(path,lexer_backend='python').present_signals==[]
    session=TextTraceSession(path,lexer_backend='python',present_fence_adapter={
        'event_names':['display_present_signal']})
    assert len(session.present_signals)==2
    first=session.present_signals[0]
    assert first['fence_kind']=='present' and first['display_id']=='internal'
    assert first['layer_id']=='launcher' and first['sequence_id']=='anim-1'
    assert first['slot_index']==10 and first['refresh_hz']==60
    assert first['evidence_ref']['source_line']==1


def test_present_fence_adapter_does_not_guess_similarly_named_events(tmp_path):
    path=tmp_path/'fences.trace'
    path.write_text(line('1.000000','gpu_fence_signal','display_id=internal active_sequence=a slot_index=1')+
                    line('1.010000','release_fence_signal','display_id=internal active_sequence=a slot_index=2'),
                    encoding='utf-8')
    session=TextTraceSession(path,lexer_backend='python',present_fence_adapter={
        'event_names':['display_present_signal']})
    assert session.present_signals==[]


def test_systrace_html_adapter_preserves_text_semantics(tmp_path):
    plain=sample(tmp_path);payload=plain.read_bytes()
    html=tmp_path/'sample.html'
    html.write_bytes(b'<!doctype html><html><script>viewer()</script>'
        b'<script type="application/text" class="trace-data">\n'+payload+
        b'</script></html>')
    direct=TextTraceSession(plain,lexer_backend='python')
    adapted=TextTraceSession(html,lexer_backend='python')
    assert adapted.source_format=='html_systrace'
    assert adapted.event_count==direct.event_count
    assert adapted.query_thread(10,1001000,1009000)['state_totals_ms']==\
           direct.query_thread(10,1001000,1009000)['state_totals_ms']


def test_systrace_html_adapter_ignores_viewer_trace_data_script(tmp_path):
    plain=sample(tmp_path);payload=plain.read_bytes()
    html=tmp_path/'legacy-aosp.html'
    html.write_bytes(
        b'<!doctype html><html>'
        b'<script class="trace-data">const token="sched_switch:";'+b'x'*70000+b'</script>'
        b'<script type="application/text" class="trace-data">\n'+payload+
        b'</script></html>')
    direct=TextTraceSession(plain,lexer_backend='python')
    adapted=TextTraceSession(html,lexer_backend='python')
    assert adapted.source_format=='html_systrace'
    assert adapted.event_count==direct.event_count
    assert adapted.query_thread(10,1001000,1009000)['state_totals_ms']==\
           direct.query_thread(10,1001000,1009000)['state_totals_ms']


def test_arbitrary_html_is_not_interpreted_as_trace(tmp_path):
    path=tmp_path/'page.html'
    path.write_text('<html><script>const text="sched_switch:";</script></html>',encoding='utf-8')
    with pytest.raises(TraceExtractionError,match='trace-data'):
        TextTraceSession(path,lexer_backend='python')


def test_zip_uncompressed_payload_budget_is_enforced(tmp_path):
    archive=tmp_path/'oversized.zip'
    payload=(switch('1.000000',20,10,'R')+'# padding\n'*200).encode('utf-8')
    with zipfile.ZipFile(str(archive),'w',zipfile.ZIP_DEFLATED) as output:
        output.writestr('large.trace',payload)
    assert archive.stat().st_size<300
    with pytest.raises(TraceExtractionError,match='budget'):
        TextTraceSession(archive,max_bytes=300,lexer_backend='python')


def test_zip_present_event_mapping_uses_declared_event_name(tmp_path):
    archive=tmp_path/'present.zip'
    payload=line('1.000000','display_present_signal',
        'display_id=internal active_sequence=one slot_index=1 refresh_hz=60').encode('utf-8')
    with zipfile.ZipFile(str(archive),'w',zipfile.ZIP_DEFLATED) as output:
        output.writestr('present.trace',payload)
    session=TextTraceSession(archive,lexer_backend='python',present_fence_adapter={
        'event_names':['display_present_signal']})
    assert session.source_format=='zip_text_ftrace'
    assert len(session.present_signals)==1


@pytest.mark.skipif(not (os.environ.get('PERFSAGE_NATIVE_LIBRARY') or os.environ.get('PERFSAGE_INTERVAL_LIBRARY')),
                    reason='native trace lexer library not configured')
def test_cpp_lexer_preserves_python_trace_semantics(tmp_path):
    path=sample(tmp_path)
    python=TextTraceSession(path,lexer_backend='python')
    native=TextTraceSession(path,lexer_backend='cpp')
    assert python.lexer_backend=='python' and native.lexer_backend=='cpp'
    assert native.event_count==python.event_count
    assert native.quality==python.quality
    python_result=python.query_thread(10,1001000,1009000)
    native_result=native.query_thread(10,1001000,1009000)
    python_source=python_result.pop('source')
    native_source=native_result.pop('source')
    assert native_result==python_result
    assert python_source['lexer_backend']=='python'
    assert python_source['scheduler_backend']=='python'
    assert python_source['marker_backend']=='python'
    assert native_source['lexer_backend']=='cpp'
    assert native_source['scheduler_backend']=='cpp'
    assert native_source['marker_backend']=='cpp'
    assert native.query_wakeup_chain(10,1001000,1009000)==python.query_wakeup_chain(10,1001000,1009000)


@pytest.mark.skipif(not (os.environ.get('PERFSAGE_NATIVE_LIBRARY') or os.environ.get('PERFSAGE_INTERVAL_LIBRARY')),
                    reason='native trace lexer library not configured')
def test_cpp_scan_returns_scheduler_columns_without_python_tokenization(tmp_path,monkeypatch):
    path=sample(tmp_path)
    original=native_trace.parsed_fields
    def reject_scheduler(body):
        if 'prev_pid=' in body or body.startswith('pid='):
            raise AssertionError('scheduler body was tokenized again in Python')
        return original(body)
    monkeypatch.setattr(native_trace,'parsed_fields',reject_scheduler)
    result=TextTraceSession(path,lexer_backend='cpp').query_thread(10,1001000,1009000)
    assert result['state_totals_ms']==dict(running=3,runnable=1,sleep=4,d=0,io=0)


@pytest.mark.skipif(not (os.environ.get('PERFSAGE_NATIVE_LIBRARY') or os.environ.get('PERFSAGE_INTERVAL_LIBRARY')),
                    reason='native trace lexer library not configured')
def test_cpp_scheduler_batch_matches_python_state_and_wait_edges(tmp_path):
    path=sample(tmp_path);python=TextTraceSession(path,lexer_backend='python')
    native=native_scheduler_facts(path.read_bytes())
    assert native['status']=='observed'
    assert native['states']=={tid:index.rows for tid,index in python.states.items()}
    for tid,rows in python.wakes.items():
        assert [{k:r.get(k) for k in ('timestamp_ns','waker_tid','wakee_tid','source_line','exited_state','wait_start_ns','wait_start_line')}
                for r in native['wakes'][tid]]==[
               {k:r.get(k) for k in ('timestamp_ns','waker_tid','wakee_tid','source_line','exited_state','wait_start_ns','wait_start_line')}
               for r in rows]


@pytest.mark.skipif(not (os.environ.get('PERFSAGE_NATIVE_LIBRARY') or os.environ.get('PERFSAGE_INTERVAL_LIBRARY')),
                    reason='native trace lexer library not configured')
def test_cpp_scheduler_batch_refuses_damaged_continuity(tmp_path):
    path=sample(tmp_path)
    path.write_text(path.read_text().replace('main-10 ( 100) [000] .... 1.002000',
        'corrupted line\nmain-10 ( 100) [000] .... 1.002000'))
    assert native_scheduler_facts(path.read_bytes())['status']=='fallback'
    session=TextTraceSession(path,lexer_backend='cpp')
    result=session.query_thread(10,1001000,1009000)
    assert session.lexer_backend=='cpp'
    assert session.scheduler_backend=='python'
    assert result['source']['lexer_backend']=='cpp'
    assert result['source']['scheduler_backend']=='python'
    assert result['source']['marker_backend']=='python'
    assert result['quality']['status']=='partial'


@pytest.mark.skipif(not (os.environ.get('PERFSAGE_NATIVE_LIBRARY') or os.environ.get('PERFSAGE_INTERVAL_LIBRARY')),
                    reason='native trace lexer library not configured')
@pytest.mark.parametrize('scenario',['running','runnable','sleep','d','nested'])
def test_cpp_scheduler_batch_matches_synthetic_corpus(tmp_path,scenario):
    path=tmp_path/(scenario+'.trace');write_trace(path,20,scenario,'target')
    python=TextTraceSession(path,lexer_backend='python');native=native_scheduler_facts(path.read_bytes())
    assert native['status']=='observed'
    assert native['states']=={tid:index.rows for tid,index in python.states.items()}
    assert {tid:len(rows) for tid,rows in native['wakes'].items()}=={tid:len(rows) for tid,rows in python.wakes.items()}


def test_exact_function_states_and_waker_are_independent_facts(tmp_path):
    session=TextTraceSession(sample(tmp_path))
    result=session.query_thread(10,1001000,1009000)
    node,=result['function_trees']
    assert node['function_name']=='waitForWork' and node['duration_us']==8000
    assert node['running_time_ms']==3 and node['sleep_time_ms']==4 and node['runnable_time_ms']==1
    assert node['io_wait_time_ms']==0  # Complete coverage proves no IO-labelled interval.
    assert result['coverage']['complete']
    event,=result['wakeup_events']
    assert event['waker_tid']==20 and event['wakee_tid']==10 and event['exited_state']=='sleep'
    assert event['causal_claim'] is False and 'wakeup_trees' not in result
    assert node['source_lines']==[2,6]


def test_prefix_totals_clip_and_do_not_extrapolate_eof(tmp_path):
    session=TextTraceSession(sample(tmp_path))
    result=session.query_thread(10,1003000,1008000)
    assert result['state_totals_ms']==dict(running=1,runnable=1,sleep=3,d=0,io=0)
    assert sum(r['duration_us'] for r in result['scheduler_slices'])==5000
    assert session.query_thread(10,1010000,1020000)['coverage']['unknown_state_ms']==10
    assert session.query_thread(999,1000000,1001000)['function_trees']==[]


def test_malformed_gap_does_not_become_sleep_or_running(tmp_path):
    path=sample(tmp_path)
    path.write_text(path.read_text().replace('main-10 ( 100) [000] .... 1.002000',
        'corrupted line\nmain-10 ( 100) [000] .... 1.002000'))
    session=TextTraceSession(path)
    result=session.query_thread(10,1001000,1009000)
    assert result['quality']['status']=='partial'
    assert result['function_trees']==[]  # unmatched marker cannot cross corruption
    assert result['coverage']['unknown_state_ms']>0


def test_failed_and_duplicate_wakeup_do_not_reset_runnable(tmp_path):
    path=sample(tmp_path)
    text=path.read_text().replace(switch('1.007000',20,10,'R'),
        line('1.006100','sched_wakeup','pid=10 success=0',tid=20)+
        line('1.006500','sched_wakeup','pid=10 success=1',tid=20)+switch('1.007000',20,10,'R'))
    path.write_text(text)
    result=TextTraceSession(path).query_thread(10,1001000,1009000)
    assert result['function_trees'][0]['runnable_time_ms']==1
    assert len(result['wakeup_events'])==2


def test_sched_wakeup_new_uses_the_same_strict_typed_fields(tmp_path):
    path=sample(tmp_path)
    path.write_text(path.read_text().replace('sched_wakeup: pid=10 success=1',
                                             'sched_wakeup_new: pid=10 success=1'))
    result=TextTraceSession(path).query_thread(10,1001000,1009000)
    assert result['function_trees'][0]['runnable_time_ms']==1
    assert result['wakeup_events'][0]['wakee_tid']==10


def test_sched_waking_is_a_strict_runnable_transition_and_source_edge(tmp_path):
    path=sample(tmp_path)
    path.write_text(path.read_text().replace('sched_wakeup: pid=10 success=1',
                                             'sched_waking: pid=10'))
    session=TextTraceSession(path)
    result=session.query_thread(10,1001000,1009000)
    assert result['function_trees'][0]['runnable_time_ms']==1
    assert result['wakeup_events'][0]['event_kind']=='sched_waking'
    graph=session.query_wakeup_chain(10,1001000,1009000)
    assert graph['edges'][0]['waker_tid']==20 and graph['edges'][0]['wakee_tid']==10


def test_does_not_invent_states_before_first_switch(tmp_path):
    path=sample(tmp_path)
    path.write_text(''.join(path.read_text().splitlines(True)[1:]))
    node=TextTraceSession(path).query_thread(10,1001000,1009000)['function_trees'][0]
    assert 'running_time_ms' not in node
    assert node['state_coverage']['unknown_ms']==1
    assert node['observed_state_lower_bounds_ms']['sleep']==4


def test_pool_reuses_parallel_load_and_invalidates_changed_source(tmp_path):
    path=sample(tmp_path); pool=TraceSessionPool()
    with ThreadPoolExecutor(4) as workers:
        sessions=list(workers.map(lambda _:pool.open(path),range(8)))
    assert all(s is sessions[0] for s in sessions)
    path.write_text(path.read_text()+'# changed\n')
    assert pool.open(path) is not sessions[0] and len(pool.sessions)==1


def test_provider_batch_uses_one_native_session_and_preserves_sides(tmp_path):
    path=sample(tmp_path)
    provider=NativeThreadTraceProvider(object(),{('target','trace'):path})
    intervals=[dict(thread_id=10,start_time_us=1001000,end_time_us=1009000),
               dict(thread_id=20,start_time_us=1002000,end_time_us=1007000)]
    results=provider.extract_thread_interval_facts_batch(side='target',trace_id='trace',intervals=intervals)
    assert len(results)==2 and len(provider.pool.sessions)==1
    assert results[0]['trace_id']=='trace'
    with pytest.raises(KeyError):
        provider.extract_thread_interval_facts_batch(side='baseline',trace_id='trace',intervals=intervals)
    from perfsage.provider_v2 import ProviderSession
    checked=ProviderSession._validate_thread(results[0],'trace',intervals[0])
    assert checked['function_trees'][0]['sleep_time_ms']==4


def test_budgets_and_unsupported_input_fail_explicitly(tmp_path):
    path=sample(tmp_path)
    for limit in ({'max_bytes':10},{'max_events':1},{'max_line_bytes':10}):
        with pytest.raises(TraceExtractionError): TextTraceSession(path,**limit)
    path.write_bytes(b'\x00\x01binary')
    with pytest.raises(TraceExtractionError): TextTraceSession(path)


def test_block_io_pairs_only_unique_issue_complete_and_ignores_insert(tmp_path):
    path=tmp_path/'io.trace'
    path.write_text(
        line('1.000000','block_rq_insert','dev=8,0 sector=40 nr_sector=8')+
        line('1.001000','block_rq_issue','dev=8,0 sector=40 nr_sector=8')+
        line('1.003000','block_rq_complete','dev=8,0 sector=40 nr_sector=8'),encoding='utf-8')
    session=TextTraceSession(path)
    assert len(session.io_intervals)==1
    assert session.io_intervals[0]['start_ns']==1001000000
    assert session.io_intervals[0]['relation_kind']=='typed_block_issue_complete'


def test_interrupt_pairing_is_scoped_by_family_cpu_and_vector(tmp_path):
    path=tmp_path/'interrupt.trace'
    path.write_text(
        line('1.000000','irq_handler_entry','irq=7 name=gpu',cpu=0)+
        line('1.001000','irq_handler_entry','irq=7 name=gpu',cpu=1)+
        line('1.002000','irq_handler_exit','irq=7 ret=handled',cpu=0)+
        line('1.003000','softirq_entry','vec=3 [action=NET_RX]',cpu=0)+
        line('1.005000','softirq_exit','vec=3 [action=NET_RX]',cpu=0)+
        line('1.006000','irq_handler_exit','irq=7 ret=handled',cpu=1),encoding='utf-8')
    session=TextTraceSession(path)
    assert [(row['family'],row['cpu'],row['vector']) for row in session.interrupt_intervals]==[
        ('irq',0,7),('irq',1,7),('softirq',0,3)]
    assert [row['end_ns']-row['start_ns'] for row in session.interrupt_intervals]==[
        2_000_000,5_000_000,2_000_000]


def test_unmatched_interrupt_endpoint_is_quality_loss_not_fabricated_interval(tmp_path):
    path=tmp_path/'interrupt-damaged.trace'
    path.write_text(line('1.000000','irq_handler_exit','irq=9 ret=handled'),encoding='utf-8')
    session=TextTraceSession(path)
    assert session.interrupt_intervals==[]
    assert any(row['reason']=='irq_handler_exit_without_matching_entry' for row in session.quality)


def test_cpu_frequency_limits_keep_typed_per_cpu_points(tmp_path):
    path=tmp_path/'limits.trace'
    path.write_text(
        line('1.000000','cpu_frequency_limits','min=300000 max=1500000 cpu_id=0')+
        line('1.100000','cpu_frequency_limits','min=400000 max=1800000 cpu_id=1',cpu=1),encoding='utf-8')
    session=TextTraceSession(path)
    assert session.cpu_frequency_limits[0][0][1:3]==(300000,1500000)
    assert session.cpu_frequency_limits[1][0][1:3]==(400000,1800000)


def test_async_markers_pair_only_by_pid_name_and_cookie(tmp_path):
    path=tmp_path/'async.trace'
    path.write_text(
        line('1.000000','tracing_mark_write','S|100|launch|cookie-a',tid=10)+
        line('1.001000','tracing_mark_write','S|100|launch|cookie-b',tid=10)+
        line('1.003000','tracing_mark_write','F|100|launch|cookie-b',tid=20)+
        line('1.005000','tracing_mark_write','F|100|launch|cookie-a',tid=30),encoding='utf-8')
    session=TextTraceSession(path)
    roots=session.spans[10]
    assert [(row['cookie'],row['finish_tid']) for row in roots]==[('cookie-a',30),('cookie-b',20)]
    assert all(row['async_marker'] for row in roots)


def test_duplicate_async_identity_is_not_arbitrarily_paired(tmp_path):
    path=tmp_path/'async-ambiguous.trace'
    path.write_text(
        line('1.000000','tracing_mark_write','S|100|launch|same',tid=10)+
        line('1.001000','tracing_mark_write','S|100|launch|same',tid=20)+
        line('1.003000','tracing_mark_write','F|100|launch|same',tid=30),encoding='utf-8')
    session=TextTraceSession(path)
    assert not session.spans
    assert any(row['reason']=='async_marker_end_without_unique_begin' for row in session.quality)


def test_block_io_ambiguous_identity_does_not_invent_fifo_pair(tmp_path):
    path=tmp_path/'io.trace'
    path.write_text(
        line('1.000000','block_rq_issue','dev=8,0 sector=40 nr_sector=8')+
        line('1.001000','block_rq_issue','dev=8,0 sector=40 nr_sector=8')+
        line('1.003000','block_rq_complete','dev=8,0 sector=40 nr_sector=8'),encoding='utf-8')
    session=TextTraceSession(path)
    assert session.io_intervals==[]
    assert any(row['reason']=='block_rq_complete_ambiguous_pending_identity' for row in session.quality)


def test_regressed_cpu_clock_rejected(tmp_path):
    path=sample(tmp_path)
    path.write_text(path.read_text()+switch('0.900000',10,20))
    with pytest.raises(TraceExtractionError,match='clock regression'): TextTraceSession(path)


def test_wakeup_graph_uses_wait_overlap_and_keeps_causal_uncertainty(tmp_path):
    session=TextTraceSession(sample(tmp_path))
    # Wake event is outside this query, but closes the overlapping wait.
    graph=session.query_wakeup_chain(10,1003000,1004000)
    edge,=graph['edges']
    assert edge['start_time_us']==1003000 and edge['end_time_us']==1004000
    assert edge['wakeup_time_us']==1006000 and edge['source_lines']==[3,4]
    assert edge['waker_tid']==20 and edge['causal_claim'] is False
    assert graph['nodes'][1]['states_ms']['running']==1
    assert session.query_wakeup_chain(10,1003000,1004000,max_nodes=1)['truncated']


def test_missing_wakeup_does_not_invent_sleep_duration(tmp_path,caplog):
    path=sample(tmp_path)
    path.write_text(''.join(row for row in path.read_text().splitlines(True) if 'sched_wakeup' not in row))
    result=TextTraceSession(path).query_thread(10,1001000,1009000)
    node=result['function_trees'][0]
    assert node['state_coverage']['unknown_ms']==5
    assert node['observed_state_lower_bounds_ms']['sleep']==0
    assert 'missing_wakeup_before_switch_in' in caplog.text


def test_repeated_quality_issue_logs_first_location_and_summary(tmp_path,caplog):
    path=tmp_path/'missing-wakeup.trace'
    write_trace(path,5,'missing_wakeup','target')
    session=TextTraceSession(path)
    assert session.quality_issue_count==5
    assert caplog.text.count('status=partial path=')==1
    assert 'status=partial_summary' in caplog.text
    assert 'missing_wakeup_before_switch_in:5' in caplog.text


def test_d_is_not_automatically_io_or_lock(tmp_path):
    path=sample(tmp_path)
    path.write_text(path.read_text().replace('prev_pid=10 prev_state=S','prev_pid=10 prev_state=D'))
    result=TextTraceSession(path).query_thread(10,1001000,1009000)
    node=result['function_trees'][0]
    assert node['uninterruptible_sleep_time_ms']==4
    assert node['io_wait_time_ms']==0 and 'lock_owner' not in node


def test_blocked_reason_splits_io_from_d_by_target_pid(tmp_path):
    path=tmp_path/'d-io.trace'
    path.write_text(
        switch('1.000000',20,10,'R')+
        switch('1.001000',10,20,'D')+
        line('1.001100','sched_blocked_reason','pid=10 io_wait=1 caller=io_schedule_timeout',tid=20)+
        line('1.005000','sched_wakeup','pid=10 success=1',tid=20)+
        switch('1.006000',20,10,'R')+
        switch('1.007000',10,20,'D')+
        line('1.007100','sched_blocked_reason','pid=10 io_wait=0 caller=mutex_lock',tid=20)+
        # A different PID must not relabel thread 10's second D interval.
        line('1.007200','sched_blocked_reason','pid=99 io_wait=1 caller=wrong_pid_io',tid=20)+
        line('1.011000','sched_wakeup','pid=10 success=1',tid=20)+
        switch('1.012000',20,10,'R')+
        switch('1.013000',10,20,'R'),encoding='utf-8')
    session=TextTraceSession(path,lexer_backend='python')
    totals=session.query_thread(10,1000000,1013000)['state_totals_ms']
    assert totals['io']==4 and totals['d']==4
    reasons=session.blocked_reasons[10]
    assert reasons[0]['resolved_wait_state']=='io'
    assert reasons[1]['resolved_wait_state']=='d'
    assert 99 in session.blocked_reasons and 'resolved_wait_state' not in session.blocked_reasons[99][0]


def test_udk_irq_wakeup_relabels_complete_sleep_interval_as_io(tmp_path):
    path=tmp_path/'udk-irq.trace'
    udk_wakeup='udk-irq-12-20 ( 100) [000] .... 1.005000: sched_wakeup: pid=10 success=1\n'
    path.write_text(
        switch('1.000000',20,10,'R')+
        switch('1.001000',10,20,'S')+
        udk_wakeup+
        switch('1.006000',20,10,'R')+
        switch('1.007000',10,20,'R'),encoding='utf-8')
    session=TextTraceSession(path,lexer_backend='python')
    totals=session.query_thread(10,1000000,1007000)['state_totals_ms']
    assert totals['sleep']==0 and totals['io']==4
    event=session.wakes[10][0]
    assert event['exited_state']=='io' and event['io_classification']=='udk_irq_wakeup'


def test_non_udk_irq_wakeup_keeps_sleep_interval(tmp_path):
    session=TextTraceSession(sample(tmp_path),lexer_backend='python')
    totals=session.query_thread(10,1001000,1009000)['state_totals_ms']
    assert totals['sleep']==4 and totals['io']==0


def test_real_field_spellings_parse_iowait_and_hex_inode(tmp_path):
    path=tmp_path/'real-spellings.trace'
    path.write_text(
        switch('1.000000',20,10,'R')+
        switch('1.001000',10,20,'D')+
        line('1.001100','sched_blocked_reason','pid=10 iowait=1 caller=io_schedule_timeout',tid=20)+
        line('1.002000','mm_filemap_add_to_page_cache',
             'dev 260:132 ino 0x259ff page=0xffffff pfn=1 ofs=0')+
        line('1.005000','sched_wakeup','pid=10 success=1',tid=20)+
        switch('1.006000',20,10,'R')+
        switch('1.007000',10,20,'R'),encoding='utf-8')
    session=TextTraceSession(path,lexer_backend='python')
    assert session.query_thread(10,1000000,1007000)['state_totals_ms']['io']==4
    assert session.filemap_events==[{'timestamp_ns':1_002_000_000,'issuer_tid':10,
        'dev':'260:132','ino':int('259ff',16),'ino_text':'0x259ff','source_line':4,
        'event':'mm_filemap_add_to_page_cache'}]


def test_filemap_folio_order_exposes_page_count_but_page_pointer_is_not_size(tmp_path):
    path=tmp_path/'folio-order.trace'
    path.write_text(
        line('1.002000','mm_filemap_add_to_page_cache',
             'dev=8:0 ino=42 page=0xffffff pfn=1 ofs=0 order=2',tid=10),encoding='utf-8')
    event=TextTraceSession(path,lexer_backend='python').filemap_events[0]
    assert event['folio_order']==2 and event['page_count']==4


def test_nested_markers_and_nanosecond_precision(tmp_path):
    path=tmp_path/'nested.trace'
    path.write_text(switch('1.000000000',20,10,'R')+
        line('1.000000001','tracing_mark_write','B|100|outer')+
        line('1.000000002','tracing_mark_write','B|100|inner')+
        line('1.000000003','tracing_mark_write','E')+
        line('1.000000004','tracing_mark_write','E')+switch('1.000001000',10,20))
    node=TextTraceSession(path).query_thread(10,1000000,1000001)['function_trees'][0]
    assert node['running_time_ms']==0.000003
    assert node['children'][0]['running_time_ms']==0.000001


def test_index_totals_match_naive_intersections():
    from random import Random
    from perfsage.native_trace import StateIndex,STATES
    rng=Random(42); rows=[]; cursor=0
    for _ in range(200):
        cursor+=rng.randrange(1,30)
        end=cursor+rng.randrange(1,50)
        rows.append((cursor,end,rng.choice(list(STATES)),1,2)); cursor=end
    index=StateIndex(rows)
    for _ in range(500):
        a=rng.randrange(cursor+100); b=a+rng.randrange(1,500)
        expected={s:sum(max(0,min(b,y)-max(a,x)) for x,y,state,*_ in rows if s==state) for s in STATES}
        assert index.totals(a,b)==expected


def test_recursive_wakeup_sources_and_depth_budget(tmp_path):
    path=tmp_path/'chain.trace'
    path.write_text(switch('1.000000',30,10,'R')+switch('1.001000',10,20)+
        switch('1.002000',20,30)+line('1.003000','sched_wakeup','pid=20',tid=30)+
        switch('1.004000',30,20,'R')+line('1.005000','sched_wakeup','pid=10',tid=20)+
        switch('1.006000',20,10,'R')+switch('1.007000',10,30))
    session=TextTraceSession(path)
    graph=session.query_wakeup_chain(10,1001000,1005000)
    assert [(e['wakee_tid'],e['waker_tid']) for e in graph['edges']]==[(10,20),(20,30)]
    assert not graph['truncated']
    assert session.query_wakeup_chain(10,1001000,1005000,max_depth=1)['truncated']


def test_cpu_idle_requires_typed_entry_and_exit_on_same_cpu(tmp_path):
    path=tmp_path/'idle.trace'
    path.write_text(
        line('1.000000','cpu_idle','state=0 cpu_id=1')+
        line('1.004000','cpu_idle','state=4294967295 cpu_id=1')+
        line('1.005000','cpu_idle','state=-1 cpu_id=2')+
        line('1.006000','cpu_idle','state=1 cpu_id=3'),encoding='utf-8')
    session=TextTraceSession(path)
    assert session.cpu_idle_intervals==[dict(cpu=1,idle_state=0,start_ns=1_000_000_000,
        end_ns=1_004_000_000,entry_line=1,exit_line=2,
        relation_kind='typed_cpu_idle_entry_exit')]
    reasons={row['reason'] for row in session.quality}
    assert 'cpu_idle_exit_without_entry' in reasons
    assert 'unclosed_cpu_idle_endpoints_at_eof' in reasons


def test_thread_lifecycle_records_tid_reuse_instead_of_merging_identity(tmp_path):
    path=tmp_path/'reuse.trace'
    path.write_text(
        line('1.000000','sched_process_fork','parent_pid=20 child_pid=10',tid=20)+
        line('1.003000','sched_process_free','pid=10',tid=20)+
        line('1.005000','sched_wakeup','pid=10 success=1',tid=20),encoding='utf-8')
    session=TextTraceSession(path)
    first,second=session.thread_lifecycles[10]
    assert first['start_authority']=='sched_process_fork' and first['end_ns']==1_003_000_000
    assert second['incarnation']==2 and second['start_ns']==1_005_000_000
