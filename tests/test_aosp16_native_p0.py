"""AOSP source-label and evidence-boundary contracts through the production ABI."""
from pathlib import Path
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.native_execution import _request
from test_native_parallel_1_sources_scopes import _config, _source, STARTUP_TRACE
from test_native_frame_supplementary_oracle_parity import _execute as marker_finding


def additions(finding):
    return finding.get('native_frame_explanations', [])


@pytest.mark.parametrize('marker,root', [
    ('Recomposer:recompose', 'compose_recomposition'),
    ('RV onBindViewHolder type=0x1', 'android_rv_bind'),
    ('RV onCreateViewHolder type=0x2', 'android_rv_create'),
    ('inflate', 'android_rv_create'),
])
def test_source_labels_reach_shared_native_decisions(tmp_path, marker, root):
    finding, _ = marker_finding(tmp_path, marker)
    rows = [row for row in additions(finding) if row['root_cause_id'] == root]
    assert len(rows) == 1
    assert rows[0]['impact_duration_ns'] == 40_000_000
    assert rows[0]['investigation_detail']['intervals']
    assert finding['primary_conclusion']['root_cause_id'] != root


def test_compose_animation_is_not_recomposition(tmp_path):
    finding, _ = marker_finding(tmp_path, 'Recomposer:animation')
    assert not any(row['root_cause_id'] == 'compose_recomposition' for row in additions(finding))


def test_resync_diagnostic_is_not_another_application_frame(tmp_path):
    finding, _ = marker_finding(tmp_path, 'traversal', extra=[
        (1.015, 'print: B|100|Choreographer#doFrame - resynced to 7 in 20ms'),
        (1.04, 'print: E')])
    assert not any(row.get('reason') == 'aosp_main_frame_identity_ambiguous'
                   for row in finding.get('aosp_frame_context_gaps', []))
    assert not any(row['root_cause_id'] == 'android_repeated_traversal' for row in additions(finding))
    analysis=run(tmp_path,tmp_path/'frame.ftrace')
    assert len(analysis['metrics']) == 1
    assert analysis['metrics'][0]['scope']['do_frame_vsync_id'] == 1


def test_waiting_wall_time_is_not_component_cpu(tmp_path):
    finding, _ = marker_finding(tmp_path, 'Recomposer:recompose', waiting=True)
    assert not any(row['root_cause_id'] == 'compose_recomposition' for row in additions(finding))


def test_nested_measure_layout_is_one_traversal(tmp_path):
    extra = [(1.012, 'print: B|100|measure'), (1.022, 'print: E'),
             (1.025, 'print: B|100|layout'), (1.035, 'print: E')]
    finding, _ = marker_finding(tmp_path, 'traversal', extra=extra)
    assert not any(row['root_cause_id'] == 'android_repeated_traversal' for row in additions(finding))


def test_separate_traversal_passes_share_existing_root_id(tmp_path):
    finding, _ = marker_finding(tmp_path, 'traversal', extra=[
        (1.055, 'print: B|100|traversal'), (1.09, 'print: E')])
    rows = [row for row in additions(finding) if row['root_cause_id'] == 'android_repeated_traversal']
    assert len(rows) == 1 and rows[0]['impact_duration_ns'] == 75_000_000


def test_normal_traversals_in_different_frames_are_not_repeated_layout(tmp_path):
    from test_native_unit_sources_production import execute
    events=[(1., 'sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=10 next_prio=120'),
        (1.01, 'print: B|10|Choreographer#doFrame 41'),
        (1.02, 'print: B|10|traversal'), (1.09, 'print: E'), (1.10, 'print: E'),
        (1.11, 'print: B|10|Choreographer#doFrame 42'),
        (1.12, 'print: B|10|traversal'), (1.19, 'print: E'), (1.20, 'print: E'),
        (1.25, 'sched_switch: prev_pid=10 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120')]
    text=''.join(f'com.demo.app-10 (10) [000] .... {t:.9f}: {event}\n' for t,event in events)
    metric=dict(source_id='external',metric_id='external',record_id='external',side='target',metric_kind='jank',
        metric_definition_id='external',definition_revision='1',count=1,scope=dict(platform='aosp'),
        locations=[dict(trace_id='actual.ftrace',unit='ns',start=1_010_000_000,end=1_200_000_000,thread_id=10)])
    result=execute(tmp_path,text,metrics=[metric])['analysis']
    assert not any(cause['root_cause_id']=='android_repeated_traversal'
                   for finding in result['findings'] for cause in additions(finding))


