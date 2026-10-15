"""R03 endpoint/DB contracts through the real native source and query path."""
import sqlite3
import pytest
from test_public_lifecycle import raw_source
from test_public_mechanisms import MS
from test_trace_streamer import database
from test_native_trace import line,switch
from perfsage.analysis.public_lifecycle import Source,context
from perfsage.trace_pipeline_vnext import query_snapshot,compact_snapshot


def endpoint(body='F|10|H:R|17|I02000',stamp=4*MS,tid=10):
    return dict(timestamp_ns=stamp,emitter_tid=tid,body=body,source_line=19)


@pytest.mark.parametrize('value',[-2147483648,-1,0,2147483647,-9223372036854775808,9223372036854775807])
def test_cookie_signed_storage_is_exact_without_unsigned_or_gid_conversion(value):
    raw=raw_source();raw['async_marker_endpoints']=[endpoint('F|10|H:F|'+str(value)+'|M0538')]
    result=Source(raw).query(10,0,20*MS);item=result['async_observations'][0]
    assert item['phase']=='F' and item['name']=='H:F'
    assert item['cookie']==value and item['raw_cookie']==str(value)
    assert item['cookie_parse_status']=='exact_signed_int64'
    assert item['ffrt_gid_association']=='not_proven' and item['causal_claim'] is False
    assert item['process_incarnation'] is None
    assert result['records']==result['task_lifecycles']==[]


@pytest.mark.parametrize('cookie',['2147483648x','9223372036854775808','18446744073709551615','-9223372036854775809','+1',''])
def test_cookie_invalid_or_outside_signed_storage_never_saturates_or_wraps(cookie):
    raw=raw_source();raw['async_marker_endpoints']=[endpoint('F|10|H:F|'+cookie+'|I02000')]
    result=Source(raw).query(10,0,20*MS);item=result['async_observations'][0]
    assert item['raw_cookie']==cookie and item['cookie'] is None
    assert item['cookie_parse_status']=='invalid_or_out_of_range'
    assert any(row['reason']=='public_async_payload_or_cookie_invalid' for row in result['audit'])


def test_orphan_end_exact_name_and_phase_remain_observations_without_pairing():
    raw=raw_source();raw['async_marker_endpoints']=[endpoint('F|10|H:[aaa,bbb,ccc]#F|41|I02000'),
        endpoint('S|10|H:[xxx,bbb,ccc]#F|41|I02000',5*MS,20)]
    end=Source(raw).query(10,0,20*MS)['async_observations'][0]
    assert end['name']=='H:[aaa,bbb,ccc]#F' and end['phase']=='F'
    assert end['observed_end_ns']==end['timestamp_ns']
    assert end['source_ref']==dict(kind='physical_text_line',value=19)
    assert 'ready_ns' not in end and 'terminal' not in end


def test_repeated_and_cross_thread_endpoints_are_not_paired_or_deduplicated():
    raw=raw_source();raw['async_marker_endpoints']=[endpoint('S|10|H:work|41',MS),
        endpoint('S|10|H:work|41',MS),endpoint('F|10|H:work|41',2*MS,20)]
    source=Source(raw)
    assert len(source.query(10,0,MS+1)['async_observations'])==2
    assert source.query(10,MS+1,2*MS)['async_observations']==[]
    assert source.query(20,2*MS,3*MS)['async_observations'][0]['phase']=='F'
    limited=source.query(10,0,2*MS,limit=1)
    assert len(limited['async_observations'])==1
    assert any(row['reason']=='public_async_observation_budget' for row in limited['audit'])


def test_endpoint_source_generation_is_owned_by_fact_index():
    from perfsage.fact_query_index import FactQueryIndex
    raw=raw_source();raw['_fact_query_index']=FactQueryIndex();raw['async_marker_endpoints']=[endpoint()]
    original=context(raw)
    assert context(raw) is original
    raw['async_marker_endpoints']=list(raw['async_marker_endpoints'])
    assert context(raw) is not original


