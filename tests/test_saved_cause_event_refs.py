"""Saved mechanism/producer identities must locate the original preview calls."""
from copy import deepcopy

import pytest

from perfsage.vnext.native_preview_projection import mark_raw_preview,preview_window
from test_window_raw_preview_projection import raw_context


def wait_fixture():
    marker=('monitor contention with owner worker (15) at void Loader.load()(Loader.java:2) '
            'waiters=0 blocking from java.lang.ClassLoader android.app.LoadedApk.getClassLoader()(LoadedApk.java:1203)')
    chart=dict(schema='native-frame-trace-window/1',source_id='A',start_ns=0,end_ns=200_000_000,
        duration_ms=200,tracks=[
            dict(kind='slice',thread_key='10',events=[dict(id='function:32',name=marker,
                source_id='A',thread_id=10,start_ms=20,end_ms=90)]),
            dict(kind='state',thread_key='10',events=[
                dict(id='r1',name='Runnable',start_ms=0,end_ms=15),
                dict(id='s1',name='Sleep',start_ms=20,end_ms=80),
                dict(id='r2',name='Runnable',start_ms=95,end_ms=110)]),
            dict(kind='state',thread_key='11',events=[dict(id='other',name='Runnable',start_ms=0,end_ms=110)])])
    finding=dict(source_id='A',thread_id=10,start_ns=10_000_000,end_ns=100_000_000,
        native_frame_work_facts=dict(functions=[dict(id=32,name=marker,thread_id=10,
            start_ns=20_000_000,end_ns=90_000_000)]))
    return chart,finding


def test_java_wait_marks_saved_lock_call_and_delay_marks_only_own_runnable():
    chart,finding=wait_fixture();before=deepcopy((chart,finding))
    lock=dict(mechanism='lock_contention',scheduler_state='sleep',wait_detail=dict(
        caller='LoadedApk.java:1203',intervals=[dict(start_ns=21_000_000,end_ns=80_000_000)]))
    delay=dict(mechanism='cpu_scheduling_delay',scheduler_state='runnable')
    causes=[dict(rank=2,root_cause='LoadedApk.java锁竞争',state_hypothesis=lock),
            dict(rank=3,root_cause='CPU调度延迟',state_hypothesis=delay)]
    marked=mark_raw_preview(chart,finding,{},causes)
    marks={(m['rank'],m['id']):m for m in marked['evidence_events']}
    assert set(marks)=={(2,'function:32'),(3,'r1'),(3,'r2')}
    assert 'ranges' not in marks[(2,'function:32')]
    assert marks[(3,'r1')]['ranges']==[dict(start_ms=10,end_ms=15)]
    assert marks[(3,'r2')]['ranges']==[dict(start_ms=95,end_ms=100)]
    assert not any(c.get('unlocated') for c in marked['evidence_causes'])
    assert marked['tracks']==chart['tracks'] and (chart,finding)==before


@pytest.mark.parametrize('change',['caller','thread','source','boundary','duplicate'])
def test_java_wait_binding_rejects_unrelated_or_ambiguous_saved_calls(change):
    chart,finding=wait_fixture()
    lock=dict(mechanism='lock_contention',scheduler_state='sleep',wait_detail=dict(
        caller='LoadedApk.java:1203',intervals=[dict(start_ns=21_000_000,end_ns=80_000_000)]))
    if change=='caller':lock['wait_detail']['caller']='LoadedApk.java:120'
    if change=='thread':finding['native_frame_work_facts']['functions'][0]['thread_id']=11
    if change=='source':finding['native_frame_work_facts']['functions'][0]['source_id']='B'
    if change=='boundary':lock['wait_detail']['intervals']=[dict(start_ns=90_000_000,end_ns=100_000_000)]
    if change=='duplicate':chart['tracks'][0]['events']*=2
    marked=mark_raw_preview(chart,finding,{},[dict(rank=2,root_cause='lock',state_hypothesis=lock)])
    assert not marked.get('evidence_events') and marked['evidence_causes'][0]['unlocated']


