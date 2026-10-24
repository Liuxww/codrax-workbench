"""Pinned AOSP/AndroidX work witnesses through the real complete-unit ABI."""
import hashlib
import sqlite3

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source, STARTUP_TRACE
from test_native_presentation import database, analyze as analyze_db, layer


def execute(tmp_path, path, kind='trace', rows=(), startup=None):
    source=_source('p1',path,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config=_config('frame_duration',startup=startup)
    config['frame_platform']='aosp'
    manifest=dict(run_id='p1',config=config,sources=[source],metrics=[],local_scopes=[],comparison_context={})
    request=_request(manifest,'p1','p1',native_unit.implementation_identity(),kind=kind,rows=rows)
    request['input_assets']=[dict(source,cache_directory=str(tmp_path/'facts'))]
    return native_unit.execute(request)['analysis']


def trace(tmp_path,marker,*,render=False,waiting=False,parent=None,extra=(),async_marker=False,wait_edge=.01):
    events=[]
    def emit(t,tid,body):
        name='RenderThread' if tid==101 else 'com.example.app'
        events.append((t,f'{name}-{tid} (100) [{int(tid==101):03}] .... {t:.9f}: {body}\n'))
    emit(.9,100,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    emit(1,100,'print: B|100|Choreographer#doFrame 42')
    if render:
        emit(1.005,101,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=101 next_prio=120')
        emit(1.01,101,'print: B|100|DrawFrames 42')
    tid=101 if render else 100
    begin,end=(1.06,1.14) if render else (1.01,1.08)
    if parent:emit(begin-.001,tid,'print: B|100|'+parent)
    emit(begin,tid,('print: S|100|'+marker+'|5') if async_marker else 'print: B|100|'+marker)
    if waiting:
        emit(begin+wait_edge,tid,f'sched_switch: prev_pid={tid} prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
        comm='RenderThread' if render else 'com.example.app'
        emit(end-wait_edge,tid,f'sched_wakeup: comm={comm} pid={tid} prio=120 target_cpu={int(render)}')
        emit(end-wait_edge,tid,f'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid={tid} next_prio=120')
    for stamp,body in extra:emit(stamp,tid,body)
    emit(end,tid,'print: F|100|'+marker+'|5' if async_marker else 'print: E')
    if parent:emit(end+.001,tid,'print: E')
    emit(1.05 if render else 1.1,100,'print: E')
    if render:
        emit(1.16,101,'print: E')
        emit(1.17,101,'sched_switch: prev_pid=101 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    emit(1.3,100,'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    path=tmp_path/'p1.ftrace'
    path.write_text(''.join(line for _,line in sorted(events,key=lambda row:row[0])),encoding='utf-8')
    return path


def finding(analysis):
    return next(row for row in analysis['findings'] if row.get('metric_kind')=='jank')


def causes(value):
    return value.get('native_frame_explanations',[])


@pytest.mark.parametrize('marker,identity',[
    ('ImageDecoder_nDecodeBitmap','image_decode'),
    ('Decoding 512x256 bitmap','image_decode'),
    ('CPU -> gralloc transfer (512x256)','texture_upload'),
    ('RenderProxy#copyImageInto readback','graphics_readback_cpu'),
    ('Constructing StaticLayout','text_layout'),
    ('Generating StaticLayout For DynamicLayout','text_layout'),
    ('RV Prefetch','android_rv_prefetch'),
    ('RV Prefetch forced - needed next frame','android_rv_prefetch'),
    ('RV Nested Prefetch forced - needed next frame','android_rv_prefetch'),
    ('AndroidOwner:measureAndLayout','compose_layout'),
    ('AndroidOwner:onMeasure','compose_layout'),
    ('deliverInputEvent src=0x1002 eventTimeNano=1000000000 id=0x12ab','input_input_handler'),
    ('ShaderCache::load','shader_cache_cpu'),('ShaderCache::store','shader_cache_cpu'),
])
def test_cpu_witnesses_include_actionable_directions(tmp_path,marker,identity):
    row=finding(execute(tmp_path,trace(tmp_path,marker)))
    cause=next(item for item in causes(row) if item['root_cause_id']==identity)
    assert cause['impact_duration_ns']==70_000_000
    assert cause['scheduler_state']=='running'
    assert cause['optimization_direction'] and cause['verification']
    assert '优化方向' in cause['evidence'] and '验证' in cause['evidence']
    assert cause['source_url'].startswith('https://android.googlesource.com/')
    assert len(cause['code_provenance']['commit'])==40 and cause['code_provenance']['line']>0
    assert cause['code_guidance']['device_source_location_verified'] is False
    assert row['primary_conclusion']==row['hypotheses'][0]


def test_nested_decoding_and_text_markers_do_not_add_wall_times(tmp_path):
    row=finding(execute(tmp_path,trace(tmp_path,'ImageDecoder_nDecodeBitmap',extra=[
        (1.02,'print: B|100|Decoding 512x256 bitmap'),(1.07,'print: E')])))
    matched=[c for c in causes(row) if c['root_cause_id']=='image_decode']
    assert len(matched)==1 and matched[0]['impact_duration_ns']==70_000_000


def test_long_wall_time_with_little_cpu_does_not_become_decode_work(tmp_path):
    row=finding(execute(tmp_path,trace(tmp_path,'ImageDecoder_nDecodeBitmap',waiting=True)))
    matched=[c for c in causes(row) if c['root_cause_id']=='image_decode']
    assert matched and matched[0]['impact_duration_ns']==20_000_000


def test_decode_below_cpu_threshold_cannot_borrow_waiting_wall(tmp_path):
    row=finding(execute(tmp_path,trace(tmp_path,'ImageDecoder_nDecodeBitmap',waiting=True,wait_edge=.001)))
    assert not any(c['root_cause_id']=='image_decode' for c in causes(row))


@pytest.mark.parametrize('marker',[
    'Decoding unknown bitmap','Decoding 512x256 bitmap extra','CPU -> gralloc transfer (large)',
    'flush commands','Vulkan finish frame','applyChanges','Recomposer:animation',
    'deliverInputEvent src=0x1002 eventTimeNano=bad id=0x12ab',
])
def test_unreviewed_or_broad_stage_names_are_not_concrete_gpu_roots(tmp_path,marker):
    row=finding(execute(tmp_path,trace(tmp_path,marker)))
    assert not any(c['root_cause_id'] in {'image_decode','texture_upload','gpu_completion_wait',
        'compose_layout','graphics_readback_cpu','graphics_capture'} for c in causes(row))


def test_async_names_are_not_stack_work(tmp_path):
    row=finding(execute(tmp_path,trace(tmp_path,'Constructing StaticLayout',async_marker=True)))
    assert not any(c['root_cause_id']=='text_layout' for c in causes(row))


@pytest.mark.parametrize('marker,identity',[
    ('Creating EGLContext','graphics_context_creation'),('endCapture','graphics_capture'),
    ('copySurfaceInto','graphics_readback_cpu'),
])
def test_render_work_uses_exact_task_tail(tmp_path,marker,identity):
    row=finding(execute(tmp_path,trace(tmp_path,marker,render=True)))
    cause=next(c for c in causes(row) if c['root_cause_id']==identity)
    assert cause['thread_id']==101 and cause['thread_role']=='render'
    assert cause['impact_duration_ns']==80_000_000
    assert row['states_ns']['running']==50_000_000


def test_gpu_completion_wait_is_measured_blocking_not_gpu_execution(tmp_path):
    row=finding(execute(tmp_path,trace(tmp_path,'Finishing GPU work',render=True,waiting=True)))
    cause=next(c for c in causes(row) if c['root_cause_id']=='gpu_completion_wait')
    assert cause['impact_duration_ns']==60_000_000
    assert cause['scheduler_state']=='blocking_wait'
    assert 'waitForGpuCompletion' in cause['optimization_direction']
    assert 'GPU 执行' in cause['evidence']


@pytest.mark.parametrize('marker,identity',[
    ('Finishing GPU work','gpu_completion_wait'),('Creating EGLContext','graphics_context_creation'),
    ('endCapture','graphics_capture')])
def test_render_only_emitters_cannot_be_assigned_from_main_names(tmp_path,marker,identity):
    row=finding(execute(tmp_path,trace(tmp_path,marker,waiting=True)))
    assert not any(c['root_cause_id']==identity for c in causes(row))


def test_readback_sync_wait_requires_same_thread_parent(tmp_path):
    row=finding(execute(tmp_path,trace(tmp_path,'sync_wait',render=True,waiting=True,parent='copySurfaceInto')))
    cause=next(c for c in causes(row) if c['root_cause_id']=='graphics_readback_fence_wait')
    assert cause['impact_duration_ns']==60_000_000


@pytest.mark.parametrize('render,parent',[(False,'copySurfaceInto'),(True,None)])
def test_unlinked_sync_wait_does_not_claim_readback_source(tmp_path,render,parent):
    row=finding(execute(tmp_path,trace(tmp_path,'sync_wait',render=render,waiting=True,parent=parent)))
    assert not any(c['root_cause_id']=='graphics_readback_fence_wait' for c in causes(row))


def test_main_readback_wait_is_not_labelled_gpu_completion(tmp_path):
    row=finding(execute(tmp_path,trace(tmp_path,'RenderProxy#copyImageInto readback',waiting=True)))
    matched={c['root_cause_id']:c for c in causes(row)}
    assert matched['graphics_readback_wait']['impact_duration_ns']==50_000_000
    assert 'gpu_completion_wait' not in matched


def test_fence_snapshot_contains_same_work_rule(tmp_path):
    path=trace(tmp_path,'Constructing StaticLayout')
    result=execute(tmp_path,path,kind='fence-gap',rows=[dict(row=2,source_id='p1',kind='fence-gap',
        start_ns=1_020_000_000,end_ns=1_101_000_000,platform='aosp',
        thread_id=100,application_name='com.example.app',threshold_ms=33.3)])
    details=[row for w in result['window_calculations'] for row in w['details']]
    assert any(any(c['root_cause_id']=='text_layout' for c in causes(row)) for row in details)


def test_startup_snapshot_contains_same_work_rule(tmp_path):
    lines=STARTUP_TRACE.read_text(encoding='utf-8').splitlines(True)
    for t,body in [(1.99,'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120'),
        (2.002,'print: B|100|Constructing StaticLayout'),(2.018,'print: E'),
        (2.05,'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')]:
        lines.append(f'com.example.app-100 (100) [000] .... {t:.9f}: {body}\n')
    lines.sort(key=lambda line:float(line.split(' .... ')[1].split(':')[0]))
    path=tmp_path/'startup.ftrace';path.write_text(''.join(lines),encoding='utf-8')
    result=execute(tmp_path,path,kind='startup',startup=dict(application='com.example.app',synthetic=False,stop_at_first_frame=True))
    saved=result['startup_calculations']['findings']
    assert any(any(c['root_cause_id']=='text_layout' for c in causes(row)) for row in saved)
    from perfsage.startup_native_report import render
    html=render(result['startup_calculations'])
    assert '文本排版占用关键帧' in html
    assert '优化建议' not in html


@pytest.mark.parametrize('gpu,buffer,expected',[(1,0,'bufferless'),(0,1,'buffer'),(None,None,'unknown'),('1',2,'unknown')])
def test_optional_composition_flags_preserve_unknown_and_cache(tmp_path,gpu,buffer,expected):
    path=database(tmp_path/'perfetto.db')
    with sqlite3.connect(path) as db:
        db.execute('ALTER TABLE actual_frame_timeline_slice ADD COLUMN gpu_composition')
        db.execute('ALTER TABLE actual_frame_timeline_slice ADD COLUMN is_buffer')
        db.execute('UPDATE actual_frame_timeline_slice SET gpu_composition=?,is_buffer=? WHERE id=100',(gpu,buffer))
        db.execute('UPDATE actual_frame_timeline_slice SET gpu_composition=1 WHERE id=101')
    result,_=analyze_db(tmp_path,path)
    first=layer(result);observed=first['composition_observation']
    assert observed['application_update_kind']==expected
    assert observed['layer_client_composition']==(bool(gpu) if type(gpu) is int else None)
    assert observed['display_gpu_composition'] is True
    assert observed['normal_classification'] is False
    assert observed['per_application_cpu_ns'] is None and observed['per_application_gpu_ns'] is None
    assert observed['physical_display_identity']=='unavailable'
    again,_=analyze_db(tmp_path,path)
    assert layer(again)==first


def test_absent_composition_columns_do_not_turn_into_device_composition(tmp_path):
    result,_=analyze_db(tmp_path,database(tmp_path/'old.db'))
    observed=layer(result)['composition_observation']
    assert observed['layer_client_composition'] is None and observed['display_gpu_composition'] is None
    assert observed['application_update_kind']=='unknown' and observed['normal_classification'] is False
