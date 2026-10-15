"""Official paths and native descriptor lifetimes, independent of io_map."""
import sqlite3
import pytest
from test_trace_streamer import database
from perfsage.trace_streamer import discovery,TraceStreamerIndex
from perfsage.trace_pipeline_vnext import _read_compact_query_facts,query_snapshot
from perfsage.analysis.pipeline import analyze_observation


def filesystem(database,rows):
    with sqlite3.connect(database) as db:
        db.executescript('''CREATE TABLE file_system_sample(id,start_ts,end_ts,ipid,itid,type,fd,file_id,error_code);
            INSERT INTO data_dict VALUES(100,'/data/a file.db'),(101,'/data/new.db');''')
        db.executemany('INSERT INTO file_system_sample VALUES(?,?,?,?,?,?,?,?,?)',rows)


def facts(database):
    raw=_read_compact_query_facts(discovery(database),[(150,170)])
    result=query_snapshot(raw,[dict(thread_id=500,start_time_us=0,end_time_us=1,
        investigation_profile='all')],'python')[0]
    primary=analyze_observation(dict(observation_id='official-file',thread_id=500,
        start_ns=0,end_ns=1000),result,selected_state='io')[0][0]
    return raw,result,primary


def test_direct_path_bypasses_map_and_bad_conversion(database):
    filesystem(database,[(1,140,180,2,1,2,7,100,None)])
    raw,result,primary=facts(database)
    assert raw['filemap_events'][0]['file_path']=='/data/a file.db'
    assert primary['status']=='supported' and primary['io_detail']['file']=='/data/a file.db'
    assert primary['io_detail']['file_identity_kind']=='official_path'
    assert primary['io_detail']['estimation_method']=='io_interval_equal_share_by_official_event'
    from perfsage.vnext.io_converter import _request
    assert _request([dict(source_id='s',result=result)],[])['records']==[]
    from perfsage.analysis.rules import _prepare_io_allocation
    row=result['kernel_wait_context']['io_requests'][0]
    row['conversion']=dict(status='mapped',mapped={'path':'wrong'})
    assert '/data/a file.db' in _prepare_io_allocation([row]).by_file


def test_fd_history_before_window_and_other_thread_same_process(database):
    filesystem(database,[(1,105,110,2,3,0,7,100,None),(2,155,165,2,1,2,7,None,None)])
    _,result,primary=facts(database)
    row=result['kernel_wait_context']['io_requests'][0]
    assert row['path_resolution']=='descriptor_lifecycle' and row['path_source_row']==1
    assert primary['io_detail']['file']=='/data/a file.db'


@pytest.mark.parametrize('kind,path,expected',[(1,None,None),(0,None,None),(0,101,'/data/new.db')])
def test_close_and_reuse_invalidate_stale_fd(database,kind,path,expected):
    filesystem(database,[(1,105,110,2,3,0,7,100,None),(2,120,125,2,3,kind,7,path,None),
        (3,155,165,2,1,2,7,None,None)])
    primary=facts(database)[2]
    assert primary['status']=='supported'
    assert (primary['io_detail'] or {}).get('file')==expected


def test_failed_close_and_open_completion_are_respected(database):
    filesystem(database,[(1,105,110,2,3,0,7,100,None),(2,120,125,2,3,1,7,None,'0x4'),
        (3,155,165,2,1,2,7,None,None),(4,140,190,2,3,0,8,101,None),(5,156,164,2,1,2,8,None,None)])
    with TraceStreamerIndex(database,[(150,170)]) as index:
        rows=[e['_file_io_row'] for e in index.iter_fact_events(kinds=['__file_io'])]
    assert next(e for e in rows if e['source_line']==3)['file_path']=='/data/a file.db'
    assert next(e for e in rows if e['source_line']==5)['file_path'] is None


def test_fd_never_crosses_processes(database):
    filesystem(database,[(1,105,110,9,3,0,7,100,None),(2,155,165,2,1,2,7,None,None)])
    assert facts(database)[2]['io_detail'] is None


@pytest.mark.parametrize('column',['path','path_id'])
def test_bio_dictionary_and_prevention_of_duplicate_fs_count(database,column):
    filesystem(database,[(1,155,165,2,1,2,7,100,None)])
    with sqlite3.connect(database) as db:
        db.execute('CREATE TABLE bio_latency_sample(id,start_ts,end_ts,itid,'+column+')')
        db.execute('INSERT INTO bio_latency_sample VALUES(2,140,180,1,100)')
    raw,result,primary=facts(database)
    assert len(raw['filemap_events'])==2 and len(result['kernel_wait_context']['io_requests'])==1
    assert primary['io_detail']['file']=='/data/a file.db' and primary['io_detail']['count']==1


def test_bio_without_path_keeps_available_fs_identity(database):
    filesystem(database,[(1,155,165,2,1,2,7,101,None)])
    with sqlite3.connect(database) as db:
        db.execute('CREATE TABLE bio_latency_sample(id,start_ts,end_ts,itid,path)')
        db.execute('INSERT INTO bio_latency_sample VALUES(2,140,180,1,NULL)')
    assert facts(database)[2]['io_detail']['file']=='/data/new.db'


def test_bio_does_not_hide_another_filesystem_file(database):
    filesystem(database,[(1,155,165,2,1,2,7,101,None)])
    with sqlite3.connect(database) as db:
        db.execute('CREATE TABLE bio_latency_sample(id,start_ts,end_ts,itid,path)')
        db.execute('INSERT INTO bio_latency_sample VALUES(2,140,180,1,100)')
    _,result,primary=facts(database)
    assert len(result['kernel_wait_context']['io_requests'])==2
    files=[primary['io_detail']]+primary['io_detail']['other_files']
    assert {row['file'] for row in files}=={'/data/a file.db','/data/new.db'}