def run(tmp_path, path, *, kind='trace', rows=(), startup=None, mode='frame_duration', metrics=()):
    source = _source('p0', path, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    config = _config(mode, startup=startup)
    config['frame_platform'] = 'aosp'
    manifest = dict(run_id='p0', config=config, sources=[source], metrics=list(metrics), local_scopes=[], comparison_context={})
    request = _request(manifest, 'p0', 'p0', native_unit.implementation_identity(), kind=kind, rows=rows)
    request['input_assets'] = [dict(source, cache_directory=str(tmp_path/'facts'))]
    return native_unit.execute(request)['analysis']


def tail_trace(path, *, render_identity=42, ambiguous=False):
    events = []
    def event(t, tid, cpu, name, body):
        events.append((t, f'{name}-{tid} (100) [{cpu:03}] .... {t:.9f}: {body}\n'))
    event(.9, 100, 0, 'com.example.app', 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120')
    event(.94, 100, 0, 'com.example.app', 'print: B|100|Choreographer#doFrame 41')
    event(.95, 100, 0, 'com.example.app', 'print: E')
    event(.96, 100, 0, 'com.example.app', 'print: B|100|JSON.parse')
    event(.995, 100, 0, 'com.example.app', 'print: E')
    event(1, 100, 0, 'com.example.app', 'print: B|100|Choreographer#doFrame 42')
    event(1.005, 101, 1, 'RenderThread', 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=RenderThread next_pid=101 next_prio=120')
    event(1.01, 101, 1, 'RenderThread', f'print: B|100|DrawFrames {render_identity}')
    if ambiguous:
        event(1.02, 101, 1, 'RenderThread', f'print: B|100|DrawFrames {render_identity}')
        event(1.025, 101, 1, 'RenderThread', 'print: E')
    event(1.08, 100, 0, 'com.example.app', 'print: E')
    event(1.09, 101, 1, 'RenderThread', 'print: B|100|shader_compile')
    event(1.15, 101, 1, 'RenderThread', 'print: E')
    event(1.16, 101, 1, 'RenderThread', 'print: E')
    event(1.17, 101, 1, 'RenderThread', 'sched_switch: prev_comm=RenderThread prev_pid=101 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    event(1.2, 100, 0, 'com.example.app', 'print: B|100|Choreographer#doFrame 43')
    event(1.21, 100, 0, 'com.example.app', 'print: E')
    event(1.3, 100, 0, 'com.example.app', 'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')
    path.write_text(''.join(line for _, line in sorted(events)), encoding='utf-8')
    return path


def target_frame(analysis):
    return next(row for row in analysis['findings'] if row.get('metric_kind') == 'jank'
                and row.get('scope', {}).get('do_frame_vsync_id') == 42)


def test_rt_tail_and_preframe_are_supplements_not_primary_time(tmp_path):
    analysis = run(tmp_path, tail_trace(tmp_path/'tail.ftrace'))
    finding = target_frame(analysis)
    assert finding['start_ns'] == 1_000_000_000 and finding['end_ns'] == 1_080_000_000
    assert finding['states_ns']['running'] == 80_000_000
    assert finding['primary_conclusion'] == finding['hypotheses'][0]
    roots = {row['root_cause_id']: row for row in additions(finding)}
    assert roots['shader_compile']['impact_duration_ns'] == 60_000_000
    assert any(row.get('thread_role') == 'render' for row in finding['aosp_frame_context_components'])
    assert any(row.get('thread_role') == 'main' for row in finding['aosp_frame_context_components'])
    assert len({row['root_cause_id'] for row in additions(finding)}) == len(additions(finding))


@pytest.mark.parametrize('identity,ambiguous', [(999, False), (42, True)])
def test_unrelated_or_ambiguous_rt_does_not_supply_tail(tmp_path, identity, ambiguous):
    analysis = run(tmp_path, tail_trace(tmp_path/'unrelated.ftrace', render_identity=identity, ambiguous=ambiguous))
    finding = target_frame(analysis)
    assert not any(row['root_cause_id'] == 'shader_compile' for row in additions(finding))
    assert not any(row['thread_role'] == 'render' for row in finding.get('aosp_frame_context_components', []))


def test_fence_uses_same_source_label_rules(tmp_path):
    path = tail_trace(tmp_path/'fence.ftrace')
    analysis = run(tmp_path, path, kind='fence-gap', rows=[dict(row=2, source_id='p0', kind='fence-gap',
        start_ns=1_020_000_000, end_ns=1_085_000_000, platform='aosp', threshold_ms=33.3)])
    details = [finding for window in analysis['window_calculations'] for finding in window['details']]
    assert details
    assert any(any(row['root_cause_id'] == 'shader_compile' for row in additions(finding)) for finding in details)
    assert all(row['primary_conclusion'] == row['hypotheses'][0] for row in details if row.get('hypotheses'))


@pytest.mark.parametrize('bind_ms',[8,16])
def test_startup_uses_same_component_rule_without_changing_endpoint(tmp_path,bind_ms):
    path = tmp_path/'startup.ftrace'
    original = STARTUP_TRACE.read_text(encoding='utf-8')
    original += ''.join(f'com.example.app-100 (100) [000] .... {t:.9f}: {event}\n' for t,event in [
        (1.99, 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120'),
        (1.9915, 'print: B|100|RV onBindViewHolder type=0x1'), (1.9915+bind_ms/1000, 'print: E'),
        (2.05, 'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')])
    lines = original.splitlines(True)
    lines.sort(key=lambda line: float(line.split(' .... ')[1].split(':')[0]))
    path.write_text(''.join(lines), encoding='utf-8')
    analysis = run(tmp_path, path, kind='startup', startup=dict(application='com.example.app', synthetic=False, stop_at_first_frame=True))
    findings = [row for row in analysis.get('scope_findings', analysis.get('findings', []))
                if row.get('metric_kind') == 'startup' or row.get('analysis_purpose') == 'startup']
    assert findings
    roots=[cause for finding in findings for cause in additions(finding) if cause['root_cause_id']=='android_rv_bind']
    if bind_ms>=10:
        # The 16ms marker encloses 1ms activityStart; count exclusive Running.
        assert roots and roots[0]['impact_duration_ns']==(bind_ms-1)*1_000_000
    else:
        assert not roots
        primary=findings[0]['primary_conclusion']
        assert primary['status']=='insufficient' and primary['impact_duration_ns'] is None
        assert primary['candidate_impact_ns']==bind_ms*1_000_000
        assert primary['impact_threshold_ns']==10_000_000
    assert analysis['startup_calculations']['startups'][0]['first_frame_endpoint']['draw']['frame_identity'] == 91
    from perfsage.startup_native_report import render
    html=render(analysis['startup_calculations'])
    assert ('RecyclerView 列表项绑定占用关键帧' in html)==(bind_ms>=10)


def test_weak_running_does_not_suppress_io_file_identity(tmp_path):
    path = tmp_path/'io.ftrace'
    events = [(.9, 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120'),
        (1.2, 'mm_filemap_add_to_page_cache: dev 123:456 ino 0x123 page=0xffffff pfn=1 ofs=0'),
        (1.254, 'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=D ==> next_comm=swapper next_pid=0 next_prio=120'),
        (1.255, 'sched_blocked_reason: pid=100 iowait=1 caller=io_schedule'),
        (1.396, 'sched_wakeup: comm=com.example.app pid=100 prio=120 target_cpu=0'),
        (1.397, 'sched_switch: prev_comm=swapper prev_pid=0 prev_prio=120 prev_state=R ==> next_comm=com.example.app next_pid=100 next_prio=120'),
        (1.44, 'print: B|100|Choreographer#doFrame 42'),
        (1.441, 'print: B|100|inflate'), (1.445, 'print: E'),
        (1.45, 'print: E'),
        (1.46, 'sched_switch: prev_comm=com.example.app prev_pid=100 prev_prio=120 prev_state=S ==> next_comm=swapper next_pid=0 next_prio=120')]
    path.write_text(''.join(f'com.example.app-100 (100) [000] .... {t:.9f}: {event}\n' for t,event in events), encoding='utf-8')
    metric=dict(source_id='external',metric_id='external',record_id='external',side='target',metric_kind='jank',
        metric_definition_id='external',definition_revision='1',count=1,scope=dict(platform='aosp'),
        locations=[dict(trace_id=path.name,unit='ns',start=1_000_000_000,end=1_450_000_000,thread_id=100)])
    analysis=run(tmp_path,path,mode='external',metrics=[metric])
    finding=next(row for row in analysis['findings'] if row.get('metric_id')=='external')
    assert any(row['root_cause_id'] == 'io_blocking' and row['status'] == 'supported' for row in finding['hypotheses'])
    assert not any(row['root_cause_id'] == 'android_rv_create' for row in additions(finding))
    io = next(row for row in finding['hypotheses'] if row['root_cause_id'] == 'io_blocking')
    assert '123:456' in str(io['io_detail']) and '0x123' in str(io['io_detail'])
