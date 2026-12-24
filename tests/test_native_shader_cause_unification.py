"""Shader work shares one cause across the UI and RenderThread path."""
import hashlib
import json
import os
import subprocess
from pathlib import Path

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_frame_report_parity import execute, joint_trace
from test_native_parallel_1_sources_scopes import _config, _source
import pytest


@pytest.mark.parametrize('platform', ['aosp', 'guest'])
@pytest.mark.parametrize('render_identity,mechanism', [(42, 'function_load'), (99, 'sleep_dependency')])
def test_render_shader_wakeup_uses_the_shared_shader_cause(tmp_path, render_identity, mechanism, platform):
    # No frame counter or callback in this trace. The preceding end anchors the 100 ms window.
    path = joint_trace(tmp_path / 'shader.ftrace', render_identity=render_identity, previous_frame=True)
    analysis = execute(tmp_path, [_source('shader', path, platform=platform)], platform)
    finding = next(row for row in analysis['findings'] if row['metric_kind'] == 'jank')
    assert finding['scope']['analysis_window_basis'] == 'previous_do_frame_end_to_do_frame_end'
    assert finding['primary_conclusion']['mechanism'] == mechanism
    shaders = [row for row in finding['native_frame_explanations']
               if 'shader_compile' in row.get('root_cause_id', '')]
    assert shaders
    assert all(row['root_cause_id'] == 'shader_compile' for row in shaders)
    assert all(row['root_cause'] == 'Shader 编译' for row in shaders)
    assert any(mark['thread_id'] == 101 for row in shaders for mark in row['trace_markers'])
    assert [row['impact_duration_ns'] for row in shaders] == [67_000_000]
    assert finding['hypotheses'][0] == finding['primary_conclusion']


def test_shader_marker_does_not_supply_a_missing_frame_boundary(tmp_path):
    path = joint_trace(tmp_path / 'missing-boundary.ftrace', previous_frame=False)
    analysis = execute(tmp_path, [_source('shader', path, platform='aosp')], 'aosp')
    finding = next(row for row in analysis['findings'] if row['metric_kind'] == 'jank')
    assert finding['primary_conclusion']['reason'] == 'frame_window_unavailable'
    assert not finding['native_frame_explanations']


def test_startup_shader_blocker_retains_wakeup_evidence_under_shader_cause(tmp_path):
    fixture = Path(__file__).parent / 'fixtures/donghu_root_cause_branches/sleep_direct_high_load.ftrace'
    path = tmp_path / 'startup.ftrace'
    # Replace only the fixture provenance line, keeping all event line numbers intact.
    header, _, events = fixture.read_bytes().partition(b'\n')
    assert header.startswith(b'# PerfSage branch fixture derived from ')
    path.write_bytes(b'# tracer: nop\n' + events.replace(b'MapDataWorker', b'RenderThread')
                     .replace(b'BuildMapData', b'glCompileShader'))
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
    startup = native_unit.execute(request)['analysis']['startup_calculations']
    finding = startup['findings'][0]
    assert finding['query_coverage']['complete']
    assert finding['primary_conclusion']['status'] == 'supported'
    assert finding['primary_conclusion']['mechanism'] == 'sleep_dependency'
    shaders = [row for row in finding['native_frame_explanations']
               if 'shader_compile' in row.get('root_cause_id', '')]
    assert shaders
    assert all(row['root_cause_id'] == 'shader_compile' for row in shaders)
    assert all(row['root_cause'] == 'Shader 编译' for row in shaders)
    assert any('阻塞贡献' in row['evidence'] for row in shaders)
    assert any(mark['thread_id'] == 45001 for row in shaders for mark in row['trace_markers'])

    from perfsage.startup_native_report import project
    view = project(startup)['startups'][0]['trace_view']
    root = view['focus_regions'][0]
    shader_wakes = [mark for mark in view['evidence_relation_marks']
                    if mark['label'] == root['label'] and mark['kind'] == 'wakeup']
    assert shader_wakes
    assert {mark['id'] for mark in shader_wakes} <= set(view['preview_selection']['relation_ids'])
    module = Path(__file__).resolve().parents[1] / 'static/frame_trace_evidence.js'
    script = ("require(process.argv[1]);const target=JSON.parse(require('fs').readFileSync(0,'utf8'));"
              "process.stdout.write(PerfSageFrameTraceEvidence.render({trace_evidence:{startup:true,target}}));")
    html = subprocess.check_output([os.environ.get('PERFSAGE_TEST_NODE','node'),'-e',script,str(module)],
                                   input=json.dumps(view),encoding='utf-8')
    assert html.count('marker-end=') == 2 * len(shader_wakes)

    synchronous = dict(finding['primary_conclusion'],mechanism='synchronous_wait')
    finding.update(primary_conclusion=synchronous,hypotheses=[synchronous])
    synchronous_view = project(startup)['startups'][0]['trace_view']
    assert {mark['id'] for mark in synchronous_view['evidence_relation_marks']} == {
        mark['id'] for mark in shader_wakes}

    segment = finding['sleep_investigation']['segments'][0]
    shaders[0]['blocking_chain'] = [dict(thread_id=45001,relation='scoped_wakeup_dependency_contribution',
                                         wait_start_ns=segment['start_ns'],wait_end_ns=segment['end_ns'])]
    finding.update(primary_conclusion={},hypotheses=[])
    supplemental_view = project(startup)['startups'][0]['trace_view']
    assert not supplemental_view['focus_regions']
    assert [(mark['id'],mark['label']) for mark in supplemental_view['evidence_relation_marks']] == [
        (mark['id'],'Shader 编译') for mark in shader_wakes]
    assert supplemental_view['preview_selection']['relation_ids'] == [mark['id'] for mark in shader_wakes]
    assert all(mark['rank'] is None for mark in supplemental_view['evidence_relation_marks'])
    supplemental_html = subprocess.check_output(
        [os.environ.get('PERFSAGE_TEST_NODE','node'),'-e',script,str(module)],
        input=json.dumps(supplemental_view),encoding='utf-8')
    assert supplemental_html.count('marker-end=') == 2 * len(shader_wakes)

    # Neither a different wait nor an edge excluded by the native selection
    # can be recovered by thread name or by an overlapping time interval.
    chain = shaders[0]['blocking_chain'][0]
    chain['wait_start_ns'] += 1
    unrelated = project(startup)['startups'][0]['trace_view']
    assert not unrelated['evidence_relation_marks'] and not unrelated['relations']
    chain['wait_start_ns'] = segment['start_ns']
    finding['frame_trace_window']['preview_selection']['relation_ids'] = []
    excluded = project(startup)['startups'][0]['trace_view']
    assert not excluded['evidence_relation_marks'] and not excluded['relations']
