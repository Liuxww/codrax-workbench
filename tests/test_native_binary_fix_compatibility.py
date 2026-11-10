"""Binary coverage for completed missing-file and renderer-preview repairs."""
import hashlib
import re

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source
from test_native_blocker_state_observations import trace
from test_native_frame_report_parity import joint_trace
from test_sys_native_facts import capture


def binary_request(tmp_path, path, names, processes, platform):
    rows, cpus = [], []
    for line in path.read_text(encoding='utf8').splitlines():
        match = re.search(r'-(\d+)\s+\([^)]*\)\s+\[(\d+)\].*? ([\d.]+): (\w+): (.*)', line)
        if not match: continue
        tid, cpu, stamp, kind, body = match.groups()
        fields = {'buf': body} if kind in ('print', 'tracing_mark_write') else {
            key: int(value) if value.lstrip('-').isdigit() else value
            for key, value in re.findall(r'(\w+)=([^\s]+)', body)}
        rows.append((round(float(stamp)*1e9), 'print' if kind == 'tracing_mark_write' else kind, int(tid), fields))
        cpus.append(int(cpu))
    path = capture(tmp_path/'case.sys', rows, names=names, processes=processes, cpus=cpus)
    source = _source('binary-compat', path, format='openharmony_sys', platform='all',
                     sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config(); config['frame_platform'] = platform
    manifest = dict(run_id='binary-compat', config=config, sources=[source], metrics=[], local_scopes=[], comparison_context={})
    request = _request(manifest, 'binary-compat', 'binary-compat', native_unit.implementation_identity())
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path/'facts'))]
    return request


def test_binary_io_without_filename_is_supported(tmp_path):
    path = trace(tmp_path/'io.ftrace', wake=1.080)
    lines = path.read_text(encoding='utf8').splitlines(keepends=True)+[
        'main-10 (10) [000] .... 0.980000000: print: B|10|Choreographer#doFrame 9\n',
        'main-10 (10) [000] .... 0.981000000: print: E\n']
    path.write_text(''.join(sorted(lines,key=lambda line:float(line.split('.... ')[1].split(':')[0]))),encoding='utf8')
    request = binary_request(tmp_path, path, {10:'com.example.guest10',20:'CookieMonsterCl',40:'other',90:'busy'},
                             {10:10,20:20,40:40,90:90}, 'aosp')
    result = native_unit.execute(request)
    assert result['analysis']['findings'],result['analysis']['sources']
    frame = next(f for f in result['analysis']['findings'] if f['thread_id'] == 10)
    child = frame['sleep_investigation']['top_blocker']['result']
    primary = child['primary_conclusion']
    assert primary['mechanism'] == 'io_blocking' and primary['status'] == 'supported'
    assert primary['io_detail']['file'] is None
    assert frame['primary_conclusion']['sleep_detail']['root_cause']['mechanism'] == 'io_blocking'


def test_binary_renderer_tail_is_analyzed_and_drawn(tmp_path):
    path = joint_trace(tmp_path/'tail.ftrace')
    text = path.read_text(encoding='utf8').replace('1.085000000: print: E', '1.120000000: print: E')
    text += ('RenderThread-101 (100) [000] .... 1.105000000: print: B|100|late_submit\n'
             'RenderThread-101 (100) [000] .... 1.115000000: print: E\n')
    path.write_text(''.join(sorted(text.splitlines(keepends=True),
        key=lambda line: float(line.split('.... ')[1].split(':')[0]))), encoding='utf8')
    # Retain the existing preview fixture's repeated frame-identity discovery.
    text = path.read_text(encoding='utf8')
    second = re.sub(r'(\d+\.\d{9}):', lambda m:f'{float(m[1])+.6:.9f}:', text)
    second = second.replace('doFrame 42','doFrame 43').replace('DrawFrame 42','DrawFrame 43')
    path.write_text(text+second,encoding='utf8')
    request = binary_request(tmp_path, path, {100:'com.example.app',101:'RenderThread'}, {100:100,101:100}, 'guest')
    frame = next(f for f in native_unit.execute(request)['analysis']['findings'] if f.get('frame_trace_window'))
    assert frame['frame_responsibility']['render_observed_ns'] == 108_000_000
    chart = frame['frame_trace_window']
    assert chart['end_ns'] == frame['end_ns'] == frame['scope']['do_frame_end_ns'] + 20_000_000
    assert any(e['name'] == 'late_submit' and not e['clipped']
        for t in chart['tracks'] if t['kind'] == 'slice' for e in t['events'])
