"""Canonical Perfetto SQLite schema through production native import and rules."""
import hashlib
import sqlite3
import pytest
from test_native_parallel_1_sources_scopes import _execute,_source,_config


def database(path,app_type='On-time Present',display_type='Late Present',display_duration=40_000_000,
             prediction='Valid Prediction',missing=False,duplicate=False,named=False,bad_family=False):
    with sqlite3.connect(path) as db:
        db.executescript('''
        CREATE TABLE process(upid INTEGER,pid INTEGER,name TEXT);
        CREATE TABLE thread(utid INTEGER,tid INTEGER,name TEXT,upid INTEGER);
        CREATE TABLE thread_track(id INTEGER,utid INTEGER,name TEXT);
        CREATE TABLE thread_state(id INTEGER,ts INTEGER,dur INTEGER,utid INTEGER,cpu INTEGER,state TEXT,io_wait INTEGER);
        CREATE TABLE slice(id INTEGER,parent_id INTEGER,name TEXT,ts INTEGER,dur INTEGER,track_id INTEGER);
        CREATE TABLE trace_bounds(start_ts INTEGER,end_ts INTEGER);
        CREATE TABLE expected_frame_timeline_slice(id INTEGER,ts INTEGER,dur INTEGER,upid INTEGER,surface_frame_token INTEGER,display_frame_token INTEGER,layer_name TEXT);
        CREATE TABLE actual_frame_timeline_slice(id INTEGER,ts INTEGER,dur INTEGER,upid INTEGER,surface_frame_token INTEGER,display_frame_token INTEGER,layer_name TEXT,present_type TEXT,on_time_finish INTEGER,prediction_type TEXT,jank_type TEXT);
        INSERT INTO process VALUES(1,100,'com.example.app'),(2,300,'/system/bin/surfaceflinger');
        INSERT INTO thread VALUES(10,100,'com.example.app',1),(30,300,'surfaceflinger',2);
        INSERT INTO thread_track VALUES(1,10,NULL),(2,30,NULL);
        INSERT INTO trace_bounds VALUES(990000000,1300000000);
        INSERT INTO slice VALUES(2,NULL,'Choreographer#doFrame 41',995000000,5000000,1);
        INSERT INTO slice VALUES(1,NULL,'Choreographer#doFrame 42',1000000000,100000000,1);
        INSERT INTO thread_state VALUES(1,1000000000,100000000,10,0,'Running',0);
        INSERT INTO expected_frame_timeline_slice VALUES(50,1000000000,120000000,1,42,99,'target');
        INSERT INTO expected_frame_timeline_slice VALUES(51,1110000000,20000000,2,0,99,NULL);
        ''')
        db.execute('INSERT INTO actual_frame_timeline_slice VALUES(100,1000000000,110000000,1,42,99,?, ?,1,?,?)',
                   ('target',app_type,prediction,'None'))
        if not missing:
            db.execute('INSERT INTO actual_frame_timeline_slice VALUES(101,1110000000,?,2,0,99,?, ?,1,?,?)',
                       (display_duration,'',display_type,prediction,'SurfaceFlinger CPU Deadline Missed'))
        if duplicate:
            db.execute('INSERT INTO actual_frame_timeline_slice SELECT 102,ts,dur,upid,surface_frame_token,display_frame_token,layer_name,present_type,on_time_finish,prediction_type,jank_type FROM actual_frame_timeline_slice WHERE id=101')
        if named:db.execute("UPDATE thread_track SET name='custom async' WHERE id=1")
        if bad_family:db.execute('UPDATE actual_frame_timeline_slice SET dur=-2 WHERE id=100')
    return path


def analyze(tmp_path,path,platform='aosp'):
    digest=hashlib.sha256(path.read_bytes()).hexdigest()
    source=_source('perfetto',path,format='trace_streamer_db',platform=platform,sha256=digest)
    result=_execute(tmp_path,[source])['analysis']
    assert hashlib.sha256(path.read_bytes()).hexdigest()==digest,'TEMP views must not write the source database'
    return result,source


def layer(result):
    return result['findings'][0]['presentation_validation']['frames'][0]['layers'][0]


