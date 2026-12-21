"""Real native ABI validation and jank envelopes; no fake callable."""
import hashlib

import pytest

from perfsage import native_unit
from perfsage.vnext.configuration import load_configuration
from perfsage.vnext.native_execution import _request


TRACE = '''com.demo.app-10 ( 10) [000] .... 1.000000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=10 next_prio=120
com.demo.app-10 ( 10) [000] .... 1.001000000: print: B|10|Choreographer#doFrame 42
com.demo.app-10 ( 10) [000] .... 1.002000000: print: B|10|measure
com.demo.app-10 ( 10) [000] .... 1.101000000: print: E
com.demo.app-10 ( 10) [000] .... 1.121000000: print: E
com.demo.app-10 ( 10) [000] .... 1.122000000: sched_switch: prev_pid=10 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120
idle-0 ( 0) [000] .... 1.200000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=11 next_prio=120
'''


def request(tmp_path):
    trace = tmp_path / 'jank.ftrace'
    trace.write_text(TRACE, encoding='utf-8')
    config = load_configuration()
    config['jank_detection']['mode'] = 'frame_duration'
    for name in ('trace_streamer', 'llm', 'codrax'):
        config[name] = {'enabled': False}
    source = dict(source_id='jank-source', path=str(trace), format='text_ftrace',
                  sha256=hashlib.sha256(trace.read_bytes()).hexdigest(),
                  side='target', status='observed')
    manifest = dict(run_id='error-context', config=config, sources=[source],
                    metrics=[], local_scopes=[])
    result = _request(manifest, 'error-context-unit', 'error-context-fingerprint',
                      native_unit.implementation_identity())
    result['input_assets'] = [dict(source, cache_directory=str(tmp_path / 'facts'))]
    return result


def test_catalogue_type_error_identifies_batch_and_target_group(tmp_path):
    data = request(tmp_path)
    data.update(frame_fact_window_ms=200, final_frame_results=True, frame_cards_only=True,
                marker_learning_transport='native-frame-card-projection/1', output_profile='report')
    manifest = data['manifest']
    baseline = dict(manifest['sources'][0], source_id='baseline', side='baseline')
    manifest['sources'].append(baseline)
    data['input_assets'].append(dict(baseline, cache_directory=str(tmp_path / 'baseline')))
    # Inject a scalar instead of marker counts to exercise the actual variant exception.
    manifest['frame_marker_history'] = {'com.demo.app': {'main': 2}}
    with pytest.raises(native_unit.NativeUnitRejected) as caught:
        native_unit.execute(data)
    message = str(caught.value)
    assert 'stage=frame_catalogue_matching substage=plan_comparisons' in message
    assert 'unit_identity=error-context-unit' in message
    assert 'value type mismatch: step=project_frame_matches' in message
    assert 'target_source_id=jank-source target_tid=10 first_target_ns=1001000000' in message
    assert message.split('reason=', 1)[1].strip()


def test_explicit_configuration_error_keeps_stage_and_original_reason(tmp_path):
    data = request(tmp_path)
    # A scalar where the native mode configuration must be an object.
    data['manifest']['config']['jank_detection'] = 7
    with pytest.raises(native_unit.NativeUnitRejected,
                       match=r'^native unit stage=plan_scopes: range_policy.jank_detection must be an object$'):
        native_unit.execute(data)


def test_jank_wait_context_is_published_after_result_envelope_exists(tmp_path):
    result = native_unit.execute(request(tmp_path))
    findings = result['analysis']['findings']
    assert findings
    for finding in findings:
        assert finding['result']['kernel_wait_context'] == finding['kernel_wait_context']
        assert finding['result']['primary_conclusion'] == finding['primary_conclusion']


@pytest.mark.parametrize('manifest', [None, {'sources': 7}])
def test_owned_finalization_type_error_keeps_stage_and_original_reason(tmp_path, manifest):
    data = request(tmp_path)
    data.update(final_frame_results=True, defer_frame_explanations=True, output_profile='report')
    with native_unit.execute_owned(data) as owner:
        with pytest.raises(native_unit.NativeUnitRejected) as caught:
            owner.finalize_frames(manifest, lambda: False)
        message = str(caught.value)
        if manifest is None:
            assert 'stage=finalize_frames' in message
            assert 'substage=compose_receipt' in message
            assert 'unit_identity=error-context-unit' in message
            assert 'value type mismatch:' in message
            assert message.split('value type mismatch:', 1)[1].strip()
        else:
            assert message == 'manifest.sources must be an array'
        # A failed finalize consumes its outcome; the context must not change
        # the existing ownership/cleanup contract or permit a partial retry.
        with pytest.raises(native_unit.NativeUnitRejected, match='already consumed'):
            owner.finalize_frames(data['manifest'], lambda: False)


@pytest.mark.parametrize('cards_only', [False, True])
@pytest.mark.parametrize('lost', [False, True])
def test_owned_harmony_finalization_preserves_direct_frame_results(tmp_path, cards_only, lost):
    from test_native_oh_frame_diagnosis import pipeline_request

    data = pipeline_request(tmp_path, dependencies=True, lost=lost)
    data.update(final_frame_results=True, frame_cards_only=cards_only, output_profile='report')
    expected = native_unit.execute(data)['analysis']['findings']
    assert expected
    with native_unit.execute_owned(dict(data, defer_frame_explanations=True)) as owner:
        actual = owner.finalize_frames(data['manifest'], lambda: False)['analysis']['findings']
    assert len(actual) == len(expected)
    for left, right in zip(actual, expected):
        for field in ('observation_id', 'primary_conclusion', 'hypotheses',
                      'native_frame_explanations', 'oh_frame_diagnosis', 'frame_result_complete'):
            assert left.get(field) == right.get(field), field