@pytest.mark.parametrize('change',[None,'source','thread','duplicate','namespace','noncanonical'])
def test_original_native_function_ids_bind_only_saved_store_indices(change):
    event=dict(id='function:8',name='measure',source_id='A',thread_id=10,start_ms=2,end_ms=10)
    other=dict(event,id='function:9',start_ms=11,end_ms=12)
    if change=='source':event['source_id']='B'
    if change=='thread':event['thread_id']=11
    if change=='namespace':event['refkind']='sqlite_row_id'
    if change=='noncanonical':event['id']='function:08'
    chart=dict(schema='native-frame-trace-window/1',source_id='A',start_ns=0,duration_ms=20,
        tracks=[dict(kind='slice',thread_key='10',events=[event,other]+([deepcopy(event)] if change=='duplicate' else []))])
    finding=dict(source_id='A',thread_id=10,result=dict(functions=[dict(name='measure',source_call_ids=[8])]),
                 native_frame_work_facts=dict(functions=[dict(name='measure',thread_id=10,id=9)]))
    hypothesis=dict(status='supported',mechanism='function_load',function='measure')
    cause=dict(rank=2,root_cause='measure load',state_hypothesis=hypothesis)
    before=deepcopy((chart,finding))
    marked=mark_raw_preview(chart,finding,hypothesis,[cause])
    assert [m['id'] for m in marked.get('evidence_events',[])]==(['function:8'] if change is None else [])
    assert marked['tracks']==chart['tracks'] and (chart,finding)==before


def mechanism(refkind='thread_function_index'):
    chart=preview_window(raw_context(refkind))
    ref=dict(schema='native-work-function-ref/1',field='native_frame_work_facts.functions',
             source_id='A',thread_id=10,id=8)
    cause=dict(rank=3,root_cause='view inflation',root_cause_id='android_rv_create',
        trace_markers=[dict(source_id='A',thread_id=10,start_ns=102000000,end_ns=110000000,
                            source_function_ref=ref)])
    finding=dict(source_id='A',thread_id=10,result=dict(functions=[dict(name='measure',source_call_ids=[8])]))
    return chart,finding,cause


@pytest.mark.parametrize('refkind',['thread_function_index','sqlite_row_id'])
def test_native_work_reference_is_store_index_not_sqlite_row_id(refkind):
    chart,finding,cause=mechanism(refkind);before=deepcopy((chart,finding,cause))
    marked=mark_raw_preview(chart,finding,{},[cause])
    assert [(m['rank'],m['id']) for m in marked['evidence_events']]==[
        (3,'function:10:9002' if refkind=='sqlite_row_id' else 'function:10:8')]
    assert not marked['evidence_causes'][0].get('unlocated')
    assert marked['tracks']==chart['tracks'] and (chart,finding,cause)==before


@pytest.mark.parametrize('field,value',[('source_id','B'),('thread_id',11),('id',9002),
    ('field','other.functions'),('schema','unknown/1')])
def test_invalid_native_reference_cannot_fall_back_to_matching_name(field,value):
    chart,finding,cause=mechanism();cause['primary_function']='measure'
    cause['trace_markers'][0]['source_function_ref'][field]=value
    marked=mark_raw_preview(chart,finding,{},[cause])
    assert not marked.get('evidence_events') and marked['evidence_causes'][0]['unlocated']


@pytest.mark.parametrize('sql',[False,True])
def test_work_reference_checks_recorded_lines_and_sql_namespace(sql):
    chart,finding,cause=mechanism('sqlite_row_id' if sql else 'thread_function_index')
    first,event=chart['tracks'][0]['events']
    ref=cause['trace_markers'][0]['source_function_ref']
    if sql:
        # Row 9002 and position 9002 refer to different calls.
        first['source_call_index']=9002
        ref.update(id=9002,source_lines=[9002,9002])
    else:
        event.update(source_line=17,source_end_line=19)
        ref.update(source_lines=[17,19])
    assert [m['id'] for m in mark_raw_preview(chart,finding,{},[cause])['evidence_events']]==[event['id']]
    if sql:ref['id']=8
    else:ref['source_lines'][1]=20
    marked=mark_raw_preview(chart,finding,{},[cause])
    assert not marked.get('evidence_events') and marked['evidence_causes'][0]['unlocated']


def test_ambiguous_saved_index_is_not_an_individual_call():
    chart,finding,cause=mechanism()
    chart['tracks'][0]['events'].append(deepcopy(chart['tracks'][0]['events'][1]))
    marked=mark_raw_preview(chart,finding,{},[cause])
    assert not marked.get('evidence_events') and marked['evidence_causes'][0]['unlocated']


