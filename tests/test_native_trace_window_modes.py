"""All ordinary Trace detector modes through the production SYS/text ABI."""
import copy
import hashlib
from contextlib import nullcontext

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request, _supports_frame_fact_windows
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture, sw
from test_native_window_facts import primary_with_verified_source_refs
from perfsage.source_identity import immutable_identity, fingerprint
from perfsage.vnext import native_execution, completed_frames


def trace_request(tmp_path,mode,fmt,*,in_window_scheduler=True):
    rows=[(0,'sched_switch',1,sw(0,1)),
          (100_000_000,'print',1,dict(buf='B|1|Choreographer#doFrame 40')),
          (101_000_000,'print',1,dict(buf='E')),
          (150_000_000,'sched_switch',1,sw(1,1)),
          (200_000_000,'print',1,dict(buf='B|1|frameTimelineInfo(frameNumber=1, vsyncId=1)')),
          (201_000_000,'print',1,dict(buf='E')),
          (600_000_000,'print',1,dict(buf='B|1|frameTimelineInfo(frameNumber=2, vsyncId=2)')),
          (601_000_000,'print',1,dict(buf='E')),
          (650_000_000,'sched_switch',1,sw(1,1)),
          (900_000_000,'sched_switch',1,sw(1,1)),
          (999_000_000,'print',1,dict(buf='B|1|Choreographer#doFrame 41')),
          (1_000_000_000,'print',1,dict(buf='E')),
          (1_000_000_001,'print',1,dict(buf='B|1|Choreographer#doFrame 42')),
          (1_001_000_000,'print',1,dict(buf='B|1|Work')),
          (1_002_000_000,'print',1,dict(buf='S|1|animation|7')),
          (1_003_000_000,'print',1,dict(buf='F|1|animation|7')),
          (1_004_000_000,'print',1,dict(buf='F|1|animation|8')),
          (1_079_000_000,'print',1,dict(buf='E')),
          (1_080_000_000,'print',1,dict(buf='E')),
          (1_200_000_000,'sched_switch',1,sw(1,0,'S')),
          (3_000_000_000,'cpu_frequency',1,dict(state=1000000,cpu_id=0))]
    for sequence,stamp in enumerate((1_000_000_000,1_016_000_000,1_100_000_000),1):
        rows.append((stamp,'fence_signal',1,dict(display_id='primary',layer_id=1,
            active_sequence=sequence,slot_index=1,refresh_hz=60,virtual_display=0)))
    if not in_window_scheduler:
        rows=[row for row in rows if row[0] not in (150_000_000,650_000_000)]
    rows.sort(key=lambda value:value[0])
    if fmt=='openharmony_sys':
        # Store fence signals on a separate CPU page. The catalogue and window
        # pass must agree on merged order, including the tie at 1_000_000_000.
        rows.sort(key=lambda row:row[1]=='fence_signal')
        path=capture(tmp_path/'capture.sys',rows,names={1:'com.example.app'},processes={1:1},
                     cpus=[int(row[1]=='fence_signal') for row in rows])
    else:
        path=tmp_path/'capture.ftrace'
        path.write_text(''.join('com.example.app-1 (1) [000] .... %.9f: %s: %s\n'%(
            1+stamp/1e9,kind,fields['buf'] if kind=='print' else ' '.join('%s=%s'%item for item in fields.items()))
            for stamp,kind,tid,fields in rows),encoding='utf8')
    adapter=dict(event_names=['fence_signal'],display_field='display_id',layer_field='layer_id',
                 sequence_field='active_sequence',slot_field='slot_index',refresh_hz_field='refresh_hz',
                 virtual_field='virtual_display',assume_continuous=False)
    config=_config(mode,present_adapter=adapter);config['frame_platform']='aosp'
    config['jank_detection'].update(frame_interval_ms=16.7,fence_gap_ms=20,fence_refresh_hz=60,
        marker=dict(name='Work',match='exact',rule='occurrence'))
    source=_source('target',path,format=fmt,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),present_fence_adapter=adapter)
    metrics=([dict(metric_id='external-jank',record_id='external-jank',snapshot_id='capture',
        source_id='target',side='target',metric_kind='jank',metric_definition_id='external',definition_revision='1',
        count=1,count_unit='affected_frames',is_anomalous=True,quality_status='observed',scope={},
        locations=[dict(trace_id='target',unit='ns',clock_domain='trace-local',thread_id=1,
                        start=2_000_000_001,end=2_080_000_000)])] if mode=='external' else [])
    manifest=dict(run_id='window-modes',config=config,sources=[source],metrics=metrics,local_scopes=[])
    request=_request(manifest,'unit','fp',native_unit.implementation_identity(),output_profile='report')
    request.update(input_assets=[dict(source,cache_directory=str(tmp_path/'facts'))],
                   final_frame_results=True,frame_cards_only=True)
    return request


@pytest.mark.parametrize('fmt',['openharmony_sys','text_ftrace'])
def test_external_metric_location_and_evidence_share_truncated_start(tmp_path,fmt):
    request=trace_request(tmp_path,'external',fmt)
    request['manifest']['config']['jank_detection']['frame_interval_ms']=16.6666667
    analysis=native_unit.execute(request)['analysis']
    assert analysis['jank_detection']['frame_interval_ms']==16.666
    finding=analysis['findings'][0]
    observation=finding['scope_identity']['observation']
    assert observation['location']['start']==2_000_000_000
    assert observation['metric']['locations'][0]['start']==2_000_000_000
    assert observation['location'] in finding['evidence_refs']


