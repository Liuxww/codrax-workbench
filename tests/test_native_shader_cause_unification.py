"""Shader work shares one cause across the UI and RenderThread path."""
import hashlib
from pathlib import Path

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_frame_report_parity import execute, joint_trace
from test_native_parallel_1_sources_scopes import _config, _source
import pytest


@pytest.mark.parametrize('render_identity', [42, 99])
def test_render_shader_wakeup_uses_the_shared_shader_cause(tmp_path, render_identity):
    path = joint_trace(tmp_path / 'shader.ftrace', render_identity=render_identity)
    analysis = execute(tmp_path, [_source('shader', path, platform='aosp')], 'aosp')
    finding = next(row for row in analysis['findings'] if row['metric_kind'] == 'jank')
    shaders = [row for row in finding['native_frame_explanations']
               if 'shader_compile' in row.get('root_cause_id', '')]
    assert shaders
    assert all(row['root_cause_id'] == 'shader_compile' for row in shaders)
    assert all(row['root_cause'] == 'Shader 编译' for row in shaders)
    assert any(mark['thread_id'] == 101 for row in shaders for mark in row['trace_markers'])
    assert all(row['impact_duration_ms'] <= 67 for row in shaders)
    assert finding['hypotheses'][0] == finding['primary_conclusion']


def test_startup_shader_blocker_retains_wakeup_evidence_under_shader_cause(tmp_path):
    fixture = Path(__file__).parent / 'fixtures/donghu_root_cause_branches/sleep_direct_high_load.ftrace'
    path = tmp_path / 'startup.ftrace'
    path.write_text(fixture.read_text(encoding='utf-8').replace('MapDataWorker', 'RenderThread')
                    .replace('BuildMapData', 'glCompileShader'), encoding='utf-8')
    source = _source('shader-startup', path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config()
    config['frame_platform'] = 'aosp'
    scope = dict(source_id=source['source_id'], kind='startup', thread_id=17267,
                 start_ns=13767791709000, end_ns=13767912708000,
                 first_frame_us=13767912708, application_name='app-main')
    manifest = dict(run_id='shader-startup', config=config, sources=[source], metrics=[],
                    local_scopes=[], comparison_context={})
    request = _request(manifest, 'shader-startup', 'shader-startup',
                       native_unit.implementation_identity(), kind='startup', rows=[scope])
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    finding = native_unit.execute(request)['analysis']['startup_calculations']['findings'][0]
    shaders = [row for row in finding['native_frame_explanations']
               if 'shader_compile' in row.get('root_cause_id', '')]
    assert shaders
    assert all(row['root_cause_id'] == 'shader_compile' for row in shaders)
    assert all(row['root_cause'] == 'Shader 编译' for row in shaders)
    assert any('阻塞贡献' in row['evidence'] for row in shaders)
    assert any(mark['thread_id'] == 45001 for row in shaders for mark in row['trace_markers'])