def test_frame_timeline_presents_via_display_token_not_application_end(tmp_path):
    result,source=analyze(tmp_path,database(tmp_path/'perfetto.db'))
    row=layer(result)
    assert row['presentation_status']=='presented' and row['presentation_claim'] is True
    assert row['app_ready_ns']==1_110_000_000 and row['present_ns']==1_150_000_000
    assert row['timeliness']=='late'
    assert row['expected_application_frame']['end_ns']==1_120_000_000
    assert row['expected_display_frame']['end_ns']==1_130_000_000
    assert row['visual_jank_disposition']=='unresolved'
    assert result['findings'][0]['primary_conclusion']['root_cause_id']!='target_content_presented'
    again,_=analyze(tmp_path,tmp_path/'perfetto.db')
    assert layer(again)==row,'cached compact facts must preserve timeline fields'
    from perfsage.vnext.native_result_projection import trace_result
    from perfsage.vnext.legacy_report_adapter import adapt
    payload=adapt(trace_result(result,dict(run_id='timeline',config=_config(),sources=[source])),explanation_source=lambda *a,**k:{})
    assert payload['frame']['items'][0]['presentation_validation']['frames'][0]['layers'][0]==row


@pytest.mark.parametrize('options,status',[
    ({'app_type':'Dropped Frame'},'dropped'),
    ({'missing':True},'unresolved'),
    ({'duplicate':True},'unresolved'),
    ({'display_duration':-1},'unresolved'),
    ({'display_type':'Unknown Present'},'unresolved'),
    ({'display_type':'Dropped Frame'},'unresolved'),
    ({'app_type':'Unspecified Present'},'unresolved'),
])
def test_unresolved_and_dropped_do_not_become_presented(tmp_path,options,status):
    result,_=analyze(tmp_path,database(tmp_path/'unknown.db',**options))
    assert layer(result)['presentation_status']==status
    assert layer(result)['presentation_claim'] is False
    ids={tag['id'] for tag in result['findings'][0].get('special_frame_tags',[])}
    assert ('not_presented_frame' in ids) == (status=='dropped')


@pytest.mark.parametrize('platform', ['aosp','guest'])
def test_explicit_frame_drop_and_conflicting_layer(tmp_path,platform):
    path=database(tmp_path/'drop.db',app_type='Dropped Frame')
    result,_=analyze(tmp_path,path,platform)
    row,=result['findings']
    assert {'id':'not_presented_frame','evidence':'dropped_surface_frame'} in row.get('special_frame_tags',[])
    with sqlite3.connect(path) as db:
        db.execute("""INSERT INTO actual_frame_timeline_slice
            SELECT 103,ts,dur,upid,surface_frame_token,display_frame_token,'other',
            'On-time Present',on_time_finish,prediction_type,jank_type
            FROM actual_frame_timeline_slice WHERE id=100""")
    result,_=analyze(tmp_path,path,platform)
    assert all(t['id']!='not_presented_frame' for t in result['findings'][0].get('special_frame_tags',[]))


def test_expired_prediction_keeps_actual_presentation_but_not_timeliness(tmp_path):
    result,_=analyze(tmp_path,database(tmp_path/'prediction.db',prediction='Expired Prediction'))
    assert layer(result)['presentation_status']=='presented'
    assert layer(result)['timeliness']=='unresolved_prediction'


def test_bad_optional_timeline_does_not_fail_core_analysis(tmp_path):
    result,_=analyze(tmp_path,database(tmp_path/'bad.db',bad_family=True))
    assert result['findings'] and result['metrics']
    assert 'presentation_validation' not in result['findings'][0]
    assert result['fragment_inventory']['sources'][0]['frame_timeline_import_status']=='invalid_optional_export_family'


def test_named_custom_tracks_do_not_manufacture_synchronous_app_frames(tmp_path):
    result,_=analyze(tmp_path,database(tmp_path/'async.db',named=True))
    assert result['frame_inventory']['frame_count']==0


def test_same_token_distinct_layers_remain_distinct(tmp_path):
    path=database(tmp_path/'layers.db')
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO actual_frame_timeline_slice SELECT 103,ts,dur,upid,surface_frame_token,display_frame_token,'other',present_type,on_time_finish,prediction_type,jank_type FROM actual_frame_timeline_slice WHERE id=100")
    result,_=analyze(tmp_path,path)
    rows=result['findings'][0]['presentation_validation']['frames'][0]['layers']
    assert {r['layer_name'] for r in rows}=={'target','other'}
    assert all(r['presentation_status']=='presented' for r in rows)
    assert result['findings'][0]['presentation_validation']['normal_classification'] is False