def test_official_materialized_span_retains_cookie_and_row_reference(database):
    from perfsage.trace_streamer import discovery,TraceStreamerIndex
    from perfsage.trace_pipeline_vnext import _read_compact_query_facts
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO callstack VALUES(13,NULL,'H:F|I02000',130,40,1,-2147483648,NULL,NULL)")
    with TraceStreamerIndex(database) as index:
        record=next(row for row in index.iter_functions() if row['id']==13)
        assert record['cookie']==-2147483648
    facts=_read_compact_query_facts(discovery(database),[(100,200)])
    preserved=next(row for row in facts['functions']['500'] if row.get('async_source_kind'))
    assert preserved['cookie']==-2147483648
    result=Source(facts).query(500,140,150)
    item=result['async_observations'][0]
    assert item['kind']=='materialized_span' and item['name']=='H:F|I02000'
    assert item['timestamp_ns']==130 and item['observed_end_ns']==170
    assert item['phase'] is None and item['finish_thread_id'] is None
    assert item['cookie']==-2147483648
    assert item['source_ref']==dict(kind='sqlite_callstack_row_id',value=13)
    assert result['async_endpoint_retention']=='unavailable_from_callstack'
    assert item['ffrt_gid_association']=='not_proven'


def test_empty_official_export_does_not_reconstruct_orphan_endpoints(database):
    from perfsage.trace_streamer import discovery
    from perfsage.trace_pipeline_vnext import _read_compact_query_facts
    facts=_read_compact_query_facts(discovery(database),[(100,200)])
    result=Source(facts).query(500,100,200)
    assert result['async_observations']==[]
    assert result['async_endpoint_retention']=='unavailable_from_callstack'


def test_actual_native_text_index_keeps_orphan_before_old_pairing_discards_it(tmp_path):
    from perfsage.native_trace import build_compact_trace_index
    path=tmp_path/'async.trace'
    path.write_text(switch('1.000000',20,10,'R')+
        line('1.001000','print','B|100|work')+
        line('1.002000','tracing_mark_write','F|100|H:R|17|I02000')+
        line('1.003000','print','S|100|H:F|17|I02000')+
        line('1.004000','print','F|100|H:F|17|I02000',tid=20)+
        line('1.005000','print','E|100')+switch('1.006000',10,20),encoding='utf8')
    with build_compact_trace_index(path,tmp_path/'async.psidx') as index:
        assert len(index.resource_events({'async_marker_endpoint'}))==3
        facts=compact_snapshot(index)
    assert len(facts['async_marker_endpoints'])==3
    result=query_snapshot(facts,[dict(thread_id=10,start_time_us=1_001_000,end_time_us=1_005_000,analysis_depth='deep')],'python')[0]
    observations=result['scenario_evidence']['async_observations']
    assert [(row['phase'],row['name']) for row in observations]==[('F','H:R'),('S','H:F')]
    assert all(row['ffrt_gid_association']=='not_proven' for row in observations)
    assert result['scenario_evidence']['queries']==0
    from perfsage.trace_pipeline_vnext import snapshot,file_digest
    legacy=snapshot(path,file_digest(path))
    assert [item['body'] for item in legacy['async_marker_endpoints']]==[item['body'] for item in facts['async_marker_endpoints']]
    assert Source(legacy).query(10,1_001_000_000,1_005_000_000)['async_observations']==observations


def test_common_query_projects_official_span_without_creating_frame_execution(database):
    from perfsage.trace_streamer import discovery
    from perfsage.trace_pipeline_vnext import _read_compact_query_facts
    from perfsage.analysis.public_mechanisms import explain
    with sqlite3.connect(database) as db:
        db.execute("INSERT INTO callstack VALUES(13,NULL,'FFRTex_task|41',130,40,1,41,NULL,NULL)")
    facts=_read_compact_query_facts(discovery(database),[(100,200)])
    result=query_snapshot(facts,[dict(thread_id=500,start_time_us=0,end_time_us=1,
        _attributed_interval_ns=(100,200),analysis_depth='deep')],'python')[0]
    assert result['scenario_evidence']['async_observations'][0]['cookie']==41
    assert explain(dict(thread_id=500,start_ns=100,end_ns=200,result=result))==[]
