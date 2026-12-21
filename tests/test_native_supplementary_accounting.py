"""Supplementary mechanisms consume common measured work through both decoders."""
import hashlib
import re

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source
from test_sys_native_facts import capture


@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
@pytest.mark.parametrize('window', [None, 200])
@pytest.mark.parametrize('mode', ['nested', 'below_floor', 'three', 'same_family', 'unknown', 'wait',
                                'json_nested', 'typed_nested', 'public_nested', 'cpu_wait_only', 'envelope'])
def test_common_supplementary_accounting(tmp_path, format, window, mode):
    events = []
    def emit(ms, body):
        events.append((ms, body))
    emit(-20, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
    emit(-1, 'print: B|100|' + ('H:OnVsyncEvent now:999000000 vsyncId:41' if mode == 'same_family' else 'Choreographer#doFrame 41'))
    emit(0, 'print: E')
    emit(0, 'print: B|100|' + ('H:OnVsyncEvent now:1000000000 vsyncId:42' if mode == 'same_family' else 'Choreographer#doFrame 42'))
    if mode in ('nested', 'below_floor', 'json_nested', 'typed_nested', 'public_nested'):
        parent = {'json_nested':'JSON.parse', 'typed_nested':'ImageDecoder_nDecodeBitmap',
                  'public_nested':'JIT compiling foo (kind=baseline) from base.dex'}.get(mode, 'inflate')
        emit(10, 'print: B|100|' + parent)
        emit(11, 'print: B|100|measure')
        emit(89 if mode == 'below_floor' else 81, 'print: E')
        emit(90, 'print: E')
    elif mode in ('three', 'same_family'):
        names = (['glCompileShader', 'Bitmap.compress', 'JitCompile'] if mode == 'three' else
                 ['H:TextLayoutAlgorithm::MeasureContent', 'H:Builder:BuildLazyItem', 'H:CustomNode:BuildItem'])
        for i, name in enumerate(names):
            emit(10 + i*25, 'print: B|100|' + name)
            emit(30 + i*25, 'print: E')
    elif mode == 'envelope':
        emit(10, 'print: B|100|H:[a,b,c]#glCompileShader|I01')
        emit(70, 'print: E')
    else:
        name = 'glCompileShader' if mode in ('unknown', 'cpu_wait_only') else 'dequeueBuffer'
        emit(10, 'print: B|100|H:[a,b,c]#' + name + '|I01')
        emit(11 if mode == 'cpu_wait_only' else 30, 'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
        resume = 69 if mode == 'cpu_wait_only' else 65
        if mode in ('wait', 'cpu_wait_only'):
            emit(resume, 'sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=0')
        emit(resume, 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120')
        emit(70, 'print: E')
    # Use the preceding doFrame boundary. A lone jank marker selects the
    # marker window contract, which requires a corresponding render end.
    emit(100, 'print: E')
    emit(110, 'sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')
    events.sort(key=lambda row: row[0])
    if format == 'text_ftrace':
        path = tmp_path/'work.ftrace'
        path.write_text(''.join(f'com.example.app-100 (100) [000] .... {1+ms/1000:.9f}: {body}\n'
                                for ms, body in events), encoding='utf8')
    else:
        rows = []
        for ms, body in events:
            kind, body = body.split(': ', 1)
            fields = {'buf': body} if kind == 'print' else {
                key: int(value) if value.lstrip('-').isdigit() else value
                for key, value in re.findall(r'(\w+)=([^\s]+)', body)}
            rows.append((1_000_000_000+ms*1_000_000, kind, 100, fields))
        path = capture(tmp_path/'work.sys', rows, names={100:'com.example.app'}, processes={100:100})
    source = _source('work', path, format=format, platform='openharmony' if mode == 'same_family' else 'all',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config(); config['frame_platform'] = 'harmony' if mode == 'same_family' else 'guest'
    manifest = dict(run_id='work', config=config, sources=[source], metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'work', 'work', native_unit.implementation_identity(), output_profile='report')
    request.update(final_frame_results=True, frame_cards_only=True,
                   input_assets=[dict(source, cache_directory=str(tmp_path/'facts'))])
    if window is not None: request['frame_fact_window_ms'] = window
    frame = next(f for f in native_unit.execute(request)['analysis']['findings'] if f['metric_kind'] == 'jank')
    causes = {c['root_cause_id']: c for c in frame.get('native_frame_explanations', [])}
    if mode == 'below_floor':
        assert 'android_rv_create' not in causes
    elif mode in ('nested', 'json_nested', 'typed_nested', 'public_nested'):
        identity = {'json_nested':'json_parse', 'typed_nested':'image_decode', 'public_nested':'jit_compile'}.get(mode, 'android_rv_create')
        cause = causes[identity]
        assert cause['impact_duration_ns'] == 10_000_000
        assert cause['measurement_basis'] == 'exclusive_running'
        assert cause['impact_is_additive'] is False
    elif mode in ('three', 'same_family'):
        ids = ['shader_compile', 'image_encode', 'jit_compile'] if mode == 'three' else ['harmony_text_measure', 'harmony_lazy_build', 'harmony_custom_build']
        assert set(ids) <= causes.keys()
        assert all(causes[key]['impact_duration_ns'] == 20_000_000 for key in ids)
    elif mode == 'unknown':
        assert sum(frame['states_ns'].values()) < frame['end_ns']-frame['start_ns']
        assert causes['shader_compile']['impact_duration_ns'] == 25_000_000
    elif mode == 'envelope':
        assert causes['shader_compile']['impact_duration_ns'] == 60_000_000
    elif mode == 'wait':
        assert causes['bufferqueue_wait']['impact_duration_ns'] == 35_000_000
    else:
        assert 'shader_compile' not in causes