def test_nullable_display_surface_token_and_views_are_supported(tmp_path):
    path=database(tmp_path/'views.db')
    with sqlite3.connect(path) as db:
        db.execute('UPDATE actual_frame_timeline_slice SET surface_frame_token=NULL WHERE id=101')
        db.execute('ALTER TABLE actual_frame_timeline_slice RENAME TO raw_actual')
        db.execute('CREATE VIEW actual_frame_timeline_slice AS SELECT * FROM raw_actual')
    result,_=analyze(tmp_path,path)
    assert layer(result)['presentation_status']=='presented'


def test_reused_pid_surface_identity_is_not_resolved_by_time_proximity(tmp_path):
    path=database(tmp_path/'reuse.db')
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO process VALUES(3,100,'com.example.app')")
        db.execute("INSERT INTO actual_frame_timeline_slice SELECT 104,ts,dur,3,surface_frame_token,display_frame_token,layer_name,present_type,on_time_finish,prediction_type,jank_type FROM actual_frame_timeline_slice WHERE id=100")
    result,_=analyze(tmp_path,path)
    assert layer(result)['presentation_status']=='unresolved'


def test_dropped_surface_without_display_token_is_still_observed(tmp_path):
    path=database(tmp_path/'dropped.db',app_type='Dropped Frame')
    with sqlite3.connect(path) as db:
        db.execute('UPDATE actual_frame_timeline_slice SET display_frame_token=-1 WHERE id=100')
    result,_=analyze(tmp_path,path)
    assert layer(result)['presentation_status']=='dropped'
    assert layer(result)['presentation_claim'] is False


@pytest.mark.parametrize('begin,end', [(0, 0), (0, 3), (5, 5), (5, 8)])
def test_capture_loss_gates_positive_presentation_without_hiding_surface(tmp_path, begin, end):
    loss = end - begin
    path=database(tmp_path/'capture-loss.db')
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE stats(name TEXT,idx INTEGER,severity TEXT,value INTEGER)')
        db.executemany('INSERT INTO stats VALUES(?,0,?,?)', [
            ('ftrace_cpu_overrun_begin','data_loss',begin),
            ('ftrace_cpu_overrun_end','data_loss',end)])
    result,_=analyze(tmp_path,path)
    row=layer(result)
    assert row['surface_frame']['id']==100
    assert row['presentation_claim'] is (loss==0)
    if loss:
        assert row['presentation_status']=='unresolved'
        assert row['reason']=='trace_capture_integrity_incomplete'
        assert row['trace_integrity']['status']=='loss_observed'


@pytest.mark.parametrize('converted', [False, True])
def test_capture_metadata_recovery_rejects_older_sqlite_parser_identity(tmp_path, converted):
    from copy import deepcopy
    path=database(tmp_path/('capture.perfetto-trace' if converted else 'recovery-loss.db'))
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE stats(name TEXT,idx INTEGER,severity TEXT,value INTEGER)')
        db.executemany('INSERT INTO stats VALUES(?,0,?,?)', [
            ('ftrace_cpu_overrun_begin','data_loss',5),
            ('ftrace_cpu_overrun_end','data_loss',8)])
    source=_source('perfetto',path,format='perfetto_trace' if converted else 'trace_streamer_db',platform='aosp',
                   sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    original=_execute(tmp_path,[source],input_assets=[dict(source,format='trace_streamer_db',
        cache_directory=str(tmp_path/'facts'))])
    asset=original['continuation']['assets'][0]
    assert asset['identity']['parser']['sqlite_metadata_fields']=='capture-integrity/1'
    recovered=_execute(tmp_path,[source],input_assets=[deepcopy(asset)])
    assert layer(recovered['analysis'])==layer(original['analysis'])
    assert layer(recovered['analysis'])['presentation_claim'] is False
    legacy=deepcopy(asset)
    del legacy['identity']['parser']['sqlite_metadata_fields']
    rejected=_execute(tmp_path,[source],input_assets=[legacy])
    assert rejected['analysis']['sources'][0]['status']=='failed'
    assert 'identity does not match' in rejected['analysis']['sources'][0]['error']