@pytest.mark.parametrize('owned', [False, True])
@pytest.mark.parametrize('format', ['text_ftrace', 'openharmony_sys'])
def test_harmony_layout_component_detail_without_wait_intervals(tmp_path, owned, format):
    import re
    from pathlib import Path
    from test_native_oh_frame_diagnosis import pipeline_request

    data = pipeline_request(tmp_path)
    source = data['manifest']['sources'][0]
    path = Path(source['path'])
    path.write_text(path.read_text(encoding='utf-8').replace(
        'CustomNode:BuildItem Example', 'CustomNodeUpdate name:Widget,id:4'), encoding='utf-8')
    if format == 'openharmony_sys':
        from test_sys_native_facts import capture

        events, cpus = [], []
        for line in path.read_text(encoding='utf-8').splitlines():
            tid, cpu, stamp, kind, body = re.search(
                r'-(\d+) \(\d+\) \[(\d+)\].*? ([\d.]+): (\w+): (.*)', line).groups()
            fields = {'buf': body} if kind == 'print' else {
                key: int(value) if value.lstrip('-').isdigit() else value
                for key, value in re.findall(r'(\w+)=([^\s]+)', body)}
            events.append((round(float(stamp)*1e9), kind, int(tid), fields))
            cpus.append(int(cpu))
        path = capture(tmp_path / 'pipeline.sys', events, cpus=cpus,
                       names={100: 'com.first.app', 200: 'com.second.app',
                              300: 'render_service', 301: 'UniRender'},
                       processes={100: 100, 200: 200, 300: 300, 301: 300})
        source.update(path=str(path), format=format)
        data['input_assets'][0].update(path=str(path), format=format)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    source['sha256'] = digest
    data['input_assets'][0]['sha256'] = digest
    data.update(final_frame_results=True, output_profile='report')
    if owned:
        with native_unit.execute_owned(dict(data, defer_frame_explanations=True)) as owner:
            result = owner.finalize_frames(data['manifest'], lambda: False)
    else:
        result = native_unit.execute(data)
    finding, = result['analysis']['findings']
    explanations = finding['native_frame_explanations'] + finding['native_frame_explanation_evidence']
    cause = next(row for row in explanations if row['root_cause_id'] == 'harmony_dirty_layout')
    detail = cause['investigation_detail']
    assert 'intervals' not in detail  # Running work does not invent waiting intervals.
    component, = detail['component_observations']
    assert component['name'] == 'Widget'
    assert component['marker_instance_id'] == '4'
    assert component['thread_id'] == 100
    assert cause['scheduler_state'] == 'running'


def test_harmony_blocker_layout_component_detail(tmp_path):
    import re
    from pathlib import Path
    from test_native_oh_frame_diagnosis import pipeline_request

    data = pipeline_request(tmp_path)
    source = data['manifest']['sources'][0]
    path = Path(source['path'])
    lines = path.read_text(encoding='utf-8').splitlines()
    lines += [
        'worker-201 (100) [004] .... 0.900000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=201 next_prio=120',
        'com.first.app-100 (100) [000] .... 1.005000000: sched_switch: prev_pid=100 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120',
        'worker-201 (100) [004] .... 1.006000000: print: B|100|H:FlushDirtyNodeUpdate',
        'worker-201 (100) [004] .... 1.007000000: print: B|100|H:CustomNodeUpdate name:WorkerWidget,id:7',
        'worker-201 (100) [004] .... 1.024000000: print: E',
        'worker-201 (100) [004] .... 1.025000000: print: E',
        'worker-201 (100) [004] .... 1.026000000: print: B|100|H:FlushLayoutTask',
        'worker-201 (100) [004] .... 1.075000000: print: E',
        'worker-201 (100) [004] .... 1.080000000: sched_wakeup: comm=com.first.app pid=100 prio=120 success=1 target_cpu=0',
        'com.first.app-100 (100) [000] .... 1.081000000: sched_switch: prev_pid=0 prev_prio=120 prev_state=R ==> next_pid=100 next_prio=120',
        'worker-201 (100) [004] .... 1.300000000: sched_switch: prev_pid=201 prev_prio=120 prev_state=S ==> next_pid=0 next_prio=120',
    ]
    lines.sort(key=lambda line: float(re.search(r' ([\d.]+):', line)[1]))
    path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    source['sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
    data['input_assets'][0]['sha256'] = source['sha256']
    data.update(final_frame_results=True, output_profile='report')
    with native_unit.execute_owned(dict(data, defer_frame_explanations=True)) as owner:
        result = owner.finalize_frames(data['manifest'], lambda: False)
    finding, = result['analysis']['findings']
    explanations = finding['native_frame_explanations'] + finding['native_frame_explanation_evidence']
    # Related roots may merge. The measured component must survive in the
    # saved primary or merged explanation, rather than requiring a new root.
    def components(value):
        if isinstance(value, dict):
            yield from value.get('component_observations', [])
            for child in value.values():
                yield from components(child)
        elif isinstance(value, list):
            for child in value:
                yield from components(child)
    observed = list(components(explanations))
    assert any(row['name'] == 'WorkerWidget' and row['marker_instance_id'] == '7'
               and row['thread_id'] == 201 for row in observed), [
                   row['root_cause_id'] for row in explanations]