def submission(refkind='thread_function_index'):
    chart,finding,_=mechanism(refkind)
    producer=dict(identity_status='recorded_function',source_context='containing_native_source',
        thread_id=10,refkind=refkind,source_call_index=8,
        source_row_id=9002 if refkind=='sqlite_row_id' else None,start_ns=102000000,end_ns=110000000)
    path=dict(process_id=42,path='surfaceview_blast',producer=producer)
    finding['content_path_validation']=dict(schema='content-path-validation/1',paths=[path,deepcopy(path)])
    cause=dict(schema='content-submission-summary/1',root_cause_id='content_submission_observed',
        root_cause='independent Buffer submission',source='native_content_submission',rank=4,
        thread_id=10,process_id=42,path='surfaceview_blast',start_ns=100000000,end_ns=120000000,
        submitted_frame_count=1,causal_claim=False,presentation_claim=False)
    return chart,finding,cause


@pytest.mark.parametrize('refkind',['thread_function_index','sqlite_row_id'])
def test_submission_binds_recorded_producer_without_promoting_causal_claim(refkind):
    chart,finding,cause=submission(refkind);before=deepcopy((chart,finding,cause))
    marked=mark_raw_preview(chart,finding,{},[cause])
    assert len(marked['evidence_events'])==1 and marked['evidence_events'][0]['rank']==4
    assert not marked['evidence_causes'][0].get('unlocated')
    assert marked['tracks']==chart['tracks'] and (chart,finding,cause)==before


@pytest.mark.parametrize('change',['source','context','process','path','thread','outside','row_id'])
def test_submission_identity_scope_and_half_open_range(change):
    chart,finding,cause=submission('sqlite_row_id')
    path=finding['content_path_validation']['paths'][0]
    finding['content_path_validation']['paths']=[path];producer=path['producer']
    if change=='source':producer['source_id']='B'
    if change=='context':producer.pop('source_context')
    if change=='process':path['process_id']=43
    if change=='path':path['path']='other'
    if change=='thread':producer['thread_id']=11
    if change=='outside':producer.update(start_ns=120000000,end_ns=121000000)
    if change=='row_id':producer['source_row_id']=8
    marked=mark_raw_preview(chart,finding,{},[cause])
    assert not marked.get('evidence_events') and marked['evidence_causes'][0]['unlocated']


@pytest.mark.parametrize('field,wrong',[
    ('source_call_index',7),('source_line',12),('source_end_line',14),
    ('start_ns',102000001),('end_ns',110000001),('closed',False),
    ('identity_status','call_position_unavailable')])
def test_submission_rejects_conflicting_record_even_at_same_local_position(field,wrong):
    chart,finding,cause=submission()
    path=finding['content_path_validation']['paths'][0]
    finding['content_path_validation']['paths']=[path]
    proof=path['producer']
    proof.update(source_line=11,source_end_line=13,closed=True)
    event=chart['tracks'][0]['events'][1]
    event.update(source_line=11,source_end_line=13,original_start_ns=102000000,original_end_ns=110000000)
    assert [e['id'] for e in mark_raw_preview(chart,finding,{},[cause])['evidence_events']]==[event['id']]
    proof[field]=wrong
    marked=mark_raw_preview(chart,finding,{},[cause])
    assert not marked.get('evidence_events') and marked['evidence_causes'][0]['unlocated']


def test_io_verdict_marks_only_recorded_io_states_in_its_own_scope():
    chart=dict(schema='native-frame-trace-window/1',source_id='A',start_ns=0,end_ns=100_000_000,
        duration_ms=100,tracks=[])
    for tid,source in [(10,'A'),(20,'A'),(10,'B')]:
        chart['tracks'].append(dict(kind='state',thread_key=str(tid),thread_id=tid,source_id=source,
            events=[dict(id=f'{source}:{tid}:{i}',name=name,start_ms=a,end_ms=b)
                    for i,(name,a,b) in enumerate([('Io',5,25),('D',25,35),('Running',35,50),('Io',90,110)])]))
    finding=dict(source_id='A',thread_id=20,start_ns=0,end_ns=100_000_000)
    verdict=dict(mechanism='io_blocking',scheduler_state='io',thread_id=10,
        scope_identity=dict(thread_id=10,start_ns=10_000_000,end_ns=95_000_000))
    marked=mark_raw_preview(chart,finding,{},[dict(rank=2,root_cause='IO',state_hypothesis=verdict)])
    assert [(m['id'],m['ranges']) for m in marked['evidence_events']]==[
        ('A:10:0',[dict(start_ms=10,end_ms=25)]),('A:10:3',[dict(start_ms=90,end_ms=95)])]
    assert not marked['evidence_causes'][0].get('unlocated')
    foreign=mark_raw_preview(chart,finding,{},[dict(rank=2,root_cause='IO',
        state_hypothesis=dict(verdict,source_id='B'))])
    assert not foreign.get('evidence_events')