@pytest.mark.parametrize('mode',['frame_interval','trace_marker','present_fence','external'])
@pytest.mark.parametrize('fmt',['openharmony_sys','text_ftrace'])
def test_ordinary_detector_window_route_keeps_selected_observations(tmp_path,mode,fmt,capfd,monkeypatch):
    monkeypatch.setenv('PERFSAGE_PERFORMANCE_DIAGNOSTICS','1')
    full=trace_request(tmp_path,mode,fmt)
    assert _supports_frame_fact_windows(full,full['input_assets'])
    expected=native_unit.execute(full)
    bounded=copy.deepcopy(full);bounded['frame_fact_window_ms']=200
    for asset in bounded['input_assets']:asset['cache_directory']+='-window'
    actual=native_unit.execute(bounded)
    def identities(outcome):
        return [(row.get('source_id'),row.get('side'),row.get('metric_kind'),row.get('start_ns'),row.get('end_ns'),row.get('count'))
                for row in outcome['analysis']['findings']]
    assert identities(expected),'fixture must exercise an actual detected observation'
    assert identities(actual)==identities(expected)
    assert [primary_with_verified_source_refs(row) for row in actual['analysis']['findings']]==[
        primary_with_verified_source_refs(row) for row in expected['analysis']['findings']]
    assert all(row.get('status')=='observed' for row in actual['analysis']['sources'])
    if mode=='trace_marker':
        # Coverage includes all three endpoints, even the orphan, and one span.
        for outcome in (expected,actual):
            families=outcome['analysis']['sources'][0]['fact_family_coverage']['families']
            assert families['async_markers']['row_count']==4
    logs=capfd.readouterr().err
    assert 'phase=frame_catalogue_scan' in logs and 'phase=window_fact_load' in logs
    assert '[native_source_load]' in logs and 'thread_cpu_ms=' in logs


@pytest.mark.parametrize('fmt',['openharmony_sys','text_ftrace'])
def test_window_recovers_scheduler_context_from_observed_endpoints(tmp_path,fmt):
    full=trace_request(tmp_path,'frame_interval',fmt,in_window_scheduler=False)
    expected=native_unit.execute(full)
    bounded=copy.deepcopy(full);bounded['frame_fact_window_ms']=200
    actual=native_unit.execute(bounded)
    before=expected['analysis']['findings'][0]['primary_conclusion']['decision_audit']['coverage']
    after=actual['analysis']['findings'][0]['primary_conclusion']['decision_audit']['coverage']
    assert after['unknown_ns'] == before['unknown_ns'] == 0
    assert after['known_ns'] == before['known_ns'] > 0
    assert actual['analysis']['findings'][0]['states_ns'] == expected['analysis']['findings'][0]['states_ns']


@pytest.mark.parametrize('fmt',['openharmony_sys','text_ftrace'])
@pytest.mark.parametrize('buffered',[True,False],ids=['shared-buffer','mapped-copy'])
def test_shared_raw_trace_runs_window_pipeline_and_replays_checkpoint(tmp_path,fmt,monkeypatch,capfd,caplog,buffered):
    request=trace_request(tmp_path,'frame_interval',fmt)
    source=request['manifest']['sources'][0]
    from pathlib import Path
    path=Path(source['path'])
    identity=immutable_identity(path,['mount',1,'target'],fingerprint(path.stat()))
    source.update(file_identity=identity,sha256=identity['key'],format='unverified_trace',
                  status='discovered',size_bytes=path.stat().st_size)
    config=request['manifest']['config'];config['frame_fact_window_ms']=200
    job=dict(batch=dict(sources=request['manifest']['sources']),request=request)
    run=tmp_path/'run';run.mkdir()
    size=path.stat().st_size
    monkeypatch.setattr(native_execution,'admission_memory_status',
                        lambda *_:dict(available_bytes=2*size if buffered else size,budget_bytes=None))
    execute=native_unit.execute
    seen=[]
    def check_input(payload,**options):
        asset,=payload['input_assets']
        assert asset['source_id']==source['source_id']
        if buffered:
            buf,=options['window_inputs']
            assert bytes(buf)==path.read_bytes()
            assert not asset.get('local_copy_identity')
        else:
            assert not options.get('window_inputs')
            assert asset['local_copy_identity'] and Path(asset['path'])!=path
            assert Path(asset['path']).read_bytes()==path.read_bytes()
        seen.append(asset['source_id'])
        return execute(payload,**options)
    monkeypatch.setattr(native_unit,'execute',check_input)
    result=native_execution._execute_jobs(run,[job],config,4,nullcontext,lambda:False,
        resume=False,marker_profiles=lambda *a:None)
    assert result and request['frame_fact_window_ms']==200
    logs=capfd.readouterr().err
    assert 'phase=frame_catalogue_scan' in logs and 'phase=window_fact_load' in logs
    assert seen==[source['source_id']]
    if buffered:
        assert 'local_copy=false' in logs and 'local_copy_assets=0' in caplog.text
        assert f'resident_bytes={size} shared_buffer=True' in caplog.text
    else:
        assert 'local_copy=true' in logs and 'local_copy_assets=1' in caplog.text
    saved,frames=completed_frames.load(run,request)
    assert saved is not None and frames
    def forbidden(*a,**k):raise AssertionError('resume must reuse the original window request identity')
    monkeypatch.setattr(native_unit,'execute',forbidden)
    monkeypatch.setattr(native_unit,'execute_owned',forbidden)
    replay=native_execution._execute_jobs(run,[job],config,4,nullcontext,lambda:False,
        resume=True,marker_profiles=lambda *a:None)
    assert replay
